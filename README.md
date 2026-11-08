# godot-harness

**English** | [Русский](README.ru.md)

An agent harness for games built with **Godot 4.7 and strict GDScript**, where an AI agent (Claude Code, Codex) writes almost all of the code.

It does not use Godot-MCP. Instead it provides:

- a gate the agent cannot get around;
- its own in-game harness: scenarios, seeds, JSON, perf and frames;
- a mandatory workflow.

## Quick start

```bash
# new project
python3 harness.py new ~/Projects/my-game --name "My Game"

# existing project, or upgrading the harness
python3 harness.py install ~/Projects/old-game --godot-dir game   # --godot-dir . if project.godot is at the root
```

After installing:

```bash
tools/py tools/gate.py --accept-new-digests  # scenario reference digests (opens a window)
tools/py tools/perf.py --repeat 3 --accept   # perf baseline for this machine
```

Then fill in the header of `AGENTS.md` and restart Claude Code in the project folder.

## What's inside

- **Lock.**
  - Stop hook: the turn cannot end while the gate is red.
  - Ratchet: the gate's protected files cannot be touched while the gate is red.
  - Gate reviewer: while the gate is green, an edit of a protected file is judged by Codex, called by the hook; a weakening goes to the human, what passes is journaled in `docs/gate-changes.md`.
  - Every edit is checked, and a git pre-commit hook covers Codex.
- **Honest checks.**
  - The verdict comes from the log, not the exit code.
  - A self-test runs 14 deliberately broken examples.
  - Scenarios must prove the game actually ran.
- **Eyes.**
  - The harness runs from `--scenario/--seed` flags.
  - Perf is compared to a baseline, with an FPS floor.
  - Movie Maker produces a contact sheet for a reviewer subagent.
- **Memory and process.**
  - `AGENTS.md`, `docs/flow.md`, a reference of Godot 4.7 pitfalls and a decision log.
  - Skills: `/feature`, `/perf-check`, `/capture`, `/review`, `/version`.
- **Versions of heavy files without Git LFS.** `vX.Y_slug` snapshots in a deduplicated store.

## Documentation

The detailed docs are in Russian for now.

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
- Claude Code (Codex is optional).

Tested on macOS with Godot 4.7.1 and GdUnit4 6.2.2.

The template is itself a working Godot project: the `game/` folder holds a placeholder main scene. Change the harness here, then carry it into projects with `harness.py install`.
