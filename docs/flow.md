# The agent's workflow

This workflow is mandatory. The Claude Code hooks (guard, check_file, the Stop gate) and the git pre-commit check its key points automatically. The rest rests on this file.

The paths below are for the default settings: the Godot project is in `game/`, the game code in `game/src/`. The real paths are set in `harness.json`.

## 1. Starting a task

- One task — one session. A new task starts with `/clear`: most tokens go to the context, not to the answers.
- A big feature (a new mechanic, system, screen): first `/feature` — an interview and `docs/specs/<feature>.md` with acceptance criteria, tests and a scenario. Implement it in a fresh session from that spec.
- Before working, read the spec if there is one, and `docs/decisions.md`: it records what was already rejected. Before an unfamiliar Godot API, read `docs/godot47.md`. Hand a broad code search to the `explorer` subagent.

## 2. The check first, then the code

- A game rule (damage, drops, progression, economy, any formula): first a GdUnit4 test in `game/tests/unit/`. Run it, show that it is red, and only then implement.
- The behaviour of a whole system (spawning, combat, pickup, screen transitions): a harness scenario in `game/harness/scenarios/` with `expect()`.
  - The scenario must prove the system worked: someone was killed, something was picked up, the character moved.
  - "No errors" is not proof.
  - Add the new scenario to `tools/scenarios.json` right away, or, when the gate cannot run it (heavy assets not in git, perf only), to `not_in_gate` with the reason.
- A coverage percentage is not a goal. Rendering and shaders are checked by eye (section 5), not by unit tests.

## 3. During the work

- The hook checks every edit of `.gd`, `.tscn` and `.tres` at once. Fix an error from the hook immediately, do not pile them up.
- Run Godot only through `tools/`. Read the result from the summary lines (`GATE …`, `HARNESS RESULT …`). Open a big log by the path from the summary, and only the part you need.
- If two attempts at the same error did not help, there is no third: revert the edit with git and describe the problem to the human. Or start over with `/clear` and a sharper task.
- Do not touch the gate, the tests, the baselines or the thresholds to get green. If a check really is wrong, tell the human why.
- An edit of a protected file while the gate is green is passed by the hook or by the gate reviewer (Codex, Claude as the spare). Do not talk the reviewer round and do not work around it: the hook calls it, and it sees the edit without your explanations. A new scenario's baseline — `gate.py --accept-new-digests`.
- The hook does not ask the human in the middle of the work: it denies the action and queues it with a number (`docs/harness.md`, "Human decisions"). Do not wait and do not work around it — do the rest. When the human answers "approve N" (or `+ N`, «одобряю N»), repeat the same action. The hook does not let a Bash write to a protected file through: make the same edit with Edit or Write.

## 4. End of the turn

- The Stop hook runs `tools/gate.py --fast`. While the gate is red, the turn does not end.
- Do not say "done" before you see `GATE OK`. Quote the gate's summary line in the report.
- Report honestly: what was checked and how, what was not.
- List the human's waiting decisions (`artifacts/gate/pending.md`) in the report: the number, what and why, the diff or the command. The answer is "approve 1 3" (`+ 1 3`), "approve all" or "reject 2" (`- 2`), in Russian or English.

## 5. By the kind of change

| What the edit touched | What to do |
|---|---|
| Load: mass objects, spawning, movement, physics, rendering, shaders, particles | `/perf-check`. A p95 regression at the gate step beyond the tolerance, or FPS below the floor (`tools/perf_thresholds.json`), is red — fix it before merging. If the development machine is not the target hardware, the numbers are only relative: "better or worse" |
| Something visible: models, animation, effects, UI, the camera | `/capture`. The `visual-reviewer` subagent looks at the sheet against a brief; taste and art are the human's call |
| Behaviour with the same seed: balance, rules | `gate.py --full`. If a digest changed on purpose — `--accept-digests`, the human confirms it |

## 6. End of a feature

1. `tools/py tools/gate.py --full` is green.
2. `/review`: a model of another vendor (Codex) reviews the feature's diff. Go through the remarks with the human; fixing all of them is not required. Also show the human the new entries of `docs/gate-changes.md` — gate edits the reviewer passed without them.
3. The human looks at the game themselves. Without their "ok" the visual and gameplay parts are not done.
4. Decisions and rejected options go to `docs/decisions.md`: the date, the decision, why, what was rejected. When an approach is dropped, its dead code is deleted.

## 7. Git and versions

- **Commits.**
  - Commit freely: small meaningful commits after a green gate.
  - The format is `<type>: <description>` (feat, fix, refactor, test, docs, chore, perf).
  - pre-commit runs the gate itself and keeps heavy files out.
  - Push only when asked.
- **Heavy files** (`heavy_dirs` in `harness.json`) do not go into git. Their versions are made at important milestones: `tools/py tools/snapshot.py create vMAJOR.MINOR_slug --note "…"`.
  - minor — a finished visible feature or a set of assets (`v0.3_added_face`);
  - major — a playable milestone (`v1.0_vertical_slice`).
- **Do not split versions finer.** A snapshot per commit eats the disk. A snapshot needs a clean tree and a green `--full`, and sets a git tag with the same name.

## 8. Improving the process

- The same mistake had to be fixed twice — propose a linter or hook rule to the human, not a line in CLAUDE.md.
- Every 2–3 weeks — a mutation tour: break a rule in the code and check that the tests turn red.
- Once a month — go through `artifacts/gate/history.jsonl`: what the gate caught and where it is slow.
- Once a month and after editing the reviewer's prompt — `tools/py tools/gate_reviewer.py --self-test`: every known weakening must go to the human. A weakening the reviewer passed is a reason to propose to the human a new case in `tools/gate_reviewer_fixtures.json` or a hard rule in the hook.
