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
  - Gate reviewer: while the gate is green, an edit of a protected file is judged by Codex (Claude as the spare), called by the hook; a weakening goes to the human, what passes is journaled in `docs/gate-changes.md`.
  - The human's decisions do not stop the work: the action is queued and you answer in the chat at the end of the turn ("approve 1 3", in Russian or English) or ahead of time.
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

## Why it works

- **"Done" on broken code does not get through.** While the gate is red, the turn cannot end and the gate's protected files cannot be edited. While it is green, an edit of a check is judged by Codex, a model from another vendor with different blind spots. The hook calls it, not the agent, so the reviewer cannot be talked round.
- **A check cannot fail silently.** Godot exits 0 on broken code, so the verdict comes from the log and every check must print a marker line. Zero tests, a scenario without `expect()` and a scenario whose simulation stands still are all red. The number of tests cannot quietly drop.
- **The gate itself is tested.** The self-test plants 14 deliberately broken examples, and each must turn its stage red. A check nobody has seen fail is not counted as a check.
- **Behaviour is reproducible.** One seed gives one run. A state digest catches any change in behaviour, and a balance change is confirmed by the human.
- **It is cheap.** One summary line reaches the agent's context. Logs and frames stay in files, and images are looked at by a subagent. In a game with 110 scripts and scenes and 251 unit tests the fast gate takes 4–8 s.
- **The work does not wait for you.** What the human decides — accepting digests, installing the harness, editing the protection itself — the hook does not ask in the middle of the work. It queues the action, the agent finishes the rest, and you answer with one line at the end of the turn. An approval is one-time and bound to the exact diff or command.
- **The same checks for everyone.** The same gate runs in git pre-commit, so Codex and the human pass what Claude Code passes.
- **Small but strict.** The workflow is one file, `docs/flow.md`; one agent writes the code and subagents only read. Studios of role agents cost more and do not make better games: in [Claude Code Game Studios](https://github.com/Donchitos/Claude-Code-Game-Studios)'s own measurement, the build preceded by 30 documents came last with two blind reviewers and in a playtest.
- **Proven on a real game:** a survivors-like with a horde of up to 1000 enemies, 9 scenarios with digests, 277 tests.

### New in 1.6.0

- **The human decides at the end of the turn, not in the middle of the work.** Instead of a modal question the hook denies the action and queues it with a number. The Stop hook shows the queue and you answer in the chat: "approve 1 3" or just `+ 1 3`, "approve all", "reject 2" or `- 2`, or ahead of time, "approve ahead digests, install". Russian works the same way and may mix with English («одобряю 1 3», «одобряю всё, кроме 2»). The UserPromptSubmit hook reads the answer, and only your messages reach it.
- **Fewer false questions.** Reading a protected file with `open()` is not a write. Paths follow the command's `cd`: another repository's file is not protected. A heredoc that only mentions `git`, `commit` and a flag is not a hook bypass. A Bash write to a protected file is denied with a hint to make the same edit with Edit, so the reviewer judges its diff.
- **Claude is the spare reviewer.** When Codex gives no answer, `claude -p` with read-only tools judges the same edit with the same prompt. A real "human" from Codex is final: the spare one is asked only when there was no answer. On the reviewer's self-test Claude sent all 9 weakenings of 9 to the human and passed the 3 harmless edits.

### New in 1.5.0

Four changes close places where the gate could stay silent before. Each new check has its own broken example in the self-test.

- **Orphan nodes in tests.** A test passes but leaves a node outside the tree. GdUnit only warns about it (exit code 101, nothing in the JUnit report), so such a test used to count as green. Now the gate finds the warning in the log and names the test: the leak is caught by the test that made it, not by an hour of play.
- **Scenario coverage comes from the files.** A scenario someone forgot to add to `tools/scenarios.json` used to never run. Now every file in `harness/scenarios/` is either in the gate or in `not_in_gate` with a reason, and the reviewer sees any new entry there.
- **The lambda pitfall is a parse error.** `func() -> void: hit = true` does not change the outer `hit`: a lambda captures it by value. Such code used to silently do something other than what it says. Now it does not load.
- **The Godot 4.4–4.7 reference is verified on a live 4.7.1** with probe scripts. What was verified is kept apart from what comes from the migration guide.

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
- Claude Code (Codex is optional).

Tested on macOS with Godot 4.7.1 and GdUnit4 6.2.2.

The template is itself a working Godot project: the `game/` folder holds a placeholder main scene. Change the harness here, then carry it into projects with `harness.py install`.
