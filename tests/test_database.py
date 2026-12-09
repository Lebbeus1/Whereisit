"""Functional tests for the 1-4 fixes: database layer."""
import os
import logging
import sqlite3
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

DATA = os.path.join(tempfile.gettempdir(), "wii_test_data")
os.makedirs(DATA, exist_ok=True)

import database  # noqa: E402

# Keep the application logger out of this suite's stdout: every line of evidence
# should read the same on any machine, without profile paths in it. Nothing about
# the evidence changes — the suite asserts on behaviour, not on console output.
logging.getLogger("whereisit").addHandler(logging.NullHandler())
logging.getLogger("whereisit").propagate = False

FAIL = []
BS = chr(92)   # avoids backslash-escaping gymnastics in literals
_REAL_HAS_FTS = database._has_fts5_trigram


def check(name, got, want):
    ok = got == want
    print(f"  {'PASS' if ok else 'FAIL'}  {name}: got {got!r}, want {want!r}")
    if not ok:
        FAIL.append(name)


def fresh_db(name):
    path = os.path.join(DATA, name)
    for suffix in ("", "-wal", "-shm"):
        if os.path.exists(path + suffix):
            os.remove(path + suffix)
    database.DB_PATH = path
    database.APP_DATA = DATA
    # Redirect the second path the module derives from APP_DATA. Without this the
    # suite reads (and on any write path would overwrite) the real user profile
    # locations file at %USERPROFILE%\.whereisit\locations.json, which also made the
    # run depend on the machine it happened to be executed on.
    database.LOCATIONS_MIRROR = os.path.join(DATA, "locations.json")
    return path


def seed(n_report=400, n_policy=300, n_budget=500):
    now = time.time()
    rows, i = [], 0
    for k in range(n_report):
        i += 1
        rows.append((f"Quarterly_Report_Q3_{k}.docx",
                     f"C:/work/finance/Quarterly_Report_Q3_{k}.docx",
                     1000 + i, now - i, 0, "C:\\work", "local"))
    for k in range(n_policy):
        i += 1
        rows.append((f"HR_Policy_v2_{k}.pdf", f"C:/hr/HR_Policy_v2_{k}.pdf",
                     2000 + i, now - i, 0, "C:\\hr", "network"))
    for k in range(n_budget):
        i += 1
        rows.append((f"budget_{k}.xlsx", f"C:/onedrive/budget_{k}.xlsx",
                     3000 + i, now - i, 0, "C:\\onedrive", "onedrive"))
    rows.append(("weird_100%_done.txt", "C:/work/weird_100%_done.txt", 10, now, 0,
                 "C:\\work", "local"))
    database.bulk_insert(rows)
    return len(rows)


print("\n== 1. fresh FTS5 index ==")
fresh_db("fresh.db")
check("init_db returns True (fts5)", database.init_db(), True)
check("no rebuild needed on a fresh index", database.rebuild_required(), False)
check("format stored", database.get_setting("files_format"), "table+fts5-trigram")
total_rows = seed()
check("rows inserted", database.get_total_count(), total_rows)

print("\n== change log ==")
database.log_index_changes([("added", "C:/x/a.txt", "local"),
                            ("removed", "C:/x/b.pdf", "local")])
_rows = database.get_index_log()
check("the log records what changed", [r["action"] for r in _rows][:2], ["removed", "added"])
check("a change carries its path", _rows[0]["path"].endswith("b.pdf"), True)
database.prune_index_log()
check("prune keeps recent rows", len(database.get_index_log()), 2)
database.clear_index_log()
check("clear empties the log", database.get_index_log(), [])

print("\n== 2. short-query fallback (was: silently 0 results) ==")
check("'q3' (2 chars) finds rows", database.search_files("q3")["total"], 400)
check("'v2' (2 chars) finds rows", database.search_files("v2")["total"], 300)
check("'report q3' mixed keyword lengths", database.search_files("report q3")["total"], 400)
check("'hr policy' two long keywords", database.search_files("hr policy")["total"], 300)
check("'budget' long keyword", database.search_files("budget")["total"], 500)
check("'zzz' no match, no error", (database.search_files("zzz")["total"],
                                   database.search_files("zzz")["error"]), (0, None))
cancelled = database.search_files("q3", cancelled=lambda: True)
check("cancelled scan returns quietly", (cancelled["rows"], cancelled["error"]),
      ([], None))

print("\n== 3. LIKE wildcards are escaped ==")
check("escape helper quotes a bare underscore", database._like_pattern("_"), "%" + BS + "_%")
check("escape helper quotes a percent", database._like_pattern("%"), "%" + BS + "%%")
# Unescaped, '%' matches every row (1201); escaped it matches only the literal name.
check("'%' matches only the literal-% file", database.search_files("%")["total"], 1)
check("'_' matches every name that really contains one",
      database.search_files("_")["total"], total_rows)

print("\n== 4. ordering happens in SQL ==")
newest = database.search_files("report", order_by="modified", reverse=True)["rows"][0]
oldest = database.search_files("report", order_by="modified", reverse=False)["rows"][0]
check("modified DESC → newest first", newest["name"], "Quarterly_Report_Q3_0.docx")
check("modified ASC → oldest first", oldest["name"], "Quarterly_Report_Q3_399.docx")
by_name = database.search_files("budget", order_by="name", reverse=False)["rows"][0]
check("name ASC", by_name["name"], "budget_0.xlsx")
big = database.search_files("budget", order_by="size", reverse=True)["rows"][0]
check("size DESC → largest first", big["name"], "budget_499.xlsx")
check("default order is relevance (rank)",
      database.search_files("report")["rows"][0]["name"].startswith("Quarterly_Report_Q3_"), True)

print("\n== 5. source filter + paging ==")
check("source filter onedrive",
      database.search_files("budget", source_filter="onedrive")["total"], 500)
check("source filter network", database.search_files("q3", source_filter="network")["total"], 0)
pages = [database.search_files("budget", limit=200, offset=off, order_by="name")
         for off in (0, 200, 400)]
check("page sizes 200/200/100", [len(p["rows"]) for p in pages], [200, 200, 100])
names = [r["name"] for p in pages for r in p["rows"]]
check("pages cover every row exactly once", (len(names), len(set(names))), (500, 500))
check("total identical on every page", {p["total"] for p in pages}, {500})
check("page 1 starts at budget_0.xlsx", pages[0]["rows"][0]["name"], "budget_0.xlsx")
check("page 3 ends at budget_99.xlsx (lexicographic)",
      pages[2]["rows"][-1]["name"], "budget_99.xlsx")
check("empty query returns nothing quietly",
      (database.search_files("")["rows"], database.search_files("")["error"]), ([], None))
check("no-FTS5 path still searches after toggling the flag",
      (setattr(database, "_use_fts5", False), database.search_files("q3")["total"])[1], 400)
database._use_fts5 = True

print("\n== 6. legacy v1 index is migrated in place (rows preserved, no re-crawl) ==")
legacy = fresh_db("legacy.db")
c = sqlite3.connect(legacy)
c.execute("""CREATE VIRTUAL TABLE files USING fts5(name, path, size UNINDEXED, modified UNINDEXED,
             is_dir UNINDEXED, drive UNINDEXED, source UNINDEXED, tokenize='trigram')""")
c.execute("INSERT INTO files VALUES "
          "('old_report.docx','C:/old/old_report.docx',1,1.0,0,'C:\\\\old','local')")
c.execute("CREATE TABLE locations (id INTEGER PRIMARY KEY, path TEXT UNIQUE, "
          "type TEXT, enabled INT, last_indexed REAL, file_count INT)")
c.execute("INSERT INTO locations VALUES (1,'C:\\\\old','local',1,0,1)")
c.commit()
c.close()
check("init_db returns True", database.init_db(), True)
check("no rebuild needed (migrated in place)", database.rebuild_required(), False)
check("format updated on disk", database.get_setting("files_format"), "table+fts5-trigram")
check("migrated row kept, not dropped", database.get_total_count(), 1)
check("migrated row searchable through the new FTS index",
      database.search_files("old_report")["total"], 1)
check("long keyword finds it too", database.search_files("report")["total"], 1)
check("locations survived the migration", len(database.get_locations()), 1)
database.bulk_insert([("Quarterly_Report_Q3_x.docx", "C:/new/x.docx", 1, 1.0, 0,
                       "C:\\new", "local")])
check("new row found by a 2-char query", database.search_files("q3")["total"], 1)
check("second init needs no rebuild",
      (database.init_db(), database.rebuild_required()), (True, False))

print("\n== 7. no-FTS5 fallback shape stays put (no needless rebuild) ==")
database._has_fts5_trigram = lambda: False
plain = fresh_db("plain.db")
check("init_db returns False", database.init_db(), False)
check("plain format stored", database.get_setting("files_format"), "table-plain")
database.bulk_insert([("Quarterly_Report_Q3_y.docx", "C:/new/y.docx", 1, 1.0, 0,
                       "C:\\new", "local"),
                      ("HR_Policy_v5.pdf", "C:/new/z.pdf", 1, 1.0, 0, "C:\\new", "local")])
check("short keyword via LIKE", database.search_files("q3")["total"], 1)
check("long+short mixed", database.search_files("report q3")["total"], 1)
check("plain fallback re-open needs no rebuild",
      (database.init_db(), database.rebuild_required()), (False, False))
check("plain table keeps its rows", database.get_total_count(), 2)

print("\n== 8. failures are surfaced, not swallowed ==")
# The scenario that used to return [] forever: the code believes FTS5 is usable,
# but the on-disk index has no FTS table (corrupt or half-migrated database).
# Scenario 7 left us with a files table and no files_fts.
database._use_fts5 = True
bad = database.search_files("report")
check("search against a missing FTS index reports an error", bool(bad["error"]), True)
check("error names the failure", "files_fts" in (bad["error"] or ""), True)
check("get_last_error reflects it", database.get_last_error() == bad["error"], True)
database._use_fts5 = False
check("recovered on the fallback path", database.search_files("q3")["total"], 1)
database._has_fts5_trigram = _REAL_HAS_FTS

print("\n== 9. Visio file type across FTS and plain indexes ==")
for use_fts in (True, False):
    database._has_fts5_trigram = _REAL_HAS_FTS if use_fts else lambda: False
    fresh_db("visio_fts.db" if use_fts else "visio_plain.db")
    database.init_db()
    database.bulk_insert([
        (f"diagram.{ext}", f"C:/work/diagram.{ext}", 1, 1.0, 0,
         "C:\\work", "local")
        for ext in ("vsd", "vsdx", "VSSX", "vstx", "vdx")
    ] + [("diagram.pptx", "C:/work/diagram.pptx", 1, 1.0, 0,
          "C:\\work", "local")])
    label = "FTS" if use_fts else "plain"
    check(f"{label} Visio search filter",
          {r["name"] for r in database.search_files("diagram", kinds={"visio"})["rows"]},
          {f"diagram.{ext}" for ext in ("vsd", "vsdx", "VSSX", "vstx", "vdx")})
    check(f"{label} Visio browse filter",
          database.recent_files(kinds={"visio"})["total"], 5)
    check(f"{label} Visio count", database.kind_counts()["visio"], 5)
database._has_fts5_trigram = _REAL_HAS_FTS

print()
if FAIL:
    print(f"{len(FAIL)} CHECK(S) FAILED: {FAIL}")
    sys.exit(1)

print("ALL DATABASE CHECKS PASSED")
