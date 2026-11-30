"""Tests for plugins/ai/scripts/config.py, the script part of /ai:setup, against a throwaway repo.

A fake `gh` on PATH logs its arguments and answers from environment variables, so nothing
touches GitHub.
"""

import json
import os
import stat
import subprocess
import unittest
from pathlib import Path

from support import make_tmp

SCRIPT = Path(__file__).resolve().parents[1] / "plugins/ai/scripts/config.py"
CONFIG = Path("docs/agents/ai.json")
TRACKER_DOC = Path("docs/agents/issue-tracker.md")
REFERENCES = Path(__file__).resolve().parents[1] / "plugins/ai/references"

FAKE_GH = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$FAKE_LOG"
case "$1 $2" in
  "repo view") [[ -z "${FAKE_GH_FAIL:-}" ]] && echo "o/r" ;;
  *) exit 1 ;;
esac
"""


class ConfigTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = make_tmp(self)
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        gh = bin_dir / "gh"
        gh.write_text(FAKE_GH)
        gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
        self.log = self.tmp / "gh.log"
        self.env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_LOG": str(self.log)}
        self.repo = self.tmp / "repo"
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.repo)], check=True)

    def run_script(self, *args: str, cwd: Path | None = None, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["python3", str(SCRIPT), *args], cwd=cwd or self.repo, capture_output=True, text=True,
            env={**self.env, **env},
        )

    def config(self) -> dict:
        return json.loads((self.repo / CONFIG).read_text())

    def gh_calls(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []

    @staticmethod
    def parse(out: str) -> dict[str, str]:
        return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)

    def test_set_writes_config_for_github_with_default_preset(self) -> None:
        result = self.run_script(
            "set", "--tracker", "github", "--base-branch", "main",
            "--full-check", "make check", "--run-app", "make run",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        out = self.parse(result.stdout)
        self.assertEqual(Path(out["CONFIG"]), self.repo / CONFIG)
        self.assertEqual(out["CHANGED"], "yes")
        config = self.config()
        self.assertEqual(config["tracker"], "github")
        self.assertEqual(config["preset"], "supervised")
        self.assertEqual(config["base_branch"], "main")
        self.assertEqual(config["full_check"], "make check")
        self.assertEqual(config["run_app"], "make run")
        self.assertIn("repo view", "\n".join(self.gh_calls()))

    def test_set_writes_config_for_local_tracker_and_autonomous_preset_without_gh(self) -> None:
        result = self.run_script("set", "--tracker", "local", "--preset", "autonomous", "--full-check", "npm test")
        self.assertEqual(result.returncode, 0, result.stderr)
        config = self.config()
        self.assertEqual(config["tracker"], "local")
        self.assertEqual(config["preset"], "autonomous")
        self.assertEqual(self.gh_calls(), [])

    def test_set_warns_but_still_writes_when_gh_cannot_see_the_repo(self) -> None:
        result = self.run_script("set", "--tracker", "github", FAKE_GH_FAIL="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("warning", result.stderr)
        self.assertEqual(self.config()["tracker"], "github")

    def test_set_records_the_remaining_contract_facts_as_strings_and_lists(self) -> None:
        result = self.run_script(
            "set", "--fast-checks", "make lint", "--coverage-rule", "100% gate",
            "--commit-scope", "api", "--commit-scope", "web",
            "--keep-current", "AGENTS.md", "--keep-current", "docs/README.md",
            "--never-read", "data/customers/", "--worktree-copy", ".env",
            "--worktree-setup", "uv sync",
            "--definition-of-ready", "design approved, signed off", "--definition-of-done", "deployed to staging",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        config = self.config()
        self.assertEqual(config["fast_checks"], "make lint")
        self.assertEqual(config["coverage_rule"], "100% gate")
        self.assertEqual(config["commit_scopes"], ["api", "web"])
        self.assertEqual(config["keep_current"], ["AGENTS.md", "docs/README.md"])
        self.assertEqual(config["never_read"], ["data/customers/"])
        self.assertEqual(config["worktree_copy"], [".env"])
        self.assertEqual(config["worktree_setup"], "uv sync")
        self.assertEqual(config["definition_of_ready"], ["design approved, signed off"])
        self.assertEqual(config["definition_of_done"], ["deployed to staging"])

    def test_rerun_updates_in_place_and_keeps_what_was_not_passed(self) -> None:
        self.run_script("set", "--tracker", "github", "--full-check", "make check", "--commit-scope", "api")
        result = self.run_script("set", "--preset", "autonomous", "--commit-scope", "web")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.parse(result.stdout)["CHANGED"], "yes")
        config = self.config()
        self.assertEqual(config["preset"], "autonomous")
        self.assertEqual(config["tracker"], "github")
        self.assertEqual(config["full_check"], "make check")
        self.assertEqual(config["commit_scopes"], ["web"])

    def test_rerun_with_the_same_answers_changes_nothing(self) -> None:
        args = ("set", "--tracker", "local", "--preset", "supervised", "--full-check", "make check")
        self.run_script(*args)
        before = (self.repo / CONFIG).read_bytes()
        mtime = (self.repo / CONFIG).stat().st_mtime_ns
        result = self.run_script(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.parse(result.stdout)["CHANGED"], "no")
        self.assertEqual((self.repo / CONFIG).read_bytes(), before)
        self.assertEqual((self.repo / CONFIG).stat().st_mtime_ns, mtime)

    def test_set_keeps_keys_it_does_not_know(self) -> None:
        (self.repo / CONFIG).parent.mkdir(parents=True)
        (self.repo / CONFIG).write_text('{"tracker": "github", "guardrails": {"extra": ["x"]}}\n')
        self.assertEqual(self.run_script("set", "--preset", "autonomous").returncode, 0)
        self.assertEqual(self.config()["guardrails"], {"extra": ["x"]})

    def test_set_refuses_to_overwrite_a_broken_config(self) -> None:
        (self.repo / CONFIG).parent.mkdir(parents=True)
        (self.repo / CONFIG).write_text("{not json")
        result = self.run_script("set", "--preset", "autonomous")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.repo / CONFIG).read_text(), "{not json")

    def test_set_never_touches_agents_or_claude_md_and_offers_the_import(self) -> None:
        agents = "# Rules\n\n## Agent workflow contract\n\n- Base branch: `develop`\n"
        claude = "# Claude\n\nUse tabs.\n"
        (self.repo / "AGENTS.md").write_text(agents)
        (self.repo / "CLAUDE.md").write_text(claude)
        result = self.run_script("set", "--tracker", "github")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.parse(result.stdout)["OFFER_IMPORT"], "yes")
        self.assertEqual((self.repo / "AGENTS.md").read_text(), agents)
        self.assertEqual((self.repo / "CLAUDE.md").read_text(), claude)

    def test_no_import_offer_when_claude_md_already_imports_agents_md_or_one_file_is_missing(self) -> None:
        (self.repo / "AGENTS.md").write_text("# Rules\n")
        self.assertEqual(self.parse(self.run_script("set").stdout)["OFFER_IMPORT"], "no")
        (self.repo / "CLAUDE.md").write_text("# Claude\n\n@AGENTS.md\n")
        self.assertEqual(self.parse(self.run_script("set").stdout)["OFFER_IMPORT"], "no")

    def test_import_agents_appends_an_owned_section_once_and_keeps_the_prose(self) -> None:
        (self.repo / "AGENTS.md").write_text("# Rules\n")
        claude = "# Claude\n\nUse tabs.\n"
        (self.repo / "CLAUDE.md").write_text(claude)
        result = self.run_script("import-agents")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.parse(result.stdout)["CHANGED"], "yes")
        text = (self.repo / "CLAUDE.md").read_text()
        self.assertTrue(text.startswith(claude))
        self.assertIn("\n@AGENTS.md\n", text)
        self.assertEqual(self.parse(self.run_script("set").stdout)["OFFER_IMPORT"], "no")

        again = self.run_script("import-agents")
        self.assertEqual(self.parse(again.stdout)["CHANGED"], "no")
        self.assertEqual((self.repo / "CLAUDE.md").read_text(), text)

    def test_import_agents_refuses_without_both_files(self) -> None:
        (self.repo / "CLAUDE.md").write_text("# Claude\n")
        result = self.run_script("import-agents")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.repo / "CLAUDE.md").read_text(), "# Claude\n")

    def test_get_reads_facts_from_any_directory_in_the_repo(self) -> None:
        self.run_script("set", "--preset", "autonomous", "--full-check", "make check",
                        "--commit-scope", "api", "--commit-scope", "web")
        (self.repo / "src").mkdir()
        self.assertEqual(self.run_script("get", "preset", cwd=self.repo / "src").stdout, "autonomous\n")
        self.assertEqual(self.run_script("get", "full_check").stdout, "make check\n")
        self.assertEqual(self.run_script("get", "commit_scopes").stdout, "api\nweb\n")

    def test_get_preset_defaults_to_supervised_and_other_facts_fall_back(self) -> None:
        result = self.run_script("get", "preset")
        self.assertEqual((result.returncode, result.stdout), (0, "supervised\n"))
        missing = self.run_script("get", "base_branch")
        self.assertEqual((missing.returncode, missing.stdout), (1, ""))
        self.run_script("set", "--tracker", "local")
        self.assertEqual(self.run_script("get", "base_branch").returncode, 1)

    def test_get_fails_clearly_on_a_broken_config(self) -> None:
        (self.repo / CONFIG).parent.mkdir(parents=True)
        (self.repo / CONFIG).write_text("{not json")
        result = self.run_script("get", "preset")
        self.assertEqual(result.returncode, 2)
        self.assertIn("ai.json", result.stderr)

    def test_set_rejects_an_unknown_preset(self) -> None:
        result = self.run_script("set", "--preset", "yolo")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.repo / CONFIG).exists())

    def test_set_adds_project_checkpoint_triggers(self) -> None:
        result = self.run_script("set", "--checkpoint", "changes to billing", "--checkpoint", "new dependencies")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.config()["checkpoints"], ["changes to billing", "new dependencies"])
        self.assertEqual(self.run_script("get", "checkpoints").stdout, "changes to billing\nnew dependencies\n")

    def test_set_turns_agent_merge_on_and_off_as_a_boolean(self) -> None:
        self.assertEqual(self.run_script("set", "--agent-merge", "true").returncode, 0)
        self.assertIs(self.config()["agent_merge"], True)
        self.assertEqual(self.run_script("get", "agent_merge").stdout, "true\n")
        self.run_script("set", "--agent-merge", "false")
        self.assertIs(self.config()["agent_merge"], False)
        self.assertNotEqual(self.run_script("set", "--agent-merge", "yes").returncode, 0)

    def test_set_records_the_optional_knowledge_vault_path(self) -> None:
        self.assertEqual(self.run_script("get", "vault").returncode, 1)
        result = self.run_script("set", "--vault", "~/notes/vault")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.config()["vault"], "~/notes/vault")
        self.assertEqual(self.run_script("get", "vault").stdout, "~/notes/vault\n")

    def tracker_doc(self) -> Path:
        return self.repo / TRACKER_DOC

    def test_tracker_doc_writes_the_template_of_the_given_tracker_when_the_file_is_missing(self) -> None:
        for tracker, marker in (("github", "gh issue"), ("local", ".scratch")):
            with self.subTest(tracker=tracker):
                self.tracker_doc().unlink(missing_ok=True)
                result = self.run_script("tracker-doc", "--tracker", tracker)
                self.assertEqual(result.returncode, 0, result.stderr)
                out = self.parse(result.stdout)
                self.assertEqual(Path(out["TRACKER_DOC"]), self.tracker_doc())
                self.assertEqual(out["CHANGED"], "yes")
                text = self.tracker_doc().read_text()
                self.assertEqual(text, (REFERENCES / f"issue-tracker-{tracker}.md").read_text())
                self.assertIn(marker, text)

    def test_tracker_doc_takes_the_tracker_from_the_config(self) -> None:
        self.run_script("set", "--tracker", "local")
        result = self.run_script("tracker-doc")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(".scratch", self.tracker_doc().read_text())

    def test_tracker_doc_keeps_an_existing_file_even_for_the_other_tracker(self) -> None:
        self.tracker_doc().parent.mkdir(parents=True)
        self.tracker_doc().write_text("# Issue tracker: Local Markdown\n\nmine\n")
        result = self.run_script("tracker-doc", "--tracker", "github")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.parse(result.stdout)["CHANGED"], "no")
        self.assertEqual(self.tracker_doc().read_text(), "# Issue tracker: Local Markdown\n\nmine\n")

    def test_tracker_doc_does_not_write_through_a_dangling_symlink(self) -> None:
        outside = self.repo / "outside.md"
        self.tracker_doc().parent.mkdir(parents=True)
        self.tracker_doc().symlink_to(outside)
        result = self.run_script("tracker-doc", "--tracker", "github")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.parse(result.stdout)["CHANGED"], "no")
        self.assertFalse(outside.exists())

    def test_tracker_doc_is_idempotent(self) -> None:
        self.run_script("tracker-doc", "--tracker", "github")
        result = self.run_script("tracker-doc", "--tracker", "github")
        self.assertEqual(self.parse(result.stdout)["CHANGED"], "no")

    def test_tracker_doc_exits_2_without_a_known_tracker_and_writes_nothing(self) -> None:
        for args in ((), ("--tracker", "jira")):
            with self.subTest(args=args):
                result = self.run_script("tracker-doc", *args)
                self.assertEqual(result.returncode, 2)
                self.assertFalse(self.tracker_doc().exists())
        (self.repo / CONFIG).parent.mkdir(parents=True)
        (self.repo / CONFIG).write_text('{"tracker": "jira"}')
        self.assertEqual(self.run_script("tracker-doc").returncode, 2)
        self.assertFalse(self.tracker_doc().exists())

    def test_tracker_doc_exits_2_outside_a_git_repo(self) -> None:
        outside = self.tmp / "plain"
        outside.mkdir()
        result = self.run_script("tracker-doc", "--tracker", "github", cwd=outside,
                                 GIT_CEILING_DIRECTORIES=str(self.tmp))
        self.assertEqual(result.returncode, 2)
        self.assertFalse((outside / TRACKER_DOC).exists())

    def test_set_records_ui_performance_budget_and_deploy_as_text(self) -> None:
        for key in ("ui", "performance_budget", "deploy"):
            self.assertEqual(self.run_script("get", key).returncode, 1)
        result = self.run_script(
            "set", "--ui", "web app at http://localhost:3000; e2e: npx playwright test",
            "--performance-budget", "LCP under 2.5 s on /",
            "--deploy", "workflow deploy.yml on main; health: curl -fsS https://app.example/health",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        config = self.config()
        self.assertEqual(config["ui"], "web app at http://localhost:3000; e2e: npx playwright test")
        self.assertEqual(config["performance_budget"], "LCP under 2.5 s on /")
        self.assertIn("deploy.yml", config["deploy"])
        self.assertEqual(self.run_script("get", "performance_budget").stdout, "LCP under 2.5 s on /\n")

    def test_empty_value_removes_the_key_and_get_exits_1(self) -> None:
        self.run_script("set", "--ui", "web app", "--deploy", "workflow x", "--run-app", "make run")
        result = self.run_script("set", "--ui", "", "--deploy", "   ")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.parse(result.stdout)["CHANGED"], "yes")
        config = self.config()
        self.assertNotIn("ui", config)
        self.assertNotIn("deploy", config)
        self.assertEqual(config["run_app"], "make run")
        self.assertEqual(self.run_script("get", "ui").returncode, 1)
        self.assertEqual(self.run_script("get", "ui").stdout, "")

    def test_empty_value_for_an_existing_text_key_does_not_remove_it(self) -> None:
        self.run_script("set", "--full-check", "make check", "--base-branch", "main")
        result = self.run_script("set", "--full-check", "", "--base-branch", "")
        self.assertEqual(result.returncode, 0, result.stderr)
        config = self.config()
        self.assertIn("full_check", config)
        self.assertIn("base_branch", config)
        self.assertEqual(config["full_check"], "")
        self.assertEqual(config["base_branch"], "")

    def test_empty_value_for_a_key_that_is_not_set_changes_nothing(self) -> None:
        self.run_script("set", "--run-app", "make run")
        result = self.run_script("set", "--ui", "")
        self.assertEqual(self.parse(result.stdout)["CHANGED"], "no")
        self.assertNotIn("ui", self.config())

    def test_rerun_with_the_same_ui_budget_deploy_changes_nothing(self) -> None:
        args = ("set", "--ui", "web app", "--performance-budget", "p95 200 ms", "--deploy", "workflow x")
        self.run_script(*args)
        before = (self.repo / CONFIG).read_bytes()
        result = self.run_script(*args)
        self.assertEqual(self.parse(result.stdout)["CHANGED"], "no")
        self.assertEqual((self.repo / CONFIG).read_bytes(), before)

    def test_new_keys_do_not_disturb_the_other_facts(self) -> None:
        self.run_script("set", "--tracker", "local", "--full-check", "make check", "--commit-scope", "api")
        self.run_script("set", "--ui", "web app", "--performance-budget", "p95 200 ms", "--deploy", "workflow x")
        config = self.config()
        self.assertEqual(config["full_check"], "make check")
        self.assertEqual(config["commit_scopes"], ["api"])
        self.assertEqual(config["tracker"], "local")


if __name__ == "__main__":
    unittest.main()
