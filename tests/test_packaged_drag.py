"""Smoke the built EXE's real mouse drag against an isolated app data folder."""
from __future__ import annotations

import ctypes
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes


if sys.platform != "win32":
    print("SKIP  packaged drag smoke requires Win32")
    raise SystemExit(0)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from version import __version__  # noqa: E402

EXE = Path(os.environ.get("WHEREISIT_EXE",
                          ROOT / "dist" / f"Whereisit-{__version__}" / "Whereisit.exe"))
if not EXE.is_file():
    raise SystemExit(f"Missing packaged app: {EXE}")

user32 = ctypes.windll.user32
# Match the application's DPI awareness so GetWindowRect and mouse coordinates
# use the same pixel space when the packaged process runs at a different scale.
ctypes.windll.shcore.SetProcessDpiAwareness(2)
user32.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND,
                                ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wintypes.UINT)


class RECT(ctypes.Structure):
    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                ("right", wintypes.LONG), ("bottom", wintypes.LONG)]


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND), ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND), ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND), ("hwndCaret", wintypes.HWND),
        ("rcCaret", RECT),
    ]


user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetGUIThreadInfo.argtypes = (wintypes.DWORD, ctypes.POINTER(GUITHREADINFO))
user32.GetGUIThreadInfo.restype = wintypes.BOOL


def wait_for_move_size(hwnd, active, gesture):
    """Windows processes the mouse button asynchronously. Wait for its resize loop."""
    thread = user32.GetWindowThreadProcessId(hwnd, None)
    info = GUITHREADINFO(ctypes.sizeof(GUITHREADINFO))
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        assert user32.GetGUIThreadInfo(thread, ctypes.byref(info)), gesture
        if (info.hwndMoveSize == hwnd) == active:
            return
        time.sleep(0.01)
    phase = "enter" if active else "leave"
    raise AssertionError(f"{gesture}: Windows did not {phase} the move/resize loop")


def windows() -> set[int]:
    found = set()
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def visit(hwnd, _unused):
        if user32.IsWindowVisible(hwnd):
            title = ctypes.create_unicode_buffer(128)
            user32.GetWindowTextW(hwnd, title, len(title))
            if title.value.lower() == "whereisit":
                found.add(hwnd)
        return True

    user32.EnumWindows(callback_type(visit), 0)
    return found


with tempfile.TemporaryDirectory(prefix="wii-packaged-drag-") as data_dir:
    env = os.environ.copy()
    env["WHEREISIT_DATA_DIR"] = data_dir
    os.environ["WHEREISIT_DATA_DIR"] = data_dir
    import database  # noqa: E402
    import theme  # noqa: E402

    database.init_db()
    database.set_setting("setup_completed", "1")
    theme.set_pref("sensitive_notice_ack", True)
    prior = windows()
    process = subprocess.Popen([str(EXE)], env=env)
    hwnd = None
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            new = windows() - prior
            if new:
                hwnd = next(iter(new))
                break
            if process.poll() is not None:
                raise AssertionError(f"packaged app exited during startup: {process.returncode}")
            time.sleep(0.1)
        assert hwnd, "packaged app did not open its main window"

        # Restore through the native system command used by the taskbar.
        for command, iconic in ((0xF020, True), (0xF120, False)):  # SC_MINIMIZE, SC_RESTORE
            assert user32.PostMessageW(hwnd, 0x0112, command, 0)  # WM_SYSCOMMAND
            deadline = time.monotonic() + 3
            while bool(user32.IsIconic(hwnd)) != iconic and time.monotonic() < deadline:
                time.sleep(0.05)
            assert bool(user32.IsIconic(hwnd)) == iconic and process.poll() is None
        print("PASS  packaged app minimizes and restores")

        user32.SetForegroundWindow(hwnd)
        time.sleep(0.5)  # finish the first layout before choosing caption pixels
        before = RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(before))
        width, height = before.right - before.left, before.bottom - before.top
        # The blank Preview heading is a draggable caption surface. Stay above
        # its bottom edge and clear of the window-control buttons.
        x = before.right - int(width * 0.17)
        y = before.top + int(height * 0.035)
        class POINT(ctypes.Structure):
            _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

        original = POINT()
        user32.GetCursorPos(ctypes.byref(original))
        try:
            user32.SetCursorPos(x, y)
            time.sleep(0.15)
            user32.mouse_event(0x0002, 0, 0, 0, 0)
            wait_for_move_size(hwnd, True, "header drag")
            for step in range(1, 6):
                user32.SetCursorPos(x - step * 16, y + step * 8)
                time.sleep(0.05)
        finally:
            user32.mouse_event(0x0004, 0, 0, 0, 0)
            wait_for_move_size(hwnd, False, "header drag")
            user32.SetCursorPos(original.x, original.y)
        time.sleep(0.5)
        assert process.poll() is None and user32.IsWindow(hwnd), \
            f"packaged app closed on drag: {process.poll()}"
        after = RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(after))
        assert (after.left, after.top) != (before.left, before.top), \
            "packaged app did not move when dragged"
        print("PASS  packaged app moves on drag and remains open")

        # Check the actual packaged child windows rather than sending synthetic
        # hit tests directly to the wrapper.
        for edge, dx, dy in (
            ("left", -24, 0), ("right", 24, 0), ("top", 0, -24),
            ("bottom", 0, 24), ("top-left", -24, -24),
            ("top-right", 24, -24), ("bottom-left", -24, 24),
            ("bottom-right", 24, 24),
        ):
            # Each gesture needs room on screen; cumulative growth can put the
            # bottom border behind the taskbar on a smaller test desktop.
            user32.SetWindowPos(hwnd, None, 100, 100, 1450, 950, 0x0004)
            time.sleep(0.2)
            user32.GetWindowRect(hwnd, ctypes.byref(before))
            inset = 6 if "-" in edge else 2
            x = (before.left + inset if "left" in edge else before.right - inset
                 if "right" in edge else (before.left + before.right) // 2)
            y = (before.top + inset if "top" in edge else before.bottom - inset
                 if "bottom" in edge else (before.top + before.bottom) // 2)
            try:
                user32.SetCursorPos(x, y)
                time.sleep(0.1)
                user32.mouse_event(0x0002, 0, 0, 0, 0)
                wait_for_move_size(hwnd, True, edge)
                for step in range(1, 5):
                    user32.SetCursorPos(x + dx * step // 4, y + dy * step // 4)
                    time.sleep(0.04)
            finally:
                user32.mouse_event(0x0004, 0, 0, 0, 0)
                wait_for_move_size(hwnd, False, edge)
                user32.SetCursorPos(original.x, original.y)
            time.sleep(0.15)
            assert process.poll() is None and user32.IsWindow(hwnd), edge
            user32.GetWindowRect(hwnd, ctypes.byref(after))
            assert after.right - after.left > before.right - before.left or dx == 0, edge
            assert after.bottom - after.top > before.bottom - before.top or dy == 0, edge
        print("PASS  packaged app resizes from all four edges and all four corners")
    finally:
        if hwnd and user32.IsWindow(hwnd):
            user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.terminate()
            process.wait(timeout=5)
