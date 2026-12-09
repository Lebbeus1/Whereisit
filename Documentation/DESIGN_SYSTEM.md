# Whereisit — Design System and Engineering Rules

## Project overview
Whereisit is a Windows desktop file-search tool. It indexes local drives, network shares,
and OneDrive-synced SharePoint libraries into a local SQLite database, then searches by
filename in real time. Built with Python, Tkinter, and SQLite FTS5.
Distributed as a single-file EXE via PyInstaller.

---

## Diagnostics & error handling

Non-negotiable, same as the theme rules below:

1. **Never swallow an exception silently.** `except Exception: pass` and
   `except Exception: return []` are what let a broken index look like "no results"
   for months. Log it via `applog.get_logger(__name__)`, and if the user can notice,
   surface it in the UI with the log path.
2. **Failures are visible.** Search errors replace the empty state with the reason;
   unhandled Tk callback exceptions go through `WhereisitApp._on_tk_exception`
   (logged + one dialog), never to a nonexistent stderr.
3. **Schema changes are version-stamped.** Bump `FILES_FORMAT_*` in `database.py` and
   let `init_db()` drop/rebuild + set the rebuild flag, so the UI can prompt instead of
   silently returning nothing. `_detect_format` must keep tolerating legacy shapes.
4. **Index 1–2 character queries through LIKE.** FTS5 trigram tokens are 3 characters;
   a shorter keyword can never match via `MATCH`.
5. **Worker threads hand results back through a queue** (`WhereisitApp._folder_results`,
   drained by `_poll_folder_counts`). Tk calls from a non-Tk thread are not safe, and
   `after()` from a worker is not reliable.

---

## UI Design System

The active direction is **Graphite Archive**. See [BRAND_GUIDE.md](BRAND_GUIDE.md) and the [visual board](brand-direction.html) for the visual rationale. The product name is always **Whereisit** in user-facing copy. Technical identifiers and distribution filenames can keep their existing case.

### Foundations

- Ship paired graphite appearances. Light uses a warm paper canvas (`#F3F2EF`), white surfaces, and fine neutral rules (`#D8D8D5`). Dark uses the user's neutral charcoal reference (`#181818`) for the canvas, raised panels (`#222222`), and warm light text (`#F3F2EF`). Keep the same hierarchy, labels, and spacing in both.
- Primary text is graphite (`#292C30`); the action and focus accent is `#343A40`. Selection uses a pale graphite wash (`#E5E7E8`). Sage and bright blue are outside this direction.
- Use Segoe UI across search, names, paths, dates, sizes, counts, and status. Right alignment handles numeric columns. Tabler outline glyphs are for icons only.
- Use `theme.px()` for all logical dimensions. DPI and the persisted interface zoom multiply together. `Ctrl+wheel`, `Ctrl++`, `Ctrl+-`, and `Ctrl+0` control zoom.
- Use `theme.on_accent` for primary button ink. It is derived from accent luminance.
- The moon/sun button in the header switches appearance immediately; `Ctrl+T` does the same. Save the choice and restore it at launch. The integrated window controls and every app surface follow the selected appearance.

### Window structure

The desktop window has a neutral sidebar, search/results workspace, and an optional preview pane. On Windows, the main window draws minimise, maximise/restore and close controls inside its app header. The standard Windows window styles remain in place for taskbar presence, snapping, resizing and keyboard behaviour. Dialogs retain their native title bars.

The sidebar has a Slash + dot mark and lowercase wordmark above navigation, with the collapse control at the right of that brand row. The wordmark uses the brand reference's Semibold Segoe UI face and tight letter spacing. When collapsed, an expand control appears at the left of the app header. It keeps its index count visible and shows a slim scrollbar when navigation or filters exceed the available height. The thumb lightens on hover. Mouse wheel, Page Up/Down, Home, and End reach every filter at high zoom. Settings scrolls when its controls exceed the page height. If the window cannot hold the preview alongside a usable results area, the preview closes temporarily and returns when space is available again; the user's preview choice remains saved.

- **Sidebar:** Search, Recents, Favorites, History, Activity, Settings appear below the brand row. Sources, File type and Search index filters appear only on result views. Active items use a pale fill and strong text. The footer shows indexed item and location counts.
- File type is a multi-select sidebar filter. Visio has its own type for drawings, stencils and templates; it does not share the Presentations filter. The Search index filter is independent of source and file type and lists the primary index plus enabled additional indexes.
- **Header:** A 46 px search field on result views or a large view title on the other views. Add folder and Update index are the primary actions. Their labels collapse at narrower widths. Preview and About follow them.
- **Search:** A white field with sans-serif text, one quiet border and a 2 px graphite focus border. The result strip shows the count and current sort order.
- **Results:** One raised table with 37 px rows. Name and parent folder come first; Type, Size, Modified, Source, Index and Access follow when space allows. Headers use sentence case and fine vertical rules divide columns in Search and Activity. Match text has a light wash; hover is neutral; selected rows use a pale fill and a thin graphite marker. Rows are single line. The parent folder elides from the left, while the full path remains in Preview. The Index column identifies primary or external origin; Access shows availability after the background check.
- **Preview:** A flat right pane with the selected item’s name, source, kind, full location and clear open actions. It is shown only on result views and can be toggled with `Ctrl+P`.
- **Settings:** A compact list of indexed locations, the additional **Search indexes** table and actions, an actionable empty state, and diagnostics below. History and Activity use the same neutral surfaces and type scale.
- **Status:** A slim row at the bottom gives the index state, useful keyboard shortcuts, locations and item count.

### Result behaviour

Search and Recents share the results canvas. A header click re-queries the database in the requested order. Dragging a header changes column order, and dragging a boundary changes width; both preferences persist. Preview and sidebar visibility persist too. The results canvas draws only visible rows plus overscan. Scroll repaints are coalesced, and loaded rows remain capped so a broad search does not stall the interface.

### Brand assets

The transparent Slash + dot brand mark follows direction E in the [Subframe logo directions](https://app.subframe.com/48bd550a8784/design/d0903679-1a4a-4377-93c2-235099fe9e84/edit). Its light and reversed vectors are stored in `assets/brand/mark-source.svg` and `mark-reversed.svg`. The Windows app uses the reversed symbol's warm off-white first stroke and dot, with a neutral gray second stroke, from `assets/brand/app-icon-source.svg`. `tools/render_app_icon.py` exports the mark PNGs, app-icon PNGs and `assets/icon.ico`. The sidebar renders the mark and wordmark in the current theme.

## Resize interactions (0.1.20)

The restored main window exposes native resizing on every edge and corner,
including where child widgets cover the custom frame. Resize surfaces use the
base surface colour, follow UI scale and disappear when maximized.

Every ResultsList instance uses the same column-width preview: horizontal
resize cursor, a high-contrast vertical guide through header and rows, and a
pixel-width tooltip. Keep rows still during preview; apply and save on release.
Escape cancels, and double-click restores the column default. The guide and
committed boundary must agree at supported display scales in both themes.
