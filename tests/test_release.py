"""Tests for the release script (.github/release/release.py), a thin wrapper around commitizen, as a
subprocess against real throwaway git repos that hold the real cz.json, plugin.json and CHANGELOG.md.
Seams: the CLI (plan, prepare, verify). It runs commitizen for real, so these tests catch a
commitizen upgrade that changes a flag or an output, and cz.json settings that stop doing their job;
they cannot catch a wrong GitHub setting or workflow. No network.

commitizen comes from .github/release/requirements.txt. Without it the tests that need it are
skipped locally and fail when the environment variable CI is set."""

import importlib.util
import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

from support import make_tmp

SCRIPT = Path(__file__).resolve().parents[1] / ".github/release/release.py"
REPO = SCRIPT.parents[2]
PLUGIN = "plugins/ai/.claude-plugin/plugin.json"
HAVE_COMMITIZEN = importlib.util.find_spec("commitizen") is not None
INSTALL = "uv run --no-project --with-requirements .github/release/requirements.txt python3 -m unittest discover -s tests"


def needs_commitizen(case):
    """Skip a test class without commitizen, except in CI, where it must run (and so fail)."""
    if HAVE_COMMITIZEN or os.environ.get("CI"):
        return case
    return unittest.skip(f"commitizen is not installed: run the tests with `{INSTALL}`")(case)


GIT = ["git", "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
       "-c", "tag.gpgsign=false"]


def git(root: Path, *args: str) -> str:
    return subprocess.run([*GIT, *args], cwd=root, check=True, capture_output=True, text=True).stdout


def new_repo(case: unittest.TestCase, tag: str | None = "v0.1.0") -> Path:
    """A repo with the real cz.json, plugin.json and CHANGELOG.md, committed and tagged."""
    root = make_tmp(case)
    git(root, "init", "-q", "-b", "main")
    (root / PLUGIN).parent.mkdir(parents=True)
    for name in ("cz.json", PLUGIN, "CHANGELOG.md"):
        (root / name).write_text((REPO / name).read_text())
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "feat: initial")
    if tag:
        git(root, "tag", tag)
    return root


def commit(root: Path, subject: str, body: str = "") -> None:
    git(root, "commit", "-q", "--allow-empty", "-m", subject + (f"\n\n{body}" if body else ""))


def run(root: Path, *args: str, env: dict[str, str | None] | None = None) -> subprocess.CompletedProcess:
    """Run the script; an `env` value of None removes that variable."""
    full = {k: v for k, v in {**os.environ, **(env or {})}.items() if v is not None}
    return subprocess.run([sys.executable, str(SCRIPT), *args, "--root", str(root)], capture_output=True, text=True,
                          env=full)


class GithubEnv:
    """The files a workflow step provides (GITHUB_OUTPUT, GITHUB_STEP_SUMMARY, RUNNER_TEMP), in a temp dir."""

    def __init__(self, case: unittest.TestCase) -> None:
        self.dir = make_tmp(case)
        self.env = {"GITHUB_OUTPUT": str(self.dir / "output"), "GITHUB_STEP_SUMMARY": str(self.dir / "summary"),
                    "RUNNER_TEMP": str(self.dir)}

    def read(self, name: str) -> str:
        path = self.dir / name
        return path.read_text() if path.exists() else ""

    @property
    def output(self) -> dict[str, str]:
        return kv(self.read("output"))


def kv(out: str) -> dict[str, str]:
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


def plugin_version(root: Path) -> str:
    return json.loads((root / PLUGIN).read_text())["version"]


@needs_commitizen
class PlanTest(unittest.TestCase):
    def plan(self, root: Path, bump: str = "auto") -> dict[str, str]:
        res = run(root, "plan", "--bump", bump)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        return kv(res.stdout)

    def stops(self, root: Path, bump: str = "auto") -> str:
        res = run(root, "plan", "--bump", bump)
        self.assertEqual(res.returncode, 10, res.stdout + res.stderr)
        self.assertEqual(res.stdout, "")
        return res.stderr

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

    def test_breaking_is_minor_while_0x_and_never_1_0_0(self) -> None:
        for tag, subject, body, expected in (("v0.1.0", "fix!: drop the old flag (#4)", "", "0.2.0"),
                                             ("v0.1.0", "fix: a (#5)", "BREAKING CHANGE: the flag is gone", "0.2.0"),
                                             ("v0.9.4", "feat!: everything (#6)", "", "0.10.0")):
            with self.subTest(subject=subject, tag=tag):
                root = new_repo(self, tag=tag)
                commit(root, subject, body)
                self.assertEqual(self.plan(root)["version"], expected)

    def test_explicit_bump_forces_the_increment(self) -> None:
        root = new_repo(self)
        commit(root, "fix: a (#2)")
        self.assertEqual(self.plan(root, "minor")["version"], "0.2.0")
        self.assertEqual(self.plan(root, "major")["version"], "1.0.0")
        self.assertEqual(self.plan(root, "patch")["version"], "0.1.1")

    def test_explicit_smaller_bump_overrides_the_size_downwards(self) -> None:
        root = new_repo(self)
        commit(root, "feat: a (#2)")
        self.assertEqual(self.plan(root, "patch")["version"], "0.1.1")

    def test_github_without_its_environment_is_a_named_error_not_a_traceback(self) -> None:
        root = new_repo(self)
        commit(root, "feat: a (#2)")
        for var in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY", "RUNNER_TEMP"):
            with self.subTest(var=var):
                res = run(root, "plan", "--github", env={**GithubEnv(self).env, var: None})
                self.assertEqual(res.returncode, 1)
                self.assertIn(f"{var} is not set", res.stderr)
                self.assertNotIn("Traceback", res.stderr)

    def test_changelog_entry_has_one_line_per_releasable_type_and_none_for_the_rest(self) -> None:
        root = new_repo(self)
        for subject in ("feat: add-thing (#2)", "fix: fix-thing (#3)", "perf: perf-thing (#4)",
                        "refactor: refactor-thing (#5)", "feat!: break-thing (#6)", "chore: chore-thing (#7)",
                        "docs: docs-thing (#8)", "test: test-thing (#9)", "ci: ci-thing (#10)"):
            commit(root, subject)
        gh = GithubEnv(self)
        self.assertEqual(run(root, "plan", "--github", env=gh.env).returncode, 0)
        body = gh.read("pr-body.md")
        self.assertRegex(body, r"(?s)### Added\n.*add-thing")
        self.assertRegex(body, r"(?s)### Fixed\n.*fix-thing")
        self.assertRegex(body, r"(?s)### Changed\n.*perf-thing")
        self.assertRegex(body, r"(?s)### Changed\n.*refactor-thing")
        self.assertRegex(body, r"(?s)### Added\n.*break-thing")  # a feat! is listed under Added, with no separate section
        for word in ("chore-thing", "docs-thing", "test-thing", "ci-thing"):
            self.assertNotIn(word, body)

    def test_nothing_releasable_stops_with_reason(self) -> None:
        root = new_repo(self)
        self.assertIn("nothing releasable since v0.1.0", self.stops(root))
        for subject in ("chore: a (#2)", "docs: b (#3)", "test: c (#4)", "ci: d (#5)", "not conventional at all"):
            commit(root, subject)
        self.assertIn("nothing releasable", self.stops(root))

    def test_explicit_bump_does_not_force_a_release_when_nothing_is_releasable(self) -> None:
        root = new_repo(self)
        commit(root, "docs: b (#2)")
        for bump in ("patch", "minor", "major"):
            with self.subTest(bump=bump):
                self.assertIn("nothing releasable", self.stops(root, bump))

    def test_no_tag_is_an_error_with_a_reason(self) -> None:
        root = new_repo(self, tag=None)
        commit(root, "feat: a (#2)")
        res = run(root, "plan")
        self.assertEqual(res.returncode, 1)
        self.assertIn("cz bump --get-next failed", res.stderr)

    def test_github_writes_outputs_and_the_pr_body(self) -> None:
        root = new_repo(self)
        commit(root, "fix(guard): stop blocking x (#2)")
        commit(root, "feat: new thing (#3)")
        gh = GithubEnv(self)
        res = run(root, "plan", "--github", env=gh.env)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(gh.output, {"version": "0.2.0", "previous": "v0.1.0"})
        body = gh.read("pr-body.md")
        self.assertTrue(body.startswith(
            "Release 0.2.0: the version bump and the generated changelog entry.\n\n"
            "Edit CHANGELOG.md in this PR if the entry needs changes. GitHub generates the release notes "
            "from the merged PRs.\nMerging this PR tags v0.2.0 and publishes the GitHub release.\n\n"), body)
        self.assertRegex(body, r"(?m)^## v0\.2\.0 \(\d{4}-\d\d-\d\d\)$")
        self.assertRegex(body, r"(?ms)### Added\n\n- new thing \(#3\)\n\n### Fixed\n\n- \*\*guard\*\*: stop blocking x \(#2\)")
        self.assertNotIn("## v0.1.0", body)
        self.assertEqual(gh.read("summary"), "")

    def test_github_nothing_releasable_is_a_summary_not_a_failure(self) -> None:
        root = new_repo(self)
        commit(root, "docs: b (#2)")
        gh = GithubEnv(self)
        res = run(root, "plan", "--github", env=gh.env)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(gh.output, {})
        self.assertFalse((gh.dir / "pr-body.md").exists())
        self.assertRegex(gh.read("summary"), r"(?s)^### Nothing released\n.*nothing releasable since v0\.1\.0")

    def test_github_error_exits_1_with_the_reason_on_stderr_and_in_the_summary(self) -> None:
        root = new_repo(self, tag=None)
        commit(root, "feat: a (#2)")
        gh = GithubEnv(self)
        res = run(root, "plan", "--github", env=gh.env)
        self.assertEqual(res.returncode, 1)
        self.assertIn("cz bump --get-next failed", res.stderr)
        self.assertIn("cz bump --get-next failed", gh.read("summary"))
        self.assertEqual(gh.output, {})

    def test_plan_changes_nothing_in_the_repo(self) -> None:
        root = new_repo(self)
        commit(root, "feat: a (#2)")
        before = (git(root, "status", "--porcelain"), git(root, "tag"), git(root, "rev-parse", "HEAD"))
        self.assertEqual(run(root, "plan", "--github", env=GithubEnv(self).env).returncode, 0)
        self.assertEqual(before, (git(root, "status", "--porcelain"), git(root, "tag"), git(root, "rev-parse", "HEAD")))


@needs_commitizen
class PrepareTest(unittest.TestCase):
    def prepare(self, root: Path, version: str = "0.2.0") -> subprocess.CompletedProcess:
        return run(root, "prepare", "--version", version)

    def test_bumps_plugin_json_and_adds_the_entry_above_0_1_0(self) -> None:
        root = new_repo(self)
        old = (root / "CHANGELOG.md").read_text()
        commit(root, "feat: new thing (#2)")
        res = self.prepare(root)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(plugin_version(root), "0.2.0")
        text = (root / "CHANGELOG.md").read_text()
        self.assertLess(text.index("## v0.2.0 ("), text.index("## v0.1.0 (2026-11-30)"))
        self.assertIn("- new thing (#2)", text)
        self.assertTrue(text.endswith(old))

    def test_goes_to_exactly_the_given_version_without_commit_or_tag(self) -> None:
        root = new_repo(self)
        commit(root, "fix: a (#2)")
        head, tags = git(root, "rev-parse", "HEAD"), git(root, "tag")
        self.assertEqual(self.prepare(root, "0.7.3").returncode, 0)
        self.assertEqual(plugin_version(root), "0.7.3")
        self.assertIn("## v0.7.3 (", (root / "CHANGELOG.md").read_text())
        self.assertEqual((head, tags), (git(root, "rev-parse", "HEAD"), git(root, "tag")))

    def test_a_manifest_added_to_version_files_is_bumped_without_code_change(self) -> None:
        root = new_repo(self)
        config = json.loads((root / "cz.json").read_text())
        config["commitizen"]["version_files"].append('market/m.json:"version"')
        (root / "cz.json").write_text(json.dumps(config))
        (root / "market").mkdir()
        (root / "market/m.json").write_text('{\n  "plugins": [{"name": "ai", "version": "0.1.0"}]\n}\n')
        commit(root, "feat: x (#2)")
        res = self.prepare(root)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(plugin_version(root), "0.2.0")
        self.assertEqual(json.loads((root / "market/m.json").read_text())["plugins"][0]["version"], "0.2.0")

    def test_a_malformed_version_is_refused_and_nothing_changes(self) -> None:
        root = new_repo(self)
        commit(root, "feat: x (#2)")
        res = self.prepare(root, "1.2")
        self.assertEqual(res.returncode, 1)
        self.assertIn("not a version", res.stderr)
        self.assertEqual(git(root, "status", "--porcelain"), "")


class DependenciesTest(unittest.TestCase):
    def test_commitizen_is_installed_in_ci(self) -> None:
        if HAVE_COMMITIZEN:
            return
        if os.environ.get("CI"):
            self.fail(f"commitizen is not installed: run the tests with `{INSTALL}`")
        self.skipTest(f"commitizen is not installed: run the tests with `{INSTALL}`")

    def test_plan_without_commitizen_says_how_to_install_it(self) -> None:
        root = new_repo(self)
        commit(root, "fix: a (#2)")
        # -S leaves out site-packages, so commitizen cannot be imported
        res = subprocess.run([sys.executable, "-S", str(SCRIPT), "plan", "--root", str(root)],
                             capture_output=True, text=True)
        self.assertEqual(res.returncode, 1)
        self.assertIn("pip install --require-hashes -r .github/release/requirements.txt", res.stderr)


class VerifyTest(unittest.TestCase):
    """verify reads files only (no commitizen), so these tests always run."""

    def released(self, version: str = "0.2.0", in_file: str | None = None, entry: bool = True) -> Path:
        root = new_repo(self)
        plugin = (root / PLUGIN).read_text().replace("0.1.0", in_file or version)
        (root / PLUGIN).write_text(plugin)
        if entry:
            text = (root / "CHANGELOG.md").read_text()
            (root / "CHANGELOG.md").write_text(f"## v{version} (2026-02-03)\n\n### Fixed\n\n- A fix (#3)\n\n{text}")
        return root

    def verify(self, root: Path, version: str = "0.2.0") -> subprocess.CompletedProcess:
        return run(root, "verify", "--version", version)

    def test_all_matching_passes(self) -> None:
        res = self.verify(self.released())
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_plugin_json_at_another_version_fails_with_reason(self) -> None:
        res = self.verify(self.released(in_file="0.1.0"))
        self.assertEqual(res.returncode, 11)
        self.assertIn(PLUGIN, res.stderr)

    def test_a_second_version_file_at_another_version_fails(self) -> None:
        root = self.released()
        config = json.loads((root / "cz.json").read_text())
        config["commitizen"]["version_files"].append('market/m.json:"version"')
        (root / "cz.json").write_text(json.dumps(config))
        (root / "market").mkdir()
        (root / "market/m.json").write_text('{"version": "0.1.0"}\n')
        res = self.verify(root)
        self.assertEqual(res.returncode, 11)
        self.assertIn("market/m.json", res.stderr)
        self.assertNotIn(PLUGIN, res.stderr)

    def test_every_matching_line_must_hold_the_version_not_just_one(self) -> None:
        root = self.released()
        (root / PLUGIN).write_text('{"version": "0.2.0",\n "version": "0.1.0"}\n')
        res = self.verify(root)
        self.assertEqual(res.returncode, 11)
        self.assertIn(PLUGIN, res.stderr)

    def test_github_without_its_environment_is_a_named_error(self) -> None:
        for var in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY"):
            with self.subTest(var=var):
                res = run(self.released(), "verify", "--version", "0.2.0", "--github",
                          env={**GithubEnv(self).env, var: None})
                self.assertEqual(res.returncode, 1)
                self.assertIn(f"{var} is not set", res.stderr)
                self.assertNotIn("Traceback", res.stderr)

    def test_missing_changelog_entry_fails(self) -> None:
        res = self.verify(self.released(entry=False))
        self.assertEqual(res.returncode, 11)
        self.assertIn("CHANGELOG.md has no entry for 0.2.0", res.stderr)

    def test_title_gives_the_version(self) -> None:
        gh = GithubEnv(self)
        res = run(self.released(), "verify", "--title", "chore(release): 0.2.0", "--github", env=gh.env)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(gh.output, {"version": "0.2.0"})
        self.assertEqual(gh.read("summary"), "")

    def test_github_failure_is_a_summary_with_no_version_and_exit_11(self) -> None:
        gh = GithubEnv(self)
        res = run(self.released(in_file="0.1.0"), "verify", "--title", "chore(release): 0.2.0", "--github", env=gh.env)
        self.assertEqual(res.returncode, 11, res.stderr)
        self.assertEqual(gh.output, {})
        self.assertRegex(gh.read("summary"), r"(?s)^### No release\n.*" + re.escape(PLUGIN))

    def test_a_title_without_a_plain_version_is_refused_with_a_reason(self) -> None:
        for title in ("chore(release): 0.2", "chore(release): 0.2.0-rc1", "chore(release): v0.2.0",
                      "chore(release): 0.2.0; rm -rf /", "fix: 0.2.0", "chore(release): "):
            with self.subTest(title=title):
                gh = GithubEnv(self)
                res = run(self.released(), "verify", "--title", title, "--github", env=gh.env)
                self.assertEqual(res.returncode, 11, res.stderr)
                self.assertEqual(gh.output, {})
                self.assertRegex(gh.read("summary"), r"(?s)^### No release\n.*not .*version")

    def test_title_and_version_are_exclusive_and_one_is_required(self) -> None:
        root = self.released()
        self.assertEqual(run(root, "verify").returncode, 2)
        self.assertEqual(run(root, "verify", "--version", "0.2.0", "--title", "chore(release): 0.2.0").returncode, 2)

    def test_a_longer_version_is_not_a_match(self) -> None:
        res = self.verify(self.released(version="0.2.10"), "0.2.1")
        self.assertEqual(res.returncode, 11)
        self.assertEqual(res.stderr.count("\n"), 2)  # the plugin file and the changelog, both reported


if __name__ == "__main__":
    unittest.main()
