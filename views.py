"""
Full-window views for Whereisit: the Settings panel (index locations + index
health). Kept out of main.py so the shell stays about layout and wiring.

The Search / Recents / Favorites views reuse ResultsList (they are all file rows);
History reuses fluent.SimpleList. Only Settings needs a bespoke panel, because it
manages state rather than displaying rows.
"""
from __future__ import annotations

import os
import tkinter as tk
from tkinter import ttk

import applog
import database
import icons
import indexes
import store
from version import __version__
from widgets import CanvasButton, SlimScrollbar


def _fmt_int(n) -> str:
    return f"{n:,}"


def _fmt_when(ts) -> str:
    if not ts:
        return "Never"
    from datetime import datetime
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d  %H:%M")
    except Exception:
        return "Never"


class LocationsPanel:
    """Index locations manager + index health, embedded in the Settings view."""

    def __init__(self, parent, theme, *, on_add_folder, on_add_network,
                 on_detect_onedrive, on_remove, on_setup=None, on_verify_index=None,
                 on_erase_data=None, on_add_index=None, on_refresh_index=None,
                 on_toggle_index=None, on_remove_index=None, on_map_paths=None):
        self.theme = theme
        self.on_add_folder = on_add_folder
        self.on_add_network = on_add_network
        self.on_detect_onedrive = on_detect_onedrive
        self.on_remove = on_remove
        self.on_setup = on_setup
        self.on_verify_index = on_verify_index
        self.on_erase_data = on_erase_data
        self.on_add_index = on_add_index
        self.on_refresh_index = on_refresh_index
        self.on_toggle_index = on_toggle_index
        self.on_remove_index = on_remove_index
        self.on_map_paths = on_map_paths

        self.frame = tk.Frame(parent, bg=theme.surface_raised)
        self.scroll_canvas = tk.Canvas(self.frame, bg=theme.surface_raised,
                                       highlightthickness=0, bd=0)
        self.vsb_page = SlimScrollbar(self.frame, theme,
                                      command=self.scroll_canvas.yview)
        self.scroll_canvas.configure(yscrollcommand=self.vsb_page.set)
        self.scroll_canvas.pack(fill=tk.BOTH, expand=True)
        self.inner = tk.Frame(self.scroll_canvas, bg=theme.surface_raised)
        self._inner_window = self.scroll_canvas.create_window(
            (0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", self._sync_scroll_region)
        self.scroll_canvas.bind("<Configure>", self._resize_scroll_content)

        head = tk.Frame(self.inner, bg=theme.surface_raised)
        self.head = head
        head.pack(fill=tk.X, padx=theme.px(16), pady=(theme.px(14), theme.px(2)))
        self.title_lbl = tk.Label(head, text="Index locations", bg=theme.surface_raised,
                                  fg=theme.text_primary, font=theme.ui(15, medium=True),
                                  anchor="w")
        self.title_lbl.pack(side=tk.LEFT)
        self.sub_lbl = tk.Label(
            self.inner,
            text="Folders, drives and network shares that Whereisit keeps searchable.",
            bg=theme.surface_raised, fg=theme.text_secondary,
                                font=theme.ui(12), anchor="w", justify=tk.LEFT)
        self.sub_lbl.pack(fill=tk.X, padx=theme.px(16), pady=(0, theme.px(10)))

        bar = tk.Frame(self.inner, bg=theme.surface_raised)
        self.bar = bar
        bar.pack(fill=tk.X, padx=theme.px(16), pady=(0, theme.px(10)))
        self.btn_add = CanvasButton(bar, theme, text="Add folder…", icon="plus",
                                    surface="raised", command=self.on_add_folder)
        self.btn_net = CanvasButton(bar, theme, text="Add network path…", icon="world",
                                    surface="raised", command=self.on_add_network)
        self.btn_cloud = CanvasButton(bar, theme, text="Detect OneDrive…", icon="cloud",
                                      surface="raised", command=self.on_detect_onedrive)
        self.btn_remove = CanvasButton(bar, theme, text="Remove", icon="trash",
                                       surface="raised", command=self._remove_selected)
        self.btn_remove.set_disabled(True)
        self.btn_add.canvas.pack(side=tk.LEFT)
        self.btn_net.canvas.pack(side=tk.LEFT, padx=(theme.px(6), 0))
        self.btn_cloud.canvas.pack(side=tk.LEFT, padx=(theme.px(6), 0))
        self.btn_remove.canvas.pack(side=tk.RIGHT)

        self.btn_setup = CanvasButton(self.inner, theme, text="Guided setup & quick guide",
                                      icon="folder-search", surface="raised",
                                      command=lambda: self.on_setup and self.on_setup())
        self.btn_setup.canvas.pack(anchor="w", padx=theme.px(16),
                                   pady=(0, theme.px(10)))

        wrap = tk.Frame(self.inner, bg=theme.surface_raised, height=theme.px(250))
        wrap.pack(fill=tk.X, padx=theme.px(16))
        wrap.pack_propagate(False)
        self._list_wrap = wrap
        cols = ("path", "type", "files", "indexed")
        self.tree = ttk.Treeview(wrap, columns=cols, show="headings", selectmode="browse",
                                 style="WII.Treeview", height=6)
        for cid, title, width, anchor in (
            ("path", "Path", theme.px(320), tk.W),
            ("type", "Type", theme.px(84), tk.W),
            ("files", "Files", theme.px(80), tk.E),
            ("indexed", "Last indexed", theme.px(150), tk.W),
        ):
            self.tree.heading(cid, text=title)
            self.tree.column(cid, width=width, anchor=anchor, minwidth=theme.px(50))
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.vsb = SlimScrollbar(wrap, theme, command=self.tree.yview)
        self.tree.configure(yscrollcommand=self.vsb.set)
        self.vsb.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        self.empty = tk.Frame(wrap, bg=theme.surface_muted)
        self.empty_icon = tk.Label(self.empty, text=icons.glyph("folder"),
                                   bg=theme.surface_muted, fg=theme.text_secondary,
                                   font=theme.icon(27))
        self.empty_icon.pack(pady=(theme.px(50), theme.px(8)))
        self.empty_lbl = tk.Label(
            self.empty, text="No folders added yet\nAdd a folder to make its files searchable.",
            bg=theme.surface_muted, fg=theme.text_secondary, font=theme.ui(12),
            justify=tk.CENTER)
        self.empty_lbl.pack()

        self.info = tk.Frame(self.inner, bg=theme.surface_raised)
        self.info.pack(fill=tk.X, padx=theme.px(16), pady=(theme.px(14), theme.px(16)))
        self.sep = tk.Frame(self.info, bg=theme.border, height=1)
        self.sep.pack(fill=tk.X, pady=(0, theme.px(10)))
        self.info_lbl = tk.Label(self.info, text="", bg=theme.surface_raised,
                                 fg=theme.text_secondary, font=theme.ui(11), anchor="w",
                                 justify=tk.LEFT)
        self.info_lbl.pack(fill=tk.X)

        links = tk.Frame(self.info, bg=theme.surface_raised)
        self.links = links
        links.pack(fill=tk.X, pady=(theme.px(8), 0))
        self.btn_verify = CanvasButton(links, theme, text="Verify index",
                                       icon="shield-check", surface="raised",
                                       command=lambda: (
                                           self.on_verify_index and self.on_verify_index()))
        self.btn_verify.canvas.pack(side=tk.LEFT, padx=(0, theme.px(6)))
        self.btn_erase = CanvasButton(links, theme, text="Delete index & app data",
                                      icon="trash", surface="raised",
                                      command=lambda: self.on_erase_data and self.on_erase_data())
        self.btn_erase.canvas.pack(side=tk.LEFT, padx=(0, theme.px(6)))
        self.btn_index_folder = CanvasButton(links, theme, text="Index folder",
                                             icon="folder-open", surface="raised",
                                             command=lambda: self._open(database.APP_DATA))
        self.btn_log_folder = CanvasButton(links, theme, text="Log folder", icon="notes",
                                           surface="raised",
                                           command=lambda: self._open(applog.LOG_DIR))
        self.btn_caps = CanvasButton(links, theme, text="Copy diagnostics", icon="copy",
                                     surface="raised", command=self._copy_diagnostics)
        self.btn_index_folder.canvas.pack(side=tk.LEFT)
        self.btn_log_folder.canvas.pack(side=tk.LEFT, padx=(theme.px(6), 0))
        self.btn_caps.canvas.pack(side=tk.LEFT, padx=(theme.px(6), 0))
        self._copied_lbl = tk.Label(links, text="", bg=theme.surface_raised,
                                    fg=theme.text_muted, font=theme.ui(11))
        self._copied_lbl.pack(side=tk.LEFT, padx=(theme.px(10), 0))

        self._build_indexes_section(theme)

        self.security_lbl = tk.Label(
            self.info,
            text=("Only index locations you are authorised to search — file names and "
                  "paths can contain sensitive information. Whereisit stores metadata "
                  "on this device only and makes no network connections."),
            bg=theme.surface_raised, fg=theme.text_muted, font=theme.ui(11),
            anchor="w", justify=tk.LEFT, wraplength=theme.px(540))
        self.security_lbl.pack(fill=tk.X, pady=(theme.px(8), 0))

        for widget in (self.frame, self.scroll_canvas, self.inner, self.head,
                       self.sub_lbl, self.bar, self._list_wrap, self.empty,
                       self.empty_icon, self.empty_lbl, self.info, self.info_lbl,
                       self.sep, self.links, self.security_lbl, self._indexes_head,
                       self._indexes_bar, self.index_sub_lbl, self.index_note_lbl):
            widget.bind("<MouseWheel>", self._on_page_wheel, add="+")

        self.refresh()

    def _resize_scroll_content(self, event=None):
        width = event.width if event else self.scroll_canvas.winfo_width()
        self.scroll_canvas.itemconfigure(self._inner_window, width=width)
        self._sync_scroll_region()

    def _sync_scroll_region(self, _event=None):
        height = max(self.inner.winfo_reqheight(), self.scroll_canvas.winfo_height())
        width = max(self.inner.winfo_reqwidth(), self.scroll_canvas.winfo_width())
        self.scroll_canvas.configure(scrollregion=(0, 0, width, height))
        if self.scroll_canvas.winfo_height() <= 1:
            return
        if self.inner.winfo_reqheight() > self.scroll_canvas.winfo_height() + 1:
            if not self.vsb_page.winfo_manager():
                self.vsb_page.pack(side=tk.RIGHT, fill=tk.Y,
                                   before=self.scroll_canvas)
        elif self.vsb_page.winfo_manager():
            self.scroll_canvas.yview_moveto(0)
            self.vsb_page.pack_forget()

    def _on_page_wheel(self, event):
        if event.state & 0x0004:
            return
        if self.vsb_page.winfo_manager():
            self.scroll_canvas.yview_scroll(int(-event.delta / 120), "units")
            return "break"

    # ── data ──────────────────────────────────────────────────────────────────

    def refresh(self):
        # Read the selected path while the row still exists: deleting the rows
        # invalidates the id, and looking the old id up afterwards raises a
        # TclError ("Item ... not found") that aborts the whole refresh.
        focused = self.tree.focus()
        focused_path = (self.tree.set(focused, "path")
                        if focused and self.tree.exists(focused) else None)
        self.tree.delete(*self.tree.get_children())
        locations = database.get_locations(detect_source=False)
        for loc in locations:
            item = self.tree.insert("", tk.END, values=(
                loc["path"],
                icons.source_label(loc["type"]),
                _fmt_int(loc.get("file_count") or 0),
                _fmt_when(loc.get("last_indexed")),
            ))
            if focused_path and self.tree.set(item, "path") == focused_path:
                self.tree.selection_set(item)
        self.btn_remove.set_disabled(not self.tree.selection())
        self._show_locations(bool(locations))
        self._refresh_info(len(locations))
        self._refresh_indexes()

    def _show_locations(self, populated):
        if populated:
            self.empty.pack_forget()
            if not self.tree.winfo_manager():
                self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
                self.vsb.pack(side=tk.RIGHT, fill=tk.Y)
        else:
            self.tree.pack_forget()
            self.vsb.pack_forget()
            self.empty.pack(fill=tk.BOTH, expand=True)

    def _refresh_info(self, locs=None):
        items = database.get_total_count(allow_scan=False)
        if locs is None:
            locs = len(database.get_locations(detect_source=False))
        prefs = "fts5 trigram" if database.using_fts5() else "LIKE fallback"
        external = [e for e in indexes.load_indexes() if e.get("enabled")]
        self.info_lbl.configure(text=(
            f"Whereisit {__version__} · {_fmt_int(items)} indexed items · "
            f"{locs} location{'s' if locs != 1 else ''} · "
            f"{len(external)} external index{'es' if len(external) != 1 else ''} · {prefs}\n"
            f"Index:  {database.DB_PATH}\n"
            f"Log:    {applog.LOG_PATH}"
        ))

    # ── additional search indexes ─────────────────────────────────────────────

    def _build_indexes_section(self, theme):
        t = theme
        self._indexes_sep = tk.Frame(self.inner, bg=t.border, height=1)
        self._indexes_sep.pack(fill=tk.X, padx=t.px(16), pady=(t.px(18), t.px(10)))

        head = tk.Frame(self.inner, bg=t.surface_raised)
        self._indexes_head = head
        head.pack(fill=tk.X, padx=t.px(16))
        self.index_title_lbl = tk.Label(
            head, text="Search indexes", bg=t.surface_raised, fg=t.text_primary,
            font=t.ui(15, medium=True), anchor="w")
        self.index_title_lbl.pack(side=tk.LEFT)

        self.index_sub_lbl = tk.Label(
            self.inner,
            text=("The primary index is always searchable. Add another Whereisit "
                  "index snapshot to search it without merging or re-indexing."),
            bg=t.surface_raised, fg=t.text_secondary, font=t.ui(12),
            anchor="w", justify=tk.LEFT)
        self.index_sub_lbl.pack(fill=tk.X, padx=t.px(16), pady=(0, t.px(8)))

        bar = tk.Frame(self.inner, bg=t.surface_raised)
        self._indexes_bar = bar
        bar.pack(fill=tk.X, padx=t.px(16), pady=(0, t.px(8)))
        self.btn_add_index = CanvasButton(bar, theme, text="Add existing index…",
                                          icon="database", surface="raised",
                                          command=lambda: self.on_add_index
                                          and self.on_add_index())
        self.btn_add_index.canvas.pack(side=tk.LEFT)
        self.btn_refresh_index = CanvasButton(bar, theme, text="Refresh",
                                              icon="refresh", surface="raised",
                                              command=self._refresh_selected_index)
        self.btn_toggle_index = CanvasButton(bar, theme, text="Disable",
                                             icon="check", surface="raised",
                                             command=self._toggle_selected_index)
        self.btn_map_index = CanvasButton(bar, theme, text="Map paths…",
                                          icon="world", surface="raised",
                                          command=self._map_selected_index)
        self.btn_remove_index = CanvasButton(bar, theme, text="Remove",
                                             icon="trash", surface="raised",
                                             command=self._remove_selected_index)
        for button in (self.btn_refresh_index, self.btn_toggle_index,
                       self.btn_map_index, self.btn_remove_index):
            button.canvas.pack(side=tk.LEFT, padx=(t.px(6), 0))

        wrap = tk.Frame(self.inner, bg=t.surface_raised, height=t.px(170))
        self._indexes_wrap = wrap
        wrap.pack(fill=tk.X, padx=t.px(16))
        wrap.pack_propagate(False)
        cols = ("name", "path", "files", "indexed", "status", "enabled")
        self.index_tree = ttk.Treeview(wrap, columns=cols, show="headings",
                                       selectmode="browse", style="WII.Treeview",
                                       height=5)
        for cid, title, width, anchor in (
            ("name", "Name", t.px(160), tk.W),
            ("path", "Database", t.px(300), tk.W),
            ("files", "Records", t.px(82), tk.E),
            ("indexed", "Last indexed", t.px(140), tk.W),
            ("status", "Status", t.px(140), tk.W),
            ("enabled", "Searching", t.px(80), tk.W),
        ):
            self.index_tree.heading(cid, text=title)
            self.index_tree.column(cid, width=width, anchor=anchor,
                                   minwidth=t.px(50))
        self.index_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.index_vsb = SlimScrollbar(wrap, theme, command=self.index_tree.yview)
        self.index_tree.configure(yscrollcommand=self.index_vsb.set)
        self.index_vsb.pack(side=tk.RIGHT, fill=tk.Y)
        self.index_tree.bind("<<TreeviewSelect>>", self._on_index_select)
        self.index_tree.tag_configure("primary", foreground=t.accent_text)
        self.index_tree.tag_configure("disabled", foreground=t.text_muted)

        self.index_note_lbl = tk.Label(
            self.inner,
            text=("External indexes are opened read-only. Removing one only forgets "
                  "the registration — the .db file is never deleted or modified."),
            bg=t.surface_raised, fg=t.text_muted, font=t.ui(11), anchor="w",
            justify=tk.LEFT, wraplength=t.px(640))
        self.index_note_lbl.pack(fill=tk.X, padx=t.px(16), pady=(t.px(6), 0))
        self._set_index_buttons(None)
        self._refresh_indexes()

    def _refresh_indexes(self):
        focused = self.selected_index()
        try:
            self.index_tree.delete(*self.index_tree.get_children())
        except tk.TclError:
            return
        entries = indexes.list_indexes(refresh=False)
        for entry in entries:
            primary = bool(entry.get("primary"))
            enabled = bool(entry.get("enabled"))
            status = ("Available" if primary else
                      indexes.STATUS_LABELS.get(entry.get("status"),
                                                entry.get("status") or "Not checked"))
            available = primary or entry.get("status") == indexes.STATUS_AVAILABLE
            tags = ("primary",) if primary else (() if enabled else ("disabled",))
            item = self.index_tree.insert("", tk.END, iid=entry["id"], values=(
                entry.get("name") or "Search index",
                entry.get("path") or "",
                _fmt_int(entry.get("count") or 0) if available else "—",
                _fmt_when(entry.get("last_indexed")) if available else "—",
                status,
                "Yes" if enabled else "No",
            ), tags=tags)
            if focused and focused == entry["id"]:
                self.index_tree.selection_set(item)
        if focused and self.index_tree.exists(focused):
            self.index_tree.selection_set(focused)
        self._set_index_buttons(self.selected_index())

    def selected_index(self):
        sel = self.index_tree.selection() if hasattr(self, "index_tree") else ()
        return str(sel[0]) if sel else None

    def _on_index_select(self, _event=None):
        self._set_index_buttons(self.selected_index())

    def _set_index_buttons(self, index_id):
        entry = indexes.get_index(index_id) if index_id else None
        external = bool(entry and not entry.get("primary"))
        self.btn_refresh_index.set_disabled(not external)
        self.btn_toggle_index.set_disabled(not external)
        self.btn_map_index.set_disabled(not external)
        self.btn_remove_index.set_disabled(not external)
        if external:
            self.btn_toggle_index.set_label(
                text="Disable" if entry.get("enabled") else "Enable")

    def _refresh_selected_index(self):
        index_id = self.selected_index()
        if index_id and self.on_refresh_index:
            self.on_refresh_index(index_id)

    def _toggle_selected_index(self):
        index_id = self.selected_index()
        if index_id and self.on_toggle_index:
            self.on_toggle_index(index_id)

    def _map_selected_index(self):
        index_id = self.selected_index()
        if index_id and self.on_map_paths:
            self.on_map_paths(index_id)

    def _remove_selected_index(self):
        index_id = self.selected_index()
        if index_id and self.on_remove_index:
            self.on_remove_index(index_id)

    def clear_after_wipe(self):
        """Reset the panel without querying the database it just deleted."""
        self.tree.delete(*self.tree.get_children())
        self.btn_remove.set_disabled(True)
        self._show_locations(False)
        self.info_lbl.configure(text="No index — press “Index now” to build one.")
        try:
            self.index_tree.delete(*self.index_tree.get_children())
        except tk.TclError:
            pass
        self._set_index_buttons(None)

    def _on_select(self, _e=None):
        self.btn_remove.set_disabled(not self.tree.selection())

    def selected_path(self):
        sel = self.tree.selection()
        if not sel:
            return None
        vals = self.tree.item(sel[0])["values"]
        return str(vals[0]) if vals else None

    def enable_row_menu(self, on_index_one, show_menu=None):
        """main wires this: right-click a location to index just that one, in the
        app's own menu styling (show_menu builds and displays it)."""
        self.on_index_one = on_index_one
        self.on_show_menu = show_menu
        self.tree.bind("<Button-3>", self._on_tree_right)

    def _on_tree_right(self, e):
        row = self.tree.identify_row(e.y)
        if not row:
            return
        self.tree.selection_set(row)
        self._on_select()
        path = str(self.tree.item(row)["values"][0])
        items = []
        if getattr(self, "on_index_one", None):
            items.append({"label": "Index this location only", "icon": "refresh",
                          "command": (lambda p=path: self.on_index_one(p))})
            items.append({"separator": True})
        items.append({"label": "Remove location", "icon": "trash",
                      "command": self._remove_selected})
        if getattr(self, "on_show_menu", None):
            self.on_show_menu(items, e.x_root, e.y_root)

    def _remove_selected(self):
        path = self.selected_path()
        if path:
            self.on_remove(path)

    def _open(self, path):
        try:
            os.makedirs(path, exist_ok=True)
            os.startfile(path)  # type: ignore[attr-defined]
        except Exception:
            applog.get_logger("views").exception("could not open %s", path)

    def _copy_diagnostics(self):
        text = applog.diagnostics({
            "Index database": database.DB_PATH,
            "Indexed items": _fmt_int(database.get_total_count()),
            "Locations": str(len(database.get_locations(detect_source=False))),
            "External search indexes": str(len(indexes.load_indexes())),
            "FTS5 trigram": str(database.using_fts5()),
            "Favorites": str(len(store.load_favorites())),
            "Searches in history": str(len(store.load_history())),
            "Last error": database.get_last_error() or "none",
        })
        try:
            self.frame.clipboard_clear()
            self.frame.clipboard_append(text)
            self._copied_lbl.configure(text="Copied to clipboard.")
        except tk.TclError:
            pass

    # ── theming ───────────────────────────────────────────────────────────────

    def set_theme(self, theme):
        self.theme = theme
        for widget in (self.frame, self.scroll_canvas, self.inner, self.head,
                       self.bar, self.links, self.info, self.info_lbl, self._copied_lbl,
                       self.security_lbl, self._indexes_head, self._indexes_bar,
                       self.index_title_lbl, self.index_sub_lbl,
                       self.index_note_lbl):
            try:
                widget.configure(bg=theme.surface_raised)
            except tk.TclError:
                pass
        self.sep.configure(bg=theme.border)
        self._indexes_sep.configure(bg=theme.border)
        self._list_wrap.configure(bg=theme.surface_raised, height=theme.px(250))
        self.empty.configure(bg=theme.surface_muted)
        self.empty_icon.configure(bg=theme.surface_muted, fg=theme.text_secondary,
                                  font=theme.icon(27))
        self.empty_lbl.configure(bg=theme.surface_muted, fg=theme.text_secondary,
                                 font=theme.ui(12))
        self.title_lbl.configure(bg=theme.surface_raised, fg=theme.text_primary,
                                 font=theme.ui(15, medium=True))
        self.sub_lbl.configure(bg=theme.surface_raised, fg=theme.text_secondary,
                               font=theme.ui(12))
        self.index_title_lbl.configure(bg=theme.surface_raised, fg=theme.text_primary,
                                       font=theme.ui(15, medium=True))
        self.index_sub_lbl.configure(bg=theme.surface_raised, fg=theme.text_secondary,
                                     font=theme.ui(12))
        self.index_note_lbl.configure(bg=theme.surface_raised, fg=theme.text_muted,
                                      font=theme.ui(11), wraplength=theme.px(640))
        self._indexes_wrap.configure(bg=theme.surface_raised, height=theme.px(170))
        self.index_tree.tag_configure("primary", foreground=theme.accent_text)
        self.index_tree.tag_configure("disabled", foreground=theme.text_muted)
        self.index_vsb.set_theme(theme)
        self.info_lbl.configure(fg=theme.text_secondary, font=theme.ui(11))
        self._copied_lbl.configure(fg=theme.text_muted, font=theme.ui(11))
        for btn in (self.btn_add, self.btn_net, self.btn_cloud, self.btn_remove,
                    self.btn_setup,
                    self.btn_index_folder, self.btn_log_folder, self.btn_caps,
                    self.btn_verify, self.btn_erase, self.btn_add_index,
                    self.btn_refresh_index, self.btn_toggle_index,
                    self.btn_map_index, self.btn_remove_index):
            btn.set_theme(theme)
        self.security_lbl.configure(bg=theme.surface_raised, fg=theme.text_muted,
                                    font=theme.ui(11))
        self.vsb_page.set_theme(theme)
        self.vsb.set_theme(theme)
        # ttk tree colours follow the theme via _style_ttk in main.py
        self.refresh()
        self._sync_scroll_region()

    def pack(self, **kw):
        self.frame.pack(**kw)
        return self
