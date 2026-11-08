---
name: version
description: Create a milestone version vMAJOR.MINOR_slug - git tag plus a deduplicated local snapshot of the heavy files (tools/snapshot.py).
disable-model-invocation: true
---

# /version — a project milestone

A version is a git tag plus a snapshot of the heavy files (`heavy_dirs` of `harness.json`) in `versions/<name>/`. The store is deduplicated: only changed files take space. Still, a snapshot of every small thing bloats the disk, so — only at milestones.

1. Check that it is a milestone:
   - **minor** (`v0.3_added_face`) — a finished visible feature or a set of assets;
   - **major** (`v1.0_vertical_slice`) — a playable milestone.

   If it is debatable, ask the human.
2. Look at the existing versions: `tools/py tools/snapshot.py list`. The new number must be greater than the last.
3. Commit everything; the tree must be clean.
4. Create the version: `tools/py tools/snapshot.py create vX.Y_slug --note "what went in"`. The script runs `gate.py --full` itself (red — no snapshot), sets the tag and copies the heavy files.
5. Tell the human: the name, the commit, how much was added on disk (from the script's output).

Restoring: `tools/py tools/snapshot.py restore <name> [--to DIR]` for the files and `git checkout <name>` for the code.
