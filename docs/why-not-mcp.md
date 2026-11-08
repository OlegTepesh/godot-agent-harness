# The harness versus developing through Godot-MCP

Why godot-agent-harness makes the agent check the game with its own harness and gate rather than through Godot-MCP. How the harness works is in [harness.md](harness.md), the workflow in [flow.md](flow.md).

## What is in the harness

### 1. The lock: the agent cannot finish its work on broken code

- `tools/gate.py --fast` — a check in about 6 s: the linter, the import, loading every script and scene, unit tests. If nothing changed, the answer is instant.
- `tools/gate.py --full` — in about 15 s: all of that plus all tests, scenarios with digests compared, a windowed run and the self-test.
- The Stop hook does not let the turn end while the gate is red. After 4 identical failures in a row it lets the turn go, but warns the human loudly.
- `guard.py` checks every edit before it is written:
  - it does not let the gate, the tests, the baselines and the thresholds be weakened while the gate is red (the ratchet);
  - it keeps out Godot 3 syntax;
  - it forbids bypassing git hooks and running Godot around the harness.
- What only the human decides does not stop the work: the action waits in a queue, and the human answers at the end of the turn, in Russian or English.
- `check_file.py` checks a file right after the edit, in about 0.5 s.
- The git pre-commit runs the same gate for Codex and for the human and keeps heavy files out of commits.
- Strict GDScript: type errors fail before the game even starts.

### 2. Honest checks

- The verdict comes from the log, not from the exit code. Godot lies: it exits 0 on broken code, and `load()` of a broken script does not return `null`.
- Every check must print a marker line. No line means the process crashed, and that does not count as a success.
- The self-test: 14 deliberately broken examples, each must turn red. This is how the gate itself is checked.
- A scenario without `expect()` fails. A scenario whose simulation stands still fails too: "no errors" is no proof.
- The number of tests cannot quietly drop.
- A test that passed but left an orphan node is red. GdUnit only warns about it, so the gate reads the warning from the log.
- A scenario the gate does not run is red. The list comes from the files: every scenario is either in the gate or in `not_in_gate` with a reason.

### 3. The agent's eyes are inside the game

- The harness: the flags `--scenario`, `--seed`, `--ticks`; the output is a JSON of the state and one verdict line.
- Determinism: one seed — one result, so a change of behaviour shows at once.
- `perf.py`: load in steps, p50/p95/p99, time per system, comparison with this machine's baseline and an FPS floor.
- `capture.py`: identical frames through Movie Maker and a contact sheet. The `visual-reviewer` subagent looks at the sheet, not the main agent.

### 4. Memory and process

- `CLAUDE.md` includes `AGENTS.md` and `docs/flow.md`, so the workflow loads into every session.
- `docs/godot47.md` — a reference of pitfalls verified in practice.
- `docs/decisions.md` — a decision log, rejected ones included, so the agent does not propose them again.
- Skills: `/feature`, `/perf-check`, `/capture`, `/review` (a review through Codex), `/version`.
- The subagents `explorer`, `visual-reviewer` and `reviewer` only read. One agent writes the code.

### 5. Versions

- The code is in git.
- `snapshot.py` versions the heavy files: names like `v0.1_added_face`, a git tag, a deduplicated store.

## Why this beats developing through Godot-MCP

| | Through Godot-MCP | godot-agent-harness |
|---|---|---|
| Does it force the work to completion | No: MCP gives access to the engine, but the agent can still say "done" on broken code | Yes: the turn does not end while the gate is red, and the agent cannot weaken the gate |
| Strict GDScript | The tools tried break: gda headless, godot-mcp-runtime and haxqer do not compile | Written in the same strict GDScript and checked by the same gate |
| Context use | Screenshots and scene trees pile up in the context; in one case a session reached 1.2 M tokens | `GATE OK` and `HARNESS RESULT` lines reach the context, logs and frames stay in files, a subagent looks at the images |
| Speed | In the only measurement: 11% of the weekly limit and 27 minutes through MCP against 2% and 3 minutes without it | The fast gate takes about 6 s, the full one about 15 s |
| An open editor | Needed most of the time | Not needed, everything runs from the command line |
| Reproducibility | "The agent poked at the game" — different every time | A seed gives the same run, Movie Maker the same frames, a digest catches a change of behaviour |
| Perf | Ready-made MCPs have no gate like "p95 at N objects" | Load steps, a baseline, a "worse/better" verdict, a breakdown by system |
| Codex | Claude's hooks do not apply to it | The same gate in git pre-commit |
| Dependence on others' releases | Coding-Solo is abandoned, the others have open bugs | Everything is ours, in the repository |
| Self-checking | Nobody checks whether the check works | A self-test on 14 broken examples |

## Where MCP is better after all

- **Live exploration.** Through MCP it is faster to look at the tree of a running scene or click through the UI without a scenario written in advance. In the harness every check needs a scenario.
- **Work in the editor.** Visual editing of scenes is the human's work, not the agent's.
- **Assets in Blender.** There MCP is justified: without it the agent works blind.

## What nobody has proven yet

- The effect of a blocking hook is known only from practitioners' self-reports; there is no controlled comparison.
- The comparison "MCP versus CLI" on Godot is a single case.
- The harness itself has been tested on a load probe and in one project; the full test will be on real mechanics.
