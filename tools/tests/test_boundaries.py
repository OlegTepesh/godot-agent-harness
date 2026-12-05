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
FAKE_GODOT = """
    import json, sys
    import gate, godot

    COUNTS = {counts}  # tests per suite label; a missing label crashes before the JUnit report

    def fake_run(args, kind, timeout, **kw):
        output = "CHECK_ALL DONE files=1 failed=0\\n" if kind == "check" else ""
        label = kind.removeprefix("tests-")
        if kind.startswith("tests-") and label in COUNTS:
            report = gate.ARTIFACTS / "tests" / label / "run" / "results.xml"
            report.parent.mkdir(parents=True, exist_ok=True)
            cases = "".join(f'<testcase classname="t" name="t{{i}}"/>' for i in range(COUNTS[label]))
            report.write_text(f"<testsuites><testsuite>{{cases}}</testsuite></testsuites>")
        log = gate.ARTIFACTS / "logs" / f"{{kind}}.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(output)
        return godot.RunResult(kind, "ok", 0, [], log, 0.1, output)

    gate.godot.run = fake_run
    gate.step_scenarios = lambda accept_digests="": gate.Step("scenarios", True, info="scenarios")
    gate.step_window_smoke = lambda: gate.Step("window", True, info="window")
    gate.step_self_test = lambda: gate.Step("self-test", True, info="self-test")
    sys.argv = ["gate.py", *{argv}]
    code = gate.main()
    print(json.dumps({{"code": code, "counts": gate.read_json(gate.TEST_COUNTS, {{}})}}))
"""


def gate_cli(project: Project, argv: list[str], counts: dict[str, int]) -> dict:
    """gate.py's main() with its arguments, Godot replaced by a stand-in that reports `counts` tests per suite."""
    return project.python(FAKE_GODOT.format(counts=counts, argv=argv))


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


class TestCountCli(ProjectCase):
    def project_with_counts(self, mode: str) -> Project:
        project = self.project(mode)
        project.write("tools/baselines/test_counts.json", {"unit": 10, "all": 12})
        return project

    def test_prototype_accept_keeps_the_baseline_of_a_suite_that_did_not_finish(self) -> None:
        project = self.project_with_counts("prototype")
        out = gate_cli(project, ["--accept-test-count"], {"unit": 7})  # "all" crashes before its report
        self.assertEqual(out["code"], 1)
        self.assertEqual(out["counts"], {"unit": 7, "all": 12})
        self.assertIn("tests:unit: 10 → 7", project.journal())
        self.assertNotIn("tests:all", project.journal())

    def test_prototype_fast_with_a_crashed_suite_changes_nothing(self) -> None:
        project = self.project_with_counts("prototype")
        out = gate_cli(project, ["--fast"], {})
        self.assertEqual(out["code"], 1)
        self.assertEqual(out["counts"], {"unit": 10, "all": 12})
        self.assertEqual(project.journal(), "")

    def test_prototype_fast_accepts_and_journals_fewer_tests(self) -> None:
        project = self.project_with_counts("prototype")
        out = gate_cli(project, ["--fast"], {"unit": 7})
        self.assertEqual((out["code"], out["counts"]), (0, {"unit": 7, "all": 12}))
        self.assertIn("tests:unit: 10 → 7", project.journal())

    def test_production_fast_with_fewer_tests_is_red(self) -> None:
        project = self.project_with_counts("production")
        out = gate_cli(project, ["--fast"], {"unit": 7})
        self.assertEqual((out["code"], out["counts"]), (1, {"unit": 10, "all": 12}))

    def test_production_accept_keeps_the_baseline_of_a_suite_that_did_not_finish(self) -> None:
        # 1.7.2 cleared every count first, so "all" was lost; the human's accept means "fewer tests", not that
        project = self.project_with_counts("production")
        out = gate_cli(project, ["--accept-test-count"], {"unit": 7})
        self.assertEqual(out["counts"], {"unit": 7, "all": 12})
        self.assertEqual(project.journal(), "")


class Journal(ProjectCase):
    def test_an_unwritable_journal_keeps_the_old_baseline_and_the_gate_red(self) -> None:
        project = self.project("prototype")
        (project.dir / "docs" / "gate-changes.md").mkdir(parents=True)  # a directory: every write fails
        out = project.python("""
            import json, gate
            from types import SimpleNamespace
            gate.run_scenario = lambda name, seed, args, **kw: (SimpleNamespace(ok=True), {"digest": "new"}, [])
            step = gate.step_scenarios()
            print(json.dumps({"ok": step.ok, "lines": step.lines}))
        """)
        self.assertFalse(out["ok"])
        self.assertIn("journal", out["lines"][-1])
        self.assertEqual(json.loads(project.read("tools/baselines/digests.json")), {"probe@1": "old"})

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


class RngPins(unittest.TestCase):
    """The GDScript test pins a rejection in below(); the numbers come from this Python SplitMix64."""

    def test_the_pinned_rejection_really_rejects(self) -> None:
        mask = (1 << 64) - 1
        state = 1

        def raw() -> int:
            nonlocal state
            state = (state - 7046029254386353131) & mask
            z = state
            z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & mask
            z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & mask
            return z ^ (z >> 31)

        bound = 2 ** 31 + 1
        limit = 2 ** 32 - 2 ** 32 % bound
        self.assertGreaterEqual(raw() >> 32, limit)  # seed 1: the first draw is rejected


if __name__ == "__main__":
    unittest.main()
