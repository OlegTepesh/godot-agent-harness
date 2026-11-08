#!/usr/bin/env python3
"""Set up (or re-check) godot-harness in this repository. Safe to run again.

  python3 tools/harness_setup.py [--no-venv] [--commit] [--name "Game"]

1. Godot binary is found and is 4.7.x (warning otherwise).
2. tools/.venv with Pillow (needed by capture.py) unless --no-venv.
3. project.godot: autoload Harness, strict typing warnings at Error (never lowered),
   GdUnit4 editor plugin; --name sets application/config/name.
4. .gitignore has the harness entries and the heavy_dirs from harness.json.
5. git repository exists; core.hooksPath -> tools/githooks (pre-commit gate).
6. Import, gate self-test and the fast gate; --commit commits the result when green.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

from common import GAME, GODOT_BIN, HEAVY_DIRS, ROOT, TOOLS, in_godot, mark_godot_ignored

AUTOLOAD_VALUE = '"*res://harness/harness.gd"'
GDUNIT_PLUGIN = "res://addons/gdUnit4/plugin.cfg"
STRICT_WARNINGS = ("untyped_declaration", "unsafe_property_access", "unsafe_method_access",
                   "unsafe_cast", "unsafe_call_argument", "confusable_capture_reassignment")
GITIGNORE_BASE = (in_godot(".godot/"), "artifacts/", "versions/", "builds/", "tools/.venv/",
                  "__pycache__/", "*.pyc", ".DS_Store", ".claude/settings.local.json")

Sections = list[tuple[str | None, list[str]]]


def say(mark: str, text: str) -> None:
    print(f"{mark} {text}")


# ---------------------------------------------------------------- project.godot

def split_sections(text: str) -> Sections:
    sections: Sections = [(None, [])]
    for line in text.splitlines():
        header = re.match(r"^\[([^\]]+)\]\s*$", line)
        if header:
            sections.append((header.group(1), []))
        else:
            sections[-1][1].append(line)
    return sections


def join_sections(sections: Sections) -> str:
    lines: list[str] = []
    for name, body in sections:
        if name is not None:
            lines.append(f"[{name}]")
        lines.extend(body)
    return "\n".join(lines).rstrip("\n") + "\n"


def get_value(sections: Sections, section: str, key: str) -> str | None:
    for name, body in sections:
        if name == section:
            for line in body:
                if "=" in line and line.split("=", 1)[0].strip() == key:
                    return line.split("=", 1)[1].strip()
    return None


def set_value(sections: Sections, section: str, key: str, value: str) -> None:
    for name, body in sections:
        if name != section:
            continue
        for index, line in enumerate(body):
            if "=" in line and line.split("=", 1)[0].strip() == key:
                body[index] = f"{key}={value}"
                return
        end = len(body)
        while end > 0 and not body[end - 1].strip():
            end -= 1
        body.insert(end, f"{key}={value}")
        return
    if sections[-1][1] and sections[-1][1][-1].strip():
        sections[-1][1].append("")
    sections.append((section, ["", f"{key}={value}", ""]))


def patch_project(path: Path, name: str | None) -> list[str]:
    """Returns human-readable notes; never lowers an existing setting."""
    notes: list[str] = []
    sections = split_sections(path.read_text(encoding="utf-8"))

    features = get_value(sections, "application", "config/features") or ""
    if "4.7" not in features:
        notes.append(f"config/features = {features or 'нет'}: проект не на 4.7 — откройте его в Godot 4.7 и сохраните")
    if name:
        set_value(sections, "application", "config/name", f'"{name}"')

    current = get_value(sections, "autoload", "Harness")
    if current is None:
        set_value(sections, "autoload", "Harness", AUTOLOAD_VALUE)
        notes.append("autoload Harness добавлен")
    elif current != AUTOLOAD_VALUE:
        notes.append(f"КОНФЛИКТ: autoload Harness уже занят ({current}) — переименуйте свой autoload")

    for warning in STRICT_WARNINGS:
        key = f"gdscript/warnings/{warning}"
        old = get_value(sections, "debug", key)
        if old is None or not old.isdigit() or int(old) < 2:
            set_value(sections, "debug", key, "2")
            notes.append(f"{key}=2 (было {old or 'по умолчанию'})")

    plugins = get_value(sections, "editor_plugins", "enabled")
    if plugins is None:
        set_value(sections, "editor_plugins", "enabled", f'PackedStringArray("{GDUNIT_PLUGIN}")')
        notes.append("плагин GdUnit4 включён")
    elif GDUNIT_PLUGIN not in plugins:
        inner = plugins[plugins.find("(") + 1: plugins.rfind(")")].strip()
        joined = f'{inner}, "{GDUNIT_PLUGIN}"' if inner else f'"{GDUNIT_PLUGIN}"'
        set_value(sections, "editor_plugins", "enabled", f"PackedStringArray({joined})")
        notes.append("плагин GdUnit4 добавлен к включённым")
    path.write_text(join_sections(sections), encoding="utf-8")
    return notes


# ---------------------------------------------------------------- environment

def check_godot() -> bool:
    try:
        version = subprocess.run([GODOT_BIN, "--version"], capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        say("✗", f"Godot не найден: {GODOT_BIN}. Укажите godot_bin в harness.json или переменную GODOT_BIN")
        return False
    mark = "✓" if version.startswith("4.7") else "!"
    note = "" if version.startswith("4.7") else " — обвязка проверена на 4.7.1, другие версии на свой риск"
    say(mark, f"Godot {version}{note}")
    return True


def ensure_venv() -> None:
    venv = TOOLS / ".venv"
    python = venv / "bin" / "python"
    if not python.exists():
        subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
    probe = subprocess.run([str(python), "-c", "import PIL"], capture_output=True)
    if probe.returncode != 0:
        install = subprocess.run([str(python), "-m", "pip", "install", "-q", "pillow"], capture_output=True, text=True)
        if install.returncode != 0:
            say("!", "Pillow не поставился (нужен только для capture.py): " + install.stderr.strip()[-200:])
            return
    version = subprocess.run([str(python), "--version"], capture_output=True, text=True).stdout.strip()
    say("✓", f"tools/.venv: {version} + Pillow")


def ensure_gitignore() -> None:
    path = ROOT / ".gitignore"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    wanted = list(GITIGNORE_BASE) + [d.rstrip("/") + "/" for d in HEAVY_DIRS]
    missing = [w for w in wanted if w not in lines]
    if missing:
        block = ["", "# godot-harness", *missing] if lines else ["# godot-harness", *missing]
        path.write_text("\n".join(lines + block).strip("\n") + "\n", encoding="utf-8")
        say("✓", f".gitignore: добавлено {len(missing)} строк")
    else:
        say("✓", ".gitignore в порядке")


def git(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=check)


def ensure_git() -> None:
    if git("rev-parse", "--is-inside-work-tree", check=False).returncode != 0:
        git("init", "-b", "main")
        say("✓", "git init")
    git("config", "core.hooksPath", "tools/githooks")
    say("✓", "git pre-commit гейт подключён (core.hooksPath = tools/githooks)")


def run_tool(*args: str) -> int:
    python = TOOLS / "py"
    return subprocess.run([str(python), *args], cwd=ROOT).returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--no-venv", action="store_true", help="skip tools/.venv (capture.py needs Pillow)")
    parser.add_argument("--commit", action="store_true", help="commit everything when the gate is green")
    parser.add_argument("--name", default=None, help="set application/config/name")
    args = parser.parse_args()

    sys.stdout.reconfigure(line_buffering=True)
    print(f"godot-harness: настройка {ROOT}")
    if not check_godot():
        return 3
    if not args.no_venv:
        ensure_venv()
    project = GAME / "project.godot"
    if not project.exists():
        say("✗", f"нет {project.relative_to(ROOT)}: создайте проект в Godot или поправьте godot_dir в harness.json")
        return 1
    for note in patch_project(project, args.name):
        say("•", f"project.godot: {note}")
    for service in (TOOLS, ROOT / "artifacts", ROOT / "versions"):
        mark_godot_ignored(service)
    ensure_gitignore()
    ensure_git()

    print("\n— быстрый гейт проекта (первый запуск делает импорт) —")
    fast = run_tool(str(TOOLS / "gate.py"), "--fast", "--no-cache")
    print("\n— самотест гейта (нарочно сломанные примеры должны покраснеть) —")
    self_test = run_tool(str(TOOLS / "gate.py"), "--self-test")

    if args.commit and self_test == 0 and fast == 0:
        git("add", "-A")
        commit = git("commit", "-q", "-m", "chore: подключена обвязка godot-harness", check=False)
        say("✓" if commit.returncode == 0 else "!", "коммит" if commit.returncode == 0 else commit.stdout + commit.stderr)

    print("\nДальше:")
    if fast != 0:
        print("  • Гейт красный: обычно это старый код, который не проходит строгую типизацию. Почините по списку выше.")
    print("  • Эталоны дайджестов (откроется окно): tools/py tools/gate.py --accept-digests")
    print("  • Базовая линия перфа на этой машине (окно ~90 с): tools/py tools/perf.py --repeat 3 --accept")
    print("  • Заполните шапку AGENTS.md (жанр, стиль, платформы) и раздел «Инварианты проекта».")
    print("  • Перезапустите Claude Code в этой папке: хуки и CLAUDE.md подхватятся (/hooks — посмотреть).")
    return 0 if self_test == 0 and fast == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
