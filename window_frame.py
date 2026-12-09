"""Windows client-drawn frame for the main Tk window.

The normal overlapped window styles stay in place for taskbar, resize, and Snap.
Only its non-client layout is replaced, following Microsoft's DWM custom-frame
guidance. Dialogs keep their native title bars.
"""
from __future__ import annotations

import ctypes
import logging
import sys
import tkinter as tk
from ctypes import wintypes


log = logging.getLogger("whereisit")


WM_NCCALCSIZE = 0x0083
WM_NCHITTEST = 0x0084
WM_GETMINMAXINFO = 0x0024
WM_NCLBUTTONDOWN = 0x00A1
HTCLIENT = 1
HTCAPTION = 2
HTMAXBUTTON = 9
HTLEFT, HTRIGHT, HTTOP, HTTOPLEFT, HTTOPRIGHT = 10, 11, 12, 13, 14
HTBOTTOM, HTBOTTOMLEFT, HTBOTTOMRIGHT = 15, 16, 17
SWP_FRAMECHANGED = 0x0020
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
MONITOR_DEFAULTTONEAREST = 2
GWL_WNDPROC = -4


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class RECT(ctypes.Structure):
    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                ("right", wintypes.LONG), ("bottom", wintypes.LONG)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", RECT),
                ("rcWork", RECT), ("dwFlags", wintypes.DWORD)]


class MINMAXINFO(ctypes.Structure):
    _fields_ = [("ptReserved", POINT), ("ptMaxSize", POINT),
                ("ptMaxPosition", POINT), ("ptMinTrackSize", POINT),
                ("ptMaxTrackSize", POINT)]


class WindowsFrame:
    """Remove the visible caption while retaining the native overlapped HWND."""

    def __init__(self, root, min_width: int, min_height: int, border: int):
        self.root = root
        self.min_width = min_width
        self.min_height = min_height
        self.border = max(6, border)
        self.hwnd = None
        self._old_proc = None
        self._callback = None
        self._max_command = None
        self._max_hover = None
        self._max_region = None
        self._max_is_hovered = False
        self._resize_handles = {}
        if sys.platform == "win32":
            self._install()

    def _install(self):
        user32 = ctypes.windll.user32
        user32.GetParent.argtypes = (wintypes.HWND,)
        user32.GetParent.restype = wintypes.HWND
        user32.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND,
                                        ctypes.c_int, ctypes.c_int,
                                        ctypes.c_int, ctypes.c_int, wintypes.UINT)
        user32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(RECT))
        user32.IsZoomed.argtypes = (wintypes.HWND,)
        user32.SendMessageW.argtypes = (wintypes.HWND, wintypes.UINT,
                                        wintypes.WPARAM, wintypes.LPARAM)
        user32.SendMessageW.restype = ctypes.c_ssize_t
        root_id = self.root.winfo_id()
        self.hwnd = user32.GetParent(root_id) or root_id
        self._proc_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND,
                                             wintypes.UINT, wintypes.WPARAM,
                                             wintypes.LPARAM)
        self._callback = self._proc_type(self._wndproc)
        set_proc = user32.SetWindowLongPtrW
        set_proc.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_void_p)
        set_proc.restype = ctypes.c_void_p
        self._old_proc = set_proc(self.hwnd, GWL_WNDPROC,
                                  ctypes.cast(self._callback, ctypes.c_void_p))
        if not self._old_proc:
            self._callback = None
            self.hwnd = None
            raise ctypes.WinError()
        user32.SetWindowPos(self.hwnd, None, 0, 0, 0, 0,
                            SWP_FRAMECHANGED | SWP_NOMOVE | SWP_NOSIZE |
                            SWP_NOZORDER | SWP_NOACTIVATE)
        try:
            rounded = ctypes.c_int(2)  # DWMWCP_ROUND, Windows 11
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                self.hwnd, 33, ctypes.byref(rounded), ctypes.sizeof(rounded))
        except OSError:
            log.debug("Windows rounded-corner preference unavailable", exc_info=True)

    def _default(self, hwnd, msg, wparam, lparam):
        call = ctypes.windll.user32.CallWindowProcW
        call.argtypes = (ctypes.c_void_p, wintypes.HWND, wintypes.UINT,
                         wintypes.WPARAM, wintypes.LPARAM)
        call.restype = ctypes.c_ssize_t
        return call(self._old_proc, hwnd, msg, wparam, lparam)

    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_NCCALCSIZE and wparam:
                if ctypes.windll.user32.IsZoomed(hwnd):
                    work = self._work_area(hwnd)
                    if work:
                        client = ctypes.cast(lparam, ctypes.POINTER(RECT)).contents
                        client.left = max(client.left, work.left)
                        client.top = max(client.top, work.top)
                        client.right = min(client.right, work.right)
                        client.bottom = min(client.bottom, work.bottom)
                return 0
            if msg == WM_NCHITTEST:
                return self._hit_test(hwnd, lparam)
            if msg == WM_GETMINMAXINFO:
                self._minmax(hwnd, lparam)
                return 0
            if msg == WM_NCLBUTTONDOWN and wparam == HTMAXBUTTON:
                if self._max_command:
                    self.root.after_idle(self._max_command)
                return 0
        except Exception:
            # A ctypes callback must always return to Windows, even if a
            # transient geometry query fails during window destruction.
            log.exception("Windows frame message handling failed")
        return self._default(hwnd, msg, wparam, lparam)

    def _hit_test(self, hwnd, lparam):
        rect = RECT()
        ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))
        screen_x = ctypes.c_short(lparam & 0xFFFF).value
        screen_y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
        x, y = screen_x - rect.left, screen_y - rect.top
        width, height = rect.right - rect.left, rect.bottom - rect.top
        on_max = False
        if self._max_region:
            left_offset, right_offset, top_offset, bottom_offset = self._max_region
            on_max = (width - left_offset <= x < width - right_offset
                      and top_offset <= y < bottom_offset)
        if on_max != self._max_is_hovered:
            self._max_is_hovered = on_max
            if self._max_hover:
                self.root.after_idle(lambda value=on_max: self._max_hover(value))
        if ctypes.windll.user32.IsZoomed(hwnd):
            return HTMAXBUTTON if on_max else HTCLIENT
        left, right = x < self.border, x >= width - self.border
        top, bottom = y < self.border, y >= height - self.border
        if top:
            return HTTOPLEFT if left else HTTOPRIGHT if right else HTTOP
        if bottom:
            return HTBOTTOMLEFT if left else HTBOTTOMRIGHT if right else HTBOTTOM
        if left:
            return HTLEFT
        if right:
            return HTRIGHT
        return HTMAXBUTTON if on_max else HTCLIENT

    def set_maximize_button(self, scale, command, hover):
        """Expose the custom maximise hit area to the Windows Snap flyout."""
        self._max_region = (scale(92), scale(46), scale(14), scale(52))
        self._max_command = command
        self._max_hover = hover

    def refresh_resize_border(self):
        """Keep a reachable resize surface above Tk's child windows.

        Child HWNDs cover the client-drawn frame, so Windows does not send the
        wrapper a hit test when the pointer is over those children. Thin Tk
        handles expose the native resize operation on every edge and corner.
        """
        if not self.hwnd:
            return
        b = self.border
        w, h = self.root.winfo_width(), self.root.winfo_height()
        regions = {
            HTLEFT: (0, b, b, h - 2 * b, "size_we"),
            HTRIGHT: (w - b, b, b, h - 2 * b, "size_we"),
            HTTOP: (b, 0, w - 2 * b, b, "size_ns"),
            HTBOTTOM: (b, h - b, w - 2 * b, b, "size_ns"),
            HTTOPLEFT: (0, 0, b, b, "size_nw_se"),
            HTTOPRIGHT: (w - b, 0, b, b, "size_ne_sw"),
            HTBOTTOMLEFT: (0, h - b, b, b, "size_ne_sw"),
            HTBOTTOMRIGHT: (w - b, h - b, b, b, "size_nw_se"),
        }
        maximized = self.root.state() == "zoomed"
        for hit, (x, y, width, height, cursor) in regions.items():
            handle = self._resize_handles.get(hit)
            if handle is None or not handle.winfo_exists():
                handle = tk.Frame(self.root, bd=0, highlightthickness=0,
                                  cursor=cursor)
                handle.bind("<Button-1>", lambda _e, edge=hit: self._begin_drag(edge))
                self._resize_handles[hit] = handle
            handle.configure(bg=self.root.cget("bg"))
            if maximized:
                handle.place_forget()
            else:
                handle.place(x=x, y=y, width=max(1, width), height=max(1, height))
                handle.lift()

    def _minmax(self, hwnd, lparam):
        area = self._monitor_area(hwnd)
        if area:
            work, whole = area
            data = ctypes.cast(lparam, ctypes.POINTER(MINMAXINFO)).contents
            data.ptMaxPosition.x = work.left - whole.left
            data.ptMaxPosition.y = work.top - whole.top
            data.ptMaxSize.x = work.right - work.left
            data.ptMaxSize.y = work.bottom - work.top
            data.ptMinTrackSize.x = self.min_width
            data.ptMinTrackSize.y = self.min_height

    def _work_area(self, hwnd):
        area = self._monitor_area(hwnd)
        return area[0] if area else None

    def _monitor_area(self, hwnd):
        user32 = ctypes.windll.user32
        user32.MonitorFromWindow.argtypes = (wintypes.HWND, wintypes.DWORD)
        user32.MonitorFromWindow.restype = wintypes.HANDLE
        user32.GetMonitorInfoW.argtypes = (wintypes.HANDLE,
                                           ctypes.POINTER(MONITORINFO))
        monitor = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(info)
        if monitor and user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return info.rcWork, info.rcMonitor
        return None

    def drag(self):
        self._begin_drag(HTCAPTION)

    def _begin_drag(self, hit):
        if self.hwnd:
            if hit != HTCAPTION and self.root.state() == "zoomed":
                return
            user32 = ctypes.windll.user32
            cursor = POINT()
            user32.GetCursorPos.argtypes = (ctypes.POINTER(POINT),)
            user32.GetCursorPos.restype = wintypes.BOOL
            user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT,
                                            wintypes.WPARAM, wintypes.LPARAM)
            user32.PostMessageW.restype = wintypes.BOOL
            if not user32.GetCursorPos(ctypes.byref(cursor)):
                log.warning("could not get cursor position for window drag")
                return
            user32.ReleaseCapture()
            # Queue the native move after Tk's mouse callback returns. Sending it
            # synchronously re-enters Tk's window procedure and can abort the EXE.
            point = ((cursor.y & 0xFFFF) << 16) | (cursor.x & 0xFFFF)
            if not user32.PostMessageW(self.hwnd, WM_NCLBUTTONDOWN, hit, point):
                log.warning("could not begin window drag")

    def close(self):
        for handle in self._resize_handles.values():
            if handle.winfo_exists():
                handle.destroy()
        self._resize_handles.clear()
        if not self.hwnd or not self._old_proc:
            return
        user32 = ctypes.windll.user32
        set_proc = user32.SetWindowLongPtrW
        set_proc.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_void_p)
        set_proc.restype = ctypes.c_void_p
        set_proc(self.hwnd, GWL_WNDPROC, self._old_proc)
        self._old_proc = None
        self.hwnd = None
        self._callback = None


class CaptionButton(tk.Canvas):
    """A keyboard-operable, theme-aware window control drawn in the app header."""

    def __init__(self, master, theme, kind: str, command):
        self.kind = kind
        self.theme = theme
        self.command = command
        self.hover = False
        self.maximized = False
        super().__init__(master, width=theme.px(46), height=theme.px(38),
                         highlightthickness=0, bd=0, takefocus=1,
                         bg=theme.surface_base, cursor="arrow")
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<Button-1>", lambda _e: self.command())
        self.bind("<Return>", lambda _e: self.command())
        self.bind("<space>", lambda _e: self.command())
        self.bind("<FocusIn>", lambda _e: self._draw())
        self.bind("<FocusOut>", lambda _e: self._draw())
        self._draw()

    def _enter(self, _event):
        self.hover = True
        self._draw()

    def _leave(self, _event):
        self.hover = False
        self._draw()

    def set_hover(self, value):
        if self.hover != value:
            self.hover = value
            self._draw()

    def set_theme(self, theme):
        self.theme = theme
        self.configure(width=theme.px(46), height=theme.px(38))
        self._draw()

    def set_maximized(self, value):
        if self.maximized != value:
            self.maximized = value
            self._draw()

    def _draw(self):
        t = self.theme
        self.delete("all")
        bg = (t.close_hover if self.kind == "close" else t.surface_hover) \
            if self.hover else t.surface_base
        fg = "#ffffff" if self.hover and self.kind == "close" else t.text_primary
        self.configure(bg=bg)
        cx, cy = t.px(23), t.px(19)
        r = t.px(5)
        stroke = max(1, t.px(1))
        if self.kind == "minimize":
            self.create_line(cx - r, cy, cx + r, cy, fill=fg, width=stroke)
        elif self.kind == "maximize":
            if self.maximized:
                self.create_rectangle(cx - r + t.px(2), cy - r - t.px(2),
                                      cx + r + t.px(2), cy + r - t.px(2),
                                      outline=fg, width=stroke)
                self.create_rectangle(cx - r - t.px(2), cy - r + t.px(2),
                                      cx + r - t.px(2), cy + r + t.px(2),
                                      outline=fg, fill=bg, width=stroke)
            else:
                self.create_rectangle(cx - r, cy - r, cx + r, cy + r,
                                      outline=fg, width=stroke)
        else:
            self.create_line(cx - r, cy - r, cx + r, cy + r, fill=fg, width=stroke)
            self.create_line(cx + r, cy - r, cx - r, cy + r, fill=fg, width=stroke)
        if self.focus_get() is self:
            self.create_rectangle(t.px(2), t.px(2), t.px(44), t.px(36),
                                  outline=t.accent, width=max(1, t.px(1)))
