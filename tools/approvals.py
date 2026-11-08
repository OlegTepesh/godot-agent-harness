#!/usr/bin/env python3
"""Decisions that belong to the human, taken at the end of the turn instead of in the middle of the work.

guard.py does not stop the agent with a modal question (harness.json "human_decisions": "defer", the default).
It denies the action, queues it here with its diff or command, and the agent goes on with the rest of the
task. The Stop hook shows the human the queue; the human answers in the chat:

  одобряю 1 3              approve queued decisions #1 and #3 (approve 1 3)
  одобряю всё              approve every queued decision (approve all)
  отклоняю 2               drop #2 (reject 2)
  одобряю заранее дайджесты, установку
                           grant ahead of time, once: --accept-digests, --accept-test-count (тесты),
                           --allow-regression (регрессию), harness.py install (установку)

Only the UserPromptSubmit hook (--hook=prompt) reads those words, and only the human's messages reach it.
An approval is a one-time token bound to the exact action: the file and its whole text after the edit, or
the kind of command. The agent repeats the action, guard.py finds the token and lets it through once.
Grants made ahead of time last 24 hours. Edits cannot be granted ahead: their diff is unknown.

  tools/py tools/approvals.py              list the queue (read-only)
  tools/py tools/approvals.py --hook=prompt   the UserPromptSubmit hook (guard.py denies it to the agent)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from datetime import datetime

from common import ARTIFACTS, read_json, rel, write_json

PENDING = ARTIFACTS / "gate" / "pending.json"
PENDING_MD = ARTIFACTS / "gate" / "pending.md"
APPROVALS = ARTIFACTS / "gate" / "approvals.json"
# Files only the hooks write: guard.py denies the agent any write to them.
HOOK_ONLY = (rel(PENDING), rel(PENDING_MD), rel(APPROVALS))
GRANT_TTL_S = 24 * 3600
DETAIL_LINES = 200
# Commands that can be granted ahead of time: the words of the message → the action key guard.py uses.
GRANTS = (
    (re.compile(r"дайджест|digest", re.I), "accept:--accept-digests"),
    (re.compile(r"тест|test", re.I), "accept:--accept-test-count"),
    (re.compile(r"регресс|regression", re.I), "accept:--allow-regression"),
    (re.compile(r"установк|install", re.I), "install"),
)
_COMMAND = re.compile(r"^\s*(одобряю|approve|отклоняю|reject)\b(.*)$", re.I)
_EVERYTHING = re.compile(r"\b(вс[её]|all)\b", re.I)
_AHEAD = re.compile(r"\b(заранее|ahead)\b", re.I)


def edit_key(path: str, text_after: str) -> str:
    """An edit is identified by the file and its whole text after it: a repeated edit gives the same key."""
    return "edit:" + hashlib.sha256(f"{path}\0{text_after}".encode()).hexdigest()[:16]


def command_key(command: str) -> str:
    return "bash:" + hashlib.sha256(" ".join(command.split()).encode()).hexdigest()[:16]


def _pending() -> dict:
    data = read_json(PENDING, {})
    return {"next_id": data.get("next_id", 1), "items": data.get("items", [])}


def pending_items() -> list[dict]:
    return _pending()["items"]


def defer(key: str, summary: str, reason: str, detail: str = "") -> int:
    """Queue a decision for the human; the same action queued again keeps its number."""
    data = _pending()
    for item in data["items"]:
        if item["key"] == key:
            return int(item["id"])
    number = int(data["next_id"])
    lines = detail.splitlines()
    if len(lines) > DETAIL_LINES:
        detail = "\n".join(lines[:DETAIL_LINES]) + f"\n… ещё {len(lines) - DETAIL_LINES} строк"
    data["items"].append({"id": number, "key": key, "summary": summary, "reason": reason, "detail": detail,
                          "time": datetime.now().isoformat(timespec="seconds")})
    data["next_id"] = number + 1
    _save(data)
    return number


def consume(*keys: str) -> list[int] | None:
    """Spend the human's tokens for these actions when every one has a token (none is spent otherwise):
    the numbers of the decisions (0 for a grant made ahead), or None."""
    data = read_json(APPROVALS, {"tokens": []})
    now = time.time()
    tokens = [t for t in data.get("tokens", []) if t.get("expires", now + 1) > now]
    matches = [next((t for t in tokens if t.get("key") == key), None) for key in keys]
    if not keys or any(m is None for m in matches):
        if len(tokens) != len(data.get("tokens", [])):
            write_json(APPROVALS, {"tokens": tokens})
        return None
    for match in matches:
        tokens.remove(match)
    write_json(APPROVALS, {"tokens": tokens})
    queued = _pending()
    done = set(keys) | {"+".join(keys)}
    if any(item["key"] in done for item in queued["items"]):  # the action passed: it no longer waits
        queued["items"] = [item for item in queued["items"] if item["key"] not in done]
        _save(queued)
    return [int(m.get("id", 0)) for m in matches if m is not None]


def _save(data: dict) -> None:
    write_json(PENDING, data)
    parts = ["# Решения, которые ждут человека\n",
             "Ответьте в чате: «одобряю 1 3», «одобряю всё» или «отклоняю 2». Агент повторит одобренное.\n"]
    for item in data["items"]:
        parts.append(f"\n## #{item['id']} — {item['summary']}\n\n{item['time']}. {item['reason']}\n")
        if item.get("detail"):
            fence = "diff" if item["key"].startswith("edit:") else "sh"
            parts.append(f"\n```{fence}\n{item['detail']}\n```\n")
    PENDING_MD.parent.mkdir(parents=True, exist_ok=True)
    PENDING_MD.write_text("".join(parts), encoding="utf-8")


def stop_message() -> str:
    """The Stop hook's note to the human, or "" when nothing waits."""
    items = pending_items()
    if not items:
        return ""
    listed = "\n".join(f"  #{i['id']} — {i['summary']}" for i in items[:10])
    more = f"\n  … и ещё {len(items) - 10}" if len(items) > 10 else ""
    ids = [str(i["id"]) for i in items]
    return (f"Ждут вашего решения ({len(items)}):\n{listed}{more}\n"
            f"Диффы и причины — {rel(PENDING_MD)}. Ответьте: «одобряю {' '.join(ids[:2])}», «одобряю всё» "
            f"или «отклоняю {ids[0]}».")


def handle_prompt(prompt: str) -> str:
    """Apply the human's answer; the text for the agent, or "" when the message is not an answer."""
    first = next((line for line in prompt.splitlines() if line.strip()), "")
    match = _COMMAND.match(first)
    if not match:
        return ""
    verb, rest = match.group(1).lower(), match.group(2)
    data = _pending()
    tokens = read_json(APPROVALS, {"tokens": []}).get("tokens", [])
    now = time.time()
    if verb in ("одобряю", "approve") and _AHEAD.search(rest):
        keys = [key for pattern, key in GRANTS if pattern.search(rest)]
        if not keys:
            return ("Человек написал «одобряю заранее», но не назвал, что именно: заранее можно одобрить "
                    "дайджесты, тесты, регрессию перфа или установку обвязки. Правки файлов — только после диффа.")
        tokens += [{"key": key, "id": 0, "expires": now + GRANT_TTL_S} for key in keys]
        write_json(APPROVALS, {"tokens": tokens})
        return (f"Человек заранее одобрил на 24 часа, по одному разу: {', '.join(keys)}. "
                "Эти команды теперь пройдут без вопроса.")
    wanted = {i["id"] for i in data["items"]} if _EVERYTHING.search(rest) else {int(n) for n in re.findall(r"\d+", rest)}
    chosen = [i for i in data["items"] if i["id"] in wanted]
    missing = sorted(wanted - {i["id"] for i in chosen})
    if not chosen:
        return f"Человек ответил «{first.strip()}», но в очереди нет таких решений{f' ({missing})' if missing else ''}."
    data["items"] = [i for i in data["items"] if i["id"] not in wanted]
    _save(data)
    listed = "; ".join(f"#{i['id']} {i['summary']}" for i in chosen)
    if verb in ("отклоняю", "reject"):
        return f"Человек отклонил: {listed}. Этих действий не повторяй; если без них задача не решается, скажи как."
    tokens += [{"key": i["key"], "id": i["id"], "expires": now + GRANT_TTL_S} for i in chosen]
    write_json(APPROVALS, {"tokens": tokens})
    return (f"Человек одобрил: {listed}. Повтори эти действия как были (ту же правку файла или ту же команду): "
            "хук пропустит каждое один раз." + (f" Номеров {missing} в очереди нет." if missing else ""))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--hook", choices=["prompt"], help="UserPromptSubmit hook protocol")
    options = parser.parse_args()
    if options.hook == "prompt":
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        context = handle_prompt(payload.get("prompt", "") or "")
        if context:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                                     "additionalContext": context}}, ensure_ascii=False))
        return 0
    message = stop_message()
    print(message or "Очередь решений человека пуста.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
