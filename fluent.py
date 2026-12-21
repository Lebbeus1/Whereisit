"""
Fluent composite widgets for Whereisit.

widgets.py holds the small controls (buttons, pills, search field, …); this module
holds the larger surfaces the redesigned shell is built from:

  · soft_shadow / Card — a raised white surface on the soft page background. Tk
    has no alpha, so a shadow is a stack of concentric rounded rects blended
    toward the page colour; three layers read as a soft Fluent elevation.
  · Sidebar — brand, navigation, and file-type/source filters.
  · KindSelection — the state behind the sidebar's multi-select file types.
  · PreviewPane — the details pane for the selected row.
  · SimpleList — a plain row list for search history.

Everything here exposes set_theme() so the shell can re-apply the theme in place.
"""
from __future__ import annotations

import os
import tkinter as tk

import icons
from widgets import CanvasButton, SlimScrollbar, round_rect

# ── Elevation ─────────────────────────────────────────────────────────────────


def _compact(n) -> str:
    """Compact count for the sidebar panels (1.2K / 3.4M)."""
    if n is None:
        return "—"
    try:
        n = int(n)
    except (TypeError, ValueError):
        return "0"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M".replace(".0M", "M")
    if n >= 1_000:
        return f"{n / 1_000:.1f}K".replace(".0K", "K")
    return str(n)


def soft_shadow(canvas, x1, y1, x2, y2, r, theme, spread=None, tags=None):
    """Stack the theme's shadow layers outward from the card rect."""
    spread = theme.shadow_spread if spread is None else spread
    layers = theme.shadow_layers
    n = len(layers)
    kw = {"tags": tags} if tags else {}
    for i, colour in enumerate(layers):          # lightest and widest first
        grow = spread * (n - i) / n
        dy = max(1, int(grow * 0.45))
        round_rect(canvas, x1 - grow, y1 - grow + dy, x2 + grow, y2 + grow + dy,
                   r + grow * 0.6, fill=colour, outline=colour, width=1, **kw)


class Card:
    """A raised surface with a soft shadow, hosting a Frame for content."""

    def __init__(self, parent, theme, *, radius=None, spread=None, page_bg=None,
                 flat=False):
        self.theme = theme
        self.flat = flat
        self.radius = radius if radius is not None else theme.r_card
        self.spread = spread if spread is not None else theme.shadow_spread
        self.page_bg = page_bg or theme.surface_base

        self.canvas = tk.Canvas(parent, bg=self.page_bg, highlightthickness=0, bd=0)
        self.body = tk.Frame(self.canvas, bg=theme.surface_raised)
        self._win = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.canvas.bind("<Configure>", self._on_configure)

    def _inset(self):
        return 0 if self.flat else self.spread + 1

    def _on_configure(self, _e=None):
        w = self.canvas.winfo_width()
        h = self.canvas.winfo_height()
        if w <= 1 or h <= 1:
            return
        inset = self._inset()
        self.canvas.delete("card")
        if self.flat:
            self.canvas.create_rectangle(0, 0, w, h, fill=self.theme.surface_raised,
                                         outline="", tags="card")
            self.canvas.create_line(0, 0, 0, h, fill=self.theme.border, tags="card")
        else:
            soft_shadow(self.canvas, inset, inset, w - inset, h - inset,
                        self.radius, self.theme, self.spread, tags="card")
            round_rect(self.canvas, inset, inset, w - inset, h - inset, self.radius,
                       fill=self.theme.surface_raised, outline=self.theme.border,
                       width=1, tags="card")
        self.canvas.coords(self._win, inset, inset)
        self.canvas.itemconfigure(self._win, width=max(1, w - 2 * inset),
                                  height=max(1, h - 2 * inset))

    def set_theme(self, theme, page_bg=None):
        self.theme = theme
        self.page_bg = page_bg or theme.surface_base
        self.canvas.configure(bg=self.page_bg)
        self.body.configure(bg=theme.surface_raised)
        self._on_configure()

    def pack(self, **kw):
        self.canvas.pack(**kw)
        return self

    def pack_forget(self):
        self.canvas.pack_forget()


# ── Sidebar ───────────────────────────────────────────────────────────────────

class Sidebar:
    """Quiet navigation and filters alongside the search workspace."""

    def __init__(self, parent, theme, items, value=None, command=None,
                 on_source=None, on_kind=None, on_index=None, on_toggle=None):
        self.theme = theme
        self.items = list(items)                 # [(key, label, icon)] for the nav
        self.value = value or (self.items[0][0] if self.items else None)
        self.command = command
        self.on_source = on_source
        self.on_kind = on_kind
        self.on_index = on_index
        self.hover = None                        # (section, index)
        self.source = "All"
        self.kind = {"all"}
        self.index = "all"
        self.source_rows = []                    # [(label, key, count, family)]
        self.kind_rows = []                      # [(label, key, count)]
        self.index_rows = []                     # [(label, key, count)]
        self.footer_count = ""
        self.footer_note = ""
        self.filters_visible = True
        self._hits = []                          # [(y0, y1, section, index)]

        self.frame = tk.Frame(parent, bg=theme.surface_sunken)
        self.frame.pack_propagate(False)
        self.frame.configure(width=theme.sidebar_w)

        # the concept's border-r: a 1px divider the full height of the column
        self._edge = tk.Frame(self.frame, bg=theme.border, width=1)
        self._edge.pack(side=tk.RIGHT, fill=tk.Y)

        self.brand_row = tk.Frame(self.frame, bg=theme.surface_sunken,
                                  height=theme.px(70))
        self.brand_row.pack(side=tk.TOP, fill=tk.X)
        self.brand_row.pack_propagate(False)
        self.brand_canvas = tk.Canvas(self.brand_row, bg=theme.surface_sunken,
                                      highlightthickness=0, bd=0, height=theme.px(70))
        self.btn_collapse = CanvasButton(
            self.brand_row, theme, icon="chevron-left", variant="ghost",
            surface="sunken", tooltip="Collapse the sidebar", command=on_toggle)
        self.btn_collapse.canvas.pack(side=tk.RIGHT, padx=(0, theme.px(8)))
        self.brand_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._draw_brand()

        self.canvas = tk.Canvas(self.frame, bg=theme.surface_sunken, highlightthickness=0,
                                bd=0, takefocus=1)
        self.vsb = SlimScrollbar(self.frame, theme, command=self.canvas.yview,
                                 surface="sunken")
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.canvas.pack(fill=tk.BOTH, expand=True, pady=(theme.px(18), 0))
        self.canvas.bind("<Motion>", self._on_motion)
        self.canvas.bind("<Leave>", self._on_leave)
        self.canvas.bind("<Button-1>", self._on_click)
        self.canvas.bind("<Up>", lambda _e: self._step(-1))
        self.canvas.bind("<Down>", lambda _e: self._step(1))
        self.canvas.bind("<Return>", lambda _e: self._pick(self.value))
        self.canvas.bind("<Prior>", lambda _e: self._scroll_page(-1))
        self.canvas.bind("<Next>", lambda _e: self._scroll_page(1))
        self.canvas.bind("<Home>", lambda _e: self._scroll_edge(0))
        self.canvas.bind("<End>", lambda _e: self._scroll_edge(1))
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.canvas.bind("<Configure>", lambda _e: self._draw())

        # footer (border-t, count + note)
        self._foot_rule = tk.Frame(self.frame, bg=theme.border, height=1)
        self._foot_rule.pack(side=tk.BOTTOM, fill=tk.X)
        self._footer = tk.Frame(self.frame, bg=theme.surface_sunken)
        self._footer.pack(side=tk.BOTTOM, fill=tk.X, pady=theme.px(12))
        self.footer_lbl = tk.Label(self._footer, text="", bg=theme.surface_sunken,
                                   fg=theme.text_primary, font=theme.ui(12, medium=True),
                                   anchor="w", justify=tk.LEFT)
        self.footer_lbl.pack(fill=tk.X, padx=theme.px(16))
        self.footer_note_lbl = tk.Label(self._footer, text="", bg=theme.surface_sunken,
                                        fg=theme.text_muted, font=theme.ui(11), anchor="w",
                                        justify=tk.LEFT,
                                        wraplength=theme.sidebar_w - theme.px(32))
        self.footer_note_lbl.pack(fill=tk.X, padx=theme.px(16), pady=(theme.px(2), 0))

        self._draw()

    def _draw_brand(self):
        """Draw the theme-aware Slash + dot mark and lowercase wordmark."""
        t = self.theme
        c = self.brand_canvas
        c.delete("all")
        c.configure(bg=t.surface_sunken, height=t.px(70))
        sizes = (16, 24, 32, 40, 48, 56, 60, 64, 72, 80, 96, 112, 128, 256)
        size = min(sizes, key=lambda n: abs(n - t.px(40)))
        variant = "app-icon" if t.mode == "dark" else "mark"
        self._brand_img = tk.PhotoImage(file=icons.asset_path(f"brand/{variant}-{size}.png"))
        c.create_image(t.px(7), t.px(35), image=self._brand_img, anchor="w")
        # Match the brand lockup: Segoe UI Semibold with tight 0.055em tracking.
        # Tk has no letter-spacing property, so place the glyphs individually.
        font = t.ui(34, medium=True)
        x = t.px(55)
        tracking = -t.px(1.87)
        for letter in "whereisit":
            c.create_text(x, t.px(35), text=letter, anchor="w",
                          font=font, fill=t.text_primary, tags="brand-wordmark")
            x += font.measure(letter) + tracking

    # ── data in ────────────────────────────────────────────────────────────────

    def set_value(self, key):
        self.value = key
        self._draw()

    def set_filters(self, source=None, kind=None, index=None):
        if source is not None:
            self.source = source
        if kind is not None:
            self.kind = set(kind) if not isinstance(kind, str) else {kind}
        if index is not None:
            self.index = index
        self._draw()

    def set_filters_visible(self, visible):
        if self.filters_visible != bool(visible):
            self.filters_visible = bool(visible)
            self._draw()

    def set_counts(self, source_rows=None, kind_rows=None, index_rows=None):
        if source_rows is not None:
            self.source_rows = list(source_rows)
        if kind_rows is not None:
            self.kind_rows = list(kind_rows)
        if index_rows is not None:
            self.index_rows = list(index_rows)
        self._draw()

    def set_footer(self, count_text, note_text=""):
        self.footer_count, self.footer_note = count_text, note_text
        self.footer_lbl.configure(text=count_text)
        self.footer_note_lbl.configure(text=note_text)

    # ── painting ───────────────────────────────────────────────────────────────

    def _draw(self):
        t = self.theme
        c = self.canvas
        c.delete("all")
        c.configure(bg=t.surface_sunken)
        w = self._canvas_width()
        self._hits = []

        def section_label(text, y):
            c.create_text(t.px(16), y + t.px(11), text=text, anchor="w",
                          font=t.ui(11, medium=True), fill=t.text_secondary)
            return y + t.px(24)

        # primary nav (rounded-lg rows, accent tint when active)
        y = 0
        for i, (key, label, icon) in enumerate(self.items):
            r = self._row_rect(y, t.nav_h)
            active = key == self.value
            hovered = self.hover == ("nav", i) and not active
            if active:
                round_rect(c, r[0], r[1], r[2], r[3], t.r_card,
                           fill=t.row_sel, outline=t.row_sel, width=1)
            elif hovered:
                round_rect(c, r[0], r[1], r[2], r[3], t.r_card,
                           fill=t.surface_hover, outline=t.surface_hover, width=1)
            fg = t.text_primary if active else t.text_secondary
            cy = (r[1] + r[3]) / 2
            c.create_text(t.px(18), cy, text=icons.glyph(icon), font=t.icon(17),
                          fill=t.text_primary if active else t.text_secondary, anchor="w")
            c.create_text(t.px(40), cy, text=label, font=t.ui(13, medium=active),
                          fill=fg, anchor="w")
            self._hits.append((r[1], r[3], "nav", i))
            y += t.nav_h + t.px(2)

        # filter panels
        if self.filters_visible and (self.source_rows or self.kind_rows
                                     or self.index_rows):
            y += t.px(10)
            if self.source_rows:
                y = section_label("Sources", y)
                for i, (label, key, count, family) in enumerate(self.source_rows):
                    r = self._row_rect(y, t.px(32))
                    if key == self.source:
                        round_rect(c, r[0], r[1], r[2], r[3], t.r_control,
                                   fill=t.row_sel, outline=t.row_sel, width=1)
                    elif self.hover == ("source", i):
                        round_rect(c, r[0], r[1], r[2], r[3], t.r_control,
                                   fill=t.surface_hover, outline=t.surface_hover, width=1)
                    cy = (r[1] + r[3]) / 2
                    tint = (t.badge.get(family) or t.badge["generic"])[1]
                    badge_glyph = icons.glyph(icons.SOURCE_GLYPH.get(family, "file"))
                    c.create_text(t.px(18), cy, text=badge_glyph,
                                  font=t.icon(15), fill=tint, anchor="w")
                    c.create_text(t.px(40), cy, text=label, font=t.ui(13),
                                  fill=t.text_primary if key == self.source else t.text_secondary,
                                  anchor="w")
                    c.create_text(w - t.px(18), cy, text=_compact(count), font=t.ui(11),
                                  fill=t.text_muted, anchor="e")
                    self._hits.append((r[1], r[3], "source", i))
                    y += t.px(32)
                y += t.px(8)
                c.create_line(t.px(12), y, w - t.px(12), y, fill=t.border)
                y += t.px(10)

            if self.kind_rows:
                y = section_label("File type", y)
                for i, (label, key, count) in enumerate(self.kind_rows):
                    r = self._row_rect(y, t.px(30))
                    if key in self.kind:
                        round_rect(c, r[0], r[1], r[2], r[3], t.r_control,
                                   fill=t.row_sel, outline=t.row_sel, width=1)
                    elif self.hover == ("kind", i):
                        round_rect(c, r[0], r[1], r[2], r[3], t.r_control,
                                   fill=t.surface_hover, outline=t.surface_hover, width=1)
                    cy = (r[1] + r[3]) / 2
                    c.create_text(t.px(18), cy, text=label, font=t.ui(13),
                                  fill=t.text_primary if key == self.kind else t.text_secondary,
                                  anchor="w")
                    c.create_text(w - t.px(18), cy, text=_compact(count), font=t.ui(11),
                                  fill=t.text_muted, anchor="e")
                    self._hits.append((r[1], r[3], "kind", i))
                    y += t.px(30)

            if self.index_rows:
                y += t.px(8)
                c.create_line(t.px(12), y, w - t.px(12), y, fill=t.border)
                y += t.px(10)
                y = section_label("Search index", y)
                for i, (label, key, count) in enumerate(self.index_rows):
                    r = self._row_rect(y, t.px(30))
                    if key == self.index:
                        round_rect(c, r[0], r[1], r[2], r[3], t.r_control,
                                   fill=t.row_sel, outline=t.row_sel, width=1)
                    elif self.hover == ("index", i):
                        round_rect(c, r[0], r[1], r[2], r[3], t.r_control,
                                   fill=t.surface_hover, outline=t.surface_hover, width=1)
                    cy = (r[1] + r[3]) / 2
                    c.create_text(t.px(18), cy, text=label, font=t.ui(13),
                                  fill=t.text_primary if key == self.index else t.text_secondary,
                                  anchor="w")
                    c.create_text(w - t.px(18), cy, text=_compact(count), font=t.ui(11),
                                  fill=t.text_muted, anchor="e")
                    self._hits.append((r[1], r[3], "index", i))
                    y += t.px(30)
        c.configure(scrollregion=(0, 0, w, max(y + t.px(12), c.winfo_height())))
        self._sync_scrollbar(y + t.px(12))

    def _canvas_width(self):
        width = self.canvas.winfo_width()
        return width if width > 1 else self.theme.sidebar_w

    def _sync_scrollbar(self, content_height):
        """Show the scroll affordance only when navigation exceeds its viewport."""
        visible = self.canvas.winfo_height()
        if visible <= 1:
            return
        if content_height > visible + 1:
            if not self.vsb.winfo_manager():
                self.vsb.pack(side=tk.RIGHT, fill=tk.Y, before=self.canvas)
        elif self.vsb.winfo_manager():
            self.canvas.yview_moveto(0)
            self.vsb.pack_forget()

    def _row_rect(self, y, h):
        w = self._canvas_width()
        return (self.theme.px(10), y + 1, w - self.theme.px(10), y + h - 1)

    # ── interaction ────────────────────────────────────────────────────────────

    def _item_at(self, y):
        y = self.canvas.canvasy(y)
        for y0, y1, section, index in self._hits:
            if y0 <= y <= y1:
                return section, index
        return None

    def _on_wheel(self, event):
        if event.state & 0x0004:
            return
        self.canvas.yview_scroll(int(-event.delta / 120), "units")
        return "break"

    def _on_motion(self, e):
        hit = self._item_at(e.y)
        if hit != self.hover:
            self.hover = hit
            self._draw()

    def _on_leave(self, _e):
        if self.hover is not None:
            self.hover = None
            self._draw()

    def _on_click(self, e):
        self.canvas.focus_set()
        hit = self._item_at(e.y)
        if hit is None:
            return
        section, index = hit
        if section == "nav":
            self._pick(self.items[index][0])
        elif section == "source" and index < len(self.source_rows):
            label, key, _count, _family = self.source_rows[index]
            self.source = key
            self._draw()
            if self.on_source:
                self.on_source(key)
        elif section == "kind" and index < len(self.kind_rows):
            label, key, _count = self.kind_rows[index]
            if self.on_kind:
                self.on_kind(key)
        elif section == "index" and index < len(self.index_rows):
            label, key, _count = self.index_rows[index]
            self.index = key
            self._draw()
            if self.on_index:
                self.on_index(key)

    def _step(self, delta):
        keys = [k for k, _l, _i in self.items]
        if not keys:
            return
        idx = keys.index(self.value) if self.value in keys else 0
        next_idx = max(0, min(len(keys) - 1, idx + delta))
        self._pick(keys[next_idx])
        self._reveal_nav(next_idx)

    def _reveal_nav(self, index):
        for y0, y1, section, row_index in self._hits:
            if section == "nav" and row_index == index:
                top = self.canvas.canvasy(0)
                bottom = top + self.canvas.winfo_height()
                extent = max(1, self.canvas.bbox("all")[3])
                if y0 < top:
                    self.canvas.yview_moveto(y0 / extent)
                elif y1 > bottom:
                    self.canvas.yview_moveto(max(0, (y1 - self.canvas.winfo_height()) / extent))
                break

    def _scroll_page(self, direction):
        self.canvas.yview_scroll(direction, "pages")
        return "break"

    def _scroll_edge(self, end):
        self.canvas.yview_moveto(end)
        return "break"

    def _pick(self, key):
        if key is None or key == self.value:
            return
        self.value = key
        self._draw()
        if self.command:
            self.command(key)

    def set_theme(self, theme):
        self.theme = theme
        self.frame.configure(bg=theme.surface_sunken, width=theme.sidebar_w)
        self._edge.configure(bg=theme.border)
        self.brand_row.configure(bg=theme.surface_sunken, height=theme.px(70))
        self.btn_collapse.set_theme(theme)
        self._draw_brand()
        self._foot_rule.configure(bg=theme.border)
        self._footer.configure(bg=theme.surface_sunken)
        self.footer_lbl.configure(bg=theme.surface_sunken, fg=theme.text_primary,
                                  font=theme.ui(12, medium=True))
        self.footer_note_lbl.configure(bg=theme.surface_sunken, fg=theme.text_muted,
                                       font=theme.ui(11),
                                       wraplength=theme.sidebar_w - theme.px(32))
        self.canvas.configure(bg=theme.surface_sunken)
        self.vsb.set_theme(theme)
        self._draw()

    def pack(self, **kw):
        self.frame.pack(**kw)
        return self


# ── File-type selection ──────────────────────────────────────────────────────

class KindSelection:
    """Hold the sidebar's selected file types and notify once per change."""

    def __init__(self, keys, command=None):
        self.keys = set(keys) - {"all"}
        self.command = command
        self.selected: set[str] = set()

    def values(self) -> set[str]:
        return set(self.selected)

    def set_values(self, values):
        selected = set(values) & self.keys
        if selected == self.selected:
            return
        self.selected = selected
        if self.command:
            self.command(self.values())

    def toggle(self, key):
        if key == "all":
            self.set_values(set())
        elif key in self.keys:
            self.set_values(self.selected ^ {key})


# ── Preview pane ──────────────────────────────────────────────────────────────

class InfoRow:
    """A label/value row used inside the preview pane."""

    def __init__(self, parent, theme, label, value="", mono=False, wrap=False):
        self.theme = theme
        self.row = tk.Frame(parent, bg=theme.surface_raised)
        self.row.pack(fill=tk.X, pady=theme.px(3))
        self.key_lbl = tk.Label(self.row, text=label, bg=theme.surface_raised,
                                fg=theme.text_muted, font=theme.ui(11), anchor="w",
                                width=9)
        self.key_lbl.pack(side=tk.LEFT, anchor="n")
        self.val_lbl = tk.Label(self.row, text=value, bg=theme.surface_raised,
                                fg=theme.text_primary,
                                font=theme.ui(12),
                                anchor="w", justify=tk.LEFT,
                                wraplength=theme.preview_w - theme.px(120) if wrap else 0)
        self.val_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True, anchor="n")

    def set(self, value, colour=None):
        self.val_lbl.configure(text=value)
        self.val_lbl.configure(fg=colour or self.theme.text_primary)

    def set_theme(self, theme):
        self.theme = theme
        self.row.configure(bg=theme.surface_raised)
        self.key_lbl.configure(bg=theme.surface_raised, fg=theme.text_muted, font=theme.ui(11))
        self.val_lbl.configure(bg=theme.surface_raised, fg=theme.text_primary,
                               font=theme.ui(12))
        self.val_lbl.configure(wraplength=theme.preview_w - theme.px(120))


class PreviewPane:
    """Details for the selected result — the right-hand pane."""

    def __init__(self, parent, theme, *, on_open=None, on_open_folder=None,
                 on_toggle_favorite=None, is_favorite=None):
        self.theme = theme
        self.on_open = on_open
        self.on_open_folder = on_open_folder
        self.on_toggle_favorite = on_toggle_favorite
        self.is_favorite = is_favorite or (lambda _p: False)
        self.row = None

        self.card = Card(parent, theme, flat=True)
        body = self.card.body

        self.heading_bar = tk.Frame(body, bg=theme.surface_base,
                                    height=theme.px(70))
        self.heading_bar.pack(fill=tk.X)
        self.heading_bar.pack_propagate(False)
        self.heading = tk.Label(self.heading_bar, text="Preview", bg=theme.surface_base,
                                fg=theme.text_primary, font=theme.ui(14, medium=True),
                                anchor="w")
        self.heading.pack(side=tk.LEFT, padx=theme.px(16))
        self.heading_rule = tk.Frame(body, bg=theme.border, height=1)
        self.heading_rule.pack(fill=tk.X)

        # header: big tile + name + badges
        head = tk.Frame(body, bg=theme.surface_raised)
        self.head = head
        head.pack(fill=tk.X, padx=theme.px(14), pady=(theme.px(14), theme.px(6)))
        self.tile = tk.Canvas(head, width=theme.preview_tile, height=theme.preview_tile,
                              highlightthickness=0, bd=0, bg=theme.surface_raised)
        self.tile.pack(side=tk.LEFT, anchor="n")
        text_wrap = theme.preview_w - theme.px(88)
        self.name_lbl = tk.Label(head, text="", bg=theme.surface_raised, fg=theme.text_primary,
                                 font=theme.ui(14, medium=True), anchor="w",
                                 justify=tk.LEFT, wraplength=text_wrap)
        self.name_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(theme.px(10), 0))

        self.badge_canvas = tk.Canvas(body, bg=theme.surface_raised, highlightthickness=0,
                                      bd=0, height=theme.px(24))
        self.badge_canvas.pack(fill=tk.X, padx=theme.px(14))

        self._sep1 = tk.Frame(body, bg=theme.border, height=1)
        self._sep1.pack(fill=tk.X, padx=theme.px(14), pady=theme.px(10))

        det = tk.Frame(body, bg=theme.surface_raised)
        self.details = det
        det.pack(fill=tk.X, padx=theme.px(14))
        self.rows = {
            "Kind": InfoRow(det, theme, "Kind"),
            "Size": InfoRow(det, theme, "Size"),
            "Modified": InfoRow(det, theme, "Modified"),
            "Source": InfoRow(det, theme, "Source"),
            "Index": InfoRow(det, theme, "Index"),
            "Access": InfoRow(det, theme, "Access"),
            "Folder": InfoRow(det, theme, "Folder", mono=True, wrap=True),
            "Opens from": InfoRow(det, theme, "Opens from", mono=True, wrap=True),
            "Items": InfoRow(det, theme, "Items"),
        }

        self._sep2 = tk.Frame(body, bg=theme.border, height=1)
        self._sep2.pack(fill=tk.X, padx=theme.px(14), pady=theme.px(10))

        path_wrap = tk.Frame(body, bg=theme.surface_raised)
        self.path_wrap = path_wrap
        path_wrap.pack(fill=tk.X, padx=theme.px(14))
        self.path_caption = tk.Label(path_wrap, text="Full path", bg=theme.surface_raised,
                                     fg=theme.text_muted, font=theme.ui(11), anchor="w")
        self.path_caption.pack(fill=tk.X)
        self.path_lbl = tk.Label(path_wrap, text="", bg=theme.surface_raised,
                                 fg=theme.text_primary, font=theme.ui(12), anchor="w",
                                 justify=tk.LEFT, wraplength=theme.preview_w - theme.px(60))
        self.path_lbl.pack(fill=tk.X, pady=(theme.px(2), 0))

        # action buttons pinned to the bottom
        self.actions = tk.Frame(body, bg=theme.surface_raised)
        self.actions.pack(side=tk.BOTTOM, fill=tk.X, padx=theme.px(14), pady=theme.px(14))

        self.btn_open = CanvasButton(self.actions, theme, text="Open file", icon="external-link",
                                     variant="primary", command=lambda: self._fire(self.on_open))
        self.btn_folder = CanvasButton(self.actions, theme, text="Open folder", icon="folder-open",
                                       command=lambda: self._fire(self.on_open_folder))
        self.btn_fav = CanvasButton(self.actions, theme, icon="star", variant="ghost",
                                    tooltip="Add to favorites",
                                    command=lambda: self._fire(
                                        self.on_toggle_favorite,
                                        self.row.get("path") if self.row else None))
        self.btn_fav.canvas.pack(side=tk.RIGHT)
        self.btn_open.canvas.pack(side=tk.LEFT)
        self.btn_folder.canvas.pack(side=tk.LEFT, padx=(theme.px(6), 0))

        # empty state
        self.empty = tk.Frame(body, bg=theme.surface_raised)
        self.empty_icon = tk.Label(self.empty, text=icons.glyph("list-search"),
                                   bg=theme.surface_raised, fg=theme.text_muted,
                                   font=theme.icon(40))
        self.empty_icon.pack(pady=(theme.px(40), theme.px(10)))
        self.empty_lbl = tk.Label(self.empty, text="Select a result\nto see its details",
                                  bg=theme.surface_raised, fg=theme.text_secondary,
                                  font=theme.ui(12), justify=tk.CENTER)
        self.empty_lbl.pack()
        self._section_widgets = [head, self.badge_canvas, self._sep1, det, self._sep2,
                                 path_wrap, self.actions]
        self.clear()

    def _fire(self, callback, *args):
        if callback:
            callback(*args)

    def set_items(self, text):
        """Update the recursive item count once the background scan finishes."""
        if not self.row:
            return
        info = self.rows["Items"]
        info.set(text)
        if not info.row.winfo_manager():
            info.row.pack(fill=tk.X, pady=self.theme.px(3))

    def clear(self):
        self.row = None
        for widget in self._section_widgets:
            widget.pack_forget()
        self.empty.pack(fill=tk.BOTH, expand=True)

    def show(self, row, extra=None):
        """Populate for a result row (dict with name/path/size_text/…)."""
        if not row:
            self.clear()
            return
        self.row = row
        extra = extra or {}
        t = self.theme
        self.empty.pack_forget()

        # re-pack sections in the right order (actions last, pinned bottom)
        head, badge, sep1, det, sep2, path_wrap, actions = self._section_widgets
        head.pack(fill=tk.X, padx=t.px(14), pady=(t.px(14), t.px(6)))
        badge.pack(fill=tk.X, padx=t.px(14))
        sep1.pack(fill=tk.X, padx=t.px(14), pady=t.px(10))
        det.pack(fill=tk.X, padx=t.px(14))
        sep2.pack(fill=tk.X, padx=t.px(14), pady=t.px(10))
        path_wrap.pack(fill=tk.X, padx=t.px(14))
        actions.pack(side=tk.BOTTOM, fill=tk.X, padx=t.px(14), pady=t.px(14))

        is_dir = bool(row.get("is_dir"))
        icon_name, fam = icons.classify_file(row.get("name", ""), is_dir)
        fbg, ffg = t.filetype.get(fam, t.filetype["generic"])
        c = self.tile
        c.delete("all")
        sz = t.preview_tile
        round_rect(c, 0, 0, sz, sz, t.px(10), fill=fbg, outline=fbg, width=1)
        c.create_text(sz / 2, sz / 2, text=icons.glyph(icon_name), font=t.icon(24), fill=ffg)

        self.name_lbl.configure(text=row.get("name", ""))

        # badges: kind family + source
        bc = self.badge_canvas
        bc.delete("all")
        x = t.px(0)
        for text, colours in ((icons.source_label(row.get("source", "local")),
                               t.badge.get(icons.source_family(row.get("source", "local")),
                                           t.badge["generic"])),
                              (icons.kind_label(row.get("name", ""), is_dir),
                               t.filetype.get(fam, t.filetype["generic"]))):
            if not text:
                continue
            font = t.ui(11, medium=True)
            bw = font.measure(text) + t.px(20)
            round_rect(bc, x, t.px(2), x + bw, t.px(23), t.px(11),
                       fill=colours[0], outline=colours[0], width=1)
            bc.create_text(x + bw / 2, t.px(12) + 1, text=text, font=font, fill=colours[1])
            x += bw + t.px(6)

        self.rows["Kind"].set(extra.get("kind") or icons.kind_label(row.get("name", ""), is_dir))
        self.rows["Size"].set(row.get("size_text") or ("—" if is_dir else ""))
        self.rows["Modified"].set(row.get("modified_text") or "—")
        self.rows["Source"].set(icons.source_label(row.get("source", "local")))
        self.rows["Index"].set(row.get("index_name") or "Primary index")
        access = row.get("access_text") or "Not checked"
        access_colour = (t.danger if row.get("access_status") == "unavailable"
                         else t.text_primary)
        self.rows["Access"].set(access, access_colour)
        folder = extra.get("folder") or os.path.dirname(row.get("path", "")) or row.get("path", "")
        self.rows["Folder"].set(folder)
        opens_from = row.get("resolved_path") or ""
        mapped = bool(opens_from and opens_from.casefold() != str(row.get("path", "")).casefold())
        opens_row = self.rows["Opens from"]
        if mapped:
            opens_row.set(opens_from)
            if not opens_row.row.winfo_manager():
                if self.rows["Items"].row.winfo_manager():
                    opens_row.row.pack(fill=tk.X, pady=t.px(3),
                                       before=self.rows["Items"].row)
                else:
                    opens_row.row.pack(fill=tk.X, pady=t.px(3))
        else:
            opens_row.set("—")
            opens_row.row.pack_forget()
        items_row = self.rows["Items"]
        if is_dir:
            items_row.set(extra.get("items") or row.get("_folder_items") or "counting…")
            items_row.row.pack(fill=tk.X, pady=t.px(3))
        else:
            items_row.set("—")
            items_row.row.pack_forget()

        self.path_lbl.configure(text=row.get("path", ""))
        self.btn_open.set_label(text="Open folder" if is_dir else "Open file")
        self.btn_folder.set_label(text="Show folder" if is_dir else "Open folder")
        fav = self.is_favorite(row.get("path", ""))
        self.btn_fav.set_label(icon="star-off" if fav else "star")

    def set_theme(self, theme):
        self.theme = theme
        self.card.set_theme(theme)
        self.heading_bar.configure(bg=theme.surface_base, height=theme.px(70))
        self.heading.configure(bg=theme.surface_base, fg=theme.text_primary,
                               font=theme.ui(14, medium=True))
        self.heading_rule.configure(bg=theme.border)
        for widget in (self.head, self.details, self.path_wrap, self.actions,
                       self.tile, self.name_lbl, self.badge_canvas, self._sep1,
                       self._sep2, self.path_caption, self.path_lbl, self.empty,
                       self.empty_icon, self.empty_lbl):
            try:
                widget.configure(bg=theme.surface_raised)
            except tk.TclError:
                pass
        self.name_lbl.configure(fg=theme.text_primary, font=theme.ui(14, medium=True),
                                wraplength=theme.preview_w - theme.px(88))
        self.badge_canvas.configure(height=theme.px(24))
        self._sep1.configure(bg=theme.border)
        self._sep2.configure(bg=theme.border)
        self.path_caption.configure(fg=theme.text_muted, font=theme.ui(11))
        self.path_lbl.configure(fg=theme.text_primary, font=theme.ui(12),
                                wraplength=theme.preview_w - theme.px(60))
        self.empty_icon.configure(fg=theme.text_muted, font=theme.icon(40))
        self.empty_lbl.configure(fg=theme.text_secondary, font=theme.ui(12))
        for info in self.rows.values():
            info.set_theme(theme)
        for btn in (self.btn_open, self.btn_folder, self.btn_fav):
            btn.set_theme(theme)
        if self.row:
            self.show(self.row)

    def pack(self, **kw):
        self.card.pack(**kw)
        return self

    def pack_forget(self):
        self.card.pack_forget()


# ── Simple row list (search history) ──────────────────────────────────────────

class SimpleList:
    """Scrollable history/activity rows, drawing only the visible viewport."""

    def __init__(self, parent, theme, *, on_activate=None, empty_text="Nothing here yet."):
        self.theme = theme
        self.on_activate = on_activate
        self.empty_text = empty_text
        self.rows = []
        self.hover = None
        self.selected = None
        self.frame = tk.Frame(parent, bg=theme.surface_raised)
        self.canvas = tk.Canvas(self.frame, bg=theme.surface_raised,
                                highlightthickness=0, bd=0, takefocus=1)
        self.vsb = SlimScrollbar(self.frame, theme, command=self._scroll)
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.vsb.pack(side=tk.RIGHT, fill=tk.Y)
        self.canvas.bind("<Configure>", lambda _e: self._draw())
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.canvas.bind("<Motion>", self._motion)
        self.canvas.bind("<Leave>", lambda _e: self._set_hover(None))
        self.canvas.bind("<Button-1>", self._click)
        self.canvas.bind("<Up>", lambda _e: self._move(-1))
        self.canvas.bind("<Down>", lambda _e: self._move(1))
        self.canvas.bind("<Return>", self._activate)
        self.set_rows([])

    def set_rows(self, rows):
        self.rows = list(rows)
        self.hover = None
        self.selected = None
        self.canvas.yview_moveto(0)
        self._draw()

    def _row_height(self):
        return self.theme.px(34)

    def _index_at(self, y):
        i = int(self.canvas.canvasy(y) // self._row_height())
        return i if 0 <= i < len(self.rows) else None

    def _draw(self):
        t = self.theme
        c = self.canvas
        c.delete("all")
        w = c.winfo_width()
        h = c.winfo_height()
        rh = self._row_height()
        c.configure(scrollregion=(0, 0, w, max(h, len(self.rows) * rh)))
        if not self.rows:
            c.create_text(w / 2, t.px(48), text=self.empty_text,
                          fill=t.text_secondary, font=t.ui(12), anchor="n",
                          width=max(1, w - t.px(32)))
            return
        top = c.canvasy(0)
        first = max(0, int(top // rh) - 1)
        last = min(len(self.rows), int((top + h) // rh) + 2)
        for i in range(first, last):
            self._draw_row(i, w, rh)

    @staticmethod
    def _fit(text, font, width):
        text = str(text or "")
        if width <= 0:
            return ""
        if font.measure(text) <= width:
            return text
        ellipsis = "…"
        low, high = 0, len(text)
        while low < high:
            mid = (low + high + 1) // 2
            if font.measure(text[:mid] + ellipsis) <= width:
                low = mid
            else:
                high = mid - 1
        return text[:low] + ellipsis if low else ""

    def _draw_row(self, i, width, rh):
        t = self.theme
        c = self.canvas
        item = self.rows[i]
        y = i * rh
        bg = t.surface_hover if i in (self.hover, self.selected) else t.surface_raised
        c.create_rectangle(0, y, width, y + rh, fill=bg, outline="")
        icon_x = t.px(18)
        title_x = t.px(42)
        right_font = t.ui(11)
        right = str(item.get("right", ""))
        right_w = min(right_font.measure(right), max(0, width // 3))
        right_x = width - t.px(16)
        sub_font = t.ui(11)
        sub = str(item.get("subtitle", ""))
        sub_w = min(sub_font.measure(sub), max(0, width // 3))
        sub_x = right_x - right_w - t.px(16)
        title_w = max(0, sub_x - sub_w - title_x - t.px(16))
        cy = y + rh / 2
        c.create_text(icon_x, cy, text=icons.glyph(item.get("icon", "clock")),
                      fill=t.text_muted, font=t.icon(17))
        c.create_text(title_x, cy, text=self._fit(item.get("title"), t.ui(13), title_w),
                      fill=t.text_primary, font=t.ui(13), anchor="w")
        c.create_text(sub_x, cy, text=self._fit(sub, sub_font, sub_w),
                      fill=t.text_muted, font=sub_font, anchor="e")
        c.create_text(right_x, cy, text=self._fit(right, right_font, right_w),
                      fill=t.text_muted, font=right_font, anchor="e")

    def _scroll(self, *args):
        self.canvas.yview(*args)
        self._draw()

    def _wheel(self, event):
        if event.state & 0x0004:
            return
        self.canvas.yview_scroll(int(-event.delta / 120), "units")
        self._draw()
        return "break"

    def _set_hover(self, index):
        if index != self.hover:
            self.hover = index
            self._draw()

    def _motion(self, event):
        self._set_hover(self._index_at(event.y))

    def _click(self, event):
        self.canvas.focus_set()
        index = self._index_at(event.y)
        if index is not None:
            self.selected = index
            self._activate()

    def _move(self, delta):
        if not self.rows:
            return "break"
        current = self.selected
        if current is None:
            current = -1 if delta > 0 else len(self.rows)
        self.selected = max(0, min(len(self.rows) - 1,
                                   current + delta))
        rh = self._row_height()
        top = self.canvas.canvasy(0)
        height = self.canvas.winfo_height()
        total = max(1, len(self.rows) * rh)
        if self.selected * rh < top:
            self.canvas.yview_moveto(self.selected * rh / total)
        elif (self.selected + 1) * rh > top + height:
            self.canvas.yview_moveto(max(0, ((self.selected + 1) * rh - height)
                                           / total))
        self._draw()
        return "break"

    def _activate(self, _event=None):
        if self.selected is not None and self.on_activate:
            item = self.rows[self.selected]
            self.on_activate(item.get("key", item.get("title")))
        return "break"

    def set_theme(self, theme):
        self.theme = theme
        self.frame.configure(bg=theme.surface_raised)
        self.canvas.configure(bg=theme.surface_raised)
        self.vsb.set_theme(theme)
        self._draw()

    def pack(self, **kw):
        self.frame.pack(**kw)
        return self
