"""
Tabler icons for Whereisit.

The design system uses the Tabler **outline** icon set and nothing else. We
bundle the webfont (assets/fonts/tabler-icons.ttf) and register it with GDI at
runtime so Tk can draw the glyphs directly — in canvases and in labels — with no
image rasterizing and no extra dependency. Glyphs inherit their color from the
widget foreground, which keeps them theme-aware for free.

Call load_font() once, before the Tk root is created.
"""
from __future__ import annotations

import ctypes
import os
import sys

FONT_FAMILY = "tabler-icons"
_loaded = False


def asset_path(rel: str) -> str:
    """Resolve a path under assets/, working both from source and a PyInstaller EXE."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "assets", rel)


def load_font() -> bool:
    """Register the bundled Tabler webfont with GDI so Tk can use it by family name."""
    global _loaded
    if _loaded:
        return True
    if sys.platform != "win32":
        return False
    path = asset_path(os.path.join("fonts", "tabler-icons.ttf"))
    if not os.path.exists(path):
        return False
    FR_PRIVATE = 0x10
    try:
        added = ctypes.windll.gdi32.AddFontResourceExW(path, FR_PRIVATE, 0)
        _loaded = bool(added)
    except Exception:
        _loaded = False
    return _loaded


# ── Glyph codepoints (parsed from the bundled v3 webfont CSS) ──────────────────

_CODEPOINTS = {
    "search": "eb1c", "x": "eb55", "plus": "eb0b", "refresh": "eb13",
    "player-stop": "ed4a", "settings": "eb20", "info-circle": "eac5",
    "device-desktop": "ea89", "sun": "eb30", "moon": "eaf8",
    "chevron-up": "ea62", "chevron-down": "ea5f", "file-search": "ed5d",
    "external-link": "ea99", "folder-open": "faf7", "copy": "ea7a",
    "world": "eb54", "cloud": "ea76", "trash": "eb41", "file-text": "eaa2",
    "markdown": "ec41", "file-code": "ebd0", "table": "eba1", "csv": "f791",
    "file-type-pdf": "fb10", "presentation": "eb70", "file-zip": "ed4e",
    "photo": "eb0a", "folder": "eaad", "file": "eaa4", "minus": "eaf2",
    "square": "eb2c", "folder-plus": "eaab", "alert-circle": "ea05",
    "dots-vertical": "ea94",
    # Sidebar / views / preview (validated against the bundled v3.47 webfont)
    "star": "eb2e", "star-off": "ed62", "clock": "ea70", "history": "ebea",
    "layout-sidebar-right": "ead9", "filter": "eaa5", "adjustments": "ea03",
    "home": "eac1", "bookmark": "ea3a", "eye": "ea9a", "arrow-left": "ea19",
    "chevron-right": "ea61", "chevron-left": "ea60",
    "folder-star": "f91a", "calendar": "ea53",
    "tag": "10096", "pin": "ec9c", "file-type-xls": "fb1b", "file-type-doc": "fb0a",
    "file-type-ppt": "fb13", "arrow-up": "ea25", "arrow-down": "ea16",
    "folder-search": "f918", "database": "ea88", "check": "ea5e", "circle-check": "ea67",
    "alert-triangle": "ea06", "list-search": "eea9", "notes": "eb6e", "layout-list": "ec14",
    "player-play": "ed46", "file-unknown": "f042", "world-off": "f1ca", "cloud-off": "ed3e",
    "sort-ascending": "eb26", "sort-descending": "eb27", "search-off": "f19c",
    "photo-search": "f364", "device-desktop-analytics": "ee77", "shield-check": "eb22",
    "keyboard": "ebd6", "mouse": "eaf9",
    # Concept shell (validated against the bundled v3.47 webfont)
    "layout-sidebar-left-collapse": "f004", "layout-sidebar-left-expand": "f005",
    "arrows-up-down": "edb6",
}

GLYPH = {name: chr(int(cp, 16)) for name, cp in _CODEPOINTS.items()}


# Human labels for the file-type column and the right-click filters.
TYPE_LABEL = {
    "folder": "Folder", "doc": "Document", "sheet": "Spreadsheet", "pdf": "PDF",
    "slide": "Presentation", "image": "Image", "code": "Code", "archive": "Archive",
    "visio": "Visio",
    "generic": "File",
}


def type_label(name: str, is_dir: bool = False) -> str:
    """The Type column: the file extension ('XLSX', 'DOCX', 'VSSX', 'PDF'), else Folder/File."""
    if is_dir:
        return "Folder"
    base = str(name or "").rsplit(".", 1)
    if len(base) != 2 or not base[0]:
        return "File"
    ext = base[1].strip()
    if not ext or len(ext) > 8 or any(ch in ext for ch in (" ", "\\", "/")):
        return "File"
    return ext.upper()


def family_label(name: str, is_dir: bool = False) -> str:
    """The family phrase ('Image', 'Spreadsheet') used by the right-click filter menu."""
    _icon, fam = classify_file(name, is_dir)
    return TYPE_LABEL.get(fam, fam.capitalize() if fam else "File")


def glyph(name: str) -> str:
    """The unicode character for a Tabler icon name (falls back to a generic file)."""
    return GLYPH.get(name, GLYPH["file"])


# ── File-type classification — pattern, not a lookup table (11_DESIGN_SYSTEM.md) ───
# extension -> (tabler icon name, hue family key matching theme.filetype)

_FT_MAP = {
    # documents / writing -> blue
    "doc": ("file-text", "doc"), "docx": ("file-text", "doc"), "txt": ("file-text", "doc"),
    "rtf": ("file-text", "doc"), "md": ("markdown", "doc"), "odt": ("file-text", "doc"),
    "log": ("file-text", "doc"), "pages": ("file-text", "doc"),
    "tex": ("file-text", "doc"),
    # source code / markup -> indigo
    "py": ("file-code", "code"), "js": ("file-code", "code"), "ts": ("file-code", "code"),
    "tsx": ("file-code", "code"), "jsx": ("file-code", "code"), "json": ("file-code", "code"),
    "html": ("file-code", "code"), "css": ("file-code", "code"), "xml": ("file-code", "code"),
    "yml": ("file-code", "code"), "yaml": ("file-code", "code"), "sh": ("file-code", "code"),
    "ps1": ("file-code", "code"), "sql": ("file-code", "code"), "bat": ("file-code", "code"),
    "c": ("file-code", "code"), "cpp": ("file-code", "code"), "cs": ("file-code", "code"),
    "java": ("file-code", "code"), "go": ("file-code", "code"), "rs": ("file-code", "code"),
    "toml": ("file-code", "code"), "ini": ("file-code", "code"),
    # spreadsheets / data -> green
    "xls": ("table", "sheet"), "xlsx": ("table", "sheet"), "csv": ("csv", "sheet"),
    "tsv": ("table", "sheet"), "ods": ("table", "sheet"), "numbers": ("table", "sheet"),
    # pdf / print -> coral
    "pdf": ("file-type-pdf", "pdf"),
    # presentations -> purple
    "ppt": ("presentation", "slide"), "pptx": ("presentation", "slide"),
    "odp": ("presentation", "slide"), "key": ("presentation", "slide"),
    # Visio drawings, stencils, templates and legacy XML/web drawings
    "vsd": ("file", "visio"), "vsdx": ("file", "visio"),
    "vsdm": ("file", "visio"), "vss": ("file", "visio"),
    "vssx": ("file", "visio"), "vssm": ("file", "visio"),
    "vst": ("file", "visio"), "vstx": ("file", "visio"),
    "vstm": ("file", "visio"), "vdx": ("file", "visio"),
    "vdw": ("file", "visio"),
    # archives -> gray
    "zip": ("file-zip", "archive"), "rar": ("file-zip", "archive"), "7z": ("file-zip", "archive"),
    "tar": ("file-zip", "archive"), "gz": ("file-zip", "archive"), "bz2": ("file-zip", "archive"),
    "xz": ("file-zip", "archive"), "iso": ("file-zip", "archive"),
    # images -> teal
    "jpg": ("photo", "image"), "jpeg": ("photo", "image"), "png": ("photo", "image"),
    "gif": ("photo", "image"), "bmp": ("photo", "image"), "webp": ("photo", "image"),
    "svg": ("photo", "image"), "ico": ("photo", "image"), "tif": ("photo", "image"),
    "tiff": ("photo", "image"), "heic": ("photo", "image"),
}


def classify_file(name: str, is_dir: bool) -> tuple[str, str]:
    """Return (icon_name, family_key) for a file name / folder."""
    if is_dir:
        return "folder", "folder"
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return _FT_MAP.get(ext, ("file", "generic"))


# ── Kind groups (the type filter chips) ───────────────────────────────────────
# The extension lists live in database.KIND_EXTENSIONS so the query builders and
# the labels can never drift apart.

_KIND_LABELS = {
    "folder": "Folder", "doc": "Document", "sheet": "Spreadsheet", "pdf": "PDF document",
    "slide": "Presentation", "image": "Image", "code": "Code", "archive": "Archive",
    "visio": "Visio file",
    "other": "File",
}


def kind_of(name: str, is_dir: bool = False) -> str:
    """The kind key for a file name — matches database.KIND_EXTENSIONS."""
    if is_dir:
        return "folder"
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if not ext:
        return "other"
    import database                     # lazy: keeps icons importable without the DB layer
    for kind, extensions in database.KIND_EXTENSIONS.items():
        if ext in extensions:
            return kind
    return "other"


def kind_label(name: str, is_dir: bool = False) -> str:
    """Human-readable kind, e.g. 'Spreadsheet' for Test Plan.xlsx."""
    return _KIND_LABELS.get(kind_of(name, is_dir), "File")


# ── Source -> badge family (Local green · Network amber · OneDrive purple) ─────

_SOURCE_LABEL = {"local": "Local", "network": "Network", "onedrive": "OneDrive"}

# Source -> badge glyph, drawn tinted inside the neutral source pill
SOURCE_GLYPH = {"local": "device-desktop", "network": "world", "onedrive": "cloud",
                "generic": "file"}


def source_family(source: str) -> str:
    s = (source or "").lower()
    return s if s in ("local", "network", "onedrive") else "generic"


def source_label(source: str) -> str:
    s = (source or "").lower()
    return _SOURCE_LABEL.get(s, (source or "").capitalize() or "Local")


# Register the font on import — this happens before any Tk root is created, which
# is the only point at which Tk reliably picks up a privately-added font family.
load_font()
