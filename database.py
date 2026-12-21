"""
SQLite database layer for Whereisit.

The `files` table is a regular table keyed by path (UNIQUE) with a `parent`
column. On SQLite >= 3.34 an external-content FTS5 trigram index (`files_fts`)
sits on top of it for fast substring search, kept in sync by triggers; older
installations fall back to LIKE queries over the same table, so search degrades
but never disappears.

Two things worth knowing before changing the schema:

1. Keying by path is what makes incremental indexing possible: the indexer diffs
   each directory listing against the table (`parent` + `drive`) and writes only
   the rows that actually changed, so search keeps working off the existing index
   while a re-index runs. Only `name` is in the FTS index — the trigram tokenizer
   covers every indexed column, and indexing `path` cost ~2.4x disk and ~3.6x
   insert time for nothing (200k rows: 49 MB / 1.4 s without, 119 MB / 5.1 s
   with). If name+path search is added later, index path deliberately and query
   it as `{name path} : "kw"` in the MATCH expression.
2. FILES_FORMAT describes the on-disk shape of the `files` table. init_db()
   compares it against the stored value; a legacy shape (the old FTS5-as-table or
   plain v1 layout) is migrated in place by copying the rows across, so an
   upgrade does not force a re-crawl. When migration cannot run the table is
   dropped and a flag is set so the UI can ask the user to rebuild the index. The
   `locations` and `settings` tables are never touched by that migration.

Search returns a dict rather than raising, but it never lies: failures come back
as {"error": "..."} and are logged, instead of the empty list the old blanket
`except Exception: return []` produced.
"""
import json
import os
import sqlite3
import threading
import time
from applog import get_logger
from sources import classify_source

APP_DATA = os.environ.get("WHEREISIT_DATA_DIR") or os.path.join(
    os.path.expanduser("~"), ".whereisit"
)
DB_PATH = os.path.join(APP_DATA, "index.db")
# The configured locations are mirrored here so that losing index.db (deleted,
# replaced, corrupted) does not lose the configuration: the app restores the list
# and asks for a re-index instead of starting from nothing.
LOCATIONS_MIRROR = os.path.join(APP_DATA, "locations.json")

# On-disk shapes of the `files` table. A mismatch is migrated in place, or —
# when migration cannot run — dropped and flagged for a rebuild.
FILES_FORMAT_FTS = "table+fts5-trigram"   # path-keyed table + external FTS index
FILES_FORMAT_PLAIN = "table-plain"        # same table, no FTS (older SQLite)
SCHEMA_VERSION = 3

_use_fts5: bool = False
_rebuild_required: bool = False
_locations_restored: bool = False
_last_error: str | None = None
_locations_mirror_lock = threading.Lock()

log = get_logger("database")

# One statement for every write path (IndexWriter, bulk_insert): keyed by path,
# so an unchanged row is a no-op and a changed one keeps its identity.
_UPSERT_SQL = """
    INSERT INTO files (name, path, parent, size, modified, is_dir, drive, source)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(path) DO UPDATE SET
        size     = excluded.size,
        modified = excluded.modified,
        is_dir   = excluded.is_dir,
        drive    = excluded.drive,
        source   = excluded.source
    WHERE files.size IS NOT excluded.size
       OR files.modified IS NOT excluded.modified
       OR files.is_dir IS NOT excluded.is_dir
       OR files.drive IS NOT excluded.drive
       OR files.source IS NOT excluded.source
"""

# Keep below even SQLite's old 999-variable limit. A single multi-row statement
# lets FTS5 batch its pending terms instead of flushing after each inserted row.
_WRITE_BATCH = 100
_BATCH_UPSERT_SQL = _UPSERT_SQL.replace(
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
    "VALUES " + ", ".join(["(?, ?, ?, ?, ?, ?, ?, ?)"] * _WRITE_BATCH),
)


def _upsert_rows(conn, rows) -> None:
    for start in range(0, len(rows), _WRITE_BATCH):
        batch = rows[start:start + _WRITE_BATCH]
        if len(batch) == _WRITE_BATCH:
            conn.execute(_BATCH_UPSERT_SQL, tuple(v for row in batch for v in row))
        else:
            conn.executemany(_UPSERT_SQL, batch)


# ── Connection helpers ────────────────────────────────────────────────────────

def _ensure_dir() -> None:
    os.makedirs(APP_DATA, exist_ok=True)


def get_connection() -> sqlite3.Connection:
    _ensure_dir()
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA cache_size=-64000")  # ~64 MB page cache
        conn.execute("PRAGMA temp_store=MEMORY")
        # 256 MB of memory-mapped reads: pages come from the OS cache without a
        # copy. Silent no-op on platforms that cannot mmap (sqlite docs).
        conn.execute("PRAGMA mmap_size=268435456")
        # Helper threads for large sorts (PRAGMA threads); caps CPU use at 4.
        conn.execute("PRAGMA threads=4")
    except Exception:
        # A damaged file raises here. Close before propagating, otherwise the
        # handle keeps the file locked and the recovery path cannot replace it.
        conn.close()
        raise
    return conn


# ── Schema initialisation ─────────────────────────────────────────────────────

def _has_fts5_trigram() -> bool:
    try:
        c = sqlite3.connect(":memory:")
        c.execute("CREATE VIRTUAL TABLE _t USING fts5(name, tokenize='trigram')")
        c.close()
        return True
    except Exception:
        return False


def _as_int(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def _as_float(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _files_ddl(table: str) -> str:
    return f"""
        CREATE TABLE IF NOT EXISTS {table} (
            id       INTEGER PRIMARY KEY,
            name     TEXT NOT NULL,
            path     TEXT NOT NULL UNIQUE,
            parent   TEXT NOT NULL DEFAULT '',
            size     INTEGER DEFAULT 0,
            modified REAL    DEFAULT 0,
            is_dir   INTEGER DEFAULT 0,
            drive    TEXT    DEFAULT '',
            source   TEXT    DEFAULT 'local'
        )
    """


def _files_table_kind(conn: sqlite3.Connection) -> str:
    """'missing', 'current' (path-keyed table), 'fts_v1' (old FTS5 table), 'plain_v1'."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'files'"
    ).fetchone()
    if row is None:
        return "missing"
    if "VIRTUAL TABLE" in (row[0] or "").upper():
        return "fts_v1"
    cols = {r[1] for r in conn.execute("PRAGMA table_info(files)")}
    return "current" if "parent" in cols else "plain_v1"


def _files_format_hint(conn: sqlite3.Connection) -> str:
    """Best-effort shape description for error logs; never raises."""
    try:
        return _files_table_kind(conn)
    except Exception:
        return "unknown"


def _ensure_fts(conn: sqlite3.Connection) -> None:
    """Create the external-content FTS index + sync triggers if missing."""
    has_fts = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name = 'files_fts'"
    ).fetchone() is not None

    if not _use_fts5:
        # FTS5/trigram unavailable on this machine: drop any leftover index so
        # the sync triggers can't fail writes with a missing-tokenizer error.
        if has_fts:
            try:
                conn.execute("DROP TRIGGER IF EXISTS files_fts_ai")
                conn.execute("DROP TRIGGER IF EXISTS files_fts_ad")
                conn.execute("DROP TABLE files_fts")
            except sqlite3.Error:
                pass
        return

    if not has_fts:
        conn.execute("""
            CREATE VIRTUAL TABLE files_fts USING fts5(
                name,
                content = 'files',
                content_rowid = 'id',
                tokenize = 'trigram'
            )
        """)

    conn.execute("""
        CREATE TRIGGER IF NOT EXISTS files_fts_ai AFTER INSERT ON files BEGIN
            INSERT INTO files_fts(rowid, name) VALUES (new.id, new.name);
        END
    """)
    conn.execute("""
        CREATE TRIGGER IF NOT EXISTS files_fts_ad AFTER DELETE ON files BEGIN
            INSERT INTO files_fts(files_fts, rowid, name)
            VALUES ('delete', old.id, old.name);
        END
    """)

    if not has_fts:
        # Newly created over an existing files table (fresh DB or migration):
        # build the index from the content table in one pass.
        if conn.execute("SELECT 1 FROM files LIMIT 1").fetchone():
            conn.execute("INSERT INTO files_fts(files_fts) VALUES ('rebuild')")


def _create_files_schema(conn: sqlite3.Connection) -> None:
    """Create the files table (if needed), its indexes, and the FTS index."""
    c = conn.cursor()
    c.execute(_files_ddl("files"))
    # Composite (parent, drive) so per-directory diff lookups never fall back to
    # the drive index, which matches every row in a location.
    c.execute("CREATE INDEX IF NOT EXISTS idx_files_parent ON files(parent, drive)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_files_drive  ON files(drive)")
    _ensure_fts(conn)


def _migrate_legacy(conn: sqlite3.Connection) -> bool:
    """Copy a v1 files table (old FTS5-as-table or plain) into the current layout.

    Preserving the rows is what keeps an upgrade from forcing a multi-day
    re-crawl; the FTS index is rebuilt from the copied rows afterwards. Returns
    True when the table was migrated, False when it could not be — the caller
    then drops it and flags a rebuild instead.
    """
    try:
        conn.execute("DROP TABLE IF EXISTS files_new")
        conn.execute(_files_ddl("files_new"))

        moved = 0
        last_rowid = -1
        while True:
            rows = conn.execute(
                "SELECT rowid AS rid, name, path, size, modified, is_dir, drive, source "
                "FROM files WHERE rowid > ? ORDER BY rowid LIMIT 50000",
                (last_rowid,),
            ).fetchall()
            if not rows:
                break
            conn.executemany(
                "INSERT OR IGNORE INTO files_new "
                "(name, path, parent, size, modified, is_dir, drive, source) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        r["name"] or "",
                        r["path"] or "",
                        os.path.dirname(r["path"] or ""),
                        _as_int(r["size"]),
                        _as_float(r["modified"]),
                        _as_int(r["is_dir"]),
                        r["drive"] or "",
                        r["source"] or "local",
                    )
                    for r in rows
                ],
            )
            moved += len(rows)
            last_rowid = rows[-1]["rid"]
            conn.commit()

        conn.execute("DROP TABLE files")
        conn.execute("ALTER TABLE files_new RENAME TO files")
        # Any index left over from the previous layout is rebuilt by _ensure_fts().
        conn.execute("DROP TRIGGER IF EXISTS files_fts_ai")
        conn.execute("DROP TRIGGER IF EXISTS files_fts_ad")
        conn.execute("DROP TABLE IF EXISTS files_fts")
        conn.commit()
        log.info("migrated %s row(s) from a legacy files table into the current layout",
                 f"{moved:,}")
        return True
    except Exception:
        log.exception("legacy index migration failed; the index will be flagged for rebuild")
        try:
            conn.execute("DROP TABLE IF EXISTS files_new")
            conn.rollback()
        except Exception:
            pass
        return False


def init_db() -> bool:
    """
    Create / migrate tables. Returns True when FTS5 trigram is in use.

    A legacy `files` layout is migrated in place (rows preserved, no re-crawl).
    If that is impossible the table is dropped and rebuild_required() is set so
    the UI can ask the user to rebuild the index.
    """
    global _use_fts5, _rebuild_required, _locations_restored, _last_error
    _ensure_dir()
    _use_fts5 = _has_fts5_trigram()
    _rebuild_required = False          # per-call state: init_db() may run more than once
    _locations_restored = False
    want = FILES_FORMAT_FTS if _use_fts5 else FILES_FORMAT_PLAIN

    try:
        conn = get_connection()
    except Exception as exc:
        _last_error = f"{type(exc).__name__}: {exc}"
        log.exception("init_db could not open the index database")
        return _use_fts5
    try:
        kind = _files_table_kind(conn)
        # A normal launch only reads schema metadata. Rewriting settings on every
        # open needlessly waits for the indexer's write lock in another instance.
        required = {"files", "idx_files_parent", "idx_files_drive", "locations",
                    "settings", "index_log", "index_log_ts"}
        if _use_fts5:
            required.update(("files_fts", "files_fts_ai", "files_fts_ad"))
        present = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
        if kind == "current" and required <= present:
            settings = dict(conn.execute(
                "SELECT key, value FROM settings WHERE key IN ('schema_version', 'files_format')"))
            if settings == {"schema_version": str(SCHEMA_VERSION), "files_format": want}:
                log.info("index opened: %s (format=%s, fts5=%s, rebuild_required=False)",
                         DB_PATH, want, _use_fts5)
                restore_locations_if_empty()
                return _use_fts5
        if kind in ("fts_v1", "plain_v1"):
            log.warning("legacy index layout (%s) found — migrating in place", kind)
            if not _migrate_legacy(conn):
                conn.execute("DROP TABLE IF EXISTS files")
                conn.commit()
                _rebuild_required = True

        _create_files_schema(conn)

        c = conn.cursor()
        c.execute("""
            CREATE TABLE IF NOT EXISTS locations (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                path         TEXT NOT NULL UNIQUE,
                type         TEXT DEFAULT 'local',
                enabled      INTEGER DEFAULT 1,
                last_indexed REAL    DEFAULT 0,
                file_count   INTEGER DEFAULT 0
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key   TEXT PRIMARY KEY,
                value TEXT
            )
        """)
        c.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('files_format', ?)",
                  (want,))
        c.execute('''CREATE TABLE IF NOT EXISTS index_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            action TEXT NOT NULL,
            path TEXT NOT NULL,
            source TEXT
        )''')
        c.execute("CREATE INDEX IF NOT EXISTS index_log_ts ON index_log(ts DESC)")
        c.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('schema_version', ?)",
                  (str(SCHEMA_VERSION),))
        conn.commit()
        log.info("index opened: %s (format=%s, fts5=%s, rebuild_required=%s)",
                 DB_PATH, want, _use_fts5, _rebuild_required)
        restore_locations_if_empty()
    except Exception as exc:
        _last_error = f"{type(exc).__name__}: {exc}"
        log.exception("init_db failed")
    finally:
        conn.close()

    return _use_fts5


def using_fts5() -> bool:
    return _use_fts5


def ensure_perf_indexes() -> None:
    """Create the sort/scan indexes the UI depends on (idempotent).

    These are SQLite indexes, not schema *columns*: the metadata-only schema
    constrains the fields stored per file (verified via PRAGMA table_info), which
    a new index does not alter. The first build touches every row, so callers
    run this off the UI thread.
    """
    statements = (
        # Browse/Recents: ORDER BY modified DESC  (was a full sort of the table)
        "CREATE INDEX IF NOT EXISTS idx_files_modified ON files(modified DESC)",
        # Per-source Recents: WHERE source = ? ORDER BY modified DESC
        "CREATE INDEX IF NOT EXISTS idx_files_source_modified "
        "ON files(source, modified DESC)",
    )
    try:
        conn = get_connection()
        try:
            for sql in statements:
                conn.execute(sql)
            conn.commit()
        finally:
            conn.close()
        log.info("perf indexes ensured")
    except Exception:
        log.exception("perf index creation failed")


def optimize_fts() -> None:
    """Merge FTS5 segment b-trees (search-speed maintenance after big runs)."""
    if not _use_fts5:
        return
    try:
        conn = get_connection()
        try:
            conn.execute("INSERT INTO files_fts(files_fts) VALUES('optimize')")
            conn.commit()
        finally:
            conn.close()
        log.info("fts optimize done")
    except Exception:
        log.exception("fts optimize failed")


def optimize_db() -> None:
    """Let the query planner refresh statistics on the way out (PRAGMA optimize)."""
    try:
        conn = get_connection()
        try:
            conn.execute("PRAGMA optimize")
        finally:
            conn.close()
    except Exception:
        log.exception("pragma optimize failed")


def check_integrity() -> tuple[bool, str]:
    """
    Run SQLite's own corruption scan against the live index.

    Returns (ok, message). Used by the Settings "Verify index" action and by the
    security test suite; a corrupt index must be reported, never searched.
    """
    if not os.path.exists(DB_PATH):
        return True, "no index yet"
    try:
        conn = get_connection()
    except Exception as exc:
        # A file that is not a database at all (truncated, replaced, zeroed)
        # fails here, before any query can run.
        return False, f"{type(exc).__name__}: {exc}"
    try:
        rows = conn.execute("PRAGMA quick_check").fetchall()
        messages = [str(r[0]) for r in rows]
        ok = messages == ["ok"]
        return ok, ("ok" if ok else "; ".join(messages[:3]))
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"
    finally:
        conn.close()


def rebuild_index() -> bool:
    """
    Drop and recreate the searchable table, keeping locations.

    The recovery path for a corrupt or format-mismatched index: the caller then
    re-indexes from the configured locations (nothing is restored from backup).
    """
    global _rebuild_required, _last_error
    try:
        conn = get_connection()
    except Exception as exc:
        # Recovery path: the file is unreadable (not a database, truncated,
        # replaced). Delete it and recreate the schema from scratch.
        log.warning("rebuild: index unreadable (%s); deleting and recreating", exc)
        for suffix in ("", "-wal", "-shm"):
            try:
                if os.path.exists(DB_PATH + suffix):
                    os.remove(DB_PATH + suffix)
            except OSError as rm_exc:
                _last_error = f"{type(rm_exc).__name__}: {rm_exc}"
                log.exception("rebuild could not delete the damaged index")
                return False
        init_db()
        _rebuild_required = True
        log.warning("index deleted and recreated; re-index required")
        return True
    try:
        conn.execute("DROP TRIGGER IF EXISTS files_fts_ai")
        conn.execute("DROP TRIGGER IF EXISTS files_fts_ad")
        conn.execute("DROP TABLE IF EXISTS files_fts")
        conn.execute("DROP TABLE IF EXISTS files")
        _create_files_schema(conn)
        conn.commit()
        _folder_cache.clear()
        _rebuild_required = True
        log.warning("index rebuilt from scratch; re-index required")
        return True
    except Exception as exc:
        _last_error = f"{type(exc).__name__}: {exc}"
        log.exception("rebuild_index failed")
        return False
    finally:
        conn.close()


def rebuild_required() -> bool:
    """True when this run dropped an index the user still has to rebuild."""
    return _rebuild_required


def locations_restored() -> bool:
    """True when this run re-created the location list from the on-disk mirror.

    That happens when index.db is deleted or replaced: the database holds the
    user's locations, so losing it would otherwise lose the configuration too.
    """
    return _locations_restored


def get_last_error() -> str | None:
    return _last_error


# ── Search ────────────────────────────────────────────────────────────────────

# Trigram tokens are 3 characters wide, so a 1–2 character keyword can never
# match via MATCH — it silently returned zero rows. Those go through LIKE.
_FTS_MIN_CHARS = 3
_LIKE_ESC = "\\"
_LIKE_CLAUSE = "name LIKE ? ESCAPE '\\'"

_ORDER_COLUMNS = {
    "name": "name COLLATE NOCASE",
    "path": "path COLLATE NOCASE",
    "size": "size",
    "modified": "modified",
    "source": "source COLLATE NOCASE",
}

# Kind chips → extensions. Kept here rather than in the UI so the filter is one
# definition shared by the query builders (and testable without a Tk root).
KIND_EXTENSIONS = {
    "doc":     ("doc", "docx", "txt", "rtf", "md", "odt", "tex", "log", "pages"),
    "sheet":   ("xls", "xlsx", "csv", "tsv", "ods", "numbers"),
    "pdf":     ("pdf",),
    "slide":   ("ppt", "pptx", "odp", "key"),
    "visio":   ("vsd", "vsdx", "vsdm", "vss", "vssx", "vssm", "vst", "vstx", "vstm",
                "vdx", "vdw"),
    "image":   ("jpg", "jpeg", "png", "gif", "bmp", "webp", "svg", "ico", "tif", "tiff",
                "heic"),
    "code":    ("py", "js", "ts", "tsx", "jsx", "json", "html", "css", "xml", "yml",
                "yaml", "c", "cpp", "cs", "java", "go", "rs", "sh", "ps1", "sql",
                "bat", "toml", "ini"),
    "archive": ("zip", "rar", "7z", "tar", "gz", "bz2", "xz", "iso"),
}

_folder_cache: dict[str, tuple[int, int]] = {}


def _escape_like(text: str) -> str:
    for ch in (_LIKE_ESC, "%", "_"):
        text = text.replace(ch, _LIKE_ESC + ch)
    return text


def _kind_clause(kinds, prefix: str = "") -> tuple[str, list]:
    """SQL fragment + params restricting rows to the selected kind chips.

    `prefix` qualifies the column names when the query drives off the FTS table
    (both tables carry `name`/`is_dir`, so unqualified columns are ambiguous).
    """
    parts, params = [], []
    name = f"{prefix}name"
    is_dir = f"{prefix}is_dir"
    for kind in sorted(kinds or ()):
        if kind == "folder":
            parts.append(f"{is_dir} = 1")
            continue
        exts = KIND_EXTENSIONS.get(kind)
        if not exts:
            continue
        ors = " OR ".join([f"{name} LIKE ?"] * len(exts))
        parts.append(f"({is_dir} = 0 AND ({ors}))")
        params.extend(f"%.{ext}" for ext in exts)
    if not parts:
        return "", []
    return "(" + " OR ".join(parts) + ")", params


def _fts5_keyword_query(keywords: list[str]) -> str:
    """Build an FTS5 MATCH expression that requires every keyword to appear (any order)."""
    return " ".join('"' + kw.replace('"', '""') + '"' for kw in keywords)


def _like_pattern(keyword: str) -> str:
    """Escape LIKE wildcards so a literal % or _ can't match everything."""
    return f"%{_escape_like(keyword)}%"


def _order_by_clause(order_by: str | None, reverse: bool, use_match: bool,
                     prefix: str = "") -> str:
    direction = "DESC" if reverse else "ASC"
    if order_by in _ORDER_COLUMNS:
        return f"ORDER BY {prefix}{_ORDER_COLUMNS[order_by]} {direction}"
    if use_match:                       # relevance, best first (FTS5 rank/bm25)
        return "ORDER BY rank"
    return f"ORDER BY {prefix}name COLLATE NOCASE ASC"


def search_files(query: str, limit: int = 500, offset: int = 0,
                 source_filter: str | None = None, order_by: str | None = None,
                 reverse: bool = False, kinds=None, cancelled=None,
                 exact_total: bool = True) -> dict:
    """
    Search file names for every keyword (all must be present, any order).

    `kinds` restricts results to the type chips (see KIND_EXTENSIONS; "folder"
    means directories). Returns {"rows": [...], "total": int, "error": str | None}.
    By default, `total` is exact and ordering is relevance. Interactive callers
    use exact_total=False: read one lookahead row instead of counting all matches,
    and use stable index order unless a column sort was explicitly requested.
    `total_exact` distinguishes an exact total from a lower bound; `has_more`
    drives paging. Explicit column sorts still apply to the entire match set.
    """
    global _last_error
    out = {"rows": [], "total": 0, "error": None}

    query = (query or "").strip()
    if not query:
        return out

    use_match, prefix, from_sql, where_sql, params = _search_filters(
        query, source_filter, kinds)
    if not where_sql:
        return out
    select_sql = ("SELECT f.name, f.path, f.size, f.modified, f.is_dir, f.source"
                  if use_match else "SELECT name, path, size, modified, is_dir, source")
    order_sql = _order_by_clause(order_by, reverse, use_match, prefix)
    if not exact_total and order_by not in _ORDER_COLUMNS:
        order_sql = "ORDER BY files_fts.rowid" if use_match else "ORDER BY id"
    limit = max(1, int(limit))
    offset = max(0, int(offset))

    try:
        conn = get_connection()
    except Exception as exc:
        _last_error = f"{type(exc).__name__}: {exc}"
        out["error"] = _last_error
        log.exception("search could not open the index database")
        return out
    try:
        if cancelled:
            conn.set_progress_handler(lambda: int(bool(cancelled())), 1000)
        total = None
        if exact_total:
            total = conn.execute(
                f"SELECT COUNT(*) {from_sql} WHERE {where_sql}", params
            ).fetchone()[0]
        rows = conn.execute(
            f"{select_sql} {from_sql} WHERE {where_sql} {order_sql} LIMIT ? OFFSET ?",
            (*params, limit + (not exact_total), offset),
        ).fetchall()
        _set_page(out, rows, limit, offset, total)
    except Exception as exc:
        if cancelled and cancelled():
            return out
        _last_error = f"{type(exc).__name__}: {exc}"
        out["error"] = _last_error
        log.exception("search failed (query=%r, fts=%s, files format=%s)",
                      query, _use_fts5, _files_format_hint(conn))
    finally:
        conn.close()

    return out


def recent_files(limit: int = 200, source_filter: str | None = None,
                 kinds=None, offset: int = 0, order_by: str | None = None,
                 reverse: bool = False, cancelled=None,
                 exact_total: bool = True) -> dict:
    """
    The Recents view: most recently modified items, no query required.

    Defaults to newest-first; a header click can override with order_by/reverse.
    Same return shape as search_files() so the UI can reuse its row pipeline.
    """
    global _last_error
    out = {"rows": [], "total": 0, "error": None}

    where, params = [], []
    if source_filter:
        where.append("source = ?")
        params.append(source_filter)
    kind_sql, kind_params = _kind_clause(kinds)
    if kind_sql:
        where.append(kind_sql)
        params.extend(kind_params)
    where_sql = " AND ".join(where) if where else "1 = 1"
    order_sql = ("ORDER BY modified DESC" if order_by is None
                 else _order_by_clause(order_by, reverse, use_match=False))
    limit, offset = max(1, int(limit)), max(0, int(offset))

    try:
        conn = get_connection()
    except Exception as exc:
        _last_error = f"{type(exc).__name__}: {exc}"
        out["error"] = _last_error
        log.exception("recent_files could not open the index database")
        return out
    try:
        if cancelled:
            conn.set_progress_handler(lambda: int(bool(cancelled())), 1000)
        total = None
        if exact_total:
            total = conn.execute(
                f"SELECT COUNT(*) FROM files WHERE {where_sql}", params
            ).fetchone()[0]
        rows = conn.execute(
            f"SELECT name, path, size, modified, is_dir, source FROM files "
            f"WHERE {where_sql} {order_sql} LIMIT ? OFFSET ?",
            (*params, limit + (not exact_total), offset),
        ).fetchall()
        _set_page(out, rows, limit, offset, total)
    except Exception as exc:
        if cancelled and cancelled():
            return out
        _last_error = f"{type(exc).__name__}: {exc}"
        out["error"] = _last_error
        log.exception("recent_files failed")
    finally:
        conn.close()
    return out


def _set_page(out, rows, limit, offset, total):
    more = len(rows) > limit if total is None else offset + len(rows) < total
    out["rows"] = [dict(r) for r in rows[:limit]]
    out["total"] = int(total) if total is not None else offset + len(rows)
    out["total_exact"] = total is not None or not more
    out["has_more"] = more


def query_folder_summary(conn: sqlite3.Connection, path: str) -> tuple[int, int]:
    """Count descendants only, including paths stored with forward slashes."""
    if not path:
        return (0, 0)
    prefix = os.path.normpath(path).rstrip("\\/") + "\\"
    patterns = [_escape_like(p) + "%" for p in (prefix, prefix.replace("\\", "/"))]
    row = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(size), 0) FROM files "
        "WHERE (path LIKE ? ESCAPE '\\' OR path LIKE ? ESCAPE '\\') "
        "AND path NOT IN (?, ?)",
        (*patterns, prefix, prefix.replace("\\", "/")),
    ).fetchone()
    return int(row[0]), int(row[1])


def folder_summary(path: str) -> tuple[int, int]:
    """
    (descendant count, total bytes) under `path`, cached per folder.

    Used by the preview pane. The prefix scan rides the path UNIQUE index, but a
    deep subtree can still be large, so callers run it off the UI thread.
    """
    key = os.path.normcase(os.path.normpath(path or ""))
    if not key:
        return (0, 0)
    cached = _folder_cache.get(key)
    if cached is not None:
        return cached
    conn = get_connection()
    try:
        result = query_folder_summary(conn, path)
    finally:
        conn.close()
    if len(_folder_cache) > 512:
        _folder_cache.clear()
    _folder_cache[key] = result
    return result


# ── Bulk write ────────────────────────────────────────────────────────────────

def bulk_insert(records: list[tuple]) -> None:
    """records: list of (name, path, size, modified, is_dir, drive, source)"""
    if not records:
        return
    _folder_cache.clear()
    conn = get_connection()
    try:
        _upsert_rows(
            conn,
            [
                (name, path, os.path.dirname(path), size, modified, is_dir, drive, source)
                for (name, path, size, modified, is_dir, drive, source) in records
            ],
        )
        conn.commit()
    finally:
        conn.close()


# ── Incremental index writer ──────────────────────────────────────────────────

class IndexWriter:
    """Single persistent connection used by the indexer thread to diff and
    update the index in place. Batches work into transactions; readers keep
    seeing a consistent snapshot thanks to WAL mode."""

    COMMIT_EVERY = 10_000
    COMMIT_SECONDS = 0.25  # publish small incremental changes promptly too

    def __init__(self):
        self._conn = get_connection()
        self._pending = 0
        self._last_commit = time.monotonic()

    def dir_snapshot(self, parent: str, drive: str) -> dict[str, sqlite3.Row]:
        """Existing index rows directly inside `parent`, keyed by path."""
        rows = self._conn.execute(
            "SELECT path, size, modified, is_dir, source FROM files "
            "WHERE parent = ? AND drive = ?",
            (parent, drive),
        )
        return {r["path"]: r for r in rows}

    def upsert(self, rows: list[tuple]) -> None:
        """rows: (name, path, parent, size, modified, is_dir, drive, source)"""
        if rows:
            _upsert_rows(self._conn, rows)
            self._pending += len(rows)

    def delete_paths(self, paths: list[str], drive: str) -> None:
        if paths:
            self._conn.executemany(
                "DELETE FROM files WHERE path = ? AND drive = ?",
                [(p, drive) for p in paths],
            )
            self._pending += len(paths)

    def delete_subtree(self, dir_path: str, drive: str) -> int:
        """Delete every indexed entry below a vanished directory."""
        prefix = dir_path.rstrip("\\/") + os.sep
        upper = prefix[:-1] + chr(ord(os.sep) + 1)  # range scan on the path index
        cur = self._conn.execute(
            "DELETE FROM files WHERE drive = ? AND path >= ? AND path < ?",
            (drive, prefix, upper),
        )
        n = max(cur.rowcount, 0)
        self._pending += n
        return n

    def maybe_commit(self, force: bool = False) -> None:
        if (force or self._pending >= self.COMMIT_EVERY
                or (self._pending and time.monotonic() - self._last_commit >= self.COMMIT_SECONDS)):
            self._conn.commit()
            self._pending = 0
            self._last_commit = time.monotonic()
            _folder_cache.clear()

    def update_location_stats(self, path: str, count: int) -> None:
        # `count` is the number of indexed items under the location (files and
        # folders), so SUM(file_count) equals a real COUNT(*) over the files table.
        self._conn.execute(
            "UPDATE locations SET last_indexed = ?, file_count = ? WHERE path = ?",
            (time.time(), count, path),
        )
        self._conn.commit()

    def close(self) -> None:
        try:
            self._conn.commit()
        finally:
            self._conn.close()


# ── Locations ─────────────────────────────────────────────────────────────────

def get_locations(*, detect_source: bool = True) -> list[dict]:
    """Read saved locations. UI callers use stored labels while repair runs."""
    try:
        conn = get_connection()
    except Exception:
        log.exception("get_locations could not open the index database")
        return []
    try:
        locations = [dict(r) for r in conn.execute("SELECT * FROM locations ORDER BY path")]
        if detect_source:
            cache = {}
            for location in locations:
                location["type"] = classify_source(location["path"], location["type"],
                                                   drive_cache=cache)
        return locations
    except Exception:
        log.exception("get_locations failed")
        return []
    finally:
        conn.close()


def add_location(path: str, loc_type: str = "local") -> None:
    loc_type = classify_source(path, loc_type)
    conn = get_connection()
    try:
        conn.execute(
            "INSERT OR IGNORE INTO locations (path, type) VALUES (?, ?)",
            (path, loc_type),
        )
        conn.commit()
    finally:
        conn.close()
    _write_locations_mirror()


def repair_location_sources(cancelled=None, batch_size: int = 5000) -> int:
    """Retag existing metadata in bounded transactions, without a filesystem crawl.

    Call off the UI thread. A location's stored type is changed only after all
    its rows are fixed, so cancellation/crashes leave the repair resumable.
    """
    if cancelled and cancelled():
        return 0
    changed = 0
    conn = get_connection()
    try:
        conn.execute("PRAGMA busy_timeout=250")
        if cancelled:
            conn.set_progress_handler(lambda: int(bool(cancelled())), 1000)
        locations = conn.execute("SELECT path, type FROM locations").fetchall()
        cache = {}
        for path, old_type in locations:
            if cancelled and cancelled():
                break
            source = classify_source(path, old_type, drive_cache=cache)
            if source == old_type:
                continue
            last_id = 0
            while not (cancelled and cancelled()):
                try:
                    # (drive, rowid) is covered by idx_files_drive. Keyset batching
                    # never rescans earlier batches or allocates the whole location.
                    ids = conn.execute(
                        "SELECT id FROM files WHERE drive = ? AND id > ? ORDER BY id LIMIT ?",
                        (path, last_id, max(1, int(batch_size))),
                    ).fetchall()
                    if not ids:
                        conn.execute("UPDATE locations SET type = ? WHERE path = ?",
                                     (source, path))
                        conn.commit()
                        changed += 1
                        break
                    end_id = ids[-1][0]
                    conn.execute(
                        "UPDATE files SET source = ? WHERE drive = ? AND id > ? AND id <= ? "
                        "AND source IS NOT ?",
                        (source, path, last_id, end_id, source),
                    )
                    conn.commit()
                    last_id = end_id
                except sqlite3.OperationalError as exc:
                    conn.rollback()
                    if getattr(exc, "sqlite_errorcode", None) in (
                            sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                        time.sleep(0.05)
                        continue
                    raise
    except sqlite3.OperationalError as exc:
        conn.rollback()
        if not (cancelled and cancelled()):
            log.warning("source-label repair deferred: %s", exc)
    finally:
        conn.close()
    if changed and not (cancelled and cancelled()):
        _write_locations_mirror()
    return changed


def remove_location(path: str, batch_size: int = 2000) -> None:
    """Remove indexed rows in bounded transactions, then forget the location.

    The location remains configured until the last batch commits. If the process
    closes mid-removal, the next index pass can repair the partial local index.
    Call this from a worker: FTS maintenance can still take substantial time.
    """
    conn = get_connection()
    try:
        while True:
            cur = conn.execute(
                "DELETE FROM files WHERE id IN "
                "(SELECT id FROM files WHERE drive = ? LIMIT ?)",
                (path, max(1, int(batch_size))),
            )
            conn.commit()
            if not cur.rowcount:
                break
        conn.execute("DELETE FROM locations WHERE path = ?", (path,))
        conn.commit()
    finally:
        conn.close()
    _folder_cache.clear()
    _write_locations_mirror()


def _write_locations_mirror() -> None:
    """Keep locations.json in step with the locations table."""
    # The startup source repair and UI location edits can both save this file.
    with _locations_mirror_lock:
        _save_locations_mirror()


def _save_locations_mirror() -> None:
    try:
        rows = [{"path": r["path"], "type": r.get("type", "local")}
                for r in get_locations(detect_source=False)]
        tmp = LOCATIONS_MIRROR + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(rows, fh, indent=2)
        os.replace(tmp, LOCATIONS_MIRROR)
    except Exception:
        log.exception("could not write the locations mirror")


def restore_locations_if_empty() -> int:
    """
    Re-create the location list from the mirror when the database lost it.

    Returns the number of locations restored. Sets locations_restored() so the UI
    can tell the user their index needs rebuilding.
    """
    global _locations_restored
    try:
        if not os.path.exists(LOCATIONS_MIRROR):
            return 0
        if get_locations(detect_source=False):
            return 0
        with open(LOCATIONS_MIRROR, encoding="utf-8") as fh:
            saved = json.load(fh)
        if not isinstance(saved, list) or not saved:
            return 0
        restored = 0
        for item in saved:
            if isinstance(item, dict) and item.get("path"):
                add_location(str(item["path"]), str(item.get("type", "local")))
                restored += 1
        if restored:
            _locations_restored = True
            log.warning("restored %d location(s) from %s after the index was lost",
                        restored, LOCATIONS_MIRROR)
        return restored
    except Exception:
        log.exception("could not restore locations from the mirror")
        return 0


def update_location_stats(path: str, count: int) -> None:
    # `count` is the indexed items under the location (files and folders); see
    # IndexWriter.update_location_stats and get_total_count.
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE locations SET last_indexed = ?, file_count = ? WHERE path = ?",
            (time.time(), count, path),
        )
        conn.commit()
    finally:
        conn.close()


# ── Misc ──────────────────────────────────────────────────────────────────────

def get_total_count(allow_scan: bool = True, cancelled=None) -> int:
    """Item count for the status bar.

    Fast path: the per-location counters the indexer maintains — a full COUNT(*)
    over millions of rows is a whole-table scan that can take a minute on large
    multi-drive indexes. Falls back to a real count when no counters have been
    written yet (fresh index, bulk inserts). Both paths count the same thing — the
    indexed items, files *and* folders — so the fast path can never disagree with
    the sidebar, which sums per-source COUNT(*) over the same rows.
    """
    try:
        conn = get_connection()
    except Exception:
        log.exception("get_total_count could not open the index database")
        return 0
    try:
        if cancelled:
            conn.set_progress_handler(lambda: int(bool(cancelled())), 1000)
        row = conn.execute(
            "SELECT COALESCE(SUM(file_count), 0) FROM locations"
        ).fetchone()
        n = int(row[0] or 0)
        if n or not allow_scan:
            return n
        return conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
    except Exception:
        if cancelled and cancelled():
            return 0
        log.exception("get_total_count failed")
        return 0
    finally:
        conn.close()


def get_setting(key: str, default: str | None = None) -> str | None:
    conn = get_connection()
    try:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row[0] if row else default
    finally:
        conn.close()


def set_setting(key: str, value: str | None) -> None:
    conn = get_connection()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
            (key, str(value) if value is not None else None),
        )
        conn.commit()
    finally:
        conn.close()

# ── Sidebar counts (the concept's Sources / File type panels) ─────────────────


def source_counts(cancelled=None) -> dict:
    """Rows per source ('local', 'network', 'onedrive', ...)."""
    conn = get_connection()
    if not conn:
        return {}
    try:
        if cancelled:
            conn.set_progress_handler(lambda: int(bool(cancelled())), 1000)
        rows = conn.execute("SELECT source, COUNT(*) FROM files GROUP BY source").fetchall()
        return {(r[0] or "local"): int(r[1]) for r in rows}
    except Exception as exc:
        if cancelled and cancelled():
            return {}
        log.debug("source_counts failed: %s", exc)
        return {}
    finally:
        conn.close()


def kind_counts(source_filter: str | None = None, cancelled=None) -> dict:
    """Rows per kind ('folder', 'doc', ...) — one scan, classified in Python.

    `source_filter` scopes the count to one source, which is what the sidebar's
    File type panel promises: what you would get inside the source you selected.
    """
    conn = get_connection()
    if not conn:
        return {}
    try:
        if cancelled:
            conn.set_progress_handler(lambda: int(bool(cancelled())), 1000)
        lookup = {}
        for kind, exts in KIND_EXTENSIONS.items():
            for ext in exts:
                lookup[ext] = kind
        counts = {kind: 0 for kind in KIND_EXTENSIONS}
        counts.setdefault("folder", 0)
        rows = (conn.execute("SELECT is_dir, name FROM files WHERE source = ?",
                             (source_filter,))
                if source_filter else
                conn.execute("SELECT is_dir, name FROM files"))
        for i, (is_dir, name) in enumerate(rows):
            if cancelled and i % 1024 == 0 and cancelled():
                return {}
            if is_dir:
                counts["folder"] += 1
                continue
            base = name.rsplit(".", 1)
            kind = lookup.get(base[-1].lower() if len(base) == 2 else "", "other")
            counts[kind] = counts.get(kind, 0) + 1
        return counts
    except Exception as exc:
        if cancelled and cancelled():
            return {}
        log.debug("kind_counts failed: %s", exc)
        return {}
    finally:
        conn.close()


def _search_filters(query: str, source_filter: str | None = None, kinds=None):
    """The shared WHERE assembly for search and facet counts.

    Returns (use_match, prefix, from_sql, where_sql, params); where_sql is empty
    when there is nothing to match on. Search and the sidebar counts must agree,
    so both build their SQL from here.
    """
    keywords = (query or "").split()
    long_kws = [kw for kw in keywords if len(kw) >= _FTS_MIN_CHARS]
    short_kws = [kw for kw in keywords if len(kw) < _FTS_MIN_CHARS]

    use_match = bool(_use_fts5 and long_kws)
    prefix = "f." if use_match else ""
    where: list[str] = []
    params: list = []

    if use_match:
        where.append("files_fts MATCH ?")
        params.append(_fts5_keyword_query(long_kws))
    else:                               # no FTS5 (or nothing long enough): LIKE only
        for kw in long_kws:
            where.append(f"{prefix}{_LIKE_CLAUSE}")
            params.append(_like_pattern(kw))
    for kw in short_kws:
        where.append(f"{prefix}{_LIKE_CLAUSE}")
        params.append(_like_pattern(kw))

    if source_filter:
        where.append(f"{prefix}source = ?")
        params.append(source_filter)

    kind_sql, kind_params = _kind_clause(kinds, prefix)
    if kind_sql:
        where.append(kind_sql)
        params.extend(kind_params)

    # FTS must drive the join. With a source filter SQLite otherwise sometimes
    # walks every file in that source and probes MATCH once per row (millions of
    # probes), instead of looking up matching rowids in the content table.
    from_sql = ("FROM files_fts CROSS JOIN files f ON f.id = files_fts.rowid"
                if use_match else "FROM files")
    return use_match, prefix, from_sql, " AND ".join(where), params


def counts_for(query: str | None, source_filter: str | None = None,
               cancelled=None, time_budget: float | None = None) -> tuple[dict | None, dict | None]:
    """Exact facets, or (None, None) when the optional interactive budget expires.

    Never present a partial scan as an exact count. The UI shows an em dash for
    unavailable facets and keeps all filters usable.
    """
    if time_budget is None:
        return _counts_for(query, source_filter, cancelled)
    deadline = time.monotonic() + time_budget

    def stop():
        return (cancelled and cancelled()) or time.monotonic() >= deadline

    if not (query or "").strip():
        # The file-type scan can exhaust the optional budget on a large index.
        # Finish the source count in the background and display it even then.
        sources = source_counts(cancelled=cancelled)
        if cancelled and cancelled():
            return None, None
        deadline = time.monotonic() + time_budget
        kinds = kind_counts(source_filter, cancelled=stop)
        return sources, None if stop() else kinds
    result = _counts_for(query, source_filter, stop)
    return (None, None) if stop() else result


def _counts_for(query: str | None, source_filter: str | None = None,
                cancelled=None) -> tuple[dict, dict]:
    """(source counts, kind counts) - index-wide, or within the current search.

    Every panel row answers "what would I see if I picked this?": source rows are
    counted with the current query but neither the source filter nor the file-type
    filter, file-type rows with the query and the selected source. (The source panel
    is a query facet, not a file-type facet — selecting a file type narrows the
    results list and the file-type rows, but not the source rows.) Choosing OneDrive
    never blanks out what Local or All actually hold.
    """
    q = (query or "").strip()
    if not q:
        sources = source_counts(cancelled=cancelled)
        if cancelled and cancelled():
            return {}, {}
        return sources, kind_counts(source_filter, cancelled=cancelled)
    # Facet counts: the source rows ignore the source filter (so selecting OneDrive
    # still shows what Local or All would return), the file-type rows honour it.
    # Facet counts: stream the matching rows and classify here. The old path went
    # through search_files(limit=200000), which materialised and sorted up to
    # 200k rows - the dominant cost on a multi-million-row index. Counting needs
    # no ordering, so this scans the match once and never holds it in memory.
    use_match, prefix, from_sql, where_sql, params = _search_filters(q)
    if not where_sql:
        return source_counts(cancelled=cancelled), kind_counts(source_filter,
                                                              cancelled=cancelled)
    lookup = {e: k for k, exts in KIND_EXTENSIONS.items() for e in exts}
    src_counts: dict = {}
    kind_counts_: dict = {"folder": 0}
    want = (source_filter or "").lower() or None
    conn = get_connection()
    if not conn:
        return {}, {}
    try:
        if cancelled:
            conn.set_progress_handler(lambda: int(bool(cancelled())), 1000)
        sql = (f"SELECT {prefix}source AS src, {prefix}is_dir AS is_dir, "
               f"{prefix}name AS name {from_sql} WHERE {where_sql}")
        for i, (src, is_dir, name) in enumerate(conn.execute(sql, params)):
            if cancelled and i % 1024 == 0 and cancelled():
                return {}, {}
            src = src or "local"
            src_counts[src] = src_counts.get(src, 0) + 1
            if want and src != want:
                continue
            if is_dir:
                kind_counts_["folder"] = kind_counts_.get("folder", 0) + 1
                continue
            base = str(name or "").rsplit(".", 1)
            kind = lookup.get(base[-1].lower() if len(base) == 2 else "", "other")
            kind_counts_[kind] = kind_counts_.get(kind, 0) + 1
    except Exception as exc:
        if cancelled and cancelled():
            return {}, {}
        log.debug("facet counts failed: %s", exc)
        return {}, {}
    finally:
        conn.close()
    return src_counts, kind_counts_


# ── Change log (what an incremental refresh added, updated or removed) ───────

def log_index_changes(entries: list) -> int:
    """Record (action, path, source) rows collected by an indexing run."""
    conn = get_connection()
    if not conn or not entries:
        return 0
    try:
        now = time.time()
        conn.executemany(
            "INSERT INTO index_log (ts, action, path, source) VALUES (?, ?, ?, ?)",
            [(now, a, p, s) for a, p, s in entries])
        conn.commit()
        return len(entries)
    except Exception as exc:
        log.debug("log_index_changes failed: %s", exc)
        return 0
    finally:
        conn.close()


def get_index_log(limit: int = 500) -> list:
    """Newest first: [{'ts', 'action', 'path', 'source'}]."""
    conn = get_connection()
    if not conn:
        return []
    try:
        rows = conn.execute(
            "SELECT ts, action, path, source FROM index_log ORDER BY id DESC LIMIT ?",
            (int(limit),)).fetchall()
        return [{"ts": r[0], "action": r[1], "path": r[2], "source": r[3] or ""}
                for r in rows]
    except Exception as exc:
        log.debug("get_index_log failed: %s", exc)
        return []
    finally:
        conn.close()


def clear_index_log() -> int:
    conn = get_connection()
    if not conn:
        return 0
    try:
        cur = conn.execute("DELETE FROM index_log")
        conn.commit()
        return cur.rowcount or 0
    except Exception as exc:
        log.debug("clear_index_log failed: %s", exc)
        return 0
    finally:
        conn.close()


def prune_index_log(max_rows: int = 5000, days: float = 30.0) -> None:
    """Keep the log useful and small: drop old rows and anything past the cap."""
    conn = get_connection()
    if not conn:
        return
    try:
        conn.execute("DELETE FROM index_log WHERE ts < ?", (time.time() - days * 86400,))
        conn.execute("DELETE FROM index_log WHERE id NOT IN "
                     "(SELECT id FROM index_log ORDER BY id DESC LIMIT ?)", (int(max_rows),))
        conn.commit()
    except Exception as exc:
        log.debug("prune_index_log failed: %s", exc)
    finally:
        conn.close()
