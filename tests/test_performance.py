"""Scale-path correctness and bounded-work regressions. No timing thresholds."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import database


class PerformanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory(prefix="wii-perf-test-")
        cls.paths = (database.APP_DATA, database.DB_PATH, database.LOCATIONS_MIRROR)
        database.APP_DATA = cls.scratch.name
        database.DB_PATH = os.path.join(cls.scratch.name, "index.db")
        database.LOCATIONS_MIRROR = os.path.join(cls.scratch.name, "locations.json")
        database.init_db()
        database.ensure_perf_indexes()
        database.bulk_insert([
            (f"report_{i:06d}_q3.docx", f"C:/scale/report_{i:06d}_q3.docx",
             i, float(i), 0, "C:/scale", "local" if i % 2 else "network")
            for i in range(20_000)
        ])

    @classmethod
    def tearDownClass(cls):
        database.APP_DATA, database.DB_PATH, database.LOCATIONS_MIRROR = cls.paths
        cls.scratch.cleanup()

    def test_first_page_does_not_count_or_rank_entire_match(self):
        real_connect = database.get_connection
        statements = []
        steps = [0]

        def connect():
            conn = real_connect()
            conn.set_trace_callback(statements.append)

            def progress():
                steps[0] += 1
                return 0

            conn.set_progress_handler(progress, 1000)
            return conn

        for query, filters in (("report", {}), ("q3", {}),
                               ("report", {"source_filter": "network", "kinds": {"doc"}})):
            steps[0] = 0
            statements.clear()
            with patch.object(database, "get_connection", connect):
                result = database.search_files(query, limit=100, exact_total=False, **filters)
            self.assertIsNone(result["error"])
            self.assertEqual(len(result["rows"]), 100)
            self.assertEqual(result["total"], 101)
            self.assertFalse(result["total_exact"])
            self.assertTrue(result["has_more"])
            self.assertFalse(any("COUNT(" in sql.upper() or "ORDER BY rank" in sql
                                 for sql in statements))
            self.assertLess(steps[0], 100, "first page must not visit all 20,000 matches")

    def test_pages_are_complete_and_disjoint(self):
        pages = [database.search_files("report", limit=8000, offset=offset,
                                       exact_total=False)
                 for offset in (0, 8000, 16000)]
        paths = [r["path"] for page in pages for r in page["rows"]]
        self.assertEqual(len(paths), 20_000)
        self.assertEqual(len(set(paths)), 20_000)
        self.assertEqual(pages[-1]["total"], 20_000)
        self.assertTrue(pages[-1]["total_exact"])
        self.assertFalse(pages[-1]["has_more"])

    def test_filtered_sorted_pages_keep_global_order(self):
        result = database.search_files("report q3", limit=20, source_filter="network",
                                       kinds={"doc"}, order_by="size", reverse=True,
                                       exact_total=False)
        self.assertEqual([r["size"] for r in result["rows"]],
                         list(range(19998, 19958, -2)))
        self.assertTrue(result["has_more"])
        recent = database.recent_files(limit=20, source_filter="network", exact_total=False)
        self.assertEqual([r["path"] for r in recent["rows"]],
                         [r["path"] for r in result["rows"]])

    def test_no_match_is_exact_not_a_lower_bound(self):
        result = database.search_files("missing_name", exact_total=False)
        self.assertEqual(result["total"], 0)
        self.assertTrue(result["total_exact"])
        self.assertFalse(result["has_more"])

    def test_facet_budget_never_returns_partial_counts(self):
        self.assertEqual(database.counts_for("report", time_budget=0), (None, None))
        sources, kinds = database.counts_for("report", time_budget=10)
        self.assertEqual(sources, {"local": 10000, "network": 10000})
        self.assertEqual(kinds["doc"], 20000)
        self.assertEqual(database.counts_for("no_such_file", time_budget=10)[0], {})

    def test_empty_query_keeps_source_totals_when_type_budget_expires(self):
        sources, kinds = database.counts_for("", time_budget=0)
        self.assertEqual(sources, {"local": 10000, "network": 10000})
        self.assertIsNone(kinds)

    def test_location_removal_uses_bounded_batches(self):
        drive = "C:/remove-me"
        database.add_location(drive)
        database.bulk_insert([
            (f"remove_{i}.txt", f"{drive}/remove_{i}.txt", i, float(i), 0,
             drive, "local") for i in range(23)
        ])
        statements = []
        real_connect = database.get_connection

        def connect():
            conn = real_connect()
            conn.set_trace_callback(statements.append)
            return conn

        with patch.object(database, "get_connection", connect):
            database.remove_location(drive, batch_size=5)
        deletes = [sql for sql in statements if sql.startswith("DELETE FROM files")]
        self.assertGreaterEqual(len(deletes), 5)
        self.assertTrue(all("LIMIT 5" in sql for sql in deletes))
        self.assertFalse(any(loc["path"] == drive for loc in database.get_locations()))
        self.assertEqual(database.search_files("remove_")["total"], 0)
        self.assertEqual(database.search_files("report")["total"], 20000)

    def test_startup_total_never_falls_back_to_files_scan(self):
        real_connect = database.get_connection
        statements = []

        def connect():
            conn = real_connect()
            conn.set_trace_callback(statements.append)
            return conn

        with patch.object(database, "get_connection", connect):
            self.assertEqual(database.get_total_count(allow_scan=False), 0)
        self.assertFalse(any("FROM files" in sql for sql in statements))

    def test_current_schema_open_does_not_acquire_a_write_lock(self):
        conn = database.get_connection()
        conn.execute("BEGIN IMMEDIATE")
        real_connect = database.get_connection

        def connect():
            reader = real_connect()
            reader.execute("PRAGMA busy_timeout=1")
            return reader

        try:
            # A writer is active: the normal startup path still has to succeed.
            database._last_error = None
            with patch.object(database, "get_connection", connect):
                self.assertTrue(database.init_db())
            self.assertIsNone(database.get_last_error())
        finally:
            conn.rollback()
            conn.close()

    def test_unchanged_batch_does_not_rewrite_rows(self):
        writer = database.IndexWriter()
        try:
            rows = [("report_000001_q3.docx", "C:/scale/report_000001_q3.docx",
                     "C:/scale", 1, 1.0, 0, "C:/scale", "local")] * 100
            before = writer._conn.total_changes
            writer.upsert(rows)
            self.assertEqual(writer._conn.total_changes, before)
        finally:
            writer.close()

    def test_rollback_and_deletes_keep_fts_consistent(self):
        writer = database.IndexWriter()
        try:
            rows = [(f"rollback_{i}.txt", f"C:/rollback/{i}.txt", "C:/rollback",
                     1, 1.0, 0, "C:/rollback", "local") for i in range(250)]
            writer.upsert(rows)
            writer._conn.rollback()
            self.assertEqual(database.search_files("rollback")["total"], 0)
            writer.upsert(rows)
            writer.maybe_commit(force=True)
            self.assertEqual(database.search_files("rollback")["total"], 250)
            writer.delete_paths([r[1] for r in rows], "C:/rollback")
            writer.maybe_commit(force=True)
            self.assertEqual(database.search_files("rollback")["total"], 0)
        finally:
            writer.close()

    def test_directory_diff_preserves_unchanged_and_removes_vanished(self):
        from indexer import FileIndexer

        root = os.path.join(self.scratch.name, "diff")
        child = os.path.join(root, "folder")
        writer = database.IndexWriter()
        try:
            initial = [
                ("kept.txt", os.path.join(root, "kept.txt"), root, 1, 1.0, 0, root, "local"),
                ("updated.txt", os.path.join(root, "updated.txt"), root, 1, 1.0, 0, root, "local"),
                ("folder", child, root, 0, 1.0, 1, root, "local"),
                ("nested.txt", os.path.join(child, "nested.txt"),
                 child, 1, 1.0, 0, root, "local"),
            ]
            writer.upsert(initial)
            writer.maybe_commit(force=True)
            scan = [initial[0][:6],
                    ("updated.txt", initial[1][1], root, 2, 2.0, 0),
                    ("new.txt", os.path.join(root, "new.txt"), root, 1, 1.0, 0)]
            indexer = FileIndexer()
            self.assertEqual(indexer._apply_dir(writer, root, scan, root, "local"),
                             (1, 1, 2, 3))
            writer.maybe_commit(force=True)
            self.assertEqual(set(writer.dir_snapshot(root, root)), {r[1] for r in scan})
            self.assertEqual(writer.dir_snapshot(child, root), {})
            before = writer._conn.total_changes
            self.assertEqual(indexer._apply_dir(writer, root, scan, root, "local"),
                             (0, 0, 0, 3))
            self.assertEqual(writer._conn.total_changes, before)
            writer.delete_subtree(root, root)
        finally:
            writer.close()

    def test_stopping_a_scan_does_not_report_a_partial_directory(self):
        from indexer import FileIndexer

        folder = Path(self.scratch.name) / "stop-test"
        folder.mkdir()
        (folder / "retained.txt").write_text("content is never indexed", encoding="utf-8")
        indexer = FileIndexer()
        indexer.request_stop()
        self.assertEqual(indexer._scan_dir(str(folder)), (None, []))


if __name__ == "__main__":
    unittest.main()
