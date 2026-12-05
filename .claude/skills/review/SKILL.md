---
name: review
description: Pre-merge review of a finished feature's diff by a model from another vendor (Codex CLI, read-only sandbox); falls back to the reviewer subagent.
disable-model-invocation: true
---

# /review — a feature review by another model

A review by the same model repeats its own reasoning, so Codex reviews. The review happens before merging or at the end of a feature, not after every edit. In the prototype mode it runs when the human asks.

1. Find the base of the diff: the last version tag (`git describe --tags --abbrev=0`), the commit before the feature started, or what the human named. Check that `tools/py tools/gate.py --full` is green.
2. Save the diff and a brief:
   ```bash
   mkdir -p artifacts/review && STAMP=$(date +%Y%m%d-%H%M%S)
   git diff <base>..HEAD -- . ':!*/addons/*' > artifacts/review/$STAMP.diff
   ```
   The brief `artifacts/review/$STAMP-brief.md` holds:
   - what the feature does;
   - a link to the spec `docs/specs/…`, if there is one;
   - what to look at especially (hot-path perf, the invariants of AGENTS.md);
   - the feature's entries of `docs/gate-changes.md` (visible in that file's diff): gate changes that passed without the human — the gate reviewer's in production; in prototype every edit of a gate file outside the core, every accepted digest and every drop in the test count. Ask Codex to check, together with the rest of the diff, whether any of them weakens the gate.
3. Run Codex read-only:
   ```bash
   codex exec -s read-only -C "$PWD" -o artifacts/review/$STAMP-codex.md \
     "You are a reviewer. Read AGENTS.md, artifacts/review/$STAMP-brief.md and the diff artifacts/review/$STAMP.diff. Find real behaviour bugs, violations of the AGENTS.md invariants, hot-path perf problems and tests that prove nothing. No style remarks. Format: path:line — problem — why it matters — what to do; a one-line verdict at the end. Change no files."
   ```
   If Codex is unavailable or crashed, call the `reviewer` subagent with the same brief and diff.
4. Go through the remarks: what to fix now, what to postpone and why, what is wrong. Show the human a short list. Fix the serious ones with a test that is red first.
5. Show the human the feature's new entries of `docs/gate-changes.md`: the file, the reviewer's reason, one line on the gist of the edit. If there are none, say so. An edit the human disagrees with is reverted in a separate commit.
