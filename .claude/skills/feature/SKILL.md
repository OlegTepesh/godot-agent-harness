---
name: feature
description: Interview the human about a new game feature and write docs/specs/<feature>.md with acceptance criteria, tests and a harness scenario. Implementation happens later in a fresh session.
disable-model-invocation: true
---

# /feature — a feature spec before the code

Goal: the agent asks the questions, not the human. The result is the file `docs/specs/<slug>.md`, from which the feature is implemented in a new session. No code is written in this session.

In the production mode a big feature starts here. In the prototype mode (`harness.json` → `mode`) it is optional: the human calls it when a feature is worth an interview. Without it the agent writes 3–5 lines of intent — what, why, how we will see it works — into `docs/specs/<slug>.md` or the commit message, and builds.

1. Read the project's concept documents (linked at the top of `AGENTS.md`), `docs/decisions.md` and the existing specs in `docs/specs/` that concern the feature.
2. Ask the human with AskUserQuestion, 2–4 questions at a time, only what changes the implementation: rules and numbers, edge cases, what the player sees, interaction with other systems, what is definitely out. Offer options with a recommendation.
3. Write the spec from this template:

```markdown
# <Feature>
Status: draft | approved. Date.

## What and why
<2–4 sentences>

## Rules
- <exact rules with numbers; what data tunes>

## Out of scope
- <what we deliberately do not do now>

## Acceptance criteria
- [ ] <observable behaviour that can be checked>

## Checks
- GdUnit4 tests (<godot_dir>/tests/unit/…): <which rules, which edge cases>
- Harness scenario (<godot_dir>/harness/scenarios/<name>.gd): <what it builds, which expect() prove the system worked>; it goes into tools/scenarios.json
- Whether /perf-check is needed (does it touch load or rendering?) and /capture (is it visible?)

## Files and systems touched
- <the expected list>
```

4. Show the spec to the human and revise it. After their "ok", set the status to "approved" and commit (`docs: spec <slug>`).
5. Tell the human: the implementation goes in a new session (`/clear`), starting with "implement docs/specs/<slug>.md".
