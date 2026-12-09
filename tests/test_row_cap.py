"""Row-cap behaviour: the list stops growing and says so."""
import os
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

DATA = os.path.join(tempfile.gettempdir(), "wii_test_cap")
os.environ["WHEREISIT_DATA_DIR"] = DATA
for suffix in ("", "-wal", "-shm"):
    path = os.path.join(DATA, "index.db") + suffix
    if os.path.exists(path):
        os.remove(path)

import database          # noqa: E402
import main              # noqa: E402

FAIL = []


def check(name, got, want):
    ok = got == want
    print(f"  {'PASS' if ok else 'FAIL'}  {name}: got {got!r}, want {want!r}")
    if not ok:
        FAIL.append(name)


database.init_db()
database.set_setting("setup_completed", "1")
now = time.time()
database.bulk_insert([
    (f"Quarterly_Report_Q3_{i}.docx", f"C:/work/Quarterly_Report_Q3_{i}.docx",
     100 + i, now - i, 0, "C:\\work", "local") for i in range(1200)
])

main.themed_message = lambda *a, **kw: "OK"

import tkinter as tk        # noqa: E402  (imported here: the env above must be set first)
root = tk.Tk()
root.withdraw()
app = main.WhereIsItApp(root)
root.update()


def wait_search():
    generation = app._search_generation
    deadline = time.monotonic() + 5
    while app._search_applied_generation < generation and time.monotonic() < deadline:
        root.update()
        time.sleep(0.01)
    root.update()
    assert app._search_applied_generation >= generation, "search result timed out"


def run_search(text):
    app.search._on_focus_in(None)
    app.search.var.set(text)
    root.update()
    if app._debounce:
        root.after_cancel(app._debounce)
        app._debounce = None
    app._do_search()
    wait_search()


main._MAX_VISIBLE = 1000            # same code path as the 3,000 production default
run_search("report")
check("page 1", len(app.results.rows), 500)
app._load_more()
wait_search()
check("page 2 reaches the cap", len(app.results.rows), 1000)
check("button hidden at the cap", app._more_row.winfo_manager() == "pack", False)
check("status explains why",
      "add a keyword to narrow the search" in app.status_lbl.cget("text"), True)
check("count label identifies the lower bound without inventing an exact total",
      "1,000+ results" in app.count_lbl.cget("text"), True)
first, last = app.results._visible_range()
painted = {tag for item in app.results.canvas.find_all()
           for tag in app.results.canvas.gettags(item) if tag.startswith("row")}
check("load more paints only the viewport", len(painted) <= last - first, True)
app.results.canvas.yview_moveto(0.8)
app.results._do_sync()
first, last = app.results._visible_range()
painted = {tag for item in app.results.canvas.find_all()
           for tag in app.results.canvas.gettags(item) if tag.startswith("row")}
check("scroll draws the destination rows", f"row{first}" in painted, True)
check("scroll discards old rows", "row0" not in painted, True)
app._load_more()
root.update()
check("no further rows past the cap", len(app.results.rows), 1000)
run_search("report")
check("new search starts at the top", app.results.canvas.canvasy(0) <= 0, True)
app._commit_search()
check("history preserves the lower-bound flag",
      main.store.load_history()[0]["total_exact"], False)
app._show_view("history")
check("history does not mislabel a partial total as exact",
      "500+ results" in app.history_list.rows[0]["subtitle"], True)

main._MAX_VISIBLE = 3000
app._on_close()

print()
if FAIL:
    print(f"{len(FAIL)} CHECK(S) FAILED: {FAIL}")
    sys.exit(1)
print("ALL CAP CHECKS PASSED")
