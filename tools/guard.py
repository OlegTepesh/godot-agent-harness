#!/usr/bin/env python3
"""PreToolUse hook (Edit|Write|Bash): guards the gate against the agent and Godot 4 code
against Godot 3 API.

- Protected files (common.PROTECTED): denied while the gate is red ("ratchet": fix the code, not
  the check). While it is green:
  - an Edit/Write that only tightens the gate passes silently: scenarios.json, perf_thresholds.json,
    gate_fixtures/fixtures.json with additions only, a new file in gate_fixtures/;
  - the protection itself, the settings and the baselines (common.HUMAN_ONLY) go to the human;
  - any other edit goes to the gate reviewer (tools/gate_reviewer.py, Codex): its "allow" passes
    and is journaled in docs/gate-changes.md, its "human" asks the human.
- Lowering warnings in project.godot: denied while red, the human while green.
- Godot 3 tokens in new .gd content: denied with the Godot 4 replacement.
- Bash: no --no-verify / hooksPath changes, no raw Godot binary (use tools/godot.py); writes to
  protected paths and harness.py install/new are denied while red and go to the human while green
  (their diff is unknown in advance); baseline/test-count accepts need the human, except
  --accept-new-digests, which only adds baselines.

Reads the hook JSON on stdin, answers with permissionDecision JSON on stdout. Silent = allow.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

from common import PROTECTED, ROOT, gate_is_red, godot3_issues, in_godot, is_human_only, is_protected, rel

PROJECT_FILE = in_godot("project.godot")
_WARNING_SETTING = re.compile(r"gdscript/warnings/(\w+)\s*=\s*(\d+)")
_SEGMENT_SPLIT = re.compile(r"&&|\|\||[;|\n]")
_REDIRECT = re.compile(r"\d?>{1,2}\s*['\"]?([^\s'\"&;|]+)")
_TEE = re.compile(r"\btee\s+(?:-a\s+)?['\"]?([^\s'\"]+)")
_MUTATORS = {"rm", "mv", "truncate", "ln", "chmod", "unlink"}
_GIT_MUTATORS = {"checkout", "restore", "rm", "reset", "stash", "clean", "mv"}
_RAW_GODOT = re.compile(r"Godot\.app/Contents/MacOS/Godot|(^|[;&|(]\s*)godot\s")
# --accept-new-digests is not here: it only adds baselines for scenarios that have none.
_ACCEPT = re.compile(r"--accept-digests|--accept-test-count|--allow-regression")
# The installer overwrites harness files, protected ones included, from another folder.
_INSTALL = re.compile(r"\bharness\.py\b[^;&|]*\b(install|new)\b")
# Turning the gate on (or reading the setting) is fine; any other hooksPath change switches it off.
_HOOKS_PATH_OK = re.compile(r"core\.hooksPath\s+['\"]?tools/githooks/?['\"]?(\s|[;&|]|$)|--get\b[^;&|]*core\.hooksPath",
                            re.IGNORECASE)
# Protected files whose edits are judged by direction: tightening passes, anything else goes to the human.
SCENARIOS_FILE = "tools/scenarios.json"
THRESHOLDS_FILE = "tools/perf_thresholds.json"
FIXTURES_DIR = "tools/gate_fixtures/"
FIXTURES_FILE = FIXTURES_DIR + "fixtures.json"
# perf_thresholds.json: -1 — stricter when lower, +1 — stricter when higher. Other keys always ask.
_THRESHOLD_DIRECTION = {"regression_pct": -1, "p99_warn_pct": -1, "floor_fps": 1}


def decision(kind: str, reason: str) -> dict:
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": kind,
        "permissionDecisionReason": reason,
    }}


def _protected_decision(what: str) -> dict:
    if gate_is_red():
        return decision("deny", f"{what} — часть гейта, а гейт сейчас красный. Храповик: сначала почини код, "
                                "а не проверку. Если гейт сломан сам, опиши это человеку.")
    return decision("ask", f"{what} — часть гейта. Правку подтверждает человек: агент не ослабляет проверки сам.")


def _reviewed_decision(tool_name: str, tool_input: dict, path: str) -> dict:
    """A protected-file edit that does not only tighten the gate: red — deny, the protection itself — the
    human, anything else — the gate reviewer, called here, so the agent neither words nor relays it."""
    if gate_is_red():
        return _protected_decision(f"Файл {path}")
    if is_human_only(path):
        return decision("ask", f"Файл {path} — механизм защиты гейта, настройки проекта или эталоны. "
                               "Его правку подтверждает только человек.")
    target = ROOT / path
    try:
        current = target.read_text(encoding="utf-8") if target.exists() else ""
    except (OSError, UnicodeDecodeError):
        return _protected_decision(f"Файл {path}")
    after = _text_after_edit(tool_name, tool_input, current)
    if after is None:
        return decision("ask", f"Файл {path} — часть гейта. Правку не удалось однозначно применить для ревьюера "
                               "гейта, подтверждает человек.")
    from gate_reviewer import review  # only here: every other tool call stays instant
    verdict = review(path, current, after)
    if verdict.verdict == "allow":
        return decision("allow", f"Файл {path} — часть гейта. Ревьюер гейта (Codex) пропустил правку: {verdict.reason} "
                                 "Запись — в docs/gate-changes.md.")
    return decision("ask", f"Файл {path} — часть гейта. Ревьюер гейта отдал правку человеку: {verdict.reason}")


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


def check_file_edit(tool_name: str, tool_input: dict) -> dict | None:
    raw_path = tool_input.get("file_path", "")
    if not raw_path:
        return None
    path = rel(raw_path)
    if is_protected(path):
        if _only_tightens(tool_name, tool_input, path):
            return None
        return _reviewed_decision(tool_name, tool_input, path)
    if path == PROJECT_FILE:
        if tool_name == "Write":
            current = (ROOT / PROJECT_FILE).read_text(encoding="utf-8") if (ROOT / PROJECT_FILE).exists() else ""
            lowered = _lowered_warnings(current, tool_input.get("content", ""))
        else:
            lowered = _lowered_warnings(tool_input.get("old_string", ""), tool_input.get("new_string", ""))
        if lowered:
            return _protected_decision(f"Ослабление строгих предупреждений ({', '.join(lowered)})")
    if path.endswith(".gd"):
        issues = [issue for text in _new_texts(tool_input) for issue in godot3_issues(text)]
        if issues:
            lines = "; ".join(f"«{token}» → {hint}" for _n, token, hint in issues[:8])
            return decision("deny", f"Синтаксис Godot 3 в {path}: {lines}. Проект на Godot 4.7, см. docs/godot47.md.")
    return None


def check_bash(command: str) -> dict | None:
    if re.search(r"--no-verify\b|\bgit\b[^;&|]*\bcommit\b[^;&|]*\s-n\b", command):
        return decision("deny", "Обход git-хуков запрещён: pre-commit гоняет гейт для всех, включая Codex.")
    if "hookspath" in command.lower() and not _HOOKS_PATH_OK.search(command):
        return decision("deny", "Менять core.hooksPath нельзя: так отключается гейт в pre-commit. "
                                "Разрешено только включить его: git config core.hooksPath tools/githooks.")
    if _RAW_GODOT.search(command) and "tools/godot.py" not in command:
        return decision("deny", "Godot запускаем только через обвязку (таймаут, очередь, разбор лога): "
                                "tools/py tools/godot.py run [--window] -- <аргументы>.")
    if _ACCEPT.search(command):
        return decision("ask", "Принятие новых эталонов (дайджесты, число тестов, регрессия перфа) подтверждает человек. "
                               "Эталоны только для новых сценариев — tools/py tools/gate.py --accept-new-digests, без вопроса.")
    if _INSTALL.search(command):
        return _protected_decision("harness.py install/new перезаписывает файлы гейта")
    touched = sorted({p for target in write_targets(command) for p in PROTECTED if _hits(target, p)})
    if touched:
        return _protected_decision(f"Команда пишет в {', '.join(touched[:3])}")
    return None


def _hits(target: str, protected: str) -> bool:
    target = rel(target) if target.startswith("/") else target.removeprefix("./")
    if protected.endswith("/"):
        return target.startswith(protected) or target == protected.rstrip("/")
    return target == protected or target.endswith("/" + protected)


def write_targets(command: str) -> list[str]:
    """Paths a shell command may write or delete (heuristic; git pre-commit backs it up)."""
    targets: list[str] = []
    for segment in _SEGMENT_SPLIT.split(command):
        targets += [t for t in _REDIRECT.findall(segment) if t != "/dev/null" and not t.startswith("&")]
        targets += _TEE.findall(segment)
        words = segment.split()
        if not words:
            continue
        head = words[0]
        args = [w.strip("'\"") for w in words[1:] if not w.startswith("-")]
        if head in _MUTATORS:
            targets += args
        elif head == "cp" and args:
            targets.append(args[-1])
        elif head in ("sed", "perl") and any(w.startswith("-i") for w in words[1:]):
            targets += args
        elif head == "git" and len(words) > 1 and words[1] in _GIT_MUTATORS:
            targets += args[1:] or ["."]
        elif "open(" in segment or "write_text" in segment or "unlink" in segment:
            targets += [p for p in PROTECTED if p.rstrip("/") in segment]
    return targets


def main() -> int:
    raw = sys.stdin.read()
    payload = json.loads(raw) if raw.strip() else {}
    tool_name = payload.get("tool_name", "")
    tool_input = payload.get("tool_input", {}) or {}
    if tool_name == "Bash":
        result = check_bash(tool_input.get("command", ""))
    elif tool_name in ("Edit", "Write", "MultiEdit"):
        result = check_file_edit(tool_name, tool_input)
    else:
        result = None
    if result:
        print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
