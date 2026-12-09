"""Smoke the Windows client-drawn frame and its real window commands."""
import ctypes
import os
import sys
import tempfile
import threading
import time
import tkinter as tk
from unittest.mock import patch


if sys.platform != "win32":
    print("SKIP  Windows custom frame requires Win32")
    raise SystemExit(0)

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ["WHEREISIT_DATA_DIR"] = os.path.join(
    tempfile.gettempdir(), "wii_test_window_frame")

import database  # noqa: E402
import main  # noqa: E402
import theme  # noqa: E402
from window_frame import (  # noqa: E402
    HTMAXBUTTON, HTTOPLEFT, POINT, RECT, WM_NCHITTEST, WM_NCLBUTTONDOWN,
)


theme.set_pref("sensitive_notice_ack", True)
database.init_db()
database.set_setting("onedrive_prompted", "1")
database.set_setting("setup_completed", "1")
root = tk.Tk()
app = main.WhereIsItApp(root)


def pump_until(ready, failure):
    deadline = time.monotonic() + 3
    while not ready() and time.monotonic() < deadline:
        root.update()
        time.sleep(0.01)
    assert ready(), failure


def check_restore_after_stopping():
    scan_started = threading.Event()
    scan_returned = threading.Event()
    release_io = threading.Event()
    with tempfile.TemporaryDirectory(prefix="wii-offline-share-") as share:
        database.add_location(share, "network")
        name = "offline_share_search_fixture.txt"
        database.bulk_insert([(name, os.path.join(share, name), 1, time.time(),
                               0, share, "network")])
        scan_dir = app._indexer._scan_dir

        def blocked_scan(path, stopped):
            if path != share:
                return scan_dir(path, stopped)
            scan_started.set()
            release_io.wait(timeout=10)
            scan_returned.set()
            return None, []

        with patch.object(app._indexer, "_scan_dir", side_effect=blocked_scan):
            try:
                app._minimize_window()
                root.update()
                assert root.state() == "iconic"
                app._index_one_location(share)
                pump_until(scan_started.is_set, "scanner never reached the directory")
                app._stop_indexing()
                pump_until(lambda: not app._indexing,
                           "index cancellation waited for blocked network I/O")
                assert app.status_lbl.cget("text").startswith("Indexing stopped")
                root.deiconify()
                root.update()
                assert root.state() == "normal"
                app.search.var.set("offline_share_search_fixture")
                app._do_search()
                generation = app._search_generation
                pump_until(lambda: app._search_applied_generation >= generation,
                           "search did not return after restoring")
                assert app.results.rows[0]["name"] == name
                assert not scan_returned.is_set(), "search waited for the stalled scanner"
            finally:
                app._indexer.request_stop()
                release_io.set()
                app._indexer.wait_stopped()
                database.remove_location(share)
    print("PASS  restore and search after Stop while a manual network scan is blocked")


try:
    root.update()
    hwnd = app._window_frame.hwnd
    assert hwnd and app.btn_close.winfo_exists()

    user32 = ctypes.windll.user32
    window = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(window))
    client_origin = POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(client_origin))
    assert (client_origin.x, client_origin.y) == (window.left, window.top), \
        "the native title bar still consumes client space"

    user32.SendMessageW.restype = ctypes.c_ssize_t
    user32.SendMessageW.argtypes = (ctypes.c_void_p, ctypes.c_uint,
                                    ctypes.c_size_t, ctypes.c_ssize_t)

    def hit(x, y):
        point = ((y & 0xFFFF) << 16) | (x & 0xFFFF)
        return user32.SendMessageW(hwnd, WM_NCHITTEST, 0, point)

    assert hit(window.left + 2, window.top + 2) == HTTOPLEFT
    assert hit(window.right - app.t.px(69),
               window.top + app.t.px(30)) == HTMAXBUTTON
    print("PASS  no native title strip; resize and Snap hit areas are present")

    user32.SendMessageW(hwnd, WM_NCLBUTTONDOWN, HTMAXBUTTON, 0)
    root.update()
    assert root.state() == "zoomed" and app.btn_maximize.maximized
    assert root.winfo_rootx() == 0 and root.winfo_rooty() == 0
    app._toggle_maximize()
    root.update()
    assert root.state() == "normal"
    app._minimize_window()
    root.update()
    assert root.state() == "iconic"
    root.deiconify()
    root.update()
    print("PASS  maximise, restore, minimise and taskbar restore")
    check_restore_after_stopping()

    # Exercise the real caption drag. A synthetic hit test alone missed a
    # synchronous Win32/Tk re-entry crash in the packaged application.
    app._show_view("settings")
    root.lift()
    root.focus_force()
    user32.SetForegroundWindow(hwnd)
    root.update()
    before = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(before))
    original_cursor = POINT()
    user32.GetCursorPos(ctypes.byref(original_cursor))
    drag_x = app.title_lbl.winfo_rootx() + app.t.px(15)
    drag_y = app.title_lbl.winfo_rooty() + app.t.px(10)
    done = threading.Event()
    drag_calls = []
    native_drag = app._window_frame.drag

    def tracked_drag():
        drag_calls.append(True)
        native_drag()

    app._window_frame.drag = tracked_drag

    def move_mouse():
        try:
            user32.SetCursorPos(drag_x, drag_y)
            time.sleep(0.1)
            user32.mouse_event(0x0002, 0, 0, 0, 0)  # left down
            time.sleep(0.1)
            for step in range(1, 6):
                user32.SetCursorPos(drag_x + step * 16, drag_y + step * 8)
                time.sleep(0.04)
            user32.mouse_event(0x0004, 0, 0, 0, 0)  # left up
        finally:
            done.set()

    threading.Thread(target=move_mouse, daemon=True).start()
    deadline = time.monotonic() + 3
    try:
        while not done.is_set() and time.monotonic() < deadline:
            root.update()
            time.sleep(0.01)
        root.update()
    finally:
        user32.SetCursorPos(original_cursor.x, original_cursor.y)
    after = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(after))
    assert done.is_set() and drag_calls and root.winfo_exists()
    assert (after.left, after.top) != (before.left, before.top), \
        "dragging the header did not move the window"
    print("PASS  dragging the header moves the window without closing it")

    # Hit-test messages sent directly to the wrapper do not prove a user can
    # reach that wrapper through the Tk widgets covering the client area.
    for edge, dx, dy in (
        ("left", -32, 0), ("right", 32, 0), ("top", 0, -24),
        ("bottom", 0, 24), ("top-left", -24, -24),
        ("top-right", 24, -24), ("bottom-left", -24, 24),
        ("bottom-right", 24, 24),
    ):
        root.geometry("1100x700+140+140")
        root.update()
        user32.GetWindowRect(hwnd, ctypes.byref(before))
        inset = 5 if "-" in edge else 2  # stay inside DWM's rounded corners
        x = (before.left + inset if "left" in edge else before.right - inset
             if "right" in edge else (before.left + before.right) // 2)
        y = (before.top + inset if "top" in edge else before.bottom - inset
             if "bottom" in edge else (before.top + before.bottom) // 2)
        done.clear()

        def resize_mouse(x=x, y=y, dx=dx, dy=dy):
            try:
                user32.SetCursorPos(x, y)
                time.sleep(0.1)
                user32.mouse_event(0x0002, 0, 0, 0, 0)
                time.sleep(0.1)
                for step in range(1, 5):
                    user32.SetCursorPos(x + dx * step // 4, y + dy * step // 4)
                    time.sleep(0.04)
            finally:
                user32.mouse_event(0x0004, 0, 0, 0, 0)
                done.set()

        threading.Thread(target=resize_mouse, daemon=True).start()
        deadline = time.monotonic() + 3
        try:
            while not done.is_set() and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            root.update()
        finally:
            user32.SetCursorPos(original_cursor.x, original_cursor.y)
        user32.GetWindowRect(hwnd, ctypes.byref(after))
        assert done.is_set() and root.winfo_exists()
        assert after.right - after.left > before.right - before.left or dx == 0, edge
        assert after.bottom - after.top > before.bottom - before.top or dy == 0, edge
    print("PASS  real mouse drags resize all four edges and all four corners")

    app._toggle_preview()
    root.update()
    actions_end = app.btn_about.canvas.winfo_rootx() + \
        app.btn_about.canvas.winfo_width()
    assert actions_end <= app._caption_host.winfo_rootx(), \
        "header actions overlap the window controls without preview"
    app._on_theme_change("dark")
    root.update()
    assert app.btn_close.theme.mode == "dark"
    app._set_zoom(1.1)
    root.update()
    assert app.btn_close.winfo_exists() and app._window_frame.hwnd
    print("PASS  controls survive preview, theme and zoom changes")
finally:
    app._on_close()

print("ALL WINDOW FRAME CHECKS PASSED")
