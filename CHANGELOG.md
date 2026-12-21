# Changelog

All notable changes to Whereisit are recorded here, newest first.

## 0.1.24 (2026-12-21)

- Folder previews keep their item counts when availability checks finish. Counts
  use the selected index and exclude neighbouring folders with similar names.
- Deleting app data also removes registered snapshot paths and mappings. The app
  closes afterwards. Attached databases and unrelated log files stay in place.
- Windows builds use an isolated environment and a locked toolchain. The source
  manifest now covers the build lock file.

## 0.1.23

### Added

- Read-only external search indexes: attach a Whereisit `.db` snapshot, search it alongside
  the primary index, and enable, disable, refresh or remove the registration without changing
  the file.
- Explicit path mappings for external results whose recorded path is unreachable. Relative
  paths are preserved and parent traversal is rejected.
- Availability feedback in results: `Not checked`, `Available`, `Available (mapped)` and
  `Unavailable`, with an explanation for unavailable items.
- A **Search index** sidebar filter, independent of source and file type.

### Changed

- Results list paints only visible rows and keeps the true match count for paged searches.
- Column widths are saved separately for file lists and Activity.
- Window and column resizing use real mouse hit areas, a full-height guide and a pixel tooltip.

### Fixed

- Short one- and two-character queries fall back to a LIKE scan instead of returning nothing.
- A corrupt or incompatible index disables results and offers a rebuild instead of showing
  stale or empty data.
- Mapped network drives are classified as Network even when added through the folder picker.

### Security

- The application continues to import only the Python standard library at runtime.
- External snapshots are validated and opened read-only; they are never migrated or written.
- File names and paths are treated as potentially sensitive in first-run guidance.

## 0.1.20

### Added

- Integrated Windows window controls and native resize, Snap, maximise, restore and minimise.
- Column-width preview with a vertical guide, pixel tooltip, Escape to cancel and double-click
  to reset.
- Guided first-run setup with detected OneDrive folders, mapped drives, user folders and
  secondary local drives.

### Changed

- Graphite light and dark appearances, adjustable interface zoom and a neutral dark canvas.
- File-type filters include Visio drawings, stencils and templates as a separate type.

## 0.1.0

- First public build: SQLite FTS5 trigram index, local and network locations, OneDrive
  detection, incremental indexing, search history, favourites, preview pane and rotating logs.
