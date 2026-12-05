# Decision log

Decisions that are not visible from the code: what was decided, why and what was rejected. The agent does not propose a rejected option without the human's direct request. New entries go on top.

## Project decisions

<!-- Format: ## YYYY-MM-DD — topic; then the points "decision — why — what was rejected". -->

## Inherited from godot-agent-harness

These decisions came with the harness. Details — in `docs/why-not-mcp.md` and `docs/harness.md`.

- **Godot 4.7.1 and strict GDScript.** Typing warnings are raised to Error: the agent's mistakes are caught at parse time, before a run.
- **No Godot-MCP; the agent's "eyes" are our own in-game harness** (CLI flags, JSON, Movie Maker).
  - gda-mcp, godot-ai, satelliteoflove/godot-mcp, godot-mcp-runtime and Coding-Solo/godot-mcp break in strict mode, need an open editor or pile screenshots up in the context.
  - Reconsider if an MCP compatible with strict mode appears and an A/B on one feature shows a gain.
- **One agent writes the code.** Agent teams, "studios" of role agents and parallel writers are rejected: 4–15 times more expensive, and they clash in shared `.tscn` files. Subagents only read, look and review.
- **The gate is a script in the repository.**
  - The Claude Code Stop hook and the git pre-commit for Codex run it.
  - The verdict comes from the log, because Godot's exit code lies.
  - The full test suite and perf are not in the Stop hook: the gate would be slow.
- **A ratchet by direction.** Only the human edits protected files, but a new scenario, a seed or a stricter perf threshold passes without a question: they only make the gate stricter. Earlier every edit was asked about, and questions came for every new scenario, though the gate cannot be weakened that way.
- **Relative perf.** The comparison is with this machine's baseline (a p95 tolerance at the gate step) plus an FPS floor. Absolute targets are measured on the target hardware. GPU time on Metal in 4.7.1 is unavailable (0), so frame time is the judge.
- **Heavy files without Git LFS.** Heavy folders are in `.gitignore`. Versions at milestones — `tools/snapshot.py`: names `vMAJOR.MINOR_slug`, a content-addressed store, no fine-grained splitting.
- **The human decides at the end of the turn, not in the middle of the work.** The hook denies the action and queues it; the human answers in the chat in Russian or English ("approve 1 3", «одобряю 1 3») or ahead of time. An approval is a one-time token bound to the diff or the command; only the hook of the human's messages writes it. The spare gate reviewer is Claude, when Codex gave no answer. Rejected: a modal question for every decision (the work stands while the human is away) and a reviewer subagent spawned from the main chat (its prompt is written by the one being checked, and the hook does not enforce its answer).
- **The name is godot-agent-harness** (it was godot-harness). The old name read like a test runner; the new one says it is about the agent and keeps the "eyes" and the process, which names like godot-agent-gate or godot-guardrails lose. The `<!-- godot-harness:start/end -->` markers and the `# godot-harness` header in `.gitignore` keep the former name on purpose: `harness.py install` finds its section in projects installed earlier by them.
- **The harness speaks English.** Script output, hook messages, prompts and docs are in English (README.ru.md stays Russian); the human's answers to the queue are understood in Russian and English alike.
- **The agent commits freely (locally). Push only when asked.**
- **Two modes: `prototype` and `production` (1.8).** The checks are the same in both: the Stop hook, `--fast`, `--full`, the self-test. The mode decides who accepts a change of the gate. In prototype the gate accepts fewer tests and a changed or new digest by itself, a protected file outside the core passes without the reviewer, the ratchet closes the core only, and `/feature`, `/perf-check`, `/capture`, `/review` run when the human asks. Why: a solo prototype throws code away every day, and an interview before each feature and a human on each digest stopped the work; the value that matters — no "done" on broken code — does not depend on that ceremony. Rejected: lighter checks in prototype (no Stop hook, no tests) — a broken prototype is not faster; an environment variable for the mode — the agent could set it itself.
- **The prototype core is the protection plus the code of the `--fast` verdict.** `harness.json`, `.claude/settings.json`, githooks, `common`, `guard`, `gate`, `godot`, `approvals`, the reviewer's files and the journal — and also `lint_resources.py` and `check_all.gd`: weakening either would let broken code through `--fast`. `harness.gd`, `perf.py`, `check_file.py`, the thresholds, the scenarios and the baselines are not in it: they affect `--full`, perf or the hints only.
- **A `log_allowlist.txt` line that matches a real error stays the human's in prototype.** One broad line (`Parse Error`, `.*`) blinds the check stage, so the guard tests every new line against real error messages (most from the gate's broken examples) and wants a reason after `  #`. Rejected: the whole allowlist in the core — a narrow line for a noisy plugin should not wait for the human.
- **Lowering strict warnings in `project.godot` and `harness.py install` stay the human's in both modes.** Strict typing is what makes a parse error out of the agent's mistake; install overwrites the core.
- **The prototype journal is `docs/gate-changes.md`, the same file as the reviewer's.** In git: a digest change is a balance decision and travels with the commit that caused it, `/review` sees it in the diff, the human reads one file before production. Rejected: `artifacts/gate/` — not in git, lost with the machine, nobody sees it in a review.
- **A new project starts in prototype; `install` keeps a project's mode, a project without one gets production and is told.** An upgrade never softens a living project's gate on its own. An unknown mode is a red gate (exit 3) and production rules until the human fixes `harness.json`: falling back to prototype would let a typo soften the gate.
- **No command to switch to production.** The steps (read the journal, the mode, `--accept-digests`, the perf baseline, the reviewer) are a few commands the human runs anyway; a script that edits `harness.json` and accepts baselines would itself be the human's decision.
- **`Rng` is our integer SplitMix64 (1.8).** `RandomNumberGenerator` is PCG32, an implementation detail Godot may change, and its API is float. The integer API (`below` without modulo bias, `range_int`, `chance_bp` in basis points with one draw always, `pick_index`) gives the same numbers on every engine version; outputs are pinned against the published Python reference. Streams: `fork(id)` is derived from the seed and the id, not from the draws, so bots never shift the rules. `randf` and the other float helpers stay for compatibility on top (53 bits); `randfn` is gone (Box-Muller on libm is not bit-stable across platforms). Rejected: a PCG32 port (more state, nothing gained), string stream ids (`String.hash()` is the engine's and may change).
- **`Rng` and its test belong to the project.** `install` creates them only where there is no `Rng`: replacing a project's `Rng` would change every digest. Moving an older project to the integer `Rng` is a manual step and the human accepts the digests.
- **The Godot queue lock is portable but unverified on Windows.** `fcntl.flock` on POSIX, `msvcrt.locking` of one byte on Windows; both are dropped by the OS when the process dies. Rejected: a lock library (a new dependency) and a lock file created with `O_EXCL` (a crashed run leaves it behind). Everything else POSIX-only is listed in `docs/harness.md`, "Windows".
- **The harness has tests of its own: `tools/tests` (stdlib `unittest`).** Throwaway projects run the real scripts: the modes, the installer, the lock; no Godot, no reviewer quota. Not part of the gate: every project would pay on each `--full` for testing the template.
- **Rejected:**
  - haxqer/godot-skill and packs of 60–99 skills — they eat the context, and haxqer defaults to pixel art;
  - gdformat — breaks indentation;
  - process frameworks like GSD — most tokens go to their documentation;
  - Claude Code Game Studios (49 role agents, 74 skills, sprints and GDDs) — the same "studio". Even their own measurement ranked last the build preceded by 30 documents before the code. Only checks were taken from it: orphan nodes in tests, scenario coverage from the files, the lambda pitfall and lines of the 4.4–4.7 reference;
  - a GDScript LSP bridge as the source of truth.
