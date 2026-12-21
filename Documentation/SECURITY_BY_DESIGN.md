# Whereisit security by design

Application: Whereisit (version 0.1.24)
Scope: Windows desktop file-search utility built from this source package

This document describes the runtime design, trust boundaries, data model and
security controls of the application. It is written so that a developer,
administrator or reviewer can verify the claims against the source in this
repository. `SOURCE_MANIFEST.txt` records a SHA-256 for every source file and an
aggregate hash for the package.

## 1. Purpose

Whereisit is a local Windows desktop application that lets a user search file
names across selected local folders, mapped drives, UNC network shares, and
locally synced OneDrive/SharePoint folders.

The application builds a local SQLite index of filesystem metadata so search can
be fast without reading file contents or calling a cloud search API.

## 2. Problem Statement and Business Need

Many teams work with long-lived records spread across network drives, department and
project folders, and locally synced OneDrive/SharePoint libraries; finding historic design
records, decisions, drawings, trackers or reports is slow and leans too often on institutional
memory, while installing another indexing tool raises procurement and supply-chain questions.
Whereisit answers this with a local-first index of file metadata — a snapshot of
user-selected locations, searchable instantly by name and path — keeping indexed data local to
the user's machine, reading no file contents and keeping the source and the build inspectable.

The full user-facing rationale is in the root [README](../README.md); the user guide is
[USER_GUIDE.md](USER_GUIDE.md).

## 3. Security Summary

The main security posture is:

- Local-first desktop application.
- Runs as the logged-in user, without administrator elevation.
- No application-layer internet calls, telemetry, analytics, update checks, or
  cloud APIs.
- Network shares are accessed only when the user selects a mapped drive or UNC path;
  access is performed by the Windows filesystem stack using the user's existing
  Windows credentials.
- OneDrive/SharePoint content is indexed only after it has already been synced
  locally by OneDrive.
- Indexed data is metadata only: file name, full path, size, modified timestamp,
  directory flag, configured root, and source type.
- File contents, hashes, credentials and tokens are never stored.
- Search history and favorites are stored **locally only** — they never leave the
  device — and can be cleared at any time from the History and Favorites views or
  via "Delete index & app data" in Settings.
- Additional Whereisit index snapshots may be attached as **read-only external
  indexes**. They are validated, opened with SQLite read-only/immutable settings
  where possible, and never migrated, rebuilt, merged or written to. External
  results are labelled with their originating index.
- A result whose recorded path is not reachable can be opened through an
  **explicit user-configured prefix mapping**. Whereisit never guesses a remote
  path, never rewrites the external database, and keeps unavailable results
  visible with an explanation.
- Data is stored under the user's profile in `%USERPROFILE%\.whereisit`.

## 4. High-Level Design

```mermaid
flowchart LR
    User[User] --> GUI[Tkinter Desktop UI]
    GUI --> Locations[Manage Locations Dialog]
    GUI --> Setup[First-use Location Suggestions]
    GUI --> Search[Search UI]
    GUI --> Actions[Open / Copy Actions]

    Locations --> DB[(SQLite index.db)]
    Setup --> Locations
    Locations --> OneDriveDetect[OneDrive Detection]
    OneDriveDetect --> Registry[HKCU OneDrive Registry]
    OneDriveDetect --> UserProfile[User Profile Folder Scan]

    GUI --> Indexer[Background FileIndexer Thread]
    Indexer --> FS[Windows Filesystem]
    FS --> Local[Local Folders]
    FS --> Network[Mapped Drives / UNC Shares]
    FS --> OneDrive[Local OneDrive Sync Roots]
    Indexer --> DB

    Search --> DB
    Search --> External[Additional read-only indexes]
    External --> Registry[search_indexes.json registry]
    External --> PathMap[Explicit path mappings]
    Actions --> Explorer[Windows Explorer / OS Open]

    Theme[Theme Module + UI Preferences] --> Prefs[prefs.json]
    GUI --> Theme
```

## 5. Runtime Components

| Component | File | Responsibility | Security relevance |
|---|---|---|---|
| Application shell | `main.py` | Tkinter window, dialogs, search actions, indexing controls | User interaction boundary; launches Explorer/open actions |
| Database layer | `database.py` | Creates and queries SQLite database | Local metadata storage; parameterized SQL for user input |
| External index layer | `indexes.py` | Registry, validation, read-only connections, cross-index search and explicit path mappings | Opens external snapshots read-only; rejects corrupt/incompatible files; never writes to external databases |
| File indexer | `indexer.py` | Parallel `os.scandir()` workers per root behind a single database writer | Filesystem read boundary; skips inaccessible paths; never descends into symlinked or junction directories |
| Diagnostics | `applog.py` | Rotating local diagnostic log | Log file stays under the user profile |
| OneDrive detection | `onedrive.py` | Finds local OneDrive roots | Reads HKCU OneDrive registry and scans user home directory |
| Guided location discovery | `setup_locations.py` | Suggests local known folders, mapped drives and OneDrive roots without crawling them | Reads local Windows configuration; indexing starts only after the user chooses Start |
| Window frame | `window_frame.py` | Native Windows drag, resize and window controls | Runs in the logged-in user session; packaged drag regression is smoke-tested |
| Source classification | `sources.py` | Identifies local, mapped, UNC and OneDrive paths; repairs labels when a location is rescanned | Classification uses local Windows drive information and existing user permissions; it does not authenticate independently |
| Theme / preferences | `theme.py`, `store.py` | Builds the interface theme; stores UI preferences, favourites and search history | No system-registry access; writes `prefs.json` under the user profile |
| Icons and UI widgets | `icons.py`, `widgets.py`, `results_list.py`, `fluent.py`, `views.py` | Presentation layer | Bundled local assets only |
| Build package | `build.spec`, `build.bat` | PyInstaller executable creation | Defines bundled assets and excluded packages |

## 6. Actors and Assets

### Actors

| Actor | Role |
|---|---|
| End user | Selects locations, starts/stops indexing, searches, opens results |
| Windows OS | Enforces filesystem permissions, handles SMB/UNC access, opens files |
| OneDrive client | Syncs SharePoint/OneDrive metadata/content locally before Whereisit sees it |
| Administrator or reviewer | Reviews source, build process, runtime behavior and configuration controls |
| Build process | Builds release artifact from reviewed source |

### Assets

| Asset | Classification | Notes |
|---|---|---|
| File names and full paths | Potentially sensitive metadata | May reveal client, matter, project, or personal names |
| File sizes and modified timestamps | Application metadata | Stored in SQLite |
| Configured index roots | Local configuration | Stored in SQLite `locations` table |
| UI preferences (toggles, column layout, zoom) | Low sensitivity | Stored in `%USERPROFILE%\.whereisit\prefs.json` |
| Sensitive-data notice acknowledgement | Low sensitivity | Stored in `prefs.json` |
| Favorites and search history | Low sensitivity | Stored in the local SQLite `settings` table; never transmitted; clearable in the app |
| Index change activity | Potentially sensitive metadata | Local `index_log` includes time, action, path and source; it cannot identify the person who changed a SharePoint item |
| External index snapshots | Potentially sensitive metadata | User-selected `.db` files may contain names and paths from another environment; opened read-only and never copied into the primary index |
| External index registry | Low/Medium sensitivity | `search_indexes.json` stores friendly names, paths, enabled state and explicit path mappings; local only |
| Index format and schema version | Low sensitivity | Stored in the SQLite `settings` table |
| File contents | Not processed by app | Not read, indexed, or stored |
| Credentials/tokens | Not processed by app | Windows/OneDrive handle authentication outside the app |

### Security-relevant controls in this build

Each control below is exercised by the standalone suites in `tests/`.

| Control | Area | Behaviour |
|---|---|---|
| Sensitive-data notice | User guidance | Guided setup shows the warning before indexing; existing users may see the legacy one-time notice. Names/paths can be sensitive and the local index is readable by software running as the user. Guide/acknowledgement state is stored in `prefs.json`. |
| Index integrity check | Fail-safe | SQLite integrity check at startup and on demand (Settings → **Verify index**). On failure the app disables results, explains why, and offers a one-click rebuild. Database errors are surfaced, never swallowed. |
| Locations mirror | Recovery | The configured location list is mirrored to `%USERPROFILE%\.whereisit\locations.json` so a deleted or replaced `index.db` does not lose the configuration; the app restores it and offers to rescan. |
| Delete index & app data | Removal | Settings action that removes the index, locations, snapshot registry, mappings, preferences, favorites, history and rotating logs. After confirmation and removal the app closes. The executable itself is deleted by removing the file; no installer, service or registry footprint exists. |
| Read-only external indexes | Data integrity | Additional index snapshots are validated and opened with SQLite read-only/immutable settings; `PRAGMA query_only` blocks writes; no migration, rebuild or filesystem watcher is started for them. |
| Explicit path mappings | Access control | A result from an unreachable recorded path is opened only through a user-configured prefix mapping. Mappings are normalised, restricted to the chosen target prefix, and reject parent traversal. |
| Pinned build tool | Supply chain | PyInstaller pinned to an exact, vulnerability-checked version. |

## 7. Trust Boundaries

```mermaid
flowchart TB
    subgraph UserSession[Logged-in Windows user session]
        GUI[Whereisit UI]
        DB[(%USERPROFILE%/.whereisit/index.db)]
        Prefs[prefs.json]
    end

    subgraph OSBoundary[Windows OS security boundary]
        ACLs[Filesystem ACLs]
        Registry[HKCU Registry]
        Explorer[Explorer / OS file open]
    end

    subgraph Storage[Storage locations selected by user]
        Local[Local drive/folder]
        UNC[Network share via SMB]
        ODSync[OneDrive local sync root]
    end

    subgraph ExternalBoundary[Additional index boundary]
        ExternalDB[(External index snapshot)]
        Registry[(search_indexes.json)]
        Mapping[Explicit path mappings]
    end

    GUI --> DB
    GUI --> Prefs
    GUI --> Registry
    GUI --> ExternalDB
    GUI --> Mapping
    GUI --> Registry
    GUI --> Explorer
    GUI --> ACLs
    ACLs --> Local
    ACLs --> UNC
    ACLs --> ODSync
```

Security interpretation:

- Whereisit does not create a new identity or permission model.
- Access is bounded by the logged-in user's Windows permissions.
- The primary sensitive asset created by Whereisit is the local metadata index.
- Anyone who can access the user's profile may be able to read `index.db`.
- External indexes are treated as untrusted, user-supplied metadata snapshots:
  they are validated before use and opened read-only. A mapping is a user's
  explicit statement that a recorded prefix is available at a local or network
  location the user is authorised to access; it does not grant any new filesystem permission.
- Unavailable external paths are checked with the current user's normal
  filesystem access only. No authentication or restriction bypass is attempted.

## 8. Data Model

The SQLite database is stored at:

```text
%USERPROFILE%\.whereisit\index.db
```

Primary tables:

| Table | Purpose | Key fields |
|---|---|---|
| `files` | Searchable metadata index | `name`, `path`, `size`, `modified`, `is_dir`, `drive`, `source` |
| `locations` | User-selected index roots | `path`, `type`, `enabled`, `last_indexed`, `file_count` |
| `settings` | Reserved application settings | `key`, `value` |
| `index_log` | Recent index changes shown in the Activity view | `ts`, `action`, `path`, `source` |

Additional local file:

```text
%USERPROFILE%\.whereisit\search_indexes.json
```

This registry stores the user's additional search indexes: friendly name,
database path, enabled state, cached record/status metadata and explicit path
mappings. It is separate from every database and never copied into `index.db`.

Additional database files:

- The primary index at `%USERPROFILE%\.whereisit\index.db` remains the only
  writable Whereisit database.
- External `.db` snapshots are selected by the user and opened read-only.
  Whereisit does not create, migrate, rebuild or delete records in them. For a
  closed snapshot it uses SQLite's `immutable` mode to avoid creating sidecars;
  for a live WAL snapshot it reads the sidecars present, falling back to a
  private temporary copy when the snapshot folder cannot provide shared memory.

```text
%USERPROFILE%\.whereisit\prefs.json
```

This stores the sidebar and preview toggles, results column layout, zoom level, sensitive-notice acknowledgement and last-refresh timestamp.

## 9. Process Flows

### 9.1 Application Startup

```mermaid
sequenceDiagram
    actor User
    participant App as Whereisit
    participant Theme as theme.py
    participant DB as SQLite
    participant OS as Windows

    User->>App: Launch executable
    App->>OS: Enable DPI awareness and load bundled icon font
    App->>Theme: Build the interface theme
    Theme->>Theme: Read prefs.json for UI preferences
    App->>DB: init_db()
    DB->>DB: Create files, locations, settings tables if needed
    App->>User: Show main search window
```

Security notes:

- No network calls are made during startup.
- First-use suggestions can read HKCU OneDrive and Explorer known-folder paths and
  local drive configuration. These reads do not access credentials or start a scan.
- Database creation is local to the user's profile.

### 9.2 Add Local Folder or Drive

```mermaid
sequenceDiagram
    actor User
    participant UI as Manage Locations
    participant DB as SQLite
    participant OS as Windows Folder Picker

    User->>UI: Click Add folder
    UI->>OS: Show folder picker
    User->>OS: Select folder or drive
    OS-->>UI: Return selected path
    UI->>UI: Normalize path and classify source
    UI->>DB: INSERT OR IGNORE location(path, type)
    UI->>User: Refresh location list
```

Security notes:

- The user explicitly selects the path.
- Adding a location does not immediately read files unless indexing is started.
- Paths containing `onedrive` are classified as OneDrive for display/source
  filtering.

### 9.3 Add Network Path

```mermaid
sequenceDiagram
    actor User
    participant UI as Manage Locations
    participant DB as SQLite

    User->>UI: Click Add network path
    UI->>User: Prompt for UNC path or mapped drive
    User->>UI: Enter path
    UI->>DB: INSERT OR IGNORE location(path, "network")
    UI->>User: Refresh location list
```

Security notes:

- Whereisit does not ask for or store credentials.
- Authentication and authorization are handled by Windows when the path is later
  indexed or opened.
- Network traffic may occur later if the configured path is a UNC path or mapped
  network drive. This is SMB/filesystem access, not HTTP/API telemetry.

### 9.4 Detect OneDrive / SharePoint Sync Roots

```mermaid
sequenceDiagram
    actor User
    participant UI as OneDrive Dialog
    participant OD as onedrive.py
    participant Reg as HKCU OneDrive Registry
    participant Home as User Home Directory
    participant DB as SQLite

    User->>UI: Click Detect OneDrive
    UI->>OD: find_onedrive_roots()
    OD->>Reg: Read OneDrive account UserFolder values
    OD->>Home: Fallback scan for folders named OneDrive*
    OD-->>UI: Return local sync root paths
    User->>UI: Select roots or subfolders
    UI->>DB: INSERT OR IGNORE location(path, "onedrive")
    UI->>User: Ask whether to build index now
```

Security notes:

- The app does not authenticate to Microsoft, call Microsoft Graph, or access
  SharePoint Online directly.
- It indexes only local paths already present on the machine through OneDrive.
- Registry access is read-only and under `HKEY_CURRENT_USER`.

### 9.5 Build or Refresh Index

```mermaid
sequenceDiagram
    actor User
    participant UI as Whereisit UI
    participant DB as SQLite
    participant IDX as FileIndexer Thread
    participant FS as Windows Filesystem

    User->>UI: Click Index now or press F5
    UI->>DB: Read enabled locations
    UI->>IDX: Start background indexing thread
    loop For each configured location
        IDX->>DB: Compare entries with existing location rows
        IDX->>FS: Enumerate directories with os.scandir()
        FS-->>IDX: Return entries allowed by user permissions
        IDX->>FS: Read metadata from the directory listing itself
        IDX->>DB: Apply changed/new rows and remove vanished rows in batches
        IDX->>DB: Update location count and last indexed timestamp
    end
    IDX->>UI: Completion callback
    UI->>User: Show index count/status
```

Security notes:

- The app reads filesystem metadata, not file contents.
- Inaccessible paths raise OS errors and are skipped.
- Symlinked and junction directories are listed but never descended into.
- Known system/recycle directories are pruned from traversal.
- Incremental refresh applies changed/new/deleted metadata for locations actually
  rescanned; it does not establish who made a remote change.

### 9.6 Search

```mermaid
sequenceDiagram
    actor User
    participant UI as Search UI
    participant DB as Primary SQLite index
    participant EXT as External read-only indexes
    participant Merge as Global result merge

    User->>UI: Type query
    UI->>UI: Debounce for 40 ms
    UI->>DB: search_files(query, limit, filters)
    UI->>EXT: search_files(query, limit, filters)
    DB-->>Merge: Bounded page in global order
    EXT-->>Merge: Bounded page in global order
    Merge-->>UI: Merged page with index identity
    UI->>User: Render matching file names, paths and origins
```

Security notes:

- Search operates only against local SQLite metadata indexes: the primary index
  and any enabled external snapshots. No content search or cloud API is used.
- External databases are opened read-only and cannot be modified by a search.
- Query text, source filters, type filters and index-origin filters are passed as
  bound SQL parameters. External indexes use the same matching and filtering
  rules; an external index without compatible FTS5 falls back to LIKE.
- Results are capped at 3,000 rows (`_MAX_VISIBLE`); each index contributes a
  bounded candidate page and the rows are globally merged. Entire external
  databases are never loaded into memory.
- Search queries are kept locally (the most recent 50, in the History view) so they
  can be re-run. They are never transmitted and can be cleared at any time.

### 9.7 Open, Open Containing Folder, or Copy Result

```mermaid
sequenceDiagram
    actor User
    participant UI as Results List
    participant OS as Windows

    User->>UI: Double-click or choose context menu action
    UI->>OS: Resolve recorded path or explicit mapping
    UI->>OS: Check whether resolved path exists
    alt Open file
        UI->>OS: os.startfile(resolved path)
    else Open containing folder
        UI->>OS: explorer /select,resolved path or explorer folder
    else Copy
        UI->>OS: Write selected path/name to clipboard
    end
```

Security notes:

- Opening a file delegates handling to Windows and the file's associated
  application.
- Whereisit does not parse or execute file contents itself.
- For an external result, the original path wins when it is accessible.
  Otherwise only an explicit user-configured prefix mapping is applied; the
  relative path is preserved and mapping traversal outside the target prefix is
  rejected.
- Unavailable results remain searchable and produce an explanatory message; no
  remote mapping is guessed and no network share is mounted.
- Clipboard writes happen only in response to an explicit user action.

### 9.8 Remove Location

```mermaid
sequenceDiagram
    actor User
    participant UI as Manage Locations
    participant DB as SQLite

    User->>UI: Select location and click Remove
    UI->>User: Confirm removal
    User->>UI: Confirm
    UI->>DB: Delete location row
    UI->>DB: Delete indexed file rows where drive equals removed path
    UI->>User: Refresh location list
```

Security notes:

- Removing a location also removes indexed metadata for that configured root.
- It does not delete source files or folders.

### 9.9 Build and Package

```mermaid
sequenceDiagram
    actor Dev as Developer
    participant Build as Clean Windows Build Machine
    participant PY as Python/PyInstaller
    participant Package as Release Package

    Dev->>Build: Provide reviewed source package
    Build->>PY: Set up Python 3.13.2
    Build->>PY: Install pinned PyInstaller 6.22.3
    Build->>PY: Build with pinned toolchain and recorded command
    Build->>Package: Zip Whereisit.exe for distribution
```

Security notes:

- Build commands are visible in `build.bat` and `build.spec`; the test suites are run
  from the repository before packaging.
- Runtime application dependencies are Python standard library plus bundled
  static assets.
- PyInstaller is a build-time dependency.
- Current build does not use code signing.

### 9.10 Attach or Refresh an Additional Read-Only Index

```mermaid
sequenceDiagram
    actor User
    participant UI as Settings — Search indexes
    participant Registry as search_indexes.json
    participant V as indexes.py validation
    participant DB as External SQLite snapshot

    User->>UI: Add existing index (.db)
    UI->>V: Probe chosen file
    V->>DB: Open with SQLite read-only mode
    V->>DB: PRAGMA quick_check and schema inspection
    alt Valid Whereisit schema
        V->>Registry: Store id, name, path, status and mappings
        UI->>User: Show enabled, available index
    else Missing, corrupt or incompatible
        V-->>UI: Reject with status and reason
        UI->>User: Explain, do not modify the file
    end
    User->>UI: Refresh after replacing the snapshot
    UI->>Registry: Re-open and revalidate the new file
```

Security notes:

- The primary database is never overwritten, migrated or merged when an
  external index is attached.
- External databases are opened read-only with `PRAGMA query_only`; writes,
  schema migration, rebuilds and filesystem watchers are not started.
- Validation checks SQLite integrity and the required Whereisit `files`
  columns before the index is accepted.
- A missing, corrupt or incompatible file is reported gracefully and is not
  searched.
- The registry is a separate local JSON file, not a table in either index.
- A replaced snapshot is revalidated on refresh; searches always open a fresh
  read-only connection.

### 9.11 Configure an Explicit Path Mapping

```mermaid
sequenceDiagram
    actor User
    participant UI as Settings — Map paths
    participant Registry as search_indexes.json
    participant OS as Windows filesystem

    User->>UI: Enter recorded prefix and accessible folder
    UI->>UI: Normalise Windows paths and reject traversal
    UI->>Registry: Store explicit mapping for this index
    User->>UI: Select an external result
    UI->>OS: Check original path, then mapped path
    OS-->>UI: Accessible or unavailable
    UI->>User: Show Available / Unavailable and resolved location
```

Security notes:

- Whereisit never guesses a remote mapping. The longest matching explicit
  prefix wins.
- The relative path is preserved, and a mapping cannot escape its configured
  target prefix.
- No mapping rewrites records in the external database.
- Accessibility is checked with the current user's normal Windows access; no
  authentication or restriction bypass is attempted.
- If neither path is accessible, the result remains searchable and the UI
  explains why it could not be opened.

## 10. Security Design Controls

| Control area | Current design |
|---|---|
| Least privilege | Runs under standard logged-in user context; no admin requirement |
| Authentication | None in app; Windows and OneDrive own authentication |
| Authorization | Enforced by Windows filesystem permissions |
| Data minimization | Stores metadata only; no contents, hashes, credentials, or tokens |
| Local storage | SQLite database and preferences under user profile |
| Input handling | Search SQL uses parameterized values; network paths are stored as user-provided filesystem paths |
| External communication | No HTTP clients, sockets, telemetry, analytics, cloud APIs, or listener ports in application code; file URIs are encoded locally without a network library |
| Filesystem traversal | User-confirmed roots only; inaccessible paths skipped; symlinked/junction directories never descended into |
| External indexes | User-selected snapshots validated then opened read-only/immutable where possible; no migration, rebuild, writes or watchers |
| Path resolution | Original path used when accessible; otherwise only explicit, normalised prefix mappings; parent traversal rejected; no guessed shares |
| User consent | First-use suggestions are reviewed before Start; attaching/removing an index and configuring a mapping are explicit actions; removal requires confirmation |
| Process launch | Opens files/folders only from explicit result actions |
| Build transparency | Source, PyInstaller spec, and build helper script are reviewable |

## 11. Abuse Cases and Mitigations

| Abuse case | Mitigation in current design | Residual risk |
|---|---|---|
| User indexes a folder containing sensitive file names | User must explicitly confirm and start indexing the location; data remains local | Local database may reveal sensitive names/paths to software running as that user |
| User indexes a very broad drive or share | User-selected scope; stop indexing button; skips common system directories | Performance impact or large local database |
| App tries to access files beyond user permission | Windows ACLs enforce access; `OSError` paths are skipped | None beyond existing user access |
| App exfiltrates index data | No app-layer network code or telemetry paths present | Malware or other software on the machine is outside this app's control |
| Query injection into SQLite | Parameterized search values | LIKE fallback builds clause count from keyword count but uses bound parameters for keyword values |
| Malicious or misleading external index | User selects the file; integrity/schema validation rejects invalid files; opened read-only; results are labelled with their origin | A valid but deliberately misleading snapshot can still contain false metadata |
| External index modified while attached | Writes are blocked by read-only mode; a replaced file is revalidated on refresh and opened fresh on each search | A user/process with direct filesystem access can replace the file between searches |
| Unintended local path from a mapping | Mapping requires an explicit recorded prefix and target; longest prefix wins; relative path preserved; parent traversal rejected; target boundary checked | A user can still map to a folder they already have permission to read |
| Malicious file opened from result | App delegates to Windows and associated file handler only after user action | Opening unsafe files is an OS/user endpoint risk, not unique to Whereisit |
| Tampered release artifact | Build can be repeated from reviewed source | No code signing currently; release integrity relies on the published source and the source manifest |

## 12. Residual Risks and Recommended Decisions

| Risk | Current level | Decision needed |
|---|---|---|
| Metadata sensitivity of `index.db` | Medium | Decide whether local user-profile ACLs are sufficient or whether DB encryption/controlled location is required |
| Unsigned executable | Medium | Decide whether code signing is required before wider use |
| PyInstaller heuristic AV flags | Medium | Build from reviewed source; allowlist by hash or sign the executable (decision open) |
| Network share indexing load | Low/Medium | Decide whether to restrict allowed roots or document expected SMB access patterns |
| Build dependency pinning | **Resolved** | PyInstaller pinned to `==6.22.3` in `requirements.txt`; the previous floating pin could have pulled a version affected by GHSA-9fxf-4qw3-ghmr, and 6.22.3 also fixes the junction launch failure seen in 6.22.1 and limits that validation to elevated processes |
| Automated test coverage | **Ongoing** | Functional, UI, multi-index, packaged-smoke and performance suites cover known regressions |
| Stale metadata until reindex | Medium | Users can update the index with F5. Automatic refresh is planned for a future build. External snapshots are refreshed explicitly after replacement. |
| SharePoint actor attribution | Medium | Activity shows local index differences, without an editor identity; use Microsoft 365 audit/version history for attribution |
| Trust in an external index snapshot | Medium | Only attach snapshots from a trusted source; validation proves format and readability, not truth or provenance of the recorded paths |
| Path mappings | Low/Medium | Review mappings before use; a mapping uses the current user's existing access and should point only to a local or network folder you are authorised to use |

## 13. Verification plan for reviewers

### Source review checks

- Confirm no use of `requests`, `urllib`, raw `socket`, HTTP clients, telemetry SDKs,
  or listener/server modules.
- Confirm `onedrive.py` reads local OneDrive configuration only and does not call
  Microsoft APIs.
- Confirm `indexer.py` enumerates with `os.scandir()` (metadata served from the directory
  listing, no per-file round trip) and never descends into symlinked or junction directories.
- Confirm `database.py` stores metadata fields only and uses bound SQL parameters
  for query input.
- Confirm `indexes.py` opens external databases with `mode=ro`/`query_only`,
  performs no schema migration or writes, and applies only explicit mappings.
- Confirm `main.py` launches Explorer/open actions only from explicit user actions.
- Confirm `build.spec` includes only local Python source and bundled UI assets.
- Confirm `build.bat` and `build.spec` match the documented build process.

### Runtime observation checks

Use Sysinternals Process Monitor:

- Expected writes:
  - `%USERPROFILE%\.whereisit\index.db`
  - SQLite sidecar files such as `index.db-wal` and `index.db-shm`
  - `%USERPROFILE%\.whereisit\prefs.json` when UI preferences change
  - `%USERPROFILE%\.whereisit\search_indexes.json` when an external index is
    registered, enabled, refreshed or mapped
- Expected external-index reads:
  - the user-selected external `.db` snapshot, opened read-only
  - no writes to the external snapshot; a closed snapshot should not gain
    `-wal`/`-shm` sidecars
- Expected registry reads:
  - `HKCU\Software\Microsoft\OneDrive\Accounts` (OneDrive folder detection only)
- Expected child processes:
  - `explorer.exe` when opening a folder/result on Windows
- Expected filesystem reads:
  - User-selected index roots
  - Bundled icon/font assets

Use Wireshark or endpoint telemetry:

- No HTTP/HTTPS calls should be observed from the app.
- No DNS lookups should be required by the app.
- SMB/network filesystem traffic may be observed only when indexing or opening a
  user-configured network location.

### Data inspection checks

- Open `%USERPROFILE%\.whereisit\index.db` with a SQLite viewer.
- Confirm `files` rows contain file metadata only.
- Confirm no file contents, hashes, credentials or tokens exist; confirm query history and favorites are local-only and clearable.
- Confirm `search_indexes.json` contains only names, paths, status/mappings and no file contents or credentials.
- Confirm an external `.db` is unchanged after registration, search, disable, remove and mapping operations.
- Remove a configured location and confirm matching rows are deleted.

## 14. Suggested Walkthrough Agenda

1. Confirm the application scope and user problem.
2. Review high-level architecture and trust boundaries.
3. Walk through each process flow in section 9.
4. Inspect source code for data collection, storage, network behavior, and process
   launch behavior.
5. Run the app in a monitored environment and compare observed behavior with
   section 13.
6. Decide on residual risks in section 12.
7. Record required follow-up actions such as code signing, dependency pinning,
   extra tests, or deployment constraints.

## 15. Open Security Questions

- Should the SQLite metadata index be encrypted, access-controlled beyond user
  profile ACLs, or stored in a designated application data location?
- Is indexing full UNC paths acceptable for the intended users?
- Should the app restrict selectable locations to a configured allowlist?
- Is code signing required before distribution?
- Should release creation happen from a controlled build pipeline?
- Should PyInstaller be pinned to an exact reviewed version? **Answered:** yes — pinned to `==6.22.3` after the GHSA-9fxf-4qw3-ghmr check and the 6.22.1 junction regression.
- Is a formal data retention policy needed for indexed metadata?

## 16. Evidence Map

| Claim | Evidence |
|---|---|
| Local SQLite database under user profile | `database.py` constants `APP_DATA` and `DB_PATH` |
| Metadata-only index | `database.py` schema and `indexer.py` record creation |
| User-selected roots | `main.py` Manage Locations dialog |
| OneDrive is local detection only | `onedrive.py` |
| No traversal into symlinks/junctions | `indexer.py` `os.scandir()` with the `_is_junction()` guard |
| Search query parameterization | `database.py` `search_files()` |
| External indexes are read-only | `indexes.py` `open_readonly()`, `PRAGMA query_only`, `_query_one()` |
| External index validation | `indexes.py` `probe_index()` and `tests/test_multi_index.py` |
| Explicit path mappings | `indexes.py` `resolve_path()`, `_mapping_target()`, `main.py` `PathMappingsDialog` |
| Cross-index global paging | `indexes.py` `_multi_search()` and `tests/test_multi_index.py` |
| Explicit open/copy actions | `main.py` result action handlers |
| UI preferences local only | `theme.py` / `store.py` preference functions (`prefs.json`) |
| Index refresh requires a user action | `main.py` indexing entry points |
| PyInstaller build | `build.spec` and `build.bat` |
| Build process | `build.spec` and `build.bat` |

---

## 17. For IT — executable provenance, the build, and AV/EDR heuristics

### 17.1 Where the executable comes from

| Question | Answer |
|---|---|
| Downloaded as a vendor executable from the internet? | No; the executable is built locally from the recorded source and pinned build dependencies |
| Obtained from a third-party vendor? | No |
| Purchased or installed from outside the project? | No |
| Built from source in this repository? | **Yes** |
| What language is it written in? | **Python** |
| How is the executable produced? | Python source → PyInstaller (open-source packaging tool) |
| Is the source available for review? | **Yes** — the source package listed in `SOURCE_MANIFEST.txt` |
| Runtime third-party components | **None** — Python standard library only (§17.4) |

### 17.2 What PyInstaller does

PyInstaller is the most widely used open-source tool for packaging Python applications into
standalone executables. It does **not** compile Python into native machine code: it bundles the
Python interpreter together with the application's modules into a single `.exe`, so the end user
does not need Python installed. The result is functionally identical to running `python main.py`
— the same code, self-contained. This is standard practice in enterprise Python development.

- Project: <https://pyinstaller.org> · Licence: GPL with a runtime exception (free for commercial use)

### 17.3 Build pipeline

1. Reviewed source package — the files listed in `SOURCE_MANIFEST.txt`.
2. Clean Windows build machine with **Python 3.13.2** (CPython, Windows x86-64).
3. `python -m pip install -r requirements.txt -r requirements-build.lock` — installs **PyInstaller 6.22.3**, pinned and
   vulnerability-checked.
4. `build.bat` invokes `python -m PyInstaller --noconfirm --clean` with the
   recorded work and distribution paths.
5. Output: `dist\Whereisit-0.1.24\Whereisit.exe` (one-file, windowed).

Both `build.bat` and `build.spec` are part of the source package and can be inspected in
full. The build is repeatable, and the executable it produces can be compared by SHA-256.
`SOURCE_MANIFEST.txt` records the source-side hashes.

### 17.4 Runtime libraries

Every Python package imported by the application at runtime is part of the
**standard library**. The one-file executable also contains PyInstaller's
bootloader and a Tabler icon font. Their notices are in `THIRD_PARTY_NOTICES.md`;
the build package pin is in `requirements.txt`.

| Library | Source | Purpose |
|---|---|---|
| `tkinter` | Python stdlib | GUI framework |
| `sqlite3` | Python stdlib | Local metadata index |
| `threading`, `queue` | Python stdlib | Background indexing and result delivery |
| `os`, `sys` | Python stdlib | Filesystem access and process paths |
| `datetime`, `time` | Python stdlib | Timestamps and log rotation |
| `json` | Python stdlib | `prefs.json` and `locations.json` |
| `subprocess` | Python stdlib | Delegating open actions to Windows |
| `shutil`, `tempfile` | Python stdlib | Private temporary copy of a live WAL snapshot when the source folder cannot provide shared memory; removed on connection close |
| `uuid` | Python stdlib | Local identifier for an external index registry entry |
| `ctypes` | Python stdlib (Windows) | Native window controls and drive classification |
| `winreg` | Python stdlib (Windows) | Read the OneDrive *path* from `HKCU` (read-only) |
| `logging` | Python stdlib | Rotating diagnostic log |
| `platform` | Python stdlib | Versions in the diagnostics block |

There are **no pip-installed third-party packages** required to run the application.
No networking library is imported: SQLite file URIs are percent-encoded locally.

### 17.5 Why AV / EDR may flag a PyInstaller executable

Security tooling commonly flags PyInstaller-packaged executables. The usual reasons:

1. **Compression** — the bundled interpreter is compressed, and the decompression stub
   resembles the packers malware uses.
2. **Heuristics** — an embedded interpreter is an "unusual" shape for a business executable.
3. **No code signing** — the executable is unsigned, which attracts extra scrutiny.
4. **Generic signatures** — some products carry generic "Python executable" signatures
   regardless of content.

Evidence for the reviewer to evaluate an alert:

- The source is available in full for review against this document.
- The application makes **no application-layer network connections** — verifiable with a
  network monitor.
- Application data writes go under `%USERPROFILE%\.whereisit`; the one-file
  packager may also extract temporary runtime files — verifiable with Process Monitor.
- It reads only filesystem metadata the logged-in user could already see in Explorer.
- The build command and binary hash are recorded for independent comparison.

An alert must be investigated in the target environment; this document does not
classify any specific detection as a false positive.

### 17.6 Recommended verification steps for IT

1. **Review the source package** — every module, `build.spec` and `build.bat` is readable.
2. **Run it in a sandbox** and observe application-layer outbound traffic, file
   writes and registry activity. SMB for a selected network share and OneDrive
   sync by Windows are separate traffic to account for.
3. **Process Monitor (Sysinternals)** — observe file and registry operations in real time and
   compare them with §13.
4. **Wireshark or endpoint telemetry** — inspect the packaged process and the
   Windows SMB/sync activity separately.
5. **Allowlist by hash**, not by filename, once verified — compare with the hash you record
   for your own build.
6. **Rebuild it independently** (`build.bat`) and compare the resulting executable hash with the
   recorded one.

Security reviewers are welcome to review the source in full or reproduce the build.
