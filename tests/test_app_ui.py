"""App-level tests: search, paging, sorting, error surfacing, logging + new shell."""
import io
import os
import sys
import tempfile
import threading
import time
from unittest.mock import patch

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

DATA = os.path.join(tempfile.gettempdir(), "wii_test_app")
os.environ["WHEREISIT_DATA_DIR"] = DATA
os.environ.pop("WHEREISIT_DEBUG", None)
for suffix in ("", "-wal", "-shm"):
    path = os.path.join(DATA, "index.db") + suffix
    if os.path.exists(path):
        os.remove(path)

import applog            # noqa: E402
import database          # noqa: E402
import main              # noqa: E402
import store             # noqa: E402
import watcher           # noqa: E402

FAIL = []


def check(name, got, want):
    ok = got == want
    print(f"  {'PASS' if ok else 'FAIL'}  {name}: got {got!r}, want {want!r}")
    if not ok:
        FAIL.append(name)


# ── seed an index with the brief's shapes ─────────────────────────────────────
database.init_db()
now = time.time()
# Synthetic base for the sample rows below — a placeholder path, not a real profile,
# so the suite is portable across machines and its output carries no personal path.
HOME = r"C:\Example\User"


def row(name, path, size, age, is_dir, source, drive):
    return (name, path, size, now - age, is_dir, drive, source)


rows = [row(f"Quarterly_Report_Q3_{i}.docx", f"C:/work/finance/Quarterly_Report_Q3_{i}.docx",
            100 + i, i, 0, "local", "C:\\work") for i in range(1200)]
rows += [
    row("Test Automation", HOME + r"\source\qa\Test Automation", 0, 3600, 1, "local",
        HOME + r"\source"),
    row("Test Plan.xlsx", HOME + r"\source\qa\Test Automation\Test Plan.xlsx", 24576,
        7200, 0, "local", HOME + r"\source"),
    row("test_script.py", HOME + r"\source\qa\Test Automation\test_script.py", 8192,
        3600 * 3, 0, "local", HOME + r"\source"),
    row("test-report.pdf", r"\\fileserver\share\qa\test-report.pdf", 102400, 3600 * 5,
        0, "network", r"\\fileserver\share"),
    row("User Acceptance Test Plan.docx",
        HOME + r"\OneDrive - Example\Quality\User Acceptance Test Plan.docx",
        51200, 60, 0, "onedrive", HOME + r"\OneDrive - Example"),
    row("weird_100%_done.txt", "C:/work/weird_100%_done.txt", 10, now, 0, "local", "C:\\work"),
]
database.bulk_insert(rows)
print(f"seeded {database.get_total_count()} rows\n")

dialog_calls = []
# The first-run OneDrive offer is interactive; mark it as already shown so this
# suite exercises the app shell rather than a dialog. (The offer itself is a UI
# convenience on top of find_onedrive_roots(), which the OneDrive dialog uses.)
database.set_setting("onedrive_prompted", "1")
database.set_setting("setup_completed", "1")
main.theming.set_pref("preview", True)
main.theming.set_pref("auto_refresh_minutes", -1)
main.themed_message = lambda parent, t, title, body, buttons=("OK",): (
    dialog_calls.append((title, tuple(buttons), body)) or buttons[0]
)

import tkinter as tk        # noqa: E402  (imported here: the env above must be set first)
import tkinter.font as tkfont  # noqa: E402
applog.setup_logging()
root = tk.Tk()
root.withdraw()
with patch.object(main.theming, "get_pref", wraps=main.theming.get_pref) as read_pref, \
        patch.object(watcher.DirectoryWatcher, "start") as start_watch, \
        patch.object(main.FileIndexer, "start") as start_scan:
    app = main.WhereIsItApp(root)
    root.update()
    check("startup ignores the saved automatic refresh preference",
          any(call.args[0] == "auto_refresh_minutes" for call in read_pref.call_args_list),
          False)
    check("startup opens no directory watches or indexing runs",
          (start_watch.call_count, start_scan.call_count), (0, 0))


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


def more_visible():
    return app._more_row.winfo_manager() == "pack"


print("== window builds ==")
check("no rebuild prompt on a healthy index", dialog_calls, [])
check("report callback handler installed",
      app.root.report_callback_exception.__self__ is app, True)
check("starts on the search view", app._view, "search")
check("preview follows available width", app.preview.card.canvas.winfo_manager(),
      "pack" if app._preview_fits() else "")
check("sidebar lists the views", [k for k, _l, _i in main.NAV_ITEMS],
      ["search", "recents", "favorites", "history", "activity", "settings"])
check("brand sits above navigation",
      app.sidebar.frame.pack_slaves().index(app.sidebar.brand_row) <
      app.sidebar.frame.pack_slaves().index(app.sidebar.canvas), True)
check("brand uses a rendered image",
      any(app.sidebar.brand_canvas.type(i) == "image"
          for i in app.sidebar.brand_canvas.find_all()), True)
brand_letters = app.sidebar.brand_canvas.find_withtag("brand-wordmark")
check("brand wordmark uses separate tightly spaced glyphs", len(brand_letters),
      len("whereisit"))
brand_font = tkfont.nametofont(app.sidebar.brand_canvas.itemcget(brand_letters[0], "font"))
check("brand wordmark uses Segoe UI Semibold", brand_font.actual("family"),
      main.theming.UI_FAMILY_MEDIUM)
check("brand wordmark uses the larger brand size", brand_font.cget("size"),
      -app.t.px(34))
check("brand wordmark fits before the chevron",
      app.sidebar.brand_canvas.bbox("brand-wordmark")[2]
      < app.t.sidebar_w - app.sidebar.btn_collapse.canvas.winfo_reqwidth()
      - app.t.px(8), True)
check("collapse control is in the brand row", app.sidebar.btn_collapse.canvas.winfo_manager(),
      "pack")
check("header expand control is hidden while sidebar is open",
      app.btn_sidebar.canvas.winfo_manager(), "")
app._toggle_sidebar()
root.update()
check("header expand control appears when sidebar closes",
      app.btn_sidebar.canvas.winfo_manager(), "pack")
app._toggle_sidebar()
root.update()
check("search uses Segoe UI", tkfont.nametofont(app.search.entry.cget("font")).actual("family"),
      main.theming.UI_FAMILY)
check("search uses the shared 16 px level",
      tkfont.nametofont(app.search.entry.cget("font")).cget("size"), -app.t.px(16))
check("default labels use Segoe UI", tkfont.nametofont("TkDefaultFont").actual("family"),
      main.theming.UI_FAMILY)
wait_search()
check("empty search browses a bounded page", len(app.results.rows), 500)
check("search table has fine column dividers",
      any(app.results.header.type(i) == "line" and
          app.results.header.itemcget(i, "fill") == app.t.column_rule
          for i in app.results.header.find_all()), True)
check("empty search shows file sources", bool(app.results.rows[0]["source"]), True)
deadline = time.monotonic() + 3
while (not app.sidebar.source_rows or app.sidebar.source_rows[0][2] is None) \
        and time.monotonic() < deadline:
    root.update()
    time.sleep(0.01)
check("sources appear without a query", app.sidebar.source_rows[0][2], 1206)

print("\n== search + highlighting ==")
run_search("test")
check("2-char query returns rows", len(app.results.rows) > 0, True)
check("count label shows results", "results" in app.count_lbl.cget("text"), True)
check("matches are highlighted", app.results.highlight, ("test",))
check("highlight spans found in a name",
      app.results._match_spans("test_script.py", ("test",)), [(0, 4)])
check("highlight spans merged", app.results._match_spans("testtest.py", ("test",)), [(0, 8)])
check("path column shows the parent folder",
      app.results._folder_of(r"C:\work\qa\Test Plan.xlsx"), r"C:\work\qa")

print("\n== paging ==")
run_search("report q3")
check("page 1 holds 500 rows", len(app.results.rows), 500)
check("Load more is on screen", more_visible(), True)
app._load_more()
wait_search()
check("page 2 → 1000 rows", len(app.results.rows), 1000)
check("no duplicate rows", len({r["path"] for r in app.results.rows}), 1000)

print("\n== sorting re-queries the database ==")
app._on_sort("name", False)
wait_search()
check("sort resets to page 1", len(app.results.rows), 500)
names = [r["name"] for r in app.results.rows]
check("rows are ordered by name", names == sorted(names, key=str.lower), True)
app._on_sort("modified", True)
wait_search()
first = app.results.rows[0]
check("newest first by modified", (first["name"], round(first["modified_ts"] - now, 1)),
      ("Quarterly_Report_Q3_0.docx", 0.0))

print("\n== file-type filters ==")
app.kind_selection.toggle("folder")
wait_search()
check("selection is folders only", app.kind_selection.values(), {"folder"})
check("only directories come back", all(r["is_dir"] for r in app.results.rows), True)
app.kind_selection.toggle("folder")
app.kind_selection.toggle("pdf")
root.update()
run_search("test")
check("PDF filter returns .pdf", {r["name"].split(".")[-1] for r in app.results.rows}, {"pdf"})
check("count reflects the filter", "result" in app.count_lbl.cget("text"), True)
app.kind_selection.toggle("pdf")
root.update()
check("back to all types", app.kind_selection.values(), set())

database.bulk_insert([
    row("diagram.vsdx", "C:/work/diagram.vsdx", 100, 1, 0, "local", "C:\\work"),
    row("diagram.VSSX", "C:/work/diagram.VSSX", 100, 2, 0, "local", "C:\\work"),
    row("diagram.pptx", "C:/work/diagram.pptx", 100, 3, 0, "local", "C:\\work"),
])
run_search("diagram")
app._on_kind_from_sidebar("visio")
wait_search()
check("Visio sidebar filter selected", app.kind_selection.values(), {"visio"})
check("Visio sidebar row active", app.sidebar.kind, {"visio"})
check("Visio returns drawings and stencils", {r["name"] for r in app.results.rows},
      {"diagram.vsdx", "diagram.VSSX"})
app._on_kind_from_sidebar("slide")
wait_search()
check("multiple sidebar types combine", {r["name"] for r in app.results.rows},
      {"diagram.vsdx", "diagram.VSSX", "diagram.pptx"})
check("multiple sidebar types stay active", app.sidebar.kind, {"visio", "slide"})
app._on_kind_from_sidebar("all")
wait_search()
check("Visio filter clears", len(app.results.rows), 3)

print("\n== preview pane ==")
run_search("test")
app.results._select(0)
root.update()
check("preview shows the selected row", app.preview.row is app.results.rows[0], True)
folder_idx = next(i for i, r in enumerate(app.results.rows) if r["is_dir"])
app.results._select(folder_idx)
root.update()
items_label = app.preview.rows["Items"].val_lbl
deadline = time.monotonic() + 5
while items_label.cget("text") == "counting…" and time.monotonic() < deadline:
    root.update()
    time.sleep(0.01)
summary = items_label.cget("text")
check("folder preview counts its contents", summary.startswith("2 items"), True)
# Reproduce the late availability repaint independently of worker scheduling.
app.preview.show(app.results.selected_row())
check("availability repaint preserves folder summary", items_label.cget("text"), summary)
# The CI virtual display may be too narrow for a preview. Force only the
# width decision while checking the toggle; responsive width is checked above.
original_preview_fits = app._preview_fits
try:
    app._preview_fits = lambda: False
    app._sync_preview_layout()
    root.update()
    check("preview yields space on a narrow window",
          app.preview.card.canvas.winfo_manager(), "")
    check("preview toggle disables on a narrow window", app.btn_preview.disabled, True)
    app._preview_fits = lambda: True
    app._sync_preview_layout()
    root.update()
    check("preview can appear with room", app.preview.card.canvas.winfo_manager(), "pack")
    app._toggle_preview()
    root.update()
    check("preview hides", app.preview.card.canvas.winfo_manager(), "")
    app._toggle_preview()
    root.update()
    check("preview shows again", app.preview.card.canvas.winfo_manager(), "pack")
finally:
    app._preview_fits = original_preview_fits
    app._sync_preview_layout()

print("\n== recents / favorites / history / settings views ==")
app._show_view("recents")
wait_search()
check("recents view active", app._view, "recents")
check("recents shows rows", len(app.results.rows) > 0, True)
check("recents is newest-first",
      app.results.rows[0]["name"], "Quarterly_Report_Q3_0.docx")
app._show_view("favorites")
root.update()
check("favorites empty state", len(app.results.rows), 0)
check("empty state explains how to add",
      "Add to favorites" in app.results.empty_text, True)
store.add_favorite(HOME + r"\source\qa\Test Automation\Test Plan.xlsx")
_details_gate = threading.Event()
_load_details = app._load_favorite_details
app._load_favorite_details = lambda *_args: _details_gate.wait(2)
started = time.perf_counter()
app._show_view("favorites")
check("favorite details do not block tab switch",
      time.perf_counter() - started < 0.25, True)
_details_gate.set()
app._load_favorite_details = _load_details
root.update()
check("favorite appears", [r["name"] for r in app.results.rows], ["Test Plan.xlsx"])
app._toggle_favorite(HOME + r"\source\qa\Test Automation\Test Plan.xlsx")
root.update()
check("favorite removed", len(app.results.rows), 0)
app._show_view("history")
root.update()
check("history view active", app._view, "history")
store.push_history("test", 11)
app._refresh_history()
root.update()
check("history lists the query", [r["title"] for r in app.history_list.rows], ["test"])
check("search card is hidden in history", app._search_host.winfo_manager(), "")
app._run_history("test")
root.update()
check("clicking history returns to search", app._view, "search")
app._show_view("settings")
root.update()
check("settings view active", app._view, "settings")
check("locations panel is shown", app.locations.frame.winfo_manager(), "pack")
check("search card hidden in settings", app._search_host.winfo_manager(), "")
app._show_view("search")
root.update()
check("search card is back", app._search_host.winfo_manager(), "pack")

print("\n== a failing search is reported, not hidden ==")
_orig = database.search_files
database.search_files = lambda *a, **k: {"rows": [], "total": 0, "error": "OperationalError: boom"}
run_search("report")
database.search_files = _orig
check("empty-state names the failure",
      "Search failed — OperationalError: boom" in app.results.empty_text, True)
check("log path shown to the user", applog.LOG_PATH in app.results.empty_text, True)
check("status bar shows the failure", app.status_lbl.cget("text").startswith("Search failed"), True)

print("\n== Tk callback exceptions are logged and surfaced ==")
dialog_calls.clear()
app._on_tk_exception(ValueError, ValueError("boom in a callback"), None)
check("one dialog shown", len(dialog_calls), 1)
check("dialog points at the log", applog.LOG_PATH in dialog_calls[0][2], True)

print("\n== table column width and order ==")


class _E:
    def __init__(self, x):
        self.x = x


_r = app.results
_r.col_order = ["name", "path", "size", "modified", "source"]
_c = _r._col_x()
_w0 = _c["size"][1] - _c["size"][0]
_edges = dict((c, x) for x, c in _r._col_boundaries())
_r._on_header_press(_E(_edges["size"]))
_r._on_header_motion(_E(_edges["size"] + 40))
_r._on_header_release(_E(_edges["size"] + 40))
root.update()
_c2 = _r._col_x()
check("dragging a boundary widens the column",
      _c2["size"][1] - _c2["size"][0] > _w0, True)
check("the width is saved", isinstance(main.theming.get_pref("column_widths"), dict), True)
_r._on_header_double(_E((_c2["size"][0] + _c2["size"][1]) // 2
                        + (_c2["size"][1] - _c2["size"][0]) // 2))
root.update()
_c3 = _r._col_x()
check("double-clicking the boundary resets the width",
      abs((_c3["size"][1] - _c3["size"][0]) - _w0) <= 2, True)

print("\n== inverse graphite appearance ==")
theme_row = {"name": "Design notes.pdf", "path": r"C:\Example\Design notes.pdf",
             "source": "local", "is_dir": False, "size_text": "4 KB",
             "modified_text": "Today"}
app.results.set_rows([theme_row])
app.results.selected = 0
app.results._notify_select()
selected_before = app.results.selected
view_before = app._view
app._on_theme_change("dark")
root.update()
check("dark appearance applies", app.t.mode, "dark")
check("dark canvas matches the chosen graphite", app.t.surface_base, "#181818")
check("dark raised surface", app.t.surface_raised, "#222222")
check("appearance is saved", main.theming.get_theme_pref(), "dark")
check("dark window background", root.cget("bg"), app.t.surface_base)
check("dark search background", app.search.canvas.cget("bg"), app.t.surface_raised)
check("dark preview background", app.preview.head.cget("bg"), app.t.surface_raised)
check("dark settings toolbar", app.locations.bar.cget("bg"), app.t.surface_raised)
check("dark activity card surround", app.activity_card.canvas.cget("bg"), app.t.surface_base)
check("dark activity card body", app.activity_card.body.cget("bg"), app.t.surface_raised)
check("current view survives", app._view, view_before)
check("selection survives", app.results.selected, selected_before)
check("results list re-themed", app.results.theme is app.t, True)
check("preview re-themed", app.preview.theme is app.t, True)
check("file-type selection survives theme", app.kind_selection.values(), set())
check("on-accent ink derived from the accent",
      app.t.on_accent in ("#ffffff", "#101014"), True)
app._toggle_theme()
root.update()
check("appearance toggle returns to light", app.t.mode, "light")
check("light appearance is saved", main.theming.get_theme_pref(), "light")
check("light preview background", app.preview.head.cget("bg"), app.t.surface_raised)
check("light activity card surround", app.activity_card.canvas.cget("bg"), app.t.surface_base)
app._show_view("activity")
check("Activity marks automatic refresh as a future build",
      app.activity_note.cget("text").splitlines()[0],
      "Automatic refresh is planned for a future build.")
with patch.object(app, "_start_indexing") as start:
    app.btn_refresh_now.command()
    check("Activity Refresh now starts a manual pass", start.call_count, 1)
root.update()
database.log_index_changes([("added", "C:/shared/Plan.docx", "onedrive")])
app._refresh_activity()
root.update()
check("activity uses a movable table", app.activity_list.mode, "activity")
check("Activity table has fine column dividers",
      any(app.activity_list.header.type(i) == "line" and
          app.activity_list.header.itemcget(i, "fill") == app.t.column_rule
          for i in app.activity_list.header.find_all()), True)
check("activity names an observed change", app.activity_list.rows[0]["action"], "added")
check("activity retains source", app.activity_list.rows[0]["source"], "onedrive")
_a = app.activity_list
_initial = list(_a.col_order)
_a.col_order = ["name", "path", "action", "detected", "source"]
_acols = _a._col_x()
_a._on_header_press(_E((_acols["action"][0] + _acols["action"][1]) // 2))
_a._on_header_motion(_E(0))
_a._on_header_release(_E(0))
check("activity columns can be reordered", _a._ordered_cols()[1], "action")
check("activity order is saved separately", main.theming.get_pref("activity_columns"),
      _a.col_order)
_a.col_order = _initial
app._on_theme_change("dark")
root.update()
check("activity is visible during theme switch", app.activity_card.canvas.winfo_manager(), "pack")
check("visible activity card uses dark theme", app.activity_card.theme is app.t, True)
check("visible activity surround is dark", app.activity_card.canvas.cget("bg"), app.t.surface_base)
app._on_theme_change("light")
root.update()
app._show_view("search")
root.update()

print("\n== diagnostics ==")
d = applog.diagnostics({"Indexed items": f"{database.get_total_count():,}"})
check("names the app version", f"Whereisit {main.__version__}" in d, True)
check("includes sqlite + python", ("SQLite" in d and "Python" in d), True)

print("\n== log file ==")
print("\n== slow search and close stay responsive ==")
slow_started = threading.Event()
release_slow = threading.Event()
real_search = database.search_files


def slow_search(query, *args, **kwargs):
    if query == "slow":
        slow_started.set()
        release_slow.wait(timeout=2)
        return {"rows": [], "total": 0, "error": None}
    return real_search(query, *args, **kwargs)


database.search_files = slow_search
app.search.var.set("slow")
started = time.perf_counter()
app._do_search()
check("slow query does not block Tk", time.perf_counter() - started < 0.5, True)
check("slow query reached worker", slow_started.wait(timeout=2), True)
app.search.var.set("test")
app._do_search()
check("explicit search consumes the typing debounce", app._debounce, None)
release_slow.set()
wait_search()
check("newer query wins", app.results.highlight, ("test",))
database.search_files = real_search

print("\n== location removal stays responsive ==")
remove_path = "C:/ui-remove"
database.add_location(remove_path)
database.bulk_insert([("remove_this.txt", remove_path + "/remove_this.txt", 1,
                       time.time(), 0, remove_path, "local")])
removal_started = threading.Event()
release_removal = threading.Event()
real_remove = database.remove_location


def slow_remove(path):
    removal_started.set()
    release_removal.wait(timeout=2)
    return real_remove(path, batch_size=1)


database.remove_location = slow_remove
started = time.perf_counter()
app._remove_location(remove_path)
check("remove does not block Tk", time.perf_counter() - started < 0.5, True)
check("remove reaches worker", removal_started.wait(timeout=2), True)
root.update()
check("window responds while removal waits", app._removing_location, remove_path)
release_removal.set()
deadline = time.monotonic() + 5
while app._removing_location and time.monotonic() < deadline:
    root.update()
    time.sleep(0.01)
check("removal finishes", app._removing_location, None)
check("removed file absent from search", database.search_files("remove_this")["total"], 0)
database.remove_location = real_remove

stop_requested = threading.Event()
app._indexer.is_indexing = True
app._indexer.request_stop = stop_requested.set
app._indexer.stop = lambda: (_ for _ in ()).throw(AssertionError("blocking stop called"))
started = time.perf_counter()
app._on_close()
check("close requests indexing stop", stop_requested.is_set(), True)
check("close does not wait for indexing", time.perf_counter() - started < 1.0, True)
log_text = io.open(applog.LOG_PATH, encoding="utf-8").read()
check("startup recorded", "window up —" in log_text, True)
check("search failure recorded", "search failed for 'report'" in log_text, True)
check("callback exception recorded", "unhandled exception in a Tk callback" in log_text, True)
check("shutdown recorded", "shutting down" in log_text, True)

print()
if FAIL:
    print(f"{len(FAIL)} CHECK(S) FAILED: {FAIL}")
    sys.exit(1)
print("ALL APP CHECKS PASSED")
