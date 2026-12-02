"""Tests for the release script (.github/release/: release.py and the modules it imports) against
real throwaway git repos. Seams: the CLI (plan, prepare, verify, notes) as a subprocess, which runs
commitizen for real, plus the small modules (manifests, changelog) called directly. No network:
`origin` is absent or a local bare repository.

commitizen and Jinja2 come from .github/release/requirements.txt. Without them the tests that need
them are skipped locally and fail when the environment variable CI is set."""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

from support import make_tmp

SCRIPT = Path(__file__).resolve().parents[1] / ".github/release/release.py"
REPO = SCRIPT.parents[2]
sys.path.insert(0, str(SCRIPT.parent))
spec = importlib.util.spec_from_file_location("release", SCRIPT)
release = importlib.util.module_from_spec(spec)
if SCRIPT.exists():
    spec.loader.exec_module(release)
import changelog  # noqa: E402  (after the path is set)
import manifests  # noqa: E402
from errors import Stop  # noqa: E402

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


def copy_release_files(root: Path) -> Path:
    dest = root / ".github/release"
    dest.mkdir(parents=True, exist_ok=True)
    for name in RELEASE_FILES:
        shutil.copy(REPO / ".github/release" / name, dest / name)
    return dest


def new_repo(case: unittest.TestCase, tag: str | None = "v0.1.0") -> Path:
    root = make_tmp(case)
    git(root, "init", "-q", "-b", "main")
    copy_release_files(root)  # untracked: the script runs commitizen with the files in the checkout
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


REPO_URL = "https://github.com/o/r"
RELEASE_FILES = ("cz.toml", "repo_cz.py", "changelog-entry.md.j2", "release-notes.md.j2")

CHANGELOG = """# Changelog

Preamble.

## [0.1.0] - 2026-01-01

First.

### Added

- Thing.

[0.1.0]: https://github.com/o/r/releases/tag/v0.1.0
"""


def with_release_files(root: Path, files: list[dict] | None = None, changelog: str | None = None) -> None:
    """Copy the real templates into the repo and write version files, as the workflow checkout has them."""
    dest = copy_release_files(root)
    files = files if files is not None else [{"path": "plugin.json", "field": "version"}]
    (dest / "version-files.json").write_text(json.dumps(files))
    if not (root / "plugin.json").exists():
        (root / "plugin.json").write_text(manifests.dump({"name": "x", "version": "0.1.0", "keywords": ["a"]}))
    (root / "CHANGELOG.md").write_text(changelog if changelog is not None else CHANGELOG)


def prepare(root: Path, version: str = "0.2.0", previous: str = "v0.1.0", date: str = "2026-02-03"):
    return run(root, "prepare", "--version", version, "--previous", previous, "--date", date,
               "--repo-url", REPO_URL)


@needs_commitizen
class BumpFilesTest(unittest.TestCase):
    def test_bumps_the_listed_file_and_leaves_the_rest_alone(self) -> None:
        text = manifests.dump({"name": "x", "version": "0.1.0", "keywords": ["a"], "note": "é"})
        out = manifests.bump_text(text, "version", "0.1.0", "0.2.0")
        self.assertEqual(out, text.replace("0.1.0", "0.2.0"))

    def test_bumps_a_nested_field(self) -> None:
        text = manifests.dump({"metadata": {"version": "0.1.0"}, "version": "0.1.0"})
        out = manifests.bump_text(text, "metadata.version", "0.1.0", "0.2.0")
        self.assertEqual(json.loads(out), {"metadata": {"version": "0.2.0"}, "version": "0.1.0"})

    def test_bumps_a_list_index_field(self) -> None:
        text = manifests.dump({"plugins": [{"version": "0.1.0"}, {"version": "0.1.0"}]})
        out = manifests.bump_text(text, "plugins.1.version", "0.1.0", "0.2.0")
        self.assertEqual(json.loads(out), {"plugins": [{"version": "0.1.0"}, {"version": "0.2.0"}]})

    def test_aborts_when_the_field_is_missing(self) -> None:
        with self.assertRaises(Stop) as ctx:
            manifests.bump_text(manifests.dump({"name": "x"}), "version", "0.1.0", "0.2.0")
        self.assertIn("version", str(ctx.exception))

    def test_aborts_when_the_field_is_not_the_previous_version(self) -> None:
        with self.assertRaises(Stop) as ctx:
            manifests.bump_text(manifests.dump({"version": "0.0.9"}), "version", "0.1.0", "0.2.0")
        self.assertIn("0.0.9", str(ctx.exception))

    def test_refuses_a_file_in_another_style_instead_of_reformatting_it(self) -> None:
        for text in ('{"version": "0.1.0"}', '{\n    "version": "0.1.0"\n}\n', '{\n  "version": "0.1.0"\n}'):
            with self.subTest(text=text), self.assertRaises(Stop) as ctx:
                manifests.bump_text(text, "version", "0.1.0", "0.2.0")
            self.assertIn("format", str(ctx.exception))

    def test_a_file_in_another_style_is_left_untouched_by_prepare(self) -> None:
        root = new_repo(self)
        with_release_files(root)
        compact = '{"version": "0.1.0"}'
        (root / "plugin.json").write_text(compact)
        commit(root, "feat: x (#2)")
        res = prepare(root)
        self.assertEqual(res.returncode, 1)
        self.assertIn("plugin.json", res.stderr)
        self.assertEqual((root / "plugin.json").read_text(), compact)

    def test_aborts_without_writing_when_one_file_cannot_be_bumped(self) -> None:
        root = new_repo(self)
        with_release_files(root, [{"path": "a.json", "field": "version"}, {"path": "plugin.json", "field": "nope"}])
        (root / "a.json").write_text(manifests.dump({"version": "0.1.0"}))
        names = ("a.json", "plugin.json", "CHANGELOG.md")
        before = [(root / n).read_text() for n in names]
        commit(root, "feat: x (#2)")
        res = prepare(root)
        self.assertNotEqual(res.returncode, 0)
        self.assertEqual(before, [(root / n).read_text() for n in names])

    def test_added_manifest_is_bumped_without_code_change(self) -> None:
        root = new_repo(self)
        with_release_files(root, [{"path": "plugin.json", "field": "version"},
                                  {"path": "market/m.json", "field": "plugins.0.version"}])
        (root / "market").mkdir()
        (root / "market/m.json").write_text(manifests.dump({"plugins": [{"name": "ai", "version": "0.1.0"}]}))
        commit(root, "feat: x (#2)")
        res = prepare(root)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(json.loads((root / "plugin.json").read_text())["version"], "0.2.0")
        self.assertEqual(json.loads((root / "market/m.json").read_text())["plugins"][0]["version"], "0.2.0")


@needs_commitizen
class EntryTest(unittest.TestCase):
    def entry(self, *subjects: str, template: str | None = None) -> str:
        root = new_repo(self)
        with_release_files(root)
        if template is not None:
            (root / ".github/release/changelog-entry.md.j2").write_text(template)
        for s in subjects:
            commit(root, *s.split("||"))
        res = prepare(root)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        text = (root / "CHANGELOG.md").read_text()
        return text[text.index("## [0.2.0]"): text.index("## [0.1.0]")]

    def test_groups_added_fixed_changed_in_order(self) -> None:
        out = self.entry("refactor: tidy (#4)", "fix: bug (#3)", "feat: new (#2)", "perf: fast (#5)")
        self.assertEqual(re.findall(r"(?m)^### (.*)$", out), ["Added", "Fixed", "Changed"])
        self.assertLess(out.index("fast"), out.index("tidy"))

    def test_line_has_scope_and_pr_number(self) -> None:
        out = self.entry("feat(plan): new thing (#12)", "fix: no scope here (#13)")
        self.assertIn("- **plan:** new thing (#12)", out)
        self.assertIn("- no scope here (#13)", out)

    def test_breaking_is_first_in_changed_and_marked(self) -> None:
        out = self.entry("refactor: tidy (#4)", "feat(x)!: new shape (#5)",
                         "docs: big||BREAKING CHANGE: docs moved")
        self.assertIn("- **BREAKING** **x:** new shape (#5)", out)
        self.assertIn("- **BREAKING** big", out)
        self.assertLess(out.index("big"), out.index("tidy"))
        self.assertLess(out.index("new shape"), out.index("tidy"))

    def test_breaking_lines_are_ordered_by_type_then_oldest_first(self) -> None:
        out = self.entry("refactor!: r1 (#2)", "feat!: f1 (#3)", "fix!: x1 (#4)", "feat!: f2 (#5)")
        self.assertEqual(re.findall(r"(?m)^- \*\*BREAKING\*\* (.*)$", out), ["f1 (#3)", "f2 (#5)", "x1 (#4)", "r1 (#2)"])

    def test_a_breaking_chore_with_a_scope_is_in_the_entry(self) -> None:
        self.assertIn("- **BREAKING** **deps:** drop node 18 (#2)", self.entry("chore(deps)!: drop node 18 (#2)"))

    def test_only_the_subject_is_a_change_not_the_body(self) -> None:
        out = self.entry("fix: a (#2)||feat: this line is only in the body")
        self.assertNotIn("only in the body", out)
        self.assertNotIn("### Added", out)

    def test_chore_test_ci_docs_are_dropped(self) -> None:
        out = self.entry("feat: keep (#2)", "chore: a1 (#3)", "test: b1 (#4)", "ci: c1 (#5)", "docs: d1 (#6)",
                         "build: e1 (#7)")
        for dropped in ("a1", "b1", "c1", "d1", "e1"):
            self.assertNotIn(dropped, out)
        self.assertEqual(len(re.findall(r"(?m)^- ", out)), 1)

    def test_empty_groups_are_omitted(self) -> None:
        out = self.entry("fix: only (#2)")
        self.assertNotIn("### Added", out)
        self.assertNotIn("### Changed", out)
        self.assertIn("### Fixed", out)

    def test_uses_the_template_file(self) -> None:
        out = self.entry("fix: a (#2)", template="{% for e in tree %}## [{{ e.version | replace('v', '') }}] - {{ date }}\n\nCUSTOM\n{% endfor %}")
        self.assertIn("CUSTOM", out)

    def test_date_format(self) -> None:
        self.assertIn("## [0.2.0] - 2026-02-03", self.entry("fix: a (#2)"))

    def test_plan_writes_the_entry_to_a_file(self) -> None:
        root = new_repo(self)
        with_release_files(root)
        commit(root, "feat: new (#2)")
        out = make_tmp(self) / "entry.md"
        res = run(root, "plan", "--bump", "auto", "--entry-out", str(out), "--date", "2026-02-03")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("## [0.2.0] - 2026-02-03", out.read_text())
        self.assertIn("- new (#2)", out.read_text())


@needs_commitizen
class InsertTest(unittest.TestCase):
    def test_entry_goes_above_the_latest_and_link_above_the_links(self) -> None:
        root = new_repo(self)
        with_release_files(root)
        commit(root, "feat: new (#2)")
        self.assertEqual(prepare(root).returncode, 0)
        text = (root / "CHANGELOG.md").read_text()
        self.assertLess(text.index("Preamble."), text.index("## [0.2.0]"))
        self.assertLess(text.index("## [0.2.0]"), text.index("## [0.1.0]"))
        self.assertIn(f"\n[0.2.0]: {REPO_URL}/compare/v0.1.0...v0.2.0\n[0.1.0]: ", text)

    def test_second_release_extends_an_existing_link_block(self) -> None:
        root = new_repo(self)
        with_release_files(root)
        commit(root, "feat: new (#2)")
        self.assertEqual(prepare(root).returncode, 0)
        git(root, "add", "-A")
        commit(root, "chore(release): 0.2.0 (#9)")
        git(root, "tag", "v0.2.0")
        commit(root, "fix: more (#3)")
        res = prepare(root, "0.2.1", "v0.2.0")
        self.assertEqual(res.returncode, 0, res.stderr)
        links = [ln for ln in (root / "CHANGELOG.md").read_text().splitlines() if re.match(r"^\[[^\]]+\]: ", ln)]
        self.assertEqual([ln.split("]")[0] for ln in links], ["[0.2.1", "[0.2.0", "[0.1.0"])

    def test_prepare_on_the_real_changelog_keeps_it_valid(self) -> None:
        root = new_repo(self)
        with_release_files(root, changelog=(REPO / "CHANGELOG.md").read_text())
        commit(root, "feat: new (#2)")
        self.assertEqual(prepare(root).returncode, 0)
        text = (root / "CHANGELOG.md").read_text()
        self.assertEqual(len(re.findall(r"(?m)^## \[", text)), 2)
        self.assertEqual(len(re.findall(r"(?m)^\[\d+\.\d+\.\d+\]: ", text)), 2)
        self.assertIn("compare/v0.1.0...v0.2.0", text)
        self.assertNotIn("Unreleased", text)


RELEASED_TWO = CHANGELOG.replace("## [0.1.0]", "## [0.2.0] - 2026-02-03\n\nNew.\n\n## [0.1.0]")


class ChangelogTextTest(unittest.TestCase):
    def test_a_link_goes_above_the_other_links(self) -> None:
        out = changelog.add_link(CHANGELOG, "[0.2.0]: u")
        self.assertTrue(out.endswith("\n[0.2.0]: u\n[0.1.0]: https://github.com/o/r/releases/tag/v0.1.0\n"))
        self.assertEqual(out.count("\n[0.2.0]: u"), 1)

    def test_a_changelog_without_links_gets_the_first_one_at_the_end(self) -> None:
        self.assertEqual(changelog.add_link("# Changelog\n\n## [0.1.0] - d\n\nx\n", "[0.1.0]: u"),
                         "# Changelog\n\n## [0.1.0] - d\n\nx\n\n[0.1.0]: u\n")

    def test_entry_for_stops_before_the_next_entry_and_the_links(self) -> None:
        self.assertEqual(changelog.entry_for(RELEASED_TWO, "0.2.0"), "## [0.2.0] - 2026-02-03\n\nNew.\n")
        self.assertTrue(changelog.entry_for(RELEASED_TWO, "0.1.0").endswith("- Thing.\n"))
        with self.assertRaises(Stop):
            changelog.entry_for(RELEASED_TWO, "9.9.9")

    def test_has_entry_matches_the_whole_version(self) -> None:
        self.assertTrue(changelog.has_entry(RELEASED_TWO, "0.2.0"))
        self.assertFalse(changelog.has_entry(RELEASED_TWO, "0.2"))
        self.assertFalse(changelog.has_entry(RELEASED_TWO, "0.2.00"))


class DependenciesTest(unittest.TestCase):
    def test_commitizen_is_installed_in_ci(self) -> None:
        if HAVE_COMMITIZEN:
            return
        if os.environ.get("CI"):
            self.fail(f"commitizen is not installed: run the tests with `{INSTALL}`")
        self.skipTest(f"commitizen is not installed: run the tests with `{INSTALL}`")

    def test_plan_without_commitizen_says_how_to_install_it(self) -> None:
        root = new_repo(self)
        with_release_files(root)
        commit(root, "fix: a (#2)")
        # -S leaves out site-packages, so commitizen cannot be imported
        res = subprocess.run([sys.executable, "-S", str(SCRIPT), "plan", "--root", str(root)],
                             capture_output=True, text=True)
        self.assertEqual(res.returncode, 1)
        self.assertIn("pip install --require-hashes -r .github/release/requirements.txt", res.stderr)


@needs_commitizen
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


@needs_commitizen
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
        self.assertEqual(res.stdout, "")
        return res.stderr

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


RELEASED = CHANGELOG.replace("## [0.1.0] - 2026-01-01", "## [0.2.0] - 2026-02-03\n\nNew stuff.\n\n### Fixed\n\n- A fix (#3)\n\n## [0.1.0] - 2026-01-01")


def released_repo(case: unittest.TestCase, version_in_file: str = "0.2.0", changelog: str = RELEASED) -> Path:
    root = new_repo(case)
    with_release_files(root, changelog=changelog)
    (root / "plugin.json").write_text(json.dumps({"version": version_in_file}))
    return root


class VerifyTest(unittest.TestCase):
    def verify(self, root: Path, version: str = "0.2.0") -> subprocess.CompletedProcess:
        return run(root, "verify", "--version", version)

    def test_all_matching_passes(self) -> None:
        res = self.verify(released_repo(self))
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_mismatched_version_file_fails_with_reason(self) -> None:
        res = self.verify(released_repo(self, version_in_file="0.1.0"))
        self.assertEqual(res.returncode, 11)
        self.assertIn("plugin.json", res.stderr)
        self.assertIn("0.1.0", res.stderr)

    def test_missing_changelog_entry_fails(self) -> None:
        res = self.verify(released_repo(self, changelog=CHANGELOG))
        self.assertEqual(res.returncode, 11)
        self.assertIn("CHANGELOG.md", res.stderr)

    def test_existing_tag_fails(self) -> None:
        root = released_repo(self)
        git(root, "tag", "v0.2.0")
        res = self.verify(root)
        self.assertEqual(res.returncode, 11)
        self.assertIn("v0.2.0 already exists", res.stderr)


@needs_commitizen
class NotesTest(unittest.TestCase):
    def notes(self, root: Path) -> str:
        res = run(root, "notes", "--version", "0.2.0", "--repo", "o/r")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        return res.stdout

    def test_body_is_the_merged_entry_plus_commands_and_link(self) -> None:
        body = self.notes(released_repo(self))
        self.assertIn("## [0.2.0] - 2026-02-03", body)
        self.assertIn("- A fix (#3)", body)
        self.assertNotIn("0.1.0] - 2026", body)
        self.assertNotIn("[0.1.0]: https", body)
        for cmd in ("/plugin marketplace add caelen-knowit/skillz", "/plugin install ai@skillz",
                    "/plugin marketplace update skillz"):
            self.assertIn(cmd, body)
        self.assertIn("https://github.com/o/r/blob/v0.2.0/CHANGELOG.md", body)

    def test_edits_in_changelog_carry_over(self) -> None:
        body = self.notes(released_repo(self, changelog=RELEASED.replace("New stuff.", "Edited by a human.")))
        self.assertIn("Edited by a human.", body)

    def test_tokens_inside_the_entry_are_left_alone(self) -> None:
        body = self.notes(released_repo(self, changelog=RELEASED.replace("New stuff.", "Mentions {{repo}} and {{version}}.")))
        self.assertIn("Mentions {{repo}} and {{version}}.", body)
        self.assertIn("https://github.com/o/r/blob/v0.2.0/CHANGELOG.md", body)

    def test_entry_at_the_bottom_stops_before_the_links(self) -> None:
        changelog = CHANGELOG.replace("0.1.0", "0.2.0")
        body = self.notes(released_repo(self, changelog=changelog))
        self.assertNotIn("[0.2.0]: https", body)

    def test_missing_entry_is_an_error(self) -> None:
        res = run(released_repo(self, changelog=CHANGELOG), "notes", "--version", "0.2.0", "--repo", "o/r")
        self.assertEqual(res.returncode, 1)
        self.assertIn("0.2.0", res.stderr)


if __name__ == "__main__":
    unittest.main()
