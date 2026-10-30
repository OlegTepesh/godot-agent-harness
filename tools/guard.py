#!/usr/bin/env python3
"""PreToolUse hook (Edit|Write|Bash): guards the gate against the agent and Godot 4 code
against Godot 3 API.

- Protected files (common.PROTECTED, lowering warnings in project.godot): denied while the
  gate is red ("ratchet": fix the code, not the check), confirmed by the human while it is green.
- Godot 3 tokens in new .gd content: denied with the Godot 4 replacement.
- Bash: no --no-verify / hooksPath changes, no raw Godot binary (use tools/godot.py),
  writes to protected paths as above, baseline/test-count accepts need the human.

Reads the hook JSON on stdin, answers with permissionDecision JSON on stdout. Silent = allow.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from common import PROTECTED, ROOT, gate_is_red, godot3_issues, in_godot, is_protected, rel

PROJECT_FILE = in_godot("project.godot")
_WARNING_SETTING = re.compile(r"gdscript/warnings/(\w+)\s*=\s*(\d+)")
_SEGMENT_SPLIT = re.compile(r"&&|\|\||[;|\n]")
_REDIRECT = re.compile(r"\d?>{1,2}\s*['\"]?([^\s'\"&;|]+)")
_TEE = re.compile(r"\btee\s+(?:-a\s+)?['\"]?([^\s'\"]+)")
_MUTATORS = {"rm", "mv", "truncate", "ln", "chmod", "unlink"}
_GIT_MUTATORS = {"checkout", "restore", "rm", "reset", "stash", "clean", "mv"}
_RAW_GODOT = re.compile(r"Godot\.app/Contents/MacOS/Godot|(^|[;&|(]\s*)godot\s")
_ACCEPT = re.compile(r"--accept-digests|--accept-test-count|--allow-regression")
# Turning the gate on (or reading the setting) is fine; any other hooksPath change switches it off.
_HOOKS_PATH_OK = re.compile(r"core\.hooksPath\s+['\"]?tools/githooks/?['\"]?(\s|[;&|]|$)|--get\b[^;&|]*core\.hooksPath",
                            re.IGNORECASE)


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


def _lowered_warnings(old_text: str, new_text: str) -> list[str]:
    old = {k: int(v) for k, v in _WARNING_SETTING.findall(old_text)}
    new = {k: int(v) for k, v in _WARNING_SETTING.findall(new_text)}
    return [k for k, v in old.items() if new.get(k, -1) < v]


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
        return _protected_decision(f"Файл {path}")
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
        return decision("ask", "Принятие новых эталонов (дайджесты, число тестов, регрессия перфа) подтверждает человек.")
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
