r"""
Theme system for Whereisit — the visual foundation of the design system.

Mirrors the design tokens (tokens/colors.css, typography.css, spacing.css):
  · Warm paper surfaces with a graphite action colour, fine rules, and a
    restrained selection wash.
  · The accent drives every active / selected / interactive state. Warm light and
    inverse graphite palettes share the same layout and type system.
  · The interface zoom (Ctrl + wheel) is persisted to
    %USERPROFILE%\.whereisit\prefs.json.
  · Interface data uses the UI face, with alignment for numeric columns.
  · Fluent surfaces — cards on a soft page background, hairline separators,
    and a stacked-shadow helper (see widgets.soft_shadow).

A single Theme instance carries the resolved palette, the graphite selection
wash, the Segoe UI fonts and the pixel metrics, so the rest
of the UI never touches a raw hex value or magic number. Tk's own named fonts
are pointed at the same scale by apply_named_fonts(), for widgets that take no
explicit font.
"""
from __future__ import annotations

import json
import os

import tkinter.font as tkfont

PREFS_DIR = os.environ.get("WHEREISIT_DATA_DIR") or os.path.join(
    os.path.expanduser("~"), ".whereisit"
)
PREFS_PATH = os.path.join(PREFS_DIR, "prefs.json")

ACCENT_FALLBACK = "#343A40"
THEME_MODES = ("light", "dark")

# ── The app's typefaces (change the font family here, once) ────────────────────
UI_FAMILY = "Segoe UI"
# Tk has no 500 weight, so the Win11 "medium" level uses Segoe UI Semibold.
UI_FAMILY_MEDIUM = "Segoe UI Semibold"


# ── Color math (CSS color-mix in srgb = per-channel linear lerp) ───────────────

def _rgb(hex_str: str) -> tuple[int, int, int]:
    h = hex_str.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _hex(rgb: tuple[float, float, float]) -> str:
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(c))) for c in rgb)


def mix(a: str, b: str, t: float) -> str:
    """Blend `t` parts of `a` with `(1 - t)` parts of `b` (CSS color-mix, srgb)."""
    ra, ga, ba = _rgb(a)
    rb, gb, bb = _rgb(b)
    return _hex((ra * t + rb * (1 - t), ga * t + gb * (1 - t), ba * t + bb * (1 - t)))


def luminance(hex_str: str) -> float:
    """Relative luminance (WCAG): 0 = black, 1 = white."""

    def channel(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(c / 255) for c in _rgb(hex_str))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ink_on(background: str, light: str = "#ffffff", dark: str = "#101014") -> str:
    """Readable ink for text on `background` — chosen by luminance.

    A hard-coded white ink fails on light accents (Windows' yellow theme made the
    primary button unreadable), so the choice is always derived.
    """
    return dark if luminance(background) > 0.42 else light


# ── Preference persistence (prefs.json, per 11_DESIGN_SYSTEM.md) ──────────────────

def _read_prefs() -> dict:
    try:
        with open(PREFS_PATH, encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_prefs(data: dict) -> None:
    try:
        os.makedirs(PREFS_DIR, exist_ok=True)
        with open(PREFS_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception:
        pass


def get_theme_pref() -> str:
    mode = _read_prefs().get("theme", "light")
    return mode if mode in THEME_MODES else "light"


def get_pref(key: str, default=None):
    """Any other persisted UI preference (sidebar view, preview pane state, …)."""
    return _read_prefs().get(key, default)


def set_pref(key: str, value) -> None:
    data = _read_prefs()
    data[key] = value
    _write_prefs(data)


# ── Graphite Archive palettes ────────────────────────────────────────────────

_PALETTE = {
    "light": {
        "surface_base":   "#f3f2ef",
        "surface_raised": "#ffffff",
        "surface_sunken": "#ebebe9",
        "surface_muted":  "#ebebe9",
        "surface_hover":  "#e5e5e3",
        "border":         "#d8d8d5",
        "border_strong":  "#b7b9b9",
        "text_primary":   "#292c30",
        "text_secondary": "#555b61",
        "text_muted":     "#626970",
        "danger":         "#a2473b",
        "shadow":         "#b7b9b9",
    },
    "dark": {
        "surface_base":   "#181818",
        "surface_raised": "#222222",
        "surface_sunken": "#1d1d1d",
        "surface_muted":  "#2b2b2b",
        "surface_hover":  "#333333",
        "border":         "#414141",
        "border_strong":  "#7b7b7b",
        "text_primary":   "#f3f2ef",
        "text_secondary": "#d4d3cf",
        "text_muted":     "#b5b4b0",
        "danger":         "#dc8c80",
        "shadow":         "#000000",
    },
}

# Graphite actions invert with the surface so primary controls remain legible.
APP_ACCENT = {"light": "#343a40", "dark": "#d4d3cf"}

# Source-badge hue families — FIXED semantics (bg, text) per light/dark.
_BADGE = {
    "local":    {"light": ("#e8eaec", "#4b555e"), "dark": ("#343434", "#d4d3cf")},
    "network":  {"light": ("#f2ebdc", "#80643a"), "dark": ("#433a2c", "#e3c89b")},
    "onedrive": {"light": ("#ece8ef", "#6c5d72"), "dark": ("#3d3641", "#d6c7dc")},
    "generic":  {"light": ("#ebebe9", "#555b61"), "dark": ("#2b2b2b", "#d4d3cf")},
}

# File-type icon hue families — semantic (light fill + matching glyph color).
_FILETYPE = {
    "doc":     {"light": ("#ebebe9", "#555b61"), "dark": ("#2b2b2b", "#d4d3cf")},
    "sheet":   {"light": ("#e8eaec", "#4b555e"), "dark": ("#343434", "#d4d3cf")},
    "pdf":     {"light": ("#f3e6e1", "#914f43"), "dark": ("#49322f", "#e6aea2")},
    "slide":   {"light": ("#ece8ef", "#6c5d72"), "dark": ("#3d3641", "#d6c7dc")},
    "visio":   {"light": ("#e8eaec", "#4b555e"), "dark": ("#343434", "#d4d3cf")},
    "archive": {"light": ("#ebebe9", "#555b61"), "dark": ("#2b2b2b", "#d4d3cf")},
    "folder":  {"light": ("#f2ebdc", "#80643a"), "dark": ("#433a2c", "#e3c89b")},
    "image":   {"light": ("#e8eaec", "#4b555e"), "dark": ("#343434", "#d4d3cf")},
    "code":    {"light": ("#ebebe9", "#555b61"), "dark": ("#2b2b2b", "#d4d3cf")},
    "generic": {"light": ("#ebebe9", "#555b61"), "dark": ("#2b2b2b", "#d4d3cf")},
}


# ── Theme ──────────────────────────────────────────────────────────────────────

class Theme:
    """A resolved, ready-to-paint palette + fonts + metrics for one mode."""

    def __init__(self, mode: str, accent: str, scale: float = 1.0):
        self.mode = mode if mode in ("light", "dark") else "light"
        self.accent = accent or ACCENT_FALLBACK
        self.scale = scale
        self._font_cache: dict = {}

        # Neutral surfaces + text
        pal = _PALETTE[self.mode]
        for key, value in pal.items():
            setattr(self, key, value)

        # Accent + the stable tint formula (tokens/colors.css)
        self.on_accent = ink_on(self.accent)
        self.accent_bg = "#e5e7e8" if self.mode == "light" else "#393939"
        self.accent_brd = "#858d95" if self.mode == "light" else self.border_strong
        if self.mode == "light":
            self.accent_text = "#272c31"
            self.accent_hover = "#272c31"
        else:
            self.accent_text = mix(self.accent, "#ffffff", 0.55)
            self.accent_hover = mix(self.accent, "#ffffff", 0.90)

        self.close_hover = "#e81123"

        self.badge = {k: v[self.mode] for k, v in _BADGE.items()}
        self.filetype = {k: v[self.mode] for k, v in _FILETYPE.items()}

        # Tints from the concept: hover and selection share one accent tint
        # (primary/10), badges sit on the muted fill, matches at 25 %.
        self.row_hover = self.surface_hover
        self.row_sel = self.accent_bg
        self.pill_bg = self.surface_muted
        self.pill_border = self.border
        self.pill_fg = self.text_muted
        self.match_wash = "#d9dcdf" if self.mode == "light" else self.surface_hover
        self.column_rule = mix(self.border, self.surface_raised, 0.55)
        self.scroll_thumb = "#b9bbb9" if self.mode == "light" else "#414141"
        self.scroll_thumb_hover = "#8d9292" if self.mode == "light" else "#707070"

        # Card shadow: layered toward the page background so the stack reads as a
        # soft shadow without alpha (Tk has no alpha channel).
        self.shadow_layers = tuple(mix(self.shadow, self.surface_base, t)
                                   for t in (0.20, 0.32, 0.48))

        # Pixel metrics (tokens/spacing.css), DPI-scaled
        self.pad = self.px(16)          # one shared horizontal padding
        self.gap = self.px(8)
        self.control_h = self.px(32)
        self.search_h = self.px(46)
        self.row_h = self.px(37)        # compact, report-like rows
        self.head_h = self.px(34)
        self.tile = self.px(28)
        self.preview_tile = self.px(46)
        self.nav_h = self.px(37)
        self.sidebar_w = self.px(224)
        self.preview_w = self.px(288)
        self.r_control = self.px(10)
        self.r_input = self.px(10)
        self.r_icon = self.px(8)
        self.r_card = self.px(12)
        self.r_overlay = self.px(8)
        self.shadow_spread = self.px(3)

    # -- helpers ---------------------------------------------------------------

    def px(self, v: float) -> int:
        return max(1, round(v * self.scale))

    def _font(self, family: str, px: int, weight: str = "normal") -> tkfont.Font:
        key = (family, px, weight)
        f = self._font_cache.get(key)
        if f is None:
            f = tkfont.Font(family=family, size=-self.px(px), weight=weight)
            self._font_cache[key] = f
        return f

    def ui(self, px: int = 14, medium: bool = False) -> tkfont.Font:
        # Win11 medium weight ≈ Segoe UI Semibold (Tk has no 500); regular otherwise.
        return self._font(UI_FAMILY_MEDIUM if medium else UI_FAMILY, px)

    def icon(self, px: int = 16) -> tkfont.Font:
        return self._font("tabler-icons", px)


def build_theme(pref: str | None = None, scale: float = 1.0) -> Theme:
    """Resolve the saved light or inverse graphite appearance."""
    mode = pref if pref in THEME_MODES else get_theme_pref()
    return Theme(mode, APP_ACCENT[mode], scale)


# ── Tk's named fonts — the same type scale for widgets that set no font ────────

# A widget that takes no explicit font (the ttk tree in Settings, Tk's own
# dialogs, any bare tk widget) draws with a *named* font. Left alone those are
# the interpreter's defaults — Segoe UI and Courier New at **point** sizes —
# which follow the display DPI but ignore the interface zoom, so at any zoom
# other than 100 % the Settings rows stay put while their headings scale, and
# the fixed font is Courier New rather than the app's UI face.
# Configure them from the theme in the same pixel scale as everything else, and
# re-apply whenever a theme is built (see WhereIsItApp._set_zoom).
NAMED_UI_FONTS = ("TkDefaultFont", "TkTextFont", "TkHeadingFont", "TkMenuFont",
                  "TkIconFont", "TkTooltipFont")


def apply_named_fonts(t: Theme, ui_px: int = 12, mono_px: int = 12) -> None:
    """Point Tk's named fonts at the app's families and pixel scale.

    Sizes are negative (pixels), matching Theme._font, so these widgets scale
    with the display DPI and with the Ctrl+wheel interface zoom. The default
    12 px is the app's secondary level — the same size the Settings tree
    headings and metadata use.
    """
    for name in NAMED_UI_FONTS:
        try:
            tkfont.nametofont(name).configure(family=UI_FAMILY, size=-t.px(ui_px))
        except Exception:
            pass
    try:
        tkfont.nametofont("TkFixedFont").configure(family=UI_FAMILY,
                                                  size=-t.px(mono_px))
    except Exception:
        pass


# ── Interface zoom (Ctrl + mouse wheel, Ctrl +/−/0) ───────────────────────────

ZOOM_MIN, ZOOM_MAX, ZOOM_STEP = 0.6, 2.0, 0.1
ZOOM_DEFAULT = 1.0


def clamp_zoom(value) -> float:
    """Snap a zoom factor to the 10 % ladder and keep it inside the allowed range."""
    try:
        z = float(value)
    except (TypeError, ValueError):
        z = ZOOM_DEFAULT
    z = round(round(z / ZOOM_STEP) * ZOOM_STEP, 2)
    return max(ZOOM_MIN, min(ZOOM_MAX, z))


def get_zoom() -> float:
    """The persisted interface zoom (1.0 = 100 %)."""
    return clamp_zoom(_read_prefs().get("zoom", ZOOM_DEFAULT))


def set_zoom(value) -> float:
    """Persist a zoom factor and return the value actually stored."""
    z = clamp_zoom(value)
    data = _read_prefs()
    data["zoom"] = z
    _write_prefs(data)
    return z
