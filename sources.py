"""Classify locations without opening files or walking remote directories."""
import ctypes
import ntpath
import sys


def _windows_drive_type(root: str) -> int:
    """GetDriveTypeW expects a root with a trailing backslash; 4 is DRIVE_REMOTE."""
    if sys.platform != "win32":
        return 0
    try:
        get_type = ctypes.windll.kernel32.GetDriveTypeW
        get_type.argtypes = [ctypes.c_wchar_p]
        get_type.restype = ctypes.c_uint
        return int(get_type(root))
    except (AttributeError, OSError):
        return 0


def classify_source(path: str, fallback: str = "local", *, drive_cache=None,
                    detect_onedrive: bool = True, probe_drive: bool = True) -> str:
    """Network takes precedence over name heuristics, including on mapped drives.

    Keep a known network/cloud classification when a mapping is unavailable.
    An optional per-operation cache avoids querying Windows once per result row;
    it is never persisted, so remapping a drive is detected on the next operation.
    """
    path = str(path or "").replace("/", "\\")
    if path[:8].lower() == "\\\\?\\unc\\":
        path = "\\\\" + path[8:]
    elif path.startswith(("\\\\?\\", "\\\\.\\")):
        path = path[4:]
    if path.startswith("\\\\") or fallback == "network":
        return "network"
    drive, _ = ntpath.splitdrive(path)
    if probe_drive and len(drive) == 2 and drive[1] == ":":
        root = drive.upper() + "\\"
        cache = drive_cache if drive_cache is not None else {}
        if root not in cache:
            cache[root] = _windows_drive_type(root)
        if cache[root] == 4:
            return "network"
    if fallback == "onedrive":
        return "onedrive"
    if detect_onedrive and any(part == "onedrive" or part.startswith("onedrive - ")
                               for part in path.lower().split("\\")):
        return "onedrive"
    return fallback or "local"
