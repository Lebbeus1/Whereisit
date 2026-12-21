"""Standalone checks for additional read-only search indexes.

Synthetic SQLite files only: no real Whereisit index, no real project data and no network
access are required. Run with ``python -X utf8 test_multi_index.py``.
"""
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

DATA = os.path.join(tempfile.gettempdir(), "wii_multi_index_test")
import database  # noqa: E402
import indexes  # noqa: E402

FAIL = []


def check(name, got, want):
    ok = got == want
    print(f"  {'PASS' if ok else 'FAIL'}  {name}: got {got!r}, want {want!r}")
    if not ok:
        FAIL.append(name)


def ok(name, condition, detail=""):
    print(f"  {'PASS' if condition else 'FAIL'}  {name}"
          + (f": {detail}" if detail and not condition else ""))
    if not condition:
        FAIL.append(name)


def fresh_scenario(name):
    root = os.path.join(DATA, name)
    if os.path.isdir(root):
        shutil.rmtree(root, ignore_errors=True)
    os.makedirs(root, exist_ok=True)
    database.APP_DATA = root
    database.DB_PATH = os.path.join(root, "index.db")
    database.LOCATIONS_MIRROR = os.path.join(root, "locations.json")
    database.init_db()
    return root


def add_location(count, path="C:\\primary"):
    conn = database.get_connection()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO locations(path, type, enabled, last_indexed, file_count) "
            "VALUES (?, 'local', 1, ?, ?)", (path, time.time(), int(count)))
        conn.commit()
    finally:
        conn.close()


def seed_primary(rows):
    """rows: (name, path, size, modified, is_dir, source)"""
    database.bulk_insert([
        (name, path, size, modified, is_dir,
         os.path.dirname(path).replace("/", "\\"), source)
        for (name, path, size, modified, is_dir, source) in rows
    ])
    add_location(len(rows))


def make_index(path, rows, *, fts=True, wal=False, locations=True):
    """Write a current-layout Whereisit index without opening the primary."""
    conn = sqlite3.connect(path)
    try:
        if wal:
            conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("""
            CREATE TABLE files (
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
        """)
        conn.execute("CREATE INDEX files_parent ON files(parent, drive)")
        if locations:
            conn.execute("""
                CREATE TABLE locations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    path TEXT NOT NULL UNIQUE,
                    type TEXT DEFAULT 'local',
                    enabled INTEGER DEFAULT 1,
                    last_indexed REAL DEFAULT 0,
                    file_count INTEGER DEFAULT 0
                )
            """)
            conn.execute(
                "INSERT INTO locations(path, type, enabled, last_indexed, file_count) "
                "VALUES ('\\\\server\\share', 'network', 1, ?, ?)",
                (time.time(), len(rows)))
        if fts:
            conn.execute("""
                CREATE VIRTUAL TABLE files_fts USING fts5(
                    name, content='files', content_rowid='id', tokenize='trigram'
                )
            """)
            conn.execute("""
                CREATE TRIGGER files_fts_ai AFTER INSERT ON files BEGIN
                    INSERT INTO files_fts(rowid, name) VALUES (new.id, new.name);
                END
            """)
            conn.execute("""
                CREATE TRIGGER files_fts_ad AFTER DELETE ON files BEGIN
                    INSERT INTO files_fts(files_fts, rowid, name)
                    VALUES ('delete', old.id, old.name);
                END
            """)
        conn.executemany(
            "INSERT INTO files (name, path, parent, size, modified, is_dir, drive, source) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [(name, path, os.path.dirname(path), size, modified, is_dir,
              os.path.dirname(path), source)
             for (name, path, size, modified, is_dir, source) in rows])
        conn.commit()
        if wal:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()
    return path


def digest(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def row_names(out):
    return [row["name"] for row in out["rows"]]


def row_origins(out):
    return [(row["name"], row["index_name"]) for row in out["rows"]]


print("\n== 1. existing single-index search is unchanged ==")
fresh_scenario("single")
seed_primary([
    (f"Quarterly_Report_{i:02d}.docx", f"C:/primary/Quarterly_Report_{i:02d}.docx",
     100 + i, 1000 + i, 0, "local") for i in range(25)
])
base = database.search_files("report", limit=5, offset=0, order_by="name",
                             exact_total=True)
single = indexes.search_files("report", limit=5, offset=0, order_by="name",
                              exact_total=True)
check("same rows", [(r["name"], r["path"]) for r in single["rows"]],
      [(r["name"], r["path"]) for r in base["rows"]])
check("same total", single["total"], base["total"])
check("primary annotation", {r["index_id"] for r in single["rows"]}, {"primary"})
check("no warning", single["warnings"], [])
check("no external indexes", indexes.has_external_indexes(), False)
recent = indexes.recent_files(limit=3, exact_total=True)
check("recents still work", len(recent["rows"]), 3)

print("\n== 2. register a valid secondary index ==")
root = fresh_scenario("register")
seed_primary([("primary_note.txt", "C:/primary/primary_note.txt", 1, 10, 0, "local")])
ext_path = make_index(os.path.join(root, "example.db"), [
    ("inventory_alpha.csv", "\\\\server\\share\\Example\\inventory_alpha.csv",
     20, 20, 0, "network"),
    ("inventory_beta.xml", "\\\\server\\share\\Example\\inventory_beta.xml",
     30, 30, 0, "network"),
])
entry, error = indexes.add_index(ext_path, "Example Inventory")
check("accepted", error, None)
check("friendly name", entry and entry["name"], "Example Inventory")
check("read-only preview uses snapshot", indexes.folder_summary(
    entry["id"], r"\\server\share\Example"), (2, 50))
check("registry exists", os.path.exists(indexes.registry_path()), True)
with open(indexes.registry_path(), encoding="utf-8") as fh:
    saved = json.load(fh)
check("registry stores one index", len(saved["indexes"]), 1)
listed = indexes.list_indexes()
check("primary is first", [e["id"] for e in listed][:1], ["primary"])
check("secondary metadata", [e["name"] for e in listed][1], "Example Inventory")
check("record count", [e["count"] for e in listed][1], 2)
check("status", [e["status"] for e in listed][1], "available")
check("enabled", [e["enabled"] for e in listed][1], True)

print("\n== 3. search across primary and secondary ==")
seed_primary([("shared_report.docx", "C:/primary/shared_report.docx", 1, 10, 0, "local")])
out = indexes.search_files("inventory", exact_total=True)
check("secondary rows found", {r["name"] for r in out["rows"]},
      {"inventory_alpha.csv", "inventory_beta.xml"})
check("origins marked", {r["index_name"] for r in out["rows"]}, {"Example Inventory"})
check("external flag", {r["index_external"] for r in out["rows"]}, {True})
out = indexes.search_files("report", exact_total=True)
check("both databases searched", out["total"], 1)
check("primary row still annotated", {r["index_name"] for r in out["rows"]},
      {"Primary index"})

print("\n== 4. global ordering and pagination ==")
fresh_scenario("folder-boundaries")
seed_primary([
    ("one", r"C:\a_%\one", 12, 1, 0, "local"),
    ("two", "C:/a_%/nested/two", 15, 1, 0, "local"),
    ("other", r"C:\a_% backup\other", 18, 1, 0, "local"),
    ("wild", r"C:\abc\wild", 19, 1, 0, "local"),
])
check("folder boundary and literal wildcard characters",
      indexes.folder_summary("primary", r"C:\a_%"), (2, 27))
root = fresh_scenario("paging")
primary_rows = [
    (f"item_{i:02d}.txt", f"C:/primary/item_{i:02d}.txt", 100 + i, 500 - i, 0, "local")
    for i in range(0, 20, 2)
]
secondary_rows = [
    (f"item_{i:02d}.txt", f"\\\\server\\share\\item_{i:02d}.txt", 100 + i, 500 - i, 0, "network")
    for i in range(1, 20, 2)
]
seed_primary(primary_rows)
ext_path = make_index(os.path.join(root, "other.db"), secondary_rows)
entry, error = indexes.add_index(ext_path, "Other")
check("registered for paging", error, None)
pages = [indexes.search_files("item_", limit=4, offset=off, exact_total=True)
         for off in (0, 4, 8, 12, 16)]
names = [name for page in pages for name in row_names(page)]
check("global name order", names, [f"item_{i:02d}.txt" for i in range(20)])
check("no duplicate rows across pages", len(names), len(set(names)))
check("same exact total on every page", {p["total"] for p in pages}, {20})
pages_rev = [indexes.search_files("item_", limit=4, offset=off, order_by="name",
                                  reverse=True, exact_total=True)
             for off in (0, 4, 8, 12, 16)]
rev_names = [name for page in pages_rev for name in row_names(page)]
check("global descending order", rev_names,
      [f"item_{i:02d}.txt" for i in range(19, -1, -1)])
modified = indexes.search_files("item_", limit=20, order_by="modified",
                                reverse=False, exact_total=True)
check("global modified order", row_names(modified),
      [f"item_{i:02d}.txt" for i in range(19, -1, -1)])
out = indexes.search_files("item_", limit=4, offset=0, exact_total=False)
check("lookahead reports more", out["has_more"], True)
check("lookahead total stays a lower bound", out["total_exact"], False)

print("\n== 5. source and index-origin filters ==")
root = fresh_scenario("filters")
seed_primary([
    ("local_report.txt", "C:/primary/local_report.txt", 1, 10, 0, "local"),
    ("net_report.txt", "\\\\server\\share\\net_report.txt", 2, 11, 0, "network"),
])
ext_path = make_index(os.path.join(root, "sources.db"), [
    ("cloud_report.txt", "C:/cloud/cloud_report.txt", 3, 12, 0, "onedrive"),
    ("remote_report.txt", "\\\\server\\share\\remote_report.txt", 4, 13, 0, "network"),
])
ext, error = indexes.add_index(ext_path, "Sources")
check("registered", error, None)
check("source filter inside one index", indexes.search_files(
    "report", source_filter="network", index_ids=[ext["id"]], exact_total=True)["total"], 1)
check("source filter across indexes", indexes.search_files(
    "report", source_filter="network", exact_total=True)["total"], 2)
check("index origin filter", indexes.search_files(
    "report", index_ids=[ext["id"]], exact_total=True)["total"], 2)
check("primary-only filter", indexes.search_files(
    "report", index_ids=["primary"], exact_total=True)["total"], 2)
rows = indexes.filter_rows(primary_count=2)
check("filter lists All/primary/external", [r[1] for r in rows],
      ["all", "primary", ext["id"]])
sources, kinds = indexes.counts_for("report", time_budget=None)
check("facet source counts sum across indexes",
      {k: sources[k] for k in sorted(sources)},
      {"local": 1, "network": 2, "onedrive": 1})

print("\n== 6. duplicate names and identical paths are preserved ==")
root = fresh_scenario("duplicates")
same_name = "duplicate.txt"
same_path = "C:/shared/duplicate.txt"
seed_primary([(same_name, same_path, 10, 100, 0, "local")])
ext_path = make_index(os.path.join(root, "duplicate.db"), [
    (same_name, same_path, 20, 200, 0, "local"),
])
ext, error = indexes.add_index(ext_path, "Duplicate snapshot")
check("registered", error, None)
dup = indexes.search_files("duplicate", exact_total=True)
check("both records kept", dup["total"], 2)
check("both origins kept", sorted(r["index_name"] for r in dup["rows"]),
      ["Duplicate snapshot", "Primary index"])
check("identical path preserved", {r["path"] for r in dup["rows"]}, {same_path})
page0 = indexes.search_files("duplicate", limit=1, offset=0, order_by="name",
                             exact_total=True)
page1 = indexes.search_files("duplicate", limit=1, offset=1, order_by="name",
                             exact_total=True)
check("duplicate rows page separately",
      len(page0["rows"]) + len(page1["rows"]), 2)

print("\n== 7. disabling and removing never touches the database file ==")
root = fresh_scenario("remove")
seed_primary([("keep.txt", "C:/primary/keep.txt", 1, 1, 0, "local")])
ext_path = make_index(os.path.join(root, "keep.db"), [
    ("external_keep.txt", "C:/external/external_keep.txt", 1, 1, 0, "local"),
])
ext, _ = indexes.add_index(ext_path, "Keep")
before = digest(ext_path)
indexes.set_enabled(ext["id"], False)
check("disabled index not searched",
      indexes.search_files("external_keep", exact_total=True)["total"], 0)
check("disabled index remains registered", len(indexes.load_indexes()), 1)
check("disabled index file unchanged", digest(ext_path), before)
check("removed registration", indexes.remove_index(ext["id"]), True)
check("file still exists", os.path.exists(ext_path), True)
check("file still unchanged", digest(ext_path), before)
check("registry forgets it", indexes.load_indexes(), [])
check("primary search still works",
      indexes.search_files("keep", exact_total=True)["total"], 1)

print("\n== 8. missing, corrupt and incompatible databases ==")
root = fresh_scenario("invalid")
seed_primary([("valid.txt", "C:/primary/valid.txt", 1, 1, 0, "local")])
missing, error = indexes.add_index(os.path.join(root, "missing.db"), "Missing")
check("missing rejected", missing, None)
check("missing error", "exist" in (error or "").lower(), True)
corrupt_path = os.path.join(root, "corrupt.db")
with open(corrupt_path, "wb") as fh:
    fh.write(b"this is not a sqlite database" * 20)
corrupt, error = indexes.add_index(corrupt_path, "Corrupt")
check("corrupt rejected", corrupt, None)
check("corrupt status", indexes.probe_index(corrupt_path)["status"], "corrupt")
bad_path = os.path.join(root, "incompatible.db")
conn = sqlite3.connect(bad_path)
conn.execute("CREATE TABLE files (name TEXT, path TEXT)")
conn.commit()
conn.close()
incompatible, error = indexes.add_index(bad_path, "Incompatible")
check("incompatible rejected", incompatible, None)
check("incompatible status", indexes.probe_index(bad_path)["status"], "incompatible")
check("nothing invalid was registered", indexes.load_indexes(), [])

print("\n== 8b. temporarily unavailable index is skipped, then recovers ==")
root = fresh_scenario("temporary")
seed_primary([("primary_temp.txt", "C:/primary/primary_temp.txt", 1, 1, 0, "local")])
ext_path = make_index(os.path.join(root, "temporary.db"), [
    ("temp_item.txt", "C:/external/temp_item.txt", 1, 1, 0, "local"),
])
ext, error = indexes.add_index(ext_path, "Temporary")
check("registered before outage", error, None)
os.replace(ext_path, ext_path + ".away")
out = indexes.search_files("item", exact_total=True)
check("primary results survive an unavailable index", out["total"], 0)
check("outage is reported", len(out["warnings"]), 1)
check("total is not presented as exact during an outage", out["total_exact"], False)
os.replace(ext_path + ".away", ext_path)
out = indexes.search_files("temp_item", exact_total=True)
check("index recovers without re-registering", out["total"], 1)
check("no warning after recovery", out["warnings"], [])

print("\n== 9. external databases remain read-only ==")
root = fresh_scenario("readonly")
seed_primary([("local.txt", "C:/primary/local.txt", 1, 1, 0, "local")])
ext_path = make_index(os.path.join(root, "readonly.db"), [
    ("readonly_item.txt", "C:/external/readonly_item.txt", 1, 1, 0, "local"),
])
ext, _ = indexes.add_index(ext_path, "Read only")
before = digest(ext_path)
conn = indexes.open_readonly(ext_path)
try:
    rejected = []
    for sql in ("INSERT INTO files (name,path) VALUES ('x','C:/x')",
                "UPDATE files SET name='x'",
                "DELETE FROM files"):
        try:
            conn.execute(sql)
            conn.commit()
        except sqlite3.Error:
            rejected.append(sql.split()[0])
    check("writes are rejected", rejected, ["INSERT", "UPDATE", "DELETE"])
finally:
    conn.close()
indexes.search_files("readonly_item", exact_total=True)
indexes.refresh_index(ext["id"])
check("database bytes unchanged", digest(ext_path), before)
check("no -wal sidecar created", os.path.exists(ext_path + "-wal"), False)
check("no -shm sidecar created", os.path.exists(ext_path + "-shm"), False)

print("\n== 10. offline original paths stay searchable and explain the failure ==")
root = fresh_scenario("offline")
seed_primary([("local.txt", "C:/primary/local.txt", 1, 1, 0, "local")])
ext_path = make_index(os.path.join(root, "offline.db"), [
    ("offline_inventory.csv", "Q:\\Example\\offline_inventory.csv", 1, 1, 0, "network"),
])
ext, _ = indexes.add_index(ext_path, "Offline snapshot")
out = indexes.search_files("offline_inventory", exact_total=True)
check("offline record remains searchable", out["total"], 1)
resolution = indexes.resolve_row_path(out["rows"][0])
check("offline path is unavailable", resolution["status"], "unavailable")
check("offline reason is explicit", "not accessible" in resolution["reason"].lower(), True)
check("no mapping was guessed", resolution["mapped"], False)

print("\n== 11. explicit path mappings resolve safely ==")
root = fresh_scenario("mapping")
seed_primary([("local.txt", "C:/primary/local.txt", 1, 1, 0, "local")])
original_root = "\\\\remote-host\\Example"
target_root = os.path.join(root, "exports")
os.makedirs(os.path.join(target_root, "2026", "q1"))
mapped_file = os.path.join(target_root, "2026", "q1", "inventory.csv")
with open(mapped_file, "w", encoding="utf-8") as fh:
    fh.write("synthetic inventory")
ext_path = make_index(os.path.join(root, "mapped.db"), [
    ("inventory.csv", original_root + "\\2026\\q1\\inventory.csv", 1, 1, 0, "network"),
    ("unmapped.csv", "\\\\other-host\\Example\\unmapped.csv", 1, 1, 0, "network"),
])
ext, _ = indexes.add_index(ext_path, "Mapped snapshot")
before = digest(ext_path)
check("mapping saved", indexes.set_mappings(ext["id"], [
    {"source": original_root, "target": target_root}]), True)
resolution = indexes.resolve_path(ext["id"],
                                  original_root + "\\2026\\q1\\inventory.csv")
check("mapped file is available", resolution["status"], "available")
check("mapping is explicit", resolution["mapped"], True)
check("relative path preserved", os.path.normcase(resolution["path"]),
      os.path.normcase(mapped_file))
unmapped = indexes.resolve_path(ext["id"], "\\\\other-host\\Example\\unmapped.csv")
check("unmapped path is not guessed", unmapped["mapped"], False)
check("unmapped path is unavailable", unmapped["status"], "unavailable")
bad = indexes.resolve_path(ext["id"], original_root + "\\..\\outside\\secret.txt")
check("traversal does not escape the target", bad["status"], "unavailable")
check("traversal is rejected before mapping",
      indexes._mapping_target({"source": original_root, "target": target_root},
                              original_root + "\\..\\outside\\secret.txt"), None)
check("mapping never modifies the database", digest(ext_path), before)

print("\n== 12. closed WAL-mode snapshot ==")
root = fresh_scenario("wal")
seed_primary([("local.txt", "C:/primary/local.txt", 1, 1, 0, "local")])
wal_path = make_index(os.path.join(root, "wal_snapshot.db"), [
    ("wal_item.csv", "C:/external/wal_item.csv", 1, 1, 0, "local"),
], wal=True)
check("closed snapshot has no -wal", os.path.exists(wal_path + "-wal"), False)
probe = indexes.probe_index(wal_path)
check("WAL snapshot is valid", probe["status"], "available")
check("WAL snapshot count", probe["count"], 1)
entry, error = indexes.add_index(wal_path, "WAL snapshot")
check("WAL snapshot registered", error, None)
check("WAL snapshot searched",
      indexes.search_files("wal_item", exact_total=True)["total"], 1)
check("no sidecar created for closed WAL snapshot",
      os.path.exists(wal_path + "-shm"), False)

print("\n== 12b. live WAL snapshot with committed frames in the sidecar ==")
live_path = os.path.join(root, "live_wal.db")
conn = sqlite3.connect(live_path)
try:
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("""
        CREATE TABLE files (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL UNIQUE,
            parent TEXT NOT NULL DEFAULT '', size INTEGER DEFAULT 0,
            modified REAL DEFAULT 0, is_dir INTEGER DEFAULT 0,
            drive TEXT DEFAULT '', source TEXT DEFAULT 'local')
    """)
    conn.execute("INSERT INTO files(name, path) VALUES "
                 "('live_wal_item.txt', 'C:/external/live_wal_item.txt')")
    conn.commit()
    snapshot = os.path.join(root, "live_wal_snapshot.db")
    for suffix in ("", "-wal", "-shm"):
        if os.path.exists(live_path + suffix):
            shutil.copy2(live_path + suffix, snapshot + suffix)
finally:
    conn.close()
check("live snapshot kept its WAL sidecar", os.path.exists(snapshot + "-wal"), True)
check("live WAL snapshot validates", indexes.probe_index(snapshot)["status"], "available")
ro = indexes.open_readonly(snapshot)
try:
    live_count = ro.execute(
        "SELECT COUNT(*) FROM files WHERE name LIKE '%live_wal_item%'").fetchone()[0]
finally:
    ro.close()
check("live WAL snapshot sees committed frames", live_count, 1)
entry, error = indexes.add_index(snapshot, "Live WAL snapshot")
check("live WAL snapshot registered", error, None)
check("live WAL snapshot is searchable",
      indexes.search_files("live_wal_item", exact_total=True)["total"], 1)

print("\n== 13. primary index and existing modules stay intact ==")
fresh_scenario("primary")
seed_primary([
    ("primary_check.txt", "C:/primary/primary_check.txt", 1, 1, 0, "local"),
])
check("primary still searches", database.search_files("primary_check")["total"], 1)
check("primary total still counts", database.get_total_count(), 1)
check("registry path is beside the primary index",
      os.path.dirname(indexes.registry_path()),
      os.path.dirname(database.DB_PATH))

print()
if FAIL:
    print(f"{len(FAIL)} CHECK(S) FAILED: {FAIL}")
    sys.exit(1)
print("ALL MULTI-INDEX CHECKS PASSED")
