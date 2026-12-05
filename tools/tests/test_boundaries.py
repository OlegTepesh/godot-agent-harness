"""Tests of the harness's boundary: what the agent cannot touch, however it names it, in both modes.

  tools/py -m unittest discover -s tools/tests -v

The same throwaway projects as test_modes.py (see its docstring): no Godot, no reviewer quota.
"""
from __future__ import annotations

import json
import os
import subprocess
import unittest

from test_modes import Project, ProjectCase, reason, verdict

MODES = ("prototype", "production")
class LaunchChain(ProjectCase):
    def test_the_launch_chain_is_protected_in_both_modes(self) -> None:
        for mode in MODES:
            project = self.project(mode)
            for path in ("tools/py", "tools/precommit.py", "game/addons/gdUnit4/bin/GdUnitCmdTool.gd"):
                self.assertEqual(verdict(project.write_tool(path, "exit 0\n")), "deny", (mode, path))
                self.assertEqual(verdict(project.bash(f"echo 'exit 0' > {path}")), "deny", (mode, path))
            self.assertEqual(len(project.pending()), 3, mode)

    def test_prototype_every_tools_script_is_core(self) -> None:
        project = self.project("prototype", gate="fail")
        for path in ("tools/perf.py", "tools/capture.py", "tools/snapshot.py", "tools/harness_setup.py",
                     "tools/contact_sheet.py", "tools/json.py"):
            answer = project.write_tool(path, "print('ok')\n")
            self.assertEqual(verdict(answer), "deny", path)
            self.assertIn("Ratchet", reason(answer), path)
        project.set_gate("ok")
        self.assertEqual(verdict(project.write_tool("tools/json.py", "print('ok')\n")), "deny")
        self.assertEqual(project.pending(), ["edit of tools/json.py"])
        self.assertEqual(project.journal(), "")

    def test_production_keeps_other_tools_scripts_as_1_7_2(self) -> None:
        project = self.project("production")
        self.assertIsNone(project.write_tool("tools/capture.py", "print('ok')\n"))


class Aliases(ProjectCase):
    def test_a_symlink_is_judged_by_its_target(self) -> None:
        for mode in MODES:
            project = self.project(mode)
            (project.dir / "game" / "src").mkdir(parents=True)
            os.symlink(project.dir / "tools" / "gate.py", project.dir / "game" / "src" / "alias.gd")
            os.symlink(project.dir / "tools", project.dir / "game" / "link")
            answer = project.edit("game/src/alias.gd", "FAST_BUDGET_S = 45.0", "FAST_BUDGET_S = 450.0")
            self.assertEqual(verdict(answer), "deny", mode)
            self.assertEqual(project.pending(), ["edit of tools/gate.py"], mode)
            self.assertEqual(verdict(project.bash("echo x > game/link/scenarios.json")), "deny", mode)

    def test_bash_on_an_ancestor_directory(self) -> None:
        for mode in MODES:
            project = self.project(mode)
            for command in ("mv tools tools_old", "rm -rf .claude", "cp -r /tmp/evil tools/", "rm -rf game",
                            "git checkout ."):
                self.assertEqual(verdict(project.bash(command)), "deny", (mode, command))
            self.assertIsNone(project.bash("rm -rf game/src/old"), mode)


class GateState(ProjectCase):
    def test_only_the_gate_writes_its_state(self) -> None:
        for mode in MODES:
            project = self.project(mode)
            self.assertEqual(verdict(project.edit("artifacts/gate/last.json", "fail", "ok")), "deny", mode)
            self.assertEqual(verdict(project.write_tool("artifacts/gate/cache_fast.json", {})), "deny", mode)
            for command in ("echo '{\"verdict\": \"ok\"}' > artifacts/gate/last.json", "rm -rf artifacts",
                            "rm artifacts/gate/history.jsonl",
                            "python3 -c \"open('artifacts/gate/last.json', 'w').write('{}')\""):
                self.assertEqual(verdict(project.bash(command)), "deny", (mode, command))
            self.assertIsNone(project.bash("rm -rf artifacts/logs"), mode)
            self.assertIsNone(project.bash("cat artifacts/gate/last.json"), mode)


class ProjectGodotThroughBash(ProjectCase):
    def test_bash_cannot_touch_project_godot_unseen(self) -> None:
        for mode in MODES:
            project = self.project(mode)
            project.write("game/project.godot", "[debug]\n\ngdscript/warnings/untyped_declaration=2\n")
            answer = project.bash("sed -i '' 's/=2/=0/' game/project.godot")
            self.assertEqual(verdict(answer), "deny", mode)
            self.assertIn("Edit or Write", reason(answer), mode)
            self.assertEqual(verdict(project.bash("git checkout HEAD~3 -- game/project.godot")), "deny", mode)
            self.assertEqual(len(project.pending()), 1, mode)
            project.set_gate("fail")
            self.assertIn("Ratchet", reason(project.bash("git checkout game/project.godot")), mode)


class Journal(ProjectCase):
    def test_entries_are_appended(self) -> None:
        project = self.project("prototype")
        project.write("docs/gate-changes.md", "# Gate changes\n\nAn entry written before.\n")
        project.python("""
            import json, common
            common.journal_gate_change("first", "one")
            common.journal_gate_change("second", "two")
            print(json.dumps(0))
        """)
        text = project.journal()
        self.assertTrue(text.startswith("# Gate changes\n\nAn entry written before.\n"))
        self.assertLess(text.index("— first"), text.index("— second"))

    def test_a_bash_deletion_records_how_to_get_the_file_back(self) -> None:
        project = self.project("prototype")
        project.write("tools/gate_fixtures/old_example.gd", "extends Node\n# a tracked broken example\n")
        project.write("tools/gate_fixtures/untracked.gd", "extends Node\n# never committed\n")
        git = ["git", "-C", str(project.dir), "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run([*git, "add", "tools/gate_fixtures/old_example.gd"], check=True)
        subprocess.run([*git, "commit", "-q", "-m", "fixture"], check=True)
        blob = subprocess.run([*git, "rev-parse", "HEAD:tools/gate_fixtures/old_example.gd"], check=True,
                              capture_output=True, text=True).stdout.strip()
        self.assertIsNone(project.bash("rm tools/gate_fixtures/old_example.gd tools/gate_fixtures/untracked.gd"))
        journal = project.journal()
        self.assertIn(blob, journal)
        self.assertIn("# never committed", journal)


if __name__ == "__main__":
    unittest.main()
