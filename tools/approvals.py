#!/usr/bin/env python3
"""Decisions that belong to the human, taken at the end of the turn instead of in the middle of the work.

guard.py does not stop the agent with a modal question (harness.json "human_decisions": "defer", the default).
It denies the action, queues it here with its diff or command, and the agent goes on with the rest of the
task. The Stop hook shows the human the queue; the human answers in the chat:

  approve 1 3   + 1 3      approve queued decisions #1 and #3 (also: #1, #3 · 1-3 · 1 and 3 · +1,3)
  approve all   + all      approve every queued decision (approve all except 2 · + all except 2)
  reject 2      - 2        drop #2
  approve ahead digests, install
                           grant ahead of time, once each: --accept-digests (digests), --accept-test-count
                           (tests), --allow-regression (regression), harness.py install (install)

Russian works the same way, and the two may mix: «одобряю 1 3», «одобряю всё, кроме 2», «отклоняю 2»,
«одобряю заранее дайджесты, установку». The verb starts the first line in any form (approve, approved,
одобряю, одобрить; reject, отклоняю) or as a sign (+ approves, - or − rejects), after an optional
"yes"/"да"/"ok"; right after it come the numbers, "all"/"всё" or "ahead"/"заранее". After a word verb anything
else ends the list, so prose that merely starts with the verb approves nothing. After a sign the line must hold
nothing but the answer, so a list item ("- 2 врага быстрее", "+1 к урону") is not one.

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
# The human's answer, in Russian or English. The first line starts with the verb in any form; right after it
# come numbers (1 3, #1, #3, 1-3, 1 и 3, 1 and 3), "all" or "ahead" with what is granted. Anything else after
# the verb ends the list, so prose that merely starts with the verb ("одобряю такой подход, 2 пункта") approves
# nothing.
_APPROVE = re.compile(r"(?:approve[sd]?|approving|одобр[а-яё]*)$", re.I)
_REJECT = re.compile(r"(?:reject(?:s|ed)?|decline[sd]?|deny|отклон[а-яё]*)$", re.I)
_EVERYTHING = re.compile(r"(?:all|everything|вс[её]|всех)$", re.I)
_AHEAD = re.compile(r"(?:ahead|upfront|beforehand|in-advance|заранее|наперёд|наперед)$", re.I)
_JOINERS = {"и", "and", "&", "+", "also", "ещё", "еще", "номер", "номера", "number", "numbers", "no", "№"}
_POLITE = {"да", "yes", "ok", "ок", "окей", "okay", "хорошо", "fine", "sure", "давай"}
_EXCEPT = {"кроме", "except", "but", "besides", "без"}
_RANGE = re.compile(r"#?(\d+)(?:[-–—−](\d+))?$")
# The short verbs: + approves, - (or the minus −) rejects. Dashes – — only join a range ("1 – 3"): a dash opening a
# line is prose («— одобряю 1»).
_SIGNS = {"+": "approve", "-": "reject", "−": "reject"}
_DASHES = {"-", "−", "–", "—"}
# Commands that can be granted ahead of time: the words of the message → the action key guard.py uses.
GRANTS = (
    (re.compile(r"\b(?:дайджест|digest)", re.I), "accept:--accept-digests"),
    (re.compile(r"\b(?:тест|test)", re.I), "accept:--accept-test-count"),
    (re.compile(r"\b(?:регресс|regression)", re.I), "accept:--allow-regression"),
    (re.compile(r"\b(?:установ|инсталл|install|обвязк|harness)", re.I), "install"),
)


def parse_answer(prompt: str) -> tuple[str, str, set[int], str] | None:
    """(verb "approve"/"reject", mode "ids"/"all"/"ahead", numbers, text after "ahead") of the human's answer,
    or None when the message is not one. With "all" the numbers are the exceptions ("all except 2")."""
    first = next((line for line in prompt.splitlines() if line.strip()), "")
    words = re.findall(r"[^\s,;:.!?()]+", re.sub(r"in\s+advance", "in-advance", first, flags=re.I))
    # emoji and stray marks before the verb are not words; a lone + or - is the short verb
    words = [w for w in words if re.search(r"\w", w) or w in _SIGNS or w in _DASHES]
    while words and (words[0].lower() in _POLITE or words[0] in ("–", "—")):
        words = words[1:]
    if not words:
        return None
    head, strict = words[0], False
    if head[0] in _SIGNS:
        # "+ 1 3", "+1,3", "-2", "+ всё": the short verb. Strict: the line holds nothing but the answer, so a list
        # item like "- 2 врага быстрее" or "+1 к урону" is not one.
        verb, strict = _SIGNS[head[0]], True
        words = [head[0]] + ([head[1:]] if len(head) > 1 else []) + words[1:]
    else:
        verb = "approve" if _APPROVE.fullmatch(head) else "reject" if _REJECT.fullmatch(head) else ""
    if not verb:
        return None
    tokens = [w.strip("#№").lower() for w in words[1:]]
    numbers: set[int] = set()
    last: int | None = None
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if _EVERYTHING.fullmatch(token):
            rest = tokens[index + 1:]
            if rest and rest[0] in _EXCEPT:  # "all except 2": everything queued but the numbers named
                lead = head[0] if strict else verb
                excluded = parse_answer(f"{lead} " + " ".join(rest[1:]))
                if strict and excluded is None and rest[1:]:
                    return None
                return verb, "all", excluded[2] if excluded else set(), ""
            if strict and rest:
                return None
            return verb, "all", set(), ""
        if verb == "approve" and _AHEAD.fullmatch(token) and not numbers:
            return verb, "ahead", set(), " ".join(words[index + 2:])
        if token in _JOINERS:
            index += 1
            continue
        if token in _DASHES and last is not None and index + 1 < len(tokens) and tokens[index + 1].isdigit():
            numbers.update(_span(last, int(tokens[index + 1])))  # "1 - 3"
            last, index = int(tokens[index + 1]), index + 2
            continue
        match = _RANGE.fullmatch(token)
        if not match:
            if strict:
                return None
            break
        low, high = int(match.group(1)), int(match.group(2) or match.group(1))
        numbers.update(_span(low, high))
        last, index = high, index + 1
    return (verb, "ids", numbers, "") if numbers else None


def _span(low: int, high: int) -> range:
    low, high = min(low, high), max(low, high)
    return range(low, min(high, low + 50) + 1)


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
        detail = "\n".join(lines[:DETAIL_LINES]) + f"\n… {len(lines) - DETAIL_LINES} more lines"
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
    parts = ["# Decisions waiting for the human\n",
             "Answer in the chat: \"+ 1 3\" or \"approve 1 3\", \"+ all\", \"- 2\" or \"reject 2\" (Russian works too: "
             "«одобряю 1 3», «отклоняю 2»). The agent repeats what you approve.\n"]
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
    more = f"\n  … and {len(items) - 10} more" if len(items) > 10 else ""
    ids = [str(i["id"]) for i in items]
    return (f"Waiting for your decision ({len(items)}):\n{listed}{more}\n"
            f"Diffs and reasons: {rel(PENDING_MD)}. Answer \"+ {' '.join(ids[:2])}\" (approve), \"- {ids[0]}\" "
            f"(reject) or \"+ all\"; words work too, in Russian or English.")


def handle_prompt(prompt: str) -> str:
    """Apply the human's answer; the text for the agent, or "" when the message is not an answer."""
    answer = parse_answer(prompt)
    if answer is None:
        return ""
    verb, mode, wanted, granted = answer
    first = next((line for line in prompt.splitlines() if line.strip()), "").strip()
    data = _pending()
    tokens = read_json(APPROVALS, {"tokens": []}).get("tokens", [])
    now = time.time()
    if mode == "ahead":
        keys = list(dict.fromkeys(key for pattern, key in GRANTS if pattern.search(granted)))
        if not keys:
            return (f"The human wrote \"{first}\" without naming what to approve ahead: ahead of time one can approve "
                    "digests, tests, a perf regression or installing the harness. File edits only after their diff.")
        tokens += [{"key": key, "id": 0, "expires": now + GRANT_TTL_S} for key in keys]
        write_json(APPROVALS, {"tokens": tokens})
        return (f"The human approved ahead of time, for 24 hours, once each: {', '.join(keys)}. "
                "These commands now pass without a question.")
    if mode == "all":  # numbers here are the exceptions ("all except 2")
        wanted = {i["id"] for i in data["items"]} - wanted
    chosen = [i for i in data["items"] if i["id"] in wanted]
    missing = sorted(wanted - {i["id"] for i in chosen})
    if not chosen:
        return f"The human answered \"{first}\", but the queue has no such decisions{f' ({missing})' if missing else ''}."
    data["items"] = [i for i in data["items"] if i["id"] not in wanted]
    _save(data)
    listed = "; ".join(f"#{i['id']} {i['summary']}" for i in chosen)
    if verb == "reject":
        return f"The human rejected: {listed}. Do not repeat these actions; if the task cannot be done without them, say how."
    tokens += [{"key": i["key"], "id": i["id"], "expires": now + GRANT_TTL_S} for i in chosen]
    write_json(APPROVALS, {"tokens": tokens})
    return (f"The human approved: {listed}. Repeat these actions as they were (the same file edit or the same "
            "command): the hook lets each through once." + (f" Numbers {missing} are not in the queue." if missing else ""))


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
    print(message or "No decisions are waiting for the human.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
