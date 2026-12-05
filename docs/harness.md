# godot-agent-harness: how the harness works

An agent harness for games built with Godot 4.7 and strict GDScript. It is meant for projects where an AI agent (Claude Code, sometimes Codex) writes almost all of the code, and the human is responsible for the idea, the taste and the acceptance.

The main idea: the scarce resource is not the agent's access to the engine but the honesty of the checks. So the harness solves three problems:

- **The lock.** The agent cannot end a turn on broken code and cannot weaken a check.
- **The eyes.** The agent gets facts about the running game — the log, JSON, numbers, frames — without Godot-MCP.
- **The memory.** Short rules, a reference of pitfalls and a decision log.

Why no MCP — in [why-not-mcp.md](why-not-mcp.md). The agent's workflow — in [flow.md](flow.md).

## Requirements

- Godot 4.7.x without .NET. The path to the binary is set in `harness.json` (`godot_bin`) or the `GODOT_BIN` variable. By default it is `/Applications/Godot.app/Contents/MacOS/Godot` on macOS, `godot` from PATH elsewhere.
- Python 3.10+. `tools/.venv` with Pillow is created during setup; only `capture.py` needs Pillow.
- git. For `/review` and the gate reviewer — Codex CLI (optional: Claude stands in for both).
- Claude Code: hooks and subagents. Codex gets the same gate through the git pre-commit.
- Tested on macOS. Linux should work (the same POSIX calls). Windows is not tested — see "Windows" below.

### Windows

Nothing here has run on Windows. What has a Windows branch, untried:

- the Godot run queue: `msvcrt.locking` of the lock file's first byte instead of `fcntl.flock` (`tools/godot.py`);
- a timeout kills Godot with `taskkill /F /T` instead of a POSIX process group;
- the venv's interpreter in `Scripts/python.exe` (`tools/py`, `tools/harness_setup.py`); setup starts the tools with Python itself, not through the shell script;
- the self-test copies `addons/` when a symlink is not allowed;
- `perf.py` skips the load-average warning (Windows has none);
- `guard.py` also stops a bare `godot*.exe` run as a command (on Windows only, so macOS and Linux keep the old rule).

What stays POSIX-only or unknown:

- a timeout kills Godot's tree with `taskkill /T`; if that fails, Godot's children may survive and hold the next run's queue (there is no Job Object). The log then says so, and keeps the output read before the kill;

- the hooks of `.claude/settings.json`, `tools/py` and `tools/githooks/pre-commit` are shell: they need Git Bash (Claude Code on Windows runs hooks through it; Git for Windows runs hooks in its `sh`). From cmd or PowerShell call `python tools/gate.py …` directly;
- the Bash guard parses POSIX shell and `/` paths: `C:\…` paths and PowerShell syntax are not recognised, so the heuristic protection from Bash is weaker there (the pre-commit gate stays);
- `snapshot.py` stores read-only files and hard links: NTFS supports both, deleting a read-only file there needs its attribute cleared — untried;
- there is no default Godot path: set `godot_bin` in `harness.json` (`Godot_v4.7.1-stable_win64.exe`);
- the determinism of the integer `Rng` relies on 64-bit wrapping and an arithmetic `>>`, verified on macOS arm64 only;
- `capture.py` (window on top, Movie Maker) and perf on D3D12 (the 4.6+ default on Windows) are unmeasured.

## Contents

```
<repo>/
├── harness.json            # project settings: mode, godot_dir, godot_bin, game_code_dir, rng_owner, heavy_dirs, max_commit_mb, load_scenario, gate_reviewer, human_decisions
├── AGENTS.md               # rules for Claude and Codex; the harness section between the godot-harness markers (they keep the former name)
├── CLAUDE.md               # @AGENTS.md + @docs/flow.md + a section for Claude only
├── .claude/
│   ├── settings.json       # PreToolUse/PostToolUse/UserPromptSubmit/Stop hooks, permissions, subagent cache
│   ├── settings.local.example.json  # an example of a personal narrowing of the global layer
│   ├── agents/             # explorer, visual-reviewer, reviewer
│   └── skills/             # feature, perf-check, capture, review, version
├── docs/
│   ├── flow.md             # the agent's mandatory workflow
│   ├── godot47.md          # Godot 4.7 reference and verified pitfalls
│   ├── decisions.md        # the project's decision log
│   ├── gate-changes.md     # the journal of gate changes that passed without the human (appears with the first one)
│   ├── harness.md          # this file
│   └── why-not-mcp.md
├── <godot_dir>/            # the Godot project (game/ by default)
│   ├── project.godot       # autoload Harness, strict warnings, the GdUnit4 plugin
│   ├── addons/gdUnit4/     # GdUnit4 6.2.2
│   ├── harness/            # the in-game harness + scenarios/
│   ├── src/core/rng.gd     # Rng — the only source of randomness: integer SplitMix64, streams fork(id)
│   └── tests/unit/
└── tools/                  # the Python harness (.gdignore: Godot does not see it)
    ├── py                  # runs scripts through tools/.venv
    ├── godot.py            # the single way to run Godot: timeout, queue, verdict from the log
    ├── gate.py             # the gate: --fast, --full, --self-test, the Stop hook protocol
    ├── guard.py            # PreToolUse: the ratchet and no Godot 3
    ├── gate_reviewer.py    # the gate reviewer (Codex, Claude as the spare): prompt gate_reviewer.md, self-test gate_reviewer_fixtures.json
    ├── approvals.py        # the human's decisions: the queue, the answer in the chat "approve N", one-time approvals
    ├── check_file.py       # PostToolUse: checks the edited file
    ├── lint_resources.py   # linter of .tscn/.tres/.gd
    ├── perf.py             # perf under load against a baseline
    ├── capture.py          # Movie Maker → a contact sheet
    ├── contact_sheet.py
    ├── snapshot.py         # versions of the heavy files vX.Y_slug
    ├── precommit.py, githooks/pre-commit
    ├── harness_setup.py    # setup and re-checking the installation
    ├── scenarios.json      # which scenarios --full runs
    ├── perf_thresholds.json
    ├── log_allowlist.txt   # harmless log lines, each with a reason
    ├── gate_fixtures/      # deliberately broken code for the self-test
    ├── tests/              # tests of the harness itself (Python unittest): the modes, the installer, the lock
    └── baselines/          # digests, test counts, perf (created in the project)
```

The service folders `artifacts/` (logs, frames, measurements) and `versions/` (snapshots) do not go into git and are marked with `.gdignore`.

## Modes

`"mode"` in `harness.json`: `"prototype"` or `"production"`.

- A new project (`harness.py new`) starts in prototype.
- `harness.py install` keeps a project's mode. A project without the key gets production — the gate it had — and the installer prints it: an upgrade never makes a living project's gate softer on its own.
- Any other value is a configuration error: the gate is red (exit 3) with the reason, and every tool works as production until the human fixes the file.

Both modes run the same checks: the Stop hook and `gate.py --fast` (lint, import, every script loaded, unit tests, orphan nodes), `gate.py --full` (+ all tests, scenarios, the windowed run, the self-test). In both the Stop hook keeps the turn open on red and lets it go after 4 identical blocks with a warning to the human. The difference is who accepts a change of the gate itself.

| Area | prototype | production |
|---|---|---|
| Stop hook, `gate.py --fast` | the same checks | the same checks |
| Fewer tests | the gate accepts, journals, stays green; a suite that failed or did not run keeps its count | red; `--accept-test-count` — the human: a suite that passed takes its new count, a failed or unrun one keeps the old |
| A changed or new digest (`--full`) | the gate accepts, journals, stays green | red; `--accept-digests` — the human, `--accept-new-digests` — no question |
| A digest scenario that left no digest | red | red (1.7.2 stored the empty digest on accept, and it then matched forever) |
| `--accept-digests`, `--accept-test-count`, `perf.py --allow-regression` | no question; the gate and `perf.py` journal what they accept | the human (the queue) |
| An edit of a protected file outside the core | passes without the reviewer, the gate red or green; the whole diff is journaled | closed on red; on green the gate reviewer or the human |
| An edit of the core | the human; closed on red | closed on red; on green the human (`HUMAN_ONLY`) or the gate reviewer |
| A symlink to a protected file, a Bash command on a directory that holds one | judged as the protected file itself | judged as the protected file itself |
| An agent write to `artifacts/gate/` (verdict, caches, history, queue) | denied | denied |
| `project.godot` through Bash | the human (or Edit/Write for a write) | the human (or Edit/Write for a write) |
| A new line in `log_allowlist.txt` (removing a line or rewording a reason passes) | the human; closed on red | the gate reviewer or the human |
| Deleting a protected file through Bash (`rm`, `git rm`) | outside the core: passes, journaled; the core: the human | the human |
| Moving, restoring or overwriting one through Bash (`mv`, `cp`, `git checkout`, `>`) | outside the core: denied — the same change through Edit/Write, so its diff is journaled; the core: the human | the human (a write: through Edit/Write) |
| A tightening (new scenario, stricter threshold, new broken example) | passes silently | passes silently |
| Lowering strict warnings in `project.godot`, `harness.py install` | the human | the human |
| The gate reviewer (Codex, Claude) | never called | by `gate_reviewer` |
| The workflow (`docs/flow.md`) | `/feature` on request, else 3–5 lines of intent; test first for game rules; scenarios for the core loop and on request; `/perf-check`, `/capture`, `/review` on request | `/feature` before every big feature; checks by the kind of change; `/review` at the end of a feature |
| The summary line | `GATE OK fast [prototype]: …` | `GATE OK fast [production]: …` |

**The core** (`CORE` in `tools/common.py`) is the protection itself and every piece of code that decides a verdict. Weakening one of them would let broken code through, so it stays the human's in prototype:

- `harness.json`, `.claude/settings.json`, `tools/githooks/`;
- the launch chain: `tools/py`, `tools/precommit.py`, the GdUnit4 runner `<godot_dir>/addons/gdUnit4/`;
- every Python script directly in `tools/`, existing or new: `common`, `guard`, `gate`, `godot`, `lint_resources`, `check_file`, `approvals`, `perf`, `capture`, `snapshot`, `harness_setup`… The gate and the hooks run them, and a new `tools/json.py` would shadow a module they import;
- the gate reviewer: `tools/gate_reviewer.py`, `tools/gate_reviewer.md`, `tools/gate_reviewer_fixtures.json`;
- the journal `docs/gate-changes.md`;
- `<godot_dir>/harness/check_all.gd`, `harness.gd`, `harness_scenario.gd` — loading every script, running a scenario, its verdict and its digest.

Outside the core, in prototype passing with a journal entry: `tools/scenarios.json`, `tools/perf_thresholds.json`, `tools/gate_fixtures/`, `tools/baselines/`, `harness_perf.gd`, and removals from `tools/log_allowlist.txt`. A Bash deletion of one is journaled with its git object id (`git show <id>` brings it back) or, for a file not in git, its content. A new allowlist line stays the human's: one line that `search()`es a real message (`Division by zero`, `Identifier .* not declared`, a lookahead) blinds the gate, and no rule tells it from a harmless one — a list of known errors was tried and bypassed in review.

**The journal** is `docs/gate-changes.md`, in git:

- a digest change is a decision on balance, so it travels with the commit that caused it and stays in the history;
- `/review` sees the new entries in the diff, the human reads them at the end of a feature and before switching to production;
- it is the same file where the gate reviewer journals in production, so there is one place to read;
- a prototype entry holds the whole diff, never cut. Like the reviewer's, it is written by the PreToolUse hook, before the edit lands: an edit that then fails still leaves its entry;
- an entry is one append, written before the new baseline: if the journal cannot be written, the change is not accepted (the step turns red, the edit is denied).

`artifacts/gate/` was rejected: it is not in git, it is lost with the machine, and nobody sees it in a review. The price: in a busy prototype the file grows, one short entry per change.

### Switching to production

The human's decision: `harness.json` is the core.

1. Read the prototype entries of `docs/gate-changes.md`. Put back what the prototype weakened and still matters: removed scenarios, seeds and broken examples, loosened thresholds, broad allowlist lines.
2. Set `"mode": "production"` in `harness.json` (yourself, or approve the agent's edit).
3. `tools/py tools/gate.py --accept-digests` — the digests of today's game become the reference (a window opens).
4. `tools/py tools/perf.py --repeat 3 --accept` — this machine's perf baseline. If the game has its own load scenario, set it in `load_scenario` first.
5. The gate reviewer: `"gate_reviewer": "codex"` (or `"claude"`), the CLI installed, and once `tools/py tools/gate_reviewer.py --self-test`.
6. From then on `/feature` comes before every big feature, and `docs/flow.md` applies in full.

Back to prototype — the same edit of `harness.json`, nothing more.

**What the hook cannot see.** The protection from Bash reads the command, not what it will do: a script the agent writes and then runs (`python3 my_tool.py`) can still write a gate file. The git pre-commit gate stands behind it, and every tools/*.py, new ones included, is the core in prototype; in production a new `tools/*.py` is not protected, as in 1.7.2. There is no helper command: the steps are a few commands, the human runs most of them anyway, and a script that edits `harness.json` and accepts baselines would itself be the human's decision.

## Autonomy

`"autonomy"` in `harness.json`: `"ask"` (the default) or `"full"`. It is about Claude Code's permission prompts, not about the gate: the checks, the Stop hook and `guard.py` are the same in both.

| | ask | full |
|---|---|---|
| A shell command outside `tools/py tools/*` and the listed git commands | Claude Code asks, as its permission mode says | runs without a prompt (`Bash` in `permissions.allow`) |
| An edit of a file inside the project | asks, unless the session runs in `acceptEdits` | runs without a prompt (`Edit(./**)`) |
| An edit of a file outside the project | asks | asks |
| `git push` | asks | asks (`permissions.ask` wins over `allow`) |
| Protected files, `--no-verify`, Godot around `tools/`, writes to `artifacts/gate/` | `guard.py` denies or queues | `guard.py` denies or queues — a hook's denial wins over an allow rule |
| A decision that is the human's | the queue (`human_decisions`) | the queue |

- **Why it exists.** An unattended session stops at the first prompt nobody answers. With `"full"` it does not ask; what keeps it honest is the same as before — the hook and the gate.
- **What you give up.** Nobody looks at a shell command before it runs. `guard.py` knows the harness's own boundary (the gate, the hooks, the baselines); it does not know that `rm -rf` of a sibling folder or a `curl` to the network is unwanted. Use `"full"` on a machine and in a repository where that is acceptable.
- **How to switch.** Edit `harness.json` and run `python3 harness.py install <repo>`: the installer puts the two rules into `.claude/settings.json` or takes them out, and prints which. Both files are the human's (the core), so an agent cannot grant itself this. Restart Claude Code in the project afterwards.
- A project without the key is `"ask"`; a new project (`harness.py new`) starts with `"ask"`. An unknown value changes no permission and is reported by the installer.
- Claude Code reads project permissions only after the folder's trust dialog was accepted once, in an interactive session.

## Components

### The gate — `tools/gate.py`

| Mode | What it does | Time* |
|---|---|---|
| `--fast` | linter and scenario coverage → import (only when new `class_name`s or assets appeared) → loading every script and scene in one run (`harness/check_all.gd`) → unit tests `tests/unit`. Unchanged — instantly from the cache | ~6 s |
| `--full` | `--fast` + all tests + the scenarios of `scenarios.json` without a window, digests compared (in prototype a changed one is accepted and journaled) + a windowed run + the self-test | ~15 s |
| `--self-test` | deliberately broken examples from `gate_fixtures/` in a temporary copy of the project; each must turn its stage red | ~7 s |
| `--accept-digests`, `--accept-test-count` | accept new baselines; the human confirms (in prototype no question) | — |
| `--accept-new-digests` | store baselines only for scenarios that have none; a changed digest stays red. It only tightens the gate, so no question | as `--full` |

\* Measured on an empty project, on an M1 Max.

Properties of the gate:

- **The verdict comes from the log.** Godot exits 0 on parse errors, and `load()` of a broken script does not return `null`. So the verdict is read from the log, and every run must print a marker line.
- **Tests.** The result comes from GdUnit4's JUnit XML. Zero tests is red. The number of tests cannot quietly drop (`tools/baselines/test_counts.json`): in production a drop is red, in prototype it is accepted and journaled, and the summary line says so (`11 tests (3 fewer: accepted, journaled)`).
- **Orphan nodes.** A test that passed but left a node outside the tree is red. GdUnit only warns about such nodes (exit code 101, nothing in JUnit), so the gate reads the warning from the log and names the test.
- **Scenario coverage.** The list comes from the files, not only from `scenarios.json`. Every file in `harness/scenarios/` must be in `scenarios.json` (`headless` or `window`), in the self-test's `failing_scenarios` or in `not_in_gate` with a reason. Otherwise the linter turns red: a scenario someone forgot to list would silently never run. A `not_in_gate` entry without a reason or without a file is red too.
- **The mode in the summary line:** `GATE OK fast [prototype]: …`, `GATE FAIL full [production] — …`. `harness.json` is part of the fast cache's fingerprint: after a mode switch the gate runs again.
- **Exit codes:** 0 — green, 1 — red, 3 — an infrastructure failure or an unknown `mode` in `harness.json`.
- **History.** Every run is appended to `artifacts/gate/history.jsonl`.
- **The Stop hook mode (`--hook=stop`).** Exit code 2 blocks the turn. After 4 identical blocks in a row the gate lets the turn go and warns the human, so the agent does not burn its limit in a loop.

### Claude Code hooks

| Event | Script | What it does |
|---|---|---|
| PreToolUse (Edit, Write, Bash) | `guard.py` | Protected files: while the gate is red — `deny` (the ratchet), while green — by the "Gate reviewer" section below. Godot 3 tokens in new `.gd` content — `deny` with the replacement. `--no-verify`, changing `core.hooksPath` and the bare Godot binary are forbidden. A Bash write to a protected file — `deny` with a hint to make the same edit with Edit/Write. Accepting baselines, `harness.py install`, removing or restoring a protected file — the human's decision ("Human decisions" section). Paths follow the command's working directory and its `cd`s: another repository's files are not protected, and `open()` without a write mode is a read |
| UserPromptSubmit | `approvals.py --hook=prompt` | Reads the human's answer in Russian or English: "approve 1 3" or `+ 1 3`, "approve all", "reject 2" or `- 2`, "approve ahead …" (and «одобряю 1 3», «одобряю всё», «отклоняю 2», «одобряю заранее …»). Grants one-time approvals |
| PostToolUse (Edit, Write) | `check_file.py` | The linter and `--check-only` of the edited file, about 0.5 s; with a new `class_name`, an import first |
| Stop | `gate.py --fast --hook=stop` | Does not let the turn end while the gate is red. While it is green, shows the human the queue of waiting decisions, blocking nothing |

The protected files are listed in `PROTECTED` in `tools/common.py` and repeated in `AGENTS.md`; the core of the prototype mode is `CORE` there. In the prototype mode the hooks treat the core as below and let the rest pass with a journal entry ("Modes").

The ratchet holds a direction, not a file. An edit (Edit/Write) that only tightens the gate passes silently whatever the colour of the gate:

- `tools/scenarios.json` — scenarios or seeds added, `digest` switched on; every earlier entry in place with the same `args`. A new scenario's baseline is accepted by `gate.py --accept-new-digests`, also without a question.
- `tools/perf_thresholds.json` — `regression_pct` or `p99_warn_pct` lower, `floor_fps` higher.
- `tools/gate_fixtures/fixtures.json` — only examples or failing scenarios added, the earlier ones unchanged.
- A new file in `tools/gate_fixtures/` (a Write of a file that did not exist) — one more deliberately broken example.

### The gate reviewer — `tools/gate_reviewer.py`

In the production mode an edit of a protected file that does not only tighten the gate, while the gate is green, is decided like this (in prototype the reviewer is never called: "Modes"):

| What is edited | Who decides |
|---|---|
| `HUMAN_ONLY` in `tools/common.py`: `guard.py`, `common.py`, `approvals.py`, the reviewer with its prompt and self-test, `harness.json`, `.claude/settings.json`, `tools/baselines/`, the journal `docs/gate-changes.md` | the human — otherwise the agent could switch its reviewer off through the reviewer |
| removing or restoring a protected file through Bash, `harness.py install`, accepting baselines other than `--accept-new-digests` | the human — the diff is unknown in advance, and a digest change is a decision on balance |
| other protected files through Edit/Write | the gate reviewer |

- **The hook calls the reviewer, not the agent.** `guard.py` computes the file's text after the edit itself and calls `codex exec -s read-only --ephemeral` with the fixed prompt `tools/gate_reviewer.md`. The prompt is protected. The reviewer sees the diff, the repository and the project's rules, but not the agent's reasoning. Codex is a model of another vendor; its blind spots do not match the agent's.
- **The answer follows a JSON schema:** `allow` or `human` with a reason. The reviewer cannot deny; denials are the hook's deterministic rules.
  - `allow` → `permissionDecision: allow`, the edit is journaled in `docs/gate-changes.md` with the reason and the diff.
  - `human` → the human's decision (section below) with the reviewer's reason.
  - If Codex is not installed, crashed, answered off the schema or is silent for over 90 s, the spare reviewer — Claude (`claude -p`: read-only tools, no hooks, no project settings, no MCP) — judges the same edit with the same prompt. A real `human` from the first reviewer is final: the spare one is asked only when the first gave no answer. Neither answered — the human decides.
  - The human also decides on a diff over 300 lines and with `"gate_reviewer": "off"` in `harness.json`. `"gate_reviewer": "claude"` puts Claude first and Codex as the spare. Codex is first by default: Claude makes the edits, and a model of another vendor has other blind spots and its own quota.
- **Cost:** 6–17 s per edit and Codex quota; the spare Claude — 4–11 s and Claude quota. The hook timeout in `.claude/settings.json` is 200 s. Other tool calls do not wait for the reviewer.
- **The human reads the journal** at the end of a feature, together with `/review`. Every reviewer call, `human` answers included, goes to `artifacts/gate/reviewer.jsonl`.
- **Self-test:** `tools/py tools/gate_reviewer.py --self-test`, with `--reviewer codex|claude` — one reviewer alone. The cases of `tools/gate_reviewer_fixtures.json` are applied to the project's real files. Every weakening must go to the human, otherwise exit code 1. A harmless edit left to the human is only a warning. Run it after editing the prompt or the cases and at the monthly review (`docs/flow.md`, section 8).

### Human decisions — `tools/approvals.py`

A decision that stays with the human does not stop the work (`"human_decisions": "defer"` in `harness.json`, the default). A modal question would hang while the human is away.

1. The hook denies the action and queues it in `artifacts/gate/pending.json`: the number, the reason, the diff or the command. A readable copy — `artifacts/gate/pending.md`. Repeating the same action gets the same number.
2. The agent does not wait and does not work around it: it does the rest of the work and lists what waits in its report.
3. The Stop hook shows the human the queue at the end of the turn. This message blocks nothing.
4. The human answers in the chat, in Russian or English, the two may mix:
   - "approve 1 3" / «одобряю 1 3» / `+ 1 3` (also `#1, #3`, `1-3`, `1 and 3`, `1 и 3`, `+1,3`), "approve all" / «одобряю всё» / `+ all`, "approve all except 2" / «одобряю всё, кроме 2», "reject 2" / «отклоняю 2» / `- 2`;
   - before leaving, ahead of time: "approve ahead digests, install" / «одобряю заранее дайджесты, установку». Digests, the test count, a perf regression and installing the harness can be approved so — once each, for 24 hours. A file edit cannot be approved ahead: its diff is not known yet.

   The verb starts the first line in any form (approve, approved, одобряю, одобрить; reject, отклоняю) or as a sign (`+` approves, `-` or `−` rejects), after an optional "yes"/«да»/"ok"; right after it come the numbers, "all"/«всё» or "ahead"/«заранее». After a word verb anything else ends the list, so prose that merely starts with the verb («одобряю такой подход, 2 пункта») approves nothing. After a sign the line must hold nothing but the answer, so a list item («- 2 врага быстрее», «+1 к урону») is not one; a dash opening a line («— одобряю 1») is prose, not a sign.
5. The UserPromptSubmit hook reads the answer, and only the human's messages reach it. An approval is a one-time token bound to the action: to the file and its whole text after the edit, or to the kind of command. The agent repeats the action, the hook finds the token and lets the action through once.

- Only the hooks write the queue and the approvals. `guard.py` lets the agent neither edit them nor call the approvals hook. The queue can be viewed: `tools/py tools/approvals.py`.
- `"human_decisions": "ask"` brings back the modal question.
- A limitation: forbidding a forged approval through Bash is heuristic, like all protection from Bash. The pre-commit gate stands behind it.

### The in-game harness — `<godot_dir>/harness/`

The `Harness` autoload does nothing without the `--scenario` flag and in a release build. The flags go after `--`:

- `--scenario=<name>` (the file `harness/scenarios/<name>.gd`), `--seed`;
- `--ticks` or `--seconds`;
- `--state-out=<json>`, `--perf-out=<json>`;
- plus the scenario's own flags (`options.get_int(...)`).

How the harness works:

1. Seeds `Rng` and replaces the main scene with the scenario.
2. Ticks the physics.
3. Prints `HARNESS RESULT: PASS|FAIL …` at the end.

How to write a scenario — in [godot47.md](godot47.md#harness-writing-a-scenario). Rules:

- A scenario without `expect()` fails.
- A scenario whose simulation stands still fails.
- A new scenario goes into `tools/scenarios.json` right away, and when the gate cannot run it (heavy assets not in git, perf only) — into `not_in_gate` with the reason.
- The digest (`digest_source()`) must match for the same seed.

Scenarios included:

| Scenario | Purpose |
|---|---|
| `smoke_boot` | starts the project's main scene and lets it run |
| `perf_probe` | a load probe: N capsules on a MultiMesh; checks the perf and capture pipelines until the project has its own load scene |
| `selftest_frozen` | a self-test fixture: must fail |

### Perf — `tools/perf.py`

- Runs in a window without vsync.
- The default scenario is `load_scenario` of `harness.json`, `perf_probe` in the template. It is also `capture.py`'s default scenario.
- Load steps (`--steps=300,600,1000,…`), the warm-up is not counted.
- Metrics per step: frame p50/p95/p99, draw calls, time per system (`perf_system()`).
- For information only, no verdict: the longest frame (`frame_max`) and the number of stalls (`stalls`, a frame longer than three medians of the step). Percentiles hide one-off spikes — pathfinding, loading, garbage collection — and the player sees them.
- Thresholds in `perf_thresholds.json`:
  - a p95 regression at the `gate_step` step beyond `regression_pct` — red;
  - FPS below `floor_fps` at the steps up to `gate_step` — red;
  - an improvement beyond `improvement_pct` — updating the baseline is proposed.
- Each machine has its own baseline (`tools/baselines/perf/<machine>__<scenario>.json`). The numbers are relative: if the development machine is not the target hardware, absolute targets are measured on the target.
- The machine name is `HARNESS_MACHINE_ID` when the variable is set. Otherwise on macOS it is `LocalHostName` (`scutil`): the network hostname there depends on DHCP and VPN and can become an IP address. On other systems — the hostname.
- `--accept` does not accept a regression without `--allow-regression`, and the human confirms that flag.
- GPU time on Metal (Godot 4.7.1) is always 0, so the verdict is built on frame time.

### The eyes — `tools/capture.py` and `visual-reviewer`

- Movie Maker (`--write-movie`, `--fixed-fps`) gives the same frames on every run.
- Frames are written at the `--resolution` size (1280×720 by default), the window opens on top of the others.
  - A temporary `<godot_dir>/override.cfg` sets the size. The project's own `override.cfg` is kept.
  - A series of identical frames a second or longer is reported as a warning and goes into `summary.json` (`frozen`). A short pause at the start of a scenario is normal: nobody has entered the frame yet.
  - Why so — `docs/godot47.md`, section "Running the engine".
- The sheet gets evenly picked frames and the frames marked with `mark("label")`.
- The sheet is a JPEG of 4×320×180. The main agent sees only the path and the summary; a subagent looks at the sheet itself against a brief (`/capture`).

### Versions — `tools/snapshot.py`

- Heavy folders (`heavy_dirs`) are not in git.
- `create vMAJOR.MINOR_slug`:
  1. needs a clean tree and a green `--full`;
  2. sets a git tag;
  3. puts the files into a content-addressed store (`versions/.store`) and the snapshot as hard links — space goes only to changes.
- `list` shows the versions; `restore <name> [--to DIR]` gets the files back.
- The git pre-commit keeps out files over `max_commit_mb`.

### Rules, subagents, skills

- `AGENTS.md` (shared by Claude and Codex) and `docs/flow.md` load into every session through `CLAUDE.md`.
- The subagents only read: `explorer`, `visual-reviewer`, `reviewer`.
- Skills are called only by name (`disable-model-invocation`):

| Skill | What it does |
|---|---|
| `/feature` | interview and spec (in prototype — when the human asks) |
| `/perf-check` | perf measurement |
| `/capture` | capturing frames and their review |
| `/review` | Codex reviews the diff read-only |
| `/version` | a milestone |

## Installation

A new project:

```bash
python3 /path/to/godot-agent-harness/harness.py new ~/Projects/my-game --name "My Game"
```

The script copies the template, sets the name, creates the venv, git and the pre-commit, runs the self-test and the fast gate and makes the first commit. The project starts in the prototype mode ("Modes").

An existing project (or upgrading the harness):

```bash
python3 /path/to/godot-agent-harness/harness.py install ~/Projects/old-game --godot-dir game   # or --godot-dir . if project.godot is at the root
```

How `install` treats the files:

| Files | What happens |
|---|---|
| Harness files | overwritten |
| Project files (`scenarios.json`, thresholds, `decisions.md`, GdUnit4, `Rng`) | created only when missing |
| `AGENTS.md` and `CLAUDE.md` | the section between the `<!-- godot-harness:start/end -->` markers is replaced or added. The markers keep the harness's former name, godot-harness, so projects installed before the rename upgrade as usual |
| `docs/godot47.md` | the section between the markers is replaced, the project's pitfalls below it stay. In a file without markers (harness before 1.3.1) the lines no template version ever had move to the project's pitfalls — the installer says how many |
| `.claude/settings.json` | hooks and permissions are added to the existing ones |
| `project.godot` | the setup adds the autoload, the strict warnings (never lowering them) and the GdUnit4 plugin |
| `harness.json` | created with an empty `heavy_dirs`: which folders to keep out of git is your call (a new project gets `art/` and `game/assets/` by default). If the file exists, `harness_version` is updated and the keys of the new version are added with their defaults. The project's values do not change. `mode`: kept if present; missing — `production`, and the installer prints it |
| `Rng` and `tests/unit/test_rng.gd` | created only when the project has no `Rng`: a project's own `Rng` stays, so an upgrade changes no digest. Moving to the integer `Rng` is a manual step: copy both files from the template; every digest changes, the human accepts them |

Nothing is committed — look at the diff. Old code will almost surely fail strict typing: the gate gives a list, and that is the first piece of work.

After installing:

1. `tools/py tools/gate.py --accept-new-digests` — the reference digests (a window opens). In prototype `gate.py --full` stores them by itself.
2. `tools/py tools/perf.py --repeat 3 --accept` — the perf baseline of this machine. In prototype — when `/perf-check` is first needed.
3. Fill in the header of `AGENTS.md` and the "Project invariants" section, and the project's decisions in `docs/decisions.md`.
4. If Claude Code's global layer is overloaded (plugins, rules, hundreds of skills), copy `.claude/settings.local.example.json` to `.claude/settings.local.json` and put in your own.
5. Restart Claude Code in the project folder so it picks up the hooks and `CLAUDE.md`. `/hooks` shows the hooks.

Re-checking the installation: `python3 tools/harness_setup.py` (it can run any number of times).

## Per project

| What | Where |
|---|---|
| The Godot project folder, the game code, `Rng`, heavy folders, the commit limit | `harness.json` |
| Which scenarios `--full` runs and what the digest compares | `tools/scenarios.json` |
| The project's load scenario | your own scenario with the `--steps/--step-seconds/--warmup-seconds` flags and `perf_step()`; its name goes into `load_scenario` of `harness.json` |
| Perf tolerances | `tools/perf_thresholds.json` |
| Harmless log lines | `tools/log_allowlist.txt` (each with a reason) |
| A new linter rule | `tools/lint_resources.py` + a fixture in `tools/gate_fixtures/` (a rule without a fixture does not count as checked) |
| Godot pitfalls | the project's section at the end of `docs/godot47.md`, below the markers (`install` does not touch it). A pitfall of Godot itself — also into the godot-agent-harness template |

All these files except `docs/godot47.md` are protected. An edit that only tightens the gate is passed by the hook itself; only the human edits `harness.json`; the rest is decided by the gate reviewer or the human ("Gate reviewer" section). In prototype everything here outside the core passes with a journal entry ("Modes").

## Changing the harness

The template is where the harness changes; `harness.py install` carries it into projects. Before a version:

- `tools/py -m unittest discover -s tools/tests` — the tests of the harness itself: the modes (digests, test counts, protected files, the core, the allowlist, Bash deletes and restores, an unknown mode, perf regressions), production answering exactly as 1.7.2 (in the template's git history), the installer's mode, the run queue lock. Throwaway projects, no Godot, no reviewer quota; a few seconds.
- `tools/py tools/gate.py --full` and `--self-test` in both modes (switch `mode` in the template's `harness.json` for the run).
- After editing the reviewer's prompt or cases — `tools/py tools/gate_reviewer.py --self-test`.

## What is deliberately not here

- Godot-MCP, an LSP bridge, gdformat, packs of dozens of skills, process frameworks.
- Pixel comparison against reference screenshots: for stylized graphics, particles and crowds it is brittle.
- Parallel writers and "studios" of agents.

The reasons are in [why-not-mcp.md](why-not-mcp.md) and in `docs/decisions.md` (the section of decisions inherited from the harness).
