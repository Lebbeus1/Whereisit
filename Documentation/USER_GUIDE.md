# Whereisit

![Whereisit](../assets/brand/mark-128.png)

A fast desktop file-search tool for Windows that indexes local drives, network shares, and OneDrive-synced SharePoint libraries into a local SQLite database for instant filename search.

---

## Distribution

Download the latest release from the project's GitHub Releases page, extract the archive,
and double-click **`Whereisit.exe`** — no installation or Python required.

---

## Features

- **Real-time search** — results appear as you type (40 ms debounce; database work runs off the interface thread)
- **SQLite FTS5 trigram index** — sub-second searches across millions of files
- **Incremental re-indexing** — after a location's first crawl, every run writes only
  what changed, and search keeps working while it runs
- **Local drives & network shares** — any path Windows can see (`C:\`, `\\server\share`, mapped drives)
- **OneDrive / SharePoint** — suggests locally synced OneDrive folders on first use; indexes selected SharePoint libraries synced locally via "Add shortcut to OneDrive"
- **Additional search indexes** — attach another Whereisit `.db` snapshot in **Settings → Search indexes**, search it alongside the primary index, enable/disable it, refresh a replaced snapshot, and remove the registration without deleting the file
- **Read-only external databases** — imported snapshots are validated and opened read-only; they are never merged, migrated or written to
- **Path mappings** — when an external result's original path is unreachable, map its recorded prefix to a local or network folder you are authorised to use; relative paths are preserved and traversal is rejected
- **Availability feedback** — results show `Not checked`, `Available`, `Available (mapped)` or `Unavailable`, and an unavailable item remains searchable with an explanation
- **Six views** — **Search**, **Recents**, **Favorites**, **History**, **Activity** and **Settings** (`Ctrl+1`–`Ctrl+6`)
- **Browse before searching** — an empty Search shows a paged list of recently modified indexed items, with their folders and sources
- **Sidebar filters** — narrow results to Local / Network / OneDrive, then select one or more file types, including Visio drawings, stencils and templates; an independent **Search index** panel filters by originating database
- **Highlighted matches** — the terms you typed are marked in every result name
- **Preview pane** — select a result to see its kind, size, modified date, source, originating index, availability, folder, full path, and for folders a recursive item count (`Ctrl+P` toggles it)
- **Favorites & history** — star any result (right-click → Add to favorites); your recent searches are kept and re-runnable
- **Graphite appearance** — light and inverse dark palettes with a neutral `#181818` dark canvas; switch with the header control or `Ctrl+T`
- **Windows 11 design** — graphite shell with Sources and File type panels in the sidebar, neutral file-type glyphs, and a Segoe UI type scale across names, paths, sizes and dates (see `DESIGN_SYSTEM.md`)
- **Adjustable zoom** — hold **Ctrl** and scroll the mouse wheel (or use Ctrl + `+` / `-`) to scale the whole interface from 60 % to 200 %; Ctrl+0 resets to 100 %. The choice is remembered.
- **Explorer integration** — double-click any result to open its containing folder with the file selected
- **Context menu** — Open · Open containing folder · Add to favorites · Copy full path · Copy folder path · Copy file name
- **Sortable columns** — click any header to sort, re-querying every match (sizes and dates sort numerically, with a chevron on the active column); columns drop gracefully on narrow windows instead of crushing the file name
- **Activity table** — shows changes observed during indexing with movable, resizable columns; a OneDrive sync or first scan can produce entries, and the app does not identify the person who changed a SharePoint item
- **Short queries work** — trigram tokens are 3 characters wide, so 1–2 character searches (like `Q3` or `HR`) automatically fall back to a LIKE scan instead of silently returning nothing
- **Paged results** — the true match count is shown, **Load more** fetches the next 500, and clicking a column header re-queries the whole result set instead of sorting only the page on screen
- **Diagnostics built in** — a rotating log file, and **About → Copy diagnostics** to paste versions and paths into a support request

---

## Usage

### 1 — Add locations to index

Click **Add folder** in the header, or open **Settings** in the sidebar, where you can add a folder/drive, a UNC network path (e.g. `\\server\share`), or detect OneDrive folders.

Mapped network drives (for example `Z:\Team`) are detected automatically even when
added through **Add folder**. Their location type, result/preview badges and
favorites show **Network**; files stored on a local drive show **Local**.
The **Network** source filter includes mapped drives as well as UNC shares.
Previously misclassified locations are corrected in the background on launch,
including their indexed source labels, without another filesystem crawl.
An already known network location keeps its classification when unavailable.

On first run, if no locations are configured, **Guided setup** suggests detected
OneDrive folders, mapped network drives, Documents/Desktop/Downloads and secondary
local drives. Review the checked locations, uncheck any you do not want, then click
**Start indexing**. You can choose another folder or enter a network path. The guide
is available again from **Settings → Guided setup & quick guide**.

### 2 — Build the index

Click **Update index** in the header (or press **F5**).  
Progress is shown in the status bar. The index is stored in `%USERPROFILE%\.whereisit\index.db`.

The first index of a location is a full crawl; after that, **Update index** is incremental — it
diffs the file system against the existing index and writes only what changed, and search
stays usable throughout the run.

Index refresh starts when you request it. **Activity → Refresh now** runs the
same incremental pass. Activity shows that automatic refresh is planned for a
future build.

Guided setup shows a scale reference: a synthetic **database-writing** test on the
development PC took approximately **1m 16s for 2 million**, **1m 55s for 3 million**,
and **2m 33s for 4 million** entries. Those figures exclude finding the files and
folders. A first scan can take much longer, especially on network drives; it has no
reliable completion-time estimate before the directory tree has been walked. The
status bar reports files indexed and elapsed time as the scan progresses.

### 2A — Attach an existing search index

If you have another Whereisit `.db` snapshot (for example an authorised export
from another environment), open **Settings → Search indexes** and choose **Add
existing index…**. Browse to the `.db`, give it a friendly name, and select
**Add index**. Whereisit validates the file and opens it read-only; it does not
merge, migrate or re-index it.

The table shows the file path, record count, last indexed date, availability and
whether the index is enabled for searching. Use **Refresh** after replacing the
snapshot, **Disable/Enable** to include or exclude it, and **Remove** to forget
the registration — the file itself is left untouched.

When an external result's original path is not reachable, select the index and
choose **Map paths…**. Enter the prefix recorded in the snapshot and choose the
local or network folder that now contains those files. The relative
path is preserved; do not map to a folder you are not authorised to use.

External results are labelled in the **Index** column and can be isolated with
the sidebar's **Search index** panel. Selecting a result checks availability and
shows `Available`, `Available (mapped)` or `Unavailable`. If neither the original
nor mapped path is accessible, the result remains in the list and Whereisit
explains why it could not be opened.

### 3 — Search

Search initially shows a bounded page of recently modified indexed items. Choose a
source to browse it, or start typing to narrow the results.

Type several words in any order — every result must contain all of them.

When a search matches more than 500 items the result count shows the
true total and a **Load more** button appears below the list. Clicking a column header
re-sorts every match, not just the rows currently on screen.

### 4 — The other views

| View | What it shows |
|---|---|
| **Recents** | The most recently modified items in your index, newest first |
| **Favorites** | Everything you starred — right-click any result → **Add to favorites** |
| **History** | Your recent searches with result counts; click one to run it again |
| **Activity** | Index changes observed during refresh, newest first; this is not a SharePoint audit trail |
| **Settings** | Index locations, additional search indexes, index/log paths, **Verify index** and **Copy diagnostics** |

| Action | Result |
|---|---|
| `Ctrl+F` | Focus the search box · `Esc` clears it |
| `Ctrl+1` … `Ctrl+6` | Switch between Search, Recents, Favorites, History, Activity, Settings |
| `Ctrl+P` | Show or hide the preview pane |
| Double-click a result / `Enter` | Opens the containing folder in Explorer (file selected) |
| Right-click → Open | Opens the file directly |
| Right-click → Copy full path | Copies the full path to the clipboard |

---

## OneDrive / SharePoint Setup

Whereisit can index SharePoint document libraries that you have synced locally via **"Add shortcut to OneDrive"** — no app registration, no sign-in, and no cloud API required.

1. In your SharePoint document library, click **⚙ → Add shortcut to OneDrive**. The library appears as a subfolder of your local OneDrive directory (e.g. `C:\Users\You\OneDrive - Example\Marketing Documents`); Windows syncs the file metadata automatically, so the files themselves do not need to download.
2. In Whereisit, open **Manage index locations** (**Add folder** → **Detect OneDrive…**), pick the sync root and add it. Enable **"Show individual SharePoint library subfolders"** to add one library instead of the whole OneDrive root.

Fuller walkthrough — prerequisites, both sync options and troubleshooting — in
`SHAREPOINT_ONEDRIVE_SETUP.md`.

---

## Building from Source

### Requirements

- Python 3.11 or later
- Windows (PyInstaller builds for the host OS)
- No third-party Python package imports at runtime. The executable contains the
  PyInstaller bootloader and Python runtime; its Tabler font licence is recorded
  in `THIRD_PARTY_NOTICES.md`.

### Reproducible release build

The recorded build uses an isolated CPython 3.13.2 x64 environment. The pinned
build packages and the fixed timestamp and hash seed make a rebuild of the same
revision reproducible. See the root [README](../README.md) for the quick build
commands and `../requirements-build.lock` for the pinned toolchain.

### Local development build

```bat
cd whereisit
build.bat
```

`build.bat` installs the pinned build tool and runs PyInstaller with a dedicated
work directory.  
The finished EXE lands in `dist\Whereisit-0.1.23\Whereisit.exe`.

### Manual steps

```bat
pip install -r requirements.txt -r requirements-build.lock
set SOURCE_DATE_EPOCH=1795089600
set PYTHONHASHSEED=0
python -m PyInstaller --noconfirm --clean --distpath dist/Whereisit-0.1.23 --workpath build/0.1.23 build.spec
```

---

## Project Structure

```
whereisit/
├── main.py          # Tkinter GUI — window, dialogs, search/index logic
├── window_frame.py  # Integrated Windows frame and window controls
├── theme.py         # Graphite light/dark tokens and preferences
├── icons.py         # Tabler icon font loading + file-type/source classification
├── widgets.py       # Themed controls (buttons, tabs, search field, context menu, …)
├── fluent.py        # Fluent shell widgets (cards + soft shadows, sidebar, preview pane)
├── views.py         # Settings view: index locations, Search indexes, index health
├── results_list.py  # Canvas-rendered results list (file-type glyphs, match highlighting, badges)
├── database.py      # SQLite layer (FTS5 trigram + LIKE fallback, schema/format gate)
├── indexes.py       # Additional read-only indexes, cross-index search and path mappings
├── indexer.py       # Background file-system walker
├── sources.py       # Local, mapped-drive, UNC and OneDrive classification
├── watcher.py       # Windows directory-change watcher for future integration
├── onedrive.py      # OneDrive folder detection (Windows registry + home dir scan)
├── setup_locations.py # First-use location suggestions
├── applog.py        # Rotating log file + diagnostics block
├── store.py         # Favorites + search history (in the settings table)
├── version.py       # App version
├── assets/
│   ├── icon.ico         # App / window icon
│   └── fonts/
│       └── tabler-icons.ttf  # Bundled Tabler outline icon webfont
├── tests/           # Standalone functional/UI, multi-index, packaged smoke and performance suites
├── tools/           # Source manifest and change detection
├── build.spec       # PyInstaller one-file EXE spec
└── build.bat        # Windows build helper script
```

---

## Build and release

Builds can be run from a clean Windows machine using the same commands listed above.

The resulting executable is `dist\Whereisit-0.1.23\Whereisit.exe`; package that file
into a release archive.

The source is maintained in Git, and changes are evidenced by a hash manifest:

```bat
python tools\check_manifest.py            :: what changed since the last release?
python tools\make_manifest.py             :: write SOURCE_MANIFEST.txt (per-file SHA-256 + aggregate)
```

`SOURCE_MANIFEST.txt` records the source-side hashes. What changed and why goes in
`../CHANGELOG.md`.

---

## Diagnostics & Logging

The app writes a rotating log to `%USERPROFILE%\.whereisit\logs\whereisit.log`
(1 MB x 3 files). Every search failure, indexing run, and unhandled error lands there —
useful because the shipped EXE has no console to print to.

- **About → Copy diagnostics** copies versions, paths, and index state to the clipboard.
- **About → Open log folder** opens the log directory in Explorer.
- `WHEREISIT_DEBUG=1` raises the log level to DEBUG.
- `WHEREISIT_DATA_DIR=<path>` moves the whole app data folder (index, prefs, logs) —
  useful for testing against a scratch index.

### Updating from an earlier build

The index format is version-stamped. If the on-disk index was built by an older build
(or by a SQLite without trigram support), Whereisit resets the *file index* on startup
and offers to rebuild it — your **index locations are preserved**, only the cached
entries are discarded.

---

## Uninstalling

Whereisit is a self-contained executable — there is no installer, no service and no
registry footprint, so uninstalling is:

1. **Remove your local data** — in the app, open **Settings → Delete index & app data**.
   This deletes the search index, the saved locations, the additional-index
   registry and mappings, your theme preference,
   favorites, search history and the diagnostic logs, and leaves your documents
   untouched. (Equivalently, delete the folder `%USERPROFILE%\.whereisit`.)
   External `.db` snapshots are not deleted by this action; they remain wherever
   you chose to keep them.
2. **Delete the application** — close Whereisit and delete `Whereisit.exe` (or the
   folder you unzipped it into).

Nothing else is left behind: the app creates no services, drivers, scheduled tasks or
startup entries, and it writes only inside `%USERPROFILE%\.whereisit` and the folder
the executable runs from.

If you only want to free up space or start over, step 1 alone is enough — the index is
rebuilt by rescanning your configured locations, with no backup required.

---

## Data & Privacy

- The index database lives entirely on your machine (`%USERPROFILE%\.whereisit\`).
- Additional index snapshots stay wherever you store them; Whereisit opens them
  read-only and does not copy their records into the primary index.
- Path mappings are stored locally in `%USERPROFILE%\.whereisit\search_indexes.json`.
- For OneDrive / SharePoint, only file **metadata** (name, path, size, modified date) is stored — file contents are never downloaded.

---

## Licence

MIT. See [LICENSE](../LICENSE) for the full text. Bundled third-party components
and their licences are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Window and column sizing

Drag any edge or corner of the restored main window to resize it. The pointer
shows the available direction. Maximize and restore use the header controls.

In Search, Recents, Favorites and Activity, drag a column header boundary. A
vertical guide runs through the table and a tooltip shows the proposed width
in pixels. Release to apply and save the width, or press Escape to cancel.
Double-click a boundary to restore that column's default width. File-list and
Activity widths are saved separately. Columns retain their minimum readable
widths; this gesture does not hide columns.
