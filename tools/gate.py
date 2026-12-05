#!/usr/bin/env python3
"""The gate: one verdict for Claude Code (Stop hook), Codex (git pre-commit) and the human.

  tools/py tools/gate.py --fast              lint, import, load every script/scene, unit tests (≤30 s);
                                             instant when nothing changed since the last run
  tools/py tools/gate.py --full              + all tests, scenarios with digests, windowed smoke, self-test
  tools/py tools/gate.py --self-test         every broken fixture in tools/gate_fixtures must turn red
  tools/py tools/gate.py --fast --hook=stop  Claude Code Stop hook protocol: exit 2 blocks the turn
  tools/py tools/gate.py --accept-digests    store current scenario digests as reference (human confirms)
  tools/py tools/gate.py --accept-new-digests  store digests only where a scenario has none yet; a changed
                                             one stays red (only tightens the gate: no human needed)
  tools/py tools/gate.py --accept-test-count accept a smaller number of tests (human confirms): a suite that passes
                                             takes its new count, a failed or unrun one keeps its old count

harness.json "mode": "production" — a changed digest and fewer tests are red until the human accepts them;
"prototype" — the same checks, but the gate accepts a changed or missing digest and fewer tests by itself and
journals each in docs/gate-changes.md. The summary line names the mode: GATE OK fast [prototype]: …

Exit codes: 0 green, 1 red, 3 infrastructure failure (no Godot, timeout, an unknown mode in harness.json).
Only failures are printed; every run is appended to artifacts/gate/history.jsonl.
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import json
import os
import re
import shutil
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import godot
from approvals import stop_message
from common import (ARTIFACTS, BASELINES, CONFIG_ERROR, CONFIG_FILE, GAME, GAME_CODE_DIR, HEAVY_DIRS, MODE, PROTOTYPE,
                    ROOT, TOOLS, journal_gate_change, project_files, read_json, rel, write_json)
from lint_resources import lint_tree

GATE_DIR = ARTIFACTS / "gate"
FIXTURES = TOOLS / "gate_fixtures"
SCENARIOS = TOOLS / "scenarios.json"
DIGESTS = BASELINES / "digests.json"
TEST_COUNTS = BASELINES / "test_counts.json"
FAST_BUDGET_S = 45.0
RELEASE_AFTER_BLOCKS = 4  # identical Stop-hook blocks in a row before the turn is let go
TEXT_SUFFIXES = {".gd", ".tscn", ".tres", ".gdshader"}
CHECK_MARKER = "CHECK_ALL DONE"
RESULT_LINE = re.compile(r"^HARNESS RESULT: (PASS|FAIL)\b.*$", re.M)
FAIL_LINE = re.compile(r"^HARNESS FAIL: (.*)$", re.M)
TEST_SUITE_LINE = re.compile(r"^Run Test Suite: res://(\S+?)\.gd\s*$")
TEST_CASE_LINE = re.compile(r"^\s*res://(\S+?)\.gd > (\S+) (?:STARTED|PASSED|FAILED|ERROR|FLAKY|SKIPPED)\b")
ORPHAN_LINE = re.compile(r"WARNING: Detected (\d+) possible orphan nodes")
ORPHAN_SUMMARY = re.compile(r"^Overall Summary:.*\|\s*(\d+) orphans\s*\|", re.M)
HEADLESS_FRAME_FUSE = 60 * 60 * 10  # ten minutes of game time


@dataclass
class Step:
    name: str
    ok: bool
    lines: list[str] = field(default_factory=list)
    info: str = ""
    infra: bool = False
    duration_s: float = 0.0


@dataclass
class GateResult:
    mode: str
    steps: list[Step]
    duration_s: float
    cached: bool = False

    @property
    def verdict(self) -> str:
        if all(s.ok for s in self.steps):
            return "ok"
        return "infra" if any(s.infra for s in self.steps if not s.ok) else "fail"

    def report(self) -> str:
        if self.verdict == "ok":
            infos = ", ".join(s.info or s.name for s in self.steps)
            note = " (unchanged since the last run)" if self.cached else ""
            return f"GATE OK {self.mode} [{MODE}]: {infos} — {self.duration_s:.1f} s{note}"
        lines = [f"GATE {self.verdict.upper()} {self.mode} [{MODE}] — {self.duration_s:.1f} s"
                 + (" (cached: nothing changed since the last red run)" if self.cached else "")]
        for step in self.steps:
            mark = "✓" if step.ok else "✗"
            lines.append(f"{mark} {step.name}" + (f": {step.info}" if step.info else ""))
            if not step.ok:
                lines += [f"    {line}" for line in step.lines[:25]]
                if len(step.lines) > 25:
                    lines.append(f"    … and {len(step.lines) - 25} more")
        return "\n".join(lines)


# ---------------------------------------------------------------- fingerprints

def _game_files(game: Path = GAME) -> list[Path]:
    return project_files(game)


def _tool_files() -> list[Path]:
    # harness.json too: switching the mode must not reuse a verdict cached in the other one
    paths = list(TOOLS.glob("*.py")) + [SCENARIOS, TOOLS / "log_allowlist.txt", CONFIG_FILE]
    paths += [p for p in FIXTURES.rglob("*") if p.is_file()] + [p for p in BASELINES.rglob("*") if p.is_file()]
    return sorted(p for p in paths if p.exists())


def _stat_hash(paths: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in paths:
        st = path.stat()
        digest.update(f"{rel(path)}|{st.st_size}|{st.st_mtime_ns}\n".encode())
    return digest.hexdigest()[:16]


def change_fingerprint() -> str:
    return _stat_hash(_game_files() + _tool_files())


def import_fingerprint(game: Path = GAME) -> str:
    """Changes only when an import is needed: files added/removed, assets or class_name scripts changed."""
    digest = hashlib.sha256()
    for path in _game_files(game):
        name = path.relative_to(game).as_posix()
        digest.update(name.encode())
        text_file = path.suffix in TEXT_SUFFIXES
        if not text_file or (path.suffix == ".gd"
                             and "class_name" in path.read_text(encoding="utf-8", errors="replace")):
            st = path.stat()
            digest.update(f"|{st.st_size}|{st.st_mtime_ns}".encode())
        digest.update(b"\n")
    return digest.hexdigest()[:16]


# ---------------------------------------------------------------- steps

def _timed(func: Callable[..., Step]) -> Callable[..., Step]:
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Step:
        started = time.monotonic()
        step = func(*args, **kwargs)
        step.duration_s = time.monotonic() - started
        return step
    return wrapper


def _godot_step(name: str, result: godot.RunResult, info: str = "") -> Step:
    lines = [str(i) for i in result.issues]
    if result.marker_missing:
        lines.insert(0, f"no \"{result.marker_missing}\" line — the process crashed or hung")
    if not result.ok:
        lines.append(f"log: {rel(result.log_path)}")
    return Step(name, result.ok, lines, info, infra=result.verdict in ("timeout", "infra"))


@_timed
def step_lint(game: Path = GAME) -> Step:
    lines = [str(i) for i in lint_tree(game)] + scenario_coverage(game)
    return Step("lint", not lines, lines, "lint")


def scenario_coverage(game: Path = GAME) -> list[str]:
    """The gate derives what it covers from the scenario files: a scenario that tools/scenarios.json does not
    list (headless or window), that the self-test does not run, and that not_in_gate does not exempt with a
    reason would silently never run."""
    config = read_json(SCENARIOS, {})
    exempt = config.get("not_in_gate", {})
    covered = {entry["scenario"] for kind in ("headless", "window") for entry in config.get(kind, [])}
    covered |= set(read_json(FIXTURES / "fixtures.json", {}).get("failing_scenarios", []))
    scenario_dir = game / "harness" / "scenarios"
    present = {path.stem for path in scenario_dir.glob("*.gd")}
    lines = [f"tools/scenarios.json: not_in_gate.{name} has no reason — write why the gate does not run it"
             for name, reason in exempt.items() if not isinstance(reason, str) or not reason.strip()]
    lines += [f"tools/scenarios.json: not_in_gate.{name} — there is no scenario {name}.gd, remove the entry"
              for name in sorted(set(exempt) - present)]
    lines += [f"{rel(scenario_dir / (name + '.gd'))}: the gate never runs this scenario — add it to "
              "tools/scenarios.json (headless or window) or to not_in_gate with a reason"
              for name in sorted(present - covered - set(exempt))]
    return lines


@_timed
def step_import(game: Path = GAME, force: bool = False) -> Step:
    state_path = GATE_DIR / ("import_state.json" if game == GAME else "import_state_selftest.json")
    fingerprint = import_fingerprint(game)
    if not force and (game / ".godot").exists() and read_json(state_path, {}).get("fingerprint") == fingerprint:
        return Step("import", True, info="import not needed")
    result = godot.run(["--import"], "import", 240, game=game)
    if result.ok:
        write_json(state_path, {"fingerprint": fingerprint})
    return _godot_step("import", result, "import")


@_timed
def step_check(game: Path = GAME) -> Step:
    result = godot.run(["--script", "res://harness/check_all.gd"], "check", 120, marker=CHECK_MARKER, game=game)
    match = re.search(r"CHECK_ALL DONE files=(\d+) failed=(\d+)", result.output)
    files = int(match.group(1)) if match else 0
    step = _godot_step("check", result, f"{files} files loaded")
    for failed in re.findall(r"^CHECK_ALL FAIL (\S+)", result.output, re.M):
        step.ok = False
        step.lines.insert(0, f"{failed}: did not load")
    return step


def _parse_junit(path: Path) -> tuple[int, list[str]]:
    root = ET.parse(path).getroot()
    total = 0
    failures: list[str] = []
    for case in root.iter("testcase"):
        total += 1
        for child in case:
            if child.tag in ("failure", "error"):
                text = (child.get("message") or child.text or "").strip().splitlines()
                detail = next((t.strip() for t in text if t.strip()), child.tag)
                failures.append(f"{case.get('classname')}::{case.get('name')}: {detail[:200]}")
                break
    return total, failures


def _orphan_lines(output: str) -> list[str]:
    """GdUnit only warns about nodes a test left outside the tree (exit 101, not in the JUnit report), so the
    gate reads them from the console: each warning goes to the test or suite printed above it."""
    where, lines = "", []
    for line in output.splitlines():
        if test := TEST_CASE_LINE.match(line):
            where = f"{Path(test.group(1)).name}::{test.group(2)}"
        elif suite := TEST_SUITE_LINE.match(line):
            where = Path(suite.group(1)).name
        elif orphans := ORPHAN_LINE.search(line):
            lines.append(f"{where or 'tests'}: {orphans.group(1)} orphan node(s) — a node was left outside the tree "
                         "and never freed. In a test: auto_free(…) or free(); if game code creates it, it is a leak")
    summary = ORPHAN_SUMMARY.search(output)
    if not lines and summary and int(summary.group(1)) > 0:
        lines.append(f"tests: {summary.group(1)} orphan node(s) in the GdUnit summary, test unknown — see the log")
    return lines


@_timed
def step_tests(targets: list[str], label: str, game: Path = GAME, check_count: bool = True) -> Step:
    report_dir = ARTIFACTS / "tests" / label
    shutil.rmtree(report_dir, ignore_errors=True)
    args = ["-s", "-d", "--remote-debug", "tcp://127.0.0.1:0", "res://addons/gdUnit4/bin/GdUnitCmdTool.gd"]
    for target in targets:
        args += ["-a", target]
    args += ["-c", "--ignoreHeadlessMode", "-rd", os.path.relpath(report_dir, game), "-rc", "1"]
    result = godot.run(args, f"tests-{label}", 300, game=game)
    step = _godot_step(f"tests:{label}", result)
    reports = sorted(report_dir.glob("*/results.xml"))
    if not reports:
        step.ok = False
        step.lines.insert(0, "no JUnit report: the test runner died before the end")
        return step
    total, failures = _parse_junit(reports[-1])
    step.info = f"{total} tests"
    failures += _orphan_lines(result.output)
    if failures:
        step.ok = False
        step.lines = failures + step.lines
    if total == 0:
        step.ok = False
        step.lines.insert(0, f"no tests found in {', '.join(targets)}")
    if check_count and step.ok:
        step = _check_test_count(step, label, total)
    return step


# --accept-test-count: a suite that passed with fewer tests takes its new count. A suite that failed, crashed or
# did not run keeps the count it had (step_tests reaches _check_test_count only for a green suite).
_accept_fewer_tests = False


def _check_test_count(step: Step, label: str, total: int) -> Step:
    counts = read_json(TEST_COUNTS, {})
    known = counts.get(label, 0)
    if total < known and (PROTOTYPE or _accept_fewer_tests):
        if PROTOTYPE:  # a prototype throws code away: accepted, but never silently — the journal comes first
            try:
                journal_gate_change("`tools/baselines/test_counts.json` — prototype: fewer tests, accepted by the gate",
                                    f"tests:{label}: {known} → {total}.")
            except OSError as error:
                step.ok = False
                step.lines.insert(0, f"fewer tests: {known} before, {total} now, and the journal docs/gate-changes.md "
                                     f"cannot be written ({error}) — the drop is not accepted")
                return step
            step.info += f" ({known - total} fewer: accepted, journaled)"
        counts[label] = total
        write_json(TEST_COUNTS, counts)
    elif total < known:
        step.ok = False
        step.lines.insert(0, f"fewer tests: {known} before, {total} now. A suite went missing? If the tests "
                             "were removed on purpose — tools/py tools/gate.py --accept-test-count (the human confirms)")
    elif total > known:
        counts[label] = total
        write_json(TEST_COUNTS, counts)
    return step


def run_scenario(name: str, seed: int, args: list[str], *, window: bool = False,
                 game: Path = GAME) -> tuple[godot.RunResult, dict, list[str]]:
    state_path = ARTIFACTS / "runs" / f"{name}-{seed}.json"
    state_path.unlink(missing_ok=True)
    # Headless runs are uncapped: --quit-after is a cheap fuse if the harness never reports.
    godot_args = [] if window else ["--fixed-fps", "60", "--quit-after", str(HEADLESS_FRAME_FUSE)]
    godot_args += ["--", f"--scenario={name}", f"--seed={seed}", f"--state-out={state_path}", *args]
    result = godot.run(godot_args, f"scenario-{name}", 180, headless=not window, marker="HARNESS RESULT:", game=game)
    verdict = RESULT_LINE.search(result.output)
    problems = FAIL_LINE.findall(result.output)
    if verdict and verdict.group(1) == "FAIL" and not problems:
        problems = ["the scenario returned FAIL"]
    return result, read_json(state_path, {}), problems


def _digest_key(name: str, seed: int, args: list[str]) -> str:
    return f"{name}@{seed} {' '.join(args)}".strip()


def judge_digest(label: str, key: str, digest: str, digests: dict, accept: str = "") -> tuple[str, str]:
    """(problem, accepted change) of one digest run; what is accepted goes into `digests`. accept: "" compares,
    "all" stores every digest, "new" stores only missing ones. In the prototype mode a missing or changed digest
    is accepted as well, and the change is returned for the journal."""
    known = digests.get(key)
    if not digest:  # an empty digest would be stored and then match forever
        return (f"{label}: the run left no digest in its state (artifacts/runs/…json) — the harness did not write the "
                "state, so there is nothing to compare"), ""
    if known == digest:
        return "", ""
    change = f"`{key}`: {known or 'none'} → {digest}" if PROTOTYPE else ""
    if accept == "all" or (accept == "new" and known is None) or PROTOTYPE:
        digests[key] = digest
        return "", change
    if known is None:
        return f"{label}: no reference digest — tools/py tools/gate.py --accept-new-digests", ""
    return (f"{label}: digest changed ({known} → {digest}). The same seed now behaves differently. On purpose "
            "(balance, rules) — --accept-digests (the human confirms), otherwise it is a regression"), ""


@_timed
def step_scenarios(accept_digests: str = "") -> Step:
    """accept_digests: "" compares, "all" stores every digest, "new" stores only missing ones."""
    config = read_json(SCENARIOS, {})
    digests = read_json(DIGESTS, {})
    step = Step("scenarios", True)
    runs = 0
    changes: list[str] = []
    for entry in config.get("headless", []):
        for seed in entry.get("seeds", [1]):
            runs += 1
            name, args = entry["scenario"], entry.get("args", [])
            result, state, problems = run_scenario(name, seed, args)
            label = f"{name} seed={seed}"
            if not result.ok or problems:
                step.ok = False
                step.lines += [f"{label}: {p}" for p in problems] + [f"{label}: {l}" for l in _godot_step(label, result).lines]
                continue
            if entry.get("digest"):
                problem, change = judge_digest(label, _digest_key(name, seed, args), state.get("digest", ""),
                                               digests, accept_digests)
                if problem:
                    step.ok = False
                    step.lines.append(problem)
                if change:
                    changes.append(change)
    if changes:  # the journal first: an accepted change is never unaudited
        try:
            journal_gate_change("`tools/baselines/digests.json` — prototype: digests accepted by the gate",
                                "A new reference, or the same seed behaving differently now (balance, rules or a "
                                "regression):\n\n"
                                + "\n".join(f"- {change}" for change in changes))
        except OSError as error:
            step.ok = False
            step.lines.append(f"docs/gate-changes.md: the journal cannot be written ({error}) — "
                              f"{len(changes)} digest change(s) not accepted")
            step.info = f"{runs} runs"
            return step
    if accept_digests or changes:
        write_json(DIGESTS, digests)
    step.info = f"{runs} runs" + (f", {len(changes)} digest(s) accepted and journaled" if changes else "")
    return step


@_timed
def step_window_smoke() -> Step:
    config = read_json(SCENARIOS, {})
    step = Step("window", True)
    for entry in config.get("window", []):
        for seed in entry.get("seeds", [1]):
            result, _state, problems = run_scenario(entry["scenario"], seed, entry.get("args", []), window=True)
            if not result.ok or problems:
                step.ok = False
                label = f"{entry['scenario']} (window)"
                step.lines += [f"{label}: {p}" for p in problems] + [f"{label}: {l}" for l in _godot_step(label, result).lines]
    step.info = "windowed run"
    return step


# ---------------------------------------------------------------- self-test

def _build_selftest_project() -> Path:
    work = ARTIFACTS / "selftest" / "project"
    shutil.rmtree(work.parent, ignore_errors=True)
    heavy = [Path(d).name for d in HEAVY_DIRS if (ROOT / d).resolve().is_relative_to(GAME.resolve())]
    service = (".godot", ".git", "addons", "artifacts", "versions", "tools", ".claude", "docs", *heavy)
    shutil.copytree(GAME, work, ignore=shutil.ignore_patterns(*service))
    try:
        (work / "addons").symlink_to(GAME / "addons", target_is_directory=True)
    except OSError:  # Windows without the right to make symlinks: a copy is slower, the result is the same
        shutil.copytree(GAME / "addons", work / "addons")
    return work


@_timed
def step_self_test() -> Step:
    """Each fixture in tools/gate_fixtures/fixtures.json must be caught by its stage."""
    spec = read_json(FIXTURES / "fixtures.json", {})
    work = _build_selftest_project()
    for fixture in spec.get("fixtures", []):
        target = work / fixture["place"].replace("{code}", GAME_CODE_DIR) / fixture["file"]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(FIXTURES / fixture["file"], target)

    found: dict[str, list[str]] = {
        "lint": step_lint(work).lines,
        "import": step_import(work, force=True).lines,
    }
    found["check"] = step_check(work).lines
    found["test"] = step_tests(["res://tests/selftest"], "selftest", game=work, check_count=False).lines
    step = Step("self-test", True)
    caught = 0
    for fixture in spec.get("fixtures", []):
        if fixture.get("support"):
            continue
        stem = Path(fixture["file"]).stem
        hits = [line for line in found[fixture["stage"]] if stem in line and re.search(fixture["expect"], line)]
        if hits:
            caught += 1
        else:
            step.ok = False
            step.lines.append(f"{fixture['file']}: stage {fixture['stage']} did not catch \"{fixture['expect']}\" — the gate went blind")

    if spec.get("failing_scenarios"):
        step_import()  # class cache for the real project; its own errors are the fast gate's business
    for scenario in spec.get("failing_scenarios", []):
        result, _state, problems = run_scenario(scenario, 1, [])
        if RESULT_LINE.search(result.output) is None:
            step.ok = False
            step.lines.append(f"scenario {scenario} reached no verdict — the harness did not load or hung")
            step.lines += [str(i) for i in result.issues[:5]] + [f"log: {rel(result.log_path)}"]
        elif not problems:
            step.ok = False
            step.lines.append(f"scenario {scenario} must fail but passed — the \"simulation is running\" check is broken")
        else:
            caught += 1
    step.info = f"{caught} broken examples caught"
    return step


# ---------------------------------------------------------------- modes

def run_fast(use_cache: bool = True) -> GateResult:
    started = time.monotonic()
    fingerprint = change_fingerprint()
    cache = read_json(GATE_DIR / "cache_fast.json", {})
    if use_cache and cache.get("fingerprint") == fingerprint and cache.get("verdict") in ("ok", "fail"):
        steps = [Step(s["name"], s["ok"], s["lines"], s["info"]) for s in cache["steps"]]
        return GateResult("fast", steps, time.monotonic() - started, cached=True)

    steps = [step_lint(), step_import()]
    if steps[-1].ok:
        steps.append(step_check())
        if steps[-1].ok:
            steps.append(step_tests(["res://tests/unit"], "unit"))
    result = GateResult("fast", steps, time.monotonic() - started)
    if result.verdict in ("ok", "fail"):
        write_json(GATE_DIR / "cache_fast.json", {
            "fingerprint": change_fingerprint(),
            "verdict": result.verdict,
            "steps": [{"name": s.name, "ok": s.ok, "lines": s.lines, "info": s.info} for s in steps],
        })
    return result


def run_full(accept_digests: str = "") -> GateResult:
    started = time.monotonic()
    fast = run_fast(use_cache=False)
    steps = list(fast.steps)
    if fast.verdict == "ok":
        steps.append(step_tests(["res://tests"], "all"))
        steps.append(step_scenarios(accept_digests))
        steps.append(step_window_smoke())
        steps.append(step_self_test())
    return GateResult("full", steps, time.monotonic() - started)


def _record(result: GateResult) -> None:
    entry = {
        "time": datetime.now().isoformat(timespec="seconds"),
        "mode": result.mode,
        "harness_mode": MODE,
        "verdict": result.verdict,
        "duration_s": round(result.duration_s, 1),
        "cached": result.cached,
        "failures": [line for s in result.steps if not s.ok for line in s.lines[:5]][:15],
    }
    GATE_DIR.mkdir(parents=True, exist_ok=True)
    with open(GATE_DIR / "history.jsonl", "a", encoding="utf-8") as history:
        history.write(json.dumps(entry, ensure_ascii=False) + "\n")
    write_json(GATE_DIR / "last.json", {"verdict": result.verdict, "mode": result.mode, "time": entry["time"]})


def _stop_hook(result: GateResult, payload: dict) -> int:
    """Claude Code Stop hook: exit 2 + stderr blocks the turn; after N identical blocks, let go loudly."""
    streak_path = GATE_DIR / "stop_streak.json"
    if result.verdict == "ok":
        streak_path.unlink(missing_ok=True)
        note = stop_message()  # decisions queued for the human: shown, never blocking
        if note:
            print(json.dumps({"systemMessage": note}, ensure_ascii=False))
        return 0
    report = result.report()
    failure_id = hashlib.sha256("\n".join(l for s in result.steps for l in s.lines).encode()).hexdigest()[:12]
    streak = read_json(streak_path, {})
    count = streak.get("count", 0) + 1 if streak.get("failure") == failure_id and payload.get("stop_hook_active") else 1
    write_json(streak_path, {"failure": failure_id, "count": count})
    if count >= RELEASE_AFTER_BLOCKS:
        message = (f"GATE RED: the turn was let go after {count} identical blocks in a row, the code is broken.\n{report}\n"
                   "Agent: tell the user what you cannot fix, and do not touch the gate.")
        print(json.dumps({"systemMessage": message}, ensure_ascii=False))
        return 0
    print(report, file=sys.stderr)
    print("\nThe turn is not over: the gate is red. Fix the cause in the code (not the gate, the tests or the "
          "thresholds) and end the turn again. Two failed attempts at one error — revert the edit and describe the problem.",
          file=sys.stderr)
    return 2


def main() -> int:
    global _accept_fewer_tests
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--fast", action="store_true")
    mode.add_argument("--full", action="store_true")
    mode.add_argument("--self-test", action="store_true")
    mode.add_argument("--accept-digests", action="store_true")
    mode.add_argument("--accept-new-digests", action="store_true")
    mode.add_argument("--accept-test-count", action="store_true")
    parser.add_argument("--hook", choices=["stop"], help="speak the Claude Code hook protocol")
    parser.add_argument("--no-cache", action="store_true", help="--fast: run even if nothing changed")
    options = parser.parse_args()

    payload: dict = {}
    if options.hook == "stop":
        raw = sys.stdin.read() if not sys.stdin.isatty() else ""
        payload = json.loads(raw) if raw.strip() else {}

    if CONFIG_ERROR:  # nothing runs on a configuration the human has to fix
        name = next(n for n in ("fast", "full", "self-test", "accept-digests", "accept-new-digests", "accept-test-count")
                    if getattr(options, n.replace("-", "_")))
        result = GateResult(name, [Step("config", False, [CONFIG_ERROR], infra=True)], 0.0)
    elif options.accept_test_count:
        _accept_fewer_tests = True
        result = run_full()
    elif options.fast:
        result = run_fast(use_cache=not options.no_cache)
    elif options.full:
        result = run_full()
    elif options.self_test:
        started = time.monotonic()
        result = GateResult("self-test", [step_self_test()], 0.0)
        result.duration_s = time.monotonic() - started
    elif options.accept_new_digests:
        result = run_full(accept_digests="new")
        result.mode = "accept-new-digests"
    else:
        result = run_full(accept_digests="all")
        result.mode = "accept-digests"

    _record(result)
    if options.fast and result.duration_s > FAST_BUDGET_S and not result.cached:
        print(f"WARNING: --fast took {result.duration_s:.0f} s against a budget of {FAST_BUDGET_S:.0f} s — "
              "move the slow part to --full", file=sys.stderr)
    if options.hook == "stop":
        return _stop_hook(result, payload)
    print(result.report())
    return {"ok": 0, "fail": 1, "infra": 3}[result.verdict]


if __name__ == "__main__":
    os.chdir(ROOT)
    sys.exit(main())
