# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec for Whereisit.

Build command (run from the project directory):
    pyinstaller --clean build.spec

The build helper uses the versioned destination in build.bat, for example
dist/Whereisit-0.1.24/Whereisit.exe.
"""

from pathlib import Path
from zipfile import ZipFile

block_cipher = None

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=[
        # Bundled assets — the Tabler outline icon webfont (registered with GDI
        # at runtime so Tk can draw the glyphs) and the app icon.
        ("assets/fonts/tabler-icons.ttf", "assets/fonts"),
        ("assets/icon.ico", "assets"),
        ("assets/brand", "assets/brand"),
    ],
    hiddenimports=[
        # Tkinter
        "tkinter",
        "tkinter.ttk",
        "tkinter.filedialog",
        "tkinter.messagebox",
        "tkinter.simpledialog",
        # Standard library extras sometimes missed by the analyser
        "sqlite3",
        "threading",
        "pathlib",
        "datetime",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "numpy", "pandas", "scipy", "matplotlib",
        "PIL", "cv2", "PyQt5", "PyQt6", "wx",
        "unittest", "pydoc",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

# PyInstaller can enumerate bootstrap modules in a different order across
# environments. Keep their bytes and metadata, with a stable ZIP directory.
for dest, source, _kind in a.datas:
    if dest == "base_library.zip":
        archive = Path(source)
        with ZipFile(archive) as src:
            entries = [(item, src.read(item)) for item in sorted(
                src.infolist(), key=lambda item: item.filename)]
        with ZipFile(archive, "w") as out:
            for item, data in entries:
                out.writestr(item, data)
        break

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="Whereisit",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,           # Do not depend on a machine-local UPX installation.
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,       # No terminal window
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="assets/icon.ico",
)
