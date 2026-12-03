"""Static checks on the release process files under .github/release/, the release workflow, the
changelog format and the two docs that describe the process. No network, no YAML library."""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RELEASE = ROOT / ".github/release"
WORKFLOW = ROOT / ".github/workflows/release.yml"
CHECK_WORKFLOW = ROOT / ".github/workflows/check.yml"
INSTALL = "--require-hashes -r .github/release/requirements.txt"


def _clean(text: str) -> list[str]:
    """Lines without comments and blank lines (a `#` starts a comment at line start or after a space)."""
    out = []
    for line in text.splitlines():
        line = re.sub(r"(^|\s)#.*$", "", line).rstrip()
        if line.strip():
            out.append(line)
    return out


class ChangelogTest(unittest.TestCase):
    """CHANGELOG.md is in commitizen's own format, so `cz bump --changelog` inserts above the top entry."""

    def setUp(self) -> None:
        self.text = (ROOT / "CHANGELOG.md").read_text()

    def test_format(self) -> None:
        self.assertNotIn("keepachangelog", self.text)
        self.assertNotIn("Unreleased", self.text)
        self.assertRegex(self.text, r"(?m)^## v0\.1\.0 \(2026-11-30\)$")
        self.assertRegex(self.text, r"(?m)^### Added$")
        self.assertNotRegex(self.text, r"(?m)^\[0\.1\.0\]: ")
        self.assertTrue(self.text.startswith("## v0.1.0 (2026-11-30)\n"))


class CzConfigTest(unittest.TestCase):
    def setUp(self) -> None:
        self.cz = json.loads((ROOT / "cz.json").read_text())["commitizen"]

    def test_plugin_json_is_a_version_file_and_has_a_version(self) -> None:
        self.assertIn('plugins/ai/.claude-plugin/plugin.json:"version"', self.cz["version_files"])
        for entry in self.cz["version_files"]:
            path, _, pattern = entry.partition(":")
            self.assertRegex((ROOT / path).read_text(), r'%s: "\d+\.\d+\.\d+"' % pattern)

    def test_builtin_rules_and_changelog_with_v_tags_below_1_0(self) -> None:
        self.assertEqual(self.cz["name"], "cz_conventional_commits")
        self.assertEqual(self.cz["tag_format"], "v$version")
        self.assertTrue(self.cz["major_version_zero"])
        self.assertEqual(self.cz["changelog_file"], "CHANGELOG.md")
        self.assertEqual(self.cz["change_type_map"]["feat"], "Added")

    def test_nothing_custom_is_left(self) -> None:
        for name in ("repo_cz.py", "manifests.py", "changelog.py", "version-files.json", "cz.toml",
                     "changelog-entry.md.j2", "release-notes.md.j2"):
            self.assertFalse((RELEASE / name).exists(), name)

    def test_marketplace_json_has_no_version(self) -> None:
        market = (ROOT / ".claude-plugin/marketplace.json").read_text()
        self.assertNotIn('"version"', market)


class ReleaseWorkflowTest(unittest.TestCase):
    def setUp(self) -> None:
        self.path = WORKFLOW
        self.raw = self.path.read_text()
        self.text = "\n".join(_clean(self.raw))
        self.prepare = self.job("prepare")
        self.release = self.job("release")

    def job(self, name: str) -> str:
        m = re.search(r"(?ms)^  %s:\n(.*?)(?=^  \w[\w-]*:\n|\Z)" % name, self.text)
        self.assertIsNotNone(m, f"job {name} not found in {self.path}")
        return m.group(1)

    def test_script_exists(self) -> None:
        self.assertTrue((RELEASE / "release.py").is_file())

    def test_dispatch_has_bump_choice_with_auto_default(self) -> None:
        m = re.search(r"(?ms)^    inputs:\n      bump:\n(.*?)(?=^  \w|\Z)", self.text.split("workflow_dispatch:", 1)[1])
        self.assertIsNotNone(m)
        block = m.group(1)
        self.assertIn("type: choice", block)
        self.assertEqual(re.findall(r"(?m)^\s+- (\w+)$", block), ["auto", "patch", "minor", "major"])
        self.assertRegex(block, r"(?m)^\s+default: auto$")

    def test_no_schedule_trigger(self) -> None:
        self.assertNotRegex(self.text, r"(?m)^\s*schedule\s*:")
        self.assertNotIn("cron", self.text)

    def test_pull_request_trigger_is_closed_on_main_only(self) -> None:
        self.assertRegex(self.text, r"(?ms)^  pull_request:\n    types: \[closed\]\n    branches: \[main\]")

    def test_release_job_only_runs_for_a_merged_release_pr(self) -> None:
        cond = re.search(r"(?ms)^    if: (.*?)(?=^    \w)", self.release).group(1)
        for part in ("github.event_name == 'pull_request'", "github.event.pull_request.merged == true",
                     "github.event.pull_request.base.ref == 'main'",
                     "startsWith(github.event.pull_request.head.ref, 'chore/release-')",
                     "startsWith(github.event.pull_request.title, 'chore(release): ')",
                     "github.event.pull_request.user.type == 'Bot'"):
            self.assertIn(part, cond)
        cond = re.search(r"(?m)^    if: (.*)$", self.prepare).group(1)
        self.assertEqual(cond, "github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main'")

    def test_no_step_writes_to_main(self) -> None:
        pushes = re.findall(r"(?m)^.*\bgit push\b.*$", self.text)
        self.assertEqual(len(pushes), 1)
        self.assertIn("chore/release-", pushes[0])
        self.assertNotRegex(pushes[0], r"\bmain\b")
        self.assertNotIn("git push", self.release)
        self.assertNotRegex(self.prepare, r"(?m)^\s+run: .*\bgit (push|commit)\b.*\bmain\b")

    def test_permissions_are_minimal(self) -> None:
        self.assertRegex(self.text, r"(?m)^permissions: \{\}$")
        self.assertRegex(self.prepare, r"(?m)^    permissions:\n      contents: read$")
        self.assertRegex(self.release, r"(?m)^    permissions:\n      contents: write$")

    def test_concurrency_is_per_job_never_workflow_level(self) -> None:
        self.assertNotRegex(self.text, r"(?m)^concurrency:")
        for job in (self.prepare, self.release):
            self.assertRegex(job, r"(?m)^    concurrency: release$")

    def test_pr_is_created_with_the_app_token_from_the_release_branch(self) -> None:
        self.assertIn("actions/create-github-app-token@", self.prepare)
        self.assertIn("app-id: ${{ vars.RELEASE_APP_ID }}", self.prepare)
        self.assertIn("private-key: ${{ secrets.RELEASE_APP_PRIVATE_KEY }}", self.prepare)
        step = self.prepare[self.prepare.index("gh pr create") - 1500:]
        self.assertIn("GH_TOKEN: ${{ steps.app-token.outputs.token }}", step)
        self.assertNotIn("GITHUB_TOKEN", self.prepare)
        self.assertRegex(self.prepare, r'gh pr create .*--title "chore\(release\): \$VERSION"')
        self.assertIn("--head \"chore/release-$VERSION\"", self.prepare)
        self.assertIn('--body-file "$RUNNER_TEMP/pr-body.md"', self.prepare)
        self.assertIn("[bot]", self.prepare)

    def test_release_creates_tag_and_release_on_the_merge_commit(self) -> None:
        self.assertIn("ref: ${{ github.event.pull_request.merge_commit_sha }}", self.release)
        self.assertRegex(self.release, r'gh release create "v\$V" --target "\$SHA" --title "v\$V"')
        self.assertIn("GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}", self.release)

    def test_full_check_runs_before_push_and_before_tag(self) -> None:
        p = self.prepare
        order = [p.index("release.py plan"), p.index("release.py prepare"), p.index("unittest discover"),
                 p.index("create-github-app-token"), p.index("git push"), p.index("gh pr create")]
        self.assertEqual(order, sorted(order))
        r = self.release
        order = [r.index("release.py verify"), r.index("unittest discover"), r.index("gh release create")]
        self.assertEqual(order, sorted(order))

    def test_plan_and_verify_run_with_github_so_stops_reach_the_step_summary(self) -> None:
        self.assertRegex(self.prepare, r'(?m)^\s+run: python3 \.github/release/release\.py plan --bump "\$BUMP" --github$')
        self.assertRegex(self.release, r'(?m)^\s+run: python3 \.github/release/release\.py verify --title "\$TITLE" --github$')

    def test_later_steps_run_only_when_plan_or_verify_gave_a_version(self) -> None:
        for job, step in ((self.prepare, "plan"), (self.release, "verify")):
            later = job.split(f"id: {step}\n", 1)[1]
            steps = re.split(r"(?m)^      - ", later)[1:]
            self.assertGreaterEqual(len(steps), 2)
            for text in steps:
                self.assertIn(f"if: steps.{step}.outputs.version\n", text)

    def test_every_action_is_pinned_to_a_sha_with_a_version_comment(self) -> None:
        uses = re.findall(r"(?m)^\s*(?:-\s+)?uses:.*$", self.raw)
        self.assertGreaterEqual(len(uses), 3)
        for line in uses:
            self.assertRegex(line, r"uses: [\w./-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+$")

    def test_untrusted_text_goes_through_env_not_into_scripts(self) -> None:
        runs = []
        for run in re.findall(r"(?ms)^\s+run: (.*?)(?=^\s+\w[\w-]*:|\Z)", self.text):
            runs.append(run)
            self.assertNotIn("${{", run)
        self.assertGreaterEqual(len(runs), 8)
        for var in ("BUMP: ${{ inputs.bump }}", "TITLE: ${{ github.event.pull_request.title }}",
                    "VERSION: ${{ steps.plan.outputs.version }}"):
            self.assertIn(var, self.text)

    def test_dependencies_are_installed_with_hashes_before_any_python_runs(self) -> None:
        check = "\n".join(_clean(CHECK_WORKFLOW.read_text()))
        for name, job, first in (("prepare", self.prepare, "release.py plan"),
                                 ("release", self.release, "release.py verify"),
                                 ("check.yml", check, "unittest discover")):
            self.assertIn(INSTALL, job, f"{name}: no hashed install")
            self.assertLess(job.index(INSTALL), job.index(first), f"{name}: install comes too late")

    def test_release_notes_are_generated_by_github(self) -> None:
        self.assertRegex(self.release, r'gh release create "v\$V" .*--generate-notes')
        self.assertNotIn("release.py notes", self.text)
        self.assertNotIn("--notes-file", self.text)

    def test_dependencies_are_pinned_with_hashes(self) -> None:
        reqs = (RELEASE / "requirements.in").read_text().split()
        self.assertEqual(reqs, ["commitizen==4.20.1"])
        lock = (RELEASE / "requirements.txt").read_text()
        self.assertIn("commitizen==4.20.1", lock)
        self.assertIn("jinja2==", lock)
        for block in re.split(r"(?m)^(?=[\w.-]+==)", lock)[1:]:
            self.assertRegex(block, r"--hash=sha256:[0-9a-f]{64}", f"no hash for {block.splitlines()[0]}")


class DocsTest(unittest.TestCase):
    def section(self, text: str, heading: str) -> str:
        m = re.search(r"(?ms)^## %s\n(.*?)(?=^## |\Z)" % re.escape(heading), text)
        self.assertIsNotNone(m, f"no '## {heading}' section")
        return m.group(1)

    def test_contributing_has_releases_section_linking_every_release_file(self) -> None:
        text = (ROOT / "docs/contributing.md").read_text()
        section = self.section(text, "Releases")
        for path in sorted(RELEASE.iterdir()):
            if path.is_file():
                self.assertIn(f"(../.github/release/{path.name})", section)
        self.assertTrue((RELEASE / "release.py").is_file())
        self.assertTrue((RELEASE / "requirements.txt").is_file())
        for word in ("cz.json", "release.yml", "generate-notes", "squash"):
            self.assertIn(word, section)
        for word in ("bump", "auto", "RELEASE_APP_ID", "RELEASE_APP_PRIVATE_KEY"):
            self.assertIn(word, section)

    def test_contributing_has_no_unreleased_note(self) -> None:
        text = (ROOT / "docs/contributing.md").read_text()
        self.assertNotIn("Unreleased", text)
        self.assertIn("Don't bump `version` in a feature or fix PR", text)

    def test_agents_release_section_names_the_workflow_and_version_files(self) -> None:
        text = (ROOT / "AGENTS.md").read_text()
        section = self.section(text, "Release")
        self.assertIn("cz.json", section)
        self.assertIn("release.yml", section)
        self.assertIn("chore(release)", section)
        self.assertNotIn("Unreleased", text)


if __name__ == "__main__":
    unittest.main()
