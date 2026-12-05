"""Tests of the harness itself: the prototype and production modes, the installer's mode, the portable lock.

  tools/py -m unittest discover -s tools/tests -v

Every test builds a throwaway project — this harness's tools/*.py, a harness.json in the mode under test, a few
gate files — and runs the real scripts there as subprocesses. Nothing touches this repository's baselines, queue
or journal; Godot never starts; the gate reviewer is "off", so no Codex or Claude quota is spent.
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from typing import Any

TOOLS = Path(__file__).resolve().parent.parent
ROOT = TOOLS.parent
SCENARIOS = {
    "headless": [
        {"scenario": "probe", "seeds": [1], "args": [], "digest": True},
        {"scenario": "extra", "seeds": [1], "args": [], "digest": False},
    ],
    "not_in_gate": {},
    "window": [],
}
NO_MODE = object()


class Project:
    """A throwaway project with this harness's tools (or the given scripts: name → text) and harness.json in the
    given mode."""

    def __init__(self, mode: Any, gate: str = "ok", scripts: dict[str, str] | None = None) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="harness-mode-")).resolve()
        (self.dir / "tools").mkdir()
        if scripts is None:
            for script in TOOLS.glob("*.py"):
                shutil.copy2(script, self.dir / "tools" / script.name)
        else:
            for name, text in scripts.items():
                (self.dir / "tools" / name).write_text(text, encoding="utf-8")
        shutil.copy2(TOOLS / "log_allowlist.txt", self.dir / "tools" / "log_allowlist.txt")
        config = {"gate_reviewer": "off", "human_decisions": "defer"}
        if mode is not NO_MODE:
            config["mode"] = mode
        self.write("harness.json", config)
        self.write("tools/scenarios.json", SCENARIOS)
        self.write("tools/baselines/digests.json", {"probe@1": "old"})
        self.write("tools/baselines/test_counts.json", {"unit": 10})
        self.set_gate(gate)

    def close(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)

    def write(self, path: str, data: Any) -> None:
        target = self.dir / path
        target.parent.mkdir(parents=True, exist_ok=True)
        text = data if isinstance(data, str) else json.dumps(data, indent=2) + "\n"
        target.write_text(text, encoding="utf-8")

    def read(self, path: str) -> str:
        target = self.dir / path
        return target.read_text(encoding="utf-8") if target.exists() else ""

    def set_gate(self, verdict: str) -> None:
        self.write("artifacts/gate/last.json", {"verdict": verdict})

    def python(self, code: str) -> Any:
        """Run code with the project's tools importable; the last line of its output is JSON."""
        run = subprocess.run([sys.executable, "-c", textwrap.dedent(code)], cwd=self.dir / "tools",
                             capture_output=True, text=True, timeout=60)
        if run.returncode != 0:
            raise AssertionError(f"the snippet failed:\n{run.stderr}")
        return json.loads(run.stdout.strip().splitlines()[-1])

    def hook(self, tool_name: str, tool_input: dict) -> dict | None:
        """The PreToolUse hook's answer (None when it stays silent)."""
        payload = {"tool_name": tool_name, "tool_input": tool_input, "cwd": str(self.dir)}
        run = subprocess.run([sys.executable, str(self.dir / "tools" / "guard.py")], input=json.dumps(payload),
                             capture_output=True, text=True, timeout=60)
        if run.returncode != 0:
            raise AssertionError(f"guard.py failed:\n{run.stderr}")
        return json.loads(run.stdout) if run.stdout.strip() else None

    def bash(self, command: str) -> dict | None:
        return self.hook("Bash", {"command": command})

    def edit(self, path: str, old: str, new: str) -> dict | None:
        return self.hook("Edit", {"file_path": str(self.dir / path), "old_string": old, "new_string": new})

    def multi_edit(self, path: str, *pairs: tuple[str, str]) -> dict | None:
        edits = [{"old_string": old, "new_string": new} for old, new in pairs]
        return self.hook("MultiEdit", {"file_path": str(self.dir / path), "edits": edits})

    def write_tool(self, path: str, data: Any) -> dict | None:
        content = data if isinstance(data, str) else json.dumps(data, indent=2) + "\n"
        return self.hook("Write", {"file_path": str(self.dir / path), "content": content})

    def journal(self) -> str:
        return self.read("docs/gate-changes.md")

    def pending(self) -> list[str]:
        data = json.loads(self.read("artifacts/gate/pending.json") or "{}")
        return [item["summary"] for item in data.get("items", [])]


def verdict(answer: dict | None) -> str | None:
    return answer["hookSpecificOutput"]["permissionDecision"] if answer else None


def reason(answer: dict | None) -> str:
    return answer["hookSpecificOutput"]["permissionDecisionReason"] if answer else ""


class ProjectCase(unittest.TestCase):
    def project(self, mode: Any, gate: str = "ok", scripts: dict[str, str] | None = None) -> Project:
        project = Project(mode, gate, scripts)
        self.addCleanup(project.close)
        return project


class Digests(ProjectCase):
    @staticmethod
    def scenarios(project: Project, digest: str = "new") -> dict:
        """step_scenarios with a stand-in for Godot whose every run ends with the given digest."""
        return project.python(f"""
            import json, gate
            from types import SimpleNamespace
            gate.run_scenario = lambda name, seed, args, **kw: (SimpleNamespace(ok=True), {{"digest": "{digest}"}}, [])
            step = gate.step_scenarios()
            report = gate.GateResult("full", [step], 1.0).report()
            print(json.dumps({{"ok": step.ok, "lines": step.lines, "info": step.info, "report": report}}))
        """)

    def test_production_changed_digest_is_red_and_its_accept_waits_for_the_human(self) -> None:
        project = self.project("production")
        out = self.scenarios(project)
        self.assertFalse(out["ok"])
        self.assertIn("digest changed (old → new)", out["lines"][0])
        self.assertIn("--accept-digests (the human confirms)", out["lines"][0])
        self.assertTrue(out["report"].startswith("GATE FAIL full [production]"))
        self.assertEqual(json.loads(project.read("tools/baselines/digests.json")), {"probe@1": "old"})
        self.assertEqual(project.journal(), "")
        answer = project.bash("tools/py tools/gate.py --accept-digests")
        self.assertEqual(verdict(answer), "deny")
        self.assertEqual(project.pending(), ["accept changed digests (--accept-digests)"])

    def test_prototype_changed_digest_is_green_and_journaled(self) -> None:
        project = self.project("prototype")
        out = self.scenarios(project)
        self.assertTrue(out["ok"], out["lines"])
        self.assertEqual(out["info"], "2 runs, 1 digest(s) accepted and journaled")
        self.assertTrue(out["report"].startswith("GATE OK full [prototype]: "))
        self.assertEqual(json.loads(project.read("tools/baselines/digests.json")), {"probe@1": "new"})
        self.assertIn("`probe@1`: old → new", project.journal())
        self.assertIsNone(project.bash("tools/py tools/gate.py --accept-digests"))
        self.assertEqual(project.pending(), [])

    def test_prototype_same_digest_writes_nothing(self) -> None:
        project = self.project("prototype")
        out = self.scenarios(project, digest="old")
        self.assertTrue(out["ok"])
        self.assertEqual(out["info"], "2 runs")
        self.assertEqual(project.journal(), "")

    def test_prototype_missing_digest_is_stored_and_journaled(self) -> None:
        project = self.project("prototype")
        project.write("tools/baselines/digests.json", {})
        self.assertTrue(self.scenarios(project)["ok"])
        self.assertIn("`probe@1`: none → new", project.journal())

    def test_an_empty_digest_is_red_in_both_modes(self) -> None:
        for mode in ("prototype", "production"):
            project = self.project(mode)
            out = self.scenarios(project, digest="")
            self.assertFalse(out["ok"], mode)
            self.assertIn("left no digest", out["lines"][0], mode)
            self.assertEqual(json.loads(project.read("tools/baselines/digests.json")), {"probe@1": "old"}, mode)

    def test_production_missing_digest_is_red(self) -> None:
        project = self.project("production")
        project.write("tools/baselines/digests.json", {})
        out = self.scenarios(project)
        self.assertFalse(out["ok"])
        self.assertIn("--accept-new-digests", out["lines"][0])


class Summary(ProjectCase):
    def test_the_summary_line_names_the_mode(self) -> None:
        code = """
            import gate, json
            ok = gate.GateResult("fast", [gate.Step("lint", True, info="lint")], 1.0).report()
            red = gate.GateResult("full", [gate.Step("lint", False, ["x"], "lint")], 1.0).report()
            print(json.dumps([ok, red.splitlines()[0]]))
        """
        self.assertEqual(self.project("production").python(code),
                         ["GATE OK fast [production]: lint — 1.0 s", "GATE FAIL full [production] — 1.0 s"])
        self.assertEqual(self.project("prototype").python(code)[0], "GATE OK fast [prototype]: lint — 1.0 s")

    def test_a_mode_switch_invalidates_the_fast_cache(self) -> None:
        project = self.project("prototype")
        code = "import gate, json; print(json.dumps(gate.change_fingerprint()))"
        before = project.python(code)
        project.write("harness.json", {"mode": "production", "gate_reviewer": "off", "human_decisions": "defer"})
        self.assertNotEqual(project.python(code), before)


class PerfRegression(ProjectCase):
    @staticmethod
    def accept_regression(project: Project) -> dict:
        """perf.py --accept --allow-regression with a stand-in for Godot that measures a regression."""
        project.write("tools/perf_thresholds.json", {"gate_step": 1000, "regression_pct": 15})
        return project.python("""
            import json, sys, perf
            step = {"p95": 30.0, "gpu_p95": None}
            perf.run_once = lambda args, index, out_dir: ({"n=1000": step}, [])
            perf.merge_runs = lambda runs: runs[0]
            perf.judge = lambda current, baseline, limits: ("fail", ["n=1000: p95 worse by 40%"])
            perf.table = lambda current, baseline: ""
            perf.write_json(perf.baseline_path("probe"), {"steps": {"n=1000": {"p95": 20.0}}})
            sys.argv = ["perf.py", "--scenario", "probe", "--accept", "--allow-regression"]
            code = perf.main()
            print(json.dumps({"code": code, "baseline": perf.read_json(perf.baseline_path("probe"), {})["steps"]}))
        """)

    def test_prototype_journals_an_accepted_regression(self) -> None:
        project = self.project("prototype")
        self.assertIsNone(project.bash("tools/py tools/perf.py --accept --allow-regression"))
        out = self.accept_regression(project)
        self.assertEqual(out["code"], 0)
        self.assertEqual(out["baseline"]["n=1000"]["p95"], 30.0)
        self.assertIn("prototype: a perf regression accepted as the baseline", project.journal())
        self.assertIn("p95 worse by 40%", project.journal())

    def test_production_regression_is_the_humans(self) -> None:
        project = self.project("production")
        self.assertEqual(verdict(project.bash("tools/py tools/perf.py --accept --allow-regression")), "deny")
        self.assertEqual(project.pending(), ["accept a perf regression (--allow-regression)"])
        self.assertEqual(self.accept_regression(project)["code"], 0)  # the human ran it: no journal entry
        self.assertEqual(project.journal(), "")


class TestCount(ProjectCase):
    @staticmethod
    def count(project: Project, total: int) -> dict:
        return project.python(f"""
            import json, gate
            step = gate._check_test_count(gate.Step("tests:unit", True, info="{total} tests"), "unit", {total})
            print(json.dumps({{"ok": step.ok, "lines": step.lines, "info": step.info}}))
        """)

    def test_production_fewer_tests_are_red(self) -> None:
        project = self.project("production")
        out = self.count(project, 7)
        self.assertFalse(out["ok"])
        self.assertIn("fewer tests: 10 before, 7 now", out["lines"][0])
        self.assertEqual(json.loads(project.read("tools/baselines/test_counts.json")), {"unit": 10})
        self.assertEqual(verdict(project.bash("tools/py tools/gate.py --accept-test-count")), "deny")

    def test_prototype_fewer_tests_are_accepted_and_journaled(self) -> None:
        project = self.project("prototype")
        out = self.count(project, 7)
        self.assertTrue(out["ok"])
        self.assertEqual(out["info"], "7 tests (3 fewer: accepted, journaled)")
        self.assertEqual(json.loads(project.read("tools/baselines/test_counts.json")), {"unit": 7})
        self.assertIn("tests:unit: 10 → 7", project.journal())
        self.assertIsNone(project.bash("tools/py tools/gate.py --accept-test-count"))


class ProtectedFiles(ProjectCase):
    WEAKER = {**SCENARIOS, "headless": SCENARIOS["headless"][:1]}  # the scenario "extra" is gone

    def test_prototype_core_edit_still_needs_the_human(self) -> None:
        project = self.project("prototype")
        answer = project.edit("tools/gate.py", "FAST_BUDGET_S = 45.0", "FAST_BUDGET_S = 450.0")
        self.assertEqual(verdict(answer), "deny")
        self.assertIn("core of the gate's protection", reason(answer))
        answer = project.write_tool("harness.json", {"mode": "prototype", "gate_reviewer": "off", "x": 1})
        self.assertEqual(verdict(answer), "deny")
        self.assertEqual(project.pending(), ["edit of tools/gate.py", "edit of harness.json"])
        self.assertEqual(project.journal(), "")

    def test_prototype_core_is_closed_while_the_gate_is_red(self) -> None:
        project = self.project("prototype", gate="fail")
        answer = project.edit("tools/guard.py", "Silent = allow.", "Silent = allow!")
        self.assertEqual(verdict(answer), "deny")
        self.assertIn("Ratchet", reason(answer))
        self.assertEqual(project.pending(), [])

    def test_prototype_non_core_weakening_passes_and_is_journaled_even_on_red(self) -> None:
        project = self.project("prototype", gate="fail")
        answer = project.write_tool("tools/scenarios.json", self.WEAKER)
        self.assertEqual(verdict(answer), "allow")
        self.assertIn("prototype mode", reason(answer))
        self.assertIn("`tools/scenarios.json` — prototype: passed without the reviewer", project.journal())
        self.assertIn('"scenario": "extra"', project.journal())  # the removed lines are in the journaled diff
        self.assertEqual(project.pending(), [])

    def test_production_non_core_weakening_goes_to_the_human(self) -> None:
        project = self.project("production")
        answer = project.write_tool("tools/scenarios.json", self.WEAKER)
        self.assertEqual(verdict(answer), "deny")
        self.assertEqual(project.pending(), ["edit of tools/scenarios.json"])
        project.set_gate("fail")
        self.assertIn("Ratchet", reason(project.write_tool("tools/scenarios.json", self.WEAKER)))
        self.assertEqual(project.journal(), "")

    def test_tightening_passes_silently_in_both_modes(self) -> None:
        stricter = {**SCENARIOS, "headless": SCENARIOS["headless"] + [{"scenario": "new", "seeds": [1], "args": []}]}
        for mode in ("prototype", "production"):
            project = self.project(mode)
            self.assertIsNone(project.write_tool("tools/scenarios.json", stricter), mode)
            self.assertEqual(project.journal(), "", mode)

    def test_prototype_new_allowlist_lines_wait_for_the_human(self) -> None:
        # a list of known errors would not do: each of these hides real errors from a search() over the message
        lines = ("Parse Error  # noisy", "^Assertion failed: ", "Identifier .* not declared  # noisy",
                 "Division by zero  # a warm-up line", "^(?!Parse|Failed).*  # everything else",
                 "Shader cache miss for 'toon'  # a warm-up line of the toon shader, harmless")
        project = self.project("prototype")
        last = project.read("tools/log_allowlist.txt").rstrip("\n").splitlines()[-1]
        for line in lines:
            answer = project.edit("tools/log_allowlist.txt", last, last + "\n" + line)
            self.assertEqual(verdict(answer), "deny", line)
            self.assertIn("the human decides", reason(answer), line)
        self.assertEqual(len(project.pending()), len(lines))
        self.assertEqual(project.journal(), "")
        project.set_gate("fail")
        self.assertIn("Ratchet", reason(project.edit("tools/log_allowlist.txt", last, last + "\nAny line  # r")))

    def test_prototype_allowlist_removals_and_reasons_pass(self) -> None:
        project = self.project("prototype", gate="fail")
        text = project.read("tools/log_allowlist.txt")
        last = text.rstrip("\n").splitlines()[-1]
        reworded = last.split("  #", 1)[0] + "  # the GdUnit4 runner's port-0 trick, second line"
        self.assertEqual(verdict(project.edit("tools/log_allowlist.txt", last, reworded)), "allow")
        self.assertEqual(verdict(project.edit("tools/log_allowlist.txt", last + "\n", "")), "allow")
        self.assertIn("`tools/log_allowlist.txt` — prototype", project.journal())
        self.assertEqual(project.pending(), [])

    def test_prototype_bash_deletes_gate_files_but_never_rewrites_them(self) -> None:
        project = self.project("prototype")
        for command in ("rm tools/gate_fixtures/old_example.gd", "git rm -q tools/baselines/digests.json",
                        "cd tools && rm scenarios.json"):
            self.assertIsNone(project.bash(command), command)
            self.assertIn(command, project.journal())
        for command in ("git checkout tools/scenarios.json", "git checkout main -- tools/log_allowlist.txt",
                        "mv /tmp/broad.txt tools/log_allowlist.txt", "cp /tmp/old.json tools/scenarios.json",
                        "echo '{}' > tools/scenarios.json", "rm tools/scenarios.json && echo x > tools/perf.py",
                        "git restore --source=HEAD~3 tools/baselines/digests.json", "truncate -s 0 tools/scenarios.json"):
            answer = project.bash(command)
            self.assertEqual(verdict(answer), "deny", command)
            self.assertIn("Edit or Write", reason(answer), command)
        self.assertEqual(project.pending(), [])

    def test_production_bash_restore_needs_the_human(self) -> None:
        project = self.project("production")
        self.assertEqual(verdict(project.bash("git checkout tools/scenarios.json")), "deny")
        self.assertEqual(len(project.pending()), 1)

    def test_prototype_bash_on_core_and_non_core_together_needs_the_human(self) -> None:
        project = self.project("prototype")
        self.assertEqual(verdict(project.bash("rm tools/scenarios.json tools/gate.py")), "deny")
        self.assertEqual(len(project.pending()), 1)
        self.assertEqual(project.journal(), "")

    def test_prototype_core_includes_every_piece_of_verdict_code(self) -> None:
        project = self.project("prototype")
        for path in ("tools/check_file.py", "tools/lint_resources.py", "tools/godot.py", "game/harness/harness.gd",
                     "game/harness/harness_scenario.gd", "game/harness/check_all.gd", "tools/githooks/pre-commit",
                     ".claude/settings.json", "docs/gate-changes.md"):
            self.assertEqual(verdict(project.write_tool(path, "weakened\n")), "deny", path)
        self.assertEqual(len(project.pending()), 9)
        self.assertEqual(project.journal(), "")

    def test_multi_edit_follows_the_same_rules(self) -> None:
        project = self.project("prototype")
        core = project.multi_edit("tools/gate.py", ("FAST_BUDGET_S = 45.0", "FAST_BUDGET_S = 450.0"),
                                  ("RELEASE_AFTER_BLOCKS = 4", "RELEASE_AFTER_BLOCKS = 1"))
        self.assertEqual(verdict(core), "deny")
        self.assertEqual(project.pending(), ["edit of tools/gate.py"])
        non_core = project.multi_edit("tools/scenarios.json", ('"digest": true', '"digest": false'),
                                      ('"scenario": "extra"', '"scenario": "extra_renamed"'))
        self.assertEqual(verdict(non_core), "allow")
        self.assertIn("`tools/scenarios.json` — prototype", project.journal())

    def test_bash_restore_of_a_core_file_needs_the_human_in_prototype(self) -> None:
        project = self.project("prototype")
        self.assertEqual(verdict(project.bash("git checkout tools/gate.py")), "deny")
        self.assertEqual(len(project.pending()), 1)

    def test_install_needs_the_human_in_both_modes(self) -> None:
        for mode in ("prototype", "production"):
            project = self.project(mode)
            self.assertEqual(verdict(project.bash("python3 harness.py install .")), "deny", mode)

    def test_raw_godot_binary(self) -> None:
        project = self.project("production")
        for command in ("/Applications/Godot.app/Contents/MacOS/Godot --headless", "godot --headless"):
            self.assertEqual(verdict(project.bash(command)), "deny", command)
        for command in ("tools/py tools/godot.py run -- --version", "grep -rn godot.exe docs"):
            self.assertIsNone(project.bash(command), command)
        # the Windows executable is stopped on Windows only, so macOS and Linux keep the 1.7.2 behaviour
        matches = project.python("""
            import guard, json
            commands = ["Godot_v4.7.1-stable_win64.exe --headless", "cd game && C:/Godot/godot.exe -e",
                        "grep -rn godot.exe docs", "echo Godot_v4.7.1-stable_win64.exe"]
            print(json.dumps([bool(guard._RAW_GODOT_EXE.search(c)) for c in commands]))
        """)
        self.assertEqual(matches, [True, True, False, False])


class Configuration(ProjectCase):
    def test_missing_mode_is_production(self) -> None:
        project = self.project(NO_MODE)
        self.assertEqual(project.python("import common, json; print(json.dumps([common.MODE, common.CONFIG_ERROR]))"),
                         ["production", ""])

    def test_a_null_mode_is_a_red_gate(self) -> None:
        project = self.project(None)
        run = subprocess.run([sys.executable, str(project.dir / "tools" / "gate.py"), "--fast"], cwd=project.dir,
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 3, run.stdout + run.stderr)
        self.assertIn('unknown "mode" null', run.stdout)

    def test_unknown_mode_is_a_red_gate_with_production_rules(self) -> None:
        project = self.project("fast")
        answer = project.write_tool("tools/scenarios.json", ProtectedFiles.WEAKER)
        self.assertEqual(verdict(answer), "deny")  # as production: the weakening waits for the human
        self.assertEqual(project.pending(), ["edit of tools/scenarios.json"])
        run = subprocess.run([sys.executable, str(project.dir / "tools" / "gate.py"), "--fast"], cwd=project.dir,
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 3, run.stdout + run.stderr)
        self.assertIn("GATE INFRA fast [production]", run.stdout)
        self.assertIn('unknown "mode" "fast"', run.stdout)
        self.assertIn("Ratchet", reason(project.write_tool("tools/scenarios.json", ProtectedFiles.WEAKER)))


# The last commit that changed tools/ before the modes: the gate and the guard of harness 1.7.2.
BEFORE_MODES = "7fe1e2b"


def scripts_at(revision: str) -> dict[str, str] | None:
    """tools/*.py of the template at a revision, or None outside the template's git history."""
    try:
        names = subprocess.run(["git", "-C", str(ROOT), "ls-tree", "--name-only", revision, "tools/"],
                               capture_output=True, text=True, timeout=30, check=True).stdout.split()
        return {Path(name).name: subprocess.run(["git", "-C", str(ROOT), "show", f"{revision}:{name}"],
                                                capture_output=True, text=True, timeout=30, check=True).stdout
                for name in names if name.endswith(".py")} or None
    except (OSError, subprocess.SubprocessError):
        return None


@unittest.skipUnless(scripts_at(BEFORE_MODES), "needs the godot-agent-harness template's git history")
class ProductionIsTheOldGate(ProjectCase):
    """The production mode answers as harness 1.7.2 did: the same decisions, reasons, queue and gate steps."""

    PROJECT_GODOT = "[debug]\n\ngdscript/warnings/untyped_declaration=2\n"
    BASH = (
        "tools/py tools/gate.py --accept-digests", "tools/py tools/gate.py --accept-test-count",
        "tools/py tools/perf.py --accept --allow-regression", "tools/py tools/gate.py --accept-new-digests",
        "python3 harness.py install .", "rm tools/scenarios.json", "git checkout tools/gate.py",
        "mv /tmp/x tools/log_allowlist.txt", "echo '{}' > tools/scenarios.json", "godot --headless",
        "Godot_v4.7.1-stable_win64.exe --headless", "git commit --no-verify -m x",
        "git config core.hooksPath /dev/null", "tools/py tools/approvals.py --hook=prompt",
        "rm tools/gate_fixtures/old.gd && cd tools && git restore scenarios.json",
    )

    def actions(self, project: Project) -> list[Any]:
        project.write("game/project.godot", self.PROJECT_GODOT)
        last = project.read("tools/log_allowlist.txt").rstrip("\n").splitlines()[-1]
        weaker = {**SCENARIOS, "headless": SCENARIOS["headless"][:1]}
        stricter = {**SCENARIOS, "headless": SCENARIOS["headless"] + [{"scenario": "new", "seeds": [1], "args": []}]}
        answers: list[Any] = []
        for gate in ("ok", "fail"):
            project.set_gate(gate)
            answers += [
                project.write_tool("tools/scenarios.json", weaker),
                project.write_tool("tools/scenarios.json", stricter),
                project.edit("tools/gate.py", "FAST_BUDGET_S = 45.0", "FAST_BUDGET_S = 450.0"),
                project.edit("tools/guard.py", "Silent = allow.", "Silent = allow!"),
                project.write_tool("harness.json", {"gate_reviewer": "codex"}),
                project.edit("tools/log_allowlist.txt", last, last + "\nParse Error  # noisy"),
                project.write_tool("tools/gate_fixtures/new_example.gd", "extends Node\n"),
                project.write_tool("game/harness/harness.gd", "extends Node\n"),
                project.edit("game/project.godot", "untyped_declaration=2", "untyped_declaration=1"),
                project.write_tool("game/src/old.gd", "func f():\n\tyield(get_tree(), \"idle_frame\")\n"),
            ]
            answers += [project.bash(command) for command in self.BASH]
        answers.append(project.pending())
        answers.append(project.python("""
            import gate, json
            from types import SimpleNamespace
            gate.run_scenario = lambda name, seed, args, **kw: (SimpleNamespace(ok=True), {"digest": "new"}, [])
            steps = [gate.step_scenarios(), gate._check_test_count(gate.Step("tests:unit", True, info="7 tests"),
                                                                    "unit", 7)]
            print(json.dumps([[s.ok, s.lines, s.info] for s in steps]))
        """))
        answers.append(project.journal())
        return answers

    def test_production_answers_as_1_7_2(self) -> None:
        old = self.actions(self.project("production", scripts=scripts_at(BEFORE_MODES)))
        new = self.actions(self.project("production"))
        self.assertEqual(len(old), len(new))
        for index, (before, after) in enumerate(zip(old, new)):
            self.assertEqual(after, before, f"action #{index}")


@unittest.skipUnless((ROOT / "harness.py").exists(), "the installer lives in the godot-agent-harness template only")
class Installer(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        spec = importlib.util.spec_from_file_location("harness_installer", ROOT / "harness.py")
        assert spec and spec.loader
        cls.harness = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.harness)

    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="harness-install-")).resolve()
        self.addCleanup(shutil.rmtree, self.dir, True)

    def config(self, data: dict | None) -> tuple[str, dict]:
        if data is not None:
            (self.dir / "harness.json").write_text(json.dumps(data), encoding="utf-8")
        _what, note = self.harness.write_config(self.dir, "game")
        return note, json.loads((self.dir / "harness.json").read_text(encoding="utf-8"))

    def test_an_installed_project_without_a_mode_gets_production_and_is_told(self) -> None:
        note, config = self.config({"harness_version": "1.7.2", "godot_dir": "game", "gate_reviewer": "codex"})
        self.assertEqual(config["mode"], "production")
        self.assertTrue(note.startswith("! mode: production"))

    def test_an_installed_project_keeps_its_mode(self) -> None:
        for mode in ("prototype", "production"):
            note, config = self.config({"harness_version": "1.7.2", "mode": mode})
            self.assertEqual(config["mode"], mode)
            self.assertEqual(note, f"mode: {mode} (kept)")

    def test_an_unknown_mode_is_left_and_reported(self) -> None:
        for mode in ("fast", None, 1):  # an explicit null is not a missing key
            note, config = self.config({"mode": mode})
            self.assertEqual(config["mode"], mode)
            self.assertTrue(note.startswith("! mode: ") and "unknown" in note, note)

    def test_a_repository_without_harness_json_gets_production(self) -> None:
        note, config = self.config(None)
        self.assertEqual(config["mode"], "production")
        self.assertTrue(note.startswith("! mode: production"))

    def test_a_new_project_starts_in_prototype(self) -> None:
        target = self.dir / "game-project"
        run = subprocess.run([sys.executable, str(ROOT / "harness.py"), "new", str(target), "--name", "T",
                              "--no-setup"], capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(json.loads((target / "harness.json").read_text(encoding="utf-8"))["mode"], "prototype")
        self.assertIn("Mode: prototype", run.stdout)

    def settings(self, autonomy: object, before: dict | None = None) -> tuple[str, list[str]]:
        """(the installer's note, permissions.allow after merge_settings) for a harness.json with this autonomy."""
        path = self.dir / ".claude/settings.json"
        if before is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(before), encoding="utf-8")
        applied, note = self.harness.autonomy_note({} if autonomy is ... else {"autonomy": autonomy})
        self.harness.merge_settings(path, applied)
        return note, json.loads(path.read_text(encoding="utf-8"))["permissions"]["allow"]

    def test_full_autonomy_allows_shell_and_project_edits_and_ask_takes_them_back(self) -> None:
        rules = list(self.harness.AUTONOMY_ALLOW)
        note, allow = self.settings("full")
        self.assertEqual(allow[:len(rules)], rules)
        self.assertIn("Bash(tools/py tools/*)", allow)
        self.assertTrue(note.startswith("autonomy: full"), note)
        note, allow = self.settings("full")  # a second install does not repeat the rules
        self.assertEqual([rule for rule in allow if rule in rules], rules)
        note, allow = self.settings("ask")
        self.assertFalse(set(rules) & set(allow), allow)
        self.assertIn("Bash(tools/py tools/*)", allow)
        self.assertTrue(note.startswith("autonomy: ask"), note)

    def test_a_project_without_the_key_is_asked(self) -> None:
        note, allow = self.settings(...)
        self.assertFalse(set(self.harness.AUTONOMY_ALLOW) & set(allow), allow)
        self.assertTrue(note.startswith("autonomy: ask"), note)

    def test_an_unknown_autonomy_is_reported_and_changes_no_permission(self) -> None:
        own = {"hooks": {}, "permissions": {"allow": ["Bash", "Bash(make *)"]}}
        for value in ("yolo", None, True):
            note, allow = self.settings(value, before=own)
            self.assertTrue(note.startswith("! autonomy: ") and "unknown" in note, note)
            self.assertEqual(allow[:2], ["Bash", "Bash(make *)"], value)  # the project's own rules, untouched

    def test_the_guard_judges_the_same_under_full_autonomy(self) -> None:
        """autonomy is a permission setting, not a mode: no script in tools/ may branch on it."""
        for script in (ROOT / "tools").glob("*.py"):
            if script.name in ("common.py", "harness_setup.py"):  # the default and the setup report
                continue
            self.assertNotIn("AUTONOMY", script.read_text(encoding="utf-8"), script.name)


class PortableLock(ProjectCase):
    def test_a_second_godot_run_waits_for_the_first(self) -> None:
        project = self.project("prototype")
        holder = subprocess.Popen(
            [sys.executable, "-c", "import godot, time\nwith godot._Lock(5):\n    print('held', flush=True)\n"
                                   "    time.sleep(1.5)"],
            cwd=project.dir / "tools", stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.addCleanup(lambda: (holder.wait(), holder.stdout and holder.stdout.close()))
        self.assertEqual(holder.stdout.readline().strip() if holder.stdout else "", "held")
        attempt = """
            import godot, json
            try:
                with godot._Lock({wait}):
                    print(json.dumps("got"))
            except TimeoutError:
                print(json.dumps("timeout"))
        """
        self.assertEqual(project.python(attempt.format(wait=0.3)), "timeout")
        self.assertEqual(project.python(attempt.format(wait=10)), "got")


if __name__ == "__main__":
    unittest.main()
