# Whereisit

**Find files across Windows folders, mapped drives and synced libraries in one search.**

Choose which folders to index. Whereisit keeps a local catalogue of names, paths, sizes
and dates, so you can find a file even when its network drive is offline. Opening the file
still requires access to the original location or a mapped copy.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/screenshots/search-dark.png">
  <img alt="Whereisit showing Harbour search results, source filters and a selected PDF's details using sample data" src="assets/screenshots/search-light.png">
</picture>

## Try it on Windows 10 or 11

**[Download Whereisit 0.1.24 for Windows x64](https://github.com/Lebbeus1/Whereisit/releases/download/v0.1.24/Whereisit-0.1.24-windows-x64.zip)** · [Release notes and SHA-256 checksum](https://github.com/Lebbeus1/Whereisit/releases/tag/v0.1.24)

Extract the ZIP and open `Whereisit.exe`. Python is included. This build is unsigned,
so Windows may display a warning.

1. Choose **Add folder** and select a small folder you know well.
2. Click **Update index** or press **F5**. Repeat this when files change.
3. Type part of a filename. Filter by source or file type and select a result for details.
4. Double-click a result to show it in Explorer. Right-click to copy its path or add it to Favorites.

**From source** — Install Python 3.11 or later with Tk support. Download and extract the
source, open a terminal in the folder containing `main.py`, then run:

```bat
python main.py
```

The app uses the Python standard library. No account, package installation or administrator
rights are needed to run it from source.

## What gets indexed?

- **Local and shared folders.** Select local folders, mapped drives or UNC paths.
  For SharePoint, use a [locally synced library](Documentation/SHAREPOINT_ONEDRIVE_SETUP.md).
- **Metadata only.** Search uses the index. It does not search document contents.
  Whereisit runs on demand without telemetry or a background service.
- **Additional indexes.** Use **Settings → Search indexes** to attach a trusted Whereisit
  database snapshot read-only. Filter by index or map an old path to its current location.
  Selecting an item checks its availability and may contact the recorded network location.

Treat snapshots like a directory listing. They can reveal names and paths even when
the original files are inaccessible. Keep them private and only open snapshots from
sources you trust.

## Build a portable executable

Run `build.bat` from the project folder. It creates a dedicated environment under
`build`, installs the [locked packages](requirements-build.lock) and writes
`dist\Whereisit-0.1.24\Whereisit.exe`. The reference build uses 64-bit CPython 3.13.2.
See the [build instructions](Documentation/USER_GUIDE.md#manual-steps) to build manually.

## Keyboard shortcuts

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
2. Once the app closes, delete `Whereisit.exe` (or the folder you extracted it into).

Keep any snapshots you want to retain outside the application data folder.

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

## Tests and contributions

Run `python tools/check_manifest.py` to verify a clean checkout. Run each
[standalone test](tests/README.md) in its own process with a Windows desktop.
The two native drag suites move the mouse. Build the executable first for the packaged test.

When submitting a change, include a small example and the test results. Use invented
filenames and remove private paths from logs and screenshots. Keep the runtime free of
third-party dependencies. Report security concerns through the [security policy](SECURITY.md).

For changes to runtime files, regenerate the manifest with `python tools/make_manifest.py`
and include it in the same change.

## Licence

MIT. See [LICENSE](LICENSE).

Bundled third-party components and their licences are listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). The bundled Tabler icon font is
MIT licensed; the full text is in
[Documentation/TABLER_ICONS_LICENSE.txt](Documentation/TABLER_ICONS_LICENSE.txt).
