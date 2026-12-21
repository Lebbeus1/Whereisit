"""Package the versioned Windows binary with documentation and licence texts."""
import hashlib
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from version import __version__  # noqa: E402


def package():
    name = f"Whereisit-{__version__}"
    folder = ROOT / "dist" / name
    exe = folder / "Whereisit.exe"
    output = folder / f"{name}-windows-x64.zip"
    runtime = Path(sys.base_prefix)
    files = {
        "Whereisit.exe": exe,
        "LICENSE": ROOT / "LICENSE",
        "README.md": ROOT / "PORTABLE.md",
        "assets/brand/mark-128.png": ROOT / "assets/brand/mark-128.png",
        "Documentation/SHAREPOINT_ONEDRIVE_SETUP.md":
            ROOT / "Documentation/SHAREPOINT_ONEDRIVE_SETUP.md",
        "CHANGELOG.md": ROOT / "CHANGELOG.md",
        "Documentation/USER_GUIDE.md": ROOT / "Documentation/USER_GUIDE.md",
        "Documentation/THIRD_PARTY_NOTICES.md": ROOT / "Documentation/THIRD_PARTY_NOTICES.md",
        "Documentation/TABLER_ICONS_LICENSE.txt": ROOT / "Documentation/TABLER_ICONS_LICENSE.txt",
        "Documentation/PYTHON_LICENSE.txt": runtime / "LICENSE.txt",
        "Documentation/TK_LICENSE.txt": runtime / "tcl/tk8.6/license.terms",
    }
    if any(not path.is_file() for path in files.values()):
        raise FileNotFoundError([name for name, path in files.items() if not path.is_file()])
    with ZipFile(output, "w") as archive:
        for member, path in files.items():
            archive.writestr(ZipInfo(member), path.read_bytes(), compress_type=ZIP_DEFLATED)
    with ZipFile(output) as archive:
        if archive.testzip() or archive.read("Whereisit.exe") != exe.read_bytes():
            raise RuntimeError("Archive verification failed")
    checksum = output.with_suffix(".zip.sha256")
    checksum.write_text(f"{hashlib.sha256(output.read_bytes()).hexdigest()}  {output.name}\n",
                        encoding="ascii", newline="\n")
    print(checksum.read_text(encoding="ascii").strip())


if __name__ == "__main__":
    package()
