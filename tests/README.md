# Whereisit tests

Standalone suites — each file is a script that seeds its own scratch index under
`%TEMP%`, exercises the real modules, and exits non-zero on the first failure.
No pytest required (nothing here needs a test runner or a network).

```bat
cd tests
python test_erase.py        :: isolated data removal and snapshot preservation
python test_database.py     :: SQLite layer: queries, paging, schema/format gate
python test_multi_index.py  :: additional read-only indexes, global paging, mappings
python test_indexer.py      :: a real index run over a real folder tree
python test_app_ui.py       :: the window: search, file-type filters, views, preview, logging
python test_adaptive_layout.py :: sidebar, settings, and preview at high zoom
python test_window_frame.py :: integrated controls, native resize/Snap, maximise and minimise
python test_packaged_drag.py :: built-EXE smoke: drag and resize every edge/corner
python test_column_resize.py :: guide, tooltip, commit/cancel/reset across modes and scales
python test_row_cap.py      :: the result-list row cap
python test_performance.py  :: bounded search work, batching and incremental correctness
python test_sources.py      :: mapped drives, source labels and existing-index repair
python test_guided_setup.py :: first-run suggestions, selection, and single-guide launch
python test_simple_list.py   :: history/list rows, selection and scrolling
```

| Suite | Covers |
|---|---|
| test_erase.py | Confirmed deletion removes the registry and rotating logs while preserving snapshots and unrelated files |
| `test_database.py` | Short-query LIKE fallback, wildcard escaping, SQL-side ordering, paging, source + kind filters, error surfacing, legacy/plain-table format migration |
| `test_multi_index.py` | Read-only external indexes, registry persistence, cross-index global paging/sorting, source + index filters, duplicates, invalid/unavailable databases, WAL snapshots, offline paths and explicit prefix mappings |
| `test_indexer.py` | Walking a real tree, skipped-path accounting, source tagging, log output |
| `test_app_ui.py` | Search, paging, sorting, file-type filters, preview, other views, Activity manual refresh and legacy auto-refresh preferences, error handling, theme switching and diagnostics |
| `test_adaptive_layout.py` | Sidebar and Settings scrolling at high zoom, and responsive preview hide/restore |
| `test_window_frame.py` | Native window controls, resize/Snap hit areas, real mouse dragging and resizing, and search after minimizing and stopping a simulated stalled network scan |
| `test_packaged_drag.py` | Built executable starts with isolated data, minimizes and restores, and responds to real mouse moves and resizes |
| `test_column_resize.py` | Full-height guide and pixel tooltip; stable rows during preview; matching committed boundary, saved widths, Escape, limits and double-click reset in files/Activity, light/dark and 100%/150% scale |
| `test_row_cap.py` | The display cap, viewport-only painting, scrolling, and honest lower-bound totals in results/history |
| `test_performance.py` | Bounded first-page SQL work, exact/partial paging, filters and sorting, facet budgets, startup without a write lock, batch rollback/FTS consistency, incremental diffs and scan cancellation |
| `test_sources.py` | Windows drive-root detection, UNC/extended paths, per-page probe caching, OneDrive precedence, result labels, incremental retagging, cancellation/resume and busy-writer retry; mapped drives are simulated, no network mapping or administrator rights required |
| `test_guided_setup.py` | Read-only OneDrive/mapped/local suggestions, parent/child deduplication, checked-location selection, and first-launch guide instead of stacked prompts |
| `test_simple_list.py` | History/list row rendering, keyboard selection and scrolling |

Notes:

- `WHEREISIT_DATA_DIR` is set per suite, so the tests never touch the real
  `%USERPROFILE%\.whereisit` index.
- The UI suites need a Windows session with a display (they build a real Tk window).
- Both themes are exercised; nothing asserts on pixel colours.
- On Windows consoles without UTF-8, run the suites with `python -X utf8`.
- `tools/bench.py` generates a separate synthetic index for scale timings; see
  `Documentation/PERFORMANCE.md` for the four-million-row measurements.
