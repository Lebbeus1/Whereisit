"""Exercise the real erase action inside a disposable profile."""
import os
from pathlib import Path
import sys
import tempfile
import tkinter as tk
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
with tempfile.TemporaryDirectory(prefix="whereisit-erase-") as temp:
    data = Path(temp)
    os.environ["WHEREISIT_DATA_DIR"] = temp
    import applog
    import database
    import indexes
    import main
    import theme

    owned = [Path(p) for p in (database.DB_PATH, database.LOCATIONS_MIRROR,
                             theme.PREFS_PATH, indexes.registry_path(), *applog.log_paths())]
    if not all(p.resolve().is_relative_to(data.resolve()) for p in owned):
        raise RuntimeError("Refusing to run outside the test profile")
    database.init_db()
    database.set_setting("setup_completed", "1")
    theme.set_pref("sensitive_notice_ack", True)
    applog.setup_logging()
    root = tk.Tk()
    root.withdraw()
    app = main.WhereIsItApp(root)
    root.update()
    snapshot = data / "snapshot.db"
    snapshot.write_bytes(Path(database.DB_PATH).read_bytes())
    original = snapshot.read_bytes()
    unrelated = data / "logs" / "keep.txt"
    unrelated.write_text("keep", encoding="utf-8")
    indexes._write_registry([{"id": "example", "path": str(snapshot), "enabled": True}])
    for p in owned:
        if not p.exists():
            p.touch()
    with patch.object(main, "themed_message", return_value="Cancel"):
        app._erase_app_data()
    assert all(p.exists() for p in owned)
    with patch.object(main, "themed_message", return_value="Delete everything"):
        app._erase_app_data()
    assert app._closing
    assert not any(p.exists() for p in owned)
    assert snapshot.read_bytes() == original
    assert unrelated.read_text(encoding="utf-8") == "keep"
    print("PASS  cancelled erase, registry, log rotation, snapshot and unrelated files")
