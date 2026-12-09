"""
OneDrive folder detection for Whereisit.

When users click "Add shortcut to OneDrive" on a SharePoint document library,
it appears as a regular subfolder inside their local OneDrive directory.
This module finds those OneDrive root folders so the file indexer can treat
them like any other local path — no cloud API or authentication needed.
"""
import os
import sys


def find_onedrive_roots() -> list[tuple[str, str]]:
    """
    Return [(display_name, local_path), ...] for every OneDrive folder found.

    Checks the Windows registry first, then falls back to scanning the user
    profile for directories whose names start with 'OneDrive'.
    """
    found: list[tuple[str, str]] = []
    seen: set[str] = set()

    # 1. Windows registry — most reliable source
    if sys.platform == "win32":
        try:
            import winreg
            accounts = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\OneDrive\Accounts",
            )
            idx = 0
            while True:
                try:
                    account = winreg.EnumKey(accounts, idx)
                    acct_key = winreg.OpenKey(accounts, account)
                    try:
                        path, _ = winreg.QueryValueEx(acct_key, "UserFolder")
                        path = os.path.normpath(path)
                        if os.path.isdir(path) and path not in seen:
                            try:
                                name, _ = winreg.QueryValueEx(acct_key, "DisplayName")
                            except OSError:
                                name = account
                            found.append((name or account, path))
                            seen.add(path)
                    except OSError:
                        pass
                    idx += 1
                except OSError:
                    break
        except Exception:
            pass

    # 2. Scan home directory as a fallback (works on macOS / Linux OneDrive too)
    home = os.path.expanduser("~")
    try:
        for entry in os.scandir(home):
            if entry.is_dir() and entry.name.lower().startswith("onedrive"):
                norm = os.path.normpath(entry.path)
                if norm not in seen:
                    found.append((entry.name, norm))
                    seen.add(norm)
    except Exception:
        pass

    return found
