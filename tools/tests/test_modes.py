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
    """A throwaway project with this harness's tools and harness.json in the given mode."""

    def __init__(self, mode: Any, gate: str = "ok") -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="harness-mode-")).resolve()
        (self.dir / "tools").mkdir()
        for script in TOOLS.glob("*.py"):
            shutil.copy2(script, self.dir / "tools" / script.name)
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
    def project(self, mode: Any, gate: str = "ok") -> Project:
        project = Project(mode, gate)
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

    def test_production_missing_digest_is_red(self) -> None:
        project = self.project("production")
        project.write("tools/baselines/digests.json", {})
        out = self.scenarios(project)
        self.assertFalse(out["ok"])
        self.assertIn("--accept-new-digests", out["lines"][0])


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

    def test_prototype_allowlist_line_that_hides_real_errors_waits_for_the_human(self) -> None:
        project = self.project("prototype")
        last = project.read("tools/log_allowlist.txt").rstrip("\n").splitlines()[-1]
        broad = project.edit("tools/log_allowlist.txt", last, last + "\nParse Error  # noisy")
        self.assertEqual(verdict(broad), "deny")
        self.assertIn("matches the real error", reason(broad))
        no_reason = project.edit("tools/log_allowlist.txt", last, last + "\nShader cache miss for 'toon'")
        self.assertEqual(verdict(no_reason), "deny")
        self.assertIn("no reason", reason(no_reason))
        narrow = project.edit("tools/log_allowlist.txt", last,
                              last + "\nShader cache miss for 'toon'  # a warm-up line of the toon shader, harmless")
        self.assertEqual(verdict(narrow), "allow")
        self.assertIn("`tools/log_allowlist.txt` — prototype", project.journal())

    def test_bash_restore_of_a_non_core_file(self) -> None:
        prototype = self.project("prototype")
        self.assertIsNone(prototype.bash("git checkout tools/scenarios.json"))
        self.assertIn("git checkout tools/scenarios.json", prototype.journal())
        self.assertEqual(verdict(prototype.bash("echo '{}' > tools/scenarios.json")), "deny")  # use Edit/Write
        production = self.project("production")
        self.assertEqual(verdict(production.bash("git checkout tools/scenarios.json")), "deny")
        self.assertEqual(len(production.pending()), 1)

    def test_bash_restore_of_a_core_file_needs_the_human_in_prototype(self) -> None:
        project = self.project("prototype")
        self.assertEqual(verdict(project.bash("git checkout tools/gate.py")), "deny")
        self.assertEqual(len(project.pending()), 1)

    def test_install_needs_the_human_in_both_modes(self) -> None:
        for mode in ("prototype", "production"):
            project = self.project(mode)
            self.assertEqual(verdict(project.bash("python3 harness.py install .")), "deny", mode)

    def test_raw_godot_binary_is_denied_on_every_platform(self) -> None:
        project = self.project("prototype")
        for command in ("/Applications/Godot.app/Contents/MacOS/Godot --headless", "godot --headless",
                        "Godot_v4.7.1-stable_win64.exe --headless --path game"):
            self.assertEqual(verdict(project.bash(command)), "deny", command)
        self.assertIsNone(project.bash("tools/py tools/godot.py run -- --version"))


class Configuration(ProjectCase):
    def test_missing_mode_is_production(self) -> None:
        project = self.project(NO_MODE)
        self.assertEqual(project.python("import common, json; print(json.dumps([common.MODE, common.CONFIG_ERROR]))"),
                         ["production", ""])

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
        note, config = self.config({"mode": "fast"})
        self.assertEqual(config["mode"], "fast")
        self.assertIn("unknown", note)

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
