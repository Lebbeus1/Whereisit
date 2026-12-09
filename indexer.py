"""
Background file-system indexer.

Walks one or more root paths with a pool of scanner threads and diffs each
directory listing against the database, so:

- Network shares index dramatically faster: directory enumeration over SMB
  is latency-bound, so parallel walking hides the round trips, and file
  size/date come from os.scandir's cached stat data instead of a separate
  os.stat round trip per file.
- Re-indexing is incremental: only rows that actually changed are written,
  vanished files/subtrees are removed, and the existing index stays fully
  searchable the whole time (no wipe-and-rebuild).

Read failures are counted (`skipped`) and logged — never swallowed.
"""
import os
import queue
import threading
import time

import applog
import database
from sources import classify_source

log = applog.get_logger(__name__)

_SKIP_DIRS = frozenset({
    "System Volume Information",
    "$RECYCLE.BIN",
    "$Recycle.Bin",
    "Recovery",
    "Config.Msi",
})

_RESULT_QUEUE_MAX = 256     # scanned directories buffered ahead of the DB writer
_PROGRESS_EVERY_DIRS = 200


def _workers_for(source: str) -> int:
    # Directory enumeration over SMB is latency-bound, so parallel walking
    # hides the round trips. Local disks have no latency to hide — there the
    # GIL makes extra scan threads pure overhead, so keep it minimal.
    return 16 if source == "network" else 2


def _is_junction(entry: os.DirEntry) -> bool:
    is_junction = getattr(entry, "is_junction", None)  # Python ≥ 3.12
    try:
        return bool(is_junction()) if is_junction else False
    except OSError:
        return True


class _WalkCounter:
    """Counts directories queued but not yet scanned, to detect completion."""

    def __init__(self):
        self._lock = threading.Lock()
        self._outstanding = 0
        self.done = threading.Event()

    def add(self, n: int = 1) -> None:
        with self._lock:
            self._outstanding += n

    def dec(self) -> None:
        with self._lock:
            self._outstanding -= 1
            if self._outstanding <= 0:
                self.done.set()


_CHANGE_LOG_MAX = 4000        # most changes recorded per run (see _note)


class FileIndexer:
    def __init__(self, callback=None):
        """
        callback(message: str, count: int)
            count == -1 signals completion
        """
        self.callback = callback
        self.is_indexing = False
        self.skipped = 0          # paths/directories a scan could not read
        self.on_finished = None   # app hook: called with {'changes': [...], ...}
        self.changes: list = []   # (action, path, source) for the change log
        self._changes_capped = False
        self._skip_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ── Public API ────────────────────────────────────────────────────────────

    def start(self, locations: list[tuple[str, str]]) -> bool:
        if self._thread and self._thread.is_alive():
            return False
        self._stop = threading.Event()
        self.is_indexing = True
        self._thread = threading.Thread(
            target=self._run, args=(list(locations),),
            daemon=True, name="FileIndexer",
        )
        self._thread.start()
        return True

    def stop(self) -> None:
        self.request_stop()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=10)

    def request_stop(self) -> None:
        """Signal a daemon scan to stop without blocking the UI during exit."""
        self._stop.set()

    @property
    def stop_requested(self) -> bool:
        return self._stop.is_set()

    def wait_stopped(self) -> None:
        """Wait for the writer to close; callers must run this off the UI thread."""
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join()

    # ── Internal ──────────────────────────────────────────────────────────────

    def _notify(self, msg: str, count: int = 0) -> None:
        if self.callback:
            try:
                self.callback(msg, count)
            except Exception:
                log.exception("progress callback raised for %r", msg)

    def _count_skip(self, what: str, error: Exception | None = None) -> None:
        """scandir/stat failures are otherwise invisible: count and log them."""
        with self._skip_lock:
            self.skipped += 1
        if error is None:
            log.debug("skipped %s", what)
        else:
            log.debug("skipped %s: %s", what, error)

    def _run(self, locations: list[tuple[str, str]]) -> None:
        self.is_indexing = True
        started = time.time()
        grand_total = 0
        failed = False
        self.changes = []
        self._changes_capped = False
        log.info("indexing started for %d location(s)", len(locations))
        try:
            for loc_path, loc_type in locations:
                if self._stop.is_set():
                    break
                loc_type = classify_source(loc_path, loc_type)
                grand_total += self._index_one(loc_path, loc_type)
        except Exception:
            failed = True
            log.exception("indexing failed")
        finally:
            stopped = self._stop.is_set()
            self._emit_finished(stopped=stopped, failed=failed)
            stopped = stopped or self._stop.is_set()
            elapsed = time.time() - started
            # A stopped run must never report itself as a completed one.
            if failed:
                msg = "Indexing failed. See the diagnostic log for details."
            elif stopped:
                log.info("indexing stopped after %.1fs — %s items scanned",
                         elapsed, f"{grand_total:,}")
                msg = f"Indexing stopped — {grand_total:,} items scanned"
            else:
                log.info("indexing complete in %.1fs — %s items, %s path(s) skipped",
                         elapsed, f"{grand_total:,}", f"{self.skipped:,}")
                msg = (f"Indexing complete — {grand_total:,} items indexed "
                       f"in {int(elapsed // 60)}m {int(elapsed % 60):02d}s")
                if self.skipped:
                    msg += f" ({self.skipped:,} paths skipped)"
            self.is_indexing = False
            self._notify(msg, -1)

    def _emit_finished(self, *, stopped, failed) -> None:
        """Tell the app the run is over and what it changed."""
        if not self.on_finished:
            return
        try:
            self.on_finished({"changes": list(self.changes),
                              "capped": self._changes_capped,
                              "stopped": stopped,
                              "failed": failed})
        except Exception:
            log.exception("on_finished hook failed")

    # ── Parallel scan ─────────────────────────────────────────────────────────

    def _scan_dir(self, dirpath: str, stopped=None):
        """List one directory. Returns (rows, subdirs_to_scan), or (None, [])
        if the directory couldn't be read — in that case its existing index
        entries are kept rather than wrongly treated as deleted."""
        rows: list[tuple] = []      # (name, path, parent, size, modified, is_dir)
        subdirs: list[str] = []
        if stopped is None:
            stopped = self._stop
        try:
            with os.scandir(dirpath) as it:
                for entry in it:
                    if stopped.is_set():
                        # A partial listing must never be diffed as deletions.
                        return None, []
                    name = entry.name
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if name in _SKIP_DIRS or name.startswith("$"):
                                continue
                            st = entry.stat(follow_symlinks=False)
                            rows.append((name, entry.path, dirpath, 0, st.st_mtime, 1))
                            if not entry.is_symlink() and not _is_junction(entry):
                                subdirs.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            # On Windows this stat is served from the directory
                            # listing — no extra round trip per file.
                            st = entry.stat(follow_symlinks=False)
                            rows.append((name, entry.path, dirpath,
                                         st.st_size, st.st_mtime, 0))
                    except OSError as exc:
                        if not stopped.is_set():
                            self._count_skip(name, exc)
                        continue
        except OSError as exc:
            if not stopped.is_set():
                self._count_skip(dirpath, exc)
            return None, []
        return rows, subdirs

    def _scan_worker(self, dir_q: queue.Queue, res_q: queue.Queue,
                     counter: _WalkCounter, stopped: threading.Event) -> None:
        while not stopped.is_set():
            try:
                dirpath = dir_q.get(timeout=0.1)
            except queue.Empty:
                if counter.done.is_set():
                    return
                continue
            try:
                rows, subdirs = self._scan_dir(dirpath, stopped)
                if stopped.is_set():
                    return
                counter.add(len(subdirs))
                for s in subdirs:
                    dir_q.put(s)
                item = (dirpath, rows)
                while not stopped.is_set():
                    try:
                        res_q.put(item, timeout=0.2)
                        break
                    except queue.Full:
                        pass
            finally:
                counter.dec()

    def _note(self, action: str, path: str, source: str) -> None:
        """Collect one change for the log. Bounded: a first full index never floods it."""
        if self._changes_capped:
            return
        if len(self.changes) >= _CHANGE_LOG_MAX:
            self._changes_capped = True
            log.info("change log capped at %d entries for this run", _CHANGE_LOG_MAX)
            return
        self.changes.append((action, path, source))

    # ── Diff one directory against the index ──────────────────────────────────

    def _apply_dir(self, writer: database.IndexWriter, dirpath: str,
                   rows: list[tuple], root: str, source: str):
        """Returns (added, updated, removed, files_in_dir)."""
        existing = writer.dir_snapshot(dirpath, root)

        added = updated = removed = files_in_dir = 0
        to_upsert: list[tuple] = []
        for row in rows:
            name, path, parent, size, modified, is_dir = row
            if not is_dir:
                files_in_dir += 1
            old = existing.pop(path, None)
            if old is None:
                to_upsert.append((*row, root, source))
                added += 1
                self._note("added", path, source)
            elif (int(old["is_dir"] or 0) != is_dir
                  or int(old["size"] or 0) != size
                  or float(old["modified"] or 0) != modified
                  or old["source"] != source):
                to_upsert.append((*row, root, source))
                updated += 1
                self._note("updated", path, source)
            if len(to_upsert) >= writer.COMMIT_EVERY:
                writer.upsert(to_upsert)
                writer.maybe_commit()
                to_upsert.clear()

        writer.upsert(to_upsert)

        dead = list(existing)
        if dead:
            writer.delete_paths(dead, root)
            removed += len(dead)
            for p in dead:
                self._note("removed", p, source)
                if int(existing[p]["is_dir"] or 0):
                    removed += writer.delete_subtree(p, root)

        writer.maybe_commit()
        return added, updated, removed, files_in_dir

    # ── Index one location ────────────────────────────────────────────────────

    def _index_one(self, root: str, source: str) -> int:
        root = os.path.normpath(root)
        started = time.time()
        skipped_before = self.skipped
        stopped = self._stop
        try:
            root_st = os.stat(root)
        except OSError as e:
            # Unreachable (e.g. network share offline): keep the existing
            # index for it instead of wiping data we can't rebuild.
            self._count_skip(root, e)
            self._notify(f"Skipped {root} — {e.strerror or e}", 0)
            return 0
        if stopped.is_set():
            return 0

        self._notify(f"Scanning {root}…", 0)
        writer = database.IndexWriter()
        # Per-walk stop signal stays set even if a blocked scan only wakes during
        # a later index run. That scanner has no access to the SQLite writer.
        try:
            basename = os.path.basename(root)
            if basename:  # skip bare drive roots like "C:\"
                writer.upsert([(basename, root, os.path.dirname(root),
                                0, root_st.st_mtime, 1, root, source)])

            dir_q: queue.Queue = queue.Queue()
            res_q: queue.Queue = queue.Queue(maxsize=_RESULT_QUEUE_MAX)
            counter = _WalkCounter()
            counter.add(1)
            dir_q.put(root)

            workers = [
                threading.Thread(
                    target=self._scan_worker, args=(dir_q, res_q, counter, stopped),
                    daemon=True, name=f"IndexScan-{i}",
                )
                for i in range(_workers_for(source))
            ]
            for w in workers:
                w.start()

            files_seen = added = updated = removed = dirs_done = 0
            # The per-location counter the status bar sums is the number of indexed
            # *items* (files and folders), so it agrees with a real COUNT(*) over the
            # files table. The progress/completion text still reports the file count.
            items_seen = 1 if basename else 0
            while not (counter.done.is_set() and res_q.empty()):
                if stopped.is_set():
                    break
                try:
                    dirpath, rows = res_q.get(timeout=0.1)
                except queue.Empty:
                    continue
                if stopped.is_set():
                    break
                if rows is None:    # unreadable directory — leave its entries
                    continue
                a, u, r, nf = self._apply_dir(writer, dirpath, rows, root, source)
                added += a
                updated += u
                removed += r
                files_seen += nf
                items_seen += len(rows)
                dirs_done += 1
                if dirs_done % _PROGRESS_EVERY_DIRS == 0:
                    elapsed = max(1, int(time.time() - started))
                    self._notify(
                        f"Indexed {files_seen:,} files in {elapsed // 60}m "
                        f"{elapsed % 60:02d}s · scanning {dirpath[:55]}",
                        files_seen)

            # A stalled SMB call can outlive a cancellation. Only the writer
            # must finish before reporting that the run stopped.
            if not stopped.is_set():
                for w in workers:
                    w.join()
            writer.maybe_commit(force=True)

            if not stopped.is_set():
                writer.update_location_stats(root, items_seen)
                self._notify(
                    f"Finished {root} — {files_seen:,} files "
                    f"({added:,} added · {updated:,} updated · {removed:,} removed)",
                    files_seen,
                )
            log.info("indexed %s [%s]: %s files in %.1fs (%s path(s) skipped)",
                     root, source, f"{files_seen:,}", time.time() - started,
                     f"{self.skipped - skipped_before:,}")
            return files_seen
        except Exception:
            stopped.set()
            raise
        finally:
            writer.close()
