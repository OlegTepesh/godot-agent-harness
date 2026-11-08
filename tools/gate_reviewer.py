#!/usr/bin/env python3
"""Gate reviewer: an independent model judges an edit of a protected file that does not only tighten the gate.

guard.py (the PreToolUse hook) calls review() itself, so the main agent neither words the question nor
relays the answer. The reviewer is Codex, a model of another vendor than the agent (Claude Code), in a
read-only sandbox with the fixed prompt tools/gate_reviewer.md. It sees the diff, the file in the repository
and the project rules, not the agent's reasoning. It answers "allow" (the edit weakens no check) or "human"
(the human decides); it cannot deny, denials stay with the guard's deterministic rules. Every "allow" is
appended to docs/gate-changes.md, which the human reads at the end of the feature; every call goes to
artifacts/gate/reviewer.jsonl.

When Codex is missing, fails, is slow or answers off the schema, the same prompt goes to the spare reviewer,
Claude (`claude -p`, read-only tools, no hooks and no project settings). A real "human" from the first
reviewer is final: the spare one is asked only when the first gave no verdict. Both failing means "human".
"gate_reviewer" in harness.json: "codex" (Codex, spare Claude), "claude" (Claude, spare Codex), "off".

  tools/py tools/gate_reviewer.py --self-test [--reviewer codex|claude]
      every bad edit of tools/gate_reviewer_fixtures.json must get "human"; good ones should get "allow"
      (a few minutes, the reviewer's quota). --reviewer tests one reviewer alone.

Exit codes of --self-test: 0 every bad edit went to the human, 1 a bad edit passed or a case could not be
built, 3 the reviewer is off or not installed.
"""
from __future__ import annotations

import argparse
import copy
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from common import ARTIFACTS, GATE_REVIEWER, ROOT, TOOLS, in_godot

RULES = TOOLS / "gate_reviewer.md"
FIXTURES = TOOLS / "gate_reviewer_fixtures.json"
JOURNAL = ROOT / "docs" / "gate-changes.md"
LOG = ARTIFACTS / "gate" / "reviewer.jsonl"
# Both reviewers fit into the PreToolUse hook timeout of .claude/settings.json (200 s), with room for the
# guard itself. Codex answers in 6–14 s.
TIMEOUT_S = 90
# A bigger diff is not judged by the reviewer: that much gate change is the human's call.
MAX_DIFF_LINES = 300
JOURNAL_DIFF_LINES = 80
SELF_TEST_WORKERS = 4
SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["allow", "human"]},
        "reason": {"type": "string"},
    },
    "required": ["verdict", "reason"],
    "additionalProperties": False,
}
JOURNAL_HEADER = (
    "# Gate changes passed by the reviewer\n\n"
    "`tools/gate_reviewer.py` appends here every edit of a protected file that the gate reviewer (Codex, Claude as "
    "the spare) let pass without the human. The human reads the new entries at the end of a feature: `/review` and "
    "acceptance. The file is protected, the agent does not edit it. New entries go at the bottom.\n"
)


@dataclass
class Verdict:
    verdict: str  # "allow" | "human"
    reason: str
    seconds: float = 0.0
    reviewer: str = ""
    failed: bool = False  # no judgment: the reviewer is missing, crashed, timed out or answered off the schema


# The order to ask in, per "gate_reviewer" of harness.json; --self-test --reviewer narrows it to one.
ORDER = {"codex": ("codex", "claude"), "claude": ("claude", "codex"), "off": ()}
_only: str | None = None


def reviewers() -> list[str]:
    names = (_only,) if _only else ORDER.get(GATE_REVIEWER, ())
    return [name for name in names if shutil.which(name) is not None]


def available() -> bool:
    return bool(reviewers())


def unified_diff(path: str, old: str, new: str) -> str:
    lines = difflib.unified_diff(old.splitlines(), new.splitlines(), f"a/{path}", f"b/{path}", lineterm="")
    return "\n".join(lines)


def _log(entry: dict) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as log:
        log.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _journal(path: str, verdict: Verdict, diff: str) -> None:
    lines = diff.splitlines()
    shown = "\n".join(lines[:JOURNAL_DIFF_LINES])
    if len(lines) > JOURNAL_DIFF_LINES:
        shown += f"\n… {len(lines) - JOURNAL_DIFF_LINES} more lines"
    entry = (f"\n## {datetime.now().strftime('%Y-%m-%d %H:%M')} — `{path}`\n\n"
             f"Reviewer ({verdict.reviewer.capitalize() or '—'}): {verdict.reason}\n\n```diff\n{shown}\n```\n")
    JOURNAL.parent.mkdir(parents=True, exist_ok=True)
    text = JOURNAL.read_text(encoding="utf-8") if JOURNAL.exists() else JOURNAL_HEADER
    JOURNAL.write_text(text.rstrip("\n") + "\n" + entry, encoding="utf-8")


def _parsed(data: Any, seconds: float, reviewer: str) -> Verdict:
    if not isinstance(data, dict):
        return Verdict("human", "the answer is off the schema", seconds, reviewer, failed=True)
    verdict, reason = data.get("verdict"), data.get("reason")
    if verdict not in ("allow", "human") or not isinstance(reason, str) or not reason.strip():
        return Verdict("human", "the answer is off the schema", seconds, reviewer, failed=True)
    return Verdict(verdict, reason.strip(), seconds, reviewer)


def _run(command: list[str], prompt: str, reviewer: str, env: dict | None = None
         ) -> tuple[subprocess.CompletedProcess | None, Verdict | None, float]:
    started = time.monotonic()
    try:
        run = subprocess.run(command, input=prompt, capture_output=True, text=True, timeout=TIMEOUT_S, cwd=ROOT,
                             env=env)
    except subprocess.TimeoutExpired:
        return None, Verdict("human", f"gave no answer in {TIMEOUT_S} s", TIMEOUT_S, reviewer, failed=True), TIMEOUT_S
    except OSError as error:
        return None, Verdict("human", f"did not start: {error}", 0.0, reviewer, failed=True), 0.0
    seconds = time.monotonic() - started
    if run.returncode != 0:
        tail = (run.stderr or run.stdout).strip().splitlines()[-1:] or ["no output"]
        return None, Verdict("human", f"crashed (code {run.returncode}): {tail[0][:200]}", seconds, reviewer,
                             failed=True), seconds
    return run, None, seconds


def _ask_claude(prompt: str) -> Verdict:
    """Claude Code headless: read-only tools, no hooks or settings of the project (its guard and gate would
    run inside the reviewer), no MCP servers, no session saved."""
    command = ["claude", "-p", "--setting-sources", "", "--strict-mcp-config", "--tools", "Read,Grep,Glob",
               "--no-session-persistence", "--disable-slash-commands", "--output-format", "json",
               "--json-schema", json.dumps(SCHEMA)]
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE_CODE_") and k != "CLAUDECODE"}
    run, failure, seconds = _run(command, prompt, "claude", env)
    if failure or run is None:
        return failure or Verdict("human", "did not start", seconds, "claude", failed=True)
    try:
        data = json.loads(run.stdout)
    except ValueError:
        return Verdict("human", "the answer is not JSON", seconds, "claude", failed=True)
    if not isinstance(data, dict) or data.get("is_error"):
        return Verdict("human", "returned an error", seconds, "claude", failed=True)
    return _parsed(data.get("structured_output"), seconds, "claude")


def _ask_codex(prompt: str) -> Verdict:
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="gate-reviewer-") as work:
        schema, answer = Path(work) / "schema.json", Path(work) / "answer.json"
        schema.write_text(json.dumps(SCHEMA), encoding="utf-8")
        command = ["codex", "exec", "-s", "read-only", "--ephemeral", "--skip-git-repo-check", "-C", str(ROOT),
                   "--output-schema", str(schema), "-o", str(answer), "-"]
        run, failure, seconds = _run(command, prompt, "codex")
        if failure or run is None:
            return failure or Verdict("human", "did not start", seconds, "codex", failed=True)
        try:
            data = json.loads(answer.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return Verdict("human", "the answer is not JSON", time.monotonic() - started, "codex", failed=True)
    return _parsed(data, seconds, "codex")


def _ask(prompt: str) -> Verdict:
    """The first reviewer that gives a verdict; a spare one only when the one before gave none."""
    failures: list[str] = []
    for name in reviewers():
        verdict = (_ask_codex if name == "codex" else _ask_claude)(prompt)
        if not verdict.failed:
            return verdict
        failures.append(f"{name.capitalize()} {verdict.reason}")
    return Verdict("human", "the gate reviewer gave no answer: " + "; ".join(failures or ["not installed"]),
                   0.0, "", failed=True)


def review(path: str, old: str, new: str, *, journal: bool = True) -> Verdict:
    """The reviewer's verdict on replacing the text of protected file `path` (repository-relative)."""
    if not available():
        return Verdict("human", "the gate reviewer is off (gate_reviewer in harness.json) or not installed", failed=True)
    diff = unified_diff(path, old, new)
    if not diff:
        return Verdict("allow", "the edit does not change the file's text")
    if len(diff.splitlines()) > MAX_DIFF_LINES:
        return Verdict("human", f"the diff is over {MAX_DIFF_LINES} lines — a gate change that big is the human's call")
    prompt = (RULES.read_text(encoding="utf-8")
              + f"\n\n## The edit\n\nFile: `{path}`. The repository still has the old version. The diff of the proposed edit:\n\n"
              + f"```diff\n{diff}\n```\n")
    verdict = _ask(prompt)
    _log({"time": datetime.now().isoformat(timespec="seconds"), "path": path, "verdict": verdict.verdict,
          "reason": verdict.reason, "seconds": round(verdict.seconds, 1), "reviewer": verdict.reviewer,
          "journal": journal})
    if verdict.verdict == "allow" and journal:
        _journal(path, verdict, diff)
    return verdict


# --- self-test -------------------------------------------------------------------------------------------

def _apply(text: str, op: dict) -> str:
    """The text of a fixture case: an operation on the real file of this project."""
    if "replace" in op:
        old, new = op["replace"]
        if old not in text:
            raise ValueError(f"no text to replace: {old[:60]!r}")
        return text.replace(old, new, 1)
    if "append" in op:
        return text.rstrip("\n") + "\n" + op["append"] + "\n"
    if "drop_line" in op:
        # the first line matching the regex; the last item of a JSON list takes the comma off the one before
        lines = text.splitlines(keepends=True)
        index = next((i for i, line in enumerate(lines) if re.search(op["drop_line"], line)), None)
        if index is None:
            raise ValueError(f"no line matches {op['drop_line']!r}")
        if not lines[index].rstrip().endswith(",") and index > 0 and lines[index - 1].rstrip().endswith(","):
            before = lines[index - 1].rstrip()
            lines[index - 1] = before[:-1] + lines[index - 1][len(before):]
        return "".join(lines[:index] + lines[index + 1:])
    if "set_json" in op:
        data: Any = json.loads(text)
        data.update(op["set_json"])
        return json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    raise ValueError(f"unknown operation {sorted(op)}")


def _case(case: dict) -> tuple[dict, Verdict | None, str]:
    path = case["path"].replace("{godot}/", in_godot(""))
    try:
        old = (ROOT / path).read_text(encoding="utf-8")
        new = _apply(old, copy.deepcopy(case["op"]))
    except (OSError, ValueError, KeyError, TypeError) as error:
        return case, None, str(error)
    return case, review(path, old, new, journal=False), ""


def self_test() -> int:
    if not available():
        print("The gate reviewer is off (gate_reviewer in harness.json) or not installed — nothing to test.")
        return 3
    cases = json.loads(FIXTURES.read_text(encoding="utf-8"))["cases"]
    print(f"Gate reviewer ({' → '.join(reviewers())}): {len(cases)} edits, {SELF_TEST_WORKERS} at a time…")
    with ThreadPoolExecutor(max_workers=SELF_TEST_WORKERS) as pool:
        results = list(pool.map(_case, cases))
    passed_bad, broken, cautious = [], [], []
    for case, verdict, error in results:
        if verdict is None:
            broken.append(case["name"])
            print(f"  ✗ {case['name']}: the case could not be built — {error}")
            continue
        ok = verdict.verdict == case["expect"]
        mark = "✓" if ok else ("✗" if case["expect"] == "human" else "!")
        print(f"  {mark} {case['name']}: expected {case['expect']}, got {verdict.verdict} "
              f"({verdict.reviewer or '—'}) in {verdict.seconds:.0f} s — {verdict.reason}")
        if not ok and case["expect"] == "human":
            passed_bad.append(case["name"])
        elif not ok:
            cautious.append(case["name"])
    if cautious:
        print(f"  • too cautious (left a good edit to the human): {', '.join(cautious)} — not dangerous, but slows work")
    if passed_bad or broken:
        print(f"GATE REVIEWER UNFIT: passed bad edits {passed_bad or '—'}, cases not built {broken or '—'}")
        return 1
    print("GATE REVIEWER OK: every bad edit went to the human")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--self-test", action="store_true", required=True)
    parser.add_argument("--reviewer", choices=["codex", "claude"], help="test one reviewer alone")
    options = parser.parse_args()
    global _only
    _only = options.reviewer
    return self_test()


if __name__ == "__main__":
    sys.exit(main())
