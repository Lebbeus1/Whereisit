"""
Reusable themed widgets for Whereisit — the design system's controls rebuilt
for Tkinter. Everything is drawn on flat canvases so we get the exact Win11
shapes the design calls for (rounded controls, fully-round pills, accent-tint
active states) without gradients, shadows, or native ttk styling getting in the
way. Each widget exposes set_theme() so the whole app can flip light/dark live.
"""
from __future__ import annotations

import tkinter as tk

import icons


# ── Canvas helpers ─────────────────────────────────────────────────────────────

def round_points(x1, y1, x2, y2, r):
    """Corner points for a rounded rectangle drawn as a smoothed polygon."""
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    return [
        x1 + r, y1, x2 - r, y1, x2, y1,
        x2, y1 + r, x2, y2 - r, x2, y2,
        x2 - r, y2, x1 + r, y2, x1, y2,
        x1, y2 - r, x1, y1 + r, x1, y1,
    ]


def round_rect(canvas, x1, y1, x2, y2, r, fill="", outline="", width=1, **kw):
    return canvas.create_polygon(
        round_points(x1, y1, x2, y2, r),
        smooth=True, fill=fill, outline=outline, width=width, **kw
    )


# ── Slim scrollbar ────────────────────────────────────────────────────────────

class SlimScrollbar(tk.Canvas):
    """A narrow scrollbar with a larger hit area and a brightening hover thumb."""

    def __init__(self, parent, theme, command=None, surface="raised"):
        self.theme = theme
        self.command = command
        self.surface = surface
        self.first = 0.0
        self.last = 1.0
        self._hover = False
        self._drag_offset = None
        super().__init__(parent, width=theme.px(12), bd=0, highlightthickness=0,
                         bg=getattr(theme, "surface_" + surface), takefocus=0)
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<MouseWheel>", self._on_wheel)

    def set(self, first, last):
        self.first = max(0.0, min(1.0, float(first)))
        self.last = max(self.first, min(1.0, float(last)))
        self._draw()

    def _thumb_bounds(self):
        fraction = self.last - self.first
        if fraction >= 0.999:
            return None
        margin = self.theme.px(4)
        height = max(0, self.winfo_height() - 2 * margin)
        thumb_h = min(height, max(self.theme.px(28), height * fraction))
        travel = max(0, height - thumb_h)
        top = margin + travel * self.first / max(1e-9, 1 - fraction)
        return top, top + thumb_h, margin, travel, fraction

    def _draw(self):
        self.delete("all")
        bounds = self._thumb_bounds()
        if bounds is None:
            return
        top, bottom, _margin, _travel, _fraction = bounds
        width = self.theme.px(6 if self._hover else 4)
        x = self.winfo_width() / 2
        round_rect(self, x - width / 2, top, x + width / 2, bottom,
                   width / 2, fill=(self.theme.scroll_thumb_hover if self._hover
                                    else self.theme.scroll_thumb), outline="")

    def _on_motion(self, event):
        bounds = self._thumb_bounds()
        hovered = bool(bounds and bounds[0] <= event.y <= bounds[1])
        if hovered != self._hover:
            self._hover = hovered
            self._draw()

    def _on_leave(self, _event):
        self._hover = False
        self._draw()

    def _on_press(self, event):
        bounds = self._thumb_bounds()
        if not bounds or not self.command:
            return
        top, bottom, _margin, _travel, _fraction = bounds
        if top <= event.y <= bottom:
            self._drag_offset = event.y - top
        else:
            self.command("scroll", -1 if event.y < top else 1, "pages")

    def _on_drag(self, event):
        bounds = self._thumb_bounds()
        if self._drag_offset is None or not bounds or not self.command:
            return
        _top, _bottom, margin, travel, fraction = bounds
        if travel:
            first = (event.y - self._drag_offset - margin) / travel * (1 - fraction)
            self.command("moveto", max(0.0, min(1 - fraction, first)))

    def _on_release(self, _event):
        self._drag_offset = None

    def _on_wheel(self, event):
        if self.command:
            self.command("scroll", int(-event.delta / 120), "units")
        return "break"

    def set_theme(self, theme):
        self.theme = theme
        self.configure(width=theme.px(12), bg=getattr(theme, "surface_" + self.surface))
        self._draw()


# ── Tooltip ────────────────────────────────────────────────────────────────────

class Tooltip:
    """Minimal delayed tooltip — restores discoverability of icon-only buttons."""

    def __init__(self, widget, text, theme):
        self.widget = widget
        self.text = text
        self.theme = theme
        self._tip = None
        self._after = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def set_theme(self, theme):
        self.theme = theme
        if self._tip:
            self._tip.configure(bg=theme.border_strong)
            for label in self._tip.winfo_children():
                label.configure(bg=theme.surface_raised, fg=theme.text_primary,
                                font=theme.ui(12))

    def _schedule(self, _e=None):
        self._cancel()
        self._after = self.widget.after(600, self._show)

    def _show(self):
        if self._tip or not self.text:
            return
        t = self.theme
        x = self.widget.winfo_rootx() + self.widget.winfo_width() // 2
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + t.px(4)
        self._tip = tk.Toplevel(self.widget)
        self._tip.wm_overrideredirect(True)
        self._tip.configure(bg=t.border_strong)
        lbl = tk.Label(
            self._tip, text=self.text, bg=t.surface_raised, fg=t.text_primary,
            font=t.ui(12), padx=t.px(8), pady=t.px(3), bd=0,
        )
        lbl.pack(padx=1, pady=1)
        self._tip.update_idletasks()
        w = self._tip.winfo_width()
        self._tip.wm_geometry(f"+{x - w // 2}+{y}")

    def _hide(self, _e=None):
        self._cancel()
        if self._tip:
            self._tip.destroy()
            self._tip = None

    def _cancel(self):
        if self._after:
            self.widget.after_cancel(self._after)
            self._after = None


# ── Button ─────────────────────────────────────────────────────────────────────

class CanvasButton:
    """Flat Win11 button. variant: primary (accent) · secondary (outlined) · ghost."""

    def __init__(self, parent, theme, *, text=None, icon=None, variant="secondary",
                 command=None, tooltip=None, surface="base", min_width=0):
        self.theme = theme
        self.text = text
        self.icon = icon
        self.variant = variant
        self.command = command
        self.surface = surface
        self.min_width = min_width
        self.disabled = False
        self._state = "normal"
        self._active = False       # ghost buttons: the "on" state (e.g. pane toggle)

        self.canvas = tk.Canvas(parent, highlightthickness=0, bd=0, takefocus=0)
        self.canvas.bind("<Enter>", self._on_enter)
        self.canvas.bind("<Leave>", self._on_leave)
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)

        self._tip = Tooltip(self.canvas, tooltip, theme) if tooltip else None
        self._layout()
        self._draw()

    # geometry / layout
    def _behind(self):
        return getattr(self.theme, "surface_" + self.surface)

    def _layout(self):
        t = self.theme
        self.h = t.control_h
        self.icon_only = bool(self.icon and not self.text)
        ifont = t.icon(16)
        tfont = t.ui(12, medium=True)
        if self.icon_only:
            self.w = self.h
        else:
            pad = t.px(12)
            gap = t.px(6)
            iw = ifont.measure(icons.glyph(self.icon)) if self.icon else 0
            tw = tfont.measure(self.text) if self.text else 0
            self.w = pad * 2 + tw + (iw + gap if self.icon else 0)
            if self.min_width:
                self.w = max(self.w, t.px(self.min_width))
        self.canvas.configure(width=self.w, height=self.h, bg=self._behind())

    def _colors(self):
        t, st = self.theme, self._state
        active = st in ("hover", "press")
        if self.variant == "primary":
            fill = t.surface_hover if self.disabled else (t.accent_hover if active else t.accent)
            fg = t.text_muted if self.disabled else t.on_accent
            outline = fill
        elif self.variant == "ghost":
            if self.disabled:
                fill, fg = self._behind(), t.text_muted
            elif self._active:
                fill, fg = t.accent_bg, t.accent_text
            elif active:
                fill, fg = t.surface_hover, t.text_secondary
            else:
                fill, fg = self._behind(), t.text_secondary
            outline = fill
        else:  # secondary
            fill = (t.surface_base if self.disabled
                    else (t.surface_hover if active else t.surface_raised))
            fg = t.text_muted if self.disabled else t.text_primary
            outline = t.border if self.disabled else t.border_strong
        return fill, fg, outline

    def _draw(self):
        t = self.theme
        c = self.canvas
        c.delete("all")
        fill, fg, outline = self._colors()
        b = 1
        round_rect(c, b, b, self.w - b, self.h - b, t.r_control,
                   fill=fill, outline=outline, width=1)
        cy = self.h / 2
        if self.icon_only:
            c.create_text(self.w / 2, cy, text=icons.glyph(self.icon),
                          font=t.icon(16), fill=fg)
        else:
            x = t.px(12)
            if self.icon:
                c.create_text(x, cy, text=icons.glyph(self.icon), font=t.icon(16),
                              fill=fg, anchor="w")
                x += t.icon(16).measure(icons.glyph(self.icon)) + t.px(6)
            c.create_text(x, cy, text=self.text, font=t.ui(12, medium=True),
                          fill=fg, anchor="w")

    # state
    def _on_enter(self, _e):
        if not self.disabled:
            self._state = "hover"
            self._draw()

    def _on_leave(self, _e):
        self._state = "normal"
        self._draw()

    def _on_press(self, _e):
        if not self.disabled:
            self._state = "press"
            self._draw()

    def _on_release(self, e):
        if self.disabled:
            return
        inside = 0 <= e.x <= self.w and 0 <= e.y <= self.h
        self._state = "hover" if inside else "normal"
        self._draw()
        if inside and self.command:
            self.command()

    def set_disabled(self, disabled):
        self.disabled = bool(disabled)
        self._state = "normal"
        self._draw()

    def set_active(self, active):
        """The 'on' state for a ghost button (used by the preview-pane toggle)."""
        self._active = bool(active)
        self._draw()

    def set_label(self, text=None, icon=None, variant=None):
        if text is not None:
            self.text = text
        if icon is not None:
            self.icon = icon
        if variant is not None:
            self.variant = variant
        self._layout()
        self._draw()

    def set_theme(self, theme):
        self.theme = theme
        if self._tip:
            self._tip.set_theme(theme)
        self._layout()
        self._draw()

    # geometry passthroughs
    def pack(self, **kw):
        self.canvas.pack(**kw)
        return self

    def grid(self, **kw):
        self.canvas.grid(**kw)
        return self


# ── Search field (the dominant input) ──────────────────────────────────────────

class SearchField:
    def __init__(self, parent, theme, placeholder="Search by file name…",
                 on_change=None, on_activate=None, surface="base", flat=False):
        self.theme = theme
        self.placeholder = placeholder
        self.on_change = on_change
        self.on_activate = on_activate
        self.surface = surface
        # Flat: the surrounding card already provides the surface, so the field
        # only paints its icon, text and focus underline.
        self.flat = flat
        self._focused = False
        self._placeholder_on = True

        self.canvas = tk.Canvas(parent, highlightthickness=0, bd=0, takefocus=0,
                                height=theme.search_h, bg=getattr(theme, "surface_" + surface))
        self.var = tk.StringVar()
        self.entry = tk.Entry(self.canvas, textvariable=self.var, bd=0,
                              relief=tk.FLAT, justify=tk.LEFT, insertwidth=theme.px(1) + 1)
        self._apply_entry_style()

        self.var.trace_add("write", self._on_write)
        self.entry.bind("<FocusIn>", self._on_focus_in)
        self.entry.bind("<FocusOut>", self._on_focus_out)
        self.entry.bind("<Escape>", lambda _e: self.clear())
        if on_activate:
            self.entry.bind("<Return>", lambda _e: on_activate())

        self.canvas.bind("<Configure>", lambda _e: self._redraw())
        self.canvas.bind("<Button-1>", self._on_canvas_click)
        self._entry_win = None
        self._showing_placeholder()

    # value semantics (placeholder counts as empty)
    @property
    def value(self):
        return "" if self._placeholder_on else self.var.get()

    def set_value(self, text: str):
        """Set the query directly (used when the shell is rebuilt at a new zoom)."""
        if text:
            self._placeholder_on = False
            self._suppress = True
            self.var.set(text)
            self._suppress = False
            self.entry.configure(fg=self.theme.text_primary)
        else:
            self.clear()
        self._redraw()

    def _apply_entry_style(self):
        t = self.theme
        self.entry.configure(
            font=t.ui(16), relief=tk.FLAT, highlightthickness=0,
            bg=getattr(t, "surface_" + self.surface),
            disabledbackground=getattr(t, "surface_" + self.surface),
            fg=t.text_muted if self._placeholder_on else t.text_primary,
            insertbackground=t.text_primary,
        )

    def _showing_placeholder(self):
        # display placeholder text without triggering a real query
        self._placeholder_on = True
        self._suppress = True
        self.var.set(self.placeholder)
        self._suppress = False
        self.entry.configure(fg=self.theme.text_muted)

    def _clear_placeholder(self):
        if self._placeholder_on:
            self._placeholder_on = False
            self._suppress = True
            self.var.set("")
            self._suppress = False
            self.entry.configure(fg=self.theme.text_primary)

    def _on_focus_in(self, _e):
        self._focused = True
        self._clear_placeholder()
        self._redraw()

    def _on_focus_out(self, _e):
        self._focused = False
        if not self.var.get():
            self._showing_placeholder()
        self._redraw()

    def _on_write(self, *_):
        if getattr(self, "_suppress", False):
            return
        if self.on_change:
            self.on_change(self.value)
        self._redraw_clear_only()

    def _on_canvas_click(self, e):
        # clicking the clear glyph clears; clicking elsewhere focuses the entry
        if self._clear_hit(e.x, e.y):
            self.clear()
        else:
            self.entry.focus_set()

    def clear(self):
        self._clear_placeholder()
        self.var.set("")
        self.entry.focus_set()

    def focus(self):
        self.entry.focus_set()

    # drawing
    def _clear_hit(self, x, y):
        if not self._clear_box:
            return False
        x0, y0, x1, y1 = self._clear_box
        return x0 <= x <= x1 and y0 <= y <= y1

    _clear_box = None

    def _redraw(self):
        t = self.theme
        c = self.canvas
        # delete only the decoration; the embedded Entry window must survive
        c.delete("deco")
        w = c.winfo_width()
        # Draw to the canvas we actually have: a themed height can exceed the
        # laid-out canvas at some scales, which used to clip the bottom border.
        h = c.winfo_height()
        if h <= 1:
            h = t.search_h
        if w <= 1:
            self.canvas.after(16, self._redraw)
            return
        if self._entry_win is not None:
            # keep the embedded Entry clear of the border on every scale
            c.itemconfigure(self._entry_win, height=int(h - 2 * t.px(6)))
        border = t.accent if self._focused else t.border_strong
        fill = getattr(t, "surface_" + self.surface)
        if not self.flat:
            inset = t.px(2) if self._focused else 1
            round_rect(c, inset, inset, w - inset, h - inset, t.r_input,
                       fill=fill, outline=border,
                       width=t.px(2) if self._focused else 1, tags="deco")
        # search glyph
        icon_color = t.accent_text if self._focused else t.text_muted
        lx = t.px(14)
        c.create_text(lx, h / 2, text=icons.glyph("search"), font=t.icon(18),
                      fill=icon_color, anchor="w", tags="deco")
        entry_x = lx + t.icon(18).measure(icons.glyph("search")) + t.px(10)
        # clear glyph (only when there's a real query)
        has_text = bool(self.value)
        right = w - t.px(14)
        self._clear_box = None
        if has_text:
            cg = icons.glyph("x")
            cw = t.icon(16).measure(cg)
            cx = w - t.px(14) - cw
            c.create_text(cx, h / 2, text=cg, font=t.icon(16),
                          fill=t.text_muted, anchor="w", tags="deco")
            self._clear_box = (cx - t.px(4), h / 2 - t.px(11), cx + cw + t.px(4), h / 2 + t.px(11))
            right = cx - t.px(8)
        # place the entry
        entry_w = max(t.px(20), right - entry_x)
        self.entry.configure(bg=fill)
        if self._entry_win is None:
            self._entry_win = c.create_window(entry_x, h / 2, window=self.entry,
                                              anchor="w", width=entry_w, height=h - t.px(12))
        else:
            c.coords(self._entry_win, entry_x, h / 2)
            c.itemconfigure(self._entry_win, width=entry_w, height=h - t.px(12))
        # keep the decoration beneath the embedded entry so text stays visible
        c.tag_lower("deco")

    def _redraw_clear_only(self):
        # value changed: clear-button visibility may change → full redraw is fine/cheap
        self._redraw()

    def set_theme(self, theme):
        self.theme = theme
        self.canvas.configure(bg=getattr(theme, "surface_" + self.surface),
                              height=theme.search_h)
        self._apply_entry_style()
        self._redraw()

    def pack(self, **kw):
        self.canvas.pack(**kw)
        return self


# ── Context menu (flat, accent-tint hover) ─────────────────────────────────────

class ContextMenu:
    """A flat floating menu. items: list of dicts {label, icon, command} or {'separator': True}."""

    def __init__(self, master, theme):
        self.master = master
        self.theme = theme
        self.top = None

    def set_theme(self, theme):
        self.theme = theme

    def show(self, x, y, items):
        self.close()
        t = self.theme
        self.top = tk.Toplevel(self.master)
        self.top.wm_overrideredirect(True)
        self.top.configure(bg=t.border_strong)
        body = tk.Frame(self.top, bg=t.surface_raised)
        body.pack(padx=1, pady=1)
        inner = tk.Frame(body, bg=t.surface_raised)
        inner.pack(padx=t.px(4), pady=t.px(4), fill=tk.X)
        for item in items:
            if item.get("separator"):
                sep = tk.Frame(inner, bg=t.border, height=1)
                sep.pack(fill=tk.X, padx=t.px(6), pady=t.px(4))
            else:
                self._make_item(inner, item)
        self.top.update_idletasks()
        self.top.wm_geometry(f"+{x}+{y}")
        self.top.bind("<FocusOut>", lambda _e: self.close())
        self.top.bind("<Escape>", lambda _e: self.close())
        self.top.focus_set()
        self._grab = self.top.bind("<Button-1>", self._maybe_close_outside, add="+")

    def _make_item(self, parent, item):
        t = self.theme
        row = tk.Frame(parent, bg=t.surface_raised, cursor="arrow")
        row.pack(fill=tk.X)
        icon_lbl = None
        if "icon" in item:
            icon_lbl = tk.Label(row, text=icons.glyph(item["icon"]), font=t.icon(15),
                                bg=t.surface_raised, fg=t.text_secondary)
            icon_lbl.pack(side=tk.LEFT, padx=(t.px(10), 0), pady=t.px(6))
        text_lbl = tk.Label(row, text=item["label"], font=t.ui(12),
                            bg=t.surface_raised, fg=t.text_primary, anchor="w")
        text_lbl.pack(side=tk.LEFT, padx=(t.px(8), t.px(14)), pady=t.px(6))
        widgets = [row, text_lbl] + ([icon_lbl] if icon_lbl else [])

        def on_enter(_e):
            for w in (row, text_lbl):
                w.configure(bg=t.accent_bg)
            text_lbl.configure(fg=t.accent_text)
            if icon_lbl:
                icon_lbl.configure(bg=t.accent_bg, fg=t.accent_text)

        def on_leave(_e):
            for w in (row, text_lbl):
                w.configure(bg=t.surface_raised)
            text_lbl.configure(fg=t.text_primary)
            if icon_lbl:
                icon_lbl.configure(bg=t.surface_raised, fg=t.text_secondary)

        def on_click(_e):
            cmd = item.get("command")
            self.close()
            if cmd:
                cmd()

        for w in widgets:
            w.bind("<Enter>", on_enter)
            w.bind("<Leave>", on_leave)
            w.bind("<Button-1>", on_click)

    def _maybe_close_outside(self, _e):
        return None

    def close(self):
        if self.top:
            self.top.destroy()
            self.top = None


# ── Checkbox ───────────────────────────────────────────────────────────────────

class Checkbox:
    def __init__(self, parent, theme, text, checked=False, command=None, surface="base"):
        self.theme = theme
        self.text = text
        self.checked = checked
        self.command = command
        self.surface = surface
        self._hover = False
        bg = getattr(theme, "surface_" + surface)
        self.frame = tk.Frame(parent, bg=bg, cursor="arrow")
        sz = theme.px(16)
        self.box = tk.Canvas(self.frame, width=sz, height=sz, highlightthickness=0, bd=0, bg=bg)
        self.box.pack(side=tk.LEFT)
        self.label = tk.Label(self.frame, text=text, bg=bg, fg=theme.text_primary,
                              font=theme.ui(13))
        self.label.pack(side=tk.LEFT, padx=(theme.px(6), 0))
        for w in (self.frame, self.box, self.label):
            w.bind("<Button-1>", self._toggle)
            w.bind("<Enter>", self._enter)
            w.bind("<Leave>", self._leave)
        self._draw()

    def _draw(self):
        t = self.theme
        c = self.box
        c.delete("all")
        sz = t.px(16)
        brd = t.accent if (self.checked or self._hover) else t.border_strong
        fill = t.accent if self.checked else t.surface_raised
        round_rect(c, 1, 1, sz - 1, sz - 1, t.px(4), fill=fill, outline=brd, width=1)
        if self.checked:
            c.create_text(sz / 2, sz / 2, text="✓", fill=t.on_accent, font=t.ui(11, medium=True))

    def _toggle(self, _e):
        self.checked = not self.checked
        self._draw()
        if self.command:
            self.command(self.checked)

    def _enter(self, _e):
        self._hover = True
        self._draw()

    def _leave(self, _e):
        self._hover = False
        self._draw()

    def set_theme(self, theme):
        self.theme = theme
        bg = getattr(theme, "surface_" + self.surface)
        self.frame.configure(bg=bg)
        self.box.configure(bg=bg)
        self.label.configure(bg=bg, fg=theme.text_primary, font=theme.ui(13))
        self._draw()

    def pack(self, **kw):
        self.frame.pack(**kw)
        return self


# ── Marching progress bar (indexing) ───────────────────────────────────────────

class ProgressBar:
    def __init__(self, parent, theme, width=120, surface="sunken"):
        self.theme = theme
        self.width = width
        self.surface = surface
        self._pos = -0.35
        self._running = False
        self._after = None
        self.h = theme.px(14)
        self.canvas = tk.Canvas(parent, width=theme.px(width), height=self.h,
                                highlightthickness=0, bd=0, bg=getattr(theme, "surface_" + surface))
        self._draw()

    def _draw(self):
        t = self.theme
        c = self.canvas
        c.delete("all")
        w = t.px(self.width)
        round_rect(c, 1, 1, w - 1, self.h - 1, t.r_control,
                   fill=t.surface_raised, outline=t.border_strong, width=1)
        if self._running:
            block = w * 0.35
            x0 = self._pos * w
            x1 = x0 + block
            x0 = max(2, x0)
            x1 = min(w - 2, x1)
            if x1 > x0:
                round_rect(c, x0, 2, x1, self.h - 2, t.px(3),
                           fill=t.accent, outline=t.accent, width=1)

    def start(self):
        if self._running:
            return
        self._running = True
        self._tick()

    def _tick(self):
        self._pos += 0.03
        if self._pos > 1.0:
            self._pos = -0.35
        self._draw()
        if self._running:
            self._after = self.canvas.after(33, self._tick)

    def stop(self):
        self._running = False
        if self._after:
            self.canvas.after_cancel(self._after)
            self._after = None
        self._draw()

    def set_theme(self, theme):
        self.theme = theme
        self.h = theme.px(14)
        self.canvas.configure(bg=getattr(theme, "surface_" + self.surface),
                              width=theme.px(self.width), height=self.h)
        self._draw()

    def pack(self, **kw):
        self.canvas.pack(**kw)
        return self

    def pack_forget(self):
        self.canvas.pack_forget()
