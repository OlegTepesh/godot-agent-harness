#!/usr/bin/env python3
"""Perf check under load: windowed run, load steps, percentiles vs this machine's baseline.

  tools/py tools/perf.py                    # load_scenario from harness.json, steps 300..3000, vs baseline
  tools/py tools/perf.py --scenario <name>  # another scenario with the same flags
  tools/py tools/perf.py --repeat 3         # median of 3 runs (less noise)
  tools/py tools/perf.py --accept           # store as baseline (refused if it is a regression)
  tools/py tools/perf.py --accept --allow-regression   # human only (guard.py asks); in the prototype mode
                                                       # it passes and is journaled in docs/gate-changes.md

The dev machine is usually not the target hardware, so verdicts are RELATIVE: worse/better than
the baseline of this machine, plus a catastrophe floor (tools/perf_thresholds.json). Absolute
targets are measured on the target platform. Not part of the Stop hook: run after touching
mass objects, rendering or shaders, and before merging such changes.
The machine name in the baseline file is stable: HARNESS_MACHINE_ID if set, LocalHostName on
macOS (the network hostname there follows DHCP and VPN and may turn into an IP address),
the hostname elsewhere.
Exit codes: 0 ok/improved, 1 regression/floor/no baseline, 3 run failed.
"""
from __future__ import annotations

import argparse
import functools
import math
import os
import platform
import re
import statistics
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import godot
from common import (ARTIFACTS, BASELINES, LOAD_SCENARIO, PROTOTYPE, TOOLS, journal_gate_change, read_json, rel,
                    write_json)

THRESHOLDS = TOOLS / "perf_thresholds.json"
DEFAULT_STEPS = "300,600,1000,1500,2000,3000"
RESOLUTION = "1280x720"
# A stall: a frame longer than this many medians of its step. Informational only, not a verdict:
# percentiles hide one-off spikes (a path search, a load, a GC pause) that the player still sees.
STALL_FACTOR = 3.0


def percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, math.ceil(q / 100 * len(ordered)) - 1))  # nearest rank
    return ordered[index]


@functools.cache
def machine_id() -> str:
    name = os.environ.get("HARNESS_MACHINE_ID", "").strip()
    if not name and sys.platform == "darwin":
        try:
            name = subprocess.run(["scutil", "--get", "LocalHostName"], capture_output=True, text=True,
                                  timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            name = ""
    name = name or platform.node().split(".")[0]
    return re.sub(r"[^a-zA-Z0-9_-]", "_", f"{name}-{platform.machine()}")


def baseline_path(scenario: str) -> Path:
    return BASELINES / "perf" / f"{machine_id()}__{scenario}.json"


def step_stats(step: dict) -> dict:
    frame = step.get("frame_ms", [])
    gpu = step.get("gpu_ms", [])
    gpu_ok = any(v > 0 for v in gpu)
    stats = {
        "frames": len(frame),
        "count": step.get("info", {}).get("count"),
        "frame_p50": percentile(frame, 50),
        "frame_p95": percentile(frame, 95),
        "frame_p99": percentile(frame, 99),
        "gpu_p95": percentile(gpu, 95) if gpu_ok else None,
        "render_cpu_p95": percentile(step.get("render_cpu_ms", []), 95),
        "process_p95": percentile(step.get("process_ms", []), 95),
        "physics_p95": percentile(step.get("physics_ms", []), 95),
        "draw_calls_p95": percentile(step.get("draw_calls", []), 95),
        "systems_p95": {name: percentile(v, 95) for name, v in step.get("systems", {}).items()},
    }
    stats["fps_at_p95"] = 1000.0 / stats["frame_p95"] if stats["frame_p95"] > 0 else 0.0
    # float, so merge_runs takes the median across repeats like the other numbers
    stats["frame_max"] = float(max(frame)) if frame else 0.0
    stats["stalls"] = float(sum(1 for v in frame if v > STALL_FACTOR * stats["frame_p50"])) if frame else 0.0
    return stats


def run_once(args: argparse.Namespace, index: int, out_dir: Path) -> tuple[dict[str, dict], list[str]]:
    perf_path = out_dir / f"perf-{index}.json"
    state_path = out_dir / f"state-{index}.json"
    seconds = args.warmup + len(args.steps.split(",")) * args.step_seconds
    godot_args = ["--disable-vsync", "--resolution", RESOLUTION, "--",
                  f"--scenario={args.scenario}", f"--seed={args.seed}", f"--steps={args.steps}",
                  f"--step-seconds={args.step_seconds}", f"--warmup-seconds={args.warmup}",
                  "--settle-seconds=0.5", f"--perf-out={perf_path}", f"--state-out={state_path}"]
    result = godot.run(godot_args, "perf", seconds * 4 + 60, headless=False, marker="HARNESS RESULT:")
    problems = [str(i) for i in result.issues]
    if result.marker_missing:
        problems.append("no HARNESS RESULT line — the run crashed")
    if "HARNESS RESULT: PASS" not in result.output:
        problems += re.findall(r"^HARNESS FAIL: (.*)$", result.output, re.M) or ["the scenario failed"]
    if problems:
        problems.append(f"log: {rel(result.log_path)}")
        return {}, problems
    data = read_json(perf_path, {})
    steps = {s["label"]: step_stats(s) for s in data.get("steps", [])}
    empty = [label for label, s in steps.items() if s["frames"] == 0]
    if not steps or empty:
        problems.append(f"no frames measured ({', '.join(empty) or 'no steps'}) — was the simulation running?")
    return steps, problems


def merge_runs(runs: list[dict[str, dict]]) -> dict[str, dict]:
    """Median of every numeric stat across repeats."""
    merged: dict[str, dict] = {}
    for label in runs[0]:
        samples = [run[label] for run in runs if label in run]
        merged[label] = dict(samples[0])
        for key, value in samples[0].items():
            if isinstance(value, float):
                merged[label][key] = statistics.median(s[key] for s in samples)
    return merged


def judge(current: dict[str, dict], baseline: dict[str, dict] | None, limits: dict) -> tuple[str, list[str]]:
    gate_label = f"n={limits['gate_step']}"
    notes: list[str] = []
    verdict = "ok"
    for label, stats in current.items():
        count = stats.get("count") or 0
        if count <= limits["gate_step"] and stats["fps_at_p95"] < limits["floor_fps"]:
            verdict = "fail"
            notes.append(f"{label}: {stats['fps_at_p95']:.1f} FPS at p95 — below the floor of {limits['floor_fps']} FPS. "
                         "That is a disaster even on the development machine")
    if baseline is None:
        return "fail", notes + ["no baseline for this machine — first measurement: tools/py tools/perf.py --accept"]
    for label, stats in current.items():
        base = baseline.get(label)
        if not base:
            continue
        change = (stats["frame_p95"] / base["frame_p95"] - 1) * 100 if base["frame_p95"] else 0.0
        p99_change = (stats["frame_p99"] / base["frame_p99"] - 1) * 100 if base["frame_p99"] else 0.0
        if label == gate_label and change > limits["regression_pct"]:
            verdict = "fail"
            notes.append(f"{label}: REGRESSION p95 {base['frame_p95']:.2f} → {stats['frame_p95']:.2f} ms "
                         f"(+{change:.0f}% against a tolerance of {limits['regression_pct']}%)")
        elif change < -limits["improvement_pct"]:
            notes.append(f"{label}: p95 improved by {-change:.0f}% — the baseline can be updated (--accept)")
        if p99_change > limits["p99_warn_pct"]:
            notes.append(f"{label}: p99 grew by {p99_change:.0f}% (a warning only, p99 is noisy)")
    if verdict == "ok" and gate_label not in current:
        notes.append(f"no step {gate_label} in the measurement: the gate on it is not checked")
    return verdict, notes


def table(current: dict[str, dict], baseline: dict[str, dict] | None) -> str:
    header = (f"{'step':<9}{'frame p50/p95/p99, ms':>24}{'max':>8}{'stalls':>8}{'FPS@p95':>9}{'GPU p95':>9}"
              f"{'draw':>7}{'Δp95':>8}  systems p95, ms")
    rows = [header]
    for label, s in current.items():
        base = (baseline or {}).get(label)
        delta = f"{(s['frame_p95'] / base['frame_p95'] - 1) * 100:+.0f}%" if base and base["frame_p95"] else "—"
        gpu = f"{s['gpu_p95']:.2f}" if s["gpu_p95"] is not None else "n/a"
        systems = ", ".join(f"{k} {v:.2f}" for k, v in s["systems_p95"].items())
        rows.append(f"{label:<9}{s['frame_p50']:>8.2f}/{s['frame_p95']:.2f}/{s['frame_p99']:<7.2f}"
                    f"{s['frame_max']:>8.1f}{s['stalls']:>8.0f}"
                    f"{s['fps_at_p95']:>9.0f}{gpu:>9}{s['draw_calls_p95']:>7.0f}{delta:>8}  {systems}")
    return "\n".join(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scenario", default=LOAD_SCENARIO)
    parser.add_argument("--steps", default=DEFAULT_STEPS)
    parser.add_argument("--step-seconds", type=float, default=4.0)
    parser.add_argument("--warmup", type=float, default=2.0)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--accept", action="store_true", help="save as baseline unless it is a regression")
    parser.add_argument("--allow-regression", action="store_true", help="with --accept: human decision only")
    args = parser.parse_args()

    limits = read_json(THRESHOLDS, {})
    load = os.getloadavg()[0] if hasattr(os, "getloadavg") else 0.0  # Windows has no load average
    if load > (os.cpu_count() or 4) * 0.6:
        print(f"WARNING: the machine is busy (load {load:.1f}) — the measurement will be noisy")
    out_dir = ARTIFACTS / "perf" / datetime.now().strftime("%Y%m%d-%H%M%S")
    runs = []
    for index in range(args.repeat):
        steps, problems = run_once(args, index, out_dir)
        if problems:
            print("PERF RUN FAILED:\n  " + "\n  ".join(problems))
            return 3
        runs.append(steps)
    current = merge_runs(runs)
    baseline_file = baseline_path(args.scenario)
    baseline = read_json(baseline_file, {}).get("steps")
    verdict, notes = judge(current, baseline, limits)

    print(f"perf {args.scenario} on {machine_id()} (repeats: {args.repeat}, window {RESOLUTION}, vsync off)")
    print(table(current, baseline))
    for note in notes:
        print(f"  • {note}")
    if any(s["gpu_p95"] is None for s in current.values()):
        print("  • GPU time unavailable (the driver returned 0) — judging by frame time only")
    write_json(out_dir / "summary.json", {"verdict": verdict, "notes": notes, "steps": current,
                                          "baseline": rel(baseline_file), "machine": machine_id()})
    print(f"  JSON: {rel(out_dir / 'summary.json')}")

    if args.accept:
        regression = baseline is not None and verdict == "fail"
        if regression and not args.allow_regression:
            print("Baseline NOT updated: this is a regression. Only the human may accept worse (--allow-regression).")
            return 1
        if regression and PROTOTYPE:  # the journal first: an accepted regression is never unaudited
            try:
                journal_gate_change(f"`{rel(baseline_file)}` — prototype: a perf regression accepted as the baseline",
                                    "\n".join(f"- {note}" for note in notes) or "- worse than the previous baseline")
            except OSError as error:
                print(f"Baseline NOT updated: the journal docs/gate-changes.md cannot be written ({error}).")
                return 1
        write_json(baseline_file, {"machine": machine_id(), "scenario": args.scenario, "steps": current,
                                   "time": datetime.now().isoformat(timespec="seconds")})
        print(f"Baseline saved: {rel(baseline_file)}")
        return 0
    print(f"RESULT: {'OK' if verdict == 'ok' else 'BAD'}")
    return 0 if verdict == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
