"""Tests for plugins/ai/scripts/release_docs.py, the docs check of /ai:release, in a real throwaway
git repo with a tag. The script only reports: a stale doc is not an error. No network.
"""

import subprocess
import unittest
from pathlib import Path

from support import make_tmp

SCRIPT = Path(__file__).resolve().parents[1] / "plugins/ai/scripts/release_docs.py"


class ReleaseDocsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = make_tmp(self) / "repo"
        self.git("init", "-q", "-b", "main", str(self.repo), cwd=self.repo.parent)
        self.commit("a.md", "docs/guide.md", message="first")
        self.git("tag", "v1.0.0")

    def git(self, *args: str, cwd: Path | None = None) -> None:
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args],
            cwd=cwd or self.repo, check=True, capture_output=True,
        )

    def commit(self, *paths: str, message: str = "change") -> None:
        for name in paths:
            file = self.repo / name
            file.parent.mkdir(parents=True, exist_ok=True)
            with file.open("a") as f:
                f.write(f"{message}\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def run_script(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["python3", str(SCRIPT), *args], cwd=cwd or self.repo, capture_output=True, text=True)

    def lines(self, *args: str) -> list[str]:
        result = self.run_script(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.splitlines()

    def test_path_changed_since_the_tag_is_updated(self) -> None:
        self.commit("a.md")
        self.assertIn("UPDATED=a.md", self.lines("--since", "v1.0.0", "a.md"))

    def test_path_not_changed_since_the_tag_is_stale(self) -> None:
        self.commit("other.md")
        self.assertIn("STALE=a.md", self.lines("--since", "v1.0.0", "a.md"))

    def test_directory_path_counts_changes_under_it(self) -> None:
        self.commit("docs/new.md")
        self.assertIn("UPDATED=docs", self.lines("--since", "v1.0.0", "docs"))

    def test_missing_path_is_reported_missing(self) -> None:
        out = self.lines("--since", "v1.0.0", "nope.md")
        self.assertIn("MISSING=nope.md", out)
        self.assertNotIn("STALE=nope.md", out)

    def test_change_before_the_tag_does_not_count(self) -> None:
        self.commit("late.md")
        self.git("tag", "v1.1.0")
        self.assertIn("STALE=late.md", self.lines("--since", "v1.1.0", "late.md"))

    def test_no_since_checks_only_that_paths_exist(self) -> None:
        out = self.lines("a.md", "nope.md")
        self.assertIn("UPDATED=a.md", out)
        self.assertIn("MISSING=nope.md", out)
        self.assertEqual(self.lines("--since", "", "a.md")[0], "UPDATED=a.md")

    def test_counts_line_summarises_stale_and_missing(self) -> None:
        self.commit("a.md")
        out = self.lines("--since", "v1.0.0", "a.md", "docs/guide.md", "nope.md", "gone.md")
        self.assertEqual(out[-2:], ["STALE_COUNT=1", "MISSING_COUNT=2"])

    def test_stale_docs_still_exit_0_because_the_check_only_reports(self) -> None:
        result = self.run_script("--since", "v1.0.0", "a.md", "nope.md")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("STALE=a.md", result.stdout)

    def test_unknown_ref_exits_2(self) -> None:
        result = self.run_script("--since", "no-such-tag", "a.md")
        self.assertEqual(result.returncode, 2)
        self.assertIn("no-such-tag", result.stderr)

    def test_option_like_ref_is_an_unknown_ref_not_an_option(self) -> None:
        result = self.run_script("--since=--all", "a.md")
        self.assertEqual(result.returncode, 2)
        self.assertIn("unknown ref", result.stderr)

    def test_outside_a_git_repo_exits_2(self) -> None:
        outside = make_tmp(self)
        result = self.run_script("a.md", cwd=outside)
        self.assertEqual(result.returncode, 2)
        self.assertIn("git", result.stderr)

    def test_no_paths_exits_2(self) -> None:
        self.assertEqual(self.run_script("--since", "v1.0.0").returncode, 2)

    def test_path_outside_the_repo_exits_2(self) -> None:
        self.assertEqual(self.run_script("--since", "v1.0.0", "../elsewhere.md").returncode, 2)


if __name__ == "__main__":
    unittest.main()
