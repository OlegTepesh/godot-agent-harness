#!/usr/bin/env python3
"""PreToolUse hook (Edit|Write|Bash): guards the gate against the agent and Godot 4 code
against Godot 3 API.

- Protected files (common.PROTECTED): denied while the gate is red ("ratchet": fix the code, not
  the check). While it is green:
  - an Edit/Write that only tightens the gate passes silently: scenarios.json, perf_thresholds.json,
    gate_fixtures/fixtures.json with additions only, a new file in gate_fixtures/;
  - the protection itself, the settings and the baselines (common.HUMAN_ONLY) are the human's decision;
  - any other edit goes to the gate reviewer (tools/gate_reviewer.py, Codex with Claude as the spare): its
    "allow" passes and is journaled in docs/gate-changes.md, its "human" is the human's decision.
- Lowering warnings in project.godot: denied while red, the human's decision while green.
- Godot 3 tokens in new .gd content: denied with the Godot 4 replacement.
- Bash: no --no-verify / hooksPath changes, no raw Godot binary (use tools/godot.py). A content write to a
  protected file is denied with "make the same edit with Edit/Write" (then its diff is judged); removing or
  restoring one, harness.py install of this repository and baseline/test-count accepts (except
  --accept-new-digests, which only adds baselines) are the human's decision. Paths are resolved against the
  command's working directory and its `cd`s: another repository's tools/gate.py is not this gate.
- Paths resolve through symlinks (Edit/Write and Bash alike), and a Bash command on a directory touches every
  protected file inside it (mv tools x, rm -rf .claude, git checkout .). project.godot through Bash is judged like
  a protected file: its diff is not visible there. The gate's own state (artifacts/gate/) is written by the gate
  and the hooks only.

The human's decision does not stop the work (harness.json "human_decisions": "defer", the default): the
action is denied and queued (tools/approvals.py), the agent goes on, and the human answers at the end of the
turn ("approve 2"); the repeated action then finds the human's one-time token and passes. With "ask" the
human gets the usual modal question instead.

The prototype mode (harness.json "mode": "prototype") keeps all of the above for the core of the protection
(common.CORE) only. An edit of any other protected file passes without the reviewer, whatever the colour of the
gate, and its whole diff is journaled in docs/gate-changes.md; deleting one through Bash (rm, git rm) passes and
is journaled; accepting digests, a smaller test count or a perf regression needs no human. Two exceptions stay the
human's: a line added to log_allowlist.txt (no rule tells a narrow line from one that hides a real error), and
moving, restoring or overwriting a gate file through Bash (its new content would reach the journal unseen).

Reads the hook JSON on stdin, answers with permissionDecision JSON on stdout. Silent = allow.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from approvals import HOOK_ONLY, command_key, consume, defer, edit_key
from common import (CONFIG, CORE, GATE_STATE, PROTECTED, PROTOTYPE, ROOT, gate_is_red, godot3_issues, in_godot,
                    is_core, is_human_only, is_protected, journal_gate_change, rel)

PROJECT_FILE = in_godot("project.godot")
HUMAN_DECISIONS: str = CONFIG.get("human_decisions", "defer")
_WARNING_SETTING = re.compile(r"gdscript/warnings/(\w+)\s*=\s*(\d+)")
_SEGMENT_SPLIT = re.compile(r"&&|\|\||[;|\n]")
_REDIRECT = re.compile(r"\d?>{1,2}\s*['\"]?([^\s'\"&;|]+)")
_TEE = re.compile(r"\btee\s+(?:-a\s+)?['\"]?([^\s'\"]+)")
# Shell commands that remove, move or restore a file: their effect is not an edit with a diff.
_MUTATORS = {"rm", "mv", "truncate", "ln", "chmod", "unlink"}
_GIT_MUTATORS = {"checkout", "restore", "rm", "reset", "stash", "clean", "mv"}
# A script in the command writes files (python/perl one-liners and heredocs). Reading — open() without a
# write mode, read_text, json.load — is not a write.
_SCRIPT_WRITE = re.compile(
    r"write_text\(|write_bytes\(|(?<!stdout)(?<!stderr)\.write\(|json\.dump\(|\.unlink\(|\.rename\(|\.rmdir\("
    r"|os\.(?:remove|replace|rename|unlink)\(|shutil\.(?:copy\w*|move|rmtree)\("
    r"|open\([^)]*,\s*(?:mode\s*=\s*)?['\"][rbt]*[wax+]")
_RAW_GODOT = re.compile(r"Godot\.app/Contents/MacOS/Godot|(^|[;&|(]\s*)godot\s")
# Windows only: the Godot executable run as a command (Godot_v4.7.1-stable_win64.exe, C:/Godot/godot.exe).
_RAW_GODOT_EXE = re.compile(r"(?i)(^|[;&|(]\s*)(\S*[/\\])?godot[\w.-]*\.exe\b")
WINDOWS = sys.platform == "win32"
# --accept-new-digests is not here: it only adds baselines for scenarios that have none.
_ACCEPT = re.compile(r"--accept-digests|--accept-test-count|--allow-regression")
_ACCEPT_WHAT = {"--accept-digests": "accept changed digests", "--accept-test-count": "accept a smaller test count",
                "--allow-regression": "accept a perf regression"}
# The installer overwrites harness files, protected ones included, from another folder.
_INSTALL = re.compile(r"\bharness\.py\b[^;&|]*?\b(install|new)\b\s*([^\s;&|]*)")
# Only the UserPromptSubmit hook, fed by the human's messages, may record approvals.
_APPROVALS_HOOK = re.compile(r"approvals\.py\b[^;&|]*--hook|handle_prompt\(")
# Turning the gate on (or reading the setting) is fine; any other hooksPath change switches it off.
_HOOKS_PATH_OK = re.compile(r"core\.hooksPath\s+['\"]?tools/githooks/?['\"]?(\s|[;&|]|$)|--get\b[^;&|]*core\.hooksPath",
                            re.IGNORECASE)
# Protected files whose edits are judged by direction: tightening passes, anything else goes further.
SCENARIOS_FILE = "tools/scenarios.json"
THRESHOLDS_FILE = "tools/perf_thresholds.json"
FIXTURES_DIR = "tools/gate_fixtures/"
FIXTURES_FILE = FIXTURES_DIR + "fixtures.json"
# perf_thresholds.json: -1 — stricter when lower, +1 — stricter when higher. Other keys always ask.
_THRESHOLD_DIRECTION = {"regression_pct": -1, "p99_warn_pct": -1, "floor_fps": 1}
ALLOWLIST_FILE = "tools/log_allowlist.txt"
# Bash commands that only delete: in the prototype mode deleting a gate file outside the core passes (journaled).
_DELETERS = {"rm", "unlink"}
DELETED_CONTENT_LINES = 200


def decision(kind: str, reason: str) -> dict:
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": kind,
        "permissionDecisionReason": reason,
    }}


def _red(what: str) -> dict:
    return decision("deny", f"{what} — part of the gate, and the gate is red now. Ratchet: fix the code first, "
                            "not the check. If the gate itself is broken, describe it to the human.")


def _approved(summary: str, *keys: str) -> dict | None:
    numbers = consume(*keys)
    if numbers is None:
        return None
    named = ", ".join(f"#{n}" for n in numbers if n) or "ahead of time"
    return decision("allow", f"{summary} — approved by the human ({named}).")


def _human(key: str | list[str], summary: str, reason: str, detail: str = "") -> dict:
    """The human's decision: a token of theirs lets the action through once; otherwise it is queued and
    denied, so the work goes on ("defer"), or the human is asked right away ("ask")."""
    keys = [key] if isinstance(key, str) else key
    approved = _approved(summary, *keys)
    if approved:
        return approved
    if HUMAN_DECISIONS == "ask":
        return decision("ask", reason)
    number = defer(keys[0] if len(keys) == 1 else "+".join(keys), summary, reason, detail)
    return decision("deny", f"{reason} The decision waits for the human: #{number} (artifacts/gate/pending.md). Do not "
                            "wait for it and do not work around it: do the rest of the work, and list the waiting decisions "
                            f"in the report at the end of the turn. When the human answers \"approve {number}\", repeat this "
                            "same action — the hook lets it through.")


def _reviewed_decision(tool_name: str, tool_input: dict, path: str) -> dict:
    """A protected-file edit that does not only tighten the gate: red — deny, the protection itself — the
    human, anything else — the gate reviewer, called here, so the agent neither words nor relays it. In the
    prototype mode that holds for the core only; the rest passes and is journaled."""
    if PROTOTYPE and not is_core(path):
        return _prototype_decision(tool_name, tool_input, path)
    if gate_is_red():
        return _red(f"File {path}")
    target = ROOT / path
    try:
        current = target.read_text(encoding="utf-8") if target.exists() else ""
    except (OSError, UnicodeDecodeError):
        return _red(f"File {path}")
    after = _text_after_edit(tool_name, tool_input, current)
    if after is None:
        return decision("deny", f"File {path} is part of the gate. The edit does not apply unambiguously (old_string "
                                "not found or found more than once): read the file again and repeat the edit.")
    from gate_reviewer import review, unified_diff  # only here: every other tool call stays instant
    key, summary, diff = edit_key(path, after), f"edit of {path}", unified_diff(path, current, after)
    if PROTOTYPE:  # only the core gets here
        return _human(key, summary, f"File {path} is the core of the gate's protection: in the prototype mode, too, "
                                    "only the human decides on its edit.", diff)
    if is_human_only(path):
        return _human(key, summary, f"File {path} is the gate's protection, the project settings or the baselines: "
                                    "only the human decides on its edit.", diff)
    approved = _approved(summary, key)
    if approved:
        return approved
    verdict = review(path, current, after)
    if verdict.verdict == "allow":
        who = verdict.reviewer.capitalize() or "reviewer"
        return decision("allow", f"File {path} is part of the gate. The gate reviewer ({who}) let the edit pass: "
                                 f"{verdict.reason} Journaled in docs/gate-changes.md.")
    return _human(key, summary, f"File {path} is part of the gate. The gate reviewer left the edit to the human: "
                                f"{verdict.reason}", diff)


def _prototype_decision(tool_name: str, tool_input: dict, path: str) -> dict:
    """The prototype mode, a protected file outside the core: the edit passes without the reviewer whatever the
    colour of the gate, and its diff is journaled. An allowlist line that would hide a real error stays the human's."""
    target = ROOT / path
    try:
        current = target.read_text(encoding="utf-8") if target.exists() else ""
    except (OSError, UnicodeDecodeError):
        current = ""
    after = _text_after_edit(tool_name, tool_input, current)
    if after is None:
        return decision("deny", f"File {path} is part of the gate. The edit does not apply unambiguously (old_string "
                                "not found or found more than once): read the file again and repeat the edit.")
    from gate_reviewer import unified_diff
    diff = unified_diff(path, current, after)
    added = _allowlist_added(current, after) if path == ALLOWLIST_FILE else []
    if added:
        if gate_is_red():
            return _red(f"A new line of {path}")
        return _human(edit_key(path, after), f"edit of {path}",
                      f"New lines of {path} hide log lines from the gate ({'; '.join(added[:3])}), and no rule tells a "
                      "narrow line from one that hides a real error: even in the prototype mode the human decides. "
                      "Removing lines passes at once.", diff)
    if diff:
        try:
            journal_gate_change(f"`{path}` — prototype: passed without the reviewer", f"```diff\n{diff}\n```")
        except OSError as error:
            return decision("deny", f"File {path} is part of the gate, and its edit cannot be journaled in "
                                    f"docs/gate-changes.md ({error}). An unjournaled gate change does not pass.")
    return decision("allow", f"File {path} is part of the gate. The harness is in the prototype mode: the edit passes "
                             "without the reviewer and is journaled in docs/gate-changes.md.")


def _allowlist_added(current: str, after: str) -> list[str]:
    """The patterns log_allowlist.txt gains, parsed as tools/godot.py parses them (the text before "  #")."""
    def patterns(text: str) -> set[str]:
        bodies = (line.split("  #", 1)[0].strip() for line in text.splitlines())
        return {body for body in bodies if body and not body.startswith("#")}
    return sorted(patterns(after) - patterns(current))


def _lowered_warnings(old_text: str, new_text: str) -> list[str]:
    old = {k: int(v) for k, v in _WARNING_SETTING.findall(old_text)}
    new = {k: int(v) for k, v in _WARNING_SETTING.findall(new_text)}
    return [k for k, v in old.items() if new.get(k, -1) < v]


def _text_after_edit(tool_name: str, tool_input: dict, current: str) -> str | None:
    """Whole file after an Edit/MultiEdit/Write, or None when the edit cannot be applied unambiguously."""
    if tool_name == "Write":
        content = tool_input.get("content")
        return content if isinstance(content, str) else None
    text = current
    edits = tool_input.get("edits") if tool_name == "MultiEdit" else [tool_input]
    for edit in edits or [None]:
        if not isinstance(edit, dict):
            return None
        old, new = edit.get("old_string"), edit.get("new_string")
        if not isinstance(old, str) or not isinstance(new, str) or not old or old not in text:
            return None
        if edit.get("replace_all"):
            text = text.replace(old, new)
        elif text.count(old) == 1:
            text = text.replace(old, new, 1)
        else:
            return None
    return text


def _extends(new: Any, old: dict) -> bool:
    """A scenarios.json entry that keeps the old one and may add seeds or switch the digest on."""
    if not isinstance(new, dict):
        return False
    same = all(new.get(key) == old.get(key) for key in (new.keys() | old.keys()) - {"seeds", "digest"})
    return (same and set(new.get("seeds", [])) >= set(old.get("seeds", []))
            and bool(new.get("digest")) >= bool(old.get("digest")))


def _scenarios_tightened(old: dict, new: dict) -> bool:
    """Only additions: new scenarios, new seeds, digest switched on. Every old entry survives."""
    groups = ("headless", "window")
    if {k: v for k, v in old.items() if k not in groups} != {k: v for k, v in new.items() if k not in groups}:
        return False
    return all(any(_extends(entry, old_entry) for entry in new.get(group, []))
               for group in groups for old_entry in old.get(group, []))


def _thresholds_tightened(old: dict, new: dict) -> bool:
    for key in old.keys() | new.keys():
        before, after = old.get(key), new.get(key)
        if before == after:
            continue
        direction = _THRESHOLD_DIRECTION.get(key)
        numbers = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (before, after))
        if direction is None or not numbers or (after - before) * direction < 0:
            return False
    return True


def _fixtures_tightened(old: dict, new: dict) -> bool:
    """fixtures.json: only additions. Every old fixture and failing scenario survives unchanged."""
    lists = ("fixtures", "failing_scenarios")
    if {k: v for k, v in old.items() if k not in lists} != {k: v for k, v in new.items() if k not in lists}:
        return False
    return all(isinstance(new.get(key, []), list) and all(item in new.get(key, []) for item in old.get(key, []))
               for key in lists)


def _only_tightens(tool_name: str, tool_input: dict, path: str) -> bool:
    """True when the edit makes the gate only stricter: scenarios.json, perf_thresholds.json and
    fixtures.json judged by direction, a new file in gate_fixtures/ (one more broken example)."""
    if tool_name == "Write" and path.startswith(FIXTURES_DIR) and path != FIXTURES_FILE and not (ROOT / path).exists():
        return True
    judge = {SCENARIOS_FILE: _scenarios_tightened, THRESHOLDS_FILE: _thresholds_tightened,
             FIXTURES_FILE: _fixtures_tightened}.get(path)
    if judge is None:
        return False
    try:
        current = (ROOT / path).read_text(encoding="utf-8")
        after = _text_after_edit(tool_name, tool_input, current)
        if after is None:
            return False
        old, new = json.loads(current), json.loads(after)
        return isinstance(old, dict) and isinstance(new, dict) and judge(old, new)
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def _new_texts(tool_input: dict) -> list[str]:
    texts = [tool_input.get("content"), tool_input.get("new_string")]
    texts += [e.get("new_string") for e in tool_input.get("edits", []) if isinstance(e, dict)]
    return [t for t in texts if isinstance(t, str)]


def _guarded(path: str) -> bool:
    """A file the hook judges: protected in both modes, the core in prototype, project.godot, the gate's state."""
    return (is_protected(path) or (PROTOTYPE and is_core(path)) or path == PROJECT_FILE
            or path.startswith(GATE_STATE))


def _effective_path(raw_path: str) -> str:
    """The repository path an Edit/Write lands on: through a symlink it is the target. When either the name or the
    target is guarded, the guarded one is judged."""
    named, real = rel(raw_path), rel(os.path.realpath(raw_path))
    return real if _guarded(real) or not _guarded(named) else named


def check_file_edit(tool_name: str, tool_input: dict) -> dict | None:
    raw_path = tool_input.get("file_path", "")
    if not raw_path:
        return None
    path = _effective_path(raw_path)
    if path in HOOK_ONLY:
        return decision("deny", f"Only the hooks write {path}: the queue — guard.py, approvals — the hook of the "
                                "human's messages. The human takes a waiting decision with words in the chat.")
    if path.startswith(GATE_STATE):
        return decision("deny", f"{path} is the gate's own state (the verdict, the caches, the history): only the gate "
                                "writes it. Run the gate instead: tools/py tools/gate.py --fast.")
    if is_protected(path) or (PROTOTYPE and is_core(path)):
        if _only_tightens(tool_name, tool_input, path):
            return None
        return _reviewed_decision(tool_name, tool_input, path)
    if path == PROJECT_FILE:
        current = (ROOT / PROJECT_FILE).read_text(encoding="utf-8") if (ROOT / PROJECT_FILE).exists() else ""
        after = _text_after_edit(tool_name, tool_input, current)
        lowered = _lowered_warnings(current, after) if after is not None else []
        if lowered:
            what = f"Lowering strict warnings ({', '.join(lowered)})"
            if gate_is_red():
                return _red(what)
            from gate_reviewer import unified_diff
            return _human(edit_key(PROJECT_FILE, after), f"{what} in {PROJECT_FILE}",
                          f"{what} is a gate change, the human decides.", unified_diff(PROJECT_FILE, current, after))
    if path.endswith(".gd"):
        issues = [issue for text in _new_texts(tool_input) for issue in godot3_issues(text)]
        if issues:
            lines = "; ".join(f"«{token}» → {hint}" for _n, token, hint in issues[:8])
            return decision("deny", f"Godot 3 syntax in {path}: {lines}. The project is on Godot 4.7, see docs/godot47.md.")
    return None


def check_bash(command: str, cwd: str | None = None) -> dict | None:
    start = Path(os.path.realpath(cwd)) if cwd else ROOT
    if _skips_git_hooks(command):
        return decision("deny", "Bypassing git hooks is forbidden: pre-commit runs the gate for everyone, Codex included.")
    if "hookspath" in command.lower() and not _HOOKS_PATH_OK.search(command):
        return decision("deny", "Changing core.hooksPath is forbidden: it switches off the gate in pre-commit. "
                                "Only turning it on is allowed: git config core.hooksPath tools/githooks.")
    raw_godot = _RAW_GODOT.search(command) or (WINDOWS and _RAW_GODOT_EXE.search(command))
    if raw_godot and "tools/godot.py" not in command:
        return decision("deny", "Godot runs only through the harness (timeout, queue, log parsing): "
                                "tools/py tools/godot.py run [--window] -- <arguments>.")
    if _APPROVALS_HOOK.search(command):
        return decision("deny", "Only the hook of the human's messages (UserPromptSubmit) records approvals: the "
                                "human answers \"approve N\" in the chat. The queue can be viewed: tools/py tools/approvals.py.")
    flags = sorted(set(_ACCEPT.findall(command)))
    if flags and not PROTOTYPE:  # in the prototype mode the gate and perf.py accept and journal by themselves
        what = ", ".join(_ACCEPT_WHAT[f] for f in flags)
        return _human([f"accept:{f}" for f in flags], f"{what} ({' '.join(flags)})",
                      "Accepting new baselines (digests, test count, perf regression) is the human's decision on "
                      "balance. Baselines only for new scenarios — tools/py tools/gate.py --accept-new-digests, no "
                      "question asked.", command)
    install = _INSTALL.search(command)
    if install and _install_hits_root(install, start):
        if gate_is_red():
            return _red("harness.py install/new overwrites the gate's files")
        return _human("install", "installing the harness (harness.py install)",
                      "harness.py install overwrites the gate's files from the template, its diff is unknown in advance — "
                      "the human decides.", command)
    writes = write_targets(command, start)
    hooks_only = sorted({target for target, _removes in writes if target in HOOK_ONLY})
    if hooks_only:
        return decision("deny", f"Only the hooks write {', '.join(hooks_only)}. The human takes a waiting decision "
                                "with words in the chat (\"approve N\").")
    if any(target not in (".", "") and _hits(target, GATE_STATE) for target, _removes in writes):
        return decision("deny", f"The command writes to {GATE_STATE} — the gate's own state (the verdict, the caches, "
                                "the history, the queue). Only the gate and the hooks write it.")
    names_here = PROTECTED + (PROJECT_FILE,) + (CORE if PROTOTYPE else ())
    touched = sorted({(p, removes) for target, removes in writes for p in names_here if _hits(target, p)}
                     | {(target, removes) for target, removes in writes if PROTOTYPE and is_core(target)})
    if PROTOTYPE and touched and not any(_core_like(p) for p, _removes in touched):
        return _prototype_bash(command, touched, writes, start)
    if PROTOTYPE:
        touched = [(p, removes) for p, removes in touched if _core_like(p)]
    if not touched:
        return None
    names = ", ".join(sorted({p for p, _removes in touched})[:3])
    if gate_is_red():
        return _red(f"The command writes to {names}")
    if any(removes for _p, removes in touched):
        return _human(command_key(command), f"a command removes, moves or restores {names}",
                      f"The command removes, moves or restores a protected file ({names}) — the human decides.",
                      command)
    if all(p == PROJECT_FILE for p, _removes in touched):
        return decision("deny", f"The command writes to {PROJECT_FILE}, and the diff of a Bash write is not visible in "
                                "advance. Make the same edit with Edit or Write: the hook checks the strict warnings by "
                                "its diff.")
    return decision("deny", f"The command writes to {names}, part of the gate, and the diff of a Bash write is not "
                            "visible in advance. Make the same edit with Edit or Write: the hook judges it by its diff — a "
                            "tightening passes at once, anything else goes to the gate reviewer.")


def _core_like(path: str) -> bool:
    """The core, or project.godot: in the prototype mode Bash on them is judged as in production."""
    return is_core(path) or path == PROJECT_FILE


def _prototype_bash(command: str, touched: list[tuple[str, bool]], writes: list[tuple[str, bool]],
                    cwd: Path) -> dict | None:
    """The prototype mode, a Bash command on protected files outside the core: a pure deletion (rm, unlink, git rm)
    passes and is journaled with a way to get each file back. Anything else — a write, a move, a restore from git —
    would put content into a gate file that no diff shows: it goes through Edit/Write, where the diff is journaled
    (or judged, for the allowlist)."""
    names = ", ".join(sorted({p for p, _removes in touched})[:3])
    if all(removes for _p, removes in touched) and _only_deletes(command, cwd):
        deleted = sorted({target for target, _removes in writes if any(_hits(target, p) for p in PROTECTED)})
        body = f"```sh\n{command}\n```\n\n" + "\n\n".join(_recoverable(target) for target in deleted)
        try:
            journal_gate_change(f"{names} — prototype: deleted through Bash", body)
        except OSError as error:
            return decision("deny", f"Deleting {names} cannot be journaled in docs/gate-changes.md ({error}). An "
                                    "unjournaled gate change does not pass.")
        return None
    return decision("deny", f"The command writes, moves or restores {names}, part of the gate, and the new content is "
                            "not visible in advance. Make the same change with Edit or Write: in the prototype mode it "
                            "passes at once and its diff is journaled. Deleting with rm passes too.")


def _recoverable(target: str) -> str:
    """How to get a deleted gate file back: its git object when HEAD has it, otherwise its content."""
    try:
        found = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--verify", "--quiet", f"HEAD:{target}"],
                               capture_output=True, text=True, timeout=10)
        if found.returncode == 0 and found.stdout.strip():
            return f"`{target}`: git object {found.stdout.strip()} (`git show {found.stdout.strip()}`)."
    except (OSError, subprocess.SubprocessError):
        pass
    path = ROOT / target
    if path.is_dir():
        inside = sorted(p.relative_to(ROOT).as_posix() for p in path.rglob("*") if p.is_file())
        return f"`{target}`: a directory not in git, {len(inside)} files: " + ", ".join(inside[:20])
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return f"`{target}`: not in git and not on disk."
    shown = "\n".join(lines[:DELETED_CONTENT_LINES])
    more = f"\n… {len(lines) - DELETED_CONTENT_LINES} more lines" if len(lines) > DELETED_CONTENT_LINES else ""
    return f"`{target}`: not in git, its content:\n\n```\n{shown}{more}\n```"


def _only_deletes(command: str, cwd: Path) -> bool:
    """Every segment of the command that touches a protected file only deletes it (rm, unlink, git rm)."""
    for segment in _SEGMENT_SPLIT.split(command):
        words = segment.strip().lstrip("(").split()
        if words and words[0] == "cd":
            if len(words) > 1 and words[1] != "-":
                cwd = Path(os.path.realpath(cwd / os.path.expanduser(words[1].strip("'\""))))
            continue
        if not any(_hits(target, p) for target, _removes in write_targets(segment, cwd) for p in PROTECTED):
            continue
        deletes = bool(words) and (words[0] in _DELETERS or (words[0] == "git" and words[1:2] == ["rm"]))
        if not deletes or _REDIRECT.search(segment) or _TEE.search(segment) or _SCRIPT_WRITE.search(segment):
            return False
    return True


def _skips_git_hooks(command: str) -> bool:
    """A git command with --no-verify, or a commit with -n: checked per command, so a heredoc that only
    mentions git, commit and the flag in its text is not a bypass."""
    for segment in _SEGMENT_SPLIT.split(command):
        words = segment.strip().lstrip("(").split()
        while words and re.fullmatch(r"\w+=\S*", words[0]):  # VAR=value git …
            words = words[1:]
        if not words or words[0] != "git":
            continue
        if "--no-verify" in words or ("commit" in words and any(re.fullmatch(r"-[a-zA-Z]*n[a-zA-Z]*", w) for w in words)):
            return True
    return False


def _resolve(token: str, cwd: Path) -> str:
    """Repository-relative path of a shell word (relative to the command's cwd); outside the repository — absolute."""
    path = Path(os.path.expanduser(token.strip("'\"")))
    if not path.is_absolute():
        path = cwd / path
    path = Path(os.path.realpath(path))
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def _install_hits_root(match: re.Match, cwd: Path) -> bool:
    """harness.py install/new <repo>: only this repository's gate is ours to guard."""
    target = match.group(2)
    return not target or target.startswith("-") or _resolve(target, cwd) in (".", "")


def _hits(target: str, protected: str) -> bool:
    """The target is the protected path, lies inside a protected directory, or is a directory that holds it."""
    bare = protected.rstrip("/")
    if target in (".", ""):  # the repository root holds everything (git checkout ., git stash)
        return True
    if protected.endswith("/") and target.startswith(protected):
        return True
    return target == bare or bare.startswith(target.rstrip("/") + "/")


def write_targets(command: str, cwd: Path = ROOT) -> list[tuple[str, bool]]:
    """(path, removes) for every path a shell command may write, remove or restore. Paths are resolved against
    the working directory, following `cd`. Heuristic; git pre-commit backs it up."""
    targets: list[tuple[str, bool]] = []
    script_writes = bool(_SCRIPT_WRITE.search(command))
    watched = tuple(p.rstrip("/") for p in PROTECTED) + HOOK_ONLY + (GATE_STATE.rstrip("/"), PROJECT_FILE)
    for segment in _SEGMENT_SPLIT.split(command):
        words = segment.strip().lstrip("(").split()
        if words and words[0] == "cd":
            if len(words) > 1 and words[1] != "-":
                cwd = Path(os.path.realpath(cwd / os.path.expanduser(words[1].strip("'\""))))
            continue
        found = [(t, False) for t in _REDIRECT.findall(segment) if t != "/dev/null" and not t.startswith("&")]
        found += [(t, False) for t in _TEE.findall(segment)]
        if words:
            head = words[0]
            args = [w.strip("'\"") for w in words[1:] if not w.startswith("-")]
            if head in _MUTATORS:
                found += [(a, True) for a in args]
            elif head == "cp" and args:
                found.append((args[-1], False))
            elif head in ("sed", "perl") and any(w.startswith("-i") for w in words[1:]):
                found += [(a, False) for a in args]
            elif head == "git" and len(words) > 1 and words[1] in _GIT_MUTATORS:
                found += [(a, True) for a in args[1:] or ["."]]
        if script_writes:
            # a script names its files in strings: every watched path the segment mentions, as a whole word — but
            # not the command being run (tools/py -c "…" runs tools/py, it does not write it)
            head_end = len(segment) - len(segment.lstrip()) + (len(words[0]) if words else 0)
            for name in watched:
                found += [(m.group(0), False) for m in re.finditer(r"[\w.~/$-]*" + re.escape(name) + r"[\w./-]*",
                                                                     segment) if m.start() >= head_end]
        targets += [(_resolve(t, cwd), removes) for t, removes in found]
    return targets


def main() -> int:
    raw = sys.stdin.read()
    payload = json.loads(raw) if raw.strip() else {}
    tool_name = payload.get("tool_name", "")
    tool_input = payload.get("tool_input", {}) or {}
    if tool_name == "Bash":
        result = check_bash(tool_input.get("command", ""), payload.get("cwd"))
    elif tool_name in ("Edit", "Write", "MultiEdit"):
        result = check_file_edit(tool_name, tool_input)
    else:
        result = None
    if result:
        print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
