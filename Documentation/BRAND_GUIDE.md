# Whereisit — branding and art direction pack

**Direction:** Graphite Archive
**Status:** lowercase wordmark and graphite interface implemented; Slash + dot mark selected
**Companion visual board:** [brand-direction.html](brand-direction.html)

## The idea

Whereisit helps people recover a known record from a complicated collection of
local and shared folders. It should feel calm, capable, and precise: closer to a
well-organised records desk than a developer console or a bright cloud dashboard.

**Brand promise:** Find the right record, with its context, without friction.  
**Personality:** considered, trustworthy, useful, quietly confident.  
**Visual shorthand:** warm paper, layered graphite, clear sans-serif type,
fine rules, and deliberate whitespace.

The product name is **Whereisit** in prose. The wordmark is lowercase
**whereisit** in brand materials. **Graphite Archive** is an art direction
label, not a proposed product rename. Technical identifiers and existing file
names can retain their current casing. The main window has no separate title-bar
strip; the sidebar has a compact mark and wordmark above navigation. A short supporting line for onboarding or
an About screen is **“Find the file. Keep the context.”**

## What changed in the app

The Tkinter app now uses the graphite and warm-paper palette across navigation,
search, results, preview, settings, and status. Search and metadata use Segoe UI.
The search field, compact result rows, sentence-case headers, flatter preview,
and location empty state follow the board. The sidebar's brand row uses the
Slash + dot mark with the collapse control at its right edge. The Windows icon
uses the same warm off-white first stroke and dot as the dark appearance text.

The Windows main window draws its controls inside the app header. Its standard
window styles remain in place for snapping, resizing, maximising, taskbar and
keyboard behaviour. Dialogs retain their native captions.

## Colour system

Use colour to show focus, selection, status, and source. Keep most of the window
neutral. All hex values below are sRGB targets for the light appearance. The inverse graphite appearance uses the user's `#181818` neutral charcoal reference for its canvas, `#222222` raised surfaces, `#F3F2EF` primary text, and `#D4D3CF` action fill. It is available from the header's appearance button or `Ctrl+T`; the choice persists.

| Token | Hex | Use |
|---|---|---|
| `canvas` | `#F3F2EF` | Main page; warm off-white |
| `surface` | `#FFFFFF` | Search, results, and preview surfaces |
| `surface_subtle` | `#EBEBE9` | Sidebar and quiet control backgrounds |
| `surface_hover` | `#E5E5E3` | Neutral row hover |
| `line` | `#D8D8D5` | Rules and default borders |
| `line_strong` | `#B7B9B9` | Input borders and stronger divisions |
| `ink` | `#292C30` | Primary text |
| `ink_secondary` | `#555B61` | Secondary text |
| `ink_muted` | `#626970` | Placeholder and metadata, on `surface` |
| `accent` | `#343A40` | Primary action, focus, selected icon |
| `accent_hover` | `#272C31` | Pressed and hovered primary action |
| `accent_soft` | `#E5E7E8` | Selected row, active navigation, match wash |
| `accent_line` | `#858D95` | Focus and active border |
| `danger` | `#A2473B` | Destructive actions and errors only |

On `surface`, primary ink is **14.0:1**, secondary ink **6.9:1**, and muted ink
**5.6:1**. White text on `accent` is **11.5:1**. Graphite text on `accent_soft`
is **9.3:1**. The focus border is **3.4:1** against white. These measured
pairings meet WCAG AA for normal text and non-text focus contrast. Keep focus
visible with a 2 px accent outline or border and a distinct shape or weight.

### Semantic colours

Source and file kind should remain distinguishable, but never compete with a
result name. Use a small glyph or badge plus a label, with a pale wash:

| Meaning | Wash | Ink |
|---|---|---|
| Local | `#E8EAEC` | `#4B555E` |
| Network | `#F2EBDC` | `#80643A` |
| OneDrive / synced | `#ECE8EF` | `#6C5D72` |
| PDF / destructive cue | `#F3E6E1` | `#914F43` |
| Neutral file | `#EBEBE9` | `#555B61` |

Sage and blue should not return as brand accents for documents, links, hover,
or focus. File kind can use a quiet semantic hue where recognition materially
helps. The document and spreadsheet glyphs in the board use graphite so the
search result list does not become a row of competing category colours.

## Typography

**One family across the app:** Segoe UI with the Windows sans-serif fallback.
This keeps the app native and avoids an external font dependency. Use regular,
semibold, and bold sparingly.

| Role | Size at 100% | Weight | Notes |
|---|---:|---:|---|
| View title | 21 px | Semibold | One title per view |
| Search text | 16 px | Regular | Sans-serif; no mono anywhere in the field |
| Result name | 14 px | Semibold | First thing to scan |
| Body / controls | 13 px | Regular or semibold | Sentence case |
| Metadata / path | 12 px | Regular | Sans-serif, tabular digits for numbers |
| Section label | 11 px | Semibold | Sentence case, no wide tracking |

Paths should remain selectable and copyable. Use the same sans-serif family for
paths, dates, sizes, counts, and status. Use `tnum` tabular figures or right
alignment for numeric columns rather than monospace. Preserve path tail elision
and show the full path in a tooltip or preview. The Tabler icon font remains for
icons only.

## Logo and graphic language

The daily application workspace shows a compact logo and wordmark above sidebar navigation. The
identity board uses **Slash + dot**, direction E from the [Subframe logo directions](https://app.subframe.com/48bd550a8784/design/d0903679-1a4a-4377-93c2-235099fe9e84/edit):
two leaning slabs and a dot suggesting a path to the answer. Use the graphite
and grey vector on light backgrounds and its warm-paper reversal on dark backgrounds. The wordmark
is **whereisit** in lowercase sans-serif, with no mixed capitals or acronym.
The transparent identity vectors are `assets/brand/mark-source.svg` and
`assets/brand/mark-reversed.svg`. The Windows app icon uses the same symbol
without a tile or outline, in neutral grays for visibility on light and dark
taskbars. Its vector is `assets/brand/app-icon-source.svg`.
`tools/render_app_icon.py` exports the mark and app-icon PNG sizes and
`assets/icon.ico`; the window uses `app-icon-256.png`. At 16 px, check that the
slabs remain distinct and the dot remains round. Use the full wordmark where
there is enough room.

Use outline icons with consistent stroke weight. No blue gradients, glow,
glassmorphism, large illustrations, or decorative search imagery. If onboarding
needs a graphic, use a simple line drawing of nested folders and one highlighted
record. Product screens should let names and locations carry the visual weight.

## Screen direction

1. **Search is the focal point.** Give the search field a clean surface, 44–48 px
   logical height, sans-serif text, 12–14 px side padding, and a quiet border. A
   2 px graphite focus ring is enough; remove the bright accent underline.
2. **Results read like records.** Use compact, single-line rows of about 37 px
   at 100% zoom so more files remain visible. Put name and parent folder first,
   followed by Type, Size, Modified, and Source. Keep column headers sentence
   case. Use restrained icons, thin dividers, neutral hover, and graphite selection.
   Match highlighting should be a soft grey wash, never a solid block behind
   characters.
3. **Metadata has its own place.** Remove the second line under each result name
   (for example “Network · PDF document”). Type and Source already have columns;
   the preview can provide fuller detail. No low-contrast mono microcopy. Make
   count, source, modified date, and status readable without competing with the
   name. Keep the index summary and search hint in a slim status row near the
   bottom window edge, with roughly 12 px of bottom inset, even when the result
   list is short.
4. **Brand and navigation.** Place the compact mark and lowercase wordmark above
   Search, with the collapse chevron at the right of that row. The active
   view gets a pale graphite fill and strong text. Inactive items use graphite text
   on a warm neutral sidebar. Avoid large active bars and heavily tinted panels.
5. **Preview supports decisions.** Show the selected name, source, full location,
   and the primary “Open file” action clearly. Avoid stacking many cards inside
   the preview pane.
6. **Window controls belong to the app header.** Remove the empty title-bar
   strip. Put minimise, maximise, and close at the far right of the 66 px
   search/preview header, in 46 × 38 px hit areas that align with the search
   field. Anchor them to the window rather than the optional preview pane so
   they remain available when preview is hidden. The header uses the main canvas
   colour (`#F3F2EF`). Do not show the app name in this row. The HTML board
   shows the intended visual placement.
   The Tk implementation uses a custom Windows frame and app-drawn controls.
   Preserve dragging, resizing, maximising, snapping, keyboard access and DPI
   behaviour when changing it.

The implementation follows Microsoft's [custom DWM frame guidance](https://learn.microsoft.com/en-us/windows/win32/dwm/customframe): it replaces the non-client layout, hit-tests resize edges and uses the native move operation for dragging. The mockup remains the visual target for the surrounding layout.

Use an 8 px spacing rhythm with 16–24 px section padding, 8–12 px corner radii,
and one subtle elevation level for a main surface. Use rules to organise dense
data. Animation should be limited to 120–180 ms hover/focus feedback; do not
animate result lists during typing.

## Voice and copy

Use direct language about files and locations. Be specific about the result of
an action. Prefer “Add a folder”, “Index now”, “Open file”, “Open containing
folder”, and “Copy path”. An empty search state can say: **“Start with a file
name, project, or keyword.”** An empty result state can say: **“No matching
files. Try fewer words or check the indexed folders.”** Errors should say what
failed and what the user can do next.

Avoid playful language, jargon such as “query”, and statements implying that
Whereisit reads file contents. It searches indexed file and folder metadata.

## Implementation map

The lowercase identity and selected Slash + dot mark are in the local
assets. The interface uses these code touchpoints:

| Area | Current source | Required change |
|---|---|---|
| Core palette and accent | `theme.py` (`_PALETTE`, `APP_ACCENT`) | Replace blue/cool tokens; review derived tints and contrast |
| UI family | `theme.py` (`UI_FAMILY`, named fonts) | Keep Segoe UI across interface text and metadata |
| Search input | `widgets.py` (`SearchField`) | Use `theme.ui(16)`; replace accent underline with clear focus ring |
| Result rows and headers | `results_list.py` | Keep compact single-line rows; sans-serif metadata; neutral hover; subdued selection and match wash |
| Header, count, status | `main.py` | Remove mono font calls for UI copy and data; anchor the status row near the bottom edge |
| Window frame and controls | `window_frame.py`, `main.py` | App-drawn controls integrated into the header; retain native window styles and a standard-frame fallback |
| Sidebar and preview | `fluent.py` | Keep the compact brand row above navigation, with its collapse control at the right |
| Add folder / Index now actions | `main.py` (`_build_header`) | Keep primary actions in the app header |
| Brand files | `assets/brand`, `assets/icon.ico` | Slash + dot vector and exports updated; verify in the packaged app |
| Existing design rules | `Documentation/DESIGN_SYSTEM.md` | Update rules when this direction is adopted |

## Review criteria

- At normal zoom, the search field reads as the clearest action and contains no
  monospace characters, including the placeholder.
- No prominent blue remains in navigation, controls, hover, selection, result
  highlighting, document icons, or the brand mark.
- The sidebar shows one compact logo and wordmark above Search.
- There is no separate empty title-bar strip or visible app name. Minimise,
  maximise, and close align within the top app header and remain usable.
- Names remain the strongest text in the results list; paths, dates, and counts
  are readable and do not look like code.
- Each result has one text line; Type and Source are visible in their own columns
  at normal desktop width, and the row height is about 37 px at 100% zoom.
- With a short result list, the status text stays near the bottom window edge
  rather than immediately below the last result.
- A keyboard user can always see focus; selected state is visible without relying
  on colour alone.
- Long names and paths still truncate gracefully, with the full path available.
- The screen remains useful at the current compact desktop sizes and at 200% UI
  zoom; no content clips in the 224 px sidebar or 288 px preview pane.

## Decisions to make after review

The visual board shows the selected lowercase wordmark, the Slash + dot mark,
and the implemented graphite interface treatment. Test the route in
the real desktop app. If the
graphite action feels too heavy in Tk rendering, adjust its weight or
surrounding whitespace before introducing another brand colour.

## Resize interactions (0.1.20)

The restored main window exposes native resizing on every edge and corner,
including where child widgets cover the custom frame. Resize surfaces use the
base surface colour, follow UI scale and disappear when maximized.

Every ResultsList instance uses the same column-width preview: horizontal
resize cursor, a high-contrast vertical guide through header and rows, and a
pixel-width tooltip. Keep rows still during preview; apply and save on release.
Escape cancels, and double-click restores the column default. The guide and
committed boundary must agree at supported display scales in both themes.
