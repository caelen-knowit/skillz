"""Static checks on the release process files under .github/release/, the release workflow, the
changelog format and the two docs that describe the process. No network, no YAML library."""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RELEASE = ROOT / ".github/release"
DRAFT = RELEASE / "release-workflow.yml.draft"
LIVE = ROOT / ".github/workflows/release.yml"


def _clean(text: str) -> list[str]:
    """Lines without comments and blank lines (a `#` starts a comment at line start or after a space)."""
    out = []
    for line in text.splitlines():
        line = re.sub(r"(^|\s)#.*$", "", line).rstrip()
        if line.strip():
            out.append(line)
    return out


class ChangelogTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = (ROOT / "CHANGELOG.md").read_text()

    def test_format(self) -> None:
        self.assertIn("keepachangelog.com/en/1.1.0", self.text)
        self.assertNotIn("Unreleased", self.text)
        self.assertRegex(self.text, r"(?m)^## \[0\.1\.0\] - 2026-11-30$")
        self.assertRegex(self.text, r"(?m)^### Added$")
        self.assertNotRegex(self.text, r"(?m)^### Features$")
        self.assertRegex(
            self.text,
            r"(?m)^\[0\.1\.0\]: https://github\.com/caelen-knowit/skillz/releases/tag/v0\.1\.0$",
        )


class VersionFilesTest(unittest.TestCase):
    def test_lists_plugin_json_and_it_has_a_version(self) -> None:
        entries = json.loads((RELEASE / "version-files.json").read_text())
        self.assertIn({"path": "plugins/ai/.claude-plugin/plugin.json", "field": "version"}, entries)
        for e in entries:
            data = json.loads((ROOT / e["path"]).read_text())
            for seg in e["field"].split("."):
                data = data[int(seg)] if isinstance(data, list) else data[seg]
            self.assertRegex(data, r"^\d+\.\d+\.\d+$")

    def test_marketplace_json_has_no_version(self) -> None:
        market = (ROOT / ".claude-plugin/marketplace.json").read_text()
        self.assertNotIn('"version"', market)


class ReleaseWorkflowTest(unittest.TestCase):
    def setUp(self) -> None:
        self.path = LIVE if LIVE.exists() else DRAFT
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
        self.assertIn("github.event_name == 'workflow_dispatch'", self.prepare)

    def test_no_step_writes_to_main(self) -> None:
        pushes = re.findall(r"(?m)^.*\bgit push\b.*$", self.text)
        self.assertEqual(len(pushes), 1)
        self.assertIn("chore/release-", pushes[0])
        self.assertNotRegex(pushes[0], r"\bmain\b")
        self.assertNotIn("git push", self.release)
        self.assertIn("if: github.ref_name != 'main'", self.prepare)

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
        self.assertIn("[bot]", self.prepare)

    def test_release_creates_tag_and_release_on_the_merge_commit(self) -> None:
        self.assertIn("ref: ${{ github.event.pull_request.merge_commit_sha }}", self.release)
        self.assertRegex(
            self.release,
            r'gh release create "v\$V" --target "\$SHA" --title "v\$V" --notes-file "\$RUNNER_TEMP/notes\.md"')
        self.assertIn("GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}", self.release)
        self.assertIn("release.py notes", self.release)

    def test_full_check_runs_before_push_and_before_tag(self) -> None:
        p = self.prepare
        order = [p.index("release.py plan"), p.index("release.py prepare"), p.index("unittest discover"),
                 p.index("create-github-app-token"), p.index("git push"), p.index("gh pr create")]
        self.assertEqual(order, sorted(order))
        r = self.release
        order = [r.index("release.py verify"), r.index("unittest discover"), r.index("gh release create")]
        self.assertEqual(order, sorted(order))

    def test_stops_write_reason_to_step_summary(self) -> None:
        self.assertGreaterEqual(self.prepare.count("$GITHUB_STEP_SUMMARY"), 3)
        self.assertGreaterEqual(self.release.count("$GITHUB_STEP_SUMMARY"), 2)

    def test_every_action_is_pinned_to_a_sha_with_a_version_comment(self) -> None:
        uses = re.findall(r"(?m)^\s*(?:-\s+)?uses:.*$", self.raw)
        self.assertGreaterEqual(len(uses), 3)
        for line in uses:
            self.assertRegex(line, r"uses: [\w./-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+$")

    def test_untrusted_text_goes_through_env_not_into_scripts(self) -> None:
        for run in re.findall(r"(?ms)^\s+run: \|\n(.*?)(?=^\s+\w[\w-]*:|\Z)", self.text):
            self.assertNotIn("github.event.pull_request.title", run)
            self.assertNotIn("inputs.bump", run)

    def test_templates_hold_the_install_commands(self) -> None:
        notes = (RELEASE / "release-notes.md.j2").read_text()
        for cmd in ("/plugin marketplace add caelen-knowit/skillz", "/plugin install ai@skillz",
                    "/plugin marketplace update skillz", "{{ entry }}", "{{ version }}", "{{ repo }}"):
            self.assertIn(cmd, notes)
        entry = (RELEASE / "changelog-entry.md.j2").read_text()
        for ph in ("entry.version", "{{ date }}", "tree"):
            self.assertIn(ph, entry)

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
            if path.is_file() and path.name != "release-workflow.yml.draft":
                self.assertIn(f"(../.github/release/{path.name})", section)
        for name in ("release.py", "version-files.json", "changelog-entry.md.j2", "release-notes.md.j2",
                     "requirements.txt"):
            self.assertTrue((RELEASE / name).is_file())
        self.assertIn("release-workflow.yml.draft", section)
        for word in ("bump", "auto", "squash", "RELEASE_APP_ID", "RELEASE_APP_PRIVATE_KEY"):
            self.assertIn(word, section)

    def test_contributing_has_no_unreleased_note(self) -> None:
        text = (ROOT / "docs/contributing.md").read_text()
        self.assertNotIn("Unreleased", text)
        self.assertIn("Don't bump `version` in a feature or fix PR", text)

    def test_agents_release_section_names_the_workflow_and_version_files(self) -> None:
        text = (ROOT / "AGENTS.md").read_text()
        section = self.section(text, "Release")
        self.assertIn(".github/release/version-files.json", section)
        self.assertIn("release.yml", section)
        self.assertIn("chore(release)", section)
        self.assertNotIn("Unreleased", text)


if __name__ == "__main__":
    unittest.main()
