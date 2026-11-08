#!/usr/bin/env python3
"""Deterministic frame capture -> contact sheet for the visual reviewer.

  tools/py tools/capture.py                               # load_scenario from harness.json, 6 s, 8 frames
  tools/py tools/capture.py --scenario smoke_boot --seconds 3 --count 4
  tools/py tools/capture.py --scenario perf_probe -- --steps=200    # extra scenario flags after --

Windowed Movie Maker run (--write-movie + --fixed-fps): the same frames every time. Picks evenly
spaced frames plus the frames the scenario marked (HarnessScenario.mark), builds one JPEG sheet
(4 columns of 320x180, tools/contact_sheet.py) and deletes the rest of the sequence.
The main agent reads only the printed path and summary; the sheet goes to the visual-reviewer
subagent. Keeps the last 20 captures.

Two Movie Maker traps are handled here:
- The file size comes from the project settings, not from the window: viewport_width/height, or
  window_width/height_override unless the stretch mode is "viewport". A window of another size is
  center-cropped and stretched to it. So for the run a temporary <godot_dir>/override.cfg sets
  that size to --resolution; the project's own override.cfg is kept and restored, and a section
  left by a killed run is removed on the next one.
- macOS does not draw a window covered by other windows, and Movie Maker keeps writing the last
  drawn frame. The window is opened always on top, and runs of identical frames lasting a second
  or more are reported.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import signal
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from PIL import Image

import godot
from common import ARTIFACTS, GAME, LOAD_SCENARIO, TOOLS, read_json, rel, write_json

CAPTURES = ARTIFACTS / "capture"
KEEP = 20
SKIP_FIRST = 3  # the first frames are rendered before the scenario has built its world
MAX_FRAMES = 16
_MARK = re.compile(r"^HARNESS MARK frame=(\d+) label=(.*)$", re.M)
OVERRIDE = GAME / "override.cfg"
_OVERRIDE_START = "; tools/capture.py: start"
_OVERRIDE_END = "; tools/capture.py: end"
_OVERRIDE_SECTION = re.compile(rf"{re.escape(_OVERRIDE_START)}.*?{re.escape(_OVERRIDE_END)}\n?", re.S)


def resolution(text: str) -> tuple[int, int]:
    match = re.fullmatch(r"([1-9]\d*)x([1-9]\d*)", text)
    if not match:
        raise argparse.ArgumentTypeError(f"WIDTHxHEIGHT is needed, e.g. 1280x720, not {text!r}")
    return int(match.group(1)), int(match.group(2))


def stretch_mode(project: Path = GAME / "project.godot") -> str:
    section = ""
    for line in project.read_text(encoding="utf-8").splitlines():
        if line.startswith("["):
            section = line.strip()
        elif section == "[display]" and line.startswith("window/stretch/mode="):
            return line.split("=", 1)[1].strip().strip('"')
    return "disabled"


@contextmanager
def movie_size(width: int, height: int) -> Iterator[None]:
    """Temporary override.cfg that makes Movie Maker write width x height (see the module docstring)."""
    keys = ("viewport_width", "viewport_height") if stretch_mode() == "viewport" else \
        ("window_width_override", "window_height_override")
    own = _OVERRIDE_SECTION.sub("", OVERRIDE.read_text(encoding="utf-8")) if OVERRIDE.exists() else ""
    section = (f"{_OVERRIDE_START} (temporary, removed after the capture)\n[display]\n"
               f"window/size/{keys[0]}={width}\nwindow/size/{keys[1]}={height}\n{_OVERRIDE_END}\n")
    OVERRIDE.write_text(own + ("\n" if own and not own.endswith("\n") else "") + section, encoding="utf-8")
    previous = signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # so that finally restores the file
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, previous)
        if own.strip():
            OVERRIDE.write_text(own, encoding="utf-8")
        else:
            OVERRIDE.unlink(missing_ok=True)


def frozen_runs(frames: list[Path], min_run: int) -> list[tuple[int, int]]:
    """(first, last) of each run of at least min_run identical frames, the first frames skipped."""
    digests = [hashlib.md5(frame.read_bytes()).digest() for frame in frames]
    runs: list[tuple[int, int]] = []
    start = SKIP_FIRST
    for index in range(SKIP_FIRST + 1, len(digests) + 1):
        if index == len(digests) or digests[index] != digests[start]:
            if index - start >= min_run:
                runs.append((start, index - 1))
            start = index
    return runs


def pick_frames(total: int, count: int, marks: list[tuple[int, str]]) -> list[tuple[int, str]]:
    usable = list(range(min(SKIP_FIRST, total - 1), total))
    if not usable:
        return []
    step = max(1, len(usable) // max(1, count))
    picked = {usable[i]: "" for i in range(0, len(usable), step)}
    picked[usable[-1]] = "last"
    for frame, label in marks:
        picked[min(max(frame, usable[0]), usable[-1])] = label
    return sorted(picked.items())[:MAX_FRAMES]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scenario", default=LOAD_SCENARIO)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--seconds", type=float, default=6.0)
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--count", type=int, default=8, help="evenly spaced frames on the sheet")
    parser.add_argument("--resolution", type=resolution, default="1280x720", help="window and frame size")
    parser.add_argument("extra", nargs=argparse.REMAINDER, help="scenario flags after --")
    args = parser.parse_args()
    extra = args.extra[1:] if args.extra[:1] == ["--"] else args.extra

    run_dir = CAPTURES / f"{datetime.now():%Y%m%d-%H%M%S}-{args.scenario}"
    frames_dir = run_dir / "frames"
    frames_dir.mkdir(parents=True)
    state_path = run_dir / "state.json"
    width, height = args.resolution
    godot_args = ["--resolution", f"{width}x{height}", "--always-on-top",
                  "--write-movie", str(frames_dir / "frame.png"), "--fixed-fps", str(args.fps), "--",
                  f"--scenario={args.scenario}", f"--seed={args.seed}", f"--seconds={args.seconds}",
                  f"--state-out={state_path}", *extra]
    with movie_size(width, height):
        result = godot.run(godot_args, "capture", args.seconds * 20 + 60, headless=False, marker="HARNESS RESULT:")
    frames = sorted(frames_dir.glob("*.png"))
    if not result.ok or not frames:
        print(result.summary())
        if not frames:
            print("  no frames: Movie Maker wrote nothing")
        return 3

    with Image.open(frames[0]) as first:
        frame_size = first.size
    frozen = frozen_runs(frames, max(3, args.fps))  # a shorter still is normal: nothing has entered the frame yet
    marks = [(int(f), label) for f, label in _MARK.findall(result.output)]
    sheet_src = run_dir / "picked"
    sheet_src.mkdir()
    for index, label in pick_frames(len(frames), args.count, marks):
        suffix = f"_{re.sub(r'[^a-zA-Z0-9=_-]', '', label)}" if label else ""
        shutil.copy(frames[index], sheet_src / f"f{index:04d}{suffix}.png")
    sheet = run_dir / "sheet.jpg"
    subprocess.run([sys.executable, str(TOOLS / "contact_sheet.py"), str(sheet_src),
                    "--out", str(sheet), "--columns", "4", "--thumb", "320", "--cell-h", "180"], check=True, capture_output=True)
    shutil.rmtree(frames_dir)
    for old in sorted(CAPTURES.iterdir())[:-KEEP]:
        shutil.rmtree(old, ignore_errors=True)

    state = read_json(state_path, {})
    verdict = "PASS" if "HARNESS RESULT: PASS" in result.output else "FAIL"
    summary = {
        "scenario": args.scenario, "seed": args.seed, "frames_total": len(frames), "frame_size": list(frame_size),
        "frozen": [list(run) for run in frozen],
        "sheet": rel(sheet), "picked": sorted(p.name for p in sheet_src.iterdir()),
        "harness": verdict, "state": {k: v for k, v in state.items() if k != "failures"},
        "failures": state.get("failures", []),
    }
    write_json(run_dir / "summary.json", summary)
    print(f"capture {args.scenario} seed={args.seed}: {len(frames)} frames, {len(summary['picked'])} on the sheet, "
          f"harness {verdict}")
    if frame_size != (width, height):
        print(f"  WARNING: frames are {frame_size[0]}x{frame_size[1]}, {width}x{height} was asked: "
              f"Movie Maker did not take the size from {rel(OVERRIDE)}")
    for first, last in frozen:
        print(f"  WARNING: frames {first}…{last} are identical ({last - first + 1} in a row). If the scene should "
              "move then, the window was not drawn (another desktop, the screen asleep) — capture again")
    print(f"  sheet: {rel(sheet)}")
    print(f"  summary: {rel(run_dir / 'summary.json')}")
    print("  The visual-reviewer subagent looks at the image, not the main agent.")
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
