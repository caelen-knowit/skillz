"""Tests for .github/release/release.py, the release script, against real throwaway git repos.
Seams: the CLI (plan, prepare, verify, notes) as a subprocess, plus a few pure helpers. No network:
`origin` is absent or a local bare repository."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

from support import make_tmp

SCRIPT = Path(__file__).resolve().parents[1] / ".github/release/release.py"
GIT = ["git", "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
       "-c", "tag.gpgsign=false"]


def git(root: Path, *args: str) -> str:
    return subprocess.run([*GIT, *args], cwd=root, check=True, capture_output=True, text=True).stdout


def new_repo(case: unittest.TestCase, tag: str | None = "v0.1.0") -> Path:
    root = make_tmp(case)
    git(root, "init", "-q", "-b", "main")
    git(root, "commit", "-q", "--allow-empty", "-m", "feat: initial")
    if tag:
        git(root, "tag", tag)
    return root


def commit(root: Path, subject: str, body: str = "") -> None:
    msg = subject + (f"\n\n{body}" if body else "")
    git(root, "commit", "-q", "--allow-empty", "-m", msg)


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args, "--root", str(root)],
                          capture_output=True, text=True)


def kv(out: str) -> dict[str, str]:
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


class BumpTest(unittest.TestCase):
    def plan(self, root: Path, bump: str = "auto") -> dict[str, str]:
        res = run(root, "plan", "--bump", bump)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        return kv(res.stdout)

    def test_fix_is_patch(self) -> None:
        root = new_repo(self)
        commit(root, "fix(guard): stop blocking x (#2)")
        out = self.plan(root)
        self.assertEqual((out["version"], out["previous"]), ("0.1.1", "v0.1.0"))

    def test_feat_is_minor(self) -> None:
        root = new_repo(self)
        commit(root, "fix: a (#2)")
        commit(root, "feat(plan): b (#3)")
        self.assertEqual(self.plan(root)["version"], "0.2.0")

    def test_bang_is_breaking_and_minor_in_0x(self) -> None:
        root = new_repo(self)
        commit(root, "fix!: drop the old flag (#4)")
        self.assertEqual(self.plan(root)["version"], "0.2.0")

    def test_breaking_change_footer_is_minor_in_0x(self) -> None:
        root = new_repo(self)
        commit(root, "fix: a (#5)", "Why.\n\nBREAKING CHANGE: the flag is gone")
        self.assertEqual(self.plan(root)["version"], "0.2.0")

    def test_auto_never_produces_1_0_0(self) -> None:
        root = new_repo(self, tag="v0.9.4")
        commit(root, "feat!: everything (#6)")
        self.assertEqual(self.plan(root)["version"], "0.10.0")

    def test_breaking_mention_in_prose_is_not_breaking(self) -> None:
        root = new_repo(self)
        commit(root, "feat: a (#7)", "This is not a BREAKING CHANGE: it only adds a flag.")
        self.assertEqual(self.plan(root)["version"], "0.2.0")
        root2 = new_repo(self)
        commit(root2, "fix: a (#7)", "Do not write BREAKING CHANGE: here.")
        self.assertEqual(self.plan(root2)["version"], "0.1.1")

    def test_breaking_is_major_from_1x(self) -> None:
        root = new_repo(self, tag="v1.2.3")
        commit(root, "feat!: new shape (#8)")
        self.assertEqual(self.plan(root)["version"], "2.0.0")
        root2 = new_repo(self, tag="v1.2.3")
        commit(root2, "feat: more (#9)")
        self.assertEqual(self.plan(root2)["version"], "1.3.0")

    def test_explicit_bump_overrides_auto(self) -> None:
        root = new_repo(self)
        commit(root, "fix: a (#2)")
        self.assertEqual(self.plan(root, "minor")["version"], "0.2.0")
        self.assertEqual(self.plan(root, "major")["version"], "1.0.0")
        self.assertEqual(self.plan(root, "patch")["version"], "0.1.1")

    def test_last_tag_is_the_newest_v_tag_reachable(self) -> None:
        root = new_repo(self)
        commit(root, "feat: old (#2)")
        git(root, "tag", "v0.2.0")
        git(root, "tag", "not-a-release")
        commit(root, "fix: new (#3)")
        out = self.plan(root)
        self.assertEqual((out["version"], out["previous"]), ("0.2.1", "v0.2.0"))

    def test_only_first_parent_squash_subjects_count(self) -> None:
        root = new_repo(self)
        git(root, "checkout", "-q", "-b", "topic")
        commit(root, "feat: inner work (#10)")
        git(root, "checkout", "-q", "main")
        commit(root, "fix: on main (#11)")
        git(root, "merge", "-q", "--no-ff", "-m", "Merge branch topic", "topic")
        self.assertEqual(self.plan(root)["version"], "0.1.1")


class PlanTest(unittest.TestCase):
    def test_plan_changes_nothing_in_the_repo(self) -> None:
        root = new_repo(self)
        commit(root, "feat: a (#2)")
        before = (git(root, "status", "--porcelain"), git(root, "tag"), git(root, "rev-parse", "HEAD"))
        res = run(root, "plan", "--bump", "auto")
        self.assertEqual(res.returncode, 0, res.stderr)
        after = (git(root, "status", "--porcelain"), git(root, "tag"), git(root, "rev-parse", "HEAD"))
        self.assertEqual(before, after)

    def stops(self, root: Path, bump: str = "auto") -> str:
        res = run(root, "plan", "--bump", bump)
        self.assertEqual(res.returncode, 10, res.stdout + res.stderr)
        self.assertNotIn("version=", res.stdout)
        return res.stdout

    def test_nothing_releasable_stops_with_reason(self) -> None:
        root = new_repo(self)
        self.assertIn("nothing releasable", self.stops(root))

    def test_only_chore_docs_test_ci_stops(self) -> None:
        root = new_repo(self)
        for s in ("chore: a (#2)", "docs: b (#3)", "test: c (#4)", "ci: d (#5)", "chore(release): 0.1.0 (#6)",
                  "not conventional at all"):
            commit(root, s)
        self.assertIn("nothing releasable", self.stops(root))

    def test_explicit_bump_does_not_override_nothing_releasable(self) -> None:
        root = new_repo(self)
        commit(root, "docs: b (#3)")
        self.assertIn("nothing releasable", self.stops(root, "major"))

    def test_no_v_tag_stops(self) -> None:
        root = new_repo(self, tag=None)
        commit(root, "feat: a (#2)")
        self.assertIn("tag", self.stops(root))

    def test_existing_tag_stops(self) -> None:
        root = new_repo(self)
        commit(root, "fix: a (#2)")
        # v0.1.1 exists but is not reachable from HEAD, so describe still returns v0.1.0
        git(root, "checkout", "-q", "-b", "other")
        commit(root, "chore: x")
        git(root, "tag", "v0.1.1")
        git(root, "checkout", "-q", "main")
        self.assertIn("v0.1.1 already exists", self.stops(root))

    def test_existing_remote_release_branch_stops(self) -> None:
        root = new_repo(self)
        commit(root, "fix: a (#2)")
        bare = make_tmp(self)
        subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
        git(root, "remote", "add", "origin", str(bare))
        git(root, "push", "-q", "origin", "main:refs/heads/chore/release-0.1.1")
        self.assertIn("chore/release-0.1.1 already exists", self.stops(root))

    def test_existing_remote_tag_stops(self) -> None:
        root = new_repo(self)
        commit(root, "fix: a (#2)")
        bare = make_tmp(self)
        subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
        git(root, "remote", "add", "origin", str(bare))
        git(root, "push", "-q", "origin", "HEAD:refs/tags/v0.1.1")
        self.assertIn("v0.1.1 already exists", self.stops(root))

    def test_github_output_gets_key_values(self) -> None:
        root = new_repo(self)
        commit(root, "fix: a (#2)")
        out = make_tmp(self) / "gh_output"
        res = run(root, "plan", "--bump", "auto", "--github-output", str(out))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(kv(out.read_text()), {"version": "0.1.1", "previous": "v0.1.0"})


if __name__ == "__main__":
    unittest.main()
