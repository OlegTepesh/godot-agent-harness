#!/usr/bin/env python3
"""godot-agent-harness installer: new projects and integration into existing ones.

  python3 harness.py new <dir> --name "My Game" [--godot-dir game] [--no-venv] [--no-setup]
  python3 harness.py install <repo> [--godot-dir game] [--no-venv] [--no-setup]

new      Copy the template into an empty folder, set the project name, run setup and make the
         first commit.
install  Add the harness to an existing repository, or upgrade it (run again after updating
         godot-agent-harness). Harness-owned files are overwritten; project-owned files are created only
         when missing; AGENTS.md, CLAUDE.md, docs/godot47.md, .gitignore and .claude/settings.json are
         merged (the harness section between <!-- godot-harness:start/end --> markers is replaced, the
         project's text around it is kept; the markers keep the harness's former name on purpose);
         project.godot is patched by tools/harness_setup.py. Nothing is committed.

Mode (harness.json "mode"): a new project starts in "prototype". install keeps the mode a project has; a
project without the key gets "production", the behaviour it had, and the installer says so — it never makes
the gate of a living project softer on its own.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parent
TEMPLATE_GODOT = "game"
START = "<!-- godot-harness:start"
END = "<!-- godot-harness:end -->"
# "baselines" are measurements of a concrete project (digests, test counts, perf); the template's own stay home.
SKIP = shutil.ignore_patterns(".git", ".godot", "artifacts", "versions", ".venv", "__pycache__", "*.pyc", ".DS_Store",
                              "baselines")

# Harness-owned: overwritten on install/upgrade. Paths under TEMPLATE_GODOT are remapped to godot_dir.
HARNESS_OWNED = (
    "tools/common.py", "tools/godot.py", "tools/gate.py", "tools/check_file.py", "tools/guard.py",
    "tools/lint_resources.py", "tools/perf.py", "tools/capture.py", "tools/snapshot.py",
    "tools/precommit.py", "tools/harness_setup.py", "tools/contact_sheet.py", "tools/py", "tools/.gdignore",
    "tools/gate_reviewer.py", "tools/gate_reviewer.md", "tools/gate_reviewer_fixtures.json", "tools/approvals.py",
    "tools/githooks/", "tools/gate_fixtures/",
    "docs/flow.md", "docs/why-not-mcp.md", "docs/harness.md",
    ".claude/agents/explorer.md", ".claude/agents/visual-reviewer.md", ".claude/agents/reviewer.md",
    ".claude/skills/feature/", ".claude/skills/perf-check/", ".claude/skills/capture/",
    ".claude/skills/review/", ".claude/skills/version/", ".claude/settings.local.example.json",
    "game/harness/harness.gd", "game/harness/harness_options.gd", "game/harness/harness_scenario.gd",
    "game/harness/harness_perf.gd", "game/harness/harness_io.gd", "game/harness/check_all.gd",
    "game/harness/scenarios/smoke_boot.gd", "game/harness/scenarios/selftest_frozen.gd",
    "game/harness/scenarios/perf_probe.gd",
    "game/tests/unit/test_harness_options.gd", "tools/tests/",
)
# Project-owned: created only when missing (the project tunes them).
PROJECT_OWNED = (
    "tools/scenarios.json", "tools/perf_thresholds.json", "tools/log_allowlist.txt",
    "docs/decisions.md", "game/addons/gdUnit4/",
)
# The Godot reference: the harness section between the markers is replaced, the project's pitfalls below
# it are kept (merge_reference).
REFERENCE = "docs/godot47.md"
MODES = ("prototype", "production")
AUTONOMY = ("ask", "full")
# What "autonomy": "full" adds to permissions.allow in .claude/settings.json: any shell command and any file edit
# inside the project run without a permission prompt. The PreToolUse hook (guard.py) still judges every one of them.
AUTONOMY_ALLOW = ("Bash", "Edit(./**)")
# Rng and its test come together and only into a project without an Rng (install_rng): a project's Rng is its
# own, and replacing it would change every digest.
RNG_TEST = "game/tests/unit/test_rng.gd"


def norm(godot_dir: str) -> str:
    """"game", "./game/" -> "game"; "." or "" -> "" (project.godot at the repository root)."""
    return godot_dir.strip("/").removeprefix(".").strip("/")


def in_godot(godot_dir: str, path: str) -> str:
    return f"{godot_dir}/{path}" if godot_dir else path


def remap(path: str, godot_dir: str) -> str:
    prefix = TEMPLATE_GODOT + "/"
    return in_godot(godot_dir, path[len(prefix):]) if path.startswith(prefix) else path


def copy_entry(entry: str, target: Path, godot_dir: str, overwrite: bool) -> str | None:
    source = TEMPLATE / entry
    dest = target / remap(entry, godot_dir)
    if dest.exists() and not overwrite:
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(source, dest, ignore=SKIP)
    else:
        shutil.copy2(source, dest)
    return remap(entry, godot_dir)


def marked_section(text: str) -> str:
    return text[text.index(START): text.index(END) + len(END)]


def merge_marked(dest: Path, template_text: str, header_lines: tuple[str, ...] = ()) -> str:
    """Create the file from the template, or replace/append the harness section in it."""
    if not dest.exists():
        dest.write_text(template_text, encoding="utf-8")
        return "created"
    text = dest.read_text(encoding="utf-8")
    section = marked_section(template_text)
    if START in text and END in text:
        text = text[: text.index(START)] + section + text[text.index(END) + len(END):]
        result = "harness section updated"
    else:
        text = text.rstrip("\n") + "\n\n" + section + "\n"
        result = "harness section added"
    missing = [line for line in header_lines if line not in text.splitlines()]
    if missing:
        text = "\n".join(missing) + "\n" + text
    dest.write_text(text, encoding="utf-8")
    return result


def template_history_lines(path: str) -> set[str]:
    """Every line the template's file has had in any version (git history), so that the harness text of
    an older version is not mistaken for a project's addition. Without git: the current file only."""
    lines = set((TEMPLATE / path).read_text(encoding="utf-8").splitlines())
    try:
        revisions = subprocess.run(["git", "-C", str(TEMPLATE), "log", "--format=%H", "--", path],
                                   capture_output=True, text=True, timeout=30, check=True).stdout.split()
        for revision in revisions:
            old = subprocess.run(["git", "-C", str(TEMPLATE), "show", f"{revision}:{path}"],
                                 capture_output=True, text=True, timeout=30)
            if old.returncode == 0:
                lines.update(old.stdout.splitlines())
    except (OSError, subprocess.SubprocessError):
        pass
    return lines


def merge_reference(dest: Path, template_text: str) -> str:
    """docs/godot47.md: the harness section between the markers is replaced, the project section below it
    is kept. Up to version 1.3.0 the file had no markers and was overwritten whole, so a project's
    additions sit among the harness lines: every non-empty line that no template version ever had moves
    to the project section. Nothing the project found is lost."""
    if not dest.exists():
        return merge_marked(dest, template_text)
    text = dest.read_text(encoding="utf-8")
    if START in text and END in text:
        return merge_marked(dest, template_text)
    known = template_history_lines(REFERENCE)
    moved = [line for line in text.splitlines() if line.strip() and line not in known]
    merged = template_text.rstrip("\n") + "\n"
    if moved:
        merged += "\n" + "\n".join(moved) + "\n"
    dest.write_text(merged, encoding="utf-8")
    return "markers added" + (
        f"; {len(moved)} lines moved to the project's pitfalls — check them" if moved else "")


def autonomy_note(config: dict) -> tuple[str | None, str]:
    """(the autonomy to apply or None when the key is not one, a note for the human). A missing key is "ask"."""
    autonomy = config.get("autonomy", "ask")
    if not isinstance(autonomy, str) or autonomy not in AUTONOMY:
        return None, (f"! autonomy: {json.dumps(autonomy, ensure_ascii=False)} is unknown; the permissions in "
                      ".claude/settings.json are left as they are until you set \"ask\" or \"full\" in harness.json")
    if autonomy == "full":
        return autonomy, ("autonomy: full — shell commands and edits inside the project run without a permission "
                          "prompt; guard.py and the gate still judge them (docs/harness.md, \"Autonomy\")")
    return autonomy, "autonomy: ask — Claude Code asks as its permission mode says"


def apply_autonomy(permissions: dict, autonomy: str | None) -> None:
    """Put the rules of "full" into permissions.allow, or take them out for "ask". None leaves them alone."""
    if autonomy is None:
        return
    allow = [rule for rule in permissions.get("allow", []) if rule not in AUTONOMY_ALLOW]
    permissions["allow"] = ([*AUTONOMY_ALLOW] if autonomy == "full" else []) + allow


def merge_settings(dest: Path, autonomy: str | None = "ask") -> str:
    template = json.loads((TEMPLATE / ".claude/settings.json").read_text(encoding="utf-8"))
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        apply_autonomy(template["permissions"], autonomy)
        dest.write_text(json.dumps(template, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return "created"
    current = json.loads(dest.read_text(encoding="utf-8"))
    hooks = current.setdefault("hooks", {})
    for event, entries in template["hooks"].items():
        existing = hooks.setdefault(event, [])
        commands = {h.get("command") for e in existing for h in e.get("hooks", [])}
        for entry in entries:
            if not any(h["command"] in commands for h in entry["hooks"]):
                existing.append(entry)
        # A hook the project already has keeps its settings, but its timeout grows to the template's:
        # a newer harness may need longer (guard.py calling the gate reviewer).
        timeouts = {h["command"]: h["timeout"] for e in entries for h in e["hooks"] if "timeout" in h}
        for hook in (h for e in existing for h in e.get("hooks", [])):
            needed = timeouts.get(hook.get("command"))
            if needed is not None and hook.get("timeout", 0) < needed:
                hook["timeout"] = needed
    permissions = current.setdefault("permissions", {})
    for kind, rules in template["permissions"].items():
        merged = permissions.setdefault(kind, [])
        merged.extend(rule for rule in rules if rule not in merged)
    apply_autonomy(permissions, autonomy)
    current.setdefault("subagentPromptCacheTtl", template["subagentPromptCacheTtl"])
    dest.write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return "merged"


def write_config(target: Path, godot_dir: str) -> tuple[str, str]:
    """(what happened to harness.json, a note on the mode for the human)."""
    dest = target / "harness.json"
    template = json.loads((TEMPLATE / "harness.json").read_text(encoding="utf-8"))
    if dest.exists():
        config = json.loads(dest.read_text(encoding="utf-8"))
        config["harness_version"] = template["harness_version"]
        mode_note = mode_kept_or_set(config)
        added = [key for key in template if key not in config]  # keys of a newer harness, with defaults
        for key in added:
            config[key] = template[key]
        dest.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return "version updated, the project's settings untouched" + (
            f"; new keys with defaults: {', '.join(added)}" if added else ""), mode_note
    config = {key: value for key, value in template.items() if key != "mode"}
    mode_note = mode_kept_or_set(config)
    config["godot_dir"] = godot_dir or "."
    config["heavy_dirs"] = []  # an existing repo decides itself which folders leave git
    dest.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return ("created; heavy_dirs is empty — list the folders of heavy files to keep them out of git "
            "and version them with snapshot.py"), mode_note


def mode_kept_or_set(config: dict) -> str:
    """An installed project keeps its mode; without the key it gets "production" — the gate it had — and is told.
    A key that is there but not a mode (null included) is a configuration error the gate reports: left as it is."""
    if "mode" in config:
        mode = config["mode"]
        if isinstance(mode, str) and mode in MODES:
            return f"mode: {mode} (kept)"
        return (f"! mode: {json.dumps(mode, ensure_ascii=False)} is unknown and left as it is: the gate is red until "
                "you set \"prototype\" or \"production\" in harness.json")
    config["mode"] = "production"
    return ("! mode: production — harness.json had no \"mode\", so the project keeps the strict gate it had. "
            "A prototype can switch to \"prototype\" (docs/harness.md, \"Modes\"): changed digests, fewer tests and "
            "edits of non-core gate files are then accepted and journaled instead of waiting for you.")


def install_rng(target: Path, godot_dir: str) -> str:
    config = json.loads((target / "harness.json").read_text(encoding="utf-8"))
    game = target / godot_dir if godot_dir else target
    dest = game / config.get("rng_owner", "src/core/rng.gd")
    if dest.exists():
        return "already there"
    for script in game.rglob("*.gd"):
        if not {"addons", "tools", "artifacts"} & set(script.relative_to(target).parts) and re.search(r"^class_name\s+Rng\b", script.read_text(encoding="utf-8", errors="replace"), re.M):
            return f"NOT installed: class_name Rng already exists in {script.relative_to(target)} — set it as rng_owner"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(TEMPLATE / TEMPLATE_GODOT / "src/core/rng.gd", dest)
    test = copy_entry(RNG_TEST, target, godot_dir, overwrite=False)
    return "created" + (f", with its test {test}" if test else "")


def install(target: Path, godot_dir: str) -> list[str]:
    config_note, mode_note = write_config(target, godot_dir)
    report = [f"harness.json: {config_note}", mode_note]
    for entry in HARNESS_OWNED:
        copy_entry(entry, target, godot_dir, overwrite=True)
    report.append(f"harness files: {len(HARNESS_OWNED)} entries updated")
    created = [p for e in PROJECT_OWNED if (p := copy_entry(e, target, godot_dir, overwrite=False))]
    report.append("project files created: " + (", ".join(created) if created else "all were there"))
    report.append(f"Rng: {install_rng(target, godot_dir)}")
    agents = (TEMPLATE / "AGENTS.md").read_text(encoding="utf-8")
    claude = (TEMPLATE / "CLAUDE.md").read_text(encoding="utf-8")
    report.append(f"AGENTS.md: {merge_marked(target / 'AGENTS.md', agents)}")
    report.append(f"CLAUDE.md: {merge_marked(target / 'CLAUDE.md', claude, ('@AGENTS.md', '@docs/flow.md'))}")
    reference = (TEMPLATE / REFERENCE).read_text(encoding="utf-8")
    report.append(f"{REFERENCE}: {merge_reference(target / REFERENCE, reference)}")
    autonomy, note = autonomy_note(json.loads((target / "harness.json").read_text(encoding="utf-8")))
    report.append(f".claude/settings.json: {merge_settings(target / '.claude/settings.json', autonomy)}")
    report.append(note)
    return report


def run_setup(target: Path, extra: list[str]) -> int:
    return subprocess.run([sys.executable, str(target / "tools/harness_setup.py"), *extra], cwd=target).returncode


def cmd_new(args: argparse.Namespace) -> int:
    target = Path(args.dir).expanduser().resolve()
    args.godot_dir = norm(args.godot_dir)
    if not args.godot_dir:
        print("For a new project the Godot folder must be a subfolder (game by default)")
        return 1
    if target.exists() and any(target.iterdir()):
        print(f"{target} is not empty. For an existing project: python3 harness.py install {target}")
        return 1
    shutil.copytree(TEMPLATE, target, ignore=shutil.ignore_patterns(
        ".git", ".godot", "artifacts", "versions", ".venv", "__pycache__", "*.pyc", ".DS_Store", "baselines",
        "harness.py", "README.md", "README.*.md"), dirs_exist_ok=True)
    if args.godot_dir != TEMPLATE_GODOT:
        (target / TEMPLATE_GODOT).rename(target / args.godot_dir)
        for path in (target / ".gitignore",):
            text = path.read_text(encoding="utf-8").replace(f"{TEMPLATE_GODOT}/", f"{args.godot_dir}/")
            path.write_text(text, encoding="utf-8")
    write_config_path = target / "harness.json"
    config = json.loads(write_config_path.read_text(encoding="utf-8"))
    config["godot_dir"] = args.godot_dir
    config["heavy_dirs"] = ["art", f"{args.godot_dir}/assets"]
    config["mode"] = "prototype"  # a new game starts as a prototype; production is the human's switch later
    write_config_path.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    agents = target / "AGENTS.md"
    agents.write_text(agents.read_text(encoding="utf-8").replace("<Game title>", args.name), encoding="utf-8")
    (target / "README.md").write_text(
        f"# {args.name}\n\nA Godot 4.7 game with the godot-agent-harness: rules — `AGENTS.md`, "
        "workflow — `docs/flow.md`, how the harness works — `docs/harness.md`.\n", encoding="utf-8")
    print(f"Project created: {target}")
    print("Mode: prototype — the same checks, but changed digests, fewer tests and edits of non-core gate files are "
          "accepted and journaled (docs/gate-changes.md). Before a release switch to production: docs/harness.md, "
          "\"Modes\".")
    if args.no_setup:
        return 0
    extra = ["--name", args.name, "--commit"] + (["--no-venv"] if args.no_venv else [])
    return run_setup(target, extra)


def cmd_install(args: argparse.Namespace) -> int:
    target = Path(args.repo).expanduser().resolve()
    args.godot_dir = norm(args.godot_dir)
    if not (target / args.godot_dir / "project.godot").exists():
        print(f"No {args.godot_dir}/project.godot in {target}. Name the Godot project folder: --godot-dir <path>")
        return 1
    for line in install(target, args.godot_dir):
        print(line if line.startswith("!") else f"• {line}")
    if args.no_setup:
        return 0
    return run_setup(target, ["--no-venv"] if args.no_venv else [])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    new = sub.add_parser("new", help="new project from the template")
    new.add_argument("dir")
    new.add_argument("--name", required=True)
    install_parser = sub.add_parser("install", help="add to an existing repo or upgrade")
    install_parser.add_argument("repo")
    for p in (new, install_parser):
        p.add_argument("--godot-dir", default=TEMPLATE_GODOT, help="Godot project folder inside the repo")
        p.add_argument("--no-venv", action="store_true")
        p.add_argument("--no-setup", action="store_true")
    args = parser.parse_args()
    sys.stdout.reconfigure(line_buffering=True)
    return cmd_new(args) if args.command == "new" else cmd_install(args)


if __name__ == "__main__":
    sys.exit(main())
