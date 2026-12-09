"""The activity list stays small and usable when the log has many entries."""
import os
import sys
import tkinter as tk
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import icons  # noqa: E402
import theme  # noqa: E402
from fluent import SimpleList  # noqa: E402


class SimpleListTests(unittest.TestCase):
    def setUp(self):
        icons.load_font()
        self.root = tk.Tk()
        self.root.geometry("800x400")
        self.selected = []
        self.view = SimpleList(self.root, theme.build_theme("light"),
                               on_activate=self.selected.append)
        self.view.pack(fill=tk.BOTH, expand=True)
        self.root.update()

    def tearDown(self):
        self.root.destroy()

    def test_large_log_scroll_and_theme(self):
        rows = [{"title": f"file_{i}.txt", "subtitle": "C:/work",
                 "right": "now · added", "icon": "plus", "key": str(i)}
                for i in range(500)]
        self.view.set_rows(rows)
        self.root.update()
        self.assertEqual(len(self.view.rows), 500)
        self.assertLess(len(self.view.canvas.find_all()), 200)

        self.view.canvas.yview_moveto(1)
        self.view._draw()
        last = self.view._index_at(self.view.canvas.winfo_height() - 2)
        self.assertEqual(last, 499)
        self.view.selected = last
        self.view._activate()
        self.assertEqual(self.selected, ["499"])

        self.view.set_theme(theme.build_theme("dark"))
        self.assertEqual(self.view.canvas.cget("bg"), self.view.theme.surface_raised)
        self.assertEqual(len(self.view.rows), 500)
        self.assertLess(len(self.view.canvas.find_all()), 200)


if __name__ == "__main__":
    unittest.main()
