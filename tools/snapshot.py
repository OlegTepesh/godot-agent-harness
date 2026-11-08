#!/usr/bin/env python3
"""Local versions of heavy files (no Git LFS): milestone snapshots named vMAJOR.MINOR_slug.

  tools/py tools/snapshot.py create v0.1_added_face --note "first version of the hero's face"
  tools/py tools/snapshot.py list
  tools/py tools/snapshot.py restore v0.1_added_face [--to DIR]

Heavy directories (heavy_dirs in harness.json) are not in git. `create` requires a clean git tree and a green
`gate.py --full`, tags the commit with the same name and copies the heavy files into
versions/<name>/files/. Files live once in a content-addressed store (versions/.store) and
snapshots hold hard links, so a version costs only the files that changed since earlier ones.
Snapshot milestones, not every change: minor = a finished visible feature or asset set,
major = a playable milestone. See docs/flow.md.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from common import HEAVY_DIRS, ROOT, mark_godot_ignored, read_json, write_json

VERSIONS = ROOT / "versions"
STORE = VERSIONS / ".store"
HASH_CACHE = VERSIONS / ".hashes.json"
NAME = re.compile(r"^v(\d+)\.(\d+)_[a-z0-9]+(?:_[a-z0-9]+)*$")


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def _version_key(name: str) -> tuple[int, int]:
    match = NAME.match(name)
    return (int(match.group(1)), int(match.group(2))) if match else (-1, -1)


def existing_versions() -> list[str]:
    if not VERSIONS.exists():
        return []
    names = [p.name for p in VERSIONS.iterdir() if p.is_dir() and NAME.match(p.name)]
    return sorted(names, key=_version_key)


def _sha256(path: Path, cache: dict) -> str:
    st = path.stat()
    key = f"{path}|{st.st_size}|{st.st_mtime_ns}"
    if key not in cache:
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        cache[key] = digest.hexdigest()
    return cache[key]


def heavy_files() -> list[Path]:
    files = []
    for name in HEAVY_DIRS:
        base = ROOT / name
        if base.exists():
            files += [p for p in base.rglob("*") if p.is_file() and p.name != ".DS_Store"]
    return sorted(files)


def _mb(size: int) -> str:
    return f"{size / 1_000_000:.1f} MB"


def create(name: str, note: str, skip_gate: bool) -> int:
    if not NAME.match(name):
        print(f"The name \"{name}\" does not fit: vMAJOR.MINOR_slug is needed, e.g. v0.1_added_face")
        return 1
    versions = existing_versions()
    if name in versions:
        print(f"Version {name} already exists")
        return 1
    if versions and _version_key(name) <= _version_key(versions[-1]):
        print(f"The number must be greater than the last one ({versions[-1]})")
        return 1
    if _git("status", "--porcelain"):
        print("There are uncommitted changes — commit first, then snapshot")
        return 1
    if not skip_gate:
        gate = subprocess.run([sys.executable, str(ROOT / "tools" / "gate.py"), "--full"], cwd=ROOT)
        if gate.returncode != 0:
            print("No snapshot: gate.py --full is red. A version records a working state only.")
            return 1

    mark_godot_ignored(VERSIONS)
    cache = read_json(HASH_CACHE, {})
    known = {p.name for p in STORE.rglob("*") if p.is_file()} if STORE.exists() else set()
    target = VERSIONS / name / "files"
    manifest: dict[str, dict] = {}
    new_bytes = total_bytes = 0
    for path in heavy_files():
        digest = _sha256(path, cache)
        size = path.stat().st_size
        stored = STORE / digest[:2] / digest
        if digest not in known:
            stored.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, stored)
            stored.chmod(0o444)  # snapshots hard-link the store: editing a copy must not change history
            known.add(digest)
            new_bytes += size
        dest = target / path.relative_to(ROOT)
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.link(stored, dest)
        manifest[path.relative_to(ROOT).as_posix()] = {"sha256": digest, "size": size}
        total_bytes += size
    write_json(HASH_CACHE, cache)

    commit = _git("rev-parse", "HEAD")
    _git("tag", "-a", name, "-m", note or name)
    write_json(VERSIONS / name / "manifest.json", {
        "name": name, "created": datetime.now().isoformat(timespec="seconds"), "git_commit": commit,
        "note": note, "heavy_dirs": list(HEAVY_DIRS), "files": manifest,
        "total_bytes": total_bytes, "new_bytes": new_bytes,
    })
    print(f"Version {name}: git tag on {commit[:8]}, {len(manifest)} heavy files, {_mb(total_bytes)}, "
          f"new on disk {_mb(new_bytes)}")
    if versions and new_bytes == 0:
        print("  The heavy files did not change since the earlier versions: this is in effect just a git tag.")
    return 0


def list_versions() -> int:
    versions = existing_versions()
    if not versions:
        print("No versions yet. Create one: tools/py tools/snapshot.py create v0.1_slug --note \"...\"")
        return 0
    for name in versions:
        m = read_json(VERSIONS / name / "manifest.json", {})
        print(f"{name:<28} {m.get('created', '?'):<20} {m.get('git_commit', '')[:8]}  "
              f"files {len(m.get('files', {})):>5}  new {_mb(m.get('new_bytes', 0)):>9}  {m.get('note', '')}")
    store = sum(p.stat().st_size for p in STORE.rglob("*") if p.is_file()) if STORE.exists() else 0
    print(f"Store (the unique content of all versions): {_mb(store)}")
    return 0


def restore(name: str, to: str | None) -> int:
    source = VERSIONS / name / "files"
    if not source.exists():
        print(f"No version {name}")
        return 1
    dest = Path(to) if to else VERSIONS / "_restore" / name
    shutil.copytree(source, dest, dirs_exist_ok=True)
    for path in dest.rglob("*"):
        if path.is_file():
            path.chmod(0o644)  # store objects are read-only; restored copies are for editing
    print(f"The heavy files of {name} copied to {dest}")
    print(f"The code of this version: git checkout {name} (or git worktree add ../vg-{name} {name})")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    make = sub.add_parser("create")
    make.add_argument("name")
    make.add_argument("--note", default="")
    make.add_argument("--skip-gate", action="store_true", help="only when the gate itself cannot run")
    sub.add_parser("list")
    back = sub.add_parser("restore")
    back.add_argument("name")
    back.add_argument("--to", default=None)
    args = parser.parse_args()
    if args.command == "create":
        return create(args.name, args.note, args.skip_gate)
    if args.command == "list":
        return list_versions()
    return restore(args.name, args.to)


if __name__ == "__main__":
    sys.exit(main())
