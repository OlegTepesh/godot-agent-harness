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
- **Rejected:**
  - haxqer/godot-skill and packs of 60–99 skills — they eat the context, and haxqer defaults to pixel art;
  - gdformat — breaks indentation;
  - process frameworks like GSD — most tokens go to their documentation;
  - Claude Code Game Studios (49 role agents, 74 skills, sprints and GDDs) — the same "studio". Even their own measurement ranked last the build preceded by 30 documents before the code. Only checks were taken from it: orphan nodes in tests, scenario coverage from the files, the lambda pitfall and lines of the 4.4–4.7 reference;
  - a GDScript LSP bridge as the source of truth.
