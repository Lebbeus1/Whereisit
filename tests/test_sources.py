"""Mapped drive detection, existing-index repair and source labels."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import database
import sources
from indexer import FileIndexer
from main import WhereIsItApp


class SourceDetectionTests(unittest.TestCase):
    def test_mapped_drive_queries_the_root_not_the_folder(self):
        with patch.object(sources, "_windows_drive_type", return_value=4) as probe:
            self.assertEqual(sources.classify_source(r"Z:\Team\Reports"), "network")
            probe.assert_called_once_with("Z:\\")

    def test_local_removable_unknown_and_unavailable_drives(self):
        for code in (0, 1, 2, 3, 5, 6):
            with self.subTest(code=code), patch.object(
                    sources, "_windows_drive_type", return_value=code):
                self.assertEqual(sources.classify_source(r"C:\work"), "local")
                self.assertEqual(sources.classify_source(r"Z:\work", "network"), "network")
        with patch.object(sources.sys, "platform", "linux"):
            self.assertEqual(sources._windows_drive_type("C:\\"), 0)

    def test_unc_and_extended_paths(self):
        with patch.object(sources, "_windows_drive_type", return_value=3) as probe:
            for path in (r"\\server\share\folder", "//server/share/folder",
                         r"\\?\UNC\server\share\folder"):
                self.assertEqual(sources.classify_source(path), "network")
            probe.assert_not_called()
            self.assertEqual(sources.classify_source(r"\\?\C:\work"), "local")
            probe.assert_called_once_with("C:\\")

    def test_network_precedes_onedrive_name_heuristic(self):
        with patch.object(sources, "_windows_drive_type", return_value=4):
            self.assertEqual(sources.classify_source(r"Z:\OneDrive - Example"), "network")
        with patch.object(sources, "_windows_drive_type", return_value=3):
            self.assertEqual(sources.classify_source(r"C:\Users\A\OneDrive - Example"), "onedrive")
            self.assertEqual(sources.classify_source(r"C:\work", "onedrive"), "onedrive")
            self.assertEqual(sources.classify_source(r"C:\work\onedrive-notes.txt"), "local")

    def test_page_cache_is_bounded_to_an_operation(self):
        with patch.object(sources, "_windows_drive_type", return_value=4) as probe:
            cache = {}
            for i in range(500):
                self.assertEqual(sources.classify_source(f"z:/team/{i}.txt",
                                                        drive_cache=cache), "network")
            probe.assert_called_once_with("Z:\\")
        # A later operation re-checks the mapping instead of using stale state.
        with patch.object(sources, "_windows_drive_type", return_value=3):
            self.assertEqual(sources.classify_source(r"Z:\team", drive_cache={}), "local")

    def test_result_and_preview_rows_use_indexed_source_without_drive_probe(self):
        app = object.__new__(WhereIsItApp)
        row = {"name": "report.txt", "path": r"Z:\team\report.txt", "source": "network"}
        with patch.object(sources, "_windows_drive_type") as probe:
            self.assertEqual(app._to_row(row)["source"], "network")
            # Local roots can contain a folder named OneDrive.
            row.update(path=r"C:\work\OneDrive\report.txt", source="local")
            self.assertEqual(app._to_row(row)["source"], "local")
            probe.assert_not_called()

    def test_indexer_uses_network_workers_for_old_local_location(self):
        indexer = FileIndexer()
        with patch.object(sources, "_windows_drive_type", return_value=4), \
                patch.object(indexer, "_index_one", return_value=0) as scan:
            indexer._run([(r"Z:\team", "local")])
            scan.assert_called_once_with(r"Z:\team", "network")


class SourceRepairTests(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory(prefix="wii-source-test-")
        self.addCleanup(self.scratch.cleanup)
        for key, value in {
            "APP_DATA": self.scratch.name,
            "DB_PATH": os.path.join(self.scratch.name, "index.db"),
            "LOCATIONS_MIRROR": os.path.join(self.scratch.name, "locations.json"),
        }.items():
            patched = patch.object(database, key, value)
            patched.start()
            self.addCleanup(patched.stop)
        detection = patch.object(sources, "_windows_drive_type",
                                 side_effect=lambda root: 4 if root == "Z:\\" else 3)
        detection.start()
        self.addCleanup(detection.stop)
        database.init_db()
        self.root = r"Z:\team"

    def legacy(self):
        conn = database.get_connection()
        try:
            conn.execute(
                "INSERT INTO locations(path, type, enabled, file_count, last_indexed) "
                "VALUES (?, 'local', 0, 12, 12345)", (self.root,))
            conn.commit()
        finally:
            conn.close()
        database.bulk_insert([
            (f"report{i}.txt", self.root + f"\\report{i}.txt", i, float(i),
             0, self.root, "local") for i in range(12)
        ] + [("report_local.txt", r"C:\work\report_local.txt", 99, 99.0,
              0, r"C:\work", "local")])

    def stored_type(self):
        conn = database.get_connection()
        try:
            return conn.execute("SELECT type FROM locations WHERE path = ?",
                                (self.root,)).fetchone()[0]
        finally:
            conn.close()

    def test_adding_a_folder_detects_mapped_sources(self):
        database.add_location(self.root)
        self.assertEqual(self.stored_type(), "network")
        mirror = json.loads(Path(database.LOCATIONS_MIRROR).read_text(encoding="utf-8"))
        self.assertEqual(mirror[0]["type"], "network")
        database.add_location(r"C:\work")
        self.assertEqual({r["path"]: r["type"] for r in database.get_locations()},
                         {r"C:\work": "local", self.root: "network"})

    def test_restoring_old_local_location_detects_mapped_drive(self):
        Path(database.LOCATIONS_MIRROR).write_text(
            json.dumps([{"path": self.root, "type": "local"}]), encoding="utf-8")
        self.assertEqual(database.restore_locations_if_empty(), 1)
        self.assertEqual(self.stored_type(), "network")

    def test_existing_labels_filters_and_metadata_are_repaired_without_crawl(self):
        self.legacy()
        self.assertEqual(database.get_locations()[0]["type"], "network")
        with patch.object(sources, "_windows_drive_type") as probe:
            self.assertEqual(database.get_locations(detect_source=False)[0]["type"], "local")
            probe.assert_not_called()
        self.assertEqual(self.stored_type(), "local")  # UI read doesn't lock/write the index
        before = database.search_files("report", order_by="name")["rows"]
        with patch("os.scandir", side_effect=AssertionError("repair must not crawl")):
            self.assertEqual(database.repair_location_sources(batch_size=5), 1)
        self.assertEqual(self.stored_type(), "network")
        self.assertEqual(database.search_files("report", source_filter="network")["total"], 12)
        self.assertEqual(database.search_files("report", source_filter="local")["total"], 1)
        self.assertEqual(database.source_counts(), {"network": 12, "local": 1})
        after = database.search_files("report", order_by="name")["rows"]
        for row in before + after:
            row.pop("source")
        self.assertEqual(before, after)
        loc = database.get_locations()[0]
        self.assertEqual((loc["enabled"], loc["file_count"], loc["last_indexed"]),
                         (0, 12, 12345))
        self.assertEqual(database.repair_location_sources(), 0)

    def test_cancelled_partial_repair_resumes_on_next_run(self):
        self.legacy()
        stop = threading.Event()
        connect = database.get_connection

        def traced_connection():
            conn = connect()
            updating = [False]

            def trace(sql):
                if sql.startswith("UPDATE files"):
                    updating[0] = True
                if sql == "COMMIT" and updating[0]:
                    stop.set()

            conn.set_trace_callback(trace)
            return conn

        with patch.object(database, "get_connection", traced_connection):
            self.assertEqual(database.repair_location_sources(stop.is_set, batch_size=2), 0)
        self.assertEqual(self.stored_type(), "local")
        self.assertEqual(database.source_counts()["network"], 2)
        self.assertEqual(database.repair_location_sources(batch_size=3), 1)
        self.assertEqual(database.source_counts()["network"], 12)

    def test_busy_writer_is_retried(self):
        self.legacy()
        writer = database.get_connection()
        writer.execute("BEGIN IMMEDIATE")
        release = threading.Timer(0.35, writer.rollback)
        release.start()
        try:
            self.assertEqual(database.repair_location_sources(), 1)
        finally:
            release.join()
            writer.close()

    def test_unchanged_files_receive_new_source_on_incremental_refresh(self):
        self.legacy()
        writer = database.IndexWriter()
        try:
            rows = [(f"report{i}.txt", self.root + f"\\report{i}.txt", self.root,
                     i, float(i), 0) for i in range(12)]
            self.assertEqual(FileIndexer()._apply_dir(writer, self.root, rows,
                                                     self.root, "network")[:3], (0, 12, 0))
            writer.maybe_commit(force=True)
            self.assertEqual(database.search_files("report", source_filter="network")["total"], 12)
        finally:
            writer.close()


if __name__ == "__main__":
    unittest.main()
