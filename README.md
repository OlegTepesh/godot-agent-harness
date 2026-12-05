# godot-agent-harness

**English** | [Русский](README.ru.md)

**An agent harness for Godot: the AI agent plans each feature, proves it in the running game and keeps it fast under load — and can't say "done" on broken code or weaken the checks.**

Built for **Godot 4.7 and strict GDScript** projects where an AI agent (Claude Code, Codex) writes almost all of the code and the human owns the idea, the taste and the acceptance.

## The problem

Give an agent a Godot project and it will:

- say "done" on code that does not even parse — Godot exits **0** on parse errors, and `load()` of a broken script does not return `null`;
- "fix" a red test by weakening the test, the threshold or the check;
- drown its context in screenshots and scene trees when it works through an MCP;
- quietly break behaviour that no test pins down;
- jump into code without asking what the feature should be, and build the wrong thing;
- never look at the game: a T-pose or the default pink material passes for "done";
- make the game slower with every feature, unnoticed until there are a thousand enemies on screen.

godot-agent-harness answers each of these: the lock with mechanisms, not with polite lines in a prompt, and the rest with a workflow built for making games.

## What you get

- 🔒 **A gate the agent cannot get around.** The Stop hook does not let the turn end while the gate is red. The gate's own files are locked while it is red (the ratchet), and an edit of a check while it is green is judged by **a model of another vendor** that the hook calls — the agent can neither skip it nor talk it round.
- 🧪 **Checks that cannot lie.** The verdict comes from the log, never from the exit code; every check prints a marker line or counts as crashed. Zero tests, a scenario without `expect()`, a frozen simulation, an orphan node, a scenario nobody runs — all red.
- 🧷 **A gate that is tested itself.** 14 deliberately broken examples must turn red on every full run. A check nobody has seen fail is not counted as a check.
- 👀 **Eyes without MCP.** In-game scenarios with `--scenario/--seed`, a JSON of the state, a determinism digest, perf in load steps against this machine's baseline, Movie Maker frames on a contact sheet that a subagent reviews. The agent's context gets one summary line.
- 🌙 **The work does not wait for you.** What only the human decides — accepting digests, installing the harness, editing the protection — goes into a queue instead of a modal question. The agent finishes the rest; you answer at the end of the turn with `+ 1 3`, "approve all" or «одобряю всё, кроме 2» — Russian or English.
- 🎮 **A game-dev workflow, not only a lock.** A spec interview before every feature, game rules test-first, scenarios that prove the system worked, perf in load steps, a visual review of frames, a decision log — see below.
- 🤝 **One gate for everyone.** The same gate runs in git pre-commit, so Codex and the human pass exactly what Claude Code passes.
- ⚡ **Prototype first, production later.** A new game starts in the prototype mode: the same checks, but no interview before every feature and no human on every gate change — the gate accepts them and journals each. Production brings the human back before release.

## How it helps build the game

The lock keeps broken code out. The workflow makes the agent build the right thing, the way a careful game developer would:

1. **Plan the feature before the code.** In production `/feature` makes the agent interview you, 2–4 questions at a time with a recommendation: the rules and the numbers, the edge cases, what the player sees, what touches other systems, what is out of scope. The answer is `docs/specs/<feature>.md` with acceptance criteria, the tests and a scenario. The code is written in a fresh session from that spec, so nothing is guessed halfway. A prototype skips the interview unless you ask: 3–5 lines of intent are enough.
2. **Game rules test-first.** Damage, drops, progression, the economy — any formula starts as a GdUnit4 test that the agent shows red, and only then implements.
3. **Prove it in the running game.** A whole system — spawning, combat, pickup, screen transitions — gets a harness scenario that must prove it worked: someone was killed, something was picked up, the character moved. "No errors" is not proof. Scenarios can drive the game the way a player does: in the game it was proven on, bots steer with eight WASD directions and a reaction time.
4. **Balance under control.** The logic runs on a fixed tick and all randomness goes through one seeded `Rng` — an integer SplitMix64 with independent streams: one seed gives one run and its digest, the numbers are not the engine's (verified on macOS arm64 only), and bots never shift the rules' numbers. When balance changes, the digest changes: in production accepting it is your decision, in a prototype the gate accepts it and writes it down.
5. **Hold the frame rate as the game grows.** A change that touches load — mass objects, spawning, physics, rendering, shaders — runs `/perf-check`: load in steps (say 300 and 1000 enemies), p95/p99, stalls, time per system, against this machine's baseline. A regression is red before it is merged.
6. **Look at the game.** A visible change runs `/capture`: deterministic frames on a contact sheet, reviewed by a subagent against a brief that names what a problem could pass for — a T-pose instead of an animation, the default pink material, everything in one point. Taste stays with you.
7. **Do not repeat mistakes.** A reference of Godot 4.4–4.7 pitfalls verified on a live engine, a decision log with what was rejected and why, and a rule: a mistake fixed twice is turned into a linter or hook rule proposed to you, not a line in a prompt.
8. **Finish like a team.** At the end of a feature: the full gate, a review of the diff by a model of another vendor, you play the game, the decisions are written down, dead code is deleted. A playable milestone gets a version: a git tag plus a deduplicated snapshot of the heavy art.

## What the agent sees

The turn cannot end on red, and the reason is precise. For example, a test that leaked a node:

```text
GATE FAIL fast [production] — 6.1 s
✓ lint: lint
✓ import: import not needed
✓ check: 131 files loaded
✗ tests:unit: 277 tests
    orphan_test::test_leaks_node: 1 orphan node(s) — a node was left outside the tree and never freed. In a test: auto_free(…) or free(); if game code creates it, it is a leak

The turn is not over: the gate is red. Fix the cause in the code (not the gate, the tests or the thresholds) and end the turn again.
```

Green is one line:

```text
GATE OK fast [production]: lint, import not needed, 131 files loaded, 277 tests — 4.6 s
```

A decision that is yours waits for you instead of freezing the session:

```text
Waiting for your decision (1):
  #1 — accept changed digests (--accept-digests)
Diffs and reasons: artifacts/gate/pending.md. Answer "+ 1" (approve), "- 1" (reject) or "+ all"; words work too, in Russian or English.
```

## Compared to developing through Godot-MCP

| | Through Godot-MCP | godot-agent-harness |
|---|---|---|
| Forces the work to completion | No: the agent can still say "done" on broken code | Yes: the turn does not end while the gate is red |
| Strict GDScript | gda headless, godot-mcp-runtime and haxqer do not compile | Written in the same strict GDScript, checked by the same gate |
| Context use | Screenshots and scene trees pile up (one session reached 1.2 M tokens) | One summary line; logs and frames stay in files |
| Reproducibility | "The agent poked at the game" — different every time | One seed — one run; a digest catches a behaviour change |
| Perf | No gate like "p95 at N objects" | Load steps, a baseline, a "worse/better" verdict by system |
| An open editor | Needed most of the time | Not needed |
| Codex | Claude's hooks do not apply | The same gate in pre-commit |

Details and the honest counter-arguments — in [docs/why-not-mcp.md](docs/why-not-mcp.md).

## Measured

| What | Result |
|---|---|
| Fast gate on a real game (131 scripts and scenes, 277 unit tests) | 4.6–7.7 s, instant when nothing changed |
| Full gate on the same game (315 tests, 11 scenarios, 17 seeded runs, 10 scenarios with digests, a windowed run, the self-test) | about 4 min |
| Full gate on an empty project | about 13 s |
| Gate self-test | 14 of 14 broken examples caught |
| Gate reviewer self-test | Codex 12/12, Claude 12/12: every one of the 9 weakenings went to the human, the 3 harmless edits passed; 4–17 s per edit |
| The only MCP-vs-harness measurement, one task | 11% of the weekly limit and 27 min through MCP, 2% and 3 min without it |

It is proven on a real game: a survivors-like with a horde of up to 1000 enemies, a boss, bots that play like a human, and a toon-3D heroine.

## Prototype and production

`"mode"` in `harness.json`. The checks are the same in both modes; in both the Stop hook keeps the turn open on red (after 4 identical blocks it lets go and warns you). What changes is the ceremony around them:

| | prototype | production |
|---|---|---|
| Before a feature | 3–5 lines of intent; `/feature` when you ask | `/feature`: an interview and a spec |
| Fewer tests, a changed scenario digest | the gate accepts them and journals each in `docs/gate-changes.md` | red until you accept |
| Edits of gate files (scenarios, thresholds, broken examples, baselines…) | pass at once, the whole diff journaled | the gate reviewer (Codex) or you |
| A new line in the log allowlist | you | the gate reviewer (Codex) or you |
| The core of the protection (every `tools/*.py`, `tools/py`, the GdUnit4 runner, the scenario harness, hooks, settings, `harness.json`, the journal) | you; closed while the gate is red | the protection, settings and journal — you, the gate's code — the reviewer or you; closed while the gate is red |
| `/perf-check`, `/capture`, `/review` | when you ask | by the kind of change |
| The summary line | `GATE OK fast [prototype]: …` | `GATE OK fast [production]: …` |

Switching is yours, an edit of `harness.json`. Before a release: read the journal, set `"mode": "production"`, accept today's digests and the perf baseline, turn the reviewer on — [docs/harness.md](docs/harness.md#switching-to-production).

## Unattended sessions

`"autonomy": "full"` in `harness.json`, then `python3 harness.py install <repo>`: shell commands and edits inside the project stop asking for permission, so a long session does not hang on a prompt overnight. The gate, the Stop hook and `guard.py` judge exactly as before; `git push` and edits outside the project still ask. The default is `"ask"`. What you give up and how it works — [docs/harness.md](docs/harness.md#autonomy).

## Quick start

```bash
# a new project — starts in the prototype mode
python3 harness.py new ~/Projects/my-game --name "My Game"

# an existing project, or upgrading the harness — keeps its mode; without one it gets production, and says so
python3 harness.py install ~/Projects/old-game --godot-dir game   # --godot-dir . if project.godot is at the root
```

After installing into a production project:

```bash
tools/py tools/gate.py --accept-new-digests  # scenario reference digests (opens a window)
tools/py tools/perf.py --repeat 3 --accept   # the perf baseline of this machine
```

A prototype needs neither now: `gate.py --full` stores the digests itself, the perf baseline waits for the first `/perf-check`.

Then fill in the header of `AGENTS.md` and restart Claude Code in the project folder.

## What's inside

- **The lock.**
  - Stop hook: the turn cannot end while the gate is red; after 4 identical blocks it lets go and warns the human, so the agent does not burn its limit in a loop.
  - Ratchet: the gate's protected files cannot be touched while it is red (in a prototype — the core of the protection only). An edit that only tightens the gate (a new scenario, a stricter threshold, a new broken example) passes silently.
  - Gate reviewer (production): Codex with a fixed prompt, Claude as the spare, called by the hook; a weakening goes to the human, what passes is journaled in `docs/gate-changes.md`. In a prototype gate files outside the core pass without it and are journaled the same way.
  - Human decisions: a queue and one-time approvals bound to the exact diff or command; the answer comes only from your messages.
  - `guard.py` keeps out Godot 3 syntax, `--no-verify` and running Godot around the harness; `check_file.py` checks every edit in about 0.5 s.
- **Honest checks.** The verdict from the log, marker lines, zero tests is red, the test count cannot drop unnoticed (red in production, journaled in a prototype), orphan nodes are red, scenario coverage comes from the files, the self-test of 14 broken examples.
- **The eyes.** Scenarios with seeds and digests (bots of your game plug into them), perf against a baseline with an FPS floor, Movie Maker contact sheets for the `visual-reviewer` subagent.
- **Memory and process.** `AGENTS.md`, `docs/flow.md`, a verified reference of Godot 4.4–4.7 pitfalls, a decision log, the skills `/feature`, `/perf-check`, `/capture`, `/review`, `/version`.
- **Versions of heavy files without Git LFS.** `vX.Y_slug` snapshots in a deduplicated store, with a git tag.

## Honest limits

- Tested on macOS only. Absolute perf targets are measured on the target hardware; the development machine gives relative numbers only.
- Windows: not tested. The Godot queue lock, the timeout kill, the venv path and the self-test copy have Windows branches, untried. The hooks and `tools/py` are shell scripts (Git Bash, which Claude Code on Windows uses); the Bash guard reads POSIX paths and shell syntax; snapshots rely on hard links and read-only files; `godot_bin` has to be set by hand. Details — [docs/harness.md](docs/harness.md#windows).
- Bash commands are checked heuristically; the git pre-commit gate stands behind them.
- The prototype mode trusts the journal: a gate change outside the core passes without anyone looking at it then, and `docs/gate-changes.md` is worth as much as the reading it gets before production.
- Live exploration ("click around the running UI") is faster through an MCP; here every check needs a scenario.
- The effect of a blocking hook is known from practice, not from a controlled study.

## Documentation

| File | Contents |
|---|---|
| [docs/harness.md](docs/harness.md) | design, installation, per-project setup |
| [docs/flow.md](docs/flow.md) | the agent workflow |
| [docs/godot47.md](docs/godot47.md) | Godot 4.7 reference and pitfalls, how to write a scenario |
| [docs/why-not-mcp.md](docs/why-not-mcp.md) | why this approach and not MCP |

## Requirements

- Godot 4.7.x (no .NET);
- Python 3.10+;
- git;
- Claude Code (Codex is optional: Claude stands in as the reviewer).

Tested on macOS with Godot 4.7.1 and GdUnit4 6.2.2.

The template is itself a working Godot project: the `game/` folder holds a placeholder main scene. Change the harness here, then carry it into projects with `harness.py install`.
