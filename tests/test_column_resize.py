"""Column previews match the committed boundary across list modes and scales."""
import os
from pathlib import Path
import sys
import tempfile
import tkinter as tk
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["WHEREISIT_DATA_DIR"] = tempfile.mkdtemp(prefix="wii-columns-")

import icons  # noqa: E402
import theme  # noqa: E402
from results_list import ResultsList  # noqa: E402


class ColumnResizeTests(unittest.TestCase):
    def test_preview_commit_cancel_and_reset(self):
        icons.load_font()
        for mode in ("files", "activity"):
            for appearance, scale in (("light", 1.0), ("dark", 1.5)):
                with self.subTest(mode=mode, appearance=appearance):
                    root = tk.Tk()
                    root.geometry("1500x600+100+100")
                    try:
                        view = ResultsList(root, theme.build_theme(appearance, scale=scale),
                                           mode=mode)
                        view.frame.pack(fill=tk.BOTH, expand=True)
                        view.col_w = {}
                        view.set_rows([{"name": "Report.xlsx", "path": "C:/Example/Reports",
                                        "size": "12 KB", "action": "added"}])
                        root.update()
                        root.focus_force()
                        view.header.focus_set()
                        root.update()
                        # Responsive layouts hide Source on smaller desktops.
                        # Always test the last visible fixed column as well as
                        # both flexible columns, including on hosted runners.
                        for col in ("name", "path", view._visible_cols()[-1]):
                            cols = view._col_x()
                            edge = cols[col][1]
                            press = SimpleNamespace(x=edge)
                            move = SimpleNamespace(x=edge + view.theme.px(45))
                            view._on_header_press(press)
                            view._on_header_motion(move)
                            root.update()
                            self.assertEqual(view._col_x(), cols)
                            self.assertEqual(view.header.grab_current(), view.header)
                            self.assertTrue(view._resize_tip.winfo_ismapped())
                            self.assertIn("pixels", view._resize_tip.cget("text"))
                            guide = view._resize_guide.winfo_x()
                            self.assertEqual(view._resize_guide.winfo_height(),
                                             view.frame.winfo_height())
                            view._on_header_release(move)
                            root.update()
                            self.assertAlmostEqual(view._col_x()[col][1], guide, delta=2)
                            self.assertIsNone(view._resize_guide)
                            self.assertIsNone(view.header.grab_current())
                            self.assertEqual(theme.get_pref(view._widths_pref), view.col_w)

                        saved = dict(view.col_w)
                        edge = view._col_x()["name"][1]
                        view._on_header_press(SimpleNamespace(x=edge))
                        view._on_header_motion(SimpleNamespace(x=-10000))
                        self.assertEqual(view._resize["width"], 120)
                        view.header.event_generate("<Escape>")
                        root.update()
                        self.assertEqual(view.col_w, saved)
                        self.assertIsNone(view._resize)
                        view._on_header_release(SimpleNamespace(x=edge))
                        self.assertIsNone(view.sort_col)
                        view._on_header_press(SimpleNamespace(x=edge))
                        view._on_header_motion(SimpleNamespace(x=10000))
                        self.assertEqual(view._resize["width"], 720)
                        view._cancel_resize()

                        view._on_header_double(SimpleNamespace(x=edge))
                        view._on_header_release(SimpleNamespace(x=edge))
                        self.assertNotIn("name", view.col_w)
                        self.assertIsNone(view.sort_col)
                        self.assertIsNone(view._resize_tip)
                    finally:
                        root.destroy()


if __name__ == "__main__":
    unittest.main()
