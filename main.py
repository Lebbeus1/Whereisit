"""
Whereisit — fast file search

Indexes local drives, network shares, and SharePoint document libraries into a
local SQLite database, then lets you search by filename in real time.

The window follows the Fluent shell described in 11_DESIGN_SYSTEM.md: a navigation sidebar
(Search · Recents · Favorites · History · Activity · Settings), a dominant search bar with
source and file-type filters in the sidebar, an optional right-hand
preview pane, and a status bar. Presentation lives in theme.py / icons.py /
widgets.py / fluent.py / results_list.py / views.py; this module wires those to
the database + indexer and owns the application logic.
"""
import ctypes
import os
import queue
import stat
import subprocess
import sys
import threading
import time
from datetime import datetime
import tkinter as tk
from tkinter import ttk, filedialog

import applog
import icons                       # noqa: E402  (font must register before Tk root)
import database
import indexes
import store
import theme as theming
from fluent import Card, KindSelection, PreviewPane, Sidebar, SimpleList
from indexer import FileIndexer
from onedrive import find_onedrive_roots
from setup_locations import suggest_locations, without_nested_locations
from sources import classify_source
from version import __version__
from views import LocationsPanel
from window_frame import CaptionButton, WindowsFrame
from widgets import (
    CanvasButton, SearchField, ContextMenu, Checkbox, ProgressBar, SlimScrollbar,
)
from results_list import ResultsList

SOURCES = ["All", "Local", "Network", "OneDrive"]

# Taskbar identity for source runs (see _set_taskbar_identity). A frozen build
# keeps its own path-derived identity, so nothing is registered anywhere.
TASKBAR_APP_ID = "WhereIsIt.Desktop"

# File-type filters — the extensions behind each key live in database.KIND_EXTENSIONS.
FILE_TYPES = [
    ("all", "All types", "adjustments"),
    ("folder", "Folders", "folder"),
    ("doc", "Documents", "file-text"),
    ("sheet", "Spreadsheets", "table"),
    ("pdf", "PDFs", "file-type-pdf"),
    ("slide", "Presentations", "presentation"),
    ("visio", "Visio", "file"),
    ("image", "Images", "photo"),
    ("code", "Code", "file-code"),
    ("archive", "Archives", "file-zip"),
]

NAV_ITEMS = [
    ("search", "Search", "search"),
    ("recents", "Recents", "clock"),
    ("favorites", "Favorites", "star"),
    ("history", "History", "history"),
    ("activity", "Activity", "refresh"),
    ("settings", "Settings", "adjustments"),
]

VIEW_TITLES = {
    "search": ("Search", "Find any file or folder in your index"),
    "activity": ("Activity", "Changes observed by the index, newest first"),
    "recents": ("Recents", "The most recently modified items in your index"),
    "favorites": ("Favorites", "Items you starred"),
    "history": ("History", "Your recent searches"),
    "settings": ("Settings", "Index locations, storage and diagnostics"),
}

# Result paging. Rendering is virtualized; the cap bounds loaded Python rows and
# OFFSET traversal. Narrowing a query remains preferable to loading millions.
_PAGE_SIZE = 500
_MAX_VISIBLE = 3000
_RECENT_LIMIT = 500

log = applog.get_logger("main")


# ── Formatting helpers ─────────────────────────────────────────────────────────

def _fmt_size(size) -> str:
    try:
        size = int(size)
    except (TypeError, ValueError):
        return ""
    if size < 0:
        return ""
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024:
            return f"{size} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} PB"


def _fmt_date(ts) -> str:
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d  %H:%M")
    except Exception:
        return ""


def _fmt_int(n) -> str:
    return f"{n:,}"


def _relative_time(ts) -> str:
    try:
        delta = max(0.0, datetime.now().timestamp() - float(ts))
    except Exception:
        return ""
    if delta < 60:
        return "just now"
    if delta < 3600:
        return f"{int(delta // 60)} min ago"
    if delta < 86400:
        return f"{int(delta // 3600)} h ago"
    if delta < 86400 * 7:
        return f"{int(delta // 86400)} d ago"
    return _fmt_date(ts).split("  ")[0]


def _os_open(path: str) -> None:
    if sys.platform == "win32":
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


# ── Windows niceties: DPI awareness, taskbar identity + dark title bars ────────

def _enable_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor v2
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _set_taskbar_identity() -> None:
    """Give a source run its own taskbar identity.

    Windows derives a process's taskbar identity (AppUserModelID) from its
    executable, so `python main.py` is grouped under python.exe and the taskbar
    button shows the Python icon even though the window icon is set. Declaring a
    distinct id here makes the taskbar use the window icon instead. A frozen EXE
    already owns its identity (its own path, carrying the icon built into it), so
    this is deliberately a source-run fix only — overriding the id there would
    split a pinned shortcut from its running window.
    """
    if sys.platform != "win32" or getattr(sys, "frozen", False):
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(TASKBAR_APP_ID)
    except Exception:
        log.warning("could not set the taskbar identity", exc_info=True)


def _apply_titlebar_theme(window, dark: bool, caption_bg=None,
                          caption_fg=None) -> None:
    if sys.platform != "win32":
        return
    try:
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        value = ctypes.c_int(1 if dark else 0)
        # DWMWA_USE_IMMERSIVE_DARK_MODE = 20 (or 19 on older Win10)
        for attr in (20, 19):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)
            )
        # Blend the native caption into the warm app canvas while Windows keeps
        # its own snap, resize, maximise and keyboard behaviour.
        for attr, colour in ((35, caption_bg), (36, caption_fg)):
            if colour and len(colour) == 7 and colour.startswith("#"):
                r, g, b = (int(colour[i:i + 2], 16) for i in (1, 3, 5))
                colorref = ctypes.c_int(r | (g << 8) | (b << 16))
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(colorref), ctypes.sizeof(colorref))
    except Exception:
        pass


# ── ttk styling (scrollbars, dialog trees) follow the theme ────────────────────

def _style_ttk(style: ttk.Style, t) -> None:
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.configure("WII.Treeview", background=t.surface_raised,
                    fieldbackground=t.surface_raised, foreground=t.text_primary,
                    bordercolor=t.border, borderwidth=0, rowheight=t.px(28),
                    # Set the row font explicitly as well as the named default:
                    # the rows must track the interface zoom like every other
                    # themed widget (see theming.apply_named_fonts).
                    font=(theming.UI_FAMILY, -t.px(12)))
    style.map("WII.Treeview", background=[("selected", t.accent_bg)],
              foreground=[("selected", t.accent_text)])
    style.configure("WII.Treeview.Heading", background=t.surface_raised,
                    foreground=t.text_muted, relief="flat", borderwidth=0,
                    font=(theming.UI_FAMILY, -t.px(12)))
    style.map("WII.Treeview.Heading", background=[("active", t.surface_hover)])


# ── Themed message box ─────────────────────────────────────────────────────────

def themed_message(parent, t, title, body, buttons=("OK",)):
    dlg = tk.Toplevel(parent)
    dlg.title(title)
    dlg.configure(bg=t.surface_base)
    dlg.resizable(False, False)
    dlg.transient(parent)
    _apply_titlebar_theme(dlg, t.mode == "dark")

    result = {"value": None}

    body_lbl = tk.Label(dlg, text=body, bg=t.surface_base, fg=t.text_primary,
                        font=t.ui(13), justify=tk.LEFT, wraplength=t.px(380))
    body_lbl.pack(anchor="w", padx=t.pad, pady=(t.px(16), t.px(12)))

    row = tk.Frame(dlg, bg=t.surface_base)
    row.pack(anchor="e", padx=t.pad, pady=(0, t.px(14)))

    def make(btn, primary):
        def click():
            result["value"] = btn
            dlg.destroy()
        CanvasButton(row, t, text=btn, variant="primary" if primary else "secondary",
                     command=click, min_width=76).pack(side=tk.LEFT, padx=(t.px(8), 0))

    for i, b in enumerate(buttons):
        make(b, i == 0)

    dlg.bind("<Escape>", lambda _e: dlg.destroy())
    dlg.update_idletasks()
    _center_over(dlg, parent)
    dlg.grab_set()
    parent.wait_window(dlg)
    return result["value"]


def _center_over(dlg, parent):
    dlg.update_idletasks()
    w, h = dlg.winfo_width(), dlg.winfo_height()
    px = parent.winfo_rootx() + (parent.winfo_width() - w) // 2
    py = parent.winfo_rooty() + (parent.winfo_height() - h) // 2
    dlg.geometry(f"+{max(0, px)}+{max(0, py)}")


def themed_prompt(parent, t, title, body):
    dlg = tk.Toplevel(parent)
    dlg.title(title)
    dlg.configure(bg=t.surface_base)
    dlg.resizable(False, False)
    dlg.transient(parent)
    _apply_titlebar_theme(dlg, t.mode == "dark")
    result = {"value": None}

    tk.Label(dlg, text=body, bg=t.surface_base, fg=t.text_primary, font=t.ui(13),
             justify=tk.LEFT).pack(anchor="w", padx=t.pad, pady=(t.px(16), t.px(8)))
    var = tk.StringVar()
    ent = tk.Entry(dlg, textvariable=var, font=t.ui(14), bg=t.surface_raised,
                   fg=t.text_primary, insertbackground=t.text_primary, relief=tk.FLAT,
                   highlightthickness=1, highlightbackground=t.border_strong,
                   highlightcolor=t.accent)
    ent.pack(fill=tk.X, padx=t.pad, ipady=t.px(5))
    ent.focus_set()
    row = tk.Frame(dlg, bg=t.surface_base)
    row.pack(anchor="e", padx=t.pad, pady=t.px(14))

    def ok():
        result["value"] = var.get()
        dlg.destroy()
    CanvasButton(row, t, text="Cancel", command=dlg.destroy).pack(side=tk.LEFT, padx=(0, t.px(8)))
    CanvasButton(row, t, text="OK", variant="primary", command=ok, min_width=76).pack(side=tk.LEFT)
    ent.bind("<Return>", lambda _e: ok())
    dlg.bind("<Escape>", lambda _e: dlg.destroy())
    dlg.update_idletasks()
    dlg.geometry(f"{t.px(420)}x{dlg.winfo_reqheight()}")
    _center_over(dlg, parent)
    dlg.grab_set()
    parent.wait_window(dlg)
    return result["value"]


# ── Additional search-index dialogs ───────────────────────────────────────────

class AddSearchIndexDialog(tk.Toplevel):
    """Pick an existing SQLite index, name it, and register it read-only."""

    def __init__(self, parent, t, on_added):
        super().__init__(parent)
        self.t = t
        self._on_added = on_added
        self.title("Add existing search index")
        self.configure(bg=t.surface_base)
        self.resizable(False, False)
        self.transient(parent)
        _apply_titlebar_theme(self, t.mode == "dark")
        self._build()
        self.update_idletasks()
        _center_over(self, parent)
        self.grab_set()
        self.path_entry.focus_set()

    def _build(self):
        t = self.t
        body = tk.Frame(self, bg=t.surface_base)
        body.pack(fill=tk.BOTH, expand=True, padx=t.pad, pady=t.px(16))
        tk.Label(body, text="Add existing search index",
                 bg=t.surface_base, fg=t.text_primary, font=t.ui(15, medium=True),
                 anchor="w").pack(fill=tk.X)
        tk.Label(body,
                 text="Choose a Whereisit .db file. It is opened read-only and never "
                      "merged, migrated or modified.",
                 bg=t.surface_base, fg=t.text_secondary, font=t.ui(12), anchor="w",
                 justify=tk.LEFT, wraplength=t.px(480)).pack(fill=tk.X,
                                                             pady=(t.px(4), t.px(12)))

        tk.Label(body, text="Database file", bg=t.surface_base, fg=t.text_secondary,
                 font=t.ui(11), anchor="w").pack(fill=tk.X)
        path_row = tk.Frame(body, bg=t.surface_base)
        path_row.pack(fill=tk.X, pady=(t.px(3), t.px(10)))
        self.path_var = tk.StringVar()
        self.path_entry = tk.Entry(path_row, textvariable=self.path_var, font=t.ui(12),
                                   bg=t.surface_raised, fg=t.text_primary,
                                   insertbackground=t.text_primary, relief=tk.FLAT,
                                   highlightthickness=1,
                                   highlightbackground=t.border_strong,
                                   highlightcolor=t.accent)
        self.path_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=t.px(5))
        CanvasButton(path_row, t, text="Browse…", icon="folder-open",
                     command=self._browse).canvas.pack(side=tk.LEFT,
                                                        padx=(t.px(6), 0))

        tk.Label(body, text="Friendly name", bg=t.surface_base, fg=t.text_secondary,
                 font=t.ui(11), anchor="w").pack(fill=tk.X)
        self.name_var = tk.StringVar()
        self.name_entry = tk.Entry(body, textvariable=self.name_var, font=t.ui(13),
                                   bg=t.surface_raised, fg=t.text_primary,
                                   insertbackground=t.text_primary, relief=tk.FLAT,
                                   highlightthickness=1,
                                   highlightbackground=t.border_strong,
                                   highlightcolor=t.accent)
        self.name_entry.pack(fill=tk.X, pady=(t.px(3), t.px(10)), ipady=t.px(5))
        self.name_entry.bind("<Return>", lambda _e: self._submit())

        self.error_lbl = tk.Label(body, text="", bg=t.surface_base, fg=t.danger,
                                  font=t.ui(11), anchor="w", justify=tk.LEFT,
                                  wraplength=t.px(480))
        self.error_lbl.pack(fill=tk.X, pady=(0, t.px(8)))

        row = tk.Frame(body, bg=t.surface_base)
        row.pack(fill=tk.X, pady=(t.px(4), 0))
        CanvasButton(row, t, text="Cancel", command=self.destroy).pack(side=tk.RIGHT)
        CanvasButton(row, t, text="Add index", variant="primary",
                     command=self._submit, min_width=96).pack(side=tk.RIGHT,
                                                              padx=(0, t.px(8)))

    def _browse(self):
        path = filedialog.askopenfilename(
            parent=self, title="Choose a Whereisit index database",
            filetypes=[("SQLite databases", "*.db *.sqlite *.sqlite3"),
                       ("All files", "*.*")])
        if not path:
            return
        self.path_var.set(path)
        if not self.name_var.get().strip():
            self.name_var.set(os.path.splitext(os.path.basename(path))[0])

    def _submit(self):
        path = self.path_var.get().strip()
        name = self.name_var.get().strip()
        if not path:
            self.error_lbl.configure(text="Choose a database file first.")
            return
        entry, error = indexes.add_index(path, name)
        if error:
            self.error_lbl.configure(text=error)
            return
        if self._on_added:
            self._on_added(entry)
        self.destroy()


class PathMappingsDialog(tk.Toplevel):
    """Explicit prefix mappings for an external index's recorded paths."""

    def __init__(self, parent, t, index_entry, on_saved):
        super().__init__(parent)
        self.t = t
        self.index_entry = index_entry
        self._on_saved = on_saved
        self.mappings = [dict(item) for item in
                         indexes.get_mappings(index_entry["id"])]
        self.title(f"Map paths — {index_entry.get('name', 'Search index')}")
        self.configure(bg=t.surface_base)
        self.transient(parent)
        _apply_titlebar_theme(self, t.mode == "dark")
        self._build()
        self.update_idletasks()
        _center_over(self, parent)
        self.grab_set()

    def _build(self):
        t = self.t
        body = tk.Frame(self, bg=t.surface_base)
        body.pack(fill=tk.BOTH, expand=True, padx=t.pad, pady=t.px(14))
        tk.Label(body, text="Map indexed paths to folders you can access",
                 bg=t.surface_base, fg=t.text_primary, font=t.ui(14, medium=True),
                 anchor="w").pack(fill=tk.X)
        tk.Label(body,
                 text=("Only the mappings you add here are used. Relative paths are "
                       "preserved. Whereisit never guesses a remote mapping and never "
                       "changes records in the external database."),
                 bg=t.surface_base, fg=t.text_secondary, font=t.ui(11), anchor="w",
                 justify=tk.LEFT, wraplength=t.px(600)).pack(fill=tk.X,
                                                             pady=(t.px(4), t.px(10)))

        wrap = tk.Frame(body, bg=t.surface_raised, height=t.px(150))
        wrap.pack(fill=tk.BOTH, expand=True)
        wrap.pack_propagate(False)
        self.tree = ttk.Treeview(wrap, columns=("source", "target"), show="headings",
                                 selectmode="browse", style="WII.Treeview", height=5)
        for cid, title, width in (("source", "Path recorded in the index", t.px(280)),
                                  ("target", "Local or network folder", t.px(280))):
            self.tree.heading(cid, text=title)
            self.tree.column(cid, width=width, anchor=tk.W, minwidth=t.px(100))
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vsb = SlimScrollbar(wrap, t, command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        vsb.pack(side=tk.RIGHT, fill=tk.Y)

        fields = tk.Frame(body, bg=t.surface_base)
        fields.pack(fill=tk.X, pady=(t.px(10), 0))
        tk.Label(fields, text="Indexed path prefix", bg=t.surface_base,
                 fg=t.text_secondary, font=t.ui(11), anchor="w").grid(
            row=0, column=0, columnspan=2, sticky="w")
        self.source_var = tk.StringVar()
        tk.Entry(fields, textvariable=self.source_var, font=t.ui(12),
                 bg=t.surface_raised, fg=t.text_primary, insertbackground=t.text_primary,
                 relief=tk.FLAT, highlightthickness=1,
                 highlightbackground=t.border_strong, highlightcolor=t.accent).grid(
            row=1, column=0, columnspan=2, sticky="ew", pady=(t.px(2), t.px(8)),
            ipady=t.px(4))
        tk.Label(fields, text="Available folder", bg=t.surface_base,
                 fg=t.text_secondary, font=t.ui(11), anchor="w").grid(
            row=2, column=0, sticky="w")
        self.target_var = tk.StringVar()
        tk.Entry(fields, textvariable=self.target_var, font=t.ui(12),
                 bg=t.surface_raised, fg=t.text_primary, insertbackground=t.text_primary,
                 relief=tk.FLAT, highlightthickness=1,
                 highlightbackground=t.border_strong, highlightcolor=t.accent).grid(
            row=3, column=0, sticky="ew", pady=(t.px(2), 0), ipady=t.px(4))
        CanvasButton(fields, t, text="Browse…", icon="folder-open",
                     command=self._browse_target).canvas.grid(
            row=3, column=1, padx=(t.px(6), 0))
        fields.columnconfigure(0, weight=1)

        self.status_lbl = tk.Label(body, text="", bg=t.surface_base,
                                   fg=t.text_secondary, font=t.ui(11), anchor="w",
                                   justify=tk.LEFT, wraplength=t.px(600))
        self.status_lbl.pack(fill=tk.X, pady=(t.px(6), 0))

        actions = tk.Frame(body, bg=t.surface_base)
        actions.pack(fill=tk.X, pady=(t.px(8), 0))
        CanvasButton(actions, t, text="Add mapping", icon="plus",
                     command=self._add).pack(side=tk.LEFT)
        CanvasButton(actions, t, text="Remove selected", icon="trash",
                     command=self._remove).pack(side=tk.LEFT, padx=(t.px(6), 0))
        CanvasButton(actions, t, text="Done", variant="primary",
                     command=self._done, min_width=76).pack(side=tk.RIGHT)
        CanvasButton(actions, t, text="Cancel", command=self.destroy).pack(
            side=tk.RIGHT, padx=(0, t.px(8)))
        self._refresh_tree()

    def _refresh_tree(self):
        self.tree.delete(*self.tree.get_children())
        for mapping in self.mappings:
            self.tree.insert("", tk.END, values=(mapping.get("source", ""),
                                                 mapping.get("target", "")))

    def _browse_target(self):
        path = filedialog.askdirectory(parent=self,
                                       title="Choose the accessible folder")
        if path:
            self.target_var.set(os.path.normpath(path))

    def _add(self):
        source = self.source_var.get().strip()
        target = self.target_var.get().strip()
        if not source or not target:
            self.status_lbl.configure(text="Enter both the indexed prefix and the folder.")
            return
        source = os.path.normpath(source)
        target = os.path.normpath(target)
        if os.path.normcase(source) == os.path.normcase(target):
            self.status_lbl.configure(text="The indexed prefix and folder must differ.")
            return
        self.mappings = [m for m in self.mappings
                         if os.path.normcase(m.get("source", "")) != os.path.normcase(source)]
        self.mappings.append({"source": source, "target": target})
        self.source_var.set("")
        self.target_var.set("")
        self.status_lbl.configure(text="Mapping added. Save with Done.")
        self._refresh_tree()

    def _remove(self):
        sel = self.tree.selection()
        if not sel:
            return
        values = self.tree.item(sel[0])["values"]
        source = str(values[0]) if values else ""
        self.mappings = [m for m in self.mappings
                         if os.path.normcase(m.get("source", "")) != os.path.normcase(source)]
        self.status_lbl.configure(text="Mapping removed. Save with Done.")
        self._refresh_tree()

    def _done(self):
        if indexes.set_mappings(self.index_entry["id"], self.mappings):
            if self._on_saved:
                self._on_saved(self.index_entry["id"])
        self.destroy()


# ── OneDrive / SharePoint detection dialog ─────────────────────────────────────

class OneDriveDetectDialog(tk.Toplevel):
    def __init__(self, parent, t, on_added):
        super().__init__(parent)
        self.t = t
        self._on_added = on_added
        self.title("Add OneDrive / SharePoint folders")
        self.geometry(f"{t.px(680)}x{t.px(460)}")
        self.minsize(t.px(520), t.px(340))
        self.configure(bg=t.surface_base)
        self.transient(parent)
        _apply_titlebar_theme(self, t.mode == "dark")
        self._show_subs = False
        self._build()
        self.after(80, self._detect)
        self.grab_set()

    def _build(self):
        t = self.t
        tk.Label(self, text="Select OneDrive / SharePoint folders to index",
                 bg=t.surface_base, fg=t.text_primary, font=t.ui(14, medium=True),
                 anchor="w").pack(fill=tk.X, padx=t.pad, pady=(t.px(14), t.px(2)))
        tk.Label(self,
                 text='SharePoint libraries synced via “Add shortcut to OneDrive” appear '
                      'as subfolders inside your OneDrive directory.',
                 bg=t.surface_base, fg=t.text_secondary, font=t.ui(12),
                 justify=tk.LEFT, wraplength=t.px(620), anchor="w").pack(
            fill=tk.X, padx=t.pad, pady=(0, t.px(10)))

        wrap = tk.Frame(self, bg=t.surface_raised, highlightthickness=1,
                        highlightbackground=t.border)
        wrap.pack(fill=tk.BOTH, expand=True, padx=t.pad)
        self.tree = ttk.Treeview(wrap, columns=("path",), show="tree headings",
                                 selectmode="extended", style="WII.Treeview")
        self.tree.heading("#0", text="Name")
        self.tree.heading("path", text="Local path")
        self.tree.column("#0", width=t.px(220))
        self.tree.column("path", width=t.px(400), anchor=tk.W)
        sb = SlimScrollbar(wrap, t, command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.pack(side=tk.RIGHT, fill=tk.Y)

        foot = tk.Frame(self, bg=t.surface_base)
        foot.pack(fill=tk.X, padx=t.pad, pady=t.px(14))
        self._subs_cb = Checkbox(foot, t, "Show individual SharePoint library subfolders",
                                 checked=False, command=self._toggle_subs)
        self._subs_cb.pack(side=tk.LEFT)
        self._add_btn = CanvasButton(foot, t, text="Add selected", variant="primary",
                                     command=self._add_selected)
        self._add_btn.pack(side=tk.RIGHT, padx=(t.px(8), 0))
        CanvasButton(foot, t, text="Cancel", command=self.destroy).pack(side=tk.RIGHT)

    def _toggle_subs(self, value):
        self._show_subs = value
        self._detect()

    def _detect(self):
        self.tree.delete(*self.tree.get_children())
        roots = find_onedrive_roots()
        if not roots:
            self.tree.insert("", tk.END, text="No OneDrive folders detected",
                             values=("Use ‘Add folder…’ to browse manually",))
            return
        for name, path in roots:
            iid = self.tree.insert("", tk.END, text=name, values=(path,), open=True)
            if self._show_subs:
                try:
                    for entry in sorted(os.scandir(path), key=lambda e: e.name.lower()):
                        if entry.is_dir():
                            self.tree.insert(iid, tk.END, text=entry.name, values=(entry.path,))
                except OSError:
                    pass

    def _add_selected(self):
        sel = self.tree.selection()
        if not sel:
            themed_message(self, self.t, "Nothing selected",
                           "Select one or more folders first.")
            return
        added = 0
        for item in sel:
            vals = self.tree.item(item)["values"]
            path = str(vals[0]) if vals else ""
            if path and os.path.isdir(path):
                database.add_location(os.path.normpath(path), "onedrive")
                added += 1
        self.destroy()
        if added:
            build = themed_message(
                self.master, self.t, "Locations added",
                f"{added} folder(s) added to the index.\n\n"
                "Build the index now so they become searchable?",
                buttons=("Yes", "No"),
            )
            self._on_added(build == "Yes")


class GuidedSetupDialog(tk.Toplevel):
    """First-run selection and honest first-scan guidance in one window."""

    def __init__(self, parent, t, on_start):
        super().__init__(parent)
        self.t = t
        self._on_start = on_start
        self._found: queue.Queue = queue.Queue()
        self._rows = []
        self._checks = []
        self.title("Set up Whereisit")
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{min(t.px(760), sw - t.px(50))}x"
                      f"{min(t.px(680), sh - t.px(70))}")
        self.configure(bg=t.surface_base)
        self.transient(parent)
        _apply_titlebar_theme(self, t.mode == "dark")
        self.protocol("WM_DELETE_WINDOW", self._skip)
        self._build()
        self.update_idletasks()
        _center_over(self, parent)
        self.grab_set()
        threading.Thread(target=self._detect, daemon=True, name="SetupLocations").start()
        self.after(80, self._poll_detect)

    def _build(self):
        t = self.t
        top = tk.Frame(self, bg=t.surface_base)
        top.pack(fill=tk.X, padx=t.pad, pady=(t.px(16), t.px(10)))
        tk.Label(top, text="Choose where to search", bg=t.surface_base,
                 fg=t.text_primary, font=t.ui(20, medium=True), anchor="w").pack(fill=tk.X)
        tk.Label(top, text="File names and paths can be sensitive. Select only "
                 "locations you are authorised to search. The local index is readable "
                 "by software running as you. The first scan can take time; "
                 "see the guide below.",
                 bg=t.surface_base, fg=t.text_secondary,
                 font=t.ui(12), anchor="w", justify=tk.LEFT,
                 wraplength=t.px(690)).pack(fill=tk.X, pady=(t.px(4), 0))

        wrap = tk.Frame(self, bg=t.surface_raised, highlightthickness=1,
                        highlightbackground=t.border)
        wrap.pack(fill=tk.BOTH, expand=True, padx=t.pad)
        self._list_canvas = tk.Canvas(wrap, bg=t.surface_raised,
                                      highlightthickness=0, bd=0)
        scrollbar = SlimScrollbar(wrap, t, command=self._list_canvas.yview)
        self._list_canvas.configure(yscrollcommand=scrollbar.set)
        self._list_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self._list_inner = tk.Frame(self._list_canvas, bg=t.surface_raised)
        window = self._list_canvas.create_window((0, 0), window=self._list_inner,
                                                  anchor="nw")
        self._list_canvas.bind("<Configure>", lambda e: self._list_canvas.itemconfigure(
            window, width=e.width))
        self._list_inner.bind("<Configure>", lambda _e: self._list_canvas.configure(
            scrollregion=self._list_canvas.bbox("all")))
        self._list_canvas.bind("<MouseWheel>", lambda e: self._list_canvas.yview_scroll(
            int(-e.delta / 120), "units"))
        self._rows_host = tk.Frame(self._list_inner, bg=t.surface_raised)
        self._rows_host.pack(fill=tk.X)
        self._loading = tk.Label(self._rows_host, text="Finding your locations…",
                                 bg=t.surface_raised, fg=t.text_secondary,
                                 font=t.ui(12), anchor="w")
        self._loading.pack(fill=tk.X, padx=t.px(14), pady=t.px(18))

        actions = tk.Frame(self._list_inner, bg=t.surface_raised)
        actions.pack(fill=tk.X, padx=t.px(14), pady=(t.px(8), 0))
        CanvasButton(actions, t, text="Choose another folder…", icon="folder",
                     surface="raised", command=self._add_folder).pack(side=tk.LEFT)
        CanvasButton(actions, t, text="Enter network path…", icon="world",
                     surface="raised", command=self._add_network).pack(
                         side=tk.LEFT, padx=(t.px(8), 0))

        guide = tk.Frame(self._list_inner, bg=t.surface_raised)
        guide.pack(fill=tk.X, padx=t.px(14), pady=(t.px(12), t.px(16)))
        tk.Label(guide, text="How it works", bg=t.surface_raised, fg=t.text_primary,
                 font=t.ui(13, medium=True), anchor="w").pack(fill=tk.X)
        steps = tk.Label(guide, bg=t.surface_raised, fg=t.text_secondary, font=t.ui(11),
                         anchor="w", justify=tk.LEFT, wraplength=t.px(690),
                         text="1  Choose authorised locations.  2  Start the first scan and "
                              "keep the app open.  3  Search by name or browse by source. "
                              "You can search while indexing.")
        steps.pack(fill=tk.X, pady=(t.px(3), 0))
        timing = tk.Label(guide, bg=t.surface_raised, fg=t.text_secondary, font=t.ui(11),
                          anchor="w", justify=tk.LEFT, wraplength=t.px(690),
                          text="Synthetic database-write reference on the development PC: "
                               "2 million items ≈ 1m 16s · 3 million ≈ 1m 55s · "
                               "4 million ≈ 2m 33s. The full folder scan takes longer, "
                               "especially on network drives. These are not completion-time "
                               "estimates.")
        timing.pack(fill=tk.X, pady=(t.px(7), 0))
        privacy = tk.Label(guide, bg=t.surface_raised, fg=t.text_muted, font=t.ui(11),
                           anchor="w", justify=tk.LEFT, wraplength=t.px(690),
                           text="File names and paths can be sensitive. The local index stores "
                                "names, paths, sizes and dates, never file contents. Other "
                                "programs running as you can read it. Use Settings to delete "
                                "the index and app data.")
        privacy.pack(fill=tk.X, pady=(t.px(7), 0))

        foot = tk.Frame(self, bg=t.surface_base)
        foot.pack(fill=tk.X, padx=t.pad, pady=(0, t.px(14)))
        CanvasButton(foot, t, text="Not now", command=self._skip).pack(side=tk.RIGHT)
        self._start_btn = CanvasButton(foot, t, text="Start indexing", icon="refresh",
                                        variant="primary", command=self._start)
        self._start_btn.set_disabled(True)
        self._start_btn.pack(side=tk.RIGHT, padx=(0, t.px(8)))
        self._bind_list_wheel(self._list_inner)

    def _bind_list_wheel(self, widget):
        widget.bind("<MouseWheel>", lambda e: self._list_canvas.yview_scroll(
            int(-e.delta / 120), "units"))
        for child in widget.winfo_children():
            self._bind_list_wheel(child)

    def _detect(self):
        try:
            self._found.put(suggest_locations())
        except Exception:
            log.exception("guided setup could not find locations")
            self._found.put([])

    def _poll_detect(self):
        if not self.winfo_exists():
            return
        try:
            found = self._found.get_nowait()
        except queue.Empty:
            if self.winfo_exists():
                self.after(80, self._poll_detect)
            return
        self._loading.pack_forget()
        manual = [row for row in self._rows if row.get("manual")]
        self._rows = found + manual
        self._render_rows()

    def _render_rows(self):
        t = self.t
        for child in self._rows_host.winfo_children():
            child.destroy()
        self._checks = []
        if not self._rows:
            tk.Label(self._rows_host, text="No locations found. Choose a folder below.",
                     bg=t.surface_raised, fg=t.text_secondary, font=t.ui(12),
                     anchor="w").pack(fill=tk.X, padx=t.px(14), pady=t.px(18))
            self._start_btn.set_disabled(True)
            return
        for row in self._rows:
            item = tk.Frame(self._rows_host, bg=t.surface_raised)
            item.pack(fill=tk.X, padx=t.px(14), pady=t.px(7))
            check = Checkbox(item, t, row["label"], checked=row.get("selected", False),
                             command=lambda value, r=row: self._set_row_checked(r, value),
                             surface="raised")
            check.pack(anchor="w")
            tk.Label(item, text=row["path"], bg=t.surface_raised,
                     fg=t.text_muted, font=t.ui(11), anchor="w", justify=tk.LEFT,
                     wraplength=t.px(650)).pack(fill=tk.X, padx=t.px(22))
            self._checks.append((row, check))
        self._bind_list_wheel(self._rows_host)
        self._start_btn.set_disabled(not any(check.checked for _row, check in self._checks))

    def _set_row_checked(self, row, value):
        row["selected"] = value
        self._start_btn.set_disabled(not any(check.checked for _row, check in self._checks))

    def _add_manual(self, path, kind):
        path = path.strip()
        if len(path) == 2 and path[1] == ":":
            path += "\\"
        path = os.path.normpath(path)
        if any(os.path.normcase(r["path"]) == os.path.normcase(path)
               for r in self._rows):
            for row in self._rows:
                if os.path.normcase(row["path"]) == os.path.normcase(path):
                    row["selected"] = True
            self._render_rows()
            return
        self._rows.append({"label": "Chosen folder" if kind == "local" else "Network path",
                           "path": path, "type": classify_source(path, kind),
                           "selected": True, "manual": True})
        self._render_rows()

    def _add_folder(self):
        path = filedialog.askdirectory(title="Choose a folder to index", parent=self)
        if path:
            self._add_manual(path, "local")

    def _add_network(self):
        path = themed_prompt(self, self.t, "Network path",
                             "Enter a UNC path or mapped drive (for example Z:\\)")
        if path and path.strip():
            self._add_manual(path, "network")

    def _skip(self):
        database.set_setting("setup_completed", "1")
        theming.set_pref("sensitive_notice_ack", True)
        self.destroy()

    def _start(self):
        selected = [dict(row) for row, check in self._checks if check.checked]
        if not selected:
            themed_message(self, self.t, "Choose a location",
                           "Select at least one folder or drive to index.")
            return
        selected = without_nested_locations(selected)
        database.set_setting("setup_completed", "1")
        theming.set_pref("sensitive_notice_ack", True)
        self.destroy()
        self._on_start(selected)


# ── Main application window ─────────────────────────────────────────────────────

class WhereIsItApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.dpi = self._compute_scale()          # display scaling from Windows
        self.zoom = theming.get_zoom()            # user zoom (Ctrl + wheel), persisted
        self.scale = self.dpi * self.zoom
        self._wheel_acc = 0                       # partial wheel deltas accumulate
        self.t = theming.build_theme(scale=self.scale)
        theming.apply_named_fonts(self.t)

        self.root.title("Whereisit")
        # Default size, clamped to the work area so a high interface zoom never
        # opens a window larger than the screen.
        want_w, want_h = self.t.px(1360), self.t.px(840)
        try:
            sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        except Exception:
            sw, sh = want_w, want_h
        want_w = min(want_w, max(self.t.px(900), sw - self.t.px(60)))
        want_h = min(want_h, max(self.t.px(560), sh - self.t.px(120)))
        self._initial_width = want_w
        self.root.geometry(f"{want_w}x{want_h}")
        self.root.minsize(self.t.px(900), self.t.px(560))
        self.root.configure(bg=self.t.surface_base)
        _icon = icons.asset_path("icon.ico")
        if os.path.exists(_icon):
            try:
                self.root.iconbitmap(default=_icon)
            except tk.TclError:
                log.warning("could not apply the window icon from %s", _icon, exc_info=True)
        else:
            log.warning("window icon missing: %s", _icon)
        # The transparent taskbar mark uses the same warm white as dark UI text.
        _mark = icons.asset_path("brand/app-icon-256.png")
        if os.path.exists(_mark):
            try:
                self._icon_img = tk.PhotoImage(file=_mark)   # keep a reference
                self.root.iconphoto(True, self._icon_img)
            except tk.TclError:
                log.warning("could not apply the photo icon from %s", _mark, exc_info=True)
        else:
            log.warning("app icon missing: %s", _mark)

        database.init_db()
        self._index_progress: queue.SimpleQueue = queue.SimpleQueue()
        self._indexer = FileIndexer(callback=self._on_index_progress)
        self._indexer.on_finished = self._on_index_finished
        self._debounce = None
        self._source = "All"
        self._index_filter = "all"
        self._indexing = False
        self._total = database.get_total_count(allow_scan=False)
        self._total_results: queue.Queue = queue.Queue()
        self._total_cancel = threading.Event()
        self._source_results: queue.Queue = queue.Queue()
        self._source_cancel = threading.Event()
        self._offset = 0                 # rows already fetched for the current view
        self._sort_col = None
        self._sort_rev = False
        self._error_dialog_open = False
        self._view = "search"
        self._preview_on = bool(theming.get_pref("preview", True))
        self._folder_job = 0
        self._folder_results: queue.Queue = queue.Queue()
        self._access_job = 0
        self._access_results: queue.Queue = queue.Queue()
        self._access_pending: set = set()
        self._index_refresh_results: queue.Queue = queue.Queue()
        self._index_refreshing: set = set()
        self._index_probe_results: queue.Queue = queue.Queue()
        self._index_probing = False
        self._integrity_results: queue.Queue = queue.Queue()
        self._integrity_thread = None     # integrity check; joined before data removal
        self._index_broken = False       # set when the index fails its integrity check
        self._theme_jobs = []            # callables that re-apply the theme
        self._query_ms = 0
        self._last_total = 0
        self._last_total_exact = True
        self._search_generation = 0
        self._search_applied_generation = 0
        self._search_requests: queue.Queue = queue.Queue()
        self._search_results: queue.Queue = queue.Queue()
        self._favorite_results: queue.Queue = queue.Queue()
        self._favorite_generation = 0
        self._favorite_cache = {}
        self._search_idle = threading.Event()
        self._search_idle.set()
        self._closing = False
        self._window_frame = None
        self._search_thread = threading.Thread(target=self._search_worker,
                                               name="SearchWorker", daemon=True)
        self._search_thread.start()
        self._sidebar_on = bool(theming.get_pref("sidebar", True))
        self._counts_queue: queue.Queue = queue.Queue()
        self._counts_thread: threading.Thread | None = None
        self._counts_pending = None      # the newest request; older ones are dropped
        self._counts_generation = 0
        # Guard the pending/running pair together: a request that lands while the worker
        # is between reading the pending request and claiming it must not be lost.
        self._counts_lock = threading.Lock()
        self._counts_running = False
        self._removal_queue: queue.Queue = queue.Queue()
        self._removing_location = None

        log.info("window up — %s items indexed, fts5=%s, theme=%s (%.2fx), db=%s",
                 f"{self._total:,}", database.using_fts5(),
                 theming.get_theme_pref(), self.scale, database.DB_PATH)

        self.style = ttk.Style()
        _style_ttk(self.style, self.t)

        self.ctx = ContextMenu(self.root, self.t)
        self._build()
        _apply_titlebar_theme(self.root, self.t.mode == "dark",
                              self.t.surface_base, self.t.text_primary)
        self._install_window_frame()
        self._bind_keys()
        self._refresh_status()
        # This is a windowed EXE with no console: without a handler, an exception
        # inside a Tk callback disappears without a trace.
        self.root.report_callback_exception = self._on_tk_exception
        self.root.after(150, self._poll_folder_counts)   # folder counts arrive here
        self.root.after(200, self._poll_counts)          # sidebar counts arrive here
        self.root.after(100, self._poll_index_progress)
        self.root.after(100, self._poll_removal)
        self.root.after(50, self._poll_search)           # search results arrive here
        self.root.after(300, self._poll_integrity)       # index check results
        self.root.after(120, self._poll_access)          # availability checks
        self.root.after(200, self._poll_index_refresh)   # external index refreshes
        self.root.after(300, self._poll_index_probe)     # status checks on Settings
        self._start_integrity_check()                    # off the UI thread
        threading.Thread(target=database.ensure_perf_indexes,
                         name="PerfIndexes", daemon=True).start()
        self._total_thread = threading.Thread(
            target=lambda: self._total_results.put(
                database.get_total_count(
                    cancelled=lambda: self._closing or self._total_cancel.is_set())),
            name="IndexTotal", daemon=True)
        self._total_thread.start()
        self._source_thread = threading.Thread(
            target=self._repair_sources, name="LocationSources", daemon=True)
        self._source_thread.start()
        if database.rebuild_required() or database.locations_restored():
            self.root.after(200, self._prompt_rebuild)
        first_use = (not database.get_locations(detect_source=False)
                     and database.get_setting("setup_completed") != "1")
        if first_use:
            self.root.after(450, self._open_guided_setup)
        elif not theming.get_pref("sensitive_notice_ack", False):
            self.root.after(450, self._show_sensitive_notice)   # first-run notice

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _compute_scale(self):
        try:
            return min(3.0, max(1.0, self.root.winfo_fpixels("1i") / 96.0))
        except Exception:
            return 1.0

    def _install_window_frame(self):
        """Replace only the main window caption; dialogs remain native."""
        if sys.platform != "win32":
            return
        try:
            # Tk creates the real Windows wrapper when the window is mapped.
            self.root.update()
            self._window_frame = WindowsFrame(
                self.root, self.t.px(900), self.t.px(560), self.t.px(8))
            self._build_window_controls()
            self.root.bind("<Configure>", self._on_window_state, add="+")
        except Exception:
            log.exception("could not install the integrated window frame")
            if self._window_frame:
                self._window_frame.close()
            self._window_frame = None

    def _build_window_controls(self):
        if not self._window_frame or not self._window_frame.hwnd:
            return
        t = self.t
        self._caption_host = tk.Frame(self.root, bg=t.surface_base,
                                      width=t.px(138), height=t.px(66))
        self._caption_host.pack_propagate(False)
        self._caption_host.place(relx=1, x=0, y=0, anchor="ne")
        row = tk.Frame(self._caption_host, bg=t.surface_base)
        row.pack(side=tk.TOP, anchor="e", pady=t.px(14))
        self._caption_row = row
        self.btn_minimize = CaptionButton(row, t, "minimize", self._minimize_window)
        self.btn_maximize = CaptionButton(row, t, "maximize", self._toggle_maximize)
        self.btn_close = CaptionButton(row, t, "close", self._on_close)
        for button in (self.btn_minimize, self.btn_maximize, self.btn_close):
            button.pack(side=tk.LEFT)
        self._window_frame.set_maximize_button(
            t.px, self._toggle_maximize, self.btn_maximize.set_hover)
        self._caption_host.lift()
        self._header.bind("<Button-1>", self._drag_window)
        for widget in (self._title_host, self.title_lbl, self.sub_lbl,
                       self.preview.heading_bar, self.preview.heading):
            widget.bind("<Button-1>", self._drag_window)
            widget.bind("<Double-Button-1>", self._toggle_maximize)
        self.preview.card.body.bind("<Button-1>", self._drag_preview_header)
        self._header.bind("<Double-Button-1>", self._toggle_maximize)
        self._caption_host.bind("<Button-1>", self._drag_window)
        self._sync_preview_layout()
        self._on_window_state()

    def _drag_preview_header(self, event):
        if event.y < self.t.px(66):
            self._drag_window(event)

    def _drag_window(self, _event=None):
        if self._window_frame:
            self._window_frame.drag()

    def _minimize_window(self):
        self.root.iconify()

    def _toggle_maximize(self, _event=None):
        self.root.state("normal" if self.root.state() == "zoomed" else "zoomed")
        self._on_window_state()

    def _on_window_state(self, event=None):
        if event is not None and event.widget is not self.root:
            return
        if hasattr(self, "btn_maximize"):
            self.btn_maximize.set_maximized(self.root.state() == "zoomed")
        if self._window_frame:
            self._window_frame.refresh_resize_border()

    # ── theme plumbing ─────────────────────────────────────────────────────────

    def _bind_theme(self, widget, bg=None, fg=None, font=None):
        """Re-apply a widget's colours whenever the theme flips.

        Registering the rule where the widget is created means a new widget can
        never be forgotten by a hand-maintained list on the theme-change path.
        """
        def apply(t, w=widget, bg=bg, fg=fg, font=font):
            cfg = {}
            if bg:
                cfg["bg"] = getattr(t, bg)
            if fg:
                cfg["fg"] = getattr(t, fg)
            if font:
                cfg["font"] = font(t)
            try:
                w.configure(**cfg)
            except tk.TclError:
                pass
        self._theme_jobs.append(apply)
        apply(self.t)
        return widget

    # ── layout ─────────────────────────────────────────────────────────────────

    def _build(self):
        t = self.t
        self.sidebar = Sidebar(self.root, t, NAV_ITEMS, value=self._view,
                               command=self._show_view,
                               on_source=self._on_source_change,
                               on_kind=self._on_kind_from_sidebar,
                               on_index=self._on_index_change,
                               on_toggle=self._toggle_sidebar)
        self.sidebar.pack(side=tk.LEFT, fill=tk.Y)
        if not self._sidebar_on:
            self.sidebar.frame.pack_forget()
        self._refresh_sidebar_counts()

        self._build_preview()

        self.content = tk.Frame(self.root, bg=t.surface_base)
        self._bind_theme(self.content, bg="surface_base")
        self.content.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._build_header()
        self._build_search()
        self._build_status()
        self._build_cards()
        self._refresh_index_filters()
        self._show_view(self._view, initial=True)

    def _build_preview(self):
        t = self.t
        self.preview = PreviewPane(
            self.root, t,
            on_open=self._open_file,
            on_open_folder=self._open_containing_row,
            on_toggle_favorite=self._toggle_favorite,
            is_favorite=store.is_favorite,
        )
        self.preview.card.canvas.configure(width=t.preview_w)
        if self._preview_on:
            self.preview.pack(side=tk.RIGHT, fill=tk.Y)

    def _build_header(self):
        t = self.t
        bar = tk.Frame(self.content, bg=t.surface_base, height=t.px(70))
        bar.pack(fill=tk.X)
        bar.pack_propagate(False)
        self._header = bar
        self._bind_theme(bar, bg="surface_base")
        self._header_rule = tk.Frame(self.content, bg=t.border, height=1)
        self._header_rule.pack(fill=tk.X)
        self._bind_theme(self._header_rule, bg="border")

        # The expansion control stays in the header only while the sidebar is hidden.
        self.btn_sidebar = CanvasButton(bar, t, icon="chevron-right",
                                        variant="ghost",
                                        tooltip="Expand the sidebar",
                                        command=self._toggle_sidebar)

        # middle: the search field on search views, the view name elsewhere
        self._search_host = tk.Frame(bar, bg=t.surface_base)
        self._search_host.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(t.px(4), t.px(14)))
        if not self._sidebar_on:
            self.btn_sidebar.canvas.pack(side=tk.LEFT, before=self._search_host,
                                         padx=(t.px(14), t.px(6)))
        self._bind_theme(self._search_host, bg="surface_base")
        self.search = SearchField(self._search_host, t, placeholder="Search files…",
                                  on_change=self._on_query_change,
                                  on_activate=self._commit_search, surface="raised")
        self.search.canvas.configure(height=t.search_h)
        self.search.canvas.pack(fill=tk.X)

        self._title_host = tk.Frame(bar, bg=t.surface_base)
        self._bind_theme(self._title_host, bg="surface_base")
        self.title_lbl = tk.Label(self._title_host, text="", bg=t.surface_base,
                                  fg=t.text_primary, font=t.ui(21, medium=True), anchor="w")
        self.title_lbl.pack(side=tk.LEFT)
        self._bind_theme(self.title_lbl, bg="surface_base", fg="text_primary",
                         font=lambda th: th.ui(21, medium=True))
        self.sub_lbl = tk.Label(self._title_host, text="", bg=t.surface_base,
                                fg=t.text_muted, font=t.ui(12), anchor="w")
        self.sub_lbl.pack(side=tk.LEFT, padx=(t.px(12), 0))
        self._bind_theme(self.sub_lbl, bg="surface_base", fg="text_muted",
                         font=lambda th: th.ui(12))

        # right: ghost cluster, then the primary actions
        right = tk.Frame(bar, bg=t.surface_base)
        right.pack(side=tk.RIGHT, padx=(0, t.px(14)), before=self._search_host)
        self._header_actions = right
        self._bind_theme(right, bg="surface_base")
        self._header_compact = None
        self.btn_add = CanvasButton(right, t, text="Add folder", icon="plus",
                                    tooltip="Add a folder to index", command=self._pick_folder)
        self.btn_add.canvas.pack(side=tk.LEFT, padx=(0, t.px(6)))
        self.btn_index = CanvasButton(right, t, text="Update index", icon="refresh",
                                      variant="primary", tooltip="Update the search index",
                                      command=self._toggle_indexing)
        self.btn_index.canvas.pack(side=tk.LEFT, padx=(0, t.px(10)))
        self.btn_preview = CanvasButton(right, t, icon="layout-sidebar-right",
                                        variant="ghost", tooltip="Show or hide the preview pane",
                                        command=self._toggle_preview)
        self.btn_preview.set_active(self._preview_on)
        self.btn_preview.canvas.pack(side=tk.LEFT)
        self.btn_theme = CanvasButton(right, t,
                                      icon="sun" if t.mode == "dark" else "moon",
                                      variant="ghost",
                                      tooltip=("Switch to light appearance" if t.mode == "dark"
                                               else "Switch to dark appearance"),
                                      command=self._toggle_theme)
        self.btn_theme.canvas.pack(side=tk.LEFT, padx=(t.px(2), 0))
        self.btn_about = CanvasButton(right, t, icon="info-circle", variant="ghost",
                                      tooltip="About Whereisit", command=self._about)
        self.btn_about.canvas.pack(side=tk.LEFT, padx=(t.px(2), 0))

        self._header.bind("<Configure>", self._on_header_resize)

    def _build_search(self):
        """The concept's result-meta strip; the search field lives in the header."""
        t = self.t
        strip = tk.Frame(self.content, bg=t.surface_muted)
        strip.pack(fill=tk.X)
        self._meta_strip = strip
        self._bind_theme(strip, bg="surface_muted")
        self.count_lbl = tk.Label(strip, text="", bg=t.surface_muted, fg=t.text_primary,
                                  font=t.ui(12, medium=True), anchor="w")
        self.count_lbl.pack(side=tk.LEFT, padx=t.px(16), pady=t.px(6))
        self._bind_theme(self.count_lbl, bg="surface_muted", fg="text_primary",
                         font=lambda th: th.ui(12, medium=True))
        self.meta_right = tk.Label(strip, text="", bg=t.surface_muted, fg=t.text_muted,
                                   font=t.ui(12), anchor="e")
        self.meta_right.pack(side=tk.RIGHT, padx=t.px(16))
        self._bind_theme(self.meta_right, bg="surface_muted", fg="text_muted",
                         font=lambda th: th.ui(12))
        self._meta_rule = tk.Frame(self.content, bg=t.border, height=1)
        self._meta_rule.pack(fill=tk.X)
        self._bind_theme(self._meta_rule, bg="border")

        self.kind_selection = KindSelection((key for key, _label, _icon in FILE_TYPES),
                                   command=self._on_kind_change)

    def _build_cards(self):
        t = self.t
        host = tk.Frame(self.content, bg=t.surface_base)
        host.pack(fill=tk.BOTH, expand=True, padx=t.pad, pady=(t.px(10), t.px(2)))
        self._card_host = host
        self._bind_theme(host, bg="surface_base")

        # 1 — results
        self.results_card = Card(host, t)
        self.results = ResultsList(self.results_card.body, t,
                                   on_activate=self._open_containing_row,
                                   on_context=self._show_context,
                                   on_sort=self._on_sort,
                                   on_select=self._on_row_select)
        self.results.on_header_menu = self._header_menu
        self.results.frame.pack(fill=tk.BOTH, expand=True,
                                padx=t.px(2), pady=(t.px(2), 0))
        self._more_row = tk.Frame(self.results_card.body, bg=t.surface_raised)
        self._bind_theme(self._more_row, bg="surface_raised")
        self.btn_more = CanvasButton(self._more_row, t, text="Load more", icon="chevron-down",
                                     surface="raised", command=self._load_more)
        self.btn_more.canvas.pack(pady=(0, t.px(10)))

        # 2 — history
        self.history_card = Card(host, t)
        hist_head = tk.Frame(self.history_card.body, bg=t.surface_raised)
        hist_head.pack(fill=tk.X, padx=t.px(14), pady=(t.px(12), t.px(4)))
        self._bind_theme(hist_head, bg="surface_raised")
        self.hist_title = tk.Label(hist_head, text="Recent searches", bg=t.surface_raised,
                                   fg=t.text_primary, font=t.ui(14, medium=True), anchor="w")
        self.hist_title.pack(side=tk.LEFT)
        self._bind_theme(self.hist_title, bg="surface_raised", fg="text_primary",
                         font=lambda th: th.ui(14, medium=True))
        self.btn_clear_hist = CanvasButton(hist_head, t, text="Clear history", icon="trash",
                                           surface="raised", command=self._clear_history)
        self.btn_clear_hist.canvas.pack(side=tk.RIGHT)
        self.history_list = SimpleList(
            self.history_card.body, t, on_activate=self._run_history,
            empty_text="No searches yet — your queries will appear here.")
        self.history_list.frame.pack(fill=tk.BOTH, expand=True, padx=t.px(6), pady=t.px(6))

        # 3 — settings
        self.activity_card = Card(host, t)
        act_head = tk.Frame(self.activity_card.body, bg=t.surface_raised)
        act_head.pack(fill=tk.X, padx=t.px(10), pady=(t.px(8), 0))
        self._bind_theme(act_head, bg="surface_raised")
        act_title = tk.Label(act_head, text="Recent changes", bg=t.surface_raised,
                             fg=t.text_primary, font=t.ui(13, medium=True), anchor="w")
        act_title.pack(side=tk.LEFT)
        self._bind_theme(act_title, bg="surface_raised", fg="text_primary",
                         font=lambda th: th.ui(13, medium=True))
        self.btn_activity_clear = CanvasButton(act_head, t, text="Clear log", icon="x",
                                               surface="raised", command=self._clear_activity)
        self.btn_activity_clear.canvas.pack(side=tk.RIGHT)
        self.btn_refresh_now = CanvasButton(act_head, t, text="Refresh now", icon="refresh",
                                            surface="raised", command=self._refresh_now)
        self.btn_refresh_now.canvas.pack(side=tk.RIGHT, padx=(0, t.px(6)))
        self.activity_note = tk.Label(
            self.activity_card.body, bg=t.surface_raised, fg=t.text_muted,
            font=t.ui(11), anchor="w", justify=tk.LEFT, wraplength=t.px(700),
            text="Automatic refresh is planned for a future build.\n"
                 "Changes noticed during indexing, including the first scan and "
                 "OneDrive sync. The person who made a SharePoint change "
                 "is not available here.")
        self.activity_note.pack(fill=tk.X, padx=t.px(10), pady=(t.px(4), t.px(2)))
        self._bind_theme(self.activity_note, bg="surface_raised", fg="text_muted",
                         font=lambda th: th.ui(11))
        self.activity_list = ResultsList(self.activity_card.body, t, mode="activity",
                                         on_activate=self._open_activity_row)
        self.activity_list.set_empty_text("No index changes logged yet.")
        self.activity_list.frame.pack(fill=tk.BOTH, expand=True, padx=t.px(6), pady=t.px(6))

        self.settings_card = Card(host, t)
        self.locations = LocationsPanel(self.settings_card.body, t,
                                        on_add_folder=self._pick_folder,
                                        on_add_network=self._add_network_path,
                                        on_detect_onedrive=self._open_onedrive,
                                        on_setup=self._open_guided_setup,
                                        on_remove=self._remove_location,
                                        on_verify_index=self._verify_index,
                                        on_erase_data=self._erase_app_data,
                                        on_add_index=self._add_search_index,
                                        on_refresh_index=self._refresh_search_index,
                                        on_toggle_index=self._toggle_search_index,
                                        on_remove_index=self._remove_search_index,
                                        on_map_paths=self._map_search_index_paths)
        self.locations.frame.pack(fill=tk.BOTH, expand=True)

    def _build_status(self):
        t = self.t
        wrap = tk.Frame(self.content, bg=t.surface_base)
        wrap.pack(side=tk.BOTTOM, fill=tk.X, padx=t.pad, pady=(t.px(8), t.px(10)))
        self._bind_theme(wrap, bg="surface_base")
        self._status_wrap = wrap
        self.status_lbl = tk.Label(wrap, text="", bg=t.surface_base, fg=t.text_secondary,
                                   font=t.ui(11), anchor="w", cursor="hand2")
        self.status_lbl.pack(side=tk.LEFT)
        self._bind_theme(self.status_lbl, bg="surface_base", fg="text_secondary",
                         font=lambda th: th.ui(11))
        self.status_lbl.bind("<Button-1>", lambda _e: self._open_index_folder())
        self.status_lbl.bind("<Enter>", lambda _e: self.status_lbl.configure(fg=self.t.accent_text))
        self.status_lbl.bind("<Leave>", lambda _e: self._apply_status_colour())

        self.hint_lbl = tk.Label(
            wrap, text="Ctrl+F focus · Ctrl+P preview · F5 index · Ctrl+wheel zoom",
            bg=t.surface_base, fg=t.text_muted, font=t.ui(11))
        self.hint_lbl.pack(side=tk.LEFT, padx=(t.px(18), 0))
        self._bind_theme(self.hint_lbl, bg="surface_base", fg="text_muted",
                         font=lambda th: th.ui(11))

        self.progress = ProgressBar(wrap, t, width=110, surface="base")
        self.count_lbl_status = tk.Label(wrap, text="", bg=t.surface_base, fg=t.text_muted,
                                         font=t.ui(11), anchor="e")
        self.count_lbl_status.pack(side=tk.RIGHT)
        self._bind_theme(self.count_lbl_status, bg="surface_base", fg="text_muted",
                         font=lambda th: th.ui(11))
        wrap.bind("<Configure>", self._on_status_resize)

    def _on_status_resize(self, event=None):
        width = event.width if event else self._status_wrap.winfo_width()
        if width < self.t.px(680):
            self.hint_lbl.pack_forget()
        elif not self.hint_lbl.winfo_manager():
            self.hint_lbl.pack(side=tk.LEFT, padx=(self.t.px(18), 0),
                               before=self.count_lbl_status)

    def _apply_status_colour(self):
        self.status_lbl.configure(fg=self.t.text_secondary)

    # ── keyboard ───────────────────────────────────────────────────────────────

    def _bind_keys(self):
        self.root.bind("<Control-f>", lambda _e: self.search.focus())
        self.root.bind("<F5>", lambda _e: self._toggle_indexing())
        self.root.bind("<Control-p>", lambda _e: self._toggle_preview())
        self.root.bind("<Control-t>", lambda _e: self._toggle_theme())
        # zoom: Ctrl + wheel (one step per notch) and Ctrl +/−/0
        self.root.bind_all("<Control-MouseWheel>", self._on_zoom_wheel)
        for seq in ("<Control-plus>", "<Control-equal>", "<Control-KP_Add>"):
            self.root.bind(seq, lambda _e: self._nudge_zoom(+1))
        for seq in ("<Control-minus>", "<Control-KP_Subtract>"):
            self.root.bind(seq, lambda _e: self._nudge_zoom(-1))
        self.root.bind("<Control-Key-0>", lambda _e: self._set_zoom(theming.ZOOM_DEFAULT))
        for i, (key, _label, _icon) in enumerate(NAV_ITEMS, start=1):
            self.root.bind(f"<Control-Key-{i}>",
                           lambda _e, k=key: self._show_view(k))

    # ── zoom (Ctrl + mouse wheel, Ctrl +/−/0) ──────────────────────────────────

    def _on_zoom_wheel(self, e):
        """One 10 % step per wheel notch; trackpads send partial deltas, so accumulate."""
        self._wheel_acc += e.delta
        steps = int(self._wheel_acc / 120)
        if steps:
            self._wheel_acc -= steps * 120
            self._nudge_zoom(steps)
        return "break"

    def _nudge_zoom(self, steps):
        self._set_zoom(self.zoom + steps * theming.ZOOM_STEP)

    def _set_zoom(self, target):
        zoom = theming.set_zoom(target)
        if abs(zoom - self.zoom) < 0.001:
            return
        self.zoom = zoom
        self.scale = self.dpi * zoom
        self.t = theming.build_theme(scale=self.scale)
        theming.apply_named_fonts(self.t)
        self._rebuild_shell()
        self._set_status(f"Zoom {int(round(zoom * 100))}%  ·  Ctrl+wheel adjusts, Ctrl+0 resets")

    def _rebuild_shell(self):
        """Re-create the interface at the new scale; the current query and view survive."""
        query = self.search.value
        view = self._view
        self._caption_host = None
        for child in list(self.root.winfo_children()):
            child.destroy()
        self._theme_jobs = []
        self.style = ttk.Style()
        _style_ttk(self.style, self.t)
        self.ctx = ContextMenu(self.root, self.t)
        if self._window_frame:
            self._window_frame.min_width = self.t.px(900)
            self._window_frame.min_height = self.t.px(560)
            self._window_frame.border = self.t.px(8)
        self._build()
        self._build_window_controls()
        _apply_titlebar_theme(self.root, self.t.mode == "dark",
                              self.t.surface_base, self.t.text_primary)
        if self._indexing:
            self.btn_index.set_label(text="" if self._header_compact else "Stop",
                                     icon="player-stop", variant="secondary")
        self._show_view(view)
        if query:
            self.search.set_value(query)
            if view in ("search", "recents"):
                self._on_query_change(query)
        self._refresh_status()

    # ── header actions collapse to icon-only on narrow windows ────────────────

    def _on_header_resize(self, event=None):
        """Below the breakpoint the action buttons lose their text, not their glyph."""
        self._sync_preview_layout()
        try:
            width = self._header.winfo_width()
        except Exception:
            return
        if width <= 1:                  # not laid out yet — don't guess
            return
        compact = width < self.t.px(780)
        if compact == self._header_compact:
            return
        self._header_compact = compact
        self.btn_add.set_label(text="" if compact else "Add folder")
        self.btn_index.set_label(text="" if compact else
                                 ("Stop" if self._indexing else "Update index"))
        placeholder = "Search…" if compact else "Search files…"
        if self.search.placeholder != placeholder:
            self.search.placeholder = placeholder
            if self.search._placeholder_on:
                self.search._showing_placeholder()

    # ── sidebar: filters, counts, collapse ────────────────────────────────────

    def _kind_set(self):
        """Active kind filter as a set of keys; {"all"} when nothing is filtered."""
        values = self.kind_selection.values()
        return values or {"all"}

    # ── index freshness: refresh now, on a timer, and the change log ──────────

    def _refresh_now(self):
        """One incremental pass over the locations, from the Activity view."""
        if self._indexing:
            self._set_status("Indexing is already running")
            return
        self._start_indexing()

    def _on_index_finished(self, stats):
        """The indexer reports what changed. This runs on the indexer's thread, so it
        only touches the database and preferences."""
        changes = stats.get("changes") or []
        if not (stats.get("stopped") or stats.get("failed") or self._closing):
            try:
                if changes:
                    database.log_index_changes(changes)
                database.prune_index_log()
                theming.set_pref("last_refresh", int(time.time()))
                if changes and not getattr(self, "_fts_optimized", False):
                    self._fts_optimized = True   # once per session
                    database.optimize_fts()
                database.optimize_db()
            except Exception:
                log.exception("writing the change log failed")

    def _clear_activity(self):
        try:
            database.clear_index_log()
        except Exception:
            log.exception("clearing the change log failed")
        self._refresh_activity()

    def _refresh_activity(self):
        try:
            rows = database.get_index_log(500)
        except Exception:
            rows = []
        self.activity_list.set_rows([
            {
                "name": os.path.basename(r["path"]) or r["path"],
                "path": r["path"],
                "action": r["action"],
                "detected_text": _fmt_date(r["ts"]),
                "source": r["source"],
            }
            for r in rows
        ])
        self._set_status(f"{len(rows):,} change{'s' if len(rows) != 1 else ''} logged"
                         if rows else "No changes logged yet")

    def _open_activity_row(self, row):
        """Open the folder of a path seen in the index change log."""
        path = (row or {}).get("path")
        if path:
            try:
                parent = os.path.dirname(path)
                if (row or {}).get("action") == "removed" and os.path.isdir(parent):
                    _os_open(parent)
                else:
                    self._open_containing_row({"path": path})
            except Exception:
                log.exception("opening the change's folder failed")

    def _filter_by_type(self, row):
        """Right-click a row: show only that file type (the sidebar's File type panel)."""
        _icon, fam = icons.classify_file(row["name"], row.get("is_dir", False))
        keys = {k for k, _l, _i in FILE_TYPES if k != "all"}
        if fam not in keys:
            self._set_status(f"No sidebar filter for “{fam}” — narrow it with the search box")
            return
        self.kind_selection.set_values({fam})

    def _filter_by_source(self, row):
        """Right-click a row: show only that row's source (Local / Network / OneDrive)."""
        label = str(row.get("source") or "local").title()
        if label in SOURCES and label != self._source:
            self._on_source_change(label)
        self.sidebar.set_filters(source=self._source, kind=self._kind_set(),
                                 index=self._index_filter)

    def _clear_filters(self):
        self.kind_selection.selected.clear()
        self._source = "All"
        self._do_search()
        self.sidebar.set_filters(source=self._source, kind=self._kind_set(),
                                 index=self._index_filter)

    def _on_kind_from_sidebar(self, key):
        if key == "all":
            self.kind_selection.set_values(set())
        else:
            self.kind_selection.toggle(key)

    def _toggle_sidebar(self):
        self._sidebar_on = not self._sidebar_on
        theming.set_pref("sidebar", self._sidebar_on)
        if self._sidebar_on:
            self.sidebar.frame.pack(side=tk.LEFT, fill=tk.Y, before=self.content)
            self.btn_sidebar.canvas.pack_forget()
        else:
            self.sidebar.frame.pack_forget()
            self.btn_sidebar.canvas.pack(side=tk.LEFT, before=self._search_host,
                                         padx=(self.t.px(14), self.t.px(6)))
        self._sync_preview_layout()

    def _refresh_sidebar_counts(self, query=None, source=None):
        """Recompute the sidebar panels: index totals, or totals within the search.

        Only the newest request survives: a worker that is still counting an older
        query loops once more for the latest one, so the panels can never settle on
        numbers that belong to a query the list is no longer showing.
        """
        index_ids = None if self._index_filter == "all" else (self._index_filter,)
        key = (query, source, self._total, self._index_filter)
        if key == getattr(self, "_counts_key", None):
            return                       # panels already match: nothing to recount
        self._counts_key = key
        self._counts_generation += 1
        self._apply_sidebar_counts(query, None, None)
        with self._counts_lock:
            self._counts_pending = (query, source, self._counts_generation, index_ids)
            if self._counts_running:
                return                   # the live worker will pick the newer request up
            self._counts_running = True
        self._counts_thread = threading.Thread(target=self._counts_worker, daemon=True)
        self._counts_thread.start()

    def _counts_worker(self):
        while True:
            # Claim the newest request and clear it under the lock, so a request that
            # arrives during the count is never dropped when this one is claimed.
            with self._counts_lock:
                pending = self._counts_pending
                self._counts_pending = None
                if pending is None:
                    self._counts_running = False
                    return
            query, source, generation, index_ids = pending

            def cancelled():
                return self._closing or generation != self._counts_generation
            # Let results and their first paint finish before optional facets
            # compete for CPU/IO. Rapid typing never starts an obsolete scan.
            deadline = time.monotonic() + 0.2
            while not cancelled() and time.monotonic() < deadline:
                time.sleep(0.01)
            if cancelled():
                continue
            try:
                sources, kinds = indexes.counts_for(
                    query, source, cancelled=cancelled, time_budget=0.15,
                    index_ids=index_ids)
            except Exception:
                log.exception("sidebar counts failed")
                continue                 # loop: take a newer request, or idle out cleanly
            if not cancelled():
                self._counts_queue.put((generation, query, sources, kinds))

    def _repair_sources(self):
        try:
            changed = database.repair_location_sources(
                cancelled=lambda: self._closing or self._source_cancel.is_set())
            if changed and not self._source_cancel.is_set():
                self._source_results.put(changed)
        except Exception:
            log.exception("could not refresh location source labels")

    def _poll_counts(self):
        # A poll that raises would stop re-scheduling itself and the UI would quietly
        # stop updating, so the whole body is guarded and the re-arm always happens.
        try:
            try:
                self._source_results.get_nowait()
                if not self._source_cancel.is_set():
                    self._counts_key = None
                    self.locations.refresh()
                    if self._view in ("search", "recents"):
                        self._do_search()
                    else:
                        self._refresh_sidebar_counts()
            except queue.Empty:
                pass
            try:
                total = self._total_results.get_nowait()
                if not self._total_cancel.is_set():
                    self._total = total
                    self.count_lbl_refresh()
                    self._update_empty_hint()
            except queue.Empty:
                pass
            try:
                while True:
                    generation, query, sources, kinds = self._counts_queue.get_nowait()
                    if generation == self._counts_generation:
                        self._apply_sidebar_counts(query, sources, kinds)
            except queue.Empty:
                pass
        except Exception:
            log.exception("a sidebar poll failed")
        finally:
            self.root.after(400, self._poll_counts)

    def _apply_sidebar_counts(self, query, sources, kinds):
        # "All" is the sum of this request's own rows, so one apply is always
        # self-consistent — never a mix of two different queries.
        current = sum(sources.values()) if sources is not None else None
        rows = []
        for label in SOURCES:
            key = label
            if key == "All":
                rows.append((label, key, current, "generic"))
            else:
                fam = icons.source_family(key.lower())
                rows.append((label, key, sources.get(key.lower(), 0)
                             if sources is not None else None, fam))
        kind_rows = [(label, key, current if key == "all" else kinds.get(key, 0))
                     if kinds is not None else (label, key, None)
                     for key, label, _icon in FILE_TYPES]
        index_rows = indexes.filter_rows(primary_count=self._total)
        self.sidebar.set_counts(rows, kind_rows, index_rows)

    def _update_meta_right(self):
        if not hasattr(self, "meta_right"):
            return
        if self._index_broken:
            label = "Index needs attention"
        elif self._sort_col == "name":
            label = "Sorted by name"
        elif self._sort_col == "size":
            label = "Sorted by size"
        elif self._sort_col == "modified":
            label = "Sorted by modified date"
        else:
            label = ("Sorted by relevance" if self._view == "search" and
                     self.search.value.strip() else "Recently modified")
        self.meta_right.configure(text=label)

    # ── views ──────────────────────────────────────────────────────────────────

    def _show_view(self, view, initial=False):
        if view not in VIEW_TITLES:
            view = "search"
        self._view = view
        self.sidebar.set_value(view)
        title, sub = VIEW_TITLES[view]
        self._offset = 0
        self._update_meta_right()

        search_view = view in ("search", "recents", "favorites")
        self.sidebar.set_filters_visible(search_view)
        self._sync_preview_layout()
        if search_view:
            if not self._search_host.winfo_manager():
                self._search_host.pack(side=tk.LEFT, fill=tk.X, expand=True,
                                       padx=(self.t.px(4), self.t.px(14)))
            self._title_host.pack_forget()
            if not self._meta_strip.winfo_manager():
                self._meta_rule.pack(fill=tk.X)
                self._meta_strip.pack(fill=tk.X, before=self._meta_rule)
            self.sidebar.set_filters(source=self._source, kind=self._kind_set(),
                                 index=self._index_filter)
        else:
            self._search_host.pack_forget()
            self.title_lbl.configure(text=title)
            self.sub_lbl.configure(text=sub)
            self._title_host.pack(side=tk.LEFT, fill=tk.X, expand=True,
                                  padx=(self.t.px(4), self.t.px(10)))
            self._meta_strip.pack_forget()
            self._meta_rule.pack_forget()
            self.sidebar.set_filters(source=self._source, kind=self._kind_set(),
                                 index=self._index_filter)

        for card in (self.results_card, self.history_card, self.settings_card,
                     self.activity_card):
            card.pack_forget()
        if view not in ("search", "recents"):
            self._search_generation += 1  # discard a query from the prior view
        if view == "history":
            self.history_card.pack(fill=tk.BOTH, expand=True)
        elif view == "settings":
            self.settings_card.pack(fill=tk.BOTH, expand=True)
        elif view == "activity":
            self.activity_card.pack(fill=tk.BOTH, expand=True)
            self._refresh_activity()
        else:
            self.results_card.pack(fill=tk.BOTH, expand=True)

        if view == "history":
            self._refresh_history()
            self._update_more_button(0, 0)
        elif view == "settings":
            self.locations.enable_row_menu(self._index_one_location, self._show_menu)
            self.locations.refresh()
            self._probe_search_indexes()
            self._update_more_button(0, 0)
        elif view == "favorites":
            self._refresh_favorites()
        else:
            self._do_search()

        if not initial and view in ("search", "recents") and self.search.value.strip():
            self.search.focus()

    def _refresh_favorites(self):
        paths = [fav["path"] for fav in store.load_favorites()]
        self._favorite_generation += 1
        generation = self._favorite_generation
        self._favorite_cache = {path: self._favorite_cache[path]
                                for path in paths if path in self._favorite_cache}
        rows = [self._favorite_cache.get(path) or {
            "name": os.path.basename(path.rstrip("\\/")) or path,
            "path": path,
            "is_dir": False,
            "source": "network" if path.startswith("\\\\") else "local",
            "size_bytes": 0,
            "size_text": "",
            "modified_ts": 0.0,
            "modified_text": "",
        } for path in paths]
        self.results.set_rows(rows)
        self.results.set_highlight(())
        self.count_lbl.configure(text=f"{_fmt_int(len(rows))} favorite"
                                      f"{'s' if len(rows) != 1 else ''}")
        self._update_more_button(0, 0)
        if not rows:
            self.results.set_empty_text(
                "No favorites yet.\nRight-click a result and choose “Add to favorites”."
            )
        else:
            threading.Thread(target=self._load_favorite_details,
                             args=(generation, paths), name="FavoriteDetails",
                             daemon=True).start()

    def _load_favorite_details(self, generation, paths):
        """Network files may be offline, so never probe them on Tk's event loop."""
        rows = []
        drive_cache = {}
        for path in paths:
            if self._closing or generation != self._favorite_generation:
                return
            try:
                info = os.stat(path)
            except OSError:
                info = None
            is_dir = bool(info and stat.S_ISDIR(info.st_mode))
            rows.append({
                "name": os.path.basename(path.rstrip("\\/")) or path,
                "path": path,
                "is_dir": is_dir,
                "source": classify_source(path, drive_cache=drive_cache),
                "size_bytes": -1 if is_dir else (info.st_size if info else 0),
                "size_text": "" if is_dir else (_fmt_size(info.st_size) if info else ""),
                "modified_ts": float(info.st_mtime) if info else 0.0,
                "modified_text": _fmt_date(info.st_mtime) if info else "missing",
            })
        self._favorite_results.put((generation, rows))

    def _refresh_history(self):
        items = store.load_history()
        self.history_list.set_rows([
            {
                "title": item["query"],
                "subtitle": (f"{_fmt_int(item['results'])}"
                             f"{'' if item.get('total_exact', True) else '+'} results"
                             if item.get("results") else ""),
                "right": _relative_time(item.get("at", 0)),
                "icon": "history",
                "key": item["query"],
            }
            for item in items
        ])
        self.count_lbl.configure(text=f"{_fmt_int(len(items))} search"
                                      f"{'es' if len(items) != 1 else ''}")

    def _run_history(self, query):
        self.search._clear_placeholder()
        self.search.var.set(query)
        self.search.focus()
        self._show_view("search")

    def _clear_history(self):
        store.clear_history()
        self._refresh_history()
        self._set_status("Search history cleared.")

    # ── search pipeline ────────────────────────────────────────────────────────

    def _on_query_change(self, _value):
        # Invalidate running work at the keystroke, not after the debounce.
        self._search_generation += 1
        self._counts_generation += 1
        self._counts_key = None
        # Typing anywhere but the text views means "take me to the results".
        if self._view in ("history", "settings", "favorites") and self.search.value.strip():
            self._show_view("search")
            return
        if self._debounce:
            self.root.after_cancel(self._debounce)
        self._debounce = self.root.after(40, self._do_search)

    def _on_source_change(self, value):
        self._source = value
        self._do_search()
        self.sidebar.set_filters(source=self._source, kind=self._kind_set(),
                                 index=self._index_filter)

    def _on_kind_change(self, _kinds):
        self._do_search()
        self.sidebar.set_filters(source=self._source, kind=self._kind_set(),
                                 index=self._index_filter)

    def _on_index_change(self, value):
        self._index_filter = value
        self._counts_key = None
        self._do_search()
        self.sidebar.set_filters(source=self._source, kind=self._kind_set(),
                                 index=self._index_filter)

    def _refresh_index_filters(self):
        """Keep the index-origin filter in step with the registry."""
        rows = indexes.filter_rows(primary_count=self._total)
        valid = {row[1] for row in rows}
        if self._index_filter not in valid:
            self._index_filter = "all"
        self.sidebar.set_counts(index_rows=rows)
        self.sidebar.set_filters(source=self._source, kind=self._kind_set(),
                                 index=self._index_filter)
        self._counts_key = None

    def _on_sort(self, col, reverse):
        """Header click → re-query in that order, not sort of the loaded page."""
        self._sort_col, self._sort_rev = col, reverse
        self._update_meta_right()
        if self._view in ("search", "recents"):
            self._do_search()

    def _commit_search(self):
        """Enter in the search box: remember the query, then open what's selected."""
        query = self.search.value.strip()
        if query:
            store.push_history(query, self._last_total, exact=self._last_total_exact)
        row = self.results.selected_row()
        if row:
            self._open_containing_row(row)

    def _do_search(self, reset: bool = True):
        # A filter/header action can submit before the typing timer fires.
        # Consume that timer so it cannot clear and repeat the newer results.
        if self._debounce is not None:
            self.root.after_cancel(self._debounce)
            self._debounce = None
        query = self.search.value.strip()
        if reset:
            self._offset = 0
            self._last_total = 0
            self._last_total_exact = False
        src = None if self._source == "All" else self._source.lower()
        kinds = self.kind_selection.values() or None
        index_ids = None if self._index_filter == "all" else (self._index_filter,)
        self._refresh_sidebar_counts(query, src)     # panels track the current query

        self._search_generation += 1
        generation = self._search_generation
        browsing = not query
        self._update_meta_right()
        request = (generation, self._view, query, src, kinds, self._sort_col,
                   self._sort_rev, self._offset, reset, browsing, index_ids)
        self._search_requests.put(request)
        if reset:
            self.results.set_rows([], highlight=())
            self.results.set_empty_text("Searching…")
            self._update_more_button(0, 0)
        self.count_lbl.configure(text="Searching…")

    def _search_worker(self):
        """Keep SQLite work off Tk; only the newest pending request is useful."""
        while True:
            request = self._search_requests.get()
            if request is None:
                return
            try:
                while True:
                    newer = self._search_requests.get_nowait()
                    if newer is None:
                        return
                    request = newer
            except queue.Empty:
                pass
            (generation, view, query, src, kinds, order, reverse, offset, reset,
             browsing, index_ids) = request

            def cancelled():
                return self._closing or generation != self._search_generation
            if cancelled():
                continue
            start = time.perf_counter()
            self._search_idle.clear()
            try:
                if view == "recents" or browsing:
                    sort = order if view == "recents" or order in (
                        "name", "path", "size", "modified", "source") else None
                    out = indexes.recent_files(limit=_PAGE_SIZE, offset=offset,
                                               source_filter=src, kinds=kinds,
                                               order_by=sort, reverse=reverse,
                                               cancelled=cancelled, exact_total=False,
                                               index_ids=index_ids)
                else:
                    out = indexes.search_files(query, limit=_PAGE_SIZE, offset=offset,
                                               source_filter=src, order_by=order,
                                               reverse=reverse, kinds=kinds,
                                               cancelled=cancelled, exact_total=False,
                                               index_ids=index_ids)
            except Exception as exc:
                log.exception("search worker failed")
                out = {"rows": [], "total": 0,
                       "error": f"{type(exc).__name__}: {exc}"}
            finally:
                self._search_idle.set()
            if not cancelled():
                elapsed = max(1, int((time.perf_counter() - start) * 1000))
                self._search_results.put((request, out, elapsed))

    def _poll_search(self):
        try:
            while True:
                request, out, elapsed = self._search_results.get_nowait()
                if request[0] == self._search_generation and not self._closing:
                    self._apply_search_result(request, out, elapsed)
        except queue.Empty:
            pass
        finally:
            try:
                while True:
                    generation, rows = self._favorite_results.get_nowait()
                    if (generation == self._favorite_generation
                            and self._view == "favorites" and not self._closing):
                        selected = self.results.selected_row()
                        selected_path = selected["path"] if selected else None
                        self._favorite_cache.update({row["path"]: row for row in rows})
                        self.results.set_rows(rows)
                        if selected_path:
                            self.results.selected = next(
                                (i for i, row in enumerate(rows)
                                 if row["path"] == selected_path), None)
                            self.results._notify_select()
            except queue.Empty:
                pass
            if not self._closing:
                self.root.after(16, self._poll_search)

    def _apply_search_result(self, request, out, elapsed):
        (generation, view, query, _src, _kinds, order, _reverse, _offset, reset,
         browsing, _index_ids) = request
        self._search_applied_generation = generation
        self._query_ms = elapsed
        if view == "recents":
            empty = ("Nothing indexed yet.\nAdd a folder and press “Index now”."
                     if not self._total else "No items match this filter.")
        elif browsing:
            empty = ("Nothing indexed yet.\nAdd a folder and press “Index now”."
                     if not self._total else "Nothing indexed matches these filters.")
        else:
            empty = "No matching files. Try fewer words or check the indexed folders."

        if out["error"]:
            log.error("search failed for %r: %s", query, out["error"])
            self.results.set_rows([])
            self.results.set_empty_text(
                f"Search failed — {out['error']}\n\n"
                f"Details were written to {applog.LOG_PATH}"
            )
            self.count_lbl.configure(text="Search error")
            self._update_more_button(0, 0)
            self._set_status(f"Search failed: {out['error']}")
            return

        rows = [self._to_row(r) for r in out["rows"]]
        if reset:
            self.results.set_rows(rows, highlight=query.split() if view == "search" else ())
        else:
            self.results.append_rows(rows)
        self._offset += len(rows)

        total = out["total"]
        exact = out.get("total_exact", True)
        self._last_total = total if exact else self._offset
        self._last_total_exact = exact
        if browsing:
            label = (f"{_fmt_int(total)} indexed items" if exact
                     else f"{_fmt_int(self._offset)}+ indexed items")
            if order is None:
                label += " · recent first"
        else:
            label = (f"{_fmt_int(total)} result{'s' if total != 1 else ''}" if exact
                     else f"{_fmt_int(self._offset)}+ results")
        self.count_lbl.configure(text=label)
        self._update_more_button(self._offset, total, exact=exact)

        warnings = out.get("warnings") or []
        if warnings:
            self._set_status(
                f"{len(warnings)} search index{'es' if len(warnings) != 1 else ''} "
                f"unavailable — {warnings[0]}")

        if not rows:
            self.results.set_empty_text(empty)

    def _load_more(self):
        if self._offset >= _MAX_VISIBLE:
            return
        self._do_search(reset=False)

    def _update_more_button(self, shown: int, total: int, exact: bool = True):
        at_cap = shown >= _MAX_VISIBLE
        more = 0 < shown < total and not at_cap
        # winfo_manager(), not winfo_ismapped(): the latter is also 0 while the
        # window is still hidden or minimised, which would re-pack on every call.
        packed = self._more_row.winfo_manager() == "pack"
        if more:
            remaining = min(total - shown, _MAX_VISIBLE - shown)
            self.btn_more.set_label(text=f"Load more ({_fmt_int(remaining)})" if exact
                                    else "Load more",
                                    icon="chevron-down")
            if not packed:
                self._more_row.pack(fill=tk.X)
        elif packed:
            self._more_row.pack_forget()
        if at_cap and shown < total:
            self._set_status(f"Showing the first {_fmt_int(shown)} matches — "
                             "add a keyword to narrow the search.")

    def _to_row(self, r):
        is_dir = bool(r.get("is_dir"))
        return {
            "name": r["name"],
            "path": r["path"],
            "is_dir": is_dir,
            "source": classify_source(r["path"], r.get("source") or "local",
                                      detect_onedrive=False, probe_drive=False),
            "size_bytes": -1 if is_dir else int(r.get("size") or 0),
            "size_text": "" if is_dir else _fmt_size(r.get("size") or 0),
            "modified_ts": float(r.get("modified") or 0),
            "modified_text": _fmt_date(r.get("modified") or 0),
            "index_id": r.get("index_id") or indexes.PRIMARY_ID,
            "index_name": r.get("index_name") or indexes.PRIMARY_NAME,
            "index_external": bool(r.get("index_external")),
            "access_status": r.get("access_status") or indexes.STATUS_UNCHECKED,
            "access_text": r.get("access_text") or "Not checked",
            "resolved_path": r.get("resolved_path"),
            "access_reason": r.get("access_reason"),
        }

    def _update_empty_hint(self):
        if self._index_broken:
            self.results.set_empty_text(
                "The search index appears to be damaged, so results are disabled.\n\n"
                "Use “Rebuild index” to rescan your authorised locations."
            )
            return
        self.results.set_empty_text(
            "Start with a file name, project, or keyword."
        )

    # ── preview pane ───────────────────────────────────────────────────────────

    def _preview_fits(self):
        """Reserve enough width for search and results at the current zoom."""
        sidebar = self.t.sidebar_w if self._sidebar_on else 0
        width = self.root.winfo_width()
        if width <= 1:
            width = self._initial_width
        return (width - sidebar - self.t.preview_w
                >= self.t.px(540))

    def _sync_preview_layout(self):
        if (self._closing or not hasattr(self, "btn_preview")
                or not hasattr(self, "preview")):
            return
        try:
            if not self.preview.card.canvas.winfo_exists():
                return
        except tk.TclError:
            return
        search_view = self._view in ("search", "recents", "favorites")
        fits = self._preview_fits()
        should_show = search_view and self._preview_on and fits
        self.btn_preview.set_disabled(not search_view or not fits)
        self.btn_preview.set_active(should_show)
        if self.btn_preview._tip:
            self.btn_preview._tip.text = (
                "Preview needs a wider window or smaller zoom" if search_view and not fits
                else "Show or hide the preview pane")
        if should_show:
            if not self.preview.card.canvas.winfo_manager():
                self.preview.pack(side=tk.RIGHT, fill=tk.Y)
                self.preview.show(self.results.selected_row())
        else:
            self.preview.pack_forget()
        if self._window_frame:
            self._header_actions.pack_configure(
                padx=(0, self.t.px(14 if should_show else 148)))
            if getattr(self, "_caption_host", None) is not None:
                self._caption_host.lift()
                self._window_frame.refresh_resize_border()

    def _toggle_preview(self):
        if self._view not in ("search", "recents", "favorites"):
            return
        if not self._preview_fits():
            self._set_status("Preview needs a wider window or smaller zoom.")
            return
        self._preview_on = not self._preview_on
        theming.set_pref("preview", self._preview_on)
        self._sync_preview_layout()

    def _on_row_select(self, row):
        if row is not None:
            self._check_access_async(row)
        if not self._preview_on:
            return
        self.preview.show(row)
        if row and row.get("is_dir"):
            self._start_folder_count(row["path"])
            self.preview.set_items("counting…")

    def _check_access_async(self, row):
        """Probe the original/mapped path off the UI thread.

        Network paths can block for seconds, so availability is never tested
        while rows are being painted. The list starts in the 'not checked' state.
        """
        if self._closing:
            return
        key = (row.get("index_id") or indexes.PRIMARY_ID, row.get("path") or "")
        if key in self._access_pending:
            return
        self._access_pending.add(key)
        self._access_job += 1
        job = self._access_job

        def work():
            try:
                result = indexes.resolve_row_path(row)
            except Exception as exc:
                result = {"status": indexes.STATUS_UNAVAILABLE,
                          "path": row.get("path", ""),
                          "original_path": row.get("path", ""),
                          "mapped": False,
                          "reason": f"{type(exc).__name__}: {exc}"}
            self._access_results.put((job, key, row, result))

        threading.Thread(target=work, name="AccessCheck", daemon=True).start()

    def _poll_access(self):
        try:
            while True:
                _job, key, row, result = self._access_results.get_nowait()
                self._access_pending.discard(key)
                if self._closing:
                    continue
                self._apply_access_result(row, result)
                self.results.refresh_row(row)
                if self.results.selected_row() is row and self._preview_on:
                    self.preview.show(row)
        except queue.Empty:
            pass
        finally:
            if not self._closing:
                self.root.after(120, self._poll_access)

    @staticmethod
    def _apply_access_result(row, result):
        row["access_status"] = result.get("status") or indexes.STATUS_UNCHECKED
        row["access_text"] = indexes.access_text(result)
        row["resolved_path"] = result.get("path")
        row["access_reason"] = result.get("reason")
        row["access_mapped"] = bool(result.get("mapped"))

    def _start_folder_count(self, path):
        """Count a folder's contents off the UI thread (it scans the path column).

        The worker hands results back through a queue: Tk calls from a non-Tk thread
        are not safe, and `after` from a worker thread is not reliable.
        """
        self._folder_job += 1
        job = self._folder_job

        def work():
            try:
                count, size = database.folder_summary(path)
                self._folder_results.put((job, path, count, size))
            except Exception:
                log.exception("folder count failed for %s", path)

        threading.Thread(target=work, name="FolderCount", daemon=True).start()

    def _poll_folder_counts(self):
        """Drain folder-count results on the Tk thread (polled for the app's life)."""
        try:
            while True:
                job, path, count, size = self._folder_results.get_nowait()
                if job != self._folder_job:
                    continue
                row = self.preview.row
                if not row or os.path.normcase(row.get("path", "")) != os.path.normcase(path):
                    continue
                self.preview.set_items(f"{_fmt_int(count)} items · {_fmt_size(size) or '0 B'}")
        except queue.Empty:
            pass
        self.root.after(120, self._poll_folder_counts)

    # ── row actions ────────────────────────────────────────────────────────────

    def _open_file(self, row=None):
        row = row or self.results.selected_row()
        if not row:
            return
        resolved = indexes.resolve_row_path(row)
        self._apply_access_result(row, resolved)
        self.results.refresh_row(row)
        if resolved["status"] == indexes.STATUS_AVAILABLE:
            self._remember_open(row)
            _os_open(resolved["path"])
            return
        self._show_unavailable(row, resolved)

    def _open_containing_row(self, row=None):
        row = row or self.results.selected_row()
        if not row:
            return
        resolved = indexes.resolve_row_path(row)
        self._apply_access_result(row, resolved)
        self.results.refresh_row(row)
        if resolved["status"] != indexes.STATUS_AVAILABLE:
            self._show_unavailable(row, resolved)
            return
        path = resolved["path"]
        if os.path.isfile(path):
            self._remember_open(row)
            if sys.platform == "win32":
                subprocess.Popen(["explorer", "/select,", path])
            else:
                _os_open(os.path.dirname(path))
        elif os.path.isdir(path):
            if sys.platform == "win32":
                subprocess.Popen(["explorer", path])
            else:
                _os_open(path)
        else:
            self._show_unavailable(
                row, {"status": indexes.STATUS_UNAVAILABLE,
                      "reason": "The resolved path is no longer available."})

    def _show_unavailable(self, row, resolution):
        """Keep the result visible and explain why it could not be opened."""
        index_name = row.get("index_name") or indexes.PRIMARY_NAME
        lines = [f"{index_name} has no locally accessible copy of this item.", "",
                 f"Indexed path:\n{row.get('path', '')}"]
        if resolution.get("mapped") and resolution.get("path"):
            lines.extend(["", f"Mapped path:\n{resolution['path']}"])
        reason = resolution.get("reason")
        if reason:
            lines.extend(["", reason])
        if row.get("index_external"):
            lines.extend(["", "Configure or update a path mapping in "
                             "Settings > Search Indexes, then try again."])
        themed_message(self.root, self.t, "File not available", "\n".join(lines))

    def _remember_open(self, row):
        """Opening a result is the signal that the query was worth remembering."""
        query = self.search.value.strip()
        if query and self._view in ("search", "recents"):
            store.push_history(query, self._last_total, exact=self._last_total_exact)

    def _copy(self, text, status: str | None = None):
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self._set_status(status or f"Copied to clipboard: {text}")
        log.debug("clipboard: %s", (status or text).splitlines()[0])

    def _toggle_favorite(self, path=None):
        path = path or (self.results.selected_row() or {}).get("path")
        if not path:
            return
        if store.is_favorite(path):
            store.remove_favorite(path)
            self._set_status(f"Removed from favorites: {path}")
        else:
            store.add_favorite(path)
            self._set_status(f"Added to favorites: {path}")
        self._refresh_status()
        if self._view == "favorites":
            self._refresh_favorites()
        else:
            self.preview.show(self.results.selected_row())

    def _show_context(self, row, x_root, y_root):
        path = row["path"]
        fav = store.is_favorite(path)
        self.ctx.show(x_root, y_root, [
            {"label": "Open", "icon": "external-link", "command": lambda: self._open_file(row)},
            {"label": "Open containing folder", "icon": "folder-open",
             "command": lambda: self._open_containing_row(row)},
            {"separator": True},
            {"label": "Show only "
                      f"{icons.family_label(row['name'], row.get('is_dir', False))} files "
                      f"(.{icons.type_label(row['name'], row.get('is_dir', False)).lower()})"
                      if icons.type_label(row['name'], row.get('is_dir', False)) != "File"
                      else "Show only this file type",
             "icon": "filter", "command": lambda: self._filter_by_type(row)},
            {"label": f"Show only {str(row.get('source') or 'local').title()} files",
             "icon": "filter", "command": lambda: self._filter_by_source(row)},
            {"label": "Clear type and source filters", "icon": "x",
             "command": self._clear_filters},
            {"separator": True},
            {"label": "Remove from favorites" if fav else "Add to favorites",
             "icon": "star-off" if fav else "star",
             "command": lambda: self._toggle_favorite(path)},
            {"separator": True},
            {"label": "Copy full path", "icon": "copy", "command": lambda: self._copy(path)},
            {"label": "Copy folder path", "icon": "folder",
             "command": lambda: self._copy(os.path.dirname(path))},
            {"label": "Copy file name", "command": lambda: self._copy(row["name"])},
        ])

    # ── indexing ───────────────────────────────────────────────────────────────

    def _toggle_indexing(self):
        if self._indexing:
            self._stop_indexing()
        else:
            self._start_indexing()

    def _index_one_location(self, path):
        """Settings → right-click a location → index just that one."""
        if self._indexing:
            self._set_status("Indexing is already running")
            return
        loc = next((item for item in database.get_locations(detect_source=False)
                    if item["path"] == path), None)
        if not loc:
            return
        self._start_indexing(only=[(loc["path"], loc.get("type", "local"))])

    def _show_menu(self, items, x, y):
        """Every right-click menu goes through the app's own ContextMenu, so the
        header menu, the row menu and the Settings menu all look identical."""
        try:
            if getattr(self, "_ctx", None) is None:
                self._ctx = ContextMenu(self.root, self.t)
            self._ctx.show(x, y, items)
        except Exception:
            log.exception("showing the context menu failed")

    def _header_menu(self, col, x, y):
        """Right-click a column header: the Type header filters by file type."""
        if col != "type":
            return
        items = [{"label": f"Show only {label.lower()}", "icon": icon,
                  "command": (lambda k=key: self._on_kind_from_sidebar(k))}
                 for key, label, icon in FILE_TYPES if key != "all"]
        items.append({"separator": True})
        items.append({"label": "Show all types", "icon": "adjustments",
                      "command": lambda: self._on_kind_from_sidebar("all")})
        self._show_menu(items, x, y)

    def _start_indexing(self, only=None):
        """A pass over every location — or over `only`, a list of (path, type)."""
        if self._indexing:
            self._set_status("Indexing is already running")
            return
        if self._removing_location:
            self._set_status("Finish removing the location before indexing again")
            return
        locs = list(only) if only else [
            (loc["path"], loc.get("type", "local"))
            for loc in database.get_locations(detect_source=False) if loc.get("enabled", 1)]
        if not locs:
            if themed_message(self.root, self.t, "No locations",
                              "No index locations are configured yet.\n\n"
                              "Add a folder to index?",
                              buttons=("Add folder…", "Cancel")) == "Add folder…":
                self._show_view("settings")
                self._pick_folder()
            return
        if not self._indexer.start(locs):
            self._set_status("Indexing is already running")
            return
        self._indexing = True
        self.btn_index.set_label(text="" if self._header_compact else "Stop",
                                 icon="player-stop", variant="secondary")
        self.progress.pack(side=tk.RIGHT, padx=(0, self.t.px(10)))
        self.progress.start()
        self._set_status(f"Indexing {len(locs)} location{'s' if len(locs) != 1 else ''}…")
        log.info("index run requested for %d location(s)", len(locs))

    def _stop_indexing(self):
        log.info("index run stopped by the user")
        self._indexer.request_stop()
        self._set_status("Stopping indexing…")

    def _end_indexing(self, message):
        log.info("%s", message)
        self._indexing = False
        self.btn_index.set_label(text="" if self._header_compact else "Update index",
                                 icon="refresh", variant="primary")
        self.progress.stop()
        self.progress.pack_forget()
        self._total = database.get_total_count(allow_scan=False)
        self.count_lbl_refresh()
        self._counts_key = None  # contents can change without a row-count change
        self.locations.refresh()
        if self._view == "search" and self.search.value.strip():
            self._do_search()
        elif self._view == "recents":
            self._do_search()
        else:
            self._update_empty_hint()
            self._refresh_sidebar_counts()
        if self._view == "activity":
            self._refresh_activity()
        self._set_status(message)

    def _on_index_progress(self, message, count):
        self._index_progress.put((message, count))

    def _poll_index_progress(self):
        latest = None
        try:
            while True:
                latest = self._index_progress.get_nowait()
        except queue.Empty:
            pass
        try:
            if latest is not None:
                message, count = latest
                if count == -1:
                    self._end_indexing(message)
                elif not self._indexer.stop_requested:
                    self._set_status(message)
        finally:
            if not self._closing:
                self.root.after(100, self._poll_index_progress)

    # ── status ─────────────────────────────────────────────────────────────────

    def _set_status(self, text):
        self.status_lbl.configure(text=text)

    def _refresh_status(self):
        self._set_status(f"{_fmt_int(self._total)} items indexed · Ready")
        self.count_lbl_refresh()
        self._update_meta_right()

    def count_lbl_refresh(self):
        n = len(database.get_locations(detect_source=False))
        self.count_lbl_status.configure(
            text=f"{n} location{'s' if n != 1 else ''} · {_fmt_int(self._total)} items")
        self.sidebar.set_footer(f"{_fmt_int(self._total)} items indexed\n"
                                f"{n} location{'s' if n != 1 else ''}")

    def _open_index_folder(self):
        try:
            _os_open(database.APP_DATA)
            self._set_status(f"Opened {database.APP_DATA} in Explorer.")
        except Exception:
            log.exception("could not open the index folder")

    def _on_tk_exception(self, exc_type, exc_value, exc_tb):
        """Log exceptions raised inside Tk callbacks, then tell the user once."""
        log.error("unhandled exception in a Tk callback",
                  exc_info=(exc_type, exc_value, exc_tb))
        if self._error_dialog_open:
            return
        self._error_dialog_open = True
        try:
            themed_message(
                self.root, self.t, "Something went wrong",
                f"{exc_type.__name__}: {exc_value}\n\n"
                f"Whereisit is still running. Details were written to:\n{applog.LOG_PATH}",
                buttons=("OK",),
            )
        except Exception:
            log.exception("could not show the error dialog")
        finally:
            self._error_dialog_open = False

    def _prompt_rebuild(self):
        if database.locations_restored():
            reason = ("Whereisit's index database was missing, so it was recreated "
                      "and your index locations were restored from the saved list.")
        else:
            reason = ("Whereisit's search index format was improved, so the old "
                      "index was reset. Your index locations are unchanged.")
        log.warning("prompting for a rebuild (restored=%s, required=%s)",
                    database.locations_restored(), database.rebuild_required())
        if themed_message(
            self.root, self.t, "Rebuild the index",
            f"{reason}\n\n"
            "Search returns nothing until the index is rebuilt. This rescans your "
            "configured locations — no backup is needed.",
            buttons=("Index now", "Later"),
        ) == "Index now":
            self._start_indexing()

    # ── sensitive-data and integrity support ──────────────────────────────────

    def _show_sensitive_notice(self):
        """Tell the user that names and paths can be sensitive."""
        choice = themed_message(
            self.root, self.t, "Before you index",
            "Whereisit stores file names, folder paths, sizes and dates on this "
            "device only. Names and paths can contain sensitive information, so:\n\n"
            "  •  Only index locations you are authorised to search.\n"
            "  •  The index is readable by anything running as you.\n"
            "  •  Use Settings → “Delete index & app data” to remove it.\n\n"
            "Searching never reads file contents.",
            buttons=("I understand", "Open the guide"),
        )
        theming.set_pref("sensitive_notice_ack", True)
        log.info("sensitive-data notice acknowledged (choice=%s)", choice)
        if choice == "Open the guide":
            self._show_view("settings")

    def _start_integrity_check(self):
        def work():
            try:
                ok, message = database.check_integrity()
                self._integrity_results.put((ok, message))
            except Exception:
                log.exception("integrity check failed to run")

        self._integrity_thread = threading.Thread(
            target=work, name="IntegrityCheck", daemon=True)
        self._integrity_thread.start()

    def _poll_integrity(self):
        try:
            while True:
                ok, message = self._integrity_results.get_nowait()
                self._on_integrity_result(ok, message)
        except queue.Empty:
            pass
        self.root.after(300, self._poll_integrity)

    def _on_integrity_result(self, ok, message):
        """A damaged index disables search rather than showing bad results."""
        if ok:
            log.info("index integrity check passed")
            return
        if self._index_broken:
            return
        self._index_broken = True
        log.error("index integrity check FAILED: %s", message)
        self.results.set_rows([])
        self.results.set_empty_text(
            "The search index appears to be damaged, so results are disabled.\n\n"
            "Use “Rebuild index” to rescan your authorised locations."
        )
        self._set_status(f"Index damaged — {message}")
        if themed_message(
            self.root, self.t, "The index is damaged",
            "Whereisit could not read its search index, so it will not show any "
            "results from it.\n\n"
            f"Reported problem: {message}\n\n"
            "Rebuild the index to rescan your configured locations?",
            buttons=("Rebuild index", "Later"),
        ) == "Rebuild index":
            self._rebuild_index()

    def _rebuild_index(self):
        if database.rebuild_index():
            self._index_broken = False
            self._start_indexing()
        else:
            log.error("rebuild_index failed: %s", database.get_last_error())
            themed_message(
                self.root, self.t, "Rebuild failed",
                "The index could not be rebuilt automatically.\n\n"
                f"Details were written to:\n{applog.LOG_PATH}",
            )

    def _verify_index(self):
        """Settings → Verify index: an on-demand integrity check."""
        ok, message = database.check_integrity()
        log.info("manual integrity check: ok=%s (%s)", ok, message)
        if ok:
            themed_message(self.root, self.t, "Index check",
                           f"The search index passed its integrity check.\n\n"
                           f"Items indexed: {_fmt_int(database.get_total_count())}")
        else:
            self._on_integrity_result(False, message)

    def _erase_app_data(self):
        """Remove the index, preferences and logs from this device."""
        if themed_message(
            self.root, self.t, "Delete index & app data",
            "This deletes Whereisit's local data on this device:\n\n"
            f"  •  the search index and its configuration ({database.APP_DATA})\n"
            "  •  your theme, favorites and search history\n"
            "  •  the diagnostic logs\n\n"
            "Indexed source files and folders are not touched. This cannot be undone.",
            buttons=("Delete everything", "Cancel"),
        ) != "Delete everything":
            return

        # Cancel readers before deleting the SQLite files. The search worker is
        # persistent, so wait for its current query rather than joining its thread.
        self._search_generation += 1
        self._counts_generation += 1
        self._total_cancel.set()
        self._source_cancel.set()
        self._source_thread.join(timeout=5)
        self._total_thread.join(timeout=5)
        self._search_idle.wait(timeout=5)
        if self._integrity_thread is not None and self._integrity_thread.is_alive():
            self._integrity_thread.join(timeout=5)
        if self._counts_thread is not None and self._counts_thread.is_alive():
            self._counts_thread.join(timeout=5)

        removed, failed = [], []
        applog.close_logging()          # release the log file before deleting it
        for path in (database.DB_PATH, database.DB_PATH + "-wal", database.DB_PATH + "-shm",
                     database.LOCATIONS_MIRROR, theming.PREFS_PATH):
            try:
                if not os.path.exists(path):
                    continue
                for attempt in range(5):
                    try:
                        os.remove(path)
                        break
                    except PermissionError:
                        if attempt == 4:
                            raise
                        time.sleep(0.2)      # a reader is letting go of the file
                removed.append(path)
            except OSError as exc:
                failed.append(f"{path} ({exc})")
        try:
            if os.path.isdir(applog.LOG_DIR):
                for name in os.listdir(applog.LOG_DIR):
                    os.remove(os.path.join(applog.LOG_DIR, name))
                removed.append(applog.LOG_DIR + r"\*")
        except OSError as exc:
            failed.append(f"{applog.LOG_DIR} ({exc})")

        applog.setup_logging()          # start a fresh log after the wipe
        if failed:
            log.warning("app data erase could not remove: %s", "; ".join(failed))
        log.warning("app data erased by user: %d path(s) removed, %d failed",
                    len(removed), len(failed))
        # Reset the UI without touching the database again: opening a connection
        # would immediately recreate an empty index.db, which defeats the action.
        self._total = 0
        self._index_broken = False
        self.results.set_rows([])
        self._update_empty_hint()
        self.count_lbl_status.configure(text="no index")
        self.sidebar.set_footer("no index")
        if self._view == "settings":
            self.locations.clear_after_wipe()
        themed_message(
            self.root, self.t, "App data deleted",
            "The index, preferences, favorites, history and logs were removed.\n\n"
            "To finish uninstalling, delete Whereisit.exe (and any copy of the "
            "Whereisit folder)."
            + ("\n\nSome items could not be removed:\n" + "\n".join(failed) if failed else ""),
        )

    # ── locations + dialogs ────────────────────────────────────────────────────

    def _pick_folder(self):
        path = filedialog.askdirectory(title="Select drive or folder to index",
                                       parent=self.root)
        if path:
            norm = os.path.normpath(path)
            database.add_location(norm)
            self._after_locations_changed()
            self._set_status(f"Added {norm} — press “Index now” to make it searchable.")

    def _add_network_path(self):
        path = themed_prompt(self.root, self.t, "Add network path",
                             "Enter a UNC path or mapped drive\n"
                             "(e.g.  \\\\server\\share   or   Z:\\ )")
        if path and path.strip():
            database.add_location(path.strip(), "network")
            self._after_locations_changed()
            self._set_status(f"Added {path.strip()} — press “Index now” to index it.")

    def _remove_location(self, path):
        if self._removing_location:
            self._set_status("A location is already being removed")
            return
        if themed_message(self.root, self.t, "Remove location",
                          f"Remove and delete all indexed data for:\n{path}",
                          buttons=("Yes", "No")) == "Yes":
            self._removing_location = path
            self.locations.btn_remove.set_disabled(True)
            self._set_status(f"Removing indexed data for {path}…")
            self._indexer.request_stop()
            threading.Thread(target=self._remove_location_worker, args=(path,),
                             name="RemoveLocation", daemon=True).start()

    def _remove_location_worker(self, path):
        try:
            self._indexer.wait_stopped()
            database.remove_location(path)
            self._removal_queue.put((path, None))
        except Exception as exc:
            log.exception("removing location failed: %s", path)
            self._removal_queue.put((path, str(exc)))

    def _poll_removal(self):
        try:
            path, error = self._removal_queue.get_nowait()
        except queue.Empty:
            pass
        else:
            self._removing_location = None
            self._total = database.get_total_count(allow_scan=False)
            self._counts_key = None
            self._after_locations_changed()
            self._refresh_sidebar_counts()
            if self._view in ("search", "recents"):
                self._do_search()
            if self._view == "activity":
                self._refresh_activity()
            if error:
                self._set_status(f"Could not finish removing {path}: {error}")
            else:
                self._set_status(f"Removed {path}.")
        if not self._closing:
            self.root.after(100, self._poll_removal)

    def _after_locations_changed(self):
        self.count_lbl_refresh()
        if self._view == "settings":
            self.locations.refresh()

    # ── additional search indexes ──────────────────────────────────────────────

    def _add_search_index(self):
        if self._closing:
            return
        AddSearchIndexDialog(self.root, self.t, on_added=self._after_index_added)

    def _after_index_added(self, entry):
        log.info("search index added: %s", entry.get("name"))
        self._after_index_registry_changed()
        self._set_status(
            f"Added search index “{entry.get('name')}” — it is searchable now.")

    def _after_index_registry_changed(self):
        self._refresh_index_filters()
        if self._view == "settings":
            self.locations.refresh()
        self._counts_key = None
        self._refresh_sidebar_counts(self.search.value.strip(),
                                     None if self._source == "All"
                                     else self._source.lower())
        if self._view in ("search", "recents"):
            self._do_search()

    def _probe_search_indexes(self):
        """Refresh stored external-index statuses without blocking the window."""
        if self._index_probing or not indexes.has_external_indexes():
            return
        self._index_probing = True

        def work():
            error = None
            try:
                indexes.list_indexes(refresh=True)
            except Exception as exc:
                log.exception("external index status check failed")
                error = f"{type(exc).__name__}: {exc}"
            self._index_probe_results.put(error)

        threading.Thread(target=work, name="IndexProbe", daemon=True).start()

    def _poll_index_probe(self):
        try:
            error = self._index_probe_results.get_nowait()
        except queue.Empty:
            pass
        else:
            self._index_probing = False
            if not self._closing:
                if error:
                    self._set_status(f"Could not check search indexes: {error}")
                if self._view == "settings":
                    self.locations.refresh()
        finally:
            if not self._closing:
                self.root.after(400, self._poll_index_probe)

    def _refresh_search_index(self, index_id):
        entry = indexes.get_index(index_id)
        if not entry or entry.get("primary"):
            return
        if index_id in self._index_refreshing:
            self._set_status(f"“{entry.get('name')}” is already being checked.")
            return
        self._index_refreshing.add(index_id)
        self._set_status(f"Checking “{entry.get('name')}”…")

        def work():
            try:
                result = indexes.refresh_index(index_id)
                self._index_refresh_results.put((index_id, result, None))
            except Exception as exc:
                log.exception("search-index refresh failed")
                self._index_refresh_results.put(
                    (index_id, None, f"{type(exc).__name__}: {exc}"))

        threading.Thread(target=work, name="IndexRefresh", daemon=True).start()

    def _poll_index_refresh(self):
        try:
            while True:
                index_id, entry, error = self._index_refresh_results.get_nowait()
                self._index_refreshing.discard(index_id)
                if self._closing:
                    continue
                if error or not entry:
                    self._set_status(error or "That search index is no longer registered.")
                    self._after_index_registry_changed()
                    continue
                self._after_index_registry_changed()
                status = indexes.STATUS_LABELS.get(entry.get("status"),
                                                   entry.get("status") or "Not checked")
                if entry.get("status") == indexes.STATUS_AVAILABLE:
                    self._set_status(
                        f"Refreshed “{entry.get('name')}” — "
                        f"{entry.get('count', 0):,} records.")
                else:
                    detail = f": {entry.get('error')}" if entry.get("error") else ""
                    self._set_status(f"“{entry.get('name')}” — {status}{detail}")
        except queue.Empty:
            pass
        finally:
            if not self._closing:
                self.root.after(200, self._poll_index_refresh)

    def _toggle_search_index(self, index_id):
        entry = indexes.get_index(index_id)
        if not entry or entry.get("primary"):
            return
        new_enabled = not entry.get("enabled", True)
        indexes.set_enabled(index_id, new_enabled)
        if self._index_filter == index_id and not new_enabled:
            self._index_filter = "all"
        self._after_index_registry_changed()
        self._set_status(
            f"“{entry.get('name')}” is now "
            f"{'enabled' if new_enabled else 'disabled'} for searching.")

    def _remove_search_index(self, index_id):
        entry = indexes.get_index(index_id)
        if not entry or entry.get("primary"):
            return
        answer = themed_message(
            self.root, self.t, "Remove search index",
            f"Remove “{entry.get('name')}” from Whereisit?\n\n"
            f"{entry.get('path')}\n\n"
            "The database file and its index are not changed or deleted.",
            buttons=("Remove", "Cancel"))
        if answer != "Remove":
            return
        if not indexes.remove_index(index_id):
            self._set_status("That search index is no longer registered.")
            return
        if self._index_filter == index_id:
            self._index_filter = "all"
        self._after_index_registry_changed()
        self._set_status(f"Removed “{entry.get('name')}” — the database file was left untouched.")

    def _map_search_index_paths(self, index_id):
        entry = indexes.get_index(index_id)
        if not entry or entry.get("primary"):
            return
        PathMappingsDialog(self.root, self.t, entry,
                           on_saved=self._after_path_mappings_saved)

    def _after_path_mappings_saved(self, index_id):
        self._after_index_registry_changed()
        self._set_status("Path mappings saved. Relevance does not change; "
                         "opening a result now uses the mapped folder.")

    def _open_guided_setup(self):
        if self._closing:
            return
        if self._indexing:
            self._set_status("Indexing is in progress; open guided setup when it finishes")
            return
        GuidedSetupDialog(self.root, self.t, on_start=self._finish_guided_setup)

    def _finish_guided_setup(self, selected):
        configured = {os.path.normcase(os.path.normpath(loc["path"]))
                      for loc in database.get_locations(detect_source=False)}
        new_locations = []
        for row in selected:
            path = os.path.normpath(row["path"])
            if os.path.normcase(path) not in configured:
                database.add_location(path, row["type"])
                new_locations.append((path, row["type"]))
        self._after_locations_changed()
        self._show_view("search")
        if new_locations:
            self._start_indexing(only=new_locations)
        else:
            self._set_status("Those locations are already indexed")

    def _open_onedrive(self):
        OneDriveDetectDialog(self.root, self.t, on_added=self._after_onedrive_add)

    def _after_onedrive_add(self, build_now):
        self._after_locations_changed()
        if build_now:
            self._start_indexing()

    def _about(self):
        choice = themed_message(
            self.root, self.t, "About Whereisit",
            f"Whereisit {__version__} — fast file search\n\n"
            "Indexes local drives, network shares, and OneDrive-synced SharePoint "
            "libraries into a local SQLite database for instant filename search.\n\n"
            "Keys:  Ctrl+F search · Ctrl+1-5 views · Ctrl+P preview · "
            "Ctrl+T appearance · F5 index now\n"
            "       Ctrl+wheel or Ctrl+± zoom the window · Ctrl+0 resets to 100 %\n\n"
            f"Diagnostics log:\n{applog.LOG_PATH}",
            buttons=("Copy diagnostics", "Open log folder", "Close"),
        )
        if choice == "Copy diagnostics":
            self._copy(applog.diagnostics({
                "Index database": database.DB_PATH,
                "Indexed items": _fmt_int(database.get_total_count()),
                "Locations": str(len(database.get_locations(detect_source=False))),
                "External search indexes": str(len(indexes.load_indexes())),
                "Search-index registry": indexes.registry_path(),
                "FTS5 trigram": str(database.using_fts5()),
                "Theme": f"{theming.get_theme_pref()} at {self.scale:.2f}x "
                         f"(DPI {self.dpi:.2f} × zoom {self.zoom:.2f})",
                "Favorites": str(len(store.load_favorites())),
                "Last error": database.get_last_error() or "none",
            }), status="Diagnostics copied to clipboard.")
        elif choice == "Open log folder":
            self._open_log_folder()

    def _open_log_folder(self):
        try:
            os.makedirs(applog.LOG_DIR, exist_ok=True)
            _os_open(applog.LOG_DIR)
            self._set_status(f"Opened {applog.LOG_DIR} in Explorer.")
        except Exception:
            log.exception("could not open the log folder")
            themed_message(self.root, self.t, "Could not open the log folder",
                           f"The log folder could not be opened:\n{applog.LOG_DIR}")

    # ── theme switching ────────────────────────────────────────────────────────

    def _toggle_theme(self):
        self._on_theme_change("dark" if self.t.mode == "light" else "light")

    def _on_theme_change(self, mode=None):
        """Switch appearance in place while preserving the current view and selection."""
        mode = mode if mode in theming.THEME_MODES else self.t.mode
        theming.set_pref("theme", mode)
        self.t = theming.build_theme(pref=mode, scale=self.scale)
        theming.apply_named_fonts(self.t)
        t = self.t
        _style_ttk(self.style, t)
        self.root.configure(bg=t.surface_base)
        if self._window_frame:
            self._window_frame.refresh_resize_border()
        _apply_titlebar_theme(self.root, t.mode == "dark",
                              t.surface_base, t.text_primary)

        # every registered rule re-applies itself; no hand-maintained widget list
        for apply in self._theme_jobs:
            try:
                apply(t)
            except Exception:
                log.exception("a theme rule failed")

        if getattr(self, "_caption_host", None) is not None:
            self._caption_host.configure(bg=t.surface_base)
            self._caption_row.configure(bg=t.surface_base)
            for button in (self.btn_minimize, self.btn_maximize, self.btn_close):
                button.set_theme(t)

        self.sidebar.set_theme(t)
        self.preview.set_theme(t)
        self.btn_sidebar.set_theme(t)
        self.btn_preview.set_theme(t)
        self.btn_theme.set_theme(t)
        self.btn_theme.set_label(icon="sun" if t.mode == "dark" else "moon")
        if self.btn_theme._tip:
            self.btn_theme._tip.text = ("Switch to light appearance" if t.mode == "dark"
                                        else "Switch to dark appearance")
        self.btn_about.set_theme(t)
        self.btn_add.set_theme(t)
        self.btn_index.set_theme(t)
        self.btn_more.set_theme(t)
        self.btn_clear_hist.set_theme(t)
        self.search.set_theme(t)
        self.results.set_theme(t)
        self.results_card.set_theme(t)
        self.history_card.set_theme(t)
        self.activity_card.set_theme(t)
        self.history_list.set_theme(t)
        self.activity_list.set_theme(t)
        self.btn_refresh_now.set_theme(t)
        self.btn_activity_clear.set_theme(t)
        self.settings_card.set_theme(t)
        self.locations.set_theme(t)
        self.ctx.set_theme(t)
        self.progress.set_theme(t)
        if self._indexing:
            self.btn_index.set_label(text="" if self._header_compact else "Stop",
                                     icon="player-stop", variant="secondary")

    # ── close ──────────────────────────────────────────────────────────────────

    def _on_close(self):
        if self._indexer.is_indexing:
            if themed_message(self.root, self.t, "Quit",
                              "Indexing is still running.\nQuit anyway?",
                              buttons=("Quit", "Cancel")) != "Quit":
                return
            self._indexer.request_stop()
        self._closing = True
        self._search_generation += 1
        self._search_requests.put(None)
        log.info("shutting down")
        if self._window_frame:
            self._window_frame.close()
        self.root.destroy()


# ── Entry point ─────────────────────────────────────────────────────────────────

def main():
    applog.setup_logging()
    applog.install_excepthooks()
    log.info("Whereisit %s — log file: %s", __version__, applog.LOG_PATH)
    _enable_dpi_awareness()
    _set_taskbar_identity()    # before any window exists, or the taskbar keeps python.exe
    icons.load_font()          # register Tabler font before the Tk root is created
    root = tk.Tk()
    WhereIsItApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
