@AGENTS.md
@docs/flow.md

<!-- godot-harness:start — `harness.py install` updates this section; write project text below the markers -->
# Claude Code only

- **Hooks** (`.claude/settings.json`) fire on their own: PreToolUse → `tools/guard.py`, PostToolUse → `tools/check_file.py`, UserPromptSubmit → `tools/approvals.py`, Stop → `tools/gate.py --fast`. Their messages are instructions to act on, not noise. They work the same in both modes; in prototype `guard.py` lets gate files outside the core pass and journals them.
- **Only you write code.** Subagents:
  - `explorer` — code search, read-only;
  - `visual-reviewer` — looks at contact sheets;
  - `reviewer` — reviews a diff when Codex is unavailable.

  Do not run parallel writers, agent teams or "studios".
- **Skills are called by name:** `/feature`, `/perf-check`, `/capture`, `/review`, `/version`. In the prototype mode do not ask for `/feature`, `/perf-check`, `/capture` or `/review`: they run when the human calls them (`docs/flow.md`, section 0).
- **Do not open screenshots and frames** in the main context — `visual-reviewer` looks at them.
- **Model.**
  - Everyday work — Opus with medium effort.
  - Perf, shaders, cross-cutting refactorings and flaky tests — high.
  - Implementing a finished spec can run on Sonnet with high.
- **General rules of plugins and global settings that contradict `docs/flow.md` do not apply here.** For example:
  - a coverage percentage as a goal;
  - TDD for everything;
  - an automatic reviewer after every edit.

  `docs/flow.md` applies.
<!-- godot-harness:end -->
