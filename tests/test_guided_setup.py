"""First-run suggestions and the guided selection flow."""
import os
from pathlib import Path
import sys
import tempfile
import time
import tkinter as tk
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["WHEREISIT_DATA_DIR"] = tempfile.mkdtemp(prefix="wii-guided-setup-")

import database  # noqa: E402
import icons  # noqa: E402
import main  # noqa: E402
import setup_locations  # noqa: E402
import theme  # noqa: E402


class SuggestionTests(unittest.TestCase):
    def test_discovery_combines_cloud_mapped_and_local_without_walking(self):
        with patch.object(setup_locations, "find_onedrive_roots",
                          return_value=[("Work", r"C:\Users\Test\OneDrive - Work")]), \
             patch.object(setup_locations, "_windows_drives",
                          return_value=[("Z:\\", "network"), ("D:\\", "local")]), \
             patch.object(setup_locations, "_known_folder",
                          side_effect=lambda _key, name: "C:/Users/Test/" + name), \
             patch.object(setup_locations.os.path, "isdir", return_value=True):
            rows = setup_locations.suggest_locations()
        self.assertEqual([r["type"] for r in rows],
                         ["onedrive", "network", "local", "local", "local", "local"])
        self.assertEqual([r["selected"] for r in rows],
                         [True, False, False, True, False, False])

    def test_nested_paths_are_not_indexed_twice(self):
        rows = [{"path": r"C:\Files\Project", "type": "local"},
                {"path": r"C:\Files", "type": "local"},
                {"path": r"Z:\\", "type": "network"}]
        kept = setup_locations.without_nested_locations(rows)
        self.assertEqual({r["path"] for r in kept}, {r"C:\Files", r"Z:\\"})


class GuidedSetupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        icons.load_font()
        database.init_db()

    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.theme = theme.build_theme("light")

    def tearDown(self):
        try:
            if self.root.winfo_exists():
                self.root.destroy()
        except tk.TclError:
            pass

    def test_start_uses_checked_locations_and_records_completion(self):
        chosen = []
        candidates = [
            {"label": "OneDrive", "path": r"C:\Work\OneDrive", "type": "onedrive",
             "selected": True},
            {"label": "Documents", "path": r"C:\Work\OneDrive\Documents",
             "type": "onedrive", "selected": True},
            {"label": "Mapped drive", "path": "Z:\\", "type": "network",
             "selected": False},
        ]
        with patch.object(main, "suggest_locations", return_value=candidates):
            dialog = main.GuidedSetupDialog(self.root, self.theme, chosen.append)
            deadline = time.monotonic() + 3
            while not dialog._checks and time.monotonic() < deadline:
                self.root.update()
                time.sleep(0.01)
            self.assertEqual(len(dialog._checks), 3)
            dialog._start()
        self.assertEqual(len(chosen), 1)
        self.assertEqual([r["path"] for r in chosen[0]], [r"C:\Work\OneDrive"])
        self.assertEqual(database.get_setting("setup_completed"), "1")
        self.assertTrue(theme.get_pref("sensitive_notice_ack"))

    def test_location_list_remains_usable_at_high_zoom(self):
        high = theme.build_theme("light", scale=1.7)
        self.root.deiconify()
        self.root.update()
        with patch.object(main, "suggest_locations", return_value=[
            {"label": "Documents", "path": "C:/Work/Documents", "type": "local",
             "selected": True}]):
            dialog = main.GuidedSetupDialog(self.root, high, lambda _rows: None)
            deadline = time.monotonic() + 3
            while not dialog._checks and time.monotonic() < deadline:
                self.root.update()
                time.sleep(0.01)
            self.root.update()
            self.assertGreater(dialog._list_canvas.winfo_height(), high.px(70))
            self.assertTrue(dialog._start_btn.canvas.winfo_ismapped())
            dialog._skip()

    def test_z_first_launch_opens_guide_instead_of_two_prompts(self):
        database.set_setting("setup_completed", "0")
        theme.set_pref("sensitive_notice_ack", False)
        opened = []
        notices = []
        with patch.object(main, "GuidedSetupDialog",
                          side_effect=lambda *_args, **_kw: opened.append(True)), \
             patch.object(main.WhereIsItApp, "_show_sensitive_notice",
                          lambda _self: notices.append(True)):
            app = main.WhereIsItApp(self.root)
            deadline = time.monotonic() + 2
            while not opened and time.monotonic() < deadline:
                self.root.update()
                time.sleep(0.01)
            self.assertEqual(opened, [True])
            self.assertEqual(notices, [])
            existing = "C:/already-indexed"
            fresh = "C:/new-location"
            database.add_location(existing)
            with patch.object(app, "_start_indexing") as start:
                app._finish_guided_setup([
                    {"path": existing, "type": "local"},
                    {"path": fresh, "type": "local"},
                ])
            self.assertEqual(start.call_args.kwargs["only"],
                             [(os.path.normpath(fresh), "local")])
            app._on_close()


if __name__ == "__main__":
    unittest.main()
