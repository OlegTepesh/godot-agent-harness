#!/usr/bin/env python3
"""PostToolUse hook (Edit|Write): quick check of the one file that was just edited.

.gd   -> linter (Godot 3 API, global RNG) + parse via `--check-only` (verdict from the log);
.tscn/.tres -> linter. Other files are ignored. Silent when fine; on problems prints them to
stderr and exits 2, which shows them to the agent (the edit itself stays).

  echo '{"tool_input": {"file_path": "game/src/x.gd"}}' | tools/py tools/check_file.py
  tools/py tools/check_file.py game/src/x.gd
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import godot
from common import GAME, godot_ignored, path_to_res, project_files, rel
from lint_resources import lint_file

CHECK_TIMEOUT_S = 20
IMPORT_TIMEOUT_S = 120
CLASS_CACHE = GAME / ".godot" / "global_script_class_cache.cfg"
_CLASS_NAME = re.compile(r"^class_name\s+(\w+)", re.M)
_CACHED_CLASS = re.compile(r'"class":\s*&"(\w+)"')


def _declared_classes() -> set[str]:
    names: set[str] = set()
    for path in project_files(GAME):
        if path.suffix == ".gd" and "addons" not in path.relative_to(GAME).parts:
            names.update(_CLASS_NAME.findall(path.read_text(encoding="utf-8", errors="replace")))
    return names


def _class_cache_stale() -> bool:
    """A class_name Godot has not imported yet resolves to Variant and fakes a cascade of errors."""
    cached = set(_CACHED_CLASS.findall(CLASS_CACHE.read_text(encoding="utf-8"))) if CLASS_CACHE.exists() else set()
    return bool(_declared_classes() - cached)


def check(path: Path) -> list[str]:
    path = path.resolve()
    if not path.exists() or godot_ignored(path):
        return []
    if path.suffix not in (".gd", ".tscn", ".tres"):
        return []
    problems = [str(issue) for issue in lint_file(path)]
    if path.suffix == ".gd":
        if _class_cache_stale():
            imported = godot.run(["--import"], "import", IMPORT_TIMEOUT_S)
            problems += [str(i) for i in imported.issues]
        result = godot.run(["--check-only", "--script", path_to_res(path)], "check-file", CHECK_TIMEOUT_S)
        problems += [str(i) for i in result.issues]
        if result.verdict in ("timeout", "infra") and not result.issues:
            problems.append(f"the check of {rel(path)} did not finish ({result.verdict}), log: {rel(result.log_path)}")
    return problems


def main(argv: list[str]) -> int:
    if argv:
        paths = [Path(a) for a in argv]
    else:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        tool_input = payload.get("tool_input", {})
        file_path = tool_input.get("file_path") or payload.get("tool_response", {}).get("filePath")
        paths = [Path(file_path)] if file_path else []
    problems = [p for path in paths for p in check(path)]
    if not problems:
        return 0
    print("The check of the edit found problems (the edit is already written — fix it):", file=sys.stderr)
    for problem in problems[:30]:
        print(f"  {problem}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
