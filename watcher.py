"""Continuous change watching for Whereisit (roadmap Phase 2).

Windows-only, standard library only. One daemon thread per location sits in a
blocking ReadDirectoryChangesW call and wakes only when that location changes —
no polling, no idle cost, nothing to keep in sync.

The callback runs on a watcher thread and must not touch Tk: main.py only pushes
the location onto a queue that a Tk poll drains, and debounces the pass.
"""
from __future__ import annotations

import ctypes
import os
import queue
import threading
from ctypes import wintypes

import applog

# ── Win32 constants (winbase.h) ───────────────────────────────────────────────
FILE_LIST_DIRECTORY = 0x0001
FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
FILE_SHARE_DELETE = 0x00000004
OPEN_EXISTING = 3
FILE_FLAG_BACKUP_SEMANTICS = 0x02000000

FILE_NOTIFY_CHANGE_FILE_NAME = 0x00000001
FILE_NOTIFY_CHANGE_DIR_NAME = 0x00000002
FILE_NOTIFY_CHANGE_SIZE = 0x00000008
FILE_NOTIFY_CHANGE_LAST_WRITE = 0x00000010
WATCH_FLAGS = (FILE_NOTIFY_CHANGE_FILE_NAME | FILE_NOTIFY_CHANGE_DIR_NAME
               | FILE_NOTIFY_CHANGE_SIZE | FILE_NOTIFY_CHANGE_LAST_WRITE)

_BUF_BYTES = 64 * 1024

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)

_CreateFileW = _k32.CreateFileW
_CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                         ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                         ctypes.c_void_p]
_CreateFileW.restype = ctypes.c_void_p

_ReadDirectoryChangesW = _k32.ReadDirectoryChangesW
_ReadDirectoryChangesW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
                                   wintypes.BOOL, wintypes.DWORD,
                                   ctypes.POINTER(wintypes.DWORD),
                                   ctypes.c_void_p, ctypes.c_void_p]
_ReadDirectoryChangesW.restype = wintypes.BOOL

_CloseHandle = _k32.CloseHandle
_CloseHandle.argtypes = [ctypes.c_void_p]
_CloseHandle.restype = wintypes.BOOL

_CancelIoEx = _k32.CancelIoEx
_CancelIoEx.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
_CancelIoEx.restype = wintypes.BOOL

_INVALID_HANDLE = ctypes.c_void_p(-1).value


class DirectoryWatcher:
    """Watch a set of folders for changes, one blocking thread each.

    on_change(path) is called (on a watcher thread) when something under `path`
    changed; it may be called again for the same path and must be cheap.
    """

    def __init__(self, on_change):
        self.on_change = on_change
        self._log = applog.get_logger("watcher")
        self._roots: dict[str, dict] = {}
        self._session: threading.Event | None = None
        self._requests: queue.Queue = queue.Queue()
        threading.Thread(target=self._manage, daemon=True, name="WatchSetup").start()

    @property
    def active(self) -> bool:
        return self._session is not None

    # ── lifecycle ─────────────────────────────────────────────────────────────

    def start(self, locations) -> None:
        """Request a fresh set of watches without waiting for network I/O."""
        if self._session is not None:
            self._session.set()
        self._session = threading.Event()
        self._requests.put((self._session, list(locations)))

    def stop(self) -> None:
        if self._session is not None:
            self._session.set()
            self._session = None
            self._requests.put((None, ()))

    def close(self) -> None:
        self.stop()
        self._requests.put(None)

    def _manage(self) -> None:
        while True:
            request = self._requests.get()
            try:
                while request is not None:
                    request = self._requests.get_nowait()
            except queue.Empty:
                pass
            self._close_handles()
            if request is None:
                return
            session, locations = request
            if session is not None:
                self._open_handles(session, locations)

    def _open_handles(self, stopped, locations) -> None:
        for path, _kind in locations:
            if stopped.is_set():
                break
            try:
                if not os.path.isdir(path):
                    continue
                if stopped.is_set():
                    break
                handle = _CreateFileW(path, FILE_LIST_DIRECTORY,
                                      FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                                      None, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, None)
                if not handle or handle == _INVALID_HANDLE:
                    raise OSError(ctypes.get_last_error(), "CreateFileW rejected the path")
                if stopped.is_set():
                    _CloseHandle(handle)
                    break
                thread = threading.Thread(target=self._watch, args=(path, handle, stopped),
                                          daemon=True, name="WhereIsIt.Watch")
                self._roots[path] = {"handle": handle, "thread": thread}
                thread.start()
            except Exception as exc:                       # a bad root must not stop the rest
                self._log.warning("not watching %s: %s", path, exc)
        if self._roots:
            self._log.info("watching %d location(s) for changes", len(self._roots))

    def _close_handles(self) -> None:
        for path, state in list(self._roots.items()):
            try:
                _CancelIoEx(state["handle"], None)         # unblock the pending read
            except Exception:
                pass
            try:
                _CloseHandle(state["handle"])
            except Exception:
                pass
        self._roots.clear()

    def roots(self) -> list[str]:
        return list(self._roots)

    # ── the watcher thread ────────────────────────────────────────────────────

    def _watch(self, root: str, handle, stopped) -> None:
        buf = ctypes.create_string_buffer(_BUF_BYTES)
        returned = wintypes.DWORD(0)
        while not stopped.is_set():
            try:
                ok = _ReadDirectoryChangesW(handle, buf, _BUF_BYTES, True,
                                            WATCH_FLAGS, ctypes.byref(returned),
                                            None, None)
            except Exception:
                break
            if not ok or stopped.is_set():
                break                                      # stopped, or the handle died
            # A returned length of 0 means "the buffer overflowed": treat it as
            # a change too — the incremental pass sorts out what actually moved.
            try:
                self.on_change(root)
            except Exception:
                self._log.exception("the change callback failed for %s", root)
