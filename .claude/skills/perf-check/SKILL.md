---
name: perf-check
description: Run the windowed perf check under load (tools/perf.py), compare with this machine's baseline and explain regressions by system.
disable-model-invocation: true
---

# /perf-check — measuring under load

In the prototype mode it runs when the human asks; the first run on a machine also makes its baseline (`--accept`). `--accept --allow-regression` needs no human there, and `perf.py` journals it in `docs/gate-changes.md`.

1. Make sure the gate is green: `tools/py tools/gate.py --fast`. Measuring a broken build means nothing.
2. Run `tools/py tools/perf.py`. The default scenario is the project's load scenario from the `load_scenario` key of `harness.json`; the first line of the output names the scenario and the machine. The script opens a window for about 30 s; do not load the machine meanwhile. If the measurement decides a merge or the result is noisy, add `--repeat 3`.
3. Go through the table and the result:
   - **BAD.** It means one of two things:
     - a regression at the gate step `gate_step`: p95 is worse than the baseline by more than `regression_pct`;
     - FPS below the floor `floor_fps` (both thresholds are in `tools/perf_thresholds.json`).

     Find the cause by the "systems p95" column and the diff, fix it and measure again. Do not touch the baseline.
   - **An improvement** beyond `improvement_pct`. Propose to the human to update the baseline: `tools/py tools/perf.py --repeat 3 --accept`.
   - **No baseline.** It is the first measurement on this machine. `--accept` only with the human's confirmation.
4. The numbers are relative: every machine has its own baseline. If the development machine is not the target hardware, absolute targets are measured on the target platform.
5. In the report to the human: a short table by step, the verdict and what was done. The measurement's JSON is in `artifacts/perf/<time>/summary.json`.

In the template `load_scenario` is `perf_probe`. It is the harness's probe, not the game. When the project gets its own load scenario with the same flags (`--steps`, `--step-seconds`, `--warmup-seconds`), put it into `load_scenario` and move `tools/scenarios.json` to it. Both files are protected: the human confirms the edit. The key survives `harness.py install`. The new scenario has no baseline yet: the first `--accept` only with the human's confirmation.
