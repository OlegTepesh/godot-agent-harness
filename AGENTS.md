# <Game title> — rules for agents

<One to three sentences: genre, style, scale (how many objects on screen), target platforms, what development runs on. An agent writes almost all of the code.>

Project documents: <concept — PROJECT.md, graphics — …>.

<!-- godot-harness:start — `harness.py install` updates this section; write project text above or below the markers -->
**The workflow is `docs/flow.md`. It is mandatory for Claude Code and Codex.** How the harness works is described in `docs/harness.md`.

## Mode

`harness.json` → `mode`: `prototype` or `production` (`docs/harness.md`, "Modes"). The gate runs the same checks in both; in both the Stop hook keeps the turn open while the gate is red, and after 4 identical blocks in a row it lets the turn go with a warning to the human.

- **prototype:** the gate accepts fewer tests and a changed digest by itself; a protected file outside the core passes without the reviewer. Each such change is journaled in `docs/gate-changes.md`. `/feature`, `/perf-check`, `/capture`, `/review` run when the human asks; test first only for game rules.
- **production:** every gate change is the gate reviewer's or the human's; `docs/flow.md` applies in full.
- The mode is the human's. Fewer tests and changed digests are accepted for code thrown away on purpose, never to get past a red gate.

## Autonomy

`harness.json` → `autonomy`: `ask` or `full` (`docs/harness.md`, "Autonomy"). With `full` shell commands and edits inside the project run without a permission prompt. Nothing else changes: the hook denies what it denied, the gate is the same, the human's decisions still go to the queue. Do not treat the missing prompt as approval of a risky command: outside the project, destructive, or reaching the network — do it only when the task needs it. The setting is the human's.

## Stack

- Godot 4.7.1 without .NET, strict GDScript. Godot runs only through `tools/`: they hold the timeout, the queue and the log parsing.
- The project's paths (the Godot folder, the game code, heavy folders, the binary) are set in `harness.json`.
- The 4.7 reference and pitfalls — `docs/godot47.md`. Do not write API from memory of Godot 3.
- The Python harness runs as `tools/py tools/<script>.py` (the venv is `tools/.venv`: Python 3.10+ and Pillow).

## Commands

| What | Command |
|---|---|
| Fast gate (the same as in the Stop hook and pre-commit) | `tools/py tools/gate.py --fast` |
| Full gate (end of a feature, before a version) | `tools/py tools/gate.py --full` |
| Check one file | `tools/py tools/check_file.py <path>` |
| A harness scenario without a window | `tools/py tools/godot.py run --marker "HARNESS RESULT:" -- --fixed-fps 60 -- --scenario=<name> --seed=1` |
| Perf under load (a window, about 30 s; the default scenario is `load_scenario` of `harness.json`) | `tools/py tools/perf.py` |
| Frames and a contact sheet | `tools/py tools/capture.py --scenario <name>` |
| Any Godot run | `tools/py tools/godot.py run [--window] -- <arguments>` |
| A version of the heavy files | `tools/py tools/snapshot.py create vX.Y_slug --note "…"` |
| Reference digests for new scenarios only (no question) | `tools/py tools/gate.py --accept-new-digests` |
| Decisions waiting for the human | `tools/py tools/approvals.py` |
| Gate reviewer self-test (a few minutes, the reviewer's quota) | `tools/py tools/gate_reviewer.py --self-test` |
| Tests of the harness itself (after changing `tools/`) | `tools/py -m unittest discover -s tools/tests` |

## Code invariants

The gate, the linter and the tests check them.

- **Strict typing everywhere.** Warnings are raised to Error. Write `var hp: int = data["hp"]`, not `int(data["hp"])`: the second is an error.
- **Randomness in game code only through `Rng`.** The file is set by `rng_owner` in `harness.json`. Global `randf()`, `randi()` and `randomize()` in `game_code_dir` are forbidden by the linter. Only this way does a seed reproduce a run.
  - Rules that must replay on any machine (the sim, bots, balance) use the integer API: `Rng.below(n)`, `Rng.range_int(lo, hi)`, `Rng.chance_bp(bp)` (10000 = 100%), `Rng.pick_index(size)`, and integer math. `randf()` and the other float helpers are for looks.
  - A system that must not shift the rules' numbers (a bot policy, cosmetics) draws from its own stream: `var bots := Rng.fork(STREAM_BOTS)`, kept in a variable.
  - The integer API and `fork` come with the `Rng` of harness 1.8+. A project installed earlier keeps its own `Rng` until the human moves it (`docs/harness.md`, "Installation").
- **Deterministic logic on a fixed tick.** Scenarios run with `--fixed-fps`, so the logic must not depend on real time or FPS.
- **Every system has `debug_state() -> Dictionary`** for the harness's JSON dump.
- **Scenes.**
  - Keep `.tscn` files small, build complex things in code.
  - Do not invent UIDs: write the path without `uid` in `ext_resource`.
  - Do not touch `.godot/` and `.import` files.
  - Do not put your own code in `res://addons`: the strict checks do not reach it.

## Where things are

| Path | What is there |
|---|---|
| `<godot_dir>/src/` | game code |
| `<godot_dir>/harness/` | the in-game harness; scenarios are in `harness/scenarios/` |
| `<godot_dir>/tests/unit/` and `<godot_dir>/tests/integration/` | GdUnit4 tests |
| `tools/` | the Python harness |
| `artifacts/` | logs, frames, measurements (not in git) |
| `versions/` | snapshots of the heavy files (not in git) |
| `docs/` | workflow, decisions, specs |

## Protected files

These are the gate, the hooks, the baselines and the thresholds:

- `harness.json`;
- the scripts `tools/{common,godot,gate,check_file,guard,lint_resources,perf,gate_reviewer,approvals}.py`;
- `tools/scenarios.json`, `tools/perf_thresholds.json`, `tools/log_allowlist.txt`;
- the gate reviewer's prompt and self-test: `tools/gate_reviewer.md`, `tools/gate_reviewer_fixtures.json`;
- the folders `tools/gate_fixtures/`, `tools/baselines/`, `tools/githooks/`;
- the launch chain: `tools/py`, `tools/precommit.py`, the GdUnit4 runner `<godot_dir>/addons/gdUnit4/`;
- `.claude/settings.json`;
- the journal `docs/gate-changes.md`;
- the harness core (`harness.gd`, `harness_scenario.gd`, `harness_perf.gd`, `check_all.gd`);
- the `[debug]` section of `project.godot` (through Bash `project.godot` is judged like a protected file: make the edit with Edit or Write).

In both modes the hook resolves symlinks, treats a Bash command on a directory as touching every protected file inside it (`mv tools x`, `rm -rf .claude`, `git checkout .`), and denies any agent write to `artifacts/gate/` — the gate's own verdict, caches, history and queue.

They are not weakened to get green, in either mode.

**prototype.** Only the core stays the human's and closed while the gate is red: `harness.json`, `.claude/settings.json`, `tools/githooks/`, `tools/py`, every Python script in `tools/` (existing or new), the gate reviewer's files, the GdUnit4 runner (`addons/gdUnit4/`), the journal `docs/gate-changes.md`, `check_all.gd`, `harness.gd`, `harness_scenario.gd`. A tightening passes silently, as in production. An edit of any other protected file passes at once, the gate red or green, and its whole diff is journaled. Through Bash such a file can only be deleted (`rm`, `git rm`, journaled); a write, a move or a restore from git is denied with "make the same change with Edit or Write". A new line in `log_allowlist.txt` goes to the human; removing one passes. Lowering strict warnings in `project.godot` and `harness.py install` are the human's in both modes.

**production.** While the gate is red, the hook forbids editing them. While it is green, the decision goes like this:

- **An edit that only tightens the gate passes without a question.** That is a new scenario or seed in `tools/scenarios.json`, a stricter threshold in `tools/perf_thresholds.json`, a new broken example in `tools/gate_fixtures/`. Baselines for new scenarios only are accepted by `gate.py --accept-new-digests`.
- **The protection mechanism, the settings and the baselines — the human only.** That is `guard.py`, `common.py`, the reviewer and its files, `approvals.py`, `harness.json`, `.claude/settings.json`, `tools/baselines/`, the journal. Changing an existing digest is the human's too: it is a decision on balance. `harness.py install` and removing or restoring a protected file are the human's too: their diff is unknown in advance. The hook does not let a Bash write to a protected file through: the same edit is made with Edit or Write.
- **Everything else goes to the gate reviewer** — Codex with a fixed prompt. The hook calls it, not the agent. The reviewer passes an edit that weakens no check and leaves the rest to the human. Everything it passes is journaled in `docs/gate-changes.md`, the human reads the journal at the end of a feature. If Codex gives no answer, the spare reviewer — Claude — judges the edit. Neither answered, or `"gate_reviewer": "off"` — the human decides.
- **The human's decision does not stop the work.** The hook denies the action and queues it with a number; the agent does the rest and lists what waits in its report. The human answers in the chat in Russian or English — "approve 1 3" / «одобряю 1 3» / `+ 1 3`, "reject 2" / `- 2`, or ahead of time, "approve ahead digests" / «одобряю заранее дайджесты». The agent repeats the approved action (`docs/harness.md`, "Human decisions").

## Prohibitions

- Do not install Godot-MCP, packs of dozens of skills or gdformat. The reasons are in `docs/why-not-mcp.md`.
- Paid generation (3D, images, sound through external APIs) runs only after a price estimate and the human's "yes".
- Do not bypass git hooks (`--no-verify`) and do not run Godot around `tools/`.
<!-- godot-harness:end -->

## Project invariants

<The rules of this game: the architecture of mass objects, the frame budget, the graphics style, style prohibitions and so on.>
