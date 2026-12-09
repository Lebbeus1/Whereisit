"""
The results list — the heart of the Whereisit window.

Rendered on a canvas so file names, locations, match highlights, and the selected
row can be drawn with consistent spacing. Rows are redrawn individually on
hover/selection.

Design notes worth keeping:
  · The path column shows the *parent folder*, not the whole path. Echoing
    "C:\\Users\\…" on every row told the user nothing; the folder name is the part
    that distinguishes two files with the same name. It elides from the LEFT so
    the tail (the interesting end) survives.
  · Matched substrings are marked with a light accent wash plus accent-coloured
    text, which is what makes a result list feel like search rather than a table.
"""
from __future__ import annotations

import os
import tkinter as tk

import icons
import theme as theming
from widgets import SlimScrollbar, round_rect

# Column base widths (the name and path columns share the leftover space).
_COLS = ("icon", "name", "path", "size", "modified", "source", "index", "access")
_BASE_W = {"type": 66, "icon": 38, "size": 70, "modified": 108, "source": 84,
           "index": 124, "access": 112}
_NAME_SHARE = 0.5           # of the flexible space
_HEADERS = {"name": "Name", "path": "Folder", "type": "Type", "size": "Size",
            "modified": "Modified", "source": "Source", "index": "Index",
            "access": "Access"}
_RIGHT = {"size"}
_SORTABLE = {"name", "size", "modified"}
# the user-orderable columns; "icon" is pinned first and never dragged
_DEFAULT_ORDER = ["name", "path", "type", "size", "modified", "source",
                  "index", "access"]
_REORDERABLE = set(_DEFAULT_ORDER)
_ACTIVITY_ORDER = ["name", "path", "action", "detected", "source"]
_ACTIVITY_HEADERS = {"name": "Name", "path": "Folder", "action": "Index change",
                     "detected": "Seen at", "source": "Source"}
_ACTIVITY_BASE_W = {"icon": 38, "action": 160, "detected": 150, "source": 90}


class ResultsList:
    def __init__(self, parent, theme, *, on_activate=None, on_context=None,
                 on_sort=None, on_select=None, mode="files"):
        self.theme = theme
        self.mode = mode
        self._default_order = (_ACTIVITY_ORDER if mode == "activity" else _DEFAULT_ORDER)
        self._reorderable = set(self._default_order)
        self._headers = _ACTIVITY_HEADERS if mode == "activity" else _HEADERS
        self._base_w = _ACTIVITY_BASE_W if mode == "activity" else _BASE_W
        self._columns_pref = "activity_columns" if mode == "activity" else "columns"
        self._widths_pref = ("activity_column_widths" if mode == "activity"
                             else "column_widths")
        self.on_activate = on_activate
        self.on_context = on_context
        # When set, a header click delegates to the database, which can order the
        # whole result set — sorting just the loaded page was misleading.
        self.on_sort = on_sort
        saved = theming.get_pref(self._columns_pref, None)
        self.col_order = ([c for c in saved if c in self._reorderable]
                          if isinstance(saved, list) else list(self._default_order))
        for c in self._default_order:
            if c not in self.col_order:
                self.col_order.append(c)
        self._drag = None
        self._insert_at = None
        self._resize = None
        self._resize_guide = None
        self._resize_tip = None
        self._ignore_header_release = False
        self._drawn = None                 # rows currently painted
        self._sync_job = None              # coalesced scroll repaint
        saved_w = theming.get_pref(self._widths_pref, None)
        self.col_w = {k: int(v) for k, v in saved_w.items()
                      if k in self._reorderable and isinstance(v, (int, float))} \
            if isinstance(saved_w, dict) else {}
        self.on_select = on_select
        self.on_header_menu = None       # main hooks in: (col, x_root, y_root)

        self.rows: list[dict] = []
        self.selected = None
        self.hover = None
        self.sort_col = None
        self.sort_rev = False
        self.empty_text = ""
        self.highlight: tuple[str, ...] = ()
        self._measure_cache = {}

        self.frame = tk.Frame(parent, bg=theme.surface_raised)
        self.header = tk.Canvas(self.frame, highlightthickness=0, bd=0,
                                height=theme.head_h, bg=theme.surface_raised)
        self.header.pack(fill=tk.X, side=tk.TOP)
        self._sep = tk.Frame(self.frame, bg=theme.border, height=1)
        self._sep.pack(fill=tk.X, side=tk.TOP)

        body = tk.Frame(self.frame, bg=theme.surface_raised)
        self.body = body
        body.pack(fill=tk.BOTH, expand=True)
        self.canvas = tk.Canvas(body, highlightthickness=0, bd=0, bg=theme.surface_raised,
                                takefocus=1)
        self.vsb = SlimScrollbar(body, theme, command=self._on_scrollbar)
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.vsb.pack(side=tk.RIGHT, fill=tk.Y)

        self.canvas.bind("<Configure>", self._on_configure)
        self.canvas.bind("<Motion>", self._on_motion)
        self.canvas.bind("<Leave>", self._on_leave)
        self.canvas.bind("<Button-1>", self._on_click)
        self.canvas.bind("<Double-Button-1>", self._on_double)
        self.canvas.bind("<KeyRelease>", lambda _e: self._sync_rows())
        self.canvas.bind("<Button-3>", self._on_right)
        self.header.bind("<Button-3>", self._on_header_right)
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.canvas.bind("<Up>", lambda _e: self._move(-1))
        self.canvas.bind("<Down>", lambda _e: self._move(1))
        self.canvas.bind("<Return>", lambda _e: self._activate(self.selected))
        self.header.bind("<Button-1>", self._on_header_press)
        self.header.bind("<B1-Motion>", self._on_header_motion)
        self.header.bind("<ButtonRelease-1>", self._on_header_release)
        self.header.bind("<Double-Button-1>", self._on_header_double)
        self.header.bind("<Motion>", self._on_header_hover)
        self.header.bind("<Configure>", lambda _e: self._draw_header())
        self.header.bind("<Escape>", self._cancel_resize)
        self.header.bind("<Unmap>", self._cancel_resize)

    # ── public API ────────────────────────────────────────────────────────────

    def set_rows(self, rows: list[dict], *, highlight=None):
        self.rows = rows
        if highlight is not None:
            self.highlight = tuple(t for t in highlight if t)
        self.selected = None
        self.hover = None
        self.canvas.yview_moveto(0)
        if self.sort_col and self.on_sort is None:
            self._apply_sort()
        self._redraw()
        self._notify_select()

    def append_rows(self, rows: list[dict]):
        """Add a further page without rebuilding the rows already on screen."""
        if not rows:
            return
        start = len(self.rows)
        if start == 0:
            self.set_rows(rows)
            return
        self.rows.extend(rows)
        rh = self._row_h()
        self.canvas.configure(scrollregion=(0, 0, self.canvas.winfo_width(),
                                            len(self.rows) * rh))
        self._draw_visible()

    def refresh_row(self, row: dict):
        """Repaint one row after its availability status changed."""
        for i, candidate in enumerate(self.rows):
            if candidate is row:
                self._draw_row(i)
                return

    def set_empty_text(self, text: str):
        self.empty_text = text
        if not self.rows:
            self._redraw()

    def set_highlight(self, terms):
        """Substrings to mark in every row (the search terms)."""
        terms = tuple(t for t in (terms or ()) if t)
        if terms != self.highlight:
            self.highlight = terms
            self._redraw()

    def selected_row(self):
        if self.selected is not None and 0 <= self.selected < len(self.rows):
            return self.rows[self.selected]
        return None

    def focus(self):
        self.canvas.focus_set()

    def _notify_select(self):
        if self.on_select:
            self.on_select(self.selected_row())

    # ── geometry ──────────────────────────────────────────────────────────────

    def _row_h(self):
        return self.theme.row_h

    def _visible_cols(self):
        """Drop the least important columns before they crowd the name.

        Keep the complete six-column table at the normal desktop width. On
        smaller windows, protect space for the file name and folder first.
        """
        t = self.theme
        w = self.canvas.winfo_width()
        cols = self._ordered_cols()
        if self.mode == "activity":
            if w < t.px(690):
                cols.remove("source")
            if w < t.px(550):
                cols.remove("detected")
            if w < t.px(430):
                cols.remove("action")
            return cols
        if w < t.px(920):
            cols.remove("access")
        if w < t.px(820):
            cols.remove("index")
        if w < t.px(700):
            cols.remove("modified")
        if w < t.px(600):
            cols.remove("size")
        if w < t.px(510):
            cols.remove("source")
        if w < t.px(430):
            cols.remove("type")
        return cols

    def _ordered_cols(self):
        """The visible column order: the icon, then the user's saved order."""
        order = getattr(self, "col_order", None) or self._default_order
        order = [c for c in order if c in self._reorderable]
        for c in self._default_order:                 # never lose a column
            if c not in order:
                order.append(c)
        return ["icon"] + order

    def _col_x(self):
        """{col: (x0, x1)} for the visible columns at the current width."""
        t = self.theme
        cols = self._visible_cols()
        w = self.canvas.winfo_width()
        pad = t.px(10)
        user = self.col_w
        flex_cols = [c for c in ("name", "path") if c in cols and c not in user]
        widths = {c: t.px(user.get(c, self._base_w.get(c, 0))) for c in cols if c not in flex_cols}
        fixed = sum(widths.values())
        flex = max(t.px(220), w - 2 * pad - fixed)
        if len(flex_cols) == 2:
            name_w = int(flex * _NAME_SHARE)
            widths["name"] = name_w
            widths["path"] = flex - name_w
        elif flex_cols:
            widths[flex_cols[0]] = flex
        for c in cols:
            widths.setdefault(c, t.px(self._base_w.get(c, 0)))
        out = {}
        x = pad
        for c in cols:
            out[c] = (x, x + widths[c])
            x += widths[c]
        return out

    def _fit(self, font, text, max_w):
        """Shorten from the right (names)."""
        if max_w <= 0:
            return ""
        if self._measure(font, text) <= max_w:
            return text
        ell = "…"
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self._measure(font, text[:mid] + ell) <= max_w:
                lo = mid
            else:
                hi = mid - 1
        return (text[:lo] + ell) if lo > 0 else ell

    def _fit_left(self, font, text, max_w):
        """Shorten from the left (paths) so the tail stays visible."""
        if max_w <= 0:
            return ""
        if self._measure(font, text) <= max_w:
            return text
        ell = "…"
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self._measure(font, ell + text[len(text) - mid:]) <= max_w:
                lo = mid
            else:
                hi = mid - 1
        return (ell + text[len(text) - lo:]) if lo > 0 else ell

    def _measure(self, font, text):
        """Avoid repeated Tk/GDI measurements of folders, labels and substrings."""
        key = (str(font), text)
        width = self._measure_cache.get(key)
        if width is None:
            width = font.measure(text)
            if len(self._measure_cache) >= 4096:
                self._measure_cache.clear()
            self._measure_cache[key] = width
        return width

    # ── match highlighting ────────────────────────────────────────────────────

    @staticmethod
    def _match_spans(text: str, terms) -> list[tuple[int, int]]:
        """Character spans of every (case-insensitive) occurrence of any term."""
        low = text.lower()
        spans = []
        for term in terms:
            term = term.lower()
            start = 0
            while term:
                i = low.find(term, start)
                if i < 0:
                    break
                spans.append((i, i + len(term)))
                start = i + 1
        if not spans:
            return []
        spans.sort()
        merged = [list(spans[0])]
        for a, b in spans[1:]:
            if a <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        return [(a, b) for a, b in merged]

    def _draw_rich(self, x, cy, text, font, base_color, hl_color, max_w, tag,
                   wash=None, wash_h=None):
        """Draw `text` with matched substrings marked (wash + accent colour)."""
        c = self.canvas
        spans = self._match_spans(text, self.highlight)
        if not spans:
            c.create_text(x, cy, text=text, font=font, fill=base_color,
                          anchor="w", tags=tag)
            return
        cx = x
        pos = 0
        for a, b in spans:
            if a > pos:
                seg = text[pos:a]
                c.create_text(cx, cy, text=seg, font=font, fill=base_color,
                              anchor="w", tags=tag)
                cx += self._measure(font, seg)
            if b > a:
                seg = text[a:b]
                seg_w = self._measure(font, seg)
                if wash and cx + seg_w <= x + max_w:
                    round_rect(c, cx - 2, cy - (wash_h or 9), cx + seg_w + 2,
                               cy + (wash_h or 9), 3, fill=wash, outline=wash,
                               width=1, tags=tag)
                c.create_text(cx, cy, text=seg, font=font, fill=hl_color,
                              anchor="w", tags=tag)
                cx += seg_w
            pos = b
        if pos < len(text):
            c.create_text(cx, cy, text=text[pos:], font=font, fill=base_color,
                          anchor="w", tags=tag)

    # ── header ────────────────────────────────────────────────────────────────

    def _draw_header(self):
        t = self.theme
        c = self.header
        c.delete("all")
        cols = self._col_x()
        self._draw_column_rules(c, cols, 0, t.head_h)
        cell = t.px(10)
        cy = t.head_h / 2
        for col in self._visible_cols():
            if col == "icon":
                continue
            x0, x1 = cols[col]
            active = self.sort_col == col
            color = t.text_primary if active else t.text_secondary
            label = self._headers[col]
            if col in _RIGHT:
                tx, anchor = x1 - cell, "e"
            else:
                tx, anchor = x0 + cell, "w"
            hfont = t.ui(11, medium=True)
            caption = label
            c.create_text(tx, cy, text=caption, font=hfont, fill=color, anchor=anchor)
            if self.mode != "activity" and col in _SORTABLE:
                chev = icons.glyph(
                    "chevron-up" if (active and not self.sort_rev)
                    else "chevron-down" if active
                    else "arrows-up-down")
                gw = t.icon(13).measure(chev)
                gx = (tx + hfont.measure(caption) + t.px(4)) if anchor == "w" else (
                    tx - hfont.measure(caption) - t.px(4) - gw)
                c.create_text(gx, cy, text=chev, font=t.icon(13),
                              fill=color if active else t.text_muted, anchor="w")
        # drop indicator while a column is being dragged
        if getattr(self, "_insert_at", None) is not None:
            order = self._ordered_cols()
            cols = self._col_x()
            idx = max(0, min(self._insert_at - 1, len(order) - 1))
            marker = cols.get(order[idx])
            if marker:
                c.create_line(marker[0], 0, marker[0], t.head_h,
                              fill=t.accent, width=2, tags="drop")

    def _draw_column_rules(self, canvas, cols, y0, y1, tags=None):
        """Fine dividers keep search and Activity columns readable without a grid."""
        for col in self._visible_cols()[1:]:
            x = cols[col][0]
            if 0 < x < self.canvas.winfo_width():
                canvas.create_line(x, y0, x, y1, fill=self.theme.column_rule,
                                   tags=tags)

    def _col_boundaries(self):
        """[(x, col)] — the draggable right edge of every resizable column."""
        cols = self._col_x()
        return [(cols[c][1], c) for c in self._visible_cols() if c != "icon"]

    def _boundary_at(self, x):
        t = self.theme
        for bx, col in self._col_boundaries():
            if abs(x - bx) <= t.px(5):
                return col
        return None

    def _on_header_hover(self, e):
        try:
            self.header.configure(cursor="sb_h_double_arrow"
                                  if self._resize or self._boundary_at(e.x) else "")
        except tk.TclError:
            pass

    def _on_header_double(self, e):
        """Double-clicking a boundary restores that column's default width."""
        self._cancel_resize()
        self._ignore_header_release = True
        col = self._boundary_at(e.x)
        if not col:
            return
        self.col_w.pop(col, None)
        theming.set_pref(self._widths_pref, dict(self.col_w))
        self._draw_header()
        self._redraw()

    def _header_col_at(self, x):
        """The reorderable column under a header x, or None."""
        cols = self._col_x()
        for col in self._visible_cols():
            if col == "icon":
                continue
            x0, x1 = cols[col]
            if x0 <= x <= x1:
                return col
        return None

    def _on_header_right(self, e):
        """Right-click on a column header: main decides what the menu offers."""
        col = self._header_col_at(e.x)
        cb = getattr(self, "on_header_menu", None)
        if cb and col:
            cb(col, e.x_root, e.y_root)

    def _on_header_press(self, e):
        """Press on a boundary resizes; elsewhere it starts a drag / click-to-sort."""
        self._ignore_header_release = False
        edge = self._boundary_at(e.x)
        if edge:
            cols = self._col_x()
            self._resize = {"col": edge, "x": e.x, "cols": cols,
                            "w": cols[edge][1] - cols[edge][0], "width": None}
            self._drag = None
            self._insert_at = None
            self.header.focus_set()
            self.header.grab_set()
            self._update_resize_feedback(e.x)
            return
        col = self._header_col_at(e.x)
        self._drag = {"col": col, "x": e.x, "moved": False} if col else None
        self._insert_at = None

    def _on_header_motion(self, e):
        if self._resize:
            self._update_resize_feedback(e.x)
            return
        if not self._drag or not self._drag["col"]:
            return
        t = self.theme
        if not self._drag["moved"] and abs(e.x - self._drag["x"]) > t.px(6):
            self._drag["moved"] = True
        if not self._drag["moved"]:
            return
        order = self._ordered_cols()
        cols = self._col_x()
        target = 1                              # at least before the first column
        for i, col in enumerate(order):
            if col in cols:
                x0, x1 = cols[col]
                if e.x > (x0 + x1) / 2:
                    target = i + 1
        self._insert_at = min(target, len(order) - 1)
        self._draw_header()

    def _on_header_release(self, e):
        if self._ignore_header_release:
            self._ignore_header_release = False
            return
        if self._resize:
            self._update_resize_feedback(e.x)
            resize = self._resize
            if abs(e.x - resize["x"]) > 0:
                # Keep the flexible columns still so the committed boundary
                # lands exactly on the guide, including later fixed columns.
                for col in ("name", "path"):
                    if col in resize["cols"]:
                        x0, x1 = resize["cols"][col]
                        self.col_w[col] = int(round((x1 - x0) / (self.theme.px(100) / 100)))
                self.col_w[resize["col"]] = resize["width"]
                theming.set_pref(self._widths_pref, dict(self.col_w))
            self._cancel_resize()
            self._redraw()
            return
        drag, self._drag = getattr(self, "_drag", None), None
        insert_at, self._insert_at = getattr(self, "_insert_at", None), None
        if drag and drag["moved"] and insert_at is not None:
            order = [c for c in self._ordered_cols() if c in self._reorderable]
            col = drag["col"]
            if col in order:
                order.remove(col)
                order.insert(max(0, min(insert_at - 1, len(order))), col)
                self.col_order = order
                theming.set_pref(self._columns_pref, list(order))
                self._draw_header()
                self._redraw()
            return
        # a plain click keeps the old sort-on-header behaviour
        self._on_header_click(e)

    def _update_resize_feedback(self, x):
        """Preview a spreadsheet-style boundary without shifting the rows."""
        t = self.theme
        resize = self._resize
        col = resize["col"]
        scale = t.px(100) / 100.0
        width = int(round((resize["w"] + x - resize["x"]) / scale))
        resize["width"] = max(120 if col in ("name", "path") else 56, min(720, width))
        pixels = t.px(resize["width"])
        boundary = resize["cols"][col][0] + pixels
        if self._resize_guide is None:
            self._resize_guide = tk.Frame(self.frame, bd=0, bg=t.text_primary)
            self._resize_tip = tk.Label(self.frame, bd=1, relief="solid",
                                        padx=t.px(6), pady=t.px(3),
                                        font=t.ui(11), bg=t.surface_raised,
                                        fg=t.text_primary)
        self.header.configure(cursor="sb_h_double_arrow")
        self._resize_guide.place(x=boundary, y=0, width=max(1, t.px(1)), relheight=1)
        self._resize_guide.lift()
        self._resize_tip.configure(text=f"Width: {pixels} pixels")
        tip_width = self._resize_tip.winfo_reqwidth()
        tip_x = max(0, min(boundary + t.px(10), self.frame.winfo_width() - tip_width))
        self._resize_tip.place(x=tip_x, y=t.head_h + t.px(5))
        self._resize_tip.lift()

    def _cancel_resize(self, _event=None):
        if self._resize:
            self._ignore_header_release = True
        self._resize = None
        for widget in (self._resize_guide, self._resize_tip):
            if widget is not None:
                widget.destroy()
        self._resize_guide = self._resize_tip = None
        if self.header.grab_current() is self.header:
            self.header.grab_release()
        self.header.configure(cursor="")

    def _on_header_click(self, e):
        if self.mode == "activity":
            return
        cols = self._col_x()
        for col in self._visible_cols():
            if col == "icon":
                continue
            x0, x1 = cols[col]
            if x0 <= e.x <= x1:
                if self.sort_col == col:
                    self.sort_rev = not self.sort_rev
                else:
                    self.sort_col = col
                    self.sort_rev = False
                if self.on_sort:
                    self._draw_header()
                    self.on_sort(self.sort_col, self.sort_rev)   # re-query, in order
                    return
                self._apply_sort()
                self._redraw()
                return

    def _apply_sort(self):
        col = self.sort_col
        if not col:
            return

        def key(row):
            """Sort key for the active column."""
            if col == "size":
                return row.get("size_bytes", -1)
            if col == "modified":
                return row.get("modified_ts", 0)
            return str(row.get(col, "")).lower()

        cur = self.selected_row()
        self.rows.sort(key=key, reverse=self.sort_rev)
        if cur is not None:
            try:
                self.selected = self.rows.index(cur)
            except ValueError:
                self.selected = None

    # ── body drawing ──────────────────────────────────────────────────────────

    def _on_configure(self, event):
        if self.rows and event.width == getattr(self, "_canvas_width", None):
            # Showing/hiding Load more changes height, not row layout.
            self._draw_visible()
        else:
            self._redraw()

    def _redraw(self):
        c = self.canvas
        c.delete("all")
        self._drawn = None
        self._draw_header()
        w = c.winfo_width()
        self._canvas_width = w
        if w <= 1:
            c.after(16, self._redraw)
            return
        n = len(self.rows)
        rh = self._row_h()
        if n == 0:
            c.configure(scrollregion=(0, 0, w, c.winfo_height()))
            self._show_scrollbar(False)
            self._draw_empty()
            return
        c.configure(scrollregion=(0, 0, w, n * rh))
        self._show_scrollbar(n * rh > c.winfo_height() + 1)
        self._draw_visible()

    def _show_scrollbar(self, needed):
        if needed and not self.vsb.winfo_manager():
            self.vsb.pack(side=tk.RIGHT, fill=tk.Y)
        elif not needed and self.vsb.winfo_manager():
            self.vsb.pack_forget()

    # ── only the rows on screen are ever drawn ───────────────────────────────
    def _visible_range(self):
        """(first, last) rows intersecting the viewport, with a little overscan."""
        c = self.canvas
        rh = self._row_h()
        top = c.canvasy(0)
        h = c.winfo_height()
        first = max(0, int(top // rh) - 3)
        last = min(len(self.rows), int((top + h) // rh) + 4)
        return first, last

    def _draw_visible(self):
        first, last = self._visible_range()
        prev = getattr(self, "_drawn", None)
        if prev:
            for i in range(prev[0], prev[1]):
                if not (first <= i < last):
                    self.canvas.delete(f"row{i}")
        for i in range(first, last):
            if prev is None or not (prev[0] <= i < prev[1]):
                self._draw_row(i)
        self._drawn = (first, last)

    def _sync_rows(self):
        """Scroll happened: repaint only if the visible window moved (coalesced)."""
        if getattr(self, "_sync_job", None):
            return
        self._sync_job = self.canvas.after(16, self._do_sync)

    def _do_sync(self):
        self._sync_job = None
        if self._visible_range() != getattr(self, "_drawn", None):
            self._draw_visible()

    def _on_scrollbar(self, *args):
        self.canvas.yview(*args)
        self._sync_rows()

    def _draw_empty(self):
        t = self.theme
        c = self.canvas
        w = c.winfo_width()
        h = c.winfo_height()
        cx = w / 2
        cy = h * 0.36
        c.create_text(cx, cy - t.px(30), text=icons.glyph("file-search"),
                      font=t.icon(38), fill=t.text_muted)
        for i, line in enumerate(self.empty_text.split("\n")):
            c.create_text(cx, cy + t.px(14) + i * t.px(20), text=line,
                          font=t.ui(13), fill=t.text_secondary, width=w * 0.8)

    @staticmethod
    def _folder_of(path: str) -> str:
        """The containing folder — higher-signal than the full path per row."""
        try:
            parent = os.path.dirname(path)
        except Exception:
            return path
        return parent or path

    def _draw_row(self, i):
        first, last = self._visible_range()
        if not (first <= i < last):
            return
        t = self.theme
        c = self.canvas
        c.delete(f"row{i}")
        row = self.rows[i]
        rh = self._row_h()
        y0 = i * rh
        cy = y0 + rh / 2
        cols = self._col_x()
        w = c.winfo_width()
        tag = f"row{i}"
        selected = self.selected == i
        hovered = self.hover == i

        # Quiet full-width rows with a graphite marker for the selected result.
        if selected:
            c.create_rectangle(0, y0, w, y0 + rh, fill=t.row_sel, outline="", tags=tag)
            c.create_rectangle(0, y0, t.px(3), y0 + rh,
                               fill=t.accent, outline="", tags=tag)
        elif hovered:
            c.create_rectangle(0, y0, w, y0 + rh, fill=t.row_hover,
                               outline="", tags=tag)
        c.create_line(0, y0 + rh - 1, w, y0 + rh - 1, fill=t.border, tags=tag)
        self._draw_column_rules(c, cols, y0, y0 + rh - 1, tags=tag)

        base = t.accent_text if selected else t.text_primary
        second = t.accent_text if selected else t.text_secondary
        cell = t.px(10)

        if self.mode == "activity":
            self._draw_activity_cells(row, cols, cy, tag, base, second, cell)
            return

        # bare coloured glyph (the concept has no icon tiles)
        ix0, ix1 = cols["icon"]
        icon_name, fam = icons.classify_file(row["name"], row.get("is_dir", False))
        fbg, ffg = t.filetype.get(fam, t.filetype["generic"])
        tile = t.tile
        tx = ix0 + t.px(4)
        c.create_text(tx + tile / 2, cy, text=icons.glyph(icon_name),
                      font=t.icon(16), fill=ffg, tags=tag)

        # name (primary, medium) + muted extension — matches marked
        nx0, nx1 = cols["name"]
        nfont = t.ui(14, medium=True)
        avail = nx1 - nx0 - 2 * cell
        vis = self._fit(nfont, row["name"], avail)
        stem, dot, ext = vis.rpartition(".")
        if dot and 0 < len(ext) <= 6 and row["name"] == vis:
            ew = self._measure(nfont, "." + ext)
            self._draw_rich(nx0 + cell, cy, stem, nfont, base, t.accent_text,
                            avail - ew, tag, wash=t.match_wash, wash_h=t.px(9))
            c.create_text(nx0 + cell + self._measure(nfont, stem), cy, text="." + ext,
                          font=nfont, fill=t.text_muted, anchor="w", tags=tag)
        else:
            self._draw_rich(nx0 + cell, cy, vis, nfont, base, t.accent_text, avail, tag,
                            wash=t.match_wash, wash_h=t.px(9))

        # Folder location stays readable and elides from the left.
        px0, px1 = cols["path"]
        pfont = t.ui(12)
        avail = px1 - px0 - 2 * cell
        vis = self._fit_left(pfont, self._folder_of(row["path"]), avail)
        self._draw_rich(px0 + cell, cy, vis, pfont, second, t.accent_text, avail, tag)

        # file type (secondary) — the same family the icon uses
        if "type" in cols:
            tx0, tx1 = cols["type"]
            c.create_text(tx0 + cell, cy,
                          text=icons.type_label(row["name"], row.get("is_dir", False)),
                          font=t.ui(12), fill=second, anchor="w", tags=tag)

        # Numeric values align by column, using the shared UI typeface.
        if "size" in cols:
            sx0, sx1 = cols["size"]
            c.create_text(sx1 - cell, cy, text=row.get("size_text", ""),
                          font=t.ui(12), fill=second, anchor="e", tags=tag)

        # modified — hidden on narrow windows
        if "modified" in cols:
            mx0, mx1 = cols["modified"]
            mfont = t.ui(12)
            c.create_text(mx0 + cell, cy,
                          text=self._fit(mfont, row.get("modified_text", ""), mx1 - mx0 - 2 * cell),
                          font=mfont, fill=second, anchor="w", tags=tag)

        # Source reads as table data; its hue stays in the small source glyph.
        if "source" in cols:
            ux0, ux1 = cols["source"]
            family = icons.source_family(row.get("source", "local"))
            label = icons.source_label(row.get("source", "local"))
            bfont = t.ui(11)
            _bbg, btxt = t.badge.get(family, t.badge["generic"])
            glyph = icons.glyph(icons.SOURCE_GLYPH.get(family, "file"))
            gw = self._measure(t.icon(12), glyph)
            tx = ux0 + cell
            c.create_text(tx, cy, text=glyph, font=t.icon(12), fill=btxt, anchor="w", tags=tag)
            c.create_text(tx + gw + t.px(5), cy, text=label, font=bfont,
                          fill=second, anchor="w", tags=tag)

        # Originating index — external rows are marked so a result is never
        # mistaken for a row from the primary index.
        if "index" in cols:
            ix0, ix1 = cols["index"]
            ifont = t.ui(11, medium=bool(row.get("index_external")))
            label = row.get("index_name") or "Primary index"
            colour = t.accent_text if row.get("index_external") else second
            c.create_text(ix0 + cell, cy, text=self._fit(ifont, label, ix1 - ix0 - 2 * cell),
                          font=ifont, fill=colour, anchor="w", tags=tag)

        # Availability is filled in after a background check on selection.
        if "access" in cols:
            ax0, ax1 = cols["access"]
            status = row.get("access_status")
            label = row.get("access_text") or "Not checked"
            colour = (t.danger if status == "unavailable"
                      else t.text_muted if status in (None, "", "unchecked")
                      else second)
            c.create_text(ax0 + cell, cy, text=self._fit(t.ui(11), label,
                                                        ax1 - ax0 - 2 * cell),
                          font=t.ui(11), fill=colour, anchor="w", tags=tag)

    def _draw_activity_cells(self, row, cols, cy, tag, base, second, cell):
        c, t = self.canvas, self.theme
        action = row.get("action", "")
        glyph_name = {"added": "plus", "updated": "refresh", "removed": "x"}.get(
            action, "refresh")
        ix0, ix1 = cols["icon"]
        c.create_text((ix0 + ix1) / 2, cy, text=icons.glyph(glyph_name),
                      font=t.icon(16), fill=second, tags=tag)
        values = {
            "name": row.get("name", ""),
            "path": self._folder_of(row.get("path", "")),
            "action": {"added": "Appeared in index", "updated": "Metadata changed",
                       "removed": "No longer indexed"}.get(action, action),
            "detected": row.get("detected_text", ""),
            "source": icons.source_label(row.get("source", "local")),
        }
        for col in self._visible_cols():
            if col == "icon":
                continue
            x0, x1 = cols[col]
            font = t.ui(13, medium=True) if col == "name" else t.ui(12)
            text = str(values[col])
            width = x1 - x0 - 2 * cell
            text = (self._fit_left(font, text, width) if col == "path"
                    else self._fit(font, text, width))
            c.create_text(x0 + cell, cy, text=text, font=font,
                          fill=base if col == "name" else second,
                          anchor="w", tags=tag)

    # ── interaction ───────────────────────────────────────────────────────────

    def _row_at(self, event_y):
        y = self.canvas.canvasy(event_y)
        i = int(y // self._row_h())
        return i if 0 <= i < len(self.rows) else None

    def _on_motion(self, e):
        i = self._row_at(e.y)
        if i != self.hover:
            old = self.hover
            self.hover = i
            if old is not None and old != self.selected:
                self._draw_row(old)
            if i is not None and i != self.selected:
                self._draw_row(i)

    def _on_leave(self, _e):
        if self.hover is not None:
            old = self.hover
            self.hover = None
            if old != self.selected:
                self._draw_row(old)

    def _select(self, i):
        if i == self.selected:
            return
        old = self.selected
        self.selected = i
        if old is not None:
            self._draw_row(old)
        if i is not None:
            self._draw_row(i)
        self._notify_select()

    def _on_click(self, e):
        self.canvas.focus_set()
        self._select(self._row_at(e.y))

    def _on_double(self, e):
        i = self._row_at(e.y)
        if i is not None:
            self._select(i)
            self._activate(i)

    def _on_right(self, e):
        i = self._row_at(e.y)
        if i is None:
            return
        self._select(i)
        if self.on_context:
            self.on_context(self.rows[i], e.x_root, e.y_root)

    def _on_wheel(self, e):
        # Ctrl + wheel is the window zoom, handled at the application level
        if e.state & 0x0004:
            return
        self.canvas.yview_scroll(int(-e.delta / 120), "units")
        self._sync_rows()

    def _activate(self, i):
        if i is not None and self.on_activate and 0 <= i < len(self.rows):
            self.on_activate(self.rows[i])

    def _move(self, delta):
        if not self.rows:
            return
        cur = self.selected if self.selected is not None else -1 if delta > 0 else len(self.rows)
        nxt = max(0, min(len(self.rows) - 1, cur + delta))
        self._select(nxt)
        self._ensure_visible(nxt)

    def _ensure_visible(self, i):
        rh = self._row_h()
        n = len(self.rows)
        total = n * rh
        if total <= 0:
            return
        top = self.canvas.canvasy(0)
        bottom = top + self.canvas.winfo_height()
        if i * rh < top:
            self.canvas.yview_moveto(i * rh / total)
        elif (i + 1) * rh > bottom:
            self.canvas.yview_moveto(max(0, ((i + 1) * rh - self.canvas.winfo_height()) / total))
        self._sync_rows()

    # ── theming ───────────────────────────────────────────────────────────────

    def set_theme(self, theme):
        self._cancel_resize()
        self._measure_cache.clear()
        self.theme = theme
        self.frame.configure(bg=theme.surface_raised)
        self.body.configure(bg=theme.surface_raised)
        self.header.configure(bg=theme.surface_raised, height=theme.head_h)
        self._sep.configure(bg=theme.border)
        self.canvas.configure(bg=theme.surface_raised)
        self.vsb.set_theme(theme)
        self._redraw()

    def pack(self, **kw):
        self.frame.pack(**kw)
        return self
