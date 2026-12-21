#!/usr/bin/env python3
"""
make_manifest.py — build a file-hash manifest alongside Git provenance.

Records every file in a chosen scope with its size and SHA-256, so a release can be tied
back to the exact source it was built from, and so changes between releases can be
detected and documented.

Scopes
------
source (default)
    The application source package — the files that determine the executable:
    top-level *.py, build.spec, build.bat, requirements.txt, assets/ (fonts, icon).
    This is the set quoted by the README and the source manifest, so it
    deliberately excludes every file that records its hash (no circular dependency).

full
    The source package plus tests/, tools/, documentation (.md, .html), development
    configuration and screenshots. It covers the repository except the executable,
    build output and this manifest itself.

Usage (from the project root):
    python tools/make_manifest.py                       # SOURCE_MANIFEST.txt (source)
    python tools/make_manifest.py --scope full --out FULL_MANIFEST.txt
    python tools/make_manifest.py --print-hash          # aggregate hash only

The aggregate hash is SHA-256 over the manifest body (the sorted "<hash> <size> <path>"
lines), so it changes if any file in scope changes, is added or removed.

Standard library only, on purpose: this must run on a build machine with no
packages installed.
"""

import argparse
import hashlib
import io
import os
import sys
import time

EXCLUDE_DIRS = {
    "__pycache__", "build", "dist", ".venv", "venv", ".build-venv", ".docx-venv",
    ".git", ".idea", ".vscode", "node_modules",
    "Whereisit.exe_extracted",
}

# A manifest cannot hash itself. Scratch change reports are outside the pack.
SELF_REFERENTIAL = {
    "FULL_MANIFEST.txt", "build_log.txt", "CHANGES.md",
}

SOURCE_TOP_EXT = {".py"}                      # top-level application modules
SOURCE_TOP_FILES = {"build.spec", "build.bat", "requirements.txt", "requirements-build.lock"}
SOURCE_DIRS = {"assets"}
ASSET_SKIP_DIRS = {"screenshots"}             # documentation assets, not runtime source

FULL_TOP_EXT = {".md"}                            # documentation, at the repository root
FULL_TOP_FILES = {
    "SOURCE_MANIFEST.txt", "requirements-dev.txt", "requirements-build.lock", "ruff.toml",
    "LICENSE",
}
FULL_DIRS = {"tests", "tools", "Documentation"}


def in_scope(rel, scope):
    name = os.path.basename(rel)
    if name in SELF_REFERENTIAL:
        return False
    top, _, rest = rel.partition("/")
    ext = os.path.splitext(rel)[1].lower()

    # source package
    if "/" not in rel and ext in SOURCE_TOP_EXT:
        return True
    if "/" not in rel and name in SOURCE_TOP_FILES:
        return True
    if top in SOURCE_DIRS:
        if scope == "source" and rest.split("/")[0] in ASSET_SKIP_DIRS:
            return False
        if ext in {".ttf", ".ico", ".png", ".svg"}:
            return True

    if scope == "full":
        if "/" not in rel and name in FULL_TOP_FILES:
            return True
        if "/" not in rel and ext in FULL_TOP_EXT:
            return True
        if top in FULL_DIRS and ext in {".py", ".md", ".txt", ".html", ".json"}:
            return True
        if top == "assets" and rest.split("/")[0] == "screenshots" and ext == ".png":
            return True
    return False


def iter_files(root, scope):
    for dirpath, dirnames, filenames in os.walk(root):
        # Dot-directories are build/tool scratch, never source; .github stays in scope.
        dirnames[:] = [d for d in dirnames
                       if d not in EXCLUDE_DIRS and not (d.startswith(".") and d != ".github")]
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace("\\", "/")
            if in_scope(rel, scope):
                yield full, rel


def sha256_of(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            block = fh.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def build_manifest(root, scope="source"):
    rows = [(rel, os.path.getsize(full), sha256_of(full))
            for full, rel in iter_files(root, scope)]
    rows.sort(key=lambda r: r[0].lower())
    return rows


def manifest_body(rows):
    return "\n".join(f"{d}  {s:>9}  {r}" for r, s, d in rows) + "\n"


def aggregate_hash(body):
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def read_version(root):
    vpath = os.path.join(root, "version.py")
    if not os.path.isfile(vpath):
        return "unknown"
    ns = {}
    with io.open(vpath, encoding="utf-8") as fh:
        exec(fh.read(), ns)  # noqa: S102 - trusted local build file
    return ns.get("__version__", "unknown")


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Write a release file-hash manifest.")
    ap.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--scope", choices=("source", "full"), default="source")
    ap.add_argument("--out", default=None,
                    help="output file (default: SOURCE_MANIFEST.txt / "
                         "FULL_MANIFEST.txt)")
    ap.add_argument("--product", default="Whereisit")
    ap.add_argument("--version", default=None)
    ap.add_argument("--print-hash", action="store_true")
    args = ap.parse_args(argv)

    root = os.path.abspath(args.root)
    version = args.version or read_version(root)
    out_name = args.out or ("SOURCE_MANIFEST.txt" if args.scope == "source"
                            else "FULL_MANIFEST.txt")

    rows = build_manifest(root, args.scope)
    body = manifest_body(rows)
    agg = aggregate_hash(body)

    if args.print_hash:
        print(agg)
        return 0

    out_path = os.path.join(root, out_name)
    with io.open(out_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(f"# {args.product} — {args.scope} manifest\n")
        fh.write(f"# version:    {version}\n")
        fh.write(f"# scope:      {args.scope}\n")
        fh.write(f"# generated:  {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
        fh.write(f"# files:      {len(rows)}\n")
        fh.write(f"# aggregate:  {agg}\n")
        fh.write("#\n")
        fh.write("# Check a tree against this manifest:  "
                 f"python tools/check_manifest.py --manifest {out_name}\n")
        fh.write("# Format: <sha256>  <size>  <path>\n")
        fh.write("#\n")
        fh.write(body)

    print(f"manifest written: {out_name}  (scope={args.scope})")
    print(f"files recorded  : {len(rows)}")
    print(f"aggregate sha256: {agg}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
