"""
Additional read-only search indexes and cross-database search.

The primary index (``database.DB_PATH``) remains owned by :mod:`database` and is
always writable. This module adds a small registry of *external* SQLite files,
kept beside the application data in ``search_indexes.json``, and a search layer
that queries the primary index plus every enabled external index without
merging or copying their records.

Design rules enforced here:

* External databases are opened read-only. No schema migration, rebuild, insert,
  update or delete ever runs against them.
* Nothing here installs a filesystem watcher or starts the indexer.
* A result carries its originating index id and display name. Identical paths or
  filenames from different indexes are preserved, never de-duplicated.
* Cross-index navigation is a real global merge: each database is asked for its
  first ``offset + limit + 1`` rows in the *same* global order, then the rows are
  merged and sliced. Concatenating independently paginated pages would be wrong.
* External rows may describe paths that are not reachable from this computer.
  ``resolve_row_path()`` checks the current user's access and applies only
  explicit, user-configured prefix mappings. It never invents a mapping.
"""
from __future__ import annotations

import json
import ntpath
import os
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid

import database
from applog import get_logger

log = get_logger("indexes")

PRIMARY_ID = "primary"
PRIMARY_NAME = "Primary index"
REGISTRY_FILENAME = "search_indexes.json"
REGISTRY_VERSION = 1

STATUS_AVAILABLE = "available"
STATUS_MISSING = "missing"
STATUS_UNAVAILABLE = "unavailable"
STATUS_CORRUPT = "corrupt"
STATUS_INCOMPATIBLE = "incompatible"
STATUS_UNCHECKED = "unchecked"

STATUS_LABELS = {
    STATUS_AVAILABLE: "Available",
    STATUS_MISSING: "File missing",
    STATUS_UNAVAILABLE: "Unavailable",
    STATUS_CORRUPT: "Corrupt database",
    STATUS_INCOMPATIBLE: "Incompatible schema",
    STATUS_UNCHECKED: "Not checked",
}

_REQUIRED_COLUMNS = {"name", "path", "size", "modified", "is_dir", "source"}
_ACCESS_UNCHECKED = "Not checked"
_ACCESS_AVAILABLE = "Available"
_ACCESS_AVAILABLE_MAPPED = "Available (mapped)"
_ACCESS_UNAVAILABLE = "Unavailable"

_registry_lock = threading.RLock()


# ── Registry file ─────────────────────────────────────────────────────────────

def registry_path() -> str:
    """The registry lives beside the primary index, never inside it."""
    return os.path.join(database.APP_DATA, REGISTRY_FILENAME)


def _clean_text(value, fallback: str = "") -> str:
    text = str(value or "").strip()
    return text or fallback


def _normalise_entry(item) -> dict | None:
    if not isinstance(item, dict):
        return None
    index_id = _clean_text(item.get("id"))
    path = _clean_text(item.get("path"))
    if not index_id or not path or index_id == PRIMARY_ID:
        return None
    mappings = []
    for mapping in item.get("path_mappings") or ():
        if not isinstance(mapping, dict):
            continue
        source = _clean_text(mapping.get("source"))
        target = _clean_text(mapping.get("target"))
        if source and target:
            mappings.append({"source": _norm_path(source), "target": _norm_path(target)})
    try:
        count = int(item.get("count") or 0)
    except (TypeError, ValueError):
        count = 0
    try:
        last_indexed = float(item.get("last_indexed") or 0) or None
    except (TypeError, ValueError):
        last_indexed = None
    try:
        added = float(item.get("added") or 0)
    except (TypeError, ValueError):
        added = 0.0
    try:
        checked_at = float(item.get("checked_at") or 0)
    except (TypeError, ValueError):
        checked_at = 0.0
    try:
        mtime = float(item.get("mtime") or 0)
    except (TypeError, ValueError):
        mtime = 0.0
    try:
        size = int(item.get("size") or 0)
    except (TypeError, ValueError):
        size = 0
    return {
        "id": index_id,
        "name": _clean_text(item.get("name"), os.path.basename(path) or "Search index"),
        "path": _norm_path(path),
        "enabled": bool(item.get("enabled", True)),
        "added": added,
        "count": count,
        "last_indexed": last_indexed,
        "status": _clean_text(item.get("status"), STATUS_UNCHECKED),
        "error": _clean_text(item.get("error")) or None,
        "checked_at": checked_at,
        "mtime": mtime,
        "size": size,
        "path_mappings": mappings,
    }


def _read_registry() -> list[dict]:
    path = registry_path()
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return []
    except Exception:
        log.exception("could not read the search-index registry; starting empty")
        return []
    items = data.get("indexes") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return []
    out = []
    seen = set()
    seen_paths = set()
    for item in items:
        entry = _normalise_entry(item)
        if entry is None or entry["id"] in seen:
            continue
        path_key = os.path.normcase(entry["path"])
        if path_key in seen_paths:
            continue
        seen.add(entry["id"])
        seen_paths.add(path_key)
        out.append(entry)
    return out


def _write_registry(entries: list[dict]) -> None:
    os.makedirs(database.APP_DATA, exist_ok=True)
    path = registry_path()
    tmp = f"{path}.{os.getpid()}.tmp"
    payload = {"version": REGISTRY_VERSION, "indexes": entries}
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _save_if_changed(before: list[dict], after: list[dict]) -> None:
    if before != after:
        _persist(after)


def _persist(entries: list[dict]) -> bool:
    try:
        _write_registry(entries)
        return True
    except Exception:
        log.exception("could not save the search-index registry")
        return False


# ── Windows path normalisation ────────────────────────────────────────────────

def _norm_path(path: str) -> str:
    """Normalise a Windows path without touching the filesystem."""
    text = str(path or "").strip().strip('"')
    if not text:
        return ""
    # ntpath is correct on Windows and keeps the same UNC/drive semantics in
    # tests running elsewhere.
    return ntpath.normpath(text)


def _normcase(path: str) -> str:
    return ntpath.normcase(_norm_path(path)).rstrip("\\/")


def _is_under(path: str, prefix: str) -> bool:
    p, q = _normcase(path), _normcase(prefix)
    if not p or not q:
        return False
    return p == q or p.startswith(q + "\\")


def _relative_to(path: str, prefix: str) -> str | None:
    """The relative tail of ``path`` under ``prefix``, or None outside it."""
    if not _is_under(path, prefix):
        return None
    normal_path = _norm_path(path)
    normal_prefix = _norm_path(prefix).rstrip("\\/")
    if not normal_path or not normal_prefix:
        return None
    rel = normal_path[len(normal_prefix):].lstrip("\\/")
    parts = [p for p in rel.split("\\") if p]
    # A normalised path cannot contain '..' under the prefix, but keep the
    # boundary explicit: mapping must never walk out of the chosen target.
    if any(part in ("..", ".") for part in parts):
        return None
    return rel


def _has_parent_traversal(path: str) -> bool:
    """True when the raw recorded path contains a '..' component.

    ``ntpath.normpath`` has UNC-specific behaviour that can silently swallow a
    parent traversal before the share; reject it explicitly so a mapping can
    never reinterpret such a path.
    """
    text = str(path or "").replace("/", "\\")
    return any(part == ".." for part in text.split("\\"))


def _mapping_target(mapping: dict, original: str) -> str | None:
    if _has_parent_traversal(original):
        return None
    source = _norm_path(mapping.get("source", ""))
    target_root = _norm_path(mapping.get("target", ""))
    rel = _relative_to(original, source)
    if rel is None or not target_root:
        return None
    target = _norm_path(ntpath.join(target_root, rel)) if rel else target_root
    if not _is_under(target, target_root):
        return None
    return target


def _match_mapping(mappings: list[dict], original: str) -> dict | None:
    best = None
    best_len = -1
    normal = _norm_path(original)
    for mapping in mappings or ():
        source = _norm_path(mapping.get("source", ""))
        if not source or not _is_under(normal, source):
            continue
        length = len(_normcase(source))
        if length > best_len:
            best, best_len = mapping, length
    return best


# ── Read-only connections ─────────────────────────────────────────────────────

def _uri_quote(text: str) -> str:
    """Percent-encode a Windows path for a SQLite ``file:`` URI.

    Kept local so that building a file URI does not require the ``urllib``
    package: the application imports only the standard library it needs.
    """
    safe = "/:._-~"
    out = []
    for ch in text:
        if ch.isascii() and (ch.isalnum() or ch in safe):
            out.append(ch)
        else:
            for byte in ch.encode("utf-8"):
                out.append(f"%{byte:02X}")
    return "".join(out)


def _file_uri(path: str) -> str:
    raw = os.path.abspath(os.path.expanduser(path)).replace("\\", "/")
    if raw.startswith("//"):
        return "file:" + _uri_quote(raw)
    return "file:///" + _uri_quote(raw.lstrip("/"))


class _ReadOnlyConnection(sqlite3.Connection):
    """A read-only connection that can clean up a temporary WAL copy on close."""

    _temp_dir: str | None = None

    def close(self):  # noqa: D401 - sqlite3 API
        try:
            super().close()
        finally:
            temp = self._temp_dir
            self._temp_dir = None
            if temp:
                shutil.rmtree(temp, ignore_errors=True)


def _connect_readonly(path: str, *, immutable: bool,
                      temp_dir: str | None = None) -> sqlite3.Connection:
    query = "mode=ro"
    if immutable:
        query += "&immutable=1"
    uri = _file_uri(path)
    sep = "&" if "?" in uri else "?"
    conn = sqlite3.connect(f"{uri}{sep}{query}", uri=True, timeout=10,
                           factory=_ReadOnlyConnection)
    try:
        conn.row_factory = sqlite3.Row
        conn._temp_dir = temp_dir
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA cache_size=-16000")
    except Exception:
        conn.close()
        raise
    return conn


def _copy_with_sidecars(path: str) -> tuple[str, str]:
    """Copy a live WAL database to a private temp folder for read-only access."""
    temp_dir = tempfile.mkdtemp(prefix="whereisit-index-")
    base = os.path.basename(path)
    target = os.path.join(temp_dir, base)
    try:
        for suffix in ("", "-wal", "-shm"):
            source = path + suffix
            if os.path.exists(source):
                shutil.copy2(source, target + suffix)
    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise
    return temp_dir, target


def open_readonly(path: str) -> sqlite3.Connection:
    """Open an external index read-only.

    A closed snapshot (the normal case) is opened with ``immutable=1`` so SQLite
    does not create ``-shm``/``-wal`` sidecars next to the imported file. If a
    live ``-wal`` file is present, a normal read-only connection is tried first
    so committed WAL frames are visible. If the snapshot folder itself is
    read-only, the database and its sidecars are copied to a private temporary
    folder and read there — the imported snapshot is never written to.
    """
    if os.path.exists(path + "-wal"):
        try:
            return _connect_readonly(path, immutable=False)
        except sqlite3.Error:
            temp_dir, copy_path = _copy_with_sidecars(path)
            try:
                return _connect_readonly(copy_path, immutable=False,
                                         temp_dir=temp_dir)
            except Exception:
                shutil.rmtree(temp_dir, ignore_errors=True)
                raise
    return _connect_readonly(path, immutable=True)


# ── Validation / metadata ─────────────────────────────────────────────────────

def _error_status(exc: Exception, path: str) -> str:
    if not os.path.exists(path):
        return STATUS_MISSING
    message = str(exc).lower()
    if any(part in message for part in ("not a database", "malformed", "corrupt")):
        return STATUS_CORRUPT
    if "no such table" in message or "no such column" in message:
        return STATUS_INCOMPATIBLE
    if any(part in message for part in ("unable to open", "access is denied",
                                        "permission", "disk i/o")):
        return STATUS_UNAVAILABLE
    return STATUS_CORRUPT


def _has_table(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name = ? LIMIT 1", (name,)
    ).fetchone() is not None


def _files_columns(conn: sqlite3.Connection) -> set[str]:
    return {str(row[1]) for row in conn.execute("PRAGMA table_info(files)")}


def probe_index(path: str) -> dict:
    """Validate a candidate database without writing to it.

    Returns a status dictionary. A caller accepts the index only when
    ``status == 'available'``.
    """
    path = _norm_path(path)
    result = {
        "status": STATUS_UNCHECKED,
        "error": None,
        "count": 0,
        "last_indexed": None,
        "has_fts": False,
        "mtime": 0.0,
        "size": 0,
    }
    if not path:
        result.update(status=STATUS_INCOMPATIBLE, error="No database file was chosen.")
        return result
    if not os.path.exists(path):
        result.update(status=STATUS_MISSING, error="The database file does not exist.")
        return result
    if not os.path.isfile(path):
        result.update(status=STATUS_INCOMPATIBLE, error="The chosen path is not a file.")
        return result
    try:
        stat = os.stat(path)
        result["mtime"] = float(stat.st_mtime)
        result["size"] = int(stat.st_size)
    except OSError as exc:
        result.update(status=STATUS_UNAVAILABLE, error=str(exc))
        return result

    try:
        conn = open_readonly(path)
    except Exception as exc:
        result.update(status=_error_status(exc, path),
                      error=f"{type(exc).__name__}: {exc}")
        return result
    try:
        try:
            check = conn.execute("PRAGMA quick_check(1)").fetchall()
        except sqlite3.Error as exc:
            result.update(status=_error_status(exc, path),
                          error=f"Integrity check failed: {exc}")
            return result
        messages = [str(row[0]) for row in check]
        if messages != ["ok"]:
            result.update(status=STATUS_CORRUPT,
                          error="; ".join(messages[:3]) or "Integrity check failed.")
            return result

        if not _has_table(conn, "files"):
            result.update(status=STATUS_INCOMPATIBLE,
                          error="The database has no 'files' table.")
            return result
        missing = _REQUIRED_COLUMNS - _files_columns(conn)
        if missing:
            result.update(
                status=STATUS_INCOMPATIBLE,
                error="Missing required column(s): " + ", ".join(sorted(missing)),
            )
            return result

        result["has_fts"] = _has_files_fts(conn)
        if result["has_fts"]:
            try:
                conn.execute("SELECT 1 FROM files_fts LIMIT 1").fetchone()
            except sqlite3.Error:
                # Presence of the table is not enough to trust it; LIKE still
                # searches the content table correctly.
                result["has_fts"] = False

        count = 0
        last_indexed = None
        if _has_table(conn, "locations"):
            row = conn.execute(
                "SELECT COALESCE(SUM(file_count), 0), MAX(last_indexed) FROM locations"
            ).fetchone()
            count = int(row[0] or 0)
            last_indexed = float(row[1] or 0) or None
            if not count:
                count = int(conn.execute("SELECT COUNT(*) FROM files").fetchone()[0])
        else:
            count = int(conn.execute("SELECT COUNT(*) FROM files").fetchone()[0])
        result.update(status=STATUS_AVAILABLE, error=None, count=count,
                      last_indexed=last_indexed)
        return result
    except Exception as exc:
        result.update(status=_error_status(exc, path),
                      error=f"{type(exc).__name__}: {exc}")
        return result
    finally:
        conn.close()


def _checked_entry(entry: dict, *, force: bool = False) -> dict:
    """Refresh one registry entry, probing only when the file may have changed."""
    path = entry.get("path", "")
    if not path or not os.path.exists(path):
        entry.update(status=STATUS_MISSING,
                     error="The database file does not exist.")
        return entry
    try:
        stat = os.stat(path)
    except OSError as exc:
        entry.update(status=STATUS_UNAVAILABLE, error=str(exc))
        return entry
    unchanged = (not force
                 and entry.get("status") == STATUS_AVAILABLE
                 and abs(float(entry.get("mtime") or 0) - stat.st_mtime) < 1e-7
                 and int(entry.get("size") or 0) == int(stat.st_size))
    if unchanged:
        return entry
    result = probe_index(path)
    entry.update({
        "status": result["status"],
        "error": result.get("error"),
        "count": int(result.get("count") or 0),
        "last_indexed": result.get("last_indexed"),
        "mtime": result.get("mtime") or 0,
        "size": result.get("size") or 0,
        "checked_at": time.time(),
    })
    return entry


_PROBE_FIELDS = ("status", "error", "count", "last_indexed", "mtime", "size",
                 "checked_at")


def refresh_index(index_id: str, *, force: bool = True) -> dict | None:
    """Re-open/re-validate one external index after its file was replaced."""
    if index_id == PRIMARY_ID:
        return primary_entry()
    entry = get_index(index_id)
    if not entry:
        return None
    # The integrity scan can be slow on a large snapshot; never hold the registry
    # lock while it runs, or a search would wait behind a Settings refresh.
    _checked_entry(entry, force=force)
    with _registry_lock:
        entries = _read_registry()
        for current in entries:
            if current["id"] == index_id:
                current.update({key: entry.get(key) for key in _PROBE_FIELDS})
                _persist(entries)
                return dict(current)
    return None


# ── Registry operations ───────────────────────────────────────────────────────

def primary_entry() -> dict:
    return {
        "id": PRIMARY_ID,
        "name": PRIMARY_NAME,
        "path": database.DB_PATH,
        "enabled": True,
        "primary": True,
        "status": STATUS_AVAILABLE,
        "error": None,
        "count": 0,
        "last_indexed": None,
        "checked_at": 0,
        "path_mappings": [],
    }


def load_indexes() -> list[dict]:
    with _registry_lock:
        return _read_registry()


def get_index(index_id: str) -> dict | None:
    if index_id == PRIMARY_ID:
        return primary_entry()
    for entry in load_indexes():
        if entry["id"] == index_id:
            return entry
    return None


def list_indexes(*, refresh: bool = False) -> list[dict]:
    """Primary first, then every registered external index."""
    entries = load_indexes()
    if refresh:
        probed = [dict(entry) for entry in entries]
        for entry in probed:
            _checked_entry(entry, force=False)
        # Merge only the probe fields back: an add/remove/rename/enable that
        # happened while a snapshot was being checked must not be undone.
        with _registry_lock:
            current = _read_registry()
            by_id = {entry["id"]: entry for entry in current}
            for entry in probed:
                target = by_id.get(entry["id"])
                if target is not None:
                    target.update({key: entry.get(key) for key in _PROBE_FIELDS})
            _save_if_changed(current, list(by_id.values()))
        entries = [by_id[entry["id"]] for entry in entries if entry["id"] in by_id]
    primary = primary_entry()
    try:
        primary["count"] = int(database.get_total_count(allow_scan=False))
        row = None
        conn = database.get_connection()
        try:
            row = conn.execute("SELECT MAX(last_indexed) FROM locations").fetchone()
        finally:
            conn.close()
        primary["last_indexed"] = float(row[0] or 0) if row and row[0] else None
    except Exception:
        log.debug("could not read primary index metadata", exc_info=True)
    return [primary] + [dict(entry) for entry in entries]


def add_index(path: str, name: str = "") -> tuple[dict | None, str | None]:
    """Validate and register an external index. The file is never modified."""
    path = _norm_path(path)
    if not path:
        return None, "Choose an existing SQLite database file."
    if os.path.normcase(path) == os.path.normcase(_norm_path(database.DB_PATH)):
        return None, "That file is the primary index and is always available."
    display = _clean_text(name, os.path.splitext(os.path.basename(path))[0])
    if len(display) > 80:
        display = display[:80].rstrip()
    result = probe_index(path)
    if result["status"] != STATUS_AVAILABLE:
        label = STATUS_LABELS.get(result["status"], result["status"])
        detail = f": {result['error']}" if result.get("error") else ""
        return None, f"{label}{detail}"
    with _registry_lock:
        entries = _read_registry()
        if any(os.path.normcase(entry["path"]) == os.path.normcase(path)
               for entry in entries):
            return None, "That database is already registered."
        entry = {
            "id": uuid.uuid4().hex[:12],
            "name": display,
            "path": path,
            "enabled": True,
            "added": time.time(),
            "count": int(result.get("count") or 0),
            "last_indexed": result.get("last_indexed"),
            "status": result["status"],
            "error": None,
            "checked_at": time.time(),
            "mtime": result.get("mtime") or 0,
            "size": result.get("size") or 0,
            "path_mappings": [],
        }
        entries.append(entry)
        if not _persist(entries):
            return None, "The registry could not be saved."
    log.info("registered external search index %s (%s)", display, path)
    return dict(entry), None


def remove_index(index_id: str) -> bool:
    """Forget an index. The underlying file is left untouched."""
    if index_id == PRIMARY_ID:
        return False
    with _registry_lock:
        entries = _read_registry()
        keep = [entry for entry in entries if entry["id"] != index_id]
        if len(keep) == len(entries):
            return False
        if not _persist(keep):
            return False
    log.info("removed external search index %s", index_id)
    return True


def set_enabled(index_id: str, enabled: bool) -> bool:
    if index_id == PRIMARY_ID:
        return False
    with _registry_lock:
        entries = _read_registry()
        found = False
        for entry in entries:
            if entry["id"] == index_id:
                entry["enabled"] = bool(enabled)
                found = True
                break
        if found:
            return _persist(entries)
        return found


def rename_index(index_id: str, name: str) -> bool:
    if index_id == PRIMARY_ID:
        return False
    display = _clean_text(name)
    if not display:
        return False
    with _registry_lock:
        entries = _read_registry()
        found = False
        for entry in entries:
            if entry["id"] == index_id:
                entry["name"] = display[:80].rstrip()
                found = True
                break
        if found:
            return _persist(entries)
        return found


def enabled_indexes() -> list[dict]:
    return [primary_entry()] + [entry for entry in load_indexes() if entry["enabled"]]


def has_external_indexes() -> bool:
    return bool(load_indexes())


def has_enabled_external_indexes() -> bool:
    return any(entry["enabled"] for entry in load_indexes())


def filter_rows(primary_count: int | None = None) -> list[tuple]:
    """Sidebar rows: (label, key, count) for the index-origin filter."""
    externals = [entry for entry in load_indexes() if entry["enabled"]]
    if not externals:
        return []
    rows = []
    counts = [primary_count] + [entry.get("count") for entry in externals]
    total = sum(int(c or 0) for c in counts) if all(c is not None for c in counts) else None
    rows.append(("All indexes", "all", total))
    rows.append((PRIMARY_NAME, PRIMARY_ID, primary_count))
    for entry in externals:
        rows.append((entry["name"], entry["id"], entry.get("count")))
    return rows

# ── Path mappings ─────────────────────────────────────────────────────────────


def set_mappings(index_id: str, mappings: list[dict]) -> bool:
    if index_id == PRIMARY_ID:
        return False
    cleaned = []
    for mapping in mappings or ():
        if not isinstance(mapping, dict):
            continue
        source = _norm_path(mapping.get("source", ""))
        target = _norm_path(mapping.get("target", ""))
        if source and target and source != target:
            cleaned.append({"source": source, "target": target})
    with _registry_lock:
        entries = _read_registry()
        found = False
        for entry in entries:
            if entry["id"] == index_id:
                entry["path_mappings"] = cleaned
                found = True
                break
        if found:
            return _persist(entries)
        return found


def get_mappings(index_id: str) -> list[dict]:
    entry = get_index(index_id)
    return list(entry.get("path_mappings") or ()) if entry else []


def _empty_resolution(index_id: str, original: str) -> dict:
    return {
        "index_id": index_id,
        "status": STATUS_UNCHECKED,
        "path": original,
        "original_path": original,
        "mapped": False,
        "reason": None,
    }


def resolve_path(index_id: str, original_path: str) -> dict:
    """Check whether an indexed path is accessible to the current user.

    Only explicit prefix mappings stored in the registry are considered. The
    original path wins when it is reachable; otherwise the mapping result is
    checked. Nothing here writes to any index or network location.
    """
    original = _norm_path(original_path)
    result = _empty_resolution(index_id or PRIMARY_ID, original)
    if not original:
        result.update(status=STATUS_UNAVAILABLE, reason="The index has no path for this item.")
        return result
    if _has_parent_traversal(original_path):
        result.update(
            status=STATUS_UNAVAILABLE,
            reason="The recorded path contains a parent traversal and was not mapped.",
        )
        return result
    try:
        if os.path.exists(original):
            result.update(status=STATUS_AVAILABLE)
            return result
    except OSError:
        pass

    if index_id in (None, "", PRIMARY_ID):
        result.update(status=STATUS_UNAVAILABLE,
                      reason="The original path is not accessible from this computer.")
        return result

    entry = get_index(index_id)
    if not entry:
        result.update(status=STATUS_UNAVAILABLE,
                      reason="This search index is no longer registered.")
        return result
    mapping = _match_mapping(entry.get("path_mappings") or (), original)
    if mapping:
        target = _mapping_target(mapping, original)
        if not target:
            result.update(status=STATUS_UNAVAILABLE,
                          reason="The configured path mapping is not valid for this item.")
            return result
        result.update(path=target, mapped=True)
        try:
            if os.path.exists(target):
                result.update(status=STATUS_AVAILABLE)
                return result
        except OSError:
            pass
        result.update(
            status=STATUS_UNAVAILABLE,
            reason=f"The mapped path is not accessible: {target}",
        )
        return result

    result.update(
        status=STATUS_UNAVAILABLE,
        reason=("The original path is not accessible from this computer. "
                "Add or update a path mapping in Settings > Search Indexes."),
    )
    return result


def resolve_row_path(row: dict) -> dict:
    return resolve_path(row.get("index_id") or PRIMARY_ID, row.get("path", ""))


def access_text(result: dict | None) -> str:
    if not result:
        return _ACCESS_UNCHECKED
    status = result.get("status")
    if status == STATUS_AVAILABLE:
        return _ACCESS_AVAILABLE_MAPPED if result.get("mapped") else _ACCESS_AVAILABLE
    if status in (STATUS_MISSING, STATUS_UNAVAILABLE, STATUS_CORRUPT,
                  STATUS_INCOMPATIBLE):
        return _ACCESS_UNAVAILABLE
    return _ACCESS_UNCHECKED


# ── Search query building ─────────────────────────────────────────────────────

class _Cancelled(Exception):
    pass


def _targets(index_ids=None) -> list[dict]:
    targets = enabled_indexes()
    if index_ids:
        wanted = {index_ids} if isinstance(index_ids, str) else set(index_ids)
        return [target for target in targets if target["id"] in wanted]
    return targets


def _has_files_fts(conn: sqlite3.Connection) -> bool:
    try:
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE name = 'files_fts' AND type = 'table' "
            "LIMIT 1"
        ).fetchone()
        return bool(row and "USING FTS5" in (row[0] or "").upper())
    except sqlite3.Error:
        return False


def _filters(query: str, source_filter: str | None = None, kinds=None,
             *, has_fts: bool = False):
    """(use_match, prefix, from_sql, where_sql, params) for one database."""
    keywords = (query or "").split()
    min_chars = database._FTS_MIN_CHARS
    long_kws = [kw for kw in keywords if len(kw) >= min_chars]
    short_kws = [kw for kw in keywords if len(kw) < min_chars]
    use_match = bool(has_fts and long_kws)
    prefix = "f." if use_match else ""
    where: list[str] = []
    params: list = []

    if use_match:
        where.append("files_fts MATCH ?")
        params.append(database._fts5_keyword_query(long_kws))
    else:
        for kw in long_kws + short_kws:
            where.append(f"{prefix}{database._LIKE_CLAUSE}")
            params.append(database._like_pattern(kw))
    if use_match:
        for kw in short_kws:
            where.append(f"{prefix}{database._LIKE_CLAUSE}")
            params.append(database._like_pattern(kw))

    if source_filter:
        where.append(f"{prefix}source = ?")
        params.append(source_filter)

    kind_sql, kind_params = database._kind_clause(kinds, prefix)
    if kind_sql:
        where.append(kind_sql)
        params.extend(kind_params)

    from_sql = ("FROM files_fts CROSS JOIN files f ON f.id = files_fts.rowid"
                if use_match else "FROM files")
    return use_match, prefix, from_sql, " AND ".join(where), params


def _select_sql(use_match: bool) -> str:
    if use_match:
        return ("SELECT f.name, f.path, f.size, f.modified, f.is_dir, f.source, "
                "f.rowid AS _rowid")
    return "SELECT name, path, size, modified, is_dir, source, rowid AS _rowid"


def _order_sql(use_match: bool, query: str, order_by: str | None,
               reverse: bool, *, browsing: bool):
    """SQL order plus its parameters, using the same keys as the Python merge."""
    prefix = "f." if use_match else ""
    if order_by in database._ORDER_COLUMNS:
        direction = "DESC" if reverse else "ASC"
        return (
            f"ORDER BY {prefix}{database._ORDER_COLUMNS[order_by]} {direction}, "
            f"{prefix}name COLLATE NOCASE ASC, {prefix}path COLLATE NOCASE ASC, "
            f"{prefix}rowid ASC"
        ), []
    if query and not browsing:
        keywords = query.split()
        if keywords:
            scores = " + ".join(
                [f"instr(lower({prefix}name), lower(?))"] * len(keywords)
            )
            return (
                f"ORDER BY ({scores}) ASC, length({prefix}name) ASC, "
                f"{prefix}name COLLATE NOCASE ASC, {prefix}path COLLATE NOCASE ASC, "
                f"{prefix}rowid ASC"
            ), list(keywords)
    return (
        f"ORDER BY {prefix}modified DESC, {prefix}name COLLATE NOCASE ASC, "
        f"{prefix}path COLLATE NOCASE ASC, {prefix}rowid ASC"
    ), []


def _row_key(row: dict) -> tuple:
    return (_sqlite_nocase(row.get("name")), _sqlite_nocase(row.get("path")))


def _sqlite_nocase(text) -> str:
    """Mirror SQLite's NOCASE/lower() for ASCII, which is what the SQL uses."""
    return "".join(chr(ord(ch) + 32) if "A" <= ch <= "Z" else ch
                   for ch in str(text or ""))


def _relevance_key(row: dict, keywords: list[str]) -> tuple:
    name = _sqlite_nocase(row.get("name"))
    score = 0
    for keyword in keywords:
        position = name.find(_sqlite_nocase(keyword))
        # Every keyword is required by the filters; the fallback keeps a
        # malformed row deterministic instead of dropping it.
        score += position + 1 if position >= 0 else len(name) + 2
    return (score, len(name)) + _row_key(row)


def _merge(rows: list[dict], query: str, order_by: str | None,
           reverse: bool, *, browsing: bool) -> list[dict]:
    """Global order for rows already fetched in the same per-database order."""
    def tie(row):
        name, path = _row_key(row)
        return (name, path, int(row.get("_index_order") or 0),
                int(row.get("_rowid") or 0))

    if order_by in database._ORDER_COLUMNS:
        column = order_by

        def value(row):
            v = row.get(column)
            if column in ("size", "modified"):
                try:
                    return float(v or 0)
                except (TypeError, ValueError):
                    return 0.0
            return _sqlite_nocase(v)

        rows.sort(key=tie)
        rows.sort(key=value, reverse=reverse)
        return rows
    if query and not browsing:
        keywords = query.split()
        rows.sort(key=lambda row: (_relevance_key(row, keywords),) + tie(row))
        return rows
    rows.sort(key=tie)
    rows.sort(key=lambda row: float(row.get("modified") or 0), reverse=True)
    return rows


def _annotate(rows, target: dict, order: int) -> None:
    for row in rows:
        row["index_id"] = target["id"]
        row["index_name"] = target["name"]
        row["index_external"] = target["id"] != PRIMARY_ID
        row["index_path"] = target.get("path", "")
        row["index_order"] = order
        row["access_status"] = STATUS_UNCHECKED
        row["access_text"] = _ACCESS_UNCHECKED
        row["resolved_path"] = None
        row["access_reason"] = None


def folder_summary(index_id: str, path: str) -> tuple[int, int]:
    """Use the same index as the result, even for identical folder paths."""
    if not index_id or index_id == PRIMARY_ID:
        return database.folder_summary(path)
    target = get_index(index_id)
    if not target or not target["enabled"]:
        raise LookupError("Index is no longer enabled")
    conn = open_readonly(target["path"])
    try:
        return database.query_folder_summary(conn, path)
    finally:
        conn.close()


def _query_one(target: dict, index_order: int, query: str, fetch_n: int,
               source_filter: str | None, order_by: str | None, reverse: bool,
               kinds, exact_total: bool, cancelled, *, browsing: bool):
    """Top ``fetch_n`` rows from one index, plus an optional exact count."""
    primary = target["id"] == PRIMARY_ID
    if primary:
        conn = database.get_connection()
        has_fts = bool(database.using_fts5() and _has_files_fts(conn))
    else:
        conn = open_readonly(target["path"])
        has_fts = _has_files_fts(conn)
    try:
        if cancelled:
            conn.set_progress_handler(lambda: int(bool(cancelled())), 1000)
        use_match, prefix, from_sql, where_sql, params = _filters(
            query, source_filter, kinds, has_fts=has_fts)
        where = f" WHERE {where_sql}" if where_sql else ""
        count = None
        if exact_total:
            count = int(conn.execute(
                f"SELECT COUNT(*) {from_sql}{where}", params
            ).fetchone()[0])
        order_sql, order_params = _order_sql(
            use_match, query, order_by, reverse, browsing=browsing)
        rows = conn.execute(
            f"{_select_sql(use_match)} {from_sql}{where} {order_sql} LIMIT ?",
            (*params, *order_params, int(fetch_n)),
        ).fetchall()
        out = [dict(row) for row in rows]
        _annotate(out, target, index_order)
        return out, count
    except sqlite3.OperationalError as exc:
        if cancelled and cancelled():
            raise _Cancelled() from exc
        raise
    finally:
        conn.close()


def _empty_result(error: str | None = None) -> dict:
    return {"rows": [], "total": 0, "total_exact": True, "has_more": False,
            "error": error, "warnings": []}


def _multi_search(query: str, limit: int, offset: int, source_filter,
                  order_by, reverse, kinds, cancelled, exact_total, index_ids,
                  *, browsing: bool) -> dict:
    out = _empty_result()
    targets = _targets(index_ids)
    limit = max(1, int(limit))
    offset = max(0, int(offset))
    fetch_n = offset + limit + 1
    all_rows: list[dict] = []
    total = 0
    warnings: list[str] = []

    for order, target in enumerate(targets):
        if cancelled:
            if cancelled():
                return out
        try:
            rows, count = _query_one(
                target, order, query, fetch_n, source_filter, order_by,
                reverse, kinds, exact_total, cancelled, browsing=browsing)
        except _Cancelled:
            return out
        except Exception as exc:
            if target["id"] == PRIMARY_ID:
                out["error"] = f"{type(exc).__name__}: {exc}"
                return out
            message = f"{target['name']}: {type(exc).__name__}: {exc}"
            warnings.append(message)
            log.warning("search index unavailable (%s): %s", target.get("path"), exc)
            continue
        all_rows.extend(rows)
        if count is not None:
            total += count

    merged = _merge(all_rows, query, order_by, reverse, browsing=browsing)
    page = merged[offset:offset + limit]
    has_more = len(merged) > offset + limit
    out["rows"] = page
    out["has_more"] = has_more
    if exact_total and not warnings:
        out["total"] = total
        out["total_exact"] = True
    else:
        # Keep an honest lower bound and leave room for the "Load more" control:
        # the UI compares rows shown against this value. An unavailable index
        # means the total is unknown even when the caller asked for an exact one.
        out["total"] = offset + len(page) + (1 if has_more else 0)
        out["total_exact"] = not has_more and not warnings
    out["warnings"] = warnings
    return out


def search_files(query: str, limit: int = 500, offset: int = 0,
                 source_filter: str | None = None, order_by: str | None = None,
                 reverse: bool = False, kinds=None, cancelled=None,
                 exact_total: bool = True, index_ids=None) -> dict:
    """Search every enabled index, preserving the existing single-index path."""
    query = (query or "").strip()
    if not query:
        return _empty_result()
    targets = _targets(index_ids)
    if len(targets) == 1 and targets[0]["id"] == PRIMARY_ID:
        out = database.search_files(
            query, limit=limit, offset=offset, source_filter=source_filter,
            order_by=order_by, reverse=reverse, kinds=kinds,
            cancelled=cancelled, exact_total=exact_total)
        _annotate(out["rows"], targets[0], 0)
        out.setdefault("warnings", [])
        return out
    return _multi_search(query, limit, offset, source_filter, order_by, reverse,
                         kinds, cancelled, exact_total, index_ids, browsing=False)


def recent_files(limit: int = 200, source_filter: str | None = None,
                 kinds=None, offset: int = 0, order_by: str | None = None,
                 reverse: bool = False, cancelled=None, exact_total: bool = True,
                 index_ids=None) -> dict:
    """The Recents view across indexes (no query required)."""
    targets = _targets(index_ids)
    if len(targets) == 1 and targets[0]["id"] == PRIMARY_ID:
        out = database.recent_files(
            limit=limit, source_filter=source_filter, kinds=kinds, offset=offset,
            order_by=order_by, reverse=reverse, cancelled=cancelled,
            exact_total=exact_total)
        _annotate(out["rows"], targets[0], 0)
        out.setdefault("warnings", [])
        return out
    return _multi_search("", limit, offset, source_filter, order_by, reverse,
                         kinds, cancelled, exact_total, index_ids, browsing=True)


# ── Facet counts across indexes ───────────────────────────────────────────────

def _counts_one(target: dict, query: str, source_filter: str | None,
                cancelled) -> tuple[dict, dict]:
    primary = target["id"] == PRIMARY_ID
    if primary:
        conn = database.get_connection()
        has_fts = bool(database.using_fts5() and _has_files_fts(conn))
    else:
        conn = open_readonly(target["path"])
        has_fts = _has_files_fts(conn)
    lookup = {e: k for k, exts in database.KIND_EXTENSIONS.items() for e in exts}
    try:
        if cancelled:
            conn.set_progress_handler(lambda: int(bool(cancelled())), 1000)
        if not query:
            sources = {}
            for row in conn.execute("SELECT source, COUNT(*) FROM files GROUP BY source"):
                sources[(row[0] or "local")] = int(row[1])
            kinds = {"folder": 0}
            sql = "SELECT is_dir, name FROM files"
            params: tuple = ()
            if source_filter:
                sql += " WHERE source = ?"
                params = (source_filter,)
            for is_dir, name in conn.execute(sql, params):
                if cancelled and cancelled():
                    raise _Cancelled()
                if int(is_dir or 0):
                    kinds["folder"] += 1
                    continue
                base = str(name or "").rsplit(".", 1)
                kind = lookup.get(base[-1].lower() if len(base) == 2 else "", "other")
                kinds[kind] = kinds.get(kind, 0) + 1
            return sources, kinds

        use_match, prefix, from_sql, where_sql, params = _filters(
            query, source_filter=None, kinds=None, has_fts=has_fts)
        sql = (f"SELECT {prefix}source AS src, {prefix}is_dir AS is_dir, "
               f"{prefix}name AS name {from_sql}")
        if where_sql:
            sql += f" WHERE {where_sql}"
        sources, kinds = {}, {"folder": 0}
        want = (source_filter or "").lower() or None
        for i, row in enumerate(conn.execute(sql, params)):
            if cancelled and i % 1024 == 0 and cancelled():
                raise _Cancelled()
            src = row[0] or "local"
            sources[src] = sources.get(src, 0) + 1
            if want and src != want:
                continue
            if int(row[1] or 0):
                kinds["folder"] += 1
                continue
            base = str(row[2] or "").rsplit(".", 1)
            kind = lookup.get(base[-1].lower() if len(base) == 2 else "", "other")
            kinds[kind] = kinds.get(kind, 0) + 1
        return sources, kinds
    except sqlite3.OperationalError as exc:
        if cancelled and cancelled():
            raise _Cancelled() from exc
        raise
    finally:
        conn.close()


def counts_for(query: str | None, source_filter: str | None = None,
               cancelled=None, time_budget: float | None = None,
               index_ids=None) -> tuple[dict | None, dict | None]:
    """Source/file-type facets summed across the searched indexes."""
    targets = _targets(index_ids)
    if len(targets) == 1 and targets[0]["id"] == PRIMARY_ID:
        return database.counts_for(query, source_filter, cancelled=cancelled,
                                   time_budget=time_budget)
    deadline = time.monotonic() + time_budget if time_budget is not None else None

    def stop():
        return bool((cancelled and cancelled())
                    or (deadline is not None and time.monotonic() >= deadline))

    q = (query or "").strip()
    source_total: dict = {}
    kind_total: dict = {}
    for target in targets:
        if stop():
            return None, None
        try:
            sources, kinds = _counts_one(target, q, source_filter, stop)
        except _Cancelled:
            return None, None
        except Exception as exc:
            if target["id"] == PRIMARY_ID:
                log.exception("facet counts failed for the primary index")
                return {}, {}
            log.warning("facet counts skipped for %s: %s", target["name"], exc)
            continue
        for key, value in sources.items():
            source_total[key] = source_total.get(key, 0) + int(value)
        for key, value in kinds.items():
            kind_total[key] = kind_total.get(key, 0) + int(value)
    if stop():
        return None, None
    return source_total, kind_total
