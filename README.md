# Whereisit

![Whereisit](assets/brand/mark-128.png)

Whereisit is a fast, local-first file and folder search tool for Windows. It builds a
metadata index of the locations you choose — local drives, mapped drives, UNC shares and
locally synced OneDrive or SharePoint folders — and searches it instantly by name and path.

The application is written in Python with Tkinter and SQLite. It reads file and folder
metadata only, stores the index under your Windows user profile, and has no account, cloud
service, telemetry or background network service. It is distributed as a single Windows
executable and can be built from source with PyInstaller.

![Whereisit main window](assets/screenshots/column-resize-light-0.1.20.png)

## Why Whereisit

Finding a file you know exists should not depend on remembering which shared folder holds it,
or on asking the one colleague who has been there long enough to know. Built-in search can be
slow and inconsistent across large network locations, and browsing deep folder trees is
manual work.

Whereisit takes a different approach: it walks only the locations you select, records file and
folder metadata, and answers filename and path queries from a local SQLite index. It is meant
for finding records, drawings, reports, project folders and other material that is already
accessible to you through Windows.

## What makes Whereisit different

Whereisit is deliberately narrow. Its defining choices are:

- **Local-first and self-contained.** The index, preferences, favourites, history and logs
  stay in `%USERPROFILE%\.whereisit`. There is no account, server component, update service
  or telemetry.
- **Metadata only.** Whereisit indexes names, paths, sizes, modified dates and a file/folder
  flag. It never reads, hashes or stores file contents.
- **No cloud API or sign-in.** OneDrive and SharePoint libraries are indexed only after they
  have been synced locally by the OneDrive client. Whereisit does not authenticate to
  Microsoft 365, call Graph, or require an app registration.
- **Read-only shared indexes.** An existing Whereisit `.db` snapshot can be attached as a
  second search source. It is validated and opened read-only; it is never merged, migrated or
  written to. Explicit path mappings let you resolve an old recorded path to a folder you can
  actually reach.
- **Honest availability.** Results show whether an item is available, mapped or unavailable,
  so a stale snapshot does not silently look like a broken search.
- **Small, auditable runtime.** The application imports only the Python standard library.
  PyInstaller is the only direct build-time dependency; its pinned transitive packages are in
  `requirements-build.lock`. The source, build spec and bundled assets are all in this
  repository.
- **No installer or service.** Unzip the executable and run it. There is no service, driver,
  scheduled task, startup entry or registry footprint. Removing the data folder and the
  executable is a complete uninstall.
- **Scope you control.** Only the locations you add are indexed. Windows permissions still
  decide what you can see and open.

That combination is the difference. Many general-purpose search tools optimise for indexing
everything on every volume, running a privileged background service, connecting to a cloud
account, or searching file contents. Whereisit chooses a narrower path: user-selected
locations, metadata only, no privileged service, no cloud identity, and read-only sharing of
existing snapshots. The trade-off is deliberate. Whereisit is not a whole-volume indexer, a
content search engine, a document management system, an enterprise search platform, or a
replacement for permissions and retention policy. It is a focused desktop tool for finding
files by name and path across storage you already use.

## Features

- Real-time search with a 40 ms debounce; database work runs off the interface thread.
- SQLite FTS5 trigram index for sub-second filename searches across millions of rows.
- Incremental re-indexing: the first run crawls a location, later runs write only what changed.
- Local drives, mapped drives, UNC network shares and locally synced OneDrive/SharePoint
  libraries.
- Read-only external index snapshots with independent enable/disable, refresh and removal.
- Explicit path mappings for external results whose original path is unreachable.
- Six views: **Search**, **Recents**, **Favorites**, **History**, **Activity** and **Settings**.
- Sidebar filters for Local, Network and OneDrive sources, file types and search index.
- Preview pane with kind, size, modified date, source, originating index, availability, folder
  and full path.
- Sortable, resizable columns; paged results with a true match count and **Load more**.
- Light and dark graphite appearances, adjustable 60–200% zoom, and Explorer integration.
- Built-in rotating log and **Copy diagnostics** for support.

## Requirements

- Windows 10 or Windows 11.
- To run the packaged app: nothing else. The executable contains its own Python runtime.
- To build from source: Python 3.11 or later, and the pinned PyInstaller build tool.

## Run the packaged app

1. Download the latest release archive.
2. Extract it to a folder you can write to.
3. Double-click `Whereisit.exe`.

No installation is required. The first run offers a guided setup that suggests detected
OneDrive folders, mapped drives, common user folders and secondary local drives. Choose the
locations you are allowed to search, then start indexing.

## Build from source

```bat
git clone <repository-url>
cd Whereisit
build.bat
```

`build.bat` installs the pinned build tool and runs PyInstaller. The finished executable is
written to `dist\Whereisit-0.1.23\Whereisit.exe`.

For a manual build:

```bat
pip install -r requirements.txt
python -m PyInstaller --noconfirm --clean build.spec
```

The build uses a fixed timestamp and hash seed so repeated builds of the same revision are
reproducible.

## Quick start

1. Click **Add folder** or open **Settings** and add a local folder, drive, UNC path or
   OneDrive sync root.
2. Click **Update index** (or press **F5**). Progress and counts appear in the status bar.
3. Start typing in the search field. Results update as you type.
4. Double-click a result to open its folder with the file selected, or right-click for open,
   copy path, copy folder path and favourite actions.

Useful shortcuts:

| Shortcut | Action |
|---|---|
| `Ctrl+F` | Focus the search box |
| `Ctrl+1` … `Ctrl+6` | Switch between Search, Recents, Favorites, History, Activity and Settings |
| `Ctrl+P` | Show or hide the preview pane |
| `F5` | Update the index |
| `Ctrl+T` | Switch light/dark appearance |
| `Ctrl` + mouse wheel, `Ctrl++`, `Ctrl+-`, `Ctrl+0` | Zoom the interface |
| `Enter` / double-click | Open the containing folder with the item selected |

## OneDrive and SharePoint

Whereisit indexes SharePoint document libraries that are already synced to your PC through
OneDrive — for example by using **Add shortcut to OneDrive**. It does not sign in, register an
application or call a cloud API, and it does not download file contents. Only the metadata
that Windows and OneDrive expose locally is indexed.

See the [SharePoint and OneDrive setup guide](Documentation/SHAREPOINT_ONEDRIVE_SETUP.md) for
a step-by-step walkthrough and troubleshooting.

## Data and privacy

- Index: `%USERPROFILE%\.whereisit\index.db`
- Preferences, favourites and search history: the same folder
- Logs: `%USERPROFILE%\.whereisit\logs\whereisit.log` (rotating, 1 MB × 3)
- External index registry and path mappings: `%USERPROFILE%\.whereisit\search_indexes.json`

Whereisit stores file and folder metadata only. It does not read file contents, store
credentials, send telemetry or call home. Search history and favourites are stored locally and
can be cleared from the app.

Set `WHEREISIT_DATA_DIR=<path>` to use a different data folder, or `WHEREISIT_DEBUG=1` to raise
the log level. Both are intended for testing and diagnostics.

## Uninstall

1. In Whereisit, open **Settings → Delete index & app data**. This removes the index, saved
   locations, external-index registry and mappings, preferences, favourites, history and logs.
   It does not touch your source files.
2. Close the app and delete `Whereisit.exe` (or the folder you extracted it into).

Equivalently, delete `%USERPROFILE%\.whereisit` and the executable.

## Project structure

```
whereisit/
├── main.py             # Tkinter application: window, dialogs, search and index actions
├── window_frame.py     # Integrated Windows frame and window controls
├── theme.py            # Graphite light/dark tokens and preferences
├── icons.py            # Tabler icon font loading and file-type/source classification
├── widgets.py          # Themed controls
├── fluent.py           # Fluent shell widgets, sidebar and preview pane
├── views.py            # Settings view: locations, search indexes and index health
├── results_list.py     # Canvas-rendered results list
├── database.py         # SQLite layer (FTS5 trigram + LIKE fallback, schema gate)
├── indexes.py          # Read-only external indexes, cross-index search and path mappings
├── indexer.py          # Background file-system walker
├── sources.py          # Local, mapped-drive, UNC and OneDrive classification
├── watcher.py          # Windows directory-change watcher (future integration)
├── onedrive.py         # OneDrive folder detection
├── setup_locations.py  # First-use location suggestions
├── applog.py           # Rotating log and diagnostics block
├── store.py            # Favourites and search history
├── version.py          # Single source of truth for the app version
├── assets/             # App icon, brand marks, icon font and screenshots
├── Documentation/      # User guide, security design, setup guide and design notes
├── tests/              # Standalone functional and UI suites
├── tools/              # Source manifest and development helpers
├── build.spec          # PyInstaller one-file specification
└── build.bat           # Windows build helper
```

## Documentation

- [User guide](Documentation/USER_GUIDE.md)
- [Security by design](Documentation/SECURITY_BY_DESIGN.md)
- [SharePoint and OneDrive setup](Documentation/SHAREPOINT_ONEDRIVE_SETUP.md)
- [Design system](Documentation/DESIGN_SYSTEM.md)
- [Performance notes](Documentation/PERFORMANCE.md)
- [Brand guide](Documentation/BRAND_GUIDE.md)
- [Documentation index](Documentation/README.md)
- [Security policy](SECURITY.md)
- [Third-party notices](Documentation/THIRD_PARTY_NOTICES.md)

## Tests

The suites are standalone scripts. Run each one from the `tests` directory in its own process:

```bat
cd tests
python test_database.py
python test_indexer.py
python test_multi_index.py
python test_app_ui.py
python test_column_resize.py
python test_window_frame.py
```

See [tests/README.md](tests/README.md) for the full list. The UI suites need a Windows desktop
session. `WHEREISIT_DATA_DIR` is set per suite, so tests never touch your real index.

## Contributing

Issues and pull requests are welcome. Keep changes small and focused, run the relevant test
suites, and preserve the local-first, metadata-only design. Do not add a runtime dependency
without a clear reason: the standard-library-only runtime is an intentional part of the
security posture.

## Licence

MIT. See [LICENSE](LICENSE).

Bundled third-party components and their licences are listed in
[THIRD_PARTY_NOTICES.md](Documentation/THIRD_PARTY_NOTICES.md). The bundled Tabler icon font is
MIT licensed; the full text is in
[Documentation/TABLER_ICONS_LICENSE.txt](Documentation/TABLER_ICONS_LICENSE.txt).
