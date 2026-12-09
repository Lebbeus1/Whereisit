#!/usr/bin/env python3
"""
check_manifest.py — detect and document what changed since a release, without git.

Compares the current source tree against SOURCE_MANIFEST.txt (or a named manifest)
and reports:

    ~ MODIFIED  <path>     content changed since the manifest was written
    - REMOVED   <path>     file was in the manifest but is gone
    + ADDED     <path>     file is present but not in the manifest

Exit codes:
    0  tree matches the manifest
    1  differences found (drift, i.e. changes to document)
    2  the check could not run (manifest missing/unreadable)

Typical uses:
    python tools/check_manifest.py                       # check before a build
    python tools/check_manifest.py --changes CHANGES.md  # record what changed, for the changelog

Standard library only.
"""

import argparse
import io
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_manifest import build_manifest, aggregate_hash, manifest_body  # noqa: E402

ROW = re.compile(r"^([0-9a-f]{64})\s+(\d+)\s+(.+)$")


def read_manifest(path):
    rows = {}
    header = {}
    with io.open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if not line:
                continue
            if line.startswith("#"):
                if ":" in line:
                    k, _, v = line[1:].partition(":")
                    header[k.strip()] = v.strip()
                continue
            m = ROW.match(line)
            if not m:
                continue
            digest, size, rel = m.group(1), int(m.group(2)), m.group(3)
            rows[rel] = (digest, size)
    return rows, header


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check a source tree against its manifest.")
    ap.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--manifest", default="SOURCE_MANIFEST.txt")
    ap.add_argument("--scope", choices=("source", "full"), default="source")
    ap.add_argument("--changes", default=None,
                    help="write the differences to this file (e.g. CHANGES.md)")
    args = ap.parse_args(argv)

    root = os.path.abspath(args.root)
    mpath = os.path.join(root, args.manifest)
    if not os.path.isfile(mpath):
        print(f"manifest not found: {mpath}", file=sys.stderr)
        return 2

    recorded, header = read_manifest(mpath)
    scope = header.get("scope", args.scope)
    current = {rel: (digest, size) for rel, size, digest in build_manifest(root, scope)}

    modified, removed, added = [], [], []
    for rel, (digest, _size) in sorted(recorded.items()):
        if rel not in current:
            removed.append(rel)
        elif current[rel][0] != digest:
            modified.append(rel)
    for rel in sorted(current):
        if rel not in recorded:
            added.append(rel)

    print(f"manifest : {args.manifest}")
    print(f"recorded : {header.get('aggregate', '(no aggregate in header)')}")
    current_agg = aggregate_hash(
        manifest_body([(r, s, d) for r, (d, s) in current.items()]))
    print(f"current  : {current_agg}")
    print(f"files    : {len(recorded)} recorded, {len(current)} present")
    print(f"changes  : {len(modified)} modified, {len(removed)} removed, {len(added)} added")
    for rel in modified:
        print(f"  ~ MODIFIED  {rel}")
    for rel in removed:
        print(f"  - REMOVED   {rel}")
    for rel in added:
        print(f"  + ADDED     {rel}")

    if args.changes:
        with io.open(os.path.join(root, args.changes), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(f"# Source changes detected {time.strftime('%Y-%m-%d %H:%M:%S')}\n\n")
            fh.write(f"Compared against `{args.manifest}` "
                     f"(aggregate {header.get('aggregate', 'unknown')}).\n\n")
            for label, items in (("Modified", modified), ("Removed", removed), ("Added", added)):
                fh.write(f"## {label} ({len(items)})\n\n")
                for rel in items:
                    fh.write(f"- `{rel}`\n")
                if not items:
                    fh.write("- none\n")
                fh.write("\n")
        print(f"change report written: {args.changes}")

    if modified or removed or added:
        return 1
    print("no differences — the tree matches the manifest")
    return 0


if __name__ == "__main__":
    sys.exit(main())
