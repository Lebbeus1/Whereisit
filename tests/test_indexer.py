"""Run the real indexer over a real tree, then search the index it built."""
import io
import os
import shutil
import sys
import tempfile
import time


REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

BASE = os.path.join(tempfile.gettempdir(), "wii_test_index")
os.environ["WHEREISIT_DATA_DIR"] = BASE
DATA = BASE
TREE = os.path.join(BASE, "tree")

import applog            # noqa: E402
import database          # noqa: E402
from watcher import DirectoryWatcher  # noqa: E402

FAIL = []


def check(name, got, want):
    ok = got == want
    print(f"  {'PASS' if ok else 'FAIL'}  {name}: got {got!r}, want {want!r}")
    if not ok:
        FAIL.append(name)


# ── build a small tree ────────────────────────────────────────────────────────
shutil.rmtree(BASE, ignore_errors=True)
for sub in ("docs/sub", "hr", "finance/2025"):
    os.makedirs(os.path.join(TREE, sub), exist_ok=True)
files = {
    "docs/report_q3_2025.docx": 1200,
    "docs/sub/budget.xlsx": 3400,
    "docs/Meeting_Notes_2025-03.md": 90,
    "hr/HR_Policy_v2.pdf": 5000,
    "finance/2025/weird_100%_done.txt": 12,
}
for rel, size in files.items():
    with open(os.path.join(TREE, rel), "wb") as fh:
        fh.write(b"x" * size)

applog.setup_logging()
database.init_db()

# ── index it ──────────────────────────────────────────────────────────────────
from indexer import FileIndexer  # noqa: E402

messages = []
indexer = FileIndexer(callback=lambda msg, count: messages.append((msg, count)))
missing_root = os.path.join(BASE, "does_not_exist")
print(f"indexing {TREE} (+ one missing root)\n")
indexer.start([(TREE, "local"), (missing_root, "network")])
deadline = time.time() + 60
while indexer.is_indexing and time.time() < deadline:
    time.sleep(0.05)
indexer._thread.join(timeout=5)

print("== indexer run ==")
check("indexer reports itself idle afterwards", indexer.is_indexing, False)
check("a completion message was sent", any(c == -1 for _m, c in messages), True)
last_msg = messages[-1][0]
print(f"   last message: {last_msg}")
check("completion message reports the file count", "5 items indexed" in last_msg, True)
check("missing root counted as skipped", indexer.skipped >= 1, True)
check("completion message mentions the skip", "skipped" in last_msg, True)
# 5 files + 6 directory entries (the root itself, docs, docs/sub, hr, finance, finance/2025)
check("every seeded file and folder is in the index", database.get_total_count(),
      len(files) + 6)
database.add_location(TREE, "local")
database.add_location(missing_root, "network")
check("locations recorded", len(database.get_locations()), 2)

print("\n== searching the freshly built index ==")
check("long keyword", database.search_files("report")["total"], 1)
check("short keyword 'q3' (was invisible before)", database.search_files("q3")["total"], 1)
check("short keyword 'v2'", database.search_files("v2")["total"], 1)
check("mixed keywords", database.search_files("hr policy v2")["total"], 1)
# The index holds file/folder NAMES only, so a folder matches by its own name —
# but its children do not match the folder's name.
folder_hit = database.search_files("finance")["rows"]
check("folder matches by its own name", (len(folder_hit), folder_hit[0]["is_dir"]), (1, 1))
check("children do not match their parent folder name",
      database.search_files("done")["total"], 1)
check("literal % file", database.search_files("100%")["total"], 1)
check("nested file", database.search_files("budget")["rows"][0]["path"],
      os.path.join(TREE, "docs", "sub", "budget.xlsx"))

print("\n== source tagging from the walk ==")
check("local root tagged local", database.search_files("report")["rows"][0]["source"], "local")

print("\n== log file ==")
log_text = io.open(applog.LOG_PATH, encoding="utf-8").read()
check("index start logged", "indexing started for 2 location(s)" in log_text, True)
check("per-root summary logged", "indexed " in log_text and "path(s) skipped" in log_text, True)
check("completion logged", "indexing complete in" in log_text, True)
print("   log lines:")
for line in log_text.strip().splitlines():
    if any(k in line for k in ("indexed ", "indexing ", "skipped", "index opened")):
        print("    ", line)

print("\n== continuous change watching (live mode) ==")

_watch_root = tempfile.mkdtemp(prefix="wii-watch-")
_seen = []
_watcher = DirectoryWatcher(lambda root: _seen.append(root))
_watcher.start([(_watch_root, "local")])
try:
    _deadline = time.time() + 8
    while time.time() < _deadline and not _seen:
        with io.open(os.path.join(_watch_root, "watched-file.txt"), "a", encoding="utf-8") as fh:
            fh.write("x")
        time.sleep(0.4)
finally:
    _watcher.close()
check("watcher reported a change", bool(_seen), True)
check("watcher stops cleanly", _watcher.active, False)

print()
if FAIL:
    print(f"{len(FAIL)} CHECK(S) FAILED: {FAIL}")
    sys.exit(1)
print("ALL INDEXER CHECKS PASSED")
