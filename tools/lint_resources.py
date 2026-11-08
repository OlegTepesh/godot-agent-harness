#!/usr/bin/env python3
"""Text linter for the Godot project, run by the gate and after each edit.

.tscn/.tres: ext_resource paths exist, UIDs are not invented, ids are unique and referenced ids
exist, node parents exist. .gd: no Godot 3 API, no global RNG in game code (use Rng).
New rules follow the "corrected twice" rule: a mistake the agent repeated becomes a check here.

  tools/py tools/lint_resources.py [paths...]   # default: the whole Godot project (without addons)
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

from common import GAME, GAME_CODE_DIR, GLOBAL_RNG, RNG_OWNER, code_only, godot3_issues, project_files, rel, res_to_path

SKIP_PARTS = {".godot", "addons"}
_SECTION = re.compile(r"^\[(\w+)(.*)\]\s*$")
_ATTR = re.compile(r'(\w+)="([^"]*)"')
_EXT_REF = re.compile(r'ExtResource\(\s*"([^"]+)"\s*\)')
_SUB_REF = re.compile(r'SubResource\(\s*"([^"]+)"\s*\)')
_UID_LINE = re.compile(r'^uid="?(uid://[a-z0-9]+)"?', re.M)


@dataclass(frozen=True)
class LintIssue:
    path: str
    line: int
    message: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.message}"


def lint_file(path: Path, game: Path = GAME) -> list[LintIssue]:
    suffix = path.suffix
    if suffix in (".tscn", ".tres"):
        return _lint_resource(path, game)
    if suffix == ".gd":
        return _lint_script(path, game)
    return []


def lint_tree(game: Path = GAME) -> list[LintIssue]:
    issues: list[LintIssue] = []
    for path in project_files(game):
        if path.suffix in (".tscn", ".tres", ".gd") and not SKIP_PARTS & set(path.relative_to(game).parts):
            issues += lint_file(path, game)
    return issues


def _known_uid(target: Path) -> str | None:
    """UID Godot stored for a file: <file>.uid for scripts/shaders, uid= in <file>.import for assets."""
    for side in (target.with_name(target.name + ".uid"), target.with_name(target.name + ".import")):
        if side.exists():
            match = _UID_LINE.search(side.read_text(encoding="utf-8", errors="replace"))
            if match:
                return match.group(1)
    if target.suffix in (".tscn", ".tres") and target.exists():
        header = target.read_text(encoding="utf-8", errors="replace").split("\n", 1)[0]
        attrs = dict(_ATTR.findall(header))
        return attrs.get("uid")
    return None


def _lint_resource(path: Path, game: Path) -> list[LintIssue]:
    name = rel(path)
    issues: list[LintIssue] = []
    ext_ids: dict[str, int] = {}
    sub_ids: dict[str, int] = {}
    references: list[tuple[str, str, int]] = []
    nodes: set[str] = set()
    instanced: set[str] = set()
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    for number, line in enumerate(lines, 1):
        section = _SECTION.match(line)
        if section:
            kind, rest = section.groups()
            attrs = dict(_ATTR.findall(rest))
            if kind == "ext_resource":
                issues += _check_ext(attrs, name, number, game)
                _remember_id(attrs.get("id"), ext_ids, name, number, issues, "ext_resource")
            elif kind == "sub_resource":
                _remember_id(attrs.get("id"), sub_ids, name, number, issues, "sub_resource")
            elif kind == "node":
                issues += _check_node(attrs, nodes, instanced, name, number)
            if "instance" in rest:
                references += [("ext", ref, number) for ref in _EXT_REF.findall(rest)]
            continue
        references += [("ext", ref, number) for ref in _EXT_REF.findall(line)]
        references += [("sub", ref, number) for ref in _SUB_REF.findall(line)]
    for kind, ref, number in references:
        table = ext_ids if kind == "ext" else sub_ids
        if ref not in table:
            label = "ExtResource" if kind == "ext" else "SubResource"
            issues.append(LintIssue(name, number, f'{label}("{ref}") refers to a missing id'))
    return issues


def _check_ext(attrs: dict[str, str], name: str, number: int, game: Path) -> list[LintIssue]:
    res_path = attrs.get("path", "")
    if not res_path.startswith("res://"):
        return [LintIssue(name, number, f"ext_resource without a res:// path: {res_path!r}")]
    target = res_to_path(res_path, game)
    if not target.exists():
        return [LintIssue(name, number, f"ext_resource points to a missing file {res_path}")]
    uid = attrs.get("uid")
    known = _known_uid(target)
    if uid and known and uid != known:
        return [LintIssue(name, number, f"UID {uid} does not match the UID of {res_path} ({known}); "
                                        "do not invent UIDs — write the path without uid")]
    if uid and not known:
        return [LintIssue(name, number, f"UID {uid} of {res_path} is recorded nowhere — drop the uid, keep the path")]
    return []


def _remember_id(ident: str | None, table: dict[str, int], name: str, number: int,
                 issues: list[LintIssue], label: str) -> None:
    if ident is None:
        issues.append(LintIssue(name, number, f"{label} without id"))
    elif ident in table:
        issues.append(LintIssue(name, number, f'duplicate id "{ident}" ({label}, first on line {table[ident]})'))
    else:
        table[ident] = number


def _check_node(attrs: dict[str, str], nodes: set[str], instanced: set[str],
                name: str, number: int) -> list[LintIssue]:
    node_name = attrs.get("name", "")
    parent = attrs.get("parent")
    if parent is None:
        path = "."
    else:
        under_instance = any(parent == i or parent.startswith(i + "/") for i in instanced)
        if parent != "." and parent not in nodes and not under_instance:
            return [LintIssue(name, number, f'node "{node_name}": parent "{parent}" is not declared above')]
        path = node_name if parent == "." else f"{parent}/{node_name}"
    nodes.add(path)
    if "instance" in attrs or attrs.get("instance_placeholder"):
        instanced.add(path)
    return []


def _lint_script(path: Path, game: Path) -> list[LintIssue]:
    name = rel(path)
    text = path.read_text(encoding="utf-8", errors="replace")
    issues = [LintIssue(name, n, f"Godot 3 syntax: \"{token}\" → {hint}") for n, token, hint in godot3_issues(text)]
    in_project = path.resolve().relative_to(game.resolve()).as_posix()
    if in_project.startswith(GAME_CODE_DIR + "/") and in_project != RNG_OWNER:
        for number, line in enumerate(text.splitlines(), 1):
            code = code_only(line)
            match = GLOBAL_RNG.search(code)
            if match:
                issues.append(LintIssue(name, number, f"global {match.group(1)}() in game code — only through Rng "
                                                      f"({RNG_OWNER}), otherwise the seed does not reproduce the run"))
            if "RandomNumberGenerator.new(" in code:
                issues.append(LintIssue(name, number, "own RandomNumberGenerator in game code — use Rng"))
    return issues


def main(argv: list[str]) -> int:
    paths = [Path(a).resolve() for a in argv]
    issues: list[LintIssue] = []
    if paths:
        for p in paths:
            issues += lint_file(p)
    else:
        issues = lint_tree()
    for issue in issues:
        print(issue)
    print(f"lint: {len(issues)} problems")
    return 1 if issues else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
