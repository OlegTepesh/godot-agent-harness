#!/usr/bin/env python3
"""Single entry point for running Godot: timeout, one run at a time, full log to a file,
verdict read from the log.

Godot's exit code is not a verdict: `--check-only` returns 0 on parse errors and load() of a
broken script still returns a resource. So errors and warnings are read from the output, and a
run that must print a marker line (CHECK_ALL DONE, HARNESS RESULT) fails without it.

Ad-hoc runs (instead of calling the Godot binary directly):
  tools/py tools/godot.py run [--window] [--timeout 60] [--marker TEXT] -- <godot args>
"""
from __future__ import annotations

import argparse
import os
import re
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import IO, Any

from common import ARTIFACTS, GAME, GODOT_BIN, ROOT, TOOLS

LOG_DIR = ARTIFACTS / "logs"
LOCK_FILE = ARTIFACTS / ".godot.lock"
ALLOWLIST = TOOLS / "log_allowlist.txt"
KEEP_LOGS = 200
SUMMARY_LINES = 30

_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_ISSUE = re.compile(r"^(SCRIPT ERROR|USER SCRIPT ERROR|USER ERROR|ERROR|USER WARNING|WARNING): (.*)$")
_AT = re.compile(r"^\s+at: .*?\(((?:res://)?[^()]+?:\d+)\)\s*$")
_CRASH = re.compile(r"Program crashed with signal|CrashHandlerException|Segmentation fault|Abort trap")
_FAILED_SCRIPT = re.compile(r'Failed to load script "(res://[^"]+)" with error "Parse error"')
WINDOWS = sys.platform == "win32"

# The run queue is an exclusive lock on one file: fcntl.flock on POSIX, msvcrt.locking of its first byte on
# Windows (not verified on Windows). Both are released by the OS when the process dies.
if WINDOWS:
    import msvcrt

    def _try_lock(handle: IO[str]) -> bool:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False

    def _unlock(handle: IO[str]) -> None:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _try_lock(handle: IO[str]) -> bool:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False

    def _unlock(handle: IO[str]) -> None:
        fcntl.flock(handle, fcntl.LOCK_UN)


@dataclass(frozen=True)
class Issue:
    kind: str  # "error" | "warning" | "crash"
    message: str
    location: str = ""

    def __str__(self) -> str:
        where = f"{self.location}: " if self.location else ""
        return f"{where}{self.message}"


@dataclass
class RunResult:
    kind: str
    verdict: str  # "ok" | "fail" | "timeout" | "infra"
    returncode: int | None
    issues: list[Issue]
    log_path: Path
    duration_s: float
    output: str
    marker_missing: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.verdict == "ok"

    def summary(self, limit: int = SUMMARY_LINES) -> str:
        lines = [f"[{self.kind}] {self.verdict.upper()} in {self.duration_s:.1f} s — log: {_rel(self.log_path)}"]
        lines += [f"  {note}" for note in self.notes]
        if self.marker_missing:
            lines.append(f"  no marker line \"{self.marker_missing}\": the process crashed or hung")
        for issue in self.issues[:limit]:
            lines.append(f"  {issue}")
        if len(self.issues) > limit:
            lines.append(f"  … and {len(self.issues) - limit} more, the full list is in the log")
        return "\n".join(lines)


def _rel(path: Path) -> str:
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def load_allowlist(path: Path = ALLOWLIST) -> list[re.Pattern[str]]:
    patterns = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            body = line.split("  #", 1)[0].strip()
            if body and not body.startswith("#"):
                patterns.append(re.compile(body))
    return patterns


def _location(raw: str, game: Path) -> str:
    """res://a/b.gd:12 -> game/a/b.gd:12 (clickable); engine sources stay as they are."""
    if raw.startswith("res://"):
        return _rel(game / raw.removeprefix("res://"))
    return raw


def parse_log(text: str, game: Path = GAME, allow: list[re.Pattern[str]] | None = None) -> list[Issue]:
    allow = load_allowlist() if allow is None else allow
    lines = text.splitlines()
    issues: list[Issue] = []
    seen: set[tuple[str, str]] = set()
    parse_failed: set[str] = set()
    for i, line in enumerate(lines):
        if _CRASH.search(line):
            issues.append(Issue("crash", line.strip()))
            continue
        match = _ISSUE.match(line)
        if not match:
            continue
        level, message = match.groups()
        if any(p.search(message) for p in allow):
            continue
        location = ""
        if i + 1 < len(lines):
            at = _AT.match(lines[i + 1])
            if at and at.group(1).startswith("res://"):
                location = _location(at.group(1), game)
                parse_failed.add(at.group(1).rsplit(":", 1)[0])
        failed = _FAILED_SCRIPT.search(message)
        if failed and failed.group(1) in parse_failed:
            continue  # already reported by its Parse Error lines
        key = (message, location)
        if key in seen:
            continue
        seen.add(key)
        kind = "warning" if "WARNING" in level else "error"
        prefix = "WARNING: " if kind == "warning" else ""
        issues.append(Issue(kind, prefix + message, location))
    return issues


class _Lock:
    """One Godot process at a time: parallel runs break timing checks and overload the machine."""

    def __init__(self, wait_s: float) -> None:
        self.wait_s = wait_s
        self.handle = None

    def __enter__(self) -> "_Lock":
        LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
        self.handle = open(LOCK_FILE, "a+")  # "a+", not "w": never truncate a file another run holds locked
        deadline = time.monotonic() + self.wait_s
        announced = False
        while not _try_lock(self.handle):
            if time.monotonic() > deadline:
                self.handle.close()
                raise TimeoutError("another Godot run holds the queue for too long")
            if not announced:
                print("  waiting for another Godot run to finish…", file=sys.stderr)
                announced = True
            time.sleep(0.5)
        return self

    def __exit__(self, *_exc: object) -> None:
        if self.handle:
            try:
                _unlock(self.handle)
            finally:
                self.handle.close()


def _new_log_path(kind: str) -> Path:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logs = sorted(LOG_DIR.glob("*.log"))
    for old in logs[: max(0, len(logs) - KEEP_LOGS)]:
        old.unlink(missing_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    return LOG_DIR / f"{stamp}-{kind}.log"


def run(
    args: list[str],
    kind: str,
    timeout: float,
    *,
    headless: bool = True,
    marker: str | None = None,
    game: Path = GAME,
    lock_wait: float = 900.0,
) -> RunResult:
    """Run Godot on the project with a timeout and return a verdict read from its output.

    The verdict ignores the exit code; callers that need it (harness PASS/FAIL) read the output.
    """
    command = [GODOT_BIN, "--path", str(game)]
    if headless:
        command.append("--headless")
    command += args
    log_path = _new_log_path(kind)
    if not Path(GODOT_BIN).exists():
        log_path.write_text(f"Godot not found: {GODOT_BIN}\n", encoding="utf-8")
        return RunResult(kind, "infra", None, [Issue("error", f"no Godot binary: {GODOT_BIN}")], log_path, 0.0, "")

    started = time.monotonic()
    try:
        with _Lock(lock_wait):
            output, returncode, timed_out = _spawn(command, timeout)
    except TimeoutError as error:
        return RunResult(kind, "infra", None, [Issue("error", str(error))], log_path, 0.0, "")
    duration = time.monotonic() - started
    output = _ANSI.sub("", output)
    log_path.write_text(f"$ {' '.join(command)}\n\n{output}", encoding="utf-8")

    issues = parse_log(output, game)
    missing = marker if marker and marker not in output else ""
    if timed_out:
        verdict = "timeout"
        issues.insert(0, Issue("error", f"timeout of {timeout:.0f} s: the process was killed"))
    elif issues or missing:
        verdict = "fail"
    else:
        verdict = "ok"
    return RunResult(kind, verdict, returncode, issues, log_path, duration, output, missing)


def _spawn(command: list[str], timeout: float) -> tuple[str, int | None, bool]:
    # POSIX: Godot gets its own process group, so killpg on a timeout takes whatever it started too. Windows: a new
    # process group only detaches it from our console; the tree is killed by taskkill /T (_kill_tree).
    group: dict[str, Any] = (
        {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if WINDOWS else {"start_new_session": True})
    process = subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        **group,
    )
    try:
        output, _ = process.communicate(timeout=timeout)
        return output, process.returncode, False
    except subprocess.TimeoutExpired as first:
        note = _kill_tree(process)
        if not WINDOWS:
            output, _ = process.communicate()
            return output or "", None, True
        try:  # a survivor still holding the pipe must not hang the gate
            output, _ = process.communicate(timeout=30)
        except subprocess.TimeoutExpired as second:
            output = _partial(second) or _partial(first)
            note += ("\n[harness] after the kill something still held Godot's output open for 30 s; the output "
                     "above is partial and a child process may still be running")
        return (output or "") + note, None, True


def _partial(timeout: subprocess.TimeoutExpired) -> str:
    """What a timed-out communicate() had read, when it says (bytes or text, depending on the platform)."""
    data = timeout.output
    if isinstance(data, bytes):
        return data.decode("utf-8", errors="replace")
    return data or ""


def _kill_tree(process: subprocess.Popen) -> str:
    """Kill Godot and what it started; a note for the log when Windows could not confirm the tree is gone."""
    if not WINDOWS:
        os.killpg(process.pid, signal.SIGKILL)
        return ""
    # Windows has no process group to signal: taskkill /T kills the tree. If it fails, the children of Godot may
    # survive (there is no Job Object here); process.kill() reaches the parent only. Not verified on Windows.
    note = ""
    try:
        killed = subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True, text=True,
                                timeout=30)
        if killed.returncode != 0:
            note = f"\n[harness] taskkill /T failed ({(killed.stderr or killed.stdout).strip()[:200]}): children may survive"
    except (OSError, subprocess.SubprocessError) as error:
        note = f"\n[harness] taskkill /T did not run ({error}): children may survive"
    process.kill()
    return note


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Godot with timeout, queue and log parsing.")
    sub = parser.add_subparsers(dest="command", required=True)
    run_parser = sub.add_parser("run", help="ad-hoc run; Godot args go after --")
    run_parser.add_argument("--window", action="store_true", help="run with a window (default: headless)")
    run_parser.add_argument("--timeout", type=float, default=60.0)
    run_parser.add_argument("--marker", default=None, help="line the run must print")
    run_parser.add_argument("godot_args", nargs=argparse.REMAINDER)
    options = parser.parse_args()

    godot_args = options.godot_args[1:] if options.godot_args[:1] == ["--"] else options.godot_args
    result = run(godot_args, "adhoc", options.timeout, headless=not options.window, marker=options.marker)
    print(result.summary())
    return {"ok": 0, "fail": 1, "timeout": 3, "infra": 3}[result.verdict]


if __name__ == "__main__":
    sys.exit(main())
