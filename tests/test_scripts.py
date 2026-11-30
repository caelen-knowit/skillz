"""Tests for plugins/ai/scripts/start.sh and ship.sh against throwaway repos.

Each test builds a bare "origin", a clone with a main branch, and a fake `gh` on PATH that
answers from environment variables, so nothing touches GitHub.
"""

import json
import os
import stat
import subprocess
import unittest
from pathlib import Path

from support import make_tmp

SCRIPTS = Path(__file__).resolve().parents[1] / "plugins/ai/scripts"

FAKE_GH = """#!/usr/bin/env bash
case "$1 $2" in
  "issue view") echo "${FAKE_ISSUE_JSON:-}"; [[ -n "${FAKE_ISSUE_JSON:-}" ]] ;;
  "issue edit") exit 0 ;;
  "pr view") if [[ "$*" == *body* ]]; then printf '%s' "${FAKE_PR_BODY:-}"; exit 0; fi
             echo "${FAKE_PR_STATE:-}"; [[ -n "${FAKE_PR_STATE:-}" ]] ;;
  "pr list") echo "${FAKE_PR_LIST:-[]}" ;;
  "pr edit") while [[ $# -gt 0 ]]; do [[ "$1" == --body-file ]] && cp "$2" "$FAKE_PR_EDITED"; shift; done ;;
  *) exit 1 ;;
esac
"""


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout


class ScriptTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = make_tmp(self)
        self.env = {
            **os.environ,
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
        }
        self.env.pop("AI_PROTECTED_BRANCHES", None)
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        gh = bin_dir / "gh"
        gh.write_text(FAKE_GH)
        gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
        self.env["PATH"] = f"{bin_dir}:{self.env['PATH']}"

        origin = self.tmp / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
        self.repo = self.tmp / "repo"
        subprocess.run(["git", "clone", "-q", str(origin), str(self.repo)], check=True, capture_output=True)
        (self.repo / ".gitignore").write_text(".claude/worktrees/\n")
        (self.repo / "local.env").write_text("SECRET=x\n")  # untracked local config
        subprocess.run(["git", "-C", str(self.repo), "add", ".gitignore"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-q", "-m", "chore: init"], check=True, env=self.env)
        subprocess.run(["git", "-C", str(self.repo), "push", "-q", "origin", "main"], check=True, capture_output=True)

    def run_script(self, name: str, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(SCRIPTS / name), *args], cwd=self.repo, capture_output=True, text=True,
            env={**self.env, **env},
        )

    def run_in(self, cwd: Path, name: str, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(SCRIPTS / name), *args], cwd=cwd, capture_output=True, text=True,
            env={**self.env, **env},
        )

    def start_big(self) -> Path:
        """A started feature/20-big worktree with a plan in its state dir."""
        worktree = Path(self.parse(self.run_script("start.sh", "Big").stdout)["WORKTREE"])
        git(worktree, "branch", "-m", "feature/20-big")
        state = worktree / ".ai/feature/20-big"
        state.mkdir(parents=True)
        (state / "plan.md").write_text("# Plan\n")
        return worktree

    @staticmethod
    def parse(out: str) -> dict[str, str]:
        return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)

    def test_start_from_issue_uses_title_and_bug_label(self) -> None:
        result = self.run_script(
            "start.sh", "--copy", "local.env missing.env", "--setup", "touch setup-ran", "#42",
            FAKE_ISSUE_JSON='{"title":"Login page: retry on HTTP 429!","labels":[{"name":"Bug"}]}',
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        out = self.parse(result.stdout)
        self.assertEqual(out["BRANCH"], "fix/42-login-page-retry-on-http")
        worktree = Path(out["WORKTREE"])
        self.assertEqual(worktree, self.repo / ".claude/worktrees/fix-42-login-page-retry-on-http")
        self.assertEqual(git(worktree, "branch", "--show-current").strip(), "fix/42-login-page-retry-on-http")
        self.assertTrue((worktree / "local.env").exists())
        self.assertTrue((worktree / "setup-ran").exists())
        self.assertEqual(out["REUSED"], "no")
        self.assertNotIn("not git-ignored", result.stderr)

        again = self.parse(self.run_script("start.sh", "42", FAKE_ISSUE_JSON='{"title":"Login page: retry on HTTP 429!","labels":[{"name":"Bug"}]}').stdout)
        self.assertEqual(again["REUSED"], "yes")
        self.assertEqual(again["WORKTREE"], str(worktree))

    def test_start_maps_issue_labels_to_branch_types(self) -> None:
        for label, expected in [("spike", "chore/5-pick-a-queue"), ("documentation", "chore/5-pick-a-queue"),
                                ("enhancement", "feature/5-pick-a-queue")]:
            with self.subTest(label=label):
                out = self.parse(self.run_script(
                    "start.sh", "5", FAKE_ISSUE_JSON=f'{{"title":"Pick a queue","labels":[{{"name":"{label}"}}]}}',
                ).stdout)
                self.assertEqual(out["BRANCH"], expected)
                git(self.repo, "worktree", "remove", "--force", out["WORKTREE"])
                git(self.repo, "branch", "-D", expected)

    def test_start_refuses_an_epic(self) -> None:
        result = self.run_script("start.sh", "9", FAKE_ISSUE_JSON='{"title":"Billing","labels":[{"name":"Epic"}]}')
        self.assertEqual(result.returncode, 65)
        self.assertIn("epic", result.stderr)

    def test_start_from_description_defaults_to_feature(self) -> None:
        out = self.parse(self.run_script("start.sh", "Add a bug template").stdout)
        self.assertEqual(out["BRANCH"], "feature/add-a-bug-template")
        self.assertEqual(out["ISSUE"], "")
        chore = self.parse(self.run_script("start.sh", "--type", "chore", "Bump deps").stdout)
        self.assertEqual(chore["BRANCH"], "chore/bump-deps")

    def test_start_rejects_bad_input(self) -> None:
        self.assertNotEqual(self.run_script("start.sh").returncode, 0)
        self.assertNotEqual(self.run_script("start.sh", "--type", "hotfix", "x").returncode, 0)
        self.assertNotEqual(self.run_script("start.sh", "7").returncode, 0)  # gh cannot read the issue

    def test_ship_cleans_up_a_merged_branch(self) -> None:
        worktree = Path(self.parse(self.run_script("start.sh", "Small change").stdout)["WORKTREE"])
        (worktree / "a.txt").write_text("a")
        git(worktree, "add", "a.txt")
        subprocess.run(["git", "-C", str(worktree), "commit", "-q", "-m", "feat: a"], check=True, env=self.env)
        git(worktree, "push", "-q", "origin", "feature/small-change")

        result = self.run_script("ship.sh", "feature/small-change", FAKE_PR_STATE="MERGED")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(worktree.exists())
        self.assertEqual(git(self.repo, "branch", "--list", "feature/small-change"), "")
        self.assertEqual(git(self.repo, "ls-remote", "--heads", "origin", "feature/small-change"), "")
        self.assertIn("UPDATED_BASE=main", result.stdout)

    def test_ship_keeps_the_metrics_record_and_removes_the_raw_logs(self) -> None:
        (self.repo / ".gitignore").write_text(".claude/worktrees/\n.ai/\n")
        git(self.repo, "add", ".gitignore")
        subprocess.run(["git", "-C", str(self.repo), "commit", "-q", "-m", "chore: ignore run state"],
                       check=True, env=self.env)
        git(self.repo, "push", "-q", "origin", "main")
        worktree = Path(self.parse(self.run_script("start.sh", "Small change").stdout)["WORKTREE"])
        git(worktree, "branch", "-m", "feature/12-small-change")
        raw_command = "git push --force origin main /home/someone/private"
        state = worktree / ".ai/feature/12-small-change"
        state.mkdir(parents=True)
        (state / "guard-log.jsonl").write_text(
            json.dumps({"rule": "no-force-push-protected", "command": raw_command}) + "\n")
        (state / "decisions.jsonl").write_text(
            json.dumps({"kind": "decision", "by": "agent", "decision": "RAW-DECISION"}) + "\n")
        (state / "notes.md").write_text("2026-11-24T10:00:00Z plan started\n"
                                         "2026-11-24T11:00:00Z learn done 0 proposals\n")
        stray = self.repo / ".ai/feature/12-small-change"  # run state left in the main checkout
        stray.mkdir(parents=True)
        (stray / "decisions.jsonl").write_text(
            "{}\n" + json.dumps({"kind": "decision", "by": "agent", "decision": "RAW-DECISION"}) + "\n")
        edited = self.tmp / "edited-body.md"

        result = self.run_script("ship.sh", "feature/12-small-change", FAKE_PR_STATE="MERGED",
                                 FAKE_PR_BODY="## Run stats\n\nRun stats: preset supervised; early\n",
                                 FAKE_PR_EDITED=str(edited))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(worktree.exists())
        self.assertFalse(stray.exists())
        metrics = self.repo / ".ai/metrics.jsonl"
        self.assertIn(f"METRICS={metrics}", result.stdout)
        self.assertIn("RUN_STATS=Run stats: ", result.stdout)
        self.assertIn("REMOVED_RUN_STATE=", result.stdout)
        records = [json.loads(line) for line in metrics.read_text().splitlines()]
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["ticket"], 12)
        self.assertEqual(records[0]["guardrail_blocks"], {"no-force-push-protected": 1})
        self.assertEqual(records[0]["decisions"], {"with_human": 0, "without_human": 2})  # both dirs
        run_stats = self.parse(result.stdout)["RUN_STATS"]
        self.assertEqual(edited.read_text(), f"## Run stats\n\n{run_stats}\n")
        self.assertIn("PR_BODY=updated", result.stdout)
        self.assertNotIn("/home/someone", metrics.read_text())
        self.assertNotIn("RAW-DECISION", metrics.read_text())
        self.assertEqual(sorted(p.name for p in (self.repo / ".ai").iterdir()), ["metrics.jsonl"])

    def test_ship_keeps_the_run_state_until_learn_ran(self) -> None:
        (self.repo / ".git/info/exclude").write_text(".ai/\n")
        worktree = Path(self.parse(self.run_script("start.sh", "Small change").stdout)["WORKTREE"])
        state = worktree / ".ai/feature/small-change"
        state.mkdir(parents=True)
        (state / "notes.md").write_text("2026-11-24T10:00:00Z ship done\n2026-11-24T10:05:00Z learn started\n")
        refused = self.run_script("ship.sh", "feature/small-change", FAKE_PR_STATE="MERGED")
        self.assertEqual(refused.returncode, 1)
        self.assertIn("/ai:retro", refused.stderr)
        self.assertTrue(state.exists())
        self.assertFalse((self.repo / ".ai/metrics.jsonl").exists())

        skipped = self.run_script("ship.sh", "--skip-learn", "feature/small-change", FAKE_PR_STATE="MERGED")
        self.assertEqual(skipped.returncode, 0, skipped.stderr)
        self.assertFalse(worktree.exists())

    def test_ship_refuses_unmerged_dirty_and_shared(self) -> None:
        worktree = Path(self.parse(self.run_script("start.sh", "Small change").stdout)["WORKTREE"])
        self.assertIn("OPEN", self.run_script("ship.sh", "feature/small-change", FAKE_PR_STATE="OPEN").stderr)
        (worktree / "wip.txt").write_text("wip")
        self.assertIn("uncommitted", self.run_script("ship.sh", "feature/small-change", FAKE_PR_STATE="MERGED").stderr)
        self.assertTrue(worktree.exists())
        self.assertNotEqual(self.run_script("ship.sh", "main", "--force").returncode, 0)
        self.assertNotEqual(self.run_script("ship.sh", "master").returncode, 0)
        self.assertNotEqual(self.run_script("ship.sh", "dev", AI_PROTECTED_BRANCHES="main,dev").returncode, 0)

        forced = self.run_script("ship.sh", "--force", "feature/small-change")
        self.assertEqual(forced.returncode, 0, forced.stderr)
        self.assertFalse(worktree.exists())

    def test_rename_retargets_the_branch_to_a_sub_issue(self) -> None:
        worktree = self.start_big()
        result = self.run_in(worktree, "start.sh", "--rename", "31",
                             FAKE_ISSUE_JSON='{"title":"Slice one","labels":[{"name":"enhancement"}]}')
        self.assertEqual(result.returncode, 0, result.stderr)
        out = self.parse(result.stdout)
        self.assertEqual(out["BRANCH"], "feature/31-slice-one")
        self.assertEqual(out["RENAMED_FROM"], "feature/20-big")
        self.assertEqual(out["WORKTREE"], str(worktree))
        self.assertEqual(out["REUSED"], "yes")
        self.assertEqual(git(worktree, "branch", "--show-current").strip(), "feature/31-slice-one")
        self.assertEqual(git(self.repo, "branch", "--list", "feature/20-big"), "")
        self.assertTrue((worktree / ".ai/feature/31-slice-one/plan.md").exists())
        self.assertFalse((worktree / ".ai/feature/20-big").exists())

    def test_rename_maps_the_label_to_the_type(self) -> None:
        worktree = self.start_big()
        out = self.parse(self.run_in(worktree, "start.sh", "--rename", "31",
                                     FAKE_ISSUE_JSON='{"title":"Slice one","labels":[{"name":"bug"}]}').stdout)
        self.assertEqual(out["BRANCH"], "fix/31-slice-one")

    def test_rename_refuses_a_branch_with_commits(self) -> None:
        worktree = self.start_big()
        (worktree / "a.txt").write_text("a")
        git(worktree, "add", "a.txt")
        subprocess.run(["git", "-C", str(worktree), "commit", "-q", "-m", "feat: a"], check=True, env=self.env)
        result = self.run_in(worktree, "start.sh", "--rename", "31",
                             FAKE_ISSUE_JSON='{"title":"Slice one","labels":[]}')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(git(worktree, "branch", "--show-current").strip(), "feature/20-big")
        self.assertTrue((worktree / ".ai/feature/20-big/plan.md").exists())

    def test_rename_refuses_an_existing_target(self) -> None:
        worktree = self.start_big()
        git(self.repo, "branch", "feature/31-slice-one", "main")
        result = self.run_in(worktree, "start.sh", "--rename", "31",
                             FAKE_ISSUE_JSON='{"title":"Slice one","labels":[]}')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(git(worktree, "branch", "--show-current").strip(), "feature/20-big")
        self.assertTrue((worktree / ".ai/feature/20-big").exists())

    def test_rename_refuses_the_base_branch_and_bad_input(self) -> None:
        fake = '{"title":"Slice one","labels":[]}'
        on_main = self.run_in(self.repo, "start.sh", "--rename", "31", FAKE_ISSUE_JSON=fake)
        self.assertEqual(on_main.returncode, 1)
        self.assertEqual(git(self.repo, "branch", "--show-current").strip(), "main")
        worktree = self.start_big()
        self.assertEqual(self.run_in(worktree, "start.sh", "--rename", "Some text").returncode, 64)
        epic = self.run_in(worktree, "start.sh", "--rename", "31",
                           FAKE_ISSUE_JSON='{"title":"Billing","labels":[{"name":"epic"}]}')
        self.assertEqual(epic.returncode, 65)

    def test_rename_to_the_same_name_is_a_no_op(self) -> None:
        worktree = self.start_big()
        git(worktree, "branch", "-m", "feature/31-slice-one")
        result = self.run_in(worktree, "start.sh", "--rename", "31",
                             FAKE_ISSUE_JSON='{"title":"Slice one","labels":[]}')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.parse(result.stdout)["BRANCH"], "feature/31-slice-one")

    def test_rename_refuses_when_the_target_state_dir_exists(self) -> None:
        worktree = self.start_big()
        (worktree / ".ai/feature/31-slice-one").mkdir()
        result = self.run_in(worktree, "start.sh", "--rename", "31",
                             FAKE_ISSUE_JSON='{"title":"Slice one","labels":[]}')
        self.assertEqual(result.returncode, 1)
        self.assertIn(".ai/feature/31-slice-one already exists", result.stderr)
        self.assertEqual(git(worktree, "branch", "--show-current").strip(), "feature/20-big")
        self.assertTrue((worktree / ".ai/feature/20-big/plan.md").exists())

    @unittest.skipIf(os.geteuid() == 0, "permissions are not enforced for root")
    def test_rename_restores_the_branch_when_the_state_move_fails(self) -> None:
        worktree = self.start_big()
        parent = worktree / ".ai/feature"
        parent.chmod(0o555)
        try:
            result = self.run_in(worktree, "start.sh", "--rename", "31",
                                 FAKE_ISSUE_JSON='{"title":"Slice one","labels":[]}')
        finally:
            parent.chmod(0o755)
        self.assertEqual(result.returncode, 1)
        self.assertIn("branch name restored", result.stderr)
        self.assertEqual(git(worktree, "branch", "--show-current").strip(), "feature/20-big")
        self.assertTrue((worktree / ".ai/feature/20-big/plan.md").exists())

    def test_rename_uses_the_given_base_branch(self) -> None:
        git(self.repo, "checkout", "-q", "-b", "develop")
        (self.repo / "d.txt").write_text("d")
        git(self.repo, "add", "d.txt")
        subprocess.run(["git", "-C", str(self.repo), "commit", "-q", "-m", "feat: d"], check=True, env=self.env)
        git(self.repo, "push", "-q", "origin", "develop")
        git(self.repo, "checkout", "-q", "main")
        worktree = Path(self.parse(self.run_script("start.sh", "--base", "develop", "Big").stdout)["WORKTREE"])
        fake = '{"title":"Slice one","labels":[]}'
        default = self.run_in(worktree, "start.sh", "--rename", "31", FAKE_ISSUE_JSON=fake)
        self.assertEqual(default.returncode, 1)
        self.assertIn("beyond origin/main", default.stderr)
        result = self.run_in(worktree, "start.sh", "--base", "develop", "--rename", "31", FAKE_ISSUE_JSON=fake)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.parse(result.stdout)["BRANCH"], "feature/31-slice-one")

    def test_rename_refuses_a_protected_branch(self) -> None:
        worktree = self.start_big()
        result = self.run_in(worktree, "start.sh", "--rename", "31", AI_PROTECTED_BRANCHES="main,feature/20-big",
                             FAKE_ISSUE_JSON='{"title":"Slice one","labels":[]}')
        self.assertEqual(result.returncode, 1)
        self.assertIn("protected", result.stderr)
        self.assertEqual(git(worktree, "branch", "--show-current").strip(), "feature/20-big")

    def test_start_reuses_the_renamed_worktree(self) -> None:
        worktree = self.start_big()
        fake = '{"title":"Slice one","labels":[]}'
        self.run_in(worktree, "start.sh", "--rename", "31", FAKE_ISSUE_JSON=fake)
        again = self.parse(self.run_script("start.sh", "31", FAKE_ISSUE_JSON=fake).stdout)
        self.assertEqual(again["REUSED"], "yes")
        self.assertEqual(again["WORKTREE"], str(worktree))


class PortabilityTest(unittest.TestCase):
    def test_array_expansions_are_safe_when_empty_under_set_u(self) -> None:
        # bash before 4.4 (macOS ships 3.2) treats "${a[@]}" of an empty array as unset under
        # `set -u`; ${a[@]+"${a[@]}"} expands to nothing instead.
        import re

        bare = re.compile(r'(?<!\+)"\$\{(\w+)\[@\]\}"')
        for script in sorted(SCRIPTS.glob("*.sh")):
            for number, line in enumerate(script.read_text().splitlines(), 1):
                for name in bare.findall(line):
                    with self.subTest(script=script.name, line=number):
                        self.assertIn(f'${{{name}[@]+"${{{name}[@]}}"}}', line)


if __name__ == "__main__":
    unittest.main()
