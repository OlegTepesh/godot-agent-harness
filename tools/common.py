"""Shared paths and rules for the agent harness tools (gate, hooks, perf, capture).

Project-specific settings live in harness.json at the repository root:
godot_dir (the Godot project folder), godot_bin, game_code_dir (where gameplay rules such as
"randomness only through Rng" apply), rng_owner, heavy_dirs (kept out of git), max_commit_mb,
load_scenario (the default scenario of perf.py and capture.py), mode ("prototype" or "production").
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
ARTIFACTS = ROOT / "artifacts"
BASELINES = TOOLS / "baselines"
CONFIG_FILE = ROOT / "harness.json"

_DEFAULTS: dict[str, Any] = {
    "godot_dir": "game",
    "godot_bin": "",
    "game_code_dir": "src",
    "rng_owner": "src/core/rng.gd",
    "heavy_dirs": ["art", "game/assets"],
    "max_commit_mb": 5,
    "load_scenario": "perf_probe",
    # Who judges a protected-file edit that does not only tighten the gate: "codex" (the gate reviewer,
    # tools/gate_reviewer.py, with Claude as the spare), "claude" (Claude, spare Codex) or "off" (the human).
    # With neither installed the human decides anyway.
    "gate_reviewer": "off",
    # How the human decides: "defer" — the action is denied and queued, the work goes on, the human answers in
    # the chat at the end of the turn (tools/approvals.py); "ask" — a modal question right away.
    "human_decisions": "defer",
    # "production" — every gate change is the reviewer's or the human's (the harness up to 1.7); "prototype" — the
    # same checks, but changed digests, fewer tests and edits of protected files outside CORE are accepted by the
    # harness itself and journaled. A harness.json without the key is production.
    "mode": "production",
    # "ask" — Claude Code asks for permission as its permission mode says; "full" — `harness.py install` puts the
    # allow rules into .claude/settings.json, so shell commands and edits inside the project run without a prompt.
    # Nothing in tools/ reads it to decide anything: guard.py and the gate judge the same in both.
    "autonomy": "ask",
}
MODES = ("prototype", "production")


def _load_config() -> dict[str, Any]:
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return {**_DEFAULTS, **{k: v for k, v in data.items() if not k.startswith("_")}}


def _default_godot_bin() -> str:
    if sys.platform == "darwin":
        return "/Applications/Godot.app/Contents/MacOS/Godot"
    return shutil.which("godot") or shutil.which("godot4") or "godot"


CONFIG = _load_config()
GODOT_DIR: str = CONFIG["godot_dir"].strip("/").removeprefix(".").strip("/")  # "" = project.godot at the root
GAME = ROOT / GODOT_DIR if GODOT_DIR else ROOT
GAME_CODE_DIR: str = CONFIG["game_code_dir"].strip("/")  # relative to the Godot project
RNG_OWNER: str = CONFIG["rng_owner"]  # relative to the Godot project
HEAVY_DIRS: tuple[str, ...] = tuple(CONFIG["heavy_dirs"])
MAX_COMMIT_MB: float = float(CONFIG["max_commit_mb"])
LOAD_SCENARIO: str = CONFIG["load_scenario"]  # the project's load scenario; perf_probe until it has one
GATE_REVIEWER: str = CONFIG["gate_reviewer"]
AUTONOMY: str = str(CONFIG["autonomy"])
GODOT_BIN = os.environ.get("GODOT_BIN") or CONFIG["godot_bin"] or _default_godot_bin()


def _mode(value: Any) -> tuple[str, str]:
    """(mode, configuration error). An unknown mode works as production, the strictest, until the human fixes
    harness.json; gate.py stays red meanwhile."""
    if isinstance(value, str) and value in MODES:
        return value, ""
    return "production", (f'harness.json: unknown "mode" {json.dumps(value, ensure_ascii=False)} — it is "prototype" '
                          'or "production". Until the human fixes the file, the harness works as in production and '
                          "the gate is red.")


MODE, CONFIG_ERROR = _mode(CONFIG["mode"])
PROTOTYPE = MODE == "prototype"


def in_godot(path: str) -> str:
    """Repository-relative path of a file inside the Godot project."""
    return f"{GODOT_DIR}/{path}" if GODOT_DIR else path


# Files the agent must not weaken. While the gate is red, edits are denied (ratchet). While it is
# green, an edit that only tightens the gate passes (guard.py), any other goes to the gate reviewer
# (tools/gate_reviewer.py) or to the human. Paths are relative to ROOT; a trailing "/" protects a
# whole directory.
PROTECTED = (
    "harness.json",
    "tools/common.py",
    "tools/godot.py",
    "tools/gate.py",
    "tools/check_file.py",
    "tools/guard.py",
    "tools/lint_resources.py",
    "tools/perf.py",
    "tools/gate_reviewer.py",
    "tools/gate_reviewer.md",
    "tools/gate_reviewer_fixtures.json",
    "tools/approvals.py",
    "tools/scenarios.json",
    "tools/perf_thresholds.json",
    "tools/log_allowlist.txt",
    "tools/gate_fixtures/",
    "tools/baselines/",
    "tools/githooks/",
    # the launch chain: the hooks and pre-commit start the gate through tools/py and precommit.py, and the tests
    # run in the GdUnit4 runner
    "tools/py",
    "tools/precommit.py",
    in_godot("addons/gdUnit4/"),
    ".claude/settings.json",
    "docs/gate-changes.md",
    in_godot("harness/harness.gd"),
    in_godot("harness/harness_scenario.gd"),
    in_godot("harness/harness_perf.gd"),
    in_godot("harness/check_all.gd"),
)
# The gate's own state: the verdict, the caches, the history, the queue. Only the gate and the hooks write it; an
# agent write through Edit, Write or Bash is denied in both modes.
GATE_STATE = "artifacts/gate/"
# Protected files the gate reviewer never judges: the protection itself (this list, the guard, the
# reviewer, its prompt and checks, the hooks), the project settings, the measured baselines and the
# reviewer's own journal. Otherwise the agent could switch its reviewer off through the reviewer.
HUMAN_ONLY = (
    "harness.json",
    "tools/common.py",
    "tools/guard.py",
    "tools/gate_reviewer.py",
    "tools/gate_reviewer.md",
    "tools/gate_reviewer_fixtures.json",
    "tools/approvals.py",
    "tools/baselines/",
    ".claude/settings.json",
    "docs/gate-changes.md",
)

# The core of the protection: in the prototype mode only these stay the human's (and closed while the gate is
# red); every other protected file passes without the reviewer and is journaled. It is the protection itself
# (guard, approvals, the reviewer's files, the hooks, the settings, the journal), the launch chain (tools/py,
# precommit, the GdUnit4 runner), every Python script in tools/ (is_core: the gate and the hooks run them, and a
# new tools/json.py would shadow a module they import) and the in-game code that decides a verdict (check_all,
# the harness that runs scenarios and writes their digests). log_allowlist.txt is not here, but guard.py lets
# only removals from it pass (an added line hides log lines from the gate).
CORE = (
    "harness.json",
    "tools/py",
    "tools/precommit.py",
    "tools/common.py",  # these and every other tools/*.py: is_core()
    "tools/guard.py",
    "tools/gate.py",
    "tools/godot.py",
    "tools/lint_resources.py",
    "tools/check_file.py",
    "tools/approvals.py",
    "tools/gate_reviewer.py",
    "tools/gate_reviewer.md",
    "tools/gate_reviewer_fixtures.json",
    "tools/githooks/",
    ".claude/settings.json",
    "docs/gate-changes.md",
    in_godot("addons/gdUnit4/"),
    in_godot("harness/check_all.gd"),
    in_godot("harness/harness.gd"),
    in_godot("harness/harness_scenario.gd"),
)
_TOOLS_SCRIPT = re.compile(r"tools/[^/]+\.py")

# Godot 3 API that models still write for Godot 4. (regex, replacement hint)
GODOT3_TOKENS: tuple[tuple[str, str], ...] = (
    (r"\byield\s*\(", "await signal / await func()"),
    (r"^\s*export(\s*\(|\s+var\b)", "@export var"),
    (r"^\s*onready\s+var\b", "@onready var"),
    (r"^\s*tool\s*$", "@tool"),
    (r"\bsetget\b", "a property with set(value): / get:"),
    (r"\.instance\(\)", ".instantiate()"),
    (r"\bKinematicBody(2D)?\b", "CharacterBody3D / CharacterBody2D"),
    (r"\bSpatial\b", "Node3D"),
    (r"\bSpatialMaterial\b", "StandardMaterial3D"),
    (r"\bMeshInstance\b", "MeshInstance3D"),
    (r"\bRigidBody\b", "RigidBody3D"),
    (r"\bStaticBody\b", "StaticBody3D"),
    (r"\bCollisionShape\b", "CollisionShape3D"),
    (r"\bRayCast\b", "RayCast3D"),
    (r"\bPosition3D\b", "Marker3D"),
    (r"\bPosition2D\b", "Marker2D"),
    (r"\bPool(Byte|Int|Real|String|Vector2|Vector3|Color)Array\b", "Packed*Array"),
    (r"\brand_range\s*\(", "Rng.randf_range()"),
    (r"\bdeg2rad\b|\brad2deg\b", "deg_to_rad() / rad_to_deg()"),
    (r"\bstepify\s*\(", "snappedf()"),
    (r"\bstr2var\b|\bvar2str\b", "str_to_var() / var_to_str()"),
    (r"\bfuncref\s*\(", "Callable"),
    (r"\.connect\(\s*\"[^\"]+\"\s*,\s*self\b", "signal_name.connect(callable)"),
    (r"\bFile\.new\(\)", "FileAccess.open()"),
    (r"\bDirectory\.new\(\)", "DirAccess.open()"),
    (r"\bOS\.get_ticks_(msec|usec)\b", "Time.get_ticks_msec() / usec()"),
    (r"\bTween\.new\(\)", "create_tween()"),
)

# Gameplay randomness must go through Rng (RNG_OWNER).
GLOBAL_RNG = re.compile(r"(?<![\w.])(randf|randi|randf_range|randi_range|randfn|randomize)\s*\(")

_STRING = re.compile(r"\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'")


def mark_godot_ignored(directory: Path) -> None:
    """Godot (and the harness) skip folders that contain .gdignore: tools, artifacts, versions."""
    try:
        directory.mkdir(parents=True, exist_ok=True)
        (directory / ".gdignore").touch(exist_ok=True)
    except OSError:
        pass


def project_files(game: Path = GAME) -> list[Path]:
    """Files of the Godot project, skipping .godot/, .git/ and folders with .gdignore."""
    files: list[Path] = []
    for directory, subdirs, names in os.walk(game):
        subdirs[:] = sorted(d for d in subdirs if d not in (".godot", ".git")
                            and not (Path(directory) / d / ".gdignore").exists())
        files += [Path(directory) / name for name in sorted(names)]
    return files


def godot_ignored(path: Path, game: Path = GAME) -> bool:
    """True when Godot does not see the file: outside the project, in .godot/ or under a .gdignore."""
    path, game = path.resolve(), game.resolve()
    for parent in path.parents:
        if parent == game:
            return False
        if parent.name in (".godot", ".git") or (parent / ".gdignore").exists():
            return True
    return True


def rel(path: Path | str) -> str:
    """Path relative to ROOT with forward slashes; absolute paths outside ROOT stay as is."""
    p = Path(path)
    if not p.is_absolute():
        p = Path.cwd() / p
    p = Path(os.path.normpath(p))
    try:
        return p.relative_to(ROOT).as_posix()
    except ValueError:
        return p.as_posix()


def res_to_path(res: str, game: Path = GAME) -> Path:
    return game / res.removeprefix("res://")


def path_to_res(path: Path, game: Path = GAME) -> str:
    return "res://" + path.resolve().relative_to(game.resolve()).as_posix()


def _listed(relpath: str, paths: tuple[str, ...]) -> bool:
    return any(relpath == p or (p.endswith("/") and relpath.startswith(p)) for p in paths)


def is_protected(relpath: str) -> bool:
    return _listed(relpath, PROTECTED)


def is_human_only(relpath: str) -> bool:
    return _listed(relpath, HUMAN_ONLY)


def is_core(relpath: str) -> bool:
    """CORE, plus every Python script directly in tools/, existing or new."""
    return _listed(relpath, CORE) or bool(_TOOLS_SCRIPT.fullmatch(relpath))


def code_only(line: str) -> str:
    """GDScript line without string literals and comments, for token checks."""
    return _STRING.sub('""', line).split("#", 1)[0]


def godot3_issues(text: str) -> list[tuple[int, str, str]]:
    """(line number, matched token, replacement) for Godot 3 API in GDScript source."""
    issues = []
    for number, line in enumerate(text.splitlines(), 1):
        code = code_only(line)
        for pattern, hint in GODOT3_TOKENS:
            match = re.search(pattern, code)
            if match:
                issues.append((number, match.group(0).strip(), hint))
    return issues


def read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def gate_is_red() -> bool:
    last = read_json(ARTIFACTS / "gate" / "last.json", {})
    return last.get("verdict") not in (None, "ok")


# The journal of gate changes that passed without the human: the gate reviewer's "allow" (gate_reviewer.py) and,
# in the prototype mode, whatever the harness accepted by itself. In git, so the changes travel with the code.
GATE_CHANGES = ROOT / "docs" / "gate-changes.md"
GATE_CHANGES_HEADER = (
    "# Gate changes passed without the human\n\n"
    "The harness appends here every gate change that passed without the human: the edits of protected files the "
    "gate reviewer (Codex, Claude as the spare) let pass, and in the prototype mode every change the harness "
    "accepted by itself — an edit of a protected file outside the core, a changed digest, fewer tests. The human "
    "reads the new entries at the end of a feature (`/review` and acceptance) and before switching to production. "
    "The file is protected, the agent does not edit it. New entries go at the bottom.\n"
)


def journal_gate_change(title: str, body: str) -> None:
    """Append an entry to docs/gate-changes.md: "## <time> — <title>" and the body. One append in one write, so
    entries of two writers do not overwrite each other. Raises OSError when the journal cannot be written: the
    caller then does not accept the change (an accepted change is never unaudited)."""
    entry = f"\n## {datetime.now().strftime('%Y-%m-%d %H:%M')} — {title}\n\n{body.strip()}\n"
    GATE_CHANGES.parent.mkdir(parents=True, exist_ok=True)
    with open(GATE_CHANGES, "a", encoding="utf-8") as journal:
        journal.write((GATE_CHANGES_HEADER if journal.tell() == 0 else "") + entry)


mark_godot_ignored(ARTIFACTS)
