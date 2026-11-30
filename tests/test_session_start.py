"""Tests for plugins/ai/hooks/session_start.py, run as Claude Code runs it: JSON on stdin."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from support import make_tmp

HOOK = Path(__file__).resolve().parents[1] / "plugins/ai/hooks/session_start.py"
PHASES = "DEFINE, PLAN, BUILD, VERIFY, REVIEW, SHIP, LEARN"


def git_repo() -> Path:
    path = make_tmp()
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    return path


def session_start(cwd: Path) -> tuple[subprocess.CompletedProcess, str]:
    """Run the hook on a SessionStart event; return the process and the context block it added."""
    event = json.dumps({"hook_event_name": "SessionStart", "source": "startup", "cwd": str(cwd)})
    done = subprocess.run([sys.executable, "-I", str(HOOK)], input=event, text=True, capture_output=True,
                          cwd=tempfile.gettempdir())
    output = json.loads(done.stdout)["hookSpecificOutput"]
    assert output["hookEventName"] == "SessionStart"
    return done, output["additionalContext"]


class SessionStartTest(unittest.TestCase):
    def test_registered_as_session_start_hook(self) -> None:
        hooks = json.loads((HOOK.parent / "hooks.json").read_text())["hooks"]["SessionStart"]
        commands = [h["command"] for entry in hooks for h in entry["hooks"]]
        self.assertIn('python3 -I "${CLAUDE_PLUGIN_ROOT}/hooks/session_start.py"', commands)

    def test_no_config_names_process_and_suggests_setup(self) -> None:
        done, block = session_start(git_repo())
        self.assertEqual(done.returncode, 0)
        self.assertIn(PHASES, block)
        self.assertIn("/ai:setup", block)

    def test_config_names_location_and_preset(self) -> None:
        repo = git_repo()
        (repo / "docs/agents").mkdir(parents=True)
        (repo / "docs/agents/ai.json").write_text('{"preset": "autonomous", "tracker": "github"}')
        (repo / "sub").mkdir()
        done, block = session_start(repo / "sub")
        self.assertEqual(done.returncode, 0)
        self.assertIn(PHASES, block)
        self.assertIn("docs/agents/ai.json", block)
        self.assertIn("autonomous", block)
        self.assertNotIn("/ai:setup", block)

    def test_config_without_preset_uses_default(self) -> None:
        repo = git_repo()
        (repo / "docs/agents").mkdir(parents=True)
        (repo / "docs/agents/ai.json").write_text("{}")
        _, block = session_start(repo)
        self.assertIn("supervised", block)

    def test_a_runs_preset_override_is_shown_as_an_override(self) -> None:
        repo = git_repo()
        subprocess.run(["git", "-C", str(repo), "checkout", "-q", "-b", "feature/9-x"], check=True)
        (repo / "docs/agents").mkdir(parents=True)
        (repo / "docs/agents/ai.json").write_text('{"preset": "supervised"}')
        (repo / ".ai/feature/9-x").mkdir(parents=True)
        (repo / ".ai/feature/9-x/preset").write_text("autonomous\n")
        _, block = session_start(repo)
        self.assertIn("preset: autonomous, overridden for this run; project preset supervised", block)

    def test_an_unknown_preset_is_a_warning_not_a_preset(self) -> None:
        repo = git_repo()
        (repo / "docs/agents").mkdir(parents=True)
        (repo / "docs/agents/ai.json").write_text('{"preset": "yolo"}')
        _, block = session_start(repo)
        self.assertNotIn("(preset: yolo)", block)
        self.assertIn("Warning", block)
        self.assertIn("supervised", block)

    def test_broken_config_warns_without_failing(self) -> None:
        for content in ["{not json", "[1, 2]"]:
            with self.subTest(content=content):
                repo = git_repo()
                (repo / "docs/agents").mkdir(parents=True)
                (repo / "docs/agents/ai.json").write_text(content)
                done, block = session_start(repo)
                self.assertEqual(done.returncode, 0)
                self.assertIn(PHASES, block)
                self.assertIn("Warning", block)
                self.assertIn("docs/agents/ai.json", block)

    def test_unreadable_config_warns_without_failing(self) -> None:
        repo = git_repo()
        (repo / "docs/agents/ai.json").mkdir(parents=True)  # a directory: read_text raises OSError
        done, block = session_start(repo)
        self.assertEqual(done.returncode, 0)
        self.assertIn("Warning", block)

    def test_outside_git_and_bad_event_still_give_block(self) -> None:
        for stdin in ["", "not json", json.dumps({"cwd": "/does/not/exist"})]:
            with self.subTest(stdin=stdin):
                done = subprocess.run([sys.executable, "-I", str(HOOK)], input=stdin, text=True,
                                      capture_output=True, cwd=make_tmp())
                self.assertEqual(done.returncode, 0)
                block = json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"]
                self.assertIn(PHASES, block)

    def test_block_stays_well_under_hook_context_limit(self) -> None:
        repo = git_repo()
        (repo / "docs/agents").mkdir(parents=True)
        (repo / "docs/agents/ai.json").write_text(json.dumps({"preset": "x" * 20000}))
        _, block = session_start(repo)
        self.assertLessEqual(len(block), 2000)  # Claude Code's limit is 10,000 characters


if __name__ == "__main__":
    unittest.main()
