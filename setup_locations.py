"""Cheap, read-only location suggestions for the first-run guide.

Discovery reads Windows configuration and checks a few known folders. It never
walks a candidate tree or opens a file, so discovery does not start indexing.
"""
from __future__ import annotations

import ctypes
import os
import string
import sys

from onedrive import find_onedrive_roots
from sources import _windows_drive_type, classify_source

_KNOWN_FOLDERS = (
    ("Documents", "Personal", "Documents"),
    ("Desktop", "Desktop", "Desktop"),
    ("Downloads", "{374DE290-123F-4565-9164-39C4925E467B}", "Downloads"),
)


def _known_folder(registry_name: str, fallback: str) -> str:
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Explorer"
                                r"\User Shell Folders") as key:
                raw, _ = winreg.QueryValueEx(key, registry_name)
                path = os.path.normpath(os.path.expandvars(str(raw)))
                if os.path.isdir(path):
                    return path
        except OSError:
            pass
    return os.path.normpath(os.path.join(os.path.expanduser("~"), fallback))


def _windows_drives() -> list[tuple[str, str]]:
    """(root, kind) for mapped shares and secondary fixed drives."""
    if sys.platform != "win32":
        return []
    try:
        mask = int(ctypes.windll.kernel32.GetLogicalDrives())
    except (AttributeError, OSError):
        return []
    out = []
    system_drive = os.environ.get("SystemDrive", "C:").upper().rstrip("\\/")
    for i, letter in enumerate(string.ascii_uppercase):
        if not mask & (1 << i):
            continue
        root = letter + ":\\"
        kind = _windows_drive_type(root)
        if kind == 4:
            out.append((root, "network"))
        elif kind == 3 and root.rstrip("\\/") != system_drive:
            out.append((root, "local"))
    return out


def suggest_locations() -> list[dict]:
    """Return ordered suggestions with no recursive filesystem work."""
    suggestions = []
    seen = set()

    def add(label, path, kind, selected=False):
        path = os.path.normpath(path)
        key = os.path.normcase(path)
        if key in seen:
            return
        seen.add(key)
        suggestions.append({"label": label, "path": path,
                            "type": classify_source(path, kind),
                            "selected": bool(selected)})

    for name, path in find_onedrive_roots():
        add(f"OneDrive · {name}", path, "onedrive", selected=True)

    for path, kind in _windows_drives():
        label = (f"Mapped network drive · {path}" if kind == "network"
                 else f"Local drive · {path}")
        add(label, path, kind)

    for label, registry_name, fallback in _KNOWN_FOLDERS:
        path = _known_folder(registry_name, fallback)
        if os.path.isdir(path):
            add(label, path, "local", selected=(label == "Documents"))
    return suggestions


def without_nested_locations(locations: list[dict]) -> list[dict]:
    """Avoid indexing the same subtree twice when both parent and child are checked."""
    def contains(parent, child):
        try:
            return os.path.commonpath([parent, child]) == parent
        except ValueError:  # paths on different Windows drives
            return False

    ordered = sorted(locations, key=lambda r: len(os.path.normpath(r["path"])))
    kept = []
    for row in ordered:
        path = os.path.normcase(os.path.normpath(row["path"]))
        if not any(contains(os.path.normcase(os.path.normpath(parent["path"])), path)
                   for parent in kept):
            kept.append(row)
    return kept
