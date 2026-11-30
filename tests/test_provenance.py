"""Keeps PROVENANCE.json in step with the skill folders in plugins/ai/skills.

Every skill folder needs a manifest entry and every entry needs a folder. An entry records the
skill's origin (original, adapted or copied) and version; adapted and copied entries also name the
upstream repo, path, ref and licence. Adapted or copied reference files (under
plugins/ai/references) are recorded the same way in "references", and every upstream repo named
anywhere needs its licence notice in THIRD_PARTY_NOTICES.md. No network.
"""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "PROVENANCE.json"
NOTICES = ROOT / "THIRD_PARTY_NOTICES.md"
PLUGIN = ROOT / "plugins/ai"
SKILLS = PLUGIN / "skills"
REFERENCES = PLUGIN / "references"
ORIGINS = ("original", "adapted", "copied")
UPSTREAM_FIELDS = ("repo", "path", "ref", "licence")


def skill_folders() -> set[str]:
    return {p.name for p in SKILLS.iterdir() if (p / "SKILL.md").is_file()}


def reference_files() -> set[str]:
    """Paths under plugins/ai of every file in the references folder (empty when it is absent)."""
    if not REFERENCES.is_dir():
        return set()
    return {str(p.relative_to(PLUGIN)) for p in REFERENCES.rglob("*") if p.is_file()}


def upstreams(entry: dict) -> list[dict]:
    """The upstream of an entry as a list: one object, or a list of objects for a credit chain."""
    upstream = entry.get("upstream") or {}
    items = upstream if isinstance(upstream, list) else [upstream]
    return [i if isinstance(i, dict) else {} for i in items]  # a non-object reports as missing fields


def entry_problems(name: str, kind: str, entry: dict) -> list[str]:
    """Origin, version and upstream problems of one skill or reference entry."""
    found = []
    origin = entry.get("origin")
    if origin not in ORIGINS:
        found.append(f"{name!r}: origin {origin!r} is not one of {', '.join(ORIGINS)}")
    if not entry.get("version"):
        found.append(f"{name!r}: missing version")
    if origin in ("adapted", "copied"):
        chain = upstreams(entry)
        for number, upstream in enumerate(chain, 1):
            label = f"{name!r}" if len(chain) == 1 else f"{name!r} upstream #{number}"
            for field in UPSTREAM_FIELDS:
                if not upstream.get(field):
                    found.append(f"{label}: {origin} {kind} is missing upstream {field}")
    return found


def problems(manifest: dict, folders: set[str], files: set[str] | None = None) -> list[str]:
    """Everything wrong with the manifest against the skill folders (and, when given, the
    reference files); empty when they agree."""
    entries = manifest.get("skills", {})
    found = []
    for name in sorted(folders - entries.keys()):
        found.append(f"skill folder {name!r} has no manifest entry")
    for name in sorted(entries.keys() - folders):
        found.append(f"manifest entry {name!r} has no skill folder")
    for name, entry in sorted(entries.items()):
        found.extend(entry_problems(name, "skill", entry))
    if files is not None:
        references = manifest.get("references", {})
        for path in sorted(files - references.keys()):
            found.append(f"reference file {path!r} has no manifest entry")
        for path in sorted(references.keys() - files):
            found.append(f"reference entry {path!r} has no file")
        for path, entry in sorted(references.items()):
            found.extend(entry_problems(path, "reference", entry))
    return found


def notice_sections(notices_text: str) -> list[str]:
    """The `## ` sections of the notices file, ignoring anything inside code fences."""
    sections: list[list[str]] = []
    fenced = False
    for line in notices_text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced and line.startswith("## "):
            sections.append([line])
        elif not fenced and sections:
            sections[-1].append(line)
    return ["\n".join(lines) for lines in sections]


def names_repo(section: str, repo: str) -> bool:
    """The section holds the repo URL as a whole, not as the start of a longer URL."""
    return bool(re.search(re.escape(repo) + r"(?![\w-]|\.\w)", section))


def notice_problems(manifest: dict, notices_text: str) -> list[str]:
    """One problem per upstream repo named in the manifest without a licence notice section:
    a `## ` section that holds the repo URL and a `Copyright (c)` line."""
    entries = list(manifest.get("skills", {}).values()) + list(manifest.get("references", {}).values())
    repos = {u.get("repo") for e in entries for u in upstreams(e) if u.get("repo")}
    sections = notice_sections(notices_text)
    found = []
    for repo in sorted(repos):
        if not any(names_repo(s, repo) and re.search(r"^Copyright \(c\)", s, re.M) for s in sections):
            found.append(f"upstream {repo!r} has no licence notice section in THIRD_PARTY_NOTICES.md")
    return found


class RepoManifestTest(unittest.TestCase):
    def test_manifest_matches_skill_folders(self) -> None:
        manifest = json.loads(MANIFEST.read_text())
        self.assertEqual(problems(manifest, skill_folders(), reference_files()), [])

    def test_manifest_and_notices_agree(self) -> None:
        manifest = json.loads(MANIFEST.read_text())
        self.assertEqual(notice_problems(manifest, NOTICES.read_text()), [])


def original(version: str = "1.0.0") -> dict:
    return {"origin": "original", "version": version}


class ProblemsTest(unittest.TestCase):
    def test_folder_without_entry_is_a_problem(self) -> None:
        self.assertEqual(
            problems({"skills": {"a": original()}}, {"a", "b"}),
            ["skill folder 'b' has no manifest entry"],
        )

    def test_entry_without_folder_is_a_problem(self) -> None:
        self.assertEqual(
            problems({"skills": {"a": original(), "gone": original()}}, {"a"}),
            ["manifest entry 'gone' has no skill folder"],
        )

    def test_unknown_origin_is_a_problem(self) -> None:
        self.assertEqual(
            problems({"skills": {"a": {"origin": "borrowed", "version": "1.0.0"}}}, {"a"}),
            ["'a': origin 'borrowed' is not one of original, adapted, copied"],
        )

    def test_missing_version_is_a_problem(self) -> None:
        self.assertEqual(
            problems({"skills": {"a": {"origin": "original"}}}, {"a"}),
            ["'a': missing version"],
        )

    def test_adopted_entry_with_full_upstream_is_fine(self) -> None:
        upstream = {"repo": "https://github.com/o/r", "path": "skills/x", "ref": "v1.2.0", "licence": "MIT"}
        for origin in ("adapted", "copied"):
            entry = {"origin": origin, "version": "1.0.0", "upstream": upstream}
            self.assertEqual(problems({"skills": {"a": entry}}, {"a"}), [])

    def test_adopted_entry_missing_an_upstream_field_is_a_problem(self) -> None:
        full = {"repo": "https://github.com/o/r", "path": "skills/x", "ref": "v1.2.0", "licence": "MIT"}
        for origin in ("adapted", "copied"):
            for field in ("repo", "path", "ref", "licence"):
                with self.subTest(origin=origin, field=field):
                    upstream = {k: v for k, v in full.items() if k != field}
                    entry = {"origin": origin, "version": "1.0.0", "upstream": upstream}
                    self.assertEqual(
                        problems({"skills": {"a": entry}}, {"a"}),
                        [f"'a': {origin} skill is missing upstream {field}"],
                    )

    def test_adopted_entry_without_upstream_lists_every_field(self) -> None:
        self.assertEqual(
            problems({"skills": {"a": {"origin": "copied", "version": "1.0.0"}}}, {"a"}),
            [f"'a': copied skill is missing upstream {f}" for f in ("repo", "path", "ref", "licence")],
        )


REPO = "https://github.com/o/r"
FULL = {"repo": REPO, "path": "references/x.md", "ref": "v1.2.0", "licence": "MIT"}
OTHER = {"repo": "https://github.com/o/s", "path": "a.md", "ref": "abc123", "licence": "MIT"}


def reference(origin: str = "adapted", upstream: object = FULL) -> dict:
    return {"origin": origin, "version": "1.0.0", "upstream": upstream}


def with_references(references: dict) -> dict:
    return {"skills": {}, "references": references}


class ReferenceProblemsTest(unittest.TestCase):
    def test_adopted_reference_with_full_upstream_is_fine(self) -> None:
        for origin in ("adapted", "copied"):
            with self.subTest(origin=origin):
                manifest = with_references({"references/x.md": reference(origin)})
                self.assertEqual(problems(manifest, set(), {"references/x.md"}), [])

    def test_reference_with_a_list_of_upstreams_is_fine(self) -> None:
        manifest = with_references({"references/x.md": reference(upstream=[FULL, OTHER])})
        self.assertEqual(problems(manifest, set(), {"references/x.md"}), [])

    def test_original_reference_needs_only_origin_and_version(self) -> None:
        manifest = with_references({"references/x.md": original()})
        self.assertEqual(problems(manifest, set(), {"references/x.md"}), [])

    def test_reference_missing_an_upstream_field_is_a_problem(self) -> None:
        for origin in ("adapted", "copied"):
            for field in UPSTREAM_FIELDS:
                with self.subTest(origin=origin, field=field):
                    upstream = {k: v for k, v in FULL.items() if k != field}
                    manifest = with_references({"references/x.md": reference(origin, upstream)})
                    self.assertEqual(
                        problems(manifest, set(), {"references/x.md"}),
                        [f"'references/x.md': {origin} reference is missing upstream {field}"],
                    )

    def test_list_entry_missing_a_field_names_the_entry(self) -> None:
        broken = {k: v for k, v in OTHER.items() if k != "ref"}
        manifest = with_references({"references/x.md": reference(upstream=[FULL, broken])})
        self.assertEqual(
            problems(manifest, set(), {"references/x.md"}),
            ["'references/x.md' upstream #2: adapted reference is missing upstream ref"],
        )

    def test_string_upstream_is_reported_not_a_crash(self) -> None:
        for bad in ("https://github.com/o/r", [FULL, "https://github.com/o/r"]):
            manifest = with_references({"references/x.md": reference(upstream=bad)})
            found = problems(manifest, set(), {"references/x.md"})
            self.assertTrue(found and all("missing upstream" in f for f in found), found)

    def test_reference_with_unknown_origin_or_no_version_is_a_problem(self) -> None:
        manifest = with_references({"references/x.md": {"origin": "borrowed"}})
        self.assertEqual(
            problems(manifest, set(), {"references/x.md"}),
            [
                "'references/x.md': origin 'borrowed' is not one of original, adapted, copied",
                "'references/x.md': missing version",
            ],
        )

    def test_entry_without_a_file_is_a_problem(self) -> None:
        manifest = with_references({"references/x.md": original()})
        self.assertEqual(problems(manifest, set(), set()), ["reference entry 'references/x.md' has no file"])

    def test_file_without_an_entry_is_a_problem(self) -> None:
        self.assertEqual(
            problems({"skills": {}}, set(), {"references/x.md"}),
            ["reference file 'references/x.md' has no manifest entry"],
        )

    def test_two_argument_call_ignores_references(self) -> None:
        self.assertEqual(problems(with_references({"references/x.md": {}}), set()), [])


def notice(repo: str = REPO, copyright_line: str = "Copyright (c) 2026 Someone") -> str:
    return f"## Thing\n\nFrom {repo}, path x. Licence: MIT.\n\n{copyright_line}\n\npermission text\n"


class NoticeProblemsTest(unittest.TestCase):
    manifest = {"skills": {"a": {"origin": "adapted", "version": "1.0.0", "upstream": FULL}}}
    missing = f"upstream {REPO!r} has no licence notice section in THIRD_PARTY_NOTICES.md"

    def test_repo_with_a_notice_section_is_fine(self) -> None:
        self.assertEqual(notice_problems(self.manifest, "# Notices\n\n" + notice()), [])

    def test_no_upstream_needs_no_notice(self) -> None:
        self.assertEqual(notice_problems({"skills": {"a": original()}}, "# Notices\n"), [])

    def test_repo_absent_is_a_problem(self) -> None:
        text = "# Notices\n\n" + notice("https://github.com/o/other")
        self.assertEqual(notice_problems(self.manifest, text), [self.missing])

    def test_repo_only_in_the_fenced_template_is_a_problem(self) -> None:
        text = "# Notices\n\n```markdown\n" + notice() + "```\n"
        self.assertEqual(notice_problems(self.manifest, text), [self.missing])

    def test_longer_neighbouring_url_does_not_count(self) -> None:
        for longer in (REPO + "2", REPO + "-x", REPO + ".git"):
            text = "# Notices\n\n" + notice(longer)
            self.assertEqual(notice_problems(self.manifest, text), [self.missing], longer)

    def test_url_followed_by_punctuation_counts(self) -> None:
        text = "# Notices\n\n" + notice(REPO + ")")
        self.assertEqual(notice_problems(self.manifest, text), [])

    def test_section_without_a_copyright_line_is_a_problem(self) -> None:
        text = "# Notices\n\n" + notice(copyright_line="no holder here")
        self.assertEqual(notice_problems(self.manifest, text), [self.missing])

    def test_only_the_missing_repo_is_reported(self) -> None:
        manifest = {**self.manifest, "references": {"references/x.md": reference(upstream=OTHER)}}
        text = "# Notices\n\n" + notice(OTHER["repo"])
        self.assertEqual(notice_problems(manifest, text), [self.missing])

    def test_reference_upstream_list_needs_every_notice(self) -> None:
        manifest = with_references({"references/x.md": reference(upstream=[FULL, OTHER])})
        self.assertEqual(
            notice_problems(manifest, "# Notices\n\n" + notice()),
            [f"upstream {OTHER['repo']!r} has no licence notice section in THIRD_PARTY_NOTICES.md"],
        )


if __name__ == "__main__":
    unittest.main()
