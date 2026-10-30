#!/usr/bin/env python3
"""git pre-commit (tools/githooks/pre-commit): the same gate for Claude, Codex and the human.

1. No heavy files in git: staged files above max_commit_mb (harness.json) are refused; heavy
   files live in heavy_dirs and are versioned by tools/snapshot.py.
2. gate.py --fast must be green (instant when nothing changed since the last green run).
"""
from __future__ import annotations

import subprocess
import sys

from common import HEAVY_DIRS, MAX_COMMIT_MB, ROOT


def staged_heavy_files() -> list[str]:
    names = subprocess.run(["git", "diff", "--cached", "--name-only", "--diff-filter=AM", "-z"],
                           cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\0")
    heavy = []
    for name in filter(None, names):
        path = ROOT / name
        if path.exists() and path.stat().st_size > MAX_COMMIT_MB * 1_000_000:
            heavy.append(f"{name} ({path.stat().st_size / 1_000_000:.1f} МБ)")
    return heavy


def main() -> int:
    heavy = staged_heavy_files()
    if heavy:
        print(f"Коммит остановлен: файлы больше {MAX_COMMIT_MB:g} МБ не идут в git:")
        for item in heavy:
            print(f"  {item}")
        where = ", ".join(HEAVY_DIRS) if HEAVY_DIRS else "папку из heavy_dirs (harness.json; сейчас список пуст)"
        print(f"Тяжёлое держим вне git: кладём в {where} и версионируем tools/snapshot.py.")
        return 1
    gate = subprocess.run([sys.executable, str(ROOT / "tools" / "gate.py"), "--fast"], cwd=ROOT)
    if gate.returncode != 0:
        print("Коммит остановлен: gate.py --fast красный.")
    return gate.returncode


if __name__ == "__main__":
    sys.exit(main())
