# Whereisit — Performance Plan

Historical options and implementation results for making the app fast at scale.
The newest measurements below use a real synthetic **4,000,000-row SQLite index**.
The older tiers further down are proposals unless their implementation is
explicitly recorded.

## Four-million-row implementation — 2026-10-20

Measured on a Windows test endpoint, Python 3.13.2 / SQLite 3.45.3. Query figures
are medians of three runs against the same generated database, with OS caches
warm after seeding. They measure the database call, not keystroke-to-paint latency.
The measurements below are the maintained summary. `tools/bench.py` reproduces the
method on a synthetic index.

| Operation | Before | After |
|---|---:|---:|
| First 500 matches for `report` | 1,456 ms | 4.4 ms |
| First 500 matches for `q1` | 1,685 ms | 3.8 ms |
| Mixed query `report q1` | 1,389 ms | 4.2 ms |
| `report`, Network + Documents filters | 13,119 ms | 5.3 ms |
| Rare numeric substring | 8.5 ms | 5.5 ms |
| Recents | 118 ms | 4.3 ms |
| Recents, one source | 92 ms | 4.5 ms |
| Explicit name sort of 500,000 matches | 1,362 ms | 727 ms |
| Ingest 4,000,000 generated rows | 257 s | 153 s |

Ingestion throughput increased from **15,543 to 26,199 rows/second (1.69x)**.
This includes record construction, SQLite indexes and FTS trigger maintenance,
but excludes directory enumeration and the separately measured FTS optimize.
It is not a prediction of SMB or physical-drive crawl speed.

A separate Tk run against the four-million-row database measured **504 ms**
from application construction to first paint and **150 ms** from a query-field
change to painted results, including debounce and background startup work.
These are single observations after imports, not packaged EXE cold-start timings.

## Additional-index search — 2026-11-19

Search across multiple SQLite indexes is bounded by the page request, not by the
size of the databases:

- Each enabled index returns at most `offset + limit + 1` rows in the same global
  order; the application merges those candidate pages and slices the requested
  page. It never loads a complete database into Python memory.
- Interactive search still requests a 500-row page and does not count every
  match. Exact totals, when requested, are summed from per-index `COUNT(*)`
  queries; an unavailable index makes the total a lower bound rather than an
  invented exact value.
- Explicit column sorts are applied consistently in SQL and in the global merge.
  Relevance across indexes uses deterministic name-match ordering because raw
  FTS `bm25` scores are not comparable across different corpora.
- External indexes are opened read-only for each search. A closed snapshot uses
  SQLite immutable mode and creates no sidecars; a live WAL snapshot may need a
  read-only shared-memory file or a private temporary copy.
- Path availability is checked only when a result is selected or opened, on a
  background thread. Search itself does not stat thousands of original paths.
- Facet counts stream matching rows per index and merge the totals; they do not
  materialise result sets.

Limits: adding more indexes increases the number of bounded queries per search,
and an unavailable remote `.db` can add its connection timeout. The candidate
page still avoids whole-database loading, but a deployment with many large
external indexes should be measured on the target endpoint.

Changes:

- Interactive search and Recents fetch 501 rows for a 500-row page. They no longer
  count every match before returning results. `500+ results` is an honest lower
  bound; the final page supplies an exact total. History retains that distinction.
  The database API still defaults to exact totals for callers that need them.
- Default interactive search uses stable index order, avoiding an all-match
  relevance sort. Explicit column sorts still order the whole match set.
- FTS drives the content-table join even with a source filter. The old planner
  could walk every row in a source and repeatedly probe FTS; that caused the
  13-second filtered-search case.
- Typing immediately invalidates stale searches and facets. Debounce is 40 ms,
  result polling 16 ms. Facets wait 200 ms before starting and have a 150 ms
  work budget (connection/cleanup adds a little overhead). Unavailable counts
  display `—`; filters remain usable. Partial counts are never presented as zero.
- Current-schema startup reads metadata without acquiring a write lock. A
  missing location counter no longer causes a full files count on the UI thread;
  its fallback count runs in a cancellable background worker.
- Page append and scrolling draw only the viewport plus a few rows. Height-only
  resizing preserves existing rows, highlighting is applied with the row update,
  and repeated font measurements use a bounded cache.
- Writes use 100-row statements, below SQLite's older 999-parameter limit.
  Unchanged upserts do not rewrite rows. The indexer commits every 10,000 changes
  or after 250 ms at a directory/batch boundary; large directories flush in
  batches. Directory diffs no longer allocate a duplicate set of every path.
  Stopping during enumeration discards the partial listing instead of treating
  unvisited files as deleted.

The files metadata columns, FTS format, runtime dependencies, permissions and
`synchronous=NORMAL` durability setting are unchanged. There is no re-crawl or
index migration required for this change.

### Reproduce

The benchmark creates only synthetic data in an empty directory and refuses to
reuse a directory without its benchmark marker. Allow approximately 1.6 GB per
four-million-row index. Use separate empty directories for ingestion comparisons;
reuse the same database when comparing query paths across revisions.

```powershell
python -X utf8 tools/bench.py --rows 4000000 --directory C:/scratch/wii-benchmark --output before.json
python -X utf8 tools/bench.py --reuse --directory C:/scratch/wii-benchmark --output after.json --ui
```

The second command uses the working tree's current implementation. For a genuine
before/after comparison, run the first command against the earlier revision.
The script prints all runs, medians, Python/SQLite versions, row count, database
size and ingestion throughput. `--ui` briefly opens a real test window.

Validation: database, real-directory indexer, app UI, row-cap/virtualization and
performance regression suites pass. The performance suite checks bounded SQLite
work rather than brittle wall-clock thresholds, plus paging, filters, transaction
rollback, deletion/FTS consistency, no-op updates, startup under a writer lock,
incremental directory diffs and interrupted enumeration. Changed Python files
pass Ruff. Repository-wide lint still has unrelated pre-existing findings.

### Remaining limits

- Explicit sorts of broad matches still visit and sort the matches. The measured
  727 ms case is improved but not instant.
- Rare or absent one/two-character terms, including literal wildcard characters,
  cannot use the trigram index. They may still scan millions of names. Searches
  run off the UI thread and can be cancelled by new input.
- Facet totals that exceed their budget intentionally remain unavailable.
  Expensive exact totals are not on the result-display path.
- Legacy format migration, first-time sort-index creation, integrity checking,
  a cold disk/OS cache, antivirus and one-file EXE extraction have distinct costs.
  Existing full integrity checking remains in the background.
- Four-million-row synthetic results do not establish zero latency on every
  machine or a bound for every query. Real SMB crawl and packaged cold-start
  measurements on the representative test device remain necessary.

Everything below is sized from measurement, not intuition. Benchmarks were run
against a synthetic 1,000,000-row index built with the app's own schema and query
paths; figures extrapolate roughly ×3 for the target device's 3M. Several plausible
"big wins" measured small — those are listed with their real numbers too.

## Targets (the budget to hold every change against)

| Interaction | Target | Today at 3M (est.) |
|---|---|---|
| Keystroke → results (typed query) | < 100 ms | short queries can scan the full index; observed UI hang at 3M |
| Switching modules (Search/Settings/Activity) | < 50 ms | ok after the counts cache |
| Browse with empty box (Recents / one source) | < 150 ms | **~0.6 s** (unindexed sort) |
| Sidebar panel numbers after a query change | < 300 ms background | ~0.8 s background |
| Cold start → window visible | < 1.5 s | unknown (unpack unmeasured) |
| Full re-index of 3M | as short as the media allows | minutes–tens of minutes |

## Tier 1 — same-day wins, no risk (recommended first)

1. **`PRAGMA mmap_size`** — currently **0 (disabled)**.
   Set 256–512 MB so SQLite reads the index through the OS page cache with no
   syscall or copy per page. Measured ~neutral on a *warm* cache here (0.200 →
   0.198 s), which is expected; the win is on **cold pages and large tables**, so
   measure it on the representative test device with a cold file cache. One line, zero risk.
2. **Index the browse/Recents sort: `CREATE INDEX files(modified DESC)`**.
   `recent_files` does `ORDER BY modified DESC` with no index — a sort of every
   row, measured **0.200 s/1M → 0.035 s with the index** (5.7×, and it stays flat
   as the index grows). The index built in **0.6 s/1M**. This is the empty-box
   Browse path the user clicks constantly. Note: indexes are not schema
   *columns*, so the metadata-only schema is unaffected.
3. **`CREATE INDEX files(source)`** — `source_counts` currently scans everything
   (0.061 s/1M, fine, but it runs on every query change); the index makes it
   O(sources). Cheap.
4. **FTS5 `optimize` after a full index pass** —
   `INSERT INTO files_fts(files_fts) VALUES('optimize')` merges the segment
   b-trees. Matters most right after a rebuild, when as-you-type queries scan many
   small segments; it is the single cheapest FTS5 tuning knob.
5. **`PRAGMA optimize` after a pass**: lets SQLite refresh its
   own statistics so the planner picks the right index automatically as the data
   drifts.
6. **Warm the sidebar panels at idle.** The first panel computation on 3M costs
   seconds in the background; trigger it once, shortly after the window is up, so
   the number is simply *there* when the user looks. (Cache work already landed;
   this hides the first computation rather than repeating it.)

## Tier 2 — indexing throughput (the 3M pass)

7. **Parallel walking.** The walk is I/O-bound; one scan per root across a small
   thread pool (`os.scandir` per worker, one writer thread) is the standard
   3–8× win on NVMe and still helps on SMB shares. Keeps every current safety
   property (incremental diff, per-root summary).
8. **Bulk-mode pragmas during a pass**: `synchronous=OFF` + a larger `cache_size`
   + one transaction per root. A crash mid-pass costs the pass, not the index —
   the incremental diff makes the next pass cheap, and "rebuild index" already
   exists as the recovery path.
9. **Skip re-stat of untouched directory trees.** Track each folder's own mtime;
   when it is unchanged, its children cannot have changed names. Cuts the per-pass
   I/O dramatically on the network drives where most of the 3M lives.
10. **Watcher event coalescing per directory.** Already debounced per root; adding
    a per-directory key avoids re-walking a subtree when a build tool touches
    thousands of files in one folder.

## Tier 3 — frontier options (evaluate, don't build blindly)

11. **USN Journal / MFT enumeration** — a journal-based enumeration technique:
    read `$UsnJrnl` (`FSCTL_READ_USN_JOURNAL`, or `FSCTL_ENUM_USN_DATA` for the
    whole MFT) to enumerate or track changes with **zero directory walking**.
    A 3M-file crawl becomes seconds, and change tracking becomes exact.
    **Blocked by the no-admin design**: it needs a handle to the *volume*,
    i.e. administrator rights. Options if ever wanted: (a) an optional helper
    service with its own security review, (b) accept admin for an optional mode,
    (c) stay with the current walk. This is a change to the security story, not
    a tweak.
12. **Roaring-bitmap facet sidecar.** Keep a small derived file (kind/source →
    compressed bitmaps). Facet counts and filtering become microseconds and
    independent of SQL. It is a *cache*, never part of the reviewed schema —
    deletable and rebuildable at will — but it should still be named in the
    data-at-rest documentation.
13. **Segment/tiered inverted index (search-engine style).** The textbook frontier for
    search. **Not recommended**: FTS5 trigram already answers keystrokes in
    milliseconds, so this buys little and costs a large rewrite plus new failure
    modes.
14. **Vectorized/SIMD core (Rust/C++ helper).** A different product decision —
    a new binary, a build toolchain and a fresh security review — and only
    justified if the index ever reaches tens of millions of rows.
15. **Bounded top-K for huge sorts.** Header sorts on a broad match sort the
    whole match (0.370 s/1M measured for one case). Top-K selection (heap of K,
    or index-assisted ordering) caps that at K log K. Only worth it if users sort
    three-million-row result sets.

## Tier 4 — startup (measure before touching)

16. **Time the one-file EXE unpack.** The app logs 0.09–0.13 s from "starting" to
    "window up" — genuinely fast — but that timer begins *after* PyInstaller has
    unpacked ~13 MB to %TEMP% on every launch. That unpack is the only
    unmeasured startup cost and is likely the largest. Measure it (stopwatch from
    process start to the first log line), then choose: (a) accept it, (b) ship
    onedir inside the zip (the distribution is a zip already, so a folder is no
    extra burden), or (c) a splash screen for perceived speed. Do not optimise
    anything else in startup first.

## Web research — additional methods (literature + field sweep)

Sources: general file-indexing literature, Win32 measurement studies, SQLite's
own documentation and field reports of the cloud-sync trap. Numbering continues;
claims taken from outside sources carry bracketed references and the mapping is
in the Sources block.

**What large-scale file indexers do**

17. **Privileged service split.** A common shape for whole-volume indexing is a
   small privileged service that reads NTFS metadata and hands names and change
   events to an unprivileged client. If journal-based indexing is ever revisited
   (item 11), this is the proven shape: the privileged part does the volume read,
   and the app receives names only.
18. **Index only what is sorted.** Indexing exactly the columns that sorting and
   filtering use keeps response times predictable. For Whereisit, every sortable
   column — modified, size, name — should carry an index (extends item 2).
19. **Journal-based enumeration.** Reading the Master File Table and USN Journal
   per NTFS volume can create and maintain an index with zero directory walking.
   Same admin constraint as item 11.

**Win32 enumeration (measurable; reachable from Python via ctypes)**

20. **FIND_FIRST_EX_LARGE_FETCH.** A flag making directory queries use a larger
   buffer: measured **2× faster on a cold HDD walk (54.7 s → 27.8 s)**, with
   most of the win in `FindNextFileW`.[1] But an earlier benchmark on a *warm
   SSD* measured it as a *loss* (≈0.95 s → ≈1.45 s).[4] Verdict: a per-volume,
   measure-first option — likely a win on the network shares where most of the
   3M live, likely neutral-to-negative on NVMe.
21. **NtQueryDirectoryFileEx / GetFileInformationByHandleEx.** Both let the
   caller supply a large buffer (64 KB+) and can return file IDs and timestamps
   per entry in the same call, cutting per-file round trips,[2][3] and the
   buffered variant supports async I/O.[2] `os.scandir` does not expose these;
   the app can reach them the way it already reaches `ReadDirectoryChangesW` —
   stdlib ctypes, no new dependency.
22. **Parallel enumeration** is independently confirmed: recursive walks across
   a small thread pool with a work queue showed large speed-ups, with 99%+ of
   time waiting on I/O.[1] Large buffers only help directories with many
   entries.[3]

**SQLite (from SQLite's own documentation)**

23. **`PRAGMA threads`** — multi-threaded sorting: sort operations start helper
   threads once the data exceeds a threshold.[6] Directly targets the measured
   0.370 s/1M broad-match sort; pairs with a larger `cache_size`.
24. **`mmap_size`** — disabled by default; "usually 256MB or larger"; faster
   because content "need not be copied between kernel and user space", "mostly
   a benefit for queries"; and candidly, "performance does not always increase
   with memory-mapped I/O".[5] Matches the warm-cache neutral result measured
   here — decide with a cold-cache test (item 1).
25. **FTS5 content-mode audit.** FTS5 supports external-content and contentless
   variants that avoid storing a second copy of the text; if the app's index is
   not already external-content, switching could cut index size substantially.
   Verify the schema before counting on it.
26. **`secure_delete` stays ON.** SQLite can overwrite freed pages so deleted
   rows are unrecoverable — for a database of filenames that is a *privacy
   feature*, not a knob to give away.

**The cloud-placeholder trap (new — and not only a performance matter)**

27. **Files On-Demand placeholders hydrate on ANY access, including a plain
   stat** — "Whether you use file system APIs, the Command Prompt, or a desktop
   or a UWP app to access a placeholder file, the file will hydrate" — and a
   field report measured an agent pulling **53 MB/s of downloads** while merely
   searching for a directory.[8] The placeholder is detectable per entry via
   `FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS`, also exposed to Python as
   `st_file_attributes` on Windows.[7] Whereisit walks user-chosen locations,
   which include OneDrive trees; a walk that touches placeholder metadata can
   thus *download cloud content* — a quiet network side effect that deserves
   careful review. Plan: detect the attribute during enumeration, store a
   "cloud-only" marker, report placeholder counts in the pass summary, and
   offer "skip cloud-only placeholders".
28. **Benchmark discipline addition.** Empty the OS standby list (Sysinternals
   RAMMap) before cold measurements — the LARGE_FETCH studies show warm-cache
   numbers can invert a verdict.[1][4]

## Implementation status (Tier 1 — shipped 2026-09-28)

Implemented and verified, **no schema change, no new dependency, no network
behaviour change** (the security posture held; the suites passed):

1. ✅ **`PRAGMA mmap_size=256MB`** and **`PRAGMA threads=4`** on every connection
   (cache raised 32→64 MB at the same time).
2. ✅ **`files(modified DESC)` + `files(source, modified DESC)` indexes** — built
   idempotently in a background thread at startup (first build 1.4 s per 1M
   rows; ~4 s at 3M, once). Indexes are not schema *columns*: the metadata-only
   design is untouched and verified. **Measured: browse/Recents 0.150 → 0.028 s
   per 1M rows (5.4×); per-source 0.157 → 0.014 s (11×).**
3. ✅ **FTS5 `optimize`** after the session's first completed index run.
4. ✅ **`PRAGMA optimize`** after a completed index run so the planner keeps fresh
   statistics. It was moved off the UI thread after a 3M-item installation
   exposed a slow shutdown.
6. ✅ Sidebar warmth was already in place (counts computed off-thread at build
   with the cache from the earlier pass); no change needed.

**Tier 2 assessment:** parallel walking is **already implemented** — the walker
runs 16 scan workers per network source / 2 per local disk behind a single
database writer with batched commits, so items 7–8 reduce to "keep". Item 9
(directory-mtime skipping) and item 10 (per-directory watcher coalescing) are
*not* in this change set — both change crawling behaviour and deserve their own
measurement round. Tier 3 remains a deliberate design decision (items 11–15, 27).

## Search responsiveness follow-up (2026-10-08)

The representative test device exposed two UI-thread waits that the 1M-row query benchmarks did
not cover. The first one or two typed characters use the correct LIKE fallback,
but its full-table count and sort were run by Tk. Closing also waited for the
indexer and ran `PRAGMA optimize` on Tk, potentially waiting for a database lock.

Search and Recents queries now run on one daemon worker. New input cancels a
running SQLite statement through its progress handler, and only the newest
result reaches Tk. Sidebar counts are also cancelled when superseded. Closing
signals the indexer and watcher and destroys the window without a join or
database maintenance; `PRAGMA optimize` runs after a completed index pass.
The existing UI and database suites cover the async flow, cancellation, and
nonblocking close. End-to-end latency on the actual 3M-item work index still
needs measurement.

## What NOT to do

- **No schema changes.** The metadata-only design fixes the index columns; a derived cache
  (item 12) is the only acceptable shape for new state.
- **No admin, no service, no elevated helper** without a deliberate design decision
  (item 11 is the only place that constraint bites).
- **No content indexing / no separate search engine.** Scope and the metadata-only design both hold
  the line at names, paths and metadata.

## Instrument first

Add `tools/bench.py`: generates a synthetic index of N rows (the schema and query
paths used here already), times a fixed menu of interactions, and prints a table.
Every perf claim — including the ones in this document — should be reproducible
by running it on the machine that feels slow. Suggested order of work: Tier 1 →
Tier 2 → re-measure → Tier 4 stopwatch → revisit Tier 3 only if the numbers say
so.
## Sources

[1] https://blog.s-schoener.com/2024-06-09-find-first-large-fetch — How much does FIND_FIRST_EX_LARGE_FETCH help? - Schoener
[2] https://blog.s-schoener.com/2024-06-24-find-files-internals — NtQueryDirectoryFileEx instead of FindFirstFile - Schoener
[3] https://blog.s-schoener.com/2024-06-26-get-file-information-by-handle — GetFileInformationByHandleEx - Schoener
[4] https://ariccio.com/2015/01/13/how-fast-are-findfirstfilefindfirstfileex-and-cfilefind-actually — How fast are FindFirstFile/FindFirstFileEx - Riccio
[5] https://www.sqlite.org/mmap.html — Memory-Mapped I/O - SQLite
[6] https://sqlite.org/compile.html — Compile-time Options (threads, PMA size) - SQLite
[7] https://blog.mnmnote.com/posts/your-cloud-drive-dehydrated-your-notes — Cloud placeholders and the Files On-Demand trap
[8] Field report — Windows directory traversal hydrates cloud placeholders
