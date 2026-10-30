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
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import godot
from common import ARTIFACTS, LOAD_SCENARIO, TOOLS, read_json, rel, write_json

CAPTURES = ARTIFACTS / "capture"
KEEP = 20
SKIP_FIRST = 3  # the first frames are rendered before the scenario has built its world
MAX_FRAMES = 16
_MARK = re.compile(r"^HARNESS MARK frame=(\d+) label=(.*)$", re.M)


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
    parser.add_argument("--resolution", default="1280x720")
    parser.add_argument("extra", nargs=argparse.REMAINDER, help="scenario flags after --")
    args = parser.parse_args()
    extra = args.extra[1:] if args.extra[:1] == ["--"] else args.extra

    run_dir = CAPTURES / f"{datetime.now():%Y%m%d-%H%M%S}-{args.scenario}"
    frames_dir = run_dir / "frames"
    frames_dir.mkdir(parents=True)
    state_path = run_dir / "state.json"
    godot_args = ["--resolution", args.resolution, "--write-movie", str(frames_dir / "frame.png"),
                  "--fixed-fps", str(args.fps), "--",
                  f"--scenario={args.scenario}", f"--seed={args.seed}", f"--seconds={args.seconds}",
                  f"--state-out={state_path}", *extra]
    result = godot.run(godot_args, "capture", args.seconds * 20 + 60, headless=False, marker="HARNESS RESULT:")
    frames = sorted(frames_dir.glob("*.png"))
    if not result.ok or not frames:
        print(result.summary())
        if not frames:
            print("  кадров нет: Movie Maker ничего не записал")
        return 3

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
        "scenario": args.scenario, "seed": args.seed, "frames_total": len(frames),
        "sheet": rel(sheet), "picked": sorted(p.name for p in sheet_src.iterdir()),
        "harness": verdict, "state": {k: v for k, v in state.items() if k != "failures"},
        "failures": state.get("failures", []),
    }
    write_json(run_dir / "summary.json", summary)
    print(f"capture {args.scenario} seed={args.seed}: {len(frames)} кадров, на листе {len(summary['picked'])}, "
          f"харнесс {verdict}")
    print(f"  лист: {rel(sheet)}")
    print(f"  сводка: {rel(run_dir / 'summary.json')}")
    print("  Картинку смотрит субагент visual-reviewer, не основной агент.")
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
