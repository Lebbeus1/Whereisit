"""Window layout at high zoom: every filter and setting remains reachable."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["WHEREISIT_DATA_DIR"] = tempfile.mkdtemp(prefix="wii_adaptive_layout_")

import tkinter as tk  # noqa: E402

import database  # noqa: E402
import icons  # noqa: E402
import main  # noqa: E402
import theme  # noqa: E402


def check(label, condition):
    if not condition:
        raise AssertionError(label)
    print(f"PASS  {label}")


main._enable_dpi_awareness()
icons.load_font()
theme.set_pref("theme", "dark")
theme.set_pref("zoom", 1.0)
theme.set_pref("sensitive_notice_ack", True)
database.init_db()
database.set_setting("onedrive_prompted", "1")
database.set_setting("setup_completed", "1")

root = tk.Tk()
app = main.WhereIsItApp(root)
root.geometry("1360x840+100+100")
root.update()
app._set_zoom(1.7)
root.geometry("1360x840+100+100")
app.sidebar.set_counts(
    source_rows=[("All", "All", 12, "generic"), ("Local", "Local", 8, "local"),
                 ("Network", "Network", 4, "network"),
                 ("OneDrive", "OneDrive", 0, "onedrive")],
    kind_rows=[(label, key, 1) for key, label, _icon in main.FILE_TYPES],
)
root.update()

check("sidebar exposes a scrollbar", app.sidebar.vsb.winfo_manager() == "pack")
thumb = app.sidebar.vsb._thumb_bounds()
app.sidebar.vsb.event_generate("<Motion>", x=app.sidebar.vsb.winfo_width() // 2,
                               y=int((thumb[0] + thumb[1]) / 2))
root.update()
check("scrollbar thumb brightens on hover", app.sidebar.vsb._hover)
app.sidebar.vsb.event_generate("<Leave>")
root.update()
check("scrollbar thumb returns after hover", not app.sidebar.vsb._hover)
start = app.sidebar.canvas.yview()[0]
thumb = app.sidebar.vsb._thumb_bounds()
thumb_y = int((thumb[0] + thumb[1]) / 2)
app.sidebar.vsb.event_generate("<ButtonPress-1>", x=app.sidebar.vsb.winfo_width() // 2,
                               y=thumb_y)
app.sidebar.vsb.event_generate("<B1-Motion>", x=app.sidebar.vsb.winfo_width() // 2,
                               y=thumb_y + 100)
app.sidebar.vsb.event_generate("<ButtonRelease-1>", x=app.sidebar.vsb.winfo_width() // 2,
                               y=thumb_y + 100)
root.update()
check("scrollbar drag moves the sidebar", app.sidebar.canvas.yview()[0] > start)
app.sidebar.canvas.yview_moveto(1)
root.update()
check("last file type is reachable", app.sidebar.canvas.yview()[1] == 1.0
      and app.sidebar._hits[-1][2:] == ("kind", len(main.FILE_TYPES) - 1))
check("Visio appears in the sidebar", any(key == "visio" for _, key, _ in
                                          app.sidebar.kind_rows))
check("index count stays visible", app.sidebar.footer_lbl.winfo_manager() == "pack")
check("preview yields space to results", not app.preview.card.canvas.winfo_manager()
      and app.btn_preview.disabled)

app._show_view("settings")
root.update()
panel = app.locations
check("settings exposes a scrollbar", panel.vsb_page.winfo_manager() == "pack")
check("guided setup can be reopened from settings",
      panel.btn_setup.canvas.winfo_manager() == "pack")
panel.scroll_canvas.yview_moveto(1)
root.update()
check("settings lower actions are reachable",
      panel.scroll_canvas.yview()[1] == 1.0
      and panel.btn_erase.canvas.winfo_rooty()
      < panel.scroll_canvas.winfo_rooty() + panel.scroll_canvas.winfo_height())

app._set_zoom(1.0)
wide = app.t.sidebar_w + app.t.preview_w + app.t.px(540) + 120
root.geometry(f"{wide}x1000+100+100")
app._show_view("search")
root.update()
check("preview returns when there is room",
      app.preview.card.canvas.winfo_manager() == "pack")
app._on_close()
print("ALL ADAPTIVE LAYOUT CHECKS PASSED")
