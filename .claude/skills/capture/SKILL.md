---
name: capture
description: Capture deterministic frames of a harness scenario (Movie Maker), build a contact sheet and get it reviewed by the visual-reviewer subagent against a written brief.
disable-model-invocation: true
---

# /capture — looking at the game

The main agent does not open the image: the `visual-reviewer` subagent looks at it, and only its answer reaches the main context. In the prototype mode it runs when the human asks.

1. Pick a scenario that shows what changed (the camera is set in `setup()`). If there is none, add a scenario to `<godot_dir>/harness/scenarios/` and mark the moments you need with `mark("label")`.
2. Run: `tools/py tools/capture.py --scenario <name> --seconds <N>` (the scenario's flags go after `--`). A window appears on top of the others for a few seconds. Another frame size — `--resolution 960x960`.
   - If `capture.py` reports "frames … are identical" while the scene should move then, do not give the sheet to the reviewer: the window was not drawn. Capture again.
3. Write a brief:
   - **What was captured:** the scenario, the seed, which frames are marked.
   - **How it should look:** concretely — who is in the frame, which colours, animations, effects.
   - **What a problem could pass for:** which fallback would give a breakage away, e.g. "if the animations did not load, the character stands in a T-pose".
   - **Questions to the reviewer:** 2–4 of them.
4. Call the `visual-reviewer` subagent with the brief and the path to `sheet.jpg` from the output of `capture.py`.
5. Verdict `DEFECT` — fix and capture again. `CANNOT SEE` — add an angle or a mark and capture again. `OK` — give the human the path to the sheet: taste and art are theirs to judge.
