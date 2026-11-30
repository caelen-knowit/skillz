"""Tests for plugins/ai/hooks/guard.py, run as Claude Code runs it: JSON on stdin."""

import importlib.util
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from support import make_tmp

GUARD = Path(__file__).resolve().parents[1] / "plugins/ai/hooks/guard.py"


def guard(command: str, cwd: str = "", protected: str | None = None, branch_pattern: str | None = None,
          description: str | None = None) -> subprocess.CompletedProcess:
    tool_input = {"command": command}
    if description is not None:
        tool_input["description"] = description
    event = json.dumps({"tool_input": tool_input, "cwd": cwd})
    env = {k: v for k, v in os.environ.items() if k not in ("AI_PROTECTED_BRANCHES", "AI_BRANCH_PATTERN")}
    if protected is not None:
        env["AI_PROTECTED_BRANCHES"] = protected
    if branch_pattern is not None:
        env["AI_BRANCH_PATTERN"] = branch_pattern
    return subprocess.run([sys.executable, "-I", str(GUARD)], input=event, text=True, capture_output=True, env=env)


def run(command: str, cwd: str = "", protected: str | None = None, branch_pattern: str | None = None) -> int:
    return guard(command, cwd, protected, branch_pattern).returncode


def repo_on(branch: str) -> str:
    path = str(make_tmp())
    subprocess.run(["git", "init", "-q", "-b", branch, path], check=True)
    subprocess.run(["git", "-C", path, "commit", "-q", "--allow-empty", "-m", "init"], check=True,
                   env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@t", "PATH": "/usr/bin:/bin"})
    return path


# Fake secrets are built from pieces so this file's own diff holds no secret.
AWS_KEY = "AKIA" + "Q3EGRZ7YB2XK4PLM"
GH_TOKEN = "ghp" + "_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
PRIVATE_KEY = "-----BEGIN RSA " + "PRIVATE KEY-----\nMIIEow\n-----END RSA PRIVATE KEY-----"


def hook(event: dict, cwd: str = "", env: dict | None = None) -> subprocess.CompletedProcess:
    """Run the guard on any tool event, e.g. {"tool_name": "Edit", "tool_input": {...}}."""
    event = {"cwd": cwd, **event}
    base = {k: v for k, v in os.environ.items() if k not in ("AI_PROTECTED_BRANCHES", "AI_BRANCH_PATTERN")}
    return subprocess.run([sys.executable, "-I", str(GUARD)], input=json.dumps(event), text=True,
                          capture_output=True, env={**base, **(env or {})})


def bash(command: str, cwd: str = "", env: dict | None = None) -> subprocess.CompletedProcess:
    return hook({"tool_name": "Bash", "tool_input": {"command": command}}, cwd, env)


HEREDOC_OK = "git commit -m \"$(cat <<'EOF'\nfix(backend): handle empty token\n\nWhy; because | reasons.\nEOF\n)\""
HEREDOC_BAD = "git commit -m \"$(cat <<'EOF'\nUpdated stuff\n\nbody\nEOF\n)\""


class GuardTest(unittest.TestCase):
    def test_blocked(self) -> None:
        for command in [
            "gh pr merge 12 --squash",
            "gh api -X PUT repos/o/r/pulls/1/merge",
            "gh api -X POST repos/o/r/merges -f base=main -f head=x",
            "gh api graphql -f query='mutation { mergePullRequest(input: {}) { clientMutationId } }'",
            "git push --force origin main",
            "git push origin +master",
            "git -C /tmp/x push --force origin main",
            "git -c core.editor=true push -f origin main",
            "git push --force-with-lease origin HEAD:refs/heads/main",
            'git commit -m "fixed stuff"',
            'git commit -m "feat: Add thing"',
            'git commit -m "feat: add thing."',
            "git commit -m 'feat(x): " + "a" * 80 + "'",
            'git add . && git commit -m "wip"',
            'git -C /tmp/x commit -m "Bad Message."',
            "git --no-pager commit -m wip",
            HEREDOC_BAD,
        ]:
            with self.subTest(command=command):
                self.assertEqual(run(command), 2)

    def test_allowed(self) -> None:
        for command in [
            "ls -la",
            "gh pr view 12",
            "gh api repos/o/r/pulls/1 -q .mergeable_state",
            "git push origin main",
            "git push -f origin feature/12-x",
            "git push -f origin prod",
            "git -C /tmp/x push --force origin feature/12-x",
            'git commit -m "feat(api): add bug template; and more"',
            'git commit -m "fix!: drop legacy flag"',
            "git commit --amend --no-edit",
            "git commit -F missing-file.txt",
            "git commit -F -",
            HEREDOC_OK,
        ]:
            with self.subTest(command=command):
                self.assertEqual(run(command), 0)

    def test_force_push_without_refspec_uses_current_branch(self) -> None:
        self.assertEqual(run("git push --force", repo_on("main")), 2)
        self.assertEqual(run("git push --force", repo_on("dev")), 0)

    def test_protected_branches_come_from_the_env(self) -> None:
        self.assertEqual(run("git push -f origin prod", protected="main,prod"), 2)
        self.assertEqual(run("git push -f origin main", protected="dev"), 0)
        self.assertEqual(run("git push -f origin main", protected=""), 2)  # empty means the default

    def test_commit_message_from_file(self) -> None:
        repo = str(make_tmp())
        Path(repo, "good.txt").write_text("# comment\nfeat(guard): read -F files\n\nbody\n")
        Path(repo, "bad.txt").write_text("Updated stuff\n")
        self.assertEqual(run("git commit -F good.txt", repo), 0)
        self.assertEqual(run("git commit --file=bad.txt", repo), 2)
        self.assertEqual(run(f"git -C {repo} commit -F bad.txt"), 2)

    def test_branch_names(self) -> None:
        for command in [
            "git switch -c my-branch",
            "git switch --create=Feature/12-x",
            "git checkout -b feature/12_x",
            "git checkout -Bwip",
            "git worktree add -b feat/12-x .claude/worktrees/x origin/main",
            "git branch fix/12-x-",
            "git branch --track hotfix origin/main",
            "git -C /tmp/x switch -c tmp",
        ]:
            with self.subTest(command=command):
                self.assertEqual(run(command), 2)
        for command in [
            "git switch -c feature/12-add-thing",
            "git checkout -b fix/7-null-token",
            "git worktree add --quiet --no-track -b chore/release-1.4.0 .claude/worktrees/x origin/main",
            "git worktree add --detach .claude/worktrees/review-12 origin/x",
            "git branch chore/remove-old-dags",
            "git switch main",
            "git checkout -- file.txt",
            "git branch -D whatever",
            "git branch -m old new",
            "git branch --show-current",
            "git branch",
        ]:
            with self.subTest(command=command):
                self.assertEqual(run(command), 0)

    def test_branch_pattern_comes_from_the_env(self) -> None:
        self.assertEqual(run("git switch -c feature/add-thing", branch_pattern=r"feature/[a-z-]+"), 0)
        self.assertEqual(run("git switch -c fix/12-x", branch_pattern=r"feature/[a-z-]+"), 2)
        self.assertEqual(run("git switch -c anything", branch_pattern="("), 0)  # broken pattern blocks nothing

    def test_pr_titles(self) -> None:
        for command in [
            'gh pr create --title "Add thing" --body x',
            "gh pr create -t 'feat: Add thing'",
            'gh pr edit 12 --title="fix: done."',
            'gh -R o/r pr create --title "wip" --body x',
        ]:
            with self.subTest(command=command):
                self.assertEqual(run(command), 2)
        for command in [
            'gh pr create --base main --title "feat(build): verify the developer" --body-file b.md',
            "gh pr edit 12 -t 'fix!: drop flag'",
            "gh pr create --fill",
            'gh issue create --title "Add a thing" --body pr',
        ]:
            with self.subTest(command=command):
                self.assertEqual(run(command), 0)

    def test_block_message_names_the_rule(self) -> None:
        for command, rule in [
            ("gh pr merge 12 --squash", "no-merge"),
            ("gh api -X PUT repos/o/r/pulls/1/merge", "no-merge"),
            ("git push --force origin main", "no-force-push-protected"),
            ('git commit -m "fixed stuff"', "conventional-commit"),
            ('gh pr create --title "Add thing" --body x', "conventional-pr-title"),
            ("git switch -c my-branch", "branch-name"),
        ]:
            with self.subTest(command=command):
                result = guard(command)
                self.assertEqual(result.returncode, 2)
                self.assertTrue(result.stderr.startswith(f"[{rule}] "), result.stderr)

    def test_a_block_is_logged_to_the_tickets_run_state(self) -> None:
        repo = repo_on("feature/26-guard-log")
        state = Path(repo, ".ai/feature/26-guard-log")
        state.mkdir(parents=True)
        (state / "phase").write_text("build\n")
        Path(repo, "sub").mkdir()
        result = guard('git commit -m "fixed stuff"', str(Path(repo, "sub")), description="Commit the fix")
        self.assertEqual(result.returncode, 2)
        lines = (state / "guard-log.jsonl").read_text().splitlines()
        self.assertEqual(len(lines), 1)
        entry = json.loads(lines[0])
        self.assertEqual(entry["rule"], "conventional-commit")
        self.assertEqual(entry["command"], 'git commit -m "fixed stuff"')
        self.assertEqual(entry["branch"], "feature/26-guard-log")
        self.assertEqual(entry["ticket"], 26)
        self.assertEqual(entry["phase"], "build")
        self.assertEqual(entry["reason"], "Commit the fix")
        self.assertRegex(entry["time"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d")

    def test_the_logged_phase_is_the_one_phase_sh_entered(self) -> None:
        repo = repo_on("feature/32-phases")
        state = Path(repo, ".ai/feature/32-phases")
        phase_sh = Path(__file__).resolve().parents[1] / "plugins/ai/scripts/phase.sh"
        subprocess.run(["bash", str(phase_sh), "enter", "verify", "--state-dir", str(state)],
                       check=True, capture_output=True)
        self.assertEqual(guard('git commit -m "fixed stuff"', repo).returncode, 2)
        entry = json.loads((state / "guard-log.jsonl").read_text().splitlines()[0])
        self.assertEqual(entry["phase"], "verify")

    def test_only_the_first_line_of_the_phase_file_is_logged(self) -> None:
        repo = repo_on("feature/26-guard-log")
        state = Path(repo, ".ai/feature/26-guard-log")
        state.mkdir(parents=True)
        (state / "phase").write_text("review\nleftover\n")
        self.assertEqual(guard('git commit -m "fixed stuff"', repo).returncode, 2)
        entry = json.loads((state / "guard-log.jsonl").read_text().splitlines()[0])
        self.assertEqual(entry["phase"], "review")

    def test_an_allowed_command_is_not_logged(self) -> None:
        repo = repo_on("feature/26-guard-log")
        state = Path(repo, ".ai/feature/26-guard-log")
        state.mkdir(parents=True)
        self.assertEqual(guard('git commit -m "feat(guard): log blocks"', repo).returncode, 0)
        self.assertEqual(list(state.iterdir()), [])

    def test_without_run_state_blocking_works_and_nothing_is_written(self) -> None:
        repo = repo_on("feature/26-guard-log")
        result = guard("git switch -c my-branch", repo)
        self.assertEqual(result.returncode, 2)
        self.assertTrue(result.stderr.startswith("[branch-name] "), result.stderr)
        self.assertFalse(Path(repo, ".ai").exists())
        # Not a git repository at all.
        self.assertEqual(guard("git switch -c my-branch", str(make_tmp())).returncode, 2)

    def test_an_unwritable_log_still_blocks(self) -> None:
        repo = repo_on("feature/26-guard-log")
        state = Path(repo, ".ai/feature/26-guard-log")
        (state / "guard-log.jsonl").mkdir(parents=True)  # a directory where the log file should be
        result = guard('git commit -m "fixed stuff"', repo)
        self.assertEqual(result.returncode, 2)
        self.assertTrue(result.stderr.startswith("[conventional-commit] "), result.stderr)

    def test_bad_input_is_allowed(self) -> None:
        result = subprocess.run([sys.executable, "-I", str(GUARD)], input="not json", text=True)
        self.assertEqual(result.returncode, 0)


class SecretsTest(unittest.TestCase):
    def test_a_pr_or_issue_body_with_a_secret_is_blocked(self) -> None:
        for command in [
            f'gh issue create --title "Bug" --body "the key is {AWS_KEY}"',
            f'gh pr create --title "feat: add x" --body "token {GH_TOKEN}"',
            f"gh issue comment 12 -b 'export GITHUB_TOKEN={GH_TOKEN}'",
            f'gh pr edit 12 --body "{PRIVATE_KEY}"',
        ]:
            with self.subTest(command=command):
                result = bash(command)
                self.assertEqual(result.returncode, 2)
                self.assertTrue(result.stderr.startswith("[secrets] "), result.stderr)

    def test_ordinary_text_and_placeholders_are_not_secrets(self) -> None:
        for command in [
            'gh issue create --title "Token refresh fails" --body "The token expires after 3600 seconds."',
            'gh pr create --title "feat: add x" --body "Set GITHUB_TOKEN=<token> before running."',
            "gh pr create --title 'feat: add x' --body 'export API_KEY=${API_KEY}'",
            'gh issue create --title x --body "password: your-password-here, api_key=xxxxxxxxxxxxxxxx"',
            'gh issue create --title x --body "aws example AKIAIOSFODNN7EXAMPLE"',
            'gh pr create --title "feat: add x" --body "secret_key = settings.SECRET_KEY and token = get_token(3)"',
            'gh pr create --title "feat: add x" --body "Uses sha 9f1c2e7d4b6a8c0e2f4a6b8d0c2e4f6a8b0d2c4e"',
            'gh issue create --title x --body "set the password_min_length=12 rule"',
        ]:
            with self.subTest(command=command):
                result = bash(command)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_commit_that_adds_a_secret_is_blocked_and_logged(self) -> None:
        repo = repo_on("feature/31-guardrails")
        state = Path(repo, ".ai/feature/31-guardrails")
        state.mkdir(parents=True)
        Path(repo, "config.py").write_text(f'AWS_ACCESS_KEY_ID = "{AWS_KEY}"\n')
        subprocess.run(["git", "-C", repo, "add", "config.py"], check=True)
        result = hook({"tool_name": "Bash", "tool_input": {"command": 'git commit -m "feat(api): add config"',
                                                           "description": "Commit config"}}, repo)
        self.assertEqual(result.returncode, 2)
        self.assertTrue(result.stderr.startswith("[secrets] "), result.stderr)
        entry = json.loads((state / "guard-log.jsonl").read_text().splitlines()[0])
        self.assertEqual(entry["rule"], "secrets")
        self.assertEqual(entry["ticket"], 31)

    def test_a_secrets_block_logs_no_command_text(self) -> None:
        repo = repo_on("feature/31-guardrails")
        state = Path(repo, ".ai/feature/31-guardrails")
        state.mkdir(parents=True)
        result = bash(f'gh issue comment 3 --body "key {AWS_KEY}"', repo)
        self.assertEqual(result.returncode, 2)
        log = (state / "guard-log.jsonl").read_text()
        self.assertNotIn(AWS_KEY, log)
        entry = json.loads(log.splitlines()[0])
        self.assertEqual((entry["rule"], entry["command"]), ("secrets", "<redacted>"))

    def test_a_commit_of_unstaged_changes_with_all_is_checked(self) -> None:
        repo = repo_on("main")
        Path(repo, "a.txt").write_text("hello\n")
        subprocess.run(["git", "-C", repo, "add", "a.txt"], check=True)
        self.assertEqual(bash('git commit -m "feat: add a"', repo).returncode, 0)
        Path(repo, "a.txt").write_text(f"{GH_TOKEN}\n")
        self.assertEqual(bash('git commit -am "feat: add a"', repo).returncode, 2)
        self.assertEqual(bash('git commit -a -m "feat: add a"', repo).returncode, 2)

    def test_a_commit_message_with_a_secret_is_blocked(self) -> None:
        self.assertEqual(bash(f'git commit -m "fix: rotate {AWS_KEY}"', repo_on("main")).returncode, 2)

    def test_a_commit_of_ordinary_code_is_allowed(self) -> None:
        repo = repo_on("main")
        Path(repo, "auth.py").write_text(
            'token = os.environ["GITHUB_TOKEN"]\npassword = getpass()\nAPI_KEY = "<api-key>"\n'
        )
        subprocess.run(["git", "-C", repo, "add", "auth.py"], check=True)
        self.assertEqual(bash('git commit -m "feat(auth): read the token"', repo).returncode, 0)

    def test_a_removed_secret_is_not_blocked(self) -> None:
        repo = repo_on("main")
        Path(repo, "old.env").write_text(f"KEY={AWS_KEY}\n")
        env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@t", "PATH": "/usr/bin:/bin"}
        subprocess.run(["git", "-C", repo, "add", "old.env"], check=True)
        subprocess.run(["git", "-C", repo, "commit", "-qm", "x"], check=True, env=env)
        subprocess.run(["git", "-C", repo, "rm", "-q", "old.env"], check=True)
        self.assertEqual(bash('git commit -m "fix: drop the leaked key"', repo).returncode, 0)


def edit(path: str, tool: str = "Edit", cwd: str = "") -> subprocess.CompletedProcess:
    key = "notebook_path" if tool == "NotebookEdit" else "file_path"
    return hook({"tool_name": tool, "tool_input": {key: path}}, cwd)


GUARDED_FILES = [
    "plugins/ai/hooks/guard.py",
    "plugins/ai/hooks/hooks.json",
    ".claude/settings.json",
    ".claude/settings.local.json",
    ".github/workflows/ci.yml",
    ".gitlab-ci.yml",
    "azure-pipelines.yml",
    "Jenkinsfile",
    ".circleci/config.yml",
    "docs/agents/ai.json",
]


class SelfEditTest(unittest.TestCase):
    def test_editing_guardrails_permissions_or_ci_is_blocked(self) -> None:
        repo = repo_on("main")
        for relative in GUARDED_FILES:
            for tool in ("Edit", "Write", "MultiEdit"):
                with self.subTest(path=relative, tool=tool):
                    result = edit(str(Path(repo, relative)), tool, repo)
                    self.assertEqual(result.returncode, 2)
                    self.assertTrue(result.stderr.startswith("[self-edit] "), result.stderr)
        self.assertEqual(edit(str(Path.home() / ".claude/settings.json"), "Write", repo).returncode, 2)
        self.assertEqual(edit(".claude/settings.json", "Edit", repo).returncode, 2)  # relative to cwd

    def test_editing_other_files_is_allowed(self) -> None:
        repo = repo_on("main")
        for relative in [
            "src/app.py",
            "docs/hooks.md",
            "tests/test_guard.py",
            ".github/ISSUE_TEMPLATE/bug.md",
            ".github/pull_request_template.md",
            ".claude/agents/reviewer.md",
            "settings.json",
            "docs/workflows/ci.yml",
        ]:
            with self.subTest(path=relative):
                self.assertEqual(edit(str(Path(repo, relative)), "Write", repo).returncode, 0)
        self.assertEqual(edit(str(Path(repo, "nb.ipynb")), "NotebookEdit", repo).returncode, 0)

    def test_writing_a_guarded_file_from_bash_is_blocked(self) -> None:
        repo = repo_on("main")
        for command in [
            "echo '{}' > .claude/settings.json",
            "echo x >> .github/workflows/ci.yml",
            "cat new.yml >.gitlab-ci.yml",
            "sed -i 's/a/b/' plugins/ai/hooks/guard.py",
            "sed -i.bak -e s/a/b/ plugins/ai/hooks/hooks.json",
            "printf x | tee -a .claude/settings.local.json",
            "cp /tmp/ci.yml .github/workflows/ci.yml",
            "mv .github/workflows/ci.yml .github/workflows/old.yml",
            "rm .github/workflows/ci.yml",
            "git rm .claude/settings.json",
            "git checkout origin/main -- .github/workflows/ci.yml",
            "git restore .github/workflows/ci.yml",
            "truncate -s 0 Jenkinsfile",
            f"cd {repo} && echo x > .claude/settings.json",
        ]:
            with self.subTest(command=command):
                result = bash(command, repo)
                self.assertEqual(result.returncode, 2)
                self.assertTrue(result.stderr.startswith("[self-edit] "), result.stderr)

    def test_the_project_config_is_changed_only_through_the_setup_script(self) -> None:
        repo = repo_on("main")
        self.assertEqual(bash("echo '{}' > docs/agents/ai.json", repo).returncode, 2)
        setup = 'python3 "$CLAUDE_PLUGIN_ROOT/scripts/config.py" set --preset autonomous'
        self.assertEqual(bash(setup, repo).returncode, 0)

    def test_reading_a_guarded_file_from_bash_is_allowed(self) -> None:
        repo = repo_on("main")
        for command in [
            "cat .github/workflows/ci.yml",
            "grep -n matcher plugins/ai/hooks/hooks.json",
            "cp .github/workflows/ci.yml /tmp/ci-copy.yml",
            "sed -n 1,20p plugins/ai/hooks/guard.py",
            "python3 -I plugins/ai/hooks/guard.py < event.json",
            "git diff .claude/settings.json",
            "git add .github/workflows/ci.yml",
            "jq . .claude/settings.json > /tmp/settings.json",
            "echo hooks.json > notes.txt",
        ]:
            with self.subTest(command=command):
                self.assertEqual(bash(command, repo).returncode, 0, bash(command, repo).stderr)

    def test_the_hook_config_sends_file_edits_to_the_guard(self) -> None:
        config = json.loads((GUARD.parent / "hooks.json").read_text())
        matchers = [
            entry["matcher"] for entry in config["hooks"]["PreToolUse"]
            if any("guard.py" in h["command"] for h in entry["hooks"])
        ]
        tools = {tool for m in matchers for tool in m.split("|")}
        self.assertLessEqual({"Bash", "Edit", "Write", "MultiEdit", "NotebookEdit"}, tools)

    def test_a_self_edit_is_logged(self) -> None:
        repo = repo_on("feature/31-guardrails")
        state = Path(repo, ".ai/feature/31-guardrails")
        state.mkdir(parents=True)
        self.assertEqual(edit(str(Path(repo, ".github/workflows/ci.yml")), "Edit", repo).returncode, 2)
        entry = json.loads((state / "guard-log.jsonl").read_text().splitlines()[0])
        self.assertEqual(entry["rule"], "self-edit")
        self.assertIn(".github/workflows/ci.yml", entry["command"])


class DestructiveOutsideWorktreeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.base = make_tmp(self)
        self.worktree = Path(repo_on("feature/31-guardrails"))
        self.other = Path(repo_on("feature/32-other"))
        self.scratch = self.base / "scratch"
        self.scratch.mkdir()
        self.env = {"TMPDIR": str(self.scratch), "HOME": str(self.base / "home")}

    def run_in_worktree(self, command: str) -> subprocess.CompletedProcess:
        return bash(command, str(self.worktree), self.env)

    def test_destructive_commands_aimed_outside_the_worktree_are_blocked(self) -> None:
        for command in [
            f"rm -rf {self.other}",
            f"rm -r {self.other}/src",
            f"rm -fr {self.other}/*",
            f"rm --recursive --force {self.other}",
            "rm -rf /",
            "rm -rf ~",
            "rm -rf ~/projects",
            "rm -rf $HOME/projects",
            "rm -rf ..",
            f"rm -rf build {self.other}",
            f"cd {self.other} && rm -rf build",
            f"git -C {self.other} reset --hard origin/main",
            f"cd {self.other} && git reset --hard",
            f"git -C {self.other} clean -fdx",
            f"find {self.other} -delete",
        ]:
            with self.subTest(command=command):
                result = self.run_in_worktree(command)
                self.assertEqual(result.returncode, 2)
                self.assertTrue(result.stderr.startswith("[destructive-outside-worktree] "), result.stderr)

    def test_the_same_commands_inside_the_worktree_are_allowed(self) -> None:
        for command in [
            "rm -rf build",
            "rm -rf ./node_modules dist/*",
            f"rm -rf {self.worktree}/build",
            "git reset --hard origin/main",
            "git reset --hard HEAD~1",
            "git clean -fdx",
            f"git -C {self.worktree} reset --hard",
            "find . -name '*.pyc' -delete",
            f"rm -rf {self.scratch}/run-1",
            f"rm {self.other}/notes.txt",
            f"git -C {self.other} reset --soft HEAD~1",
            f"ls {self.other}",
        ]:
            with self.subTest(command=command):
                result = self.run_in_worktree(command)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_block_is_logged(self) -> None:
        state = self.worktree / ".ai/feature/31-guardrails"
        state.mkdir(parents=True)
        self.assertEqual(self.run_in_worktree(f"rm -rf {self.other}").returncode, 2)
        entry = json.loads((state / "guard-log.jsonl").read_text().splitlines()[0])
        self.assertEqual(entry["rule"], "destructive-outside-worktree")

    def test_outside_a_git_repository_nothing_is_blocked(self) -> None:
        self.assertEqual(bash(f"rm -rf {self.other}", str(self.scratch), self.env).returncode, 0)


def repo_with_config(guardrails: dict, branch: str = "feature/31-guardrails") -> str:
    repo = repo_on(branch)
    Path(repo, "docs/agents").mkdir(parents=True)
    Path(repo, "docs/agents/ai.json").write_text(json.dumps({"tracker": "github", "guardrails": guardrails}))
    return repo


def warning(result: subprocess.CompletedProcess) -> str:
    """The warning the guard shows the user: systemMessage on stdout when allowed, stderr when blocked."""
    if result.returncode == 0:
        return json.loads(result.stdout)["systemMessage"] if result.stdout.strip() else ""
    return result.stderr


class ProjectRulesTest(unittest.TestCase):
    RULES = {"rules": [
        {"name": "no-terraform-apply", "pattern": r"\bterraform\s+apply\b",
         "reason": "Run terraform apply from CI, not from an agent."},
    ]}

    def test_a_project_rule_from_the_config_blocks_and_is_logged(self) -> None:
        repo = repo_with_config(self.RULES)
        state = Path(repo, ".ai/feature/31-guardrails")
        state.mkdir(parents=True)
        result = bash("cd infra && terraform apply -auto-approve", repo)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.strip(), "[no-terraform-apply] Run terraform apply from CI, not from an agent.")
        entry = json.loads((state / "guard-log.jsonl").read_text().splitlines()[0])
        self.assertEqual(entry["rule"], "no-terraform-apply")

    def test_commands_the_project_rule_does_not_match_are_allowed(self) -> None:
        repo = repo_with_config(self.RULES)
        for command in ["terraform plan", "ls", 'git commit -m "feat(infra): add terraform module"']:
            with self.subTest(command=command):
                result = bash(command, repo)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, "")

    def test_without_config_or_with_broken_config_only_the_defaults_apply(self) -> None:
        repo = repo_on("main")
        self.assertEqual(bash("terraform apply", repo).returncode, 0)
        Path(repo, "docs/agents").mkdir(parents=True)
        Path(repo, "docs/agents/ai.json").write_text("{ not json")
        self.assertEqual(bash("terraform apply", repo).returncode, 0)
        self.assertEqual(bash("git switch -c wip", repo).returncode, 2)

    def test_a_broken_project_rule_is_skipped_with_a_warning(self) -> None:
        repo = repo_with_config({"rules": [
            {"name": "broken", "pattern": "("},
            {"name": "secrets", "pattern": "ls", "reason": "shadowing a core rule"},
            {"pattern": "ls"},
            {"name": "no-sudo", "pattern": r"^\s*sudo\b"},
        ]})
        result = bash("ls", repo)
        self.assertEqual(result.returncode, 0)
        self.assertIn("broken", warning(result))
        self.assertIn("secrets", warning(result))
        result = bash("sudo rm x", repo)
        self.assertEqual(result.returncode, 2)
        self.assertTrue(result.stderr.startswith("[no-sudo] "), result.stderr)


class DisableRulesTest(unittest.TestCase):
    def test_a_default_rule_can_be_disabled(self) -> None:
        repo = repo_with_config({"disable": ["branch-name", "conventional-commit"]})
        result = bash("git switch -c wip", repo)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")  # no warning for rules that may be disabled
        self.assertEqual(bash('git commit -m "Updated stuff"', repo).returncode, 0)
        self.assertEqual(bash("gh pr create --title 'wip' --body x", repo).returncode, 2)  # still on

    def test_core_rules_stay_on_with_a_warning(self) -> None:
        repo = repo_with_config({"disable": ["no-force-push-protected", "secrets", "self-edit", "branch-name"]})
        for event, rule in [
            ({"tool_name": "Bash", "tool_input": {"command": "git push --force origin main"}},
             "no-force-push-protected"),
            ({"tool_name": "Bash", "tool_input": {"command": f'gh issue create --title x --body "{AWS_KEY}"'}},
             "secrets"),
            ({"tool_name": "Bash", "tool_input": {"command": "echo x > .github/workflows/ci.yml"}}, "self-edit"),
            ({"tool_name": "Edit", "tool_input": {"file_path": str(Path(repo, ".claude/settings.json"))}},
             "self-edit"),
        ]:
            with self.subTest(rule=rule, event=event):
                result = hook(event, repo)
                self.assertEqual(result.returncode, 2)
                self.assertTrue(result.stderr.startswith(f"[{rule}] "), result.stderr)
                self.assertIn("can't be disabled", warning(result))
        result = bash("git switch -c wip", repo)
        self.assertEqual(result.returncode, 0)
        self.assertIn("no-force-push-protected, secrets, self-edit", warning(result))


class GuardDocsTest(unittest.TestCase):
    def test_the_docs_list_every_default_rule_and_the_core_ones(self) -> None:
        spec = importlib.util.spec_from_file_location("guard", GUARD)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        docs = (GUARD.parents[3] / "docs/commands.md").read_text()
        for name in module.RULE_NAMES:
            with self.subTest(rule=name):
                self.assertIn(f"| `{name}` |", docs)
        core = ", ".join(f"`{name}`" for name in module.CORE_RULES)
        self.assertIn(f"Core rules, which can't be disabled: {core}.", docs)


if __name__ == "__main__":
    unittest.main()
