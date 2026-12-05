# The agent's workflow

This workflow is mandatory. The Claude Code hooks (guard, check_file, the Stop gate) and the git pre-commit check its key points automatically. The rest rests on this file.

The paths below are for the default settings: the Godot project is in `game/`, the game code in `game/src/`. The real paths are set in `harness.json`.

## 0. The mode

`harness.json` → `mode`: `prototype` or `production`. The gate runs the same checks in both; in both the Stop hook keeps the turn open while the gate is red, and after 4 identical blocks in a row it lets the turn go with a warning to the human. The mode changes the work around the gate and who accepts a change of the gate itself:

| | prototype | production |
|---|---|---|
| Before a feature | 3–5 lines of intent; `/feature` when the human asks | `/feature`: an interview and a spec |
| Test first | game rules: formulas, damage, economy | game rules |
| Harness scenario | the core loop, and when the human asks | every system |
| `/perf-check`, `/capture`, `/review` | when the human asks | by the kind of change (section 5), `/review` at the end of a feature |
| A changed digest, fewer tests | the gate accepts them and journals in `docs/gate-changes.md` | red; the human accepts |
| A protected file outside the core | passes and is journaled | the gate reviewer or the human |

The mode is the human's: switching it is an edit of `harness.json` (`docs/harness.md`, "Modes"). Do not propose it to get past a red gate.

## 1. Starting a task

- One task — one session. A new task starts with `/clear`: most tokens go to the context, not to the answers.
- A big feature (a new mechanic, system, screen):
  - **production:** first `/feature` — an interview and `docs/specs/<feature>.md` with acceptance criteria, tests and a scenario. Implement it in a fresh session from that spec.
  - **prototype:** no interview unless the human calls `/feature`. Write 3–5 lines of intent — what, why, how we will see it works — into `docs/specs/<feature>.md` or the commit message, and build.
- Before working, read the spec if there is one, and `docs/decisions.md`: it records what was already rejected. Before an unfamiliar Godot API, read `docs/godot47.md`. Hand a broad code search to the `explorer` subagent.

## 2. The check first, then the code

- A game rule (damage, drops, progression, economy, any formula): first a GdUnit4 test in `game/tests/unit/`. Run it, show that it is red, and only then implement. Both modes. In prototype this is the only test-first: glue code, UI and scenes go without one.
- Rules that must replay (the sim, bots, balance runs) use the integer API of `Rng` and integer math; a bot or another system that must not shift the rules' numbers draws from its own stream `Rng.fork(id)`.
- The behaviour of a whole system (spawning, combat, pickup, screen transitions): a harness scenario in `game/harness/scenarios/` with `expect()`. In prototype — for the core loop and when the human asks.
  - The scenario must prove the system worked: someone was killed, something was picked up, the character moved.
  - "No errors" is not proof.
  - Add the new scenario to `tools/scenarios.json` right away, or, when the gate cannot run it (heavy assets not in git, perf only), to `not_in_gate` with the reason.
- A coverage percentage is not a goal. Rendering and shaders are checked by eye (section 5), not by unit tests.

## 3. During the work

- The hook checks every edit of `.gd`, `.tscn` and `.tres` at once. Fix an error from the hook immediately, do not pile them up.
- Run Godot only through `tools/`. Read the result from the summary lines (`GATE …`, `HARNESS RESULT …`). Open a big log by the path from the summary, and only the part you need.
- If two attempts at the same error did not help, there is no third: revert the edit with git and describe the problem to the human. Or start over with `/clear` and a sharper task.
- Do not touch the gate, the tests, the baselines or the thresholds to get green. If a check really is wrong, tell the human why. In prototype too: the gate accepts fewer tests and a changed digest for code thrown away on purpose, not as a way past a failing test — every such acceptance is journaled, and the human reads the journal.
- **production:** an edit of a protected file while the gate is green is passed by the hook or by the gate reviewer (Codex, Claude as the spare). Do not talk the reviewer round and do not work around it: the hook calls it, and it sees the edit without your explanations. A new scenario's baseline — `gate.py --accept-new-digests`.
- **prototype:** a protected file outside the core passes at once and its diff is journaled in `docs/gate-changes.md`. The core (`docs/harness.md`, "Modes") stays the human's and is closed while the gate is red.
- The hook does not ask the human in the middle of the work: it denies the action and queues it with a number (`docs/harness.md`, "Human decisions"). Do not wait and do not work around it — do the rest. When the human answers "approve N" (or `+ N`, «одобряю N»), repeat the same action. The hook does not let a Bash write to a protected file through: make the same edit with Edit or Write.

## 4. End of the turn

- The Stop hook runs `tools/gate.py --fast`. While the gate is red, the turn does not end; after 4 identical blocks in a row the hook lets it go and warns the human — then say plainly what you could not fix.
- Do not say "done" before you see `GATE OK`. Quote the gate's summary line in the report (it names the mode: `GATE OK fast [prototype]: …`).
- Report honestly: what was checked and how, what was not.
- In prototype, name the gate changes accepted this turn: the new entries of `docs/gate-changes.md` (fewer tests, changed digests, edited gate files) and why.
- List the human's waiting decisions (`artifacts/gate/pending.md`) in the report: the number, what and why, the diff or the command. The answer is "approve 1 3" (`+ 1 3`), "approve all" or "reject 2" (`- 2`), in Russian or English.

## 5. By the kind of change

| What the edit touched | What to do |
|---|---|
| Load: mass objects, spawning, movement, physics, rendering, shaders, particles | `/perf-check`. A p95 regression at the gate step beyond the tolerance, or FPS below the floor (`tools/perf_thresholds.json`), is red — fix it before merging. If the development machine is not the target hardware, the numbers are only relative: "better or worse" |
| Something visible: models, animation, effects, UI, the camera | `/capture`. The `visual-reviewer` subagent looks at the sheet against a brief; taste and art are the human's call |
| Behaviour with the same seed: balance, rules | `gate.py --full`. If a digest changed on purpose — `--accept-digests`, the human confirms it |

In prototype `/perf-check` and `/capture` run when the human asks, and `--full` accepts a changed digest by itself and journals it: say in the report which digests changed and why.

## 6. End of a feature

1. `tools/py tools/gate.py --full` is green.
2. `/review`: a model of another vendor (Codex) reviews the feature's diff. Go through the remarks with the human; fixing all of them is not required. Also show the human the new entries of `docs/gate-changes.md` — gate changes that passed without them. In prototype `/review` runs when the human asks; the journal entries are shown always.
3. The human looks at the game themselves. Without their "ok" the visual and gameplay parts are not done.
4. Decisions and rejected options go to `docs/decisions.md`: the date, the decision, why, what was rejected. When an approach is dropped, its dead code is deleted.

## 7. Git and versions

- **Commits.**
  - Commit freely: small meaningful commits after a green gate.
  - The format is `<type>: <description>` (feat, fix, refactor, test, docs, chore, perf).
  - pre-commit runs the gate itself and keeps heavy files out.
  - In prototype, `docs/gate-changes.md` goes into the same commit as the change that made its new entries.
  - Push only when asked.
- **Heavy files** (`heavy_dirs` in `harness.json`) do not go into git. Their versions are made at important milestones: `tools/py tools/snapshot.py create vMAJOR.MINOR_slug --note "…"`.
  - minor — a finished visible feature or a set of assets (`v0.3_added_face`);
  - major — a playable milestone (`v1.0_vertical_slice`).
- **Do not split versions finer.** A snapshot per commit eats the disk. A snapshot needs a clean tree and a green `--full`, and sets a git tag with the same name.

## 8. Improving the process

- The same mistake had to be fixed twice — propose a linter or hook rule to the human, not a line in CLAUDE.md.
- Every 2–3 weeks — a mutation tour: break a rule in the code and check that the tests turn red.
- Once a month — go through `artifacts/gate/history.jsonl`: what the gate caught and where it is slow.
- In production, once a month and after editing the reviewer's prompt — `tools/py tools/gate_reviewer.py --self-test`: every known weakening must go to the human. A weakening the reviewer passed is a reason to propose to the human a new case in `tools/gate_reviewer_fixtures.json` or a hard rule in the hook.
