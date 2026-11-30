"""Tests for plugins/ai/scripts/checkpoint.py: which stops a run makes (the preset), which
checkpoint triggers apply (the four defaults plus the project's own), and the decision log in the
ticket's run state (`.ai/<branch>/decisions.jsonl`). Runs the script in a throwaway git repo."""

import json
import os
import subprocess
import unittest
from pathlib import Path

from support import make_tmp

SCRIPT = Path(__file__).resolve().parents[1] / "plugins/ai/scripts/checkpoint.py"
CONFIG = Path("docs/agents/ai.json")


class CheckpointTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = make_tmp(self)
        self.repo = self.tmp / "repo"
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.repo)], check=True)
        self.state = self.repo / ".ai/feature/42-thing"
        # A fake gh: `pr list` answers FAKE_STACKED (the open PRs based on a branch), else fails.
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        gh = bin_dir / "gh"
        gh.write_text('#!/usr/bin/env bash\n[[ "$1 $2" == "pr list" ]] || exit 1\n'
                      'echo "$*" >> "$FAKE_GH_LOG"\n[[ -n "${FAKE_STACKED+x}" ]] || exit 1\n'
                      'echo "$FAKE_STACKED"\n')
        gh.chmod(0o755)
        self.env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_STACKED": "[]",
                    "FAKE_GH_LOG": str(self.tmp / "gh.log")}

    def write_config(self, config: dict) -> None:
        path = self.repo / CONFIG
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(config))

    def run_script(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["python3", str(SCRIPT), *args], cwd=self.repo, capture_output=True, text=True,
                              env=self.env)

    def out(self, *args: str) -> dict[str, str]:
        result = self.run_script(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)

    def log(self) -> list[dict]:
        path = self.state / "decisions.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    # --- preset and stops -------------------------------------------------------------------

    def test_supervised_by_default_stops_at_plan_and_merge(self) -> None:
        out = self.out("preset")
        self.assertEqual(out["PRESET"], "supervised")
        self.assertEqual(out["SOURCE"], "default")
        self.assertEqual(out["STOPS"], "plan,merge")
        self.assertEqual(out["MERGE"], "human")

    def test_autonomous_from_config_stops_only_at_merge_which_stays_human(self) -> None:
        self.write_config({"preset": "autonomous"})
        out = self.out("preset")
        self.assertEqual(out["PRESET"], "autonomous")
        self.assertEqual(out["SOURCE"], "config")
        self.assertEqual(out["STOPS"], "merge")
        self.assertEqual(out["MERGE"], "human")

    def test_unknown_preset_in_config_is_an_error(self) -> None:
        self.write_config({"preset": "yolo"})
        result = self.run_script("preset")
        self.assertEqual(result.returncode, 2)
        self.assertIn("yolo", result.stderr)

    def test_a_run_override_changes_the_stops_for_that_run_only(self) -> None:
        self.write_config({"preset": "supervised"})
        out = self.out("preset", "--state-dir", str(self.state), "--override", "autonomous")
        self.assertEqual((out["PRESET"], out["SOURCE"], out["STOPS"]), ("autonomous", "override", "merge"))
        # the run resumes later with the same override
        out = self.out("preset", "--state-dir", str(self.state))
        self.assertEqual((out["PRESET"], out["SOURCE"]), ("autonomous", "override"))
        # another ticket's run keeps the project preset
        other = self.out("preset", "--state-dir", str(self.repo / ".ai/feature/43-other"))
        self.assertEqual((other["PRESET"], other["SOURCE"]), ("supervised", "config"))
        self.assertEqual(json.loads((self.repo / CONFIG).read_text())["preset"], "supervised")

    def test_a_run_override_is_visible_in_the_decision_log(self) -> None:
        self.out("preset", "--state-dir", str(self.state), "--override", "autonomous")
        entry = self.log()[0]
        self.assertEqual(entry["kind"], "override")
        self.assertEqual(entry["by"], "human")
        self.assertEqual(entry["preset"], "autonomous")
        self.assertEqual(entry["project_preset"], "supervised")

    def test_override_needs_the_run_state(self) -> None:
        self.assertEqual(self.run_script("preset", "--override", "autonomous").returncode, 2)

    def test_agent_merge_only_when_allowed_autonomous_unguarded_and_no_checkpoint_fired(self) -> None:
        unguarded = {"guardrails": {"disable": ["no-merge"]}}
        cases = [
            ({"preset": "autonomous", "agent_merge": True, **unguarded}, [], "agent"),
            ({"preset": "autonomous", "agent_merge": True}, [], "human"),  # no-merge still on
            ({"preset": "autonomous", **unguarded}, [], "human"),
            ({"preset": "supervised", "agent_merge": True, **unguarded}, [], "human"),
            ({"preset": "autonomous", "agent_merge": True, **unguarded}, ["stuck"], "human"),
        ]
        for i, (cfg, fired, merge) in enumerate(cases):
            with self.subTest(cfg=cfg, fired=fired):
                self.state = self.repo / f".ai/feature/{i}-case"
                self.write_config(cfg)
                for trigger in fired:
                    self.ask("--phase", "build", "--trigger", trigger, "--question", "?")
                out = self.out("preset", "--state-dir", str(self.state))
                self.assertEqual(out["MERGE"], merge)

    def test_a_stacked_branch_is_always_merged_by_a_human(self) -> None:
        self.write_config({"preset": "autonomous", "agent_merge": True,
                           "guardrails": {"disable": ["no-merge"]}})
        self.state.mkdir(parents=True)
        (self.state / "parent").write_text("feature/41-parent\n")
        out = self.out("preset", "--state-dir", str(self.state))
        self.assertEqual(out["MERGE"], "human")

    def test_a_stack_bottom_is_merged_by_a_human_and_an_unknown_one_too(self) -> None:
        self.write_config({"preset": "autonomous", "agent_merge": True,
                           "guardrails": {"disable": ["no-merge"]}})
        self.env["FAKE_STACKED"] = '[{"number": 51, "headRefName": "feature/43-child"}]'
        self.assertEqual(self.out("preset", "--state-dir", str(self.state))["MERGE"], "human")
        self.assertIn("--base feature/42-thing", (self.tmp / "gh.log").read_text())
        del self.env["FAKE_STACKED"]  # gh can't tell: fail closed
        self.assertEqual(self.out("preset", "--state-dir", str(self.state))["MERGE"], "human")

    # --- checkpoint triggers ----------------------------------------------------------------

    def triggers(self) -> list[tuple[str, str]]:
        result = self.run_script("triggers")
        self.assertEqual(result.returncode, 0, result.stderr)
        return [tuple(line.split("\t", 1)) for line in result.stdout.splitlines()]

    def test_the_four_default_triggers_apply_without_config(self) -> None:
        names = [name for name, _ in self.triggers()]
        self.assertEqual(names, ["irreversible", "uncertain", "stuck", "critical-finding"])
        described = dict(self.triggers())
        self.assertIn("data migrations", described["irreversible"])
        self.assertIn("3 fix attempts", described["stuck"])

    def test_project_triggers_are_added_after_the_defaults(self) -> None:
        self.write_config({"checkpoints": ["changes to the billing module", "new dependencies"]})
        self.assertEqual(self.triggers()[4:], [("project", "changes to the billing module"),
                                               ("project", "new dependencies")])
        self.assertEqual(len(self.triggers()), 6)

    def test_config_cannot_remove_the_default_triggers(self) -> None:
        for checkpoints in ([], {"stuck": False, "remove": ["irreversible"]}, "none"):
            with self.subTest(checkpoints=checkpoints):
                self.write_config({"checkpoints": checkpoints})
                result = self.run_script("triggers")
                self.assertEqual(result.returncode, 0, result.stderr)
                names = [line.split("\t")[0] for line in result.stdout.splitlines()]
                self.assertEqual(names, ["irreversible", "uncertain", "stuck", "critical-finding"])
                if checkpoints != []:
                    self.assertIn("checkpoints", result.stderr)

    # --- decision log -----------------------------------------------------------------------

    def test_decide_appends_a_decision_made_without_asking_with_phase_and_reason(self) -> None:
        self.out("decide", "--state-dir", str(self.state), "--phase", "build",
                 "--decision", "use a dataclass", "--reason", "matches config.py")
        self.out("decide", "--state-dir", str(self.state), "--phase", "review",
                 "--decision", "fix the minor finding", "--reason", "one-line change")
        entries = self.log()
        self.assertEqual([e["kind"] for e in entries], ["decision", "decision"])
        self.assertEqual(entries[0]["phase"], "build")
        self.assertEqual(entries[0]["decision"], "use a dataclass")
        self.assertEqual(entries[0]["reason"], "matches config.py")
        self.assertEqual(entries[0]["by"], "agent")
        self.assertRegex(entries[0]["time"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual(entries[1]["phase"], "review")

    def test_decide_needs_a_reason_and_a_known_phase(self) -> None:
        missing = self.run_script("decide", "--state-dir", str(self.state), "--phase", "build",
                                  "--decision", "x")
        self.assertEqual(missing.returncode, 2)
        empty = self.run_script("decide", "--state-dir", str(self.state), "--phase", "build",
                                "--decision", "x", "--reason", " ")
        self.assertEqual(empty.returncode, 2)
        unknown = self.run_script("decide", "--state-dir", str(self.state), "--phase", "hack",
                                  "--decision", "x", "--reason", "y")
        self.assertEqual(unknown.returncode, 2)
        self.assertEqual(self.log(), [])

    # --- questions to a human ---------------------------------------------------------------

    def ask(self, *args: str) -> subprocess.CompletedProcess[str]:
        return self.run_script("ask", "--state-dir", str(self.state), *args)

    def test_each_default_trigger_is_a_checkpoint_named_in_the_question(self) -> None:
        for trigger in ["irreversible", "uncertain", "stuck", "critical-finding"]:
            with self.subTest(trigger=trigger):
                result = self.ask("--phase", "build", "--trigger", trigger,
                                  "--question", "Go on?", "--reason", "why it fired")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f"QUESTION=Checkpoint ({trigger}): Go on?", result.stdout)
        entries = self.log()
        self.assertEqual([e["kind"] for e in entries], ["checkpoint"] * 4)
        self.assertEqual([e["trigger"] for e in entries],
                         ["irreversible", "uncertain", "stuck", "critical-finding"])
        self.assertEqual(entries[0]["by"], "human")
        self.assertEqual(entries[0]["reason"], "why it fired")

    def test_the_answer_is_logged_when_given(self) -> None:
        self.ask("--phase", "plan", "--trigger", "plan", "--question", "Approve the plan?",
                 "--answer", "approve")
        entry = self.log()[0]
        self.assertEqual(entry["kind"], "stop")
        self.assertEqual(entry["trigger"], "plan")
        self.assertEqual(entry["answer"], "approve")

    def test_fixed_stops_are_logged_as_stops(self) -> None:
        result = self.ask("--phase", "ship", "--trigger", "merge", "--question", "Ready to merge")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("QUESTION=Stop (merge): Ready to merge", result.stdout)
        self.assertEqual(self.log()[0]["kind"], "stop")

    def test_uncertain_must_say_why(self) -> None:
        result = self.ask("--phase", "plan", "--trigger", "uncertain", "--question", "Which?")
        self.assertEqual(result.returncode, 2)
        self.assertIn("reason", result.stderr)
        self.assertEqual(self.log(), [])

    def test_a_project_trigger_needs_one_in_the_config(self) -> None:
        args = ("--phase", "build", "--trigger", "project", "--question", "Touch billing?",
                "--reason", "changes to the billing module")
        self.assertEqual(self.ask(*args).returncode, 2)
        self.write_config({"checkpoints": ["changes to the billing module"]})
        self.assertEqual(self.ask(*args).returncode, 0)
        self.assertEqual(self.log()[0]["trigger"], "project")

    def test_unknown_trigger_is_rejected(self) -> None:
        result = self.ask("--phase", "build", "--trigger", "bored", "--question", "x")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.log(), [])
