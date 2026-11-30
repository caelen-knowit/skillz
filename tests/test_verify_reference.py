"""Checks the gstack issue taxonomy that VERIFY ships as a reference file (#66).

The file is a byte-for-byte copy of gstack's qa/references/issue-taxonomy.md at a pinned commit.
`reference_problems` reports a missing or edited copy, a missing or incomplete manifest entry, a
missing licence notice and a skill that no longer points at the file. It runs on the real repo and
on broken copies in temp directories. No network: the copy is checked by its git blob SHA.
"""

import hashlib
import json
import shutil
import unittest
from pathlib import Path

from support import make_tmp
from test_provenance import names_repo, notice_sections

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = "plugins/ai/references/issue-taxonomy.md"
MANIFEST_KEY = "references/issue-taxonomy.md"
SKILL = "plugins/ai/skills/test/SKILL.md"
POINTER = "${CLAUDE_PLUGIN_ROOT}/references/issue-taxonomy.md"
REPO = "https://github.com/garrytan/gstack"
UPSTREAM_PATH = "qa/references/issue-taxonomy.md"
REF_PREFIX = "284214f"
COPYRIGHT = "Copyright (c) 2026 Garry Tan"
BLOB_SHA = "a52b0990a70e150265947a9e422d37ca7aea881c"
FILES = (REFERENCE, "PROVENANCE.json", "THIRD_PARTY_NOTICES.md", SKILL)


def blob_sha(data: bytes) -> str:
    """The git blob SHA of the bytes, as `git hash-object` prints it."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def reference_problems(root: Path) -> list[str]:
    """What is wrong with the taxonomy reference under root; empty when it is all in place."""
    found = []
    file = root / REFERENCE
    if not file.is_file():
        found.append(f"{REFERENCE} is missing")
    elif blob_sha(file.read_bytes()) != BLOB_SHA:
        found.append(f"{REFERENCE} is not the pinned gstack file (blob {BLOB_SHA})")

    manifest_file = root / "PROVENANCE.json"
    manifest = json.loads(manifest_file.read_text()) if manifest_file.is_file() else {}
    entry = manifest.get("references", {}).get(MANIFEST_KEY)
    if not entry:
        found.append(f"PROVENANCE.json has no references entry {MANIFEST_KEY!r}")
    else:
        upstream = entry.get("upstream")
        upstream = upstream if isinstance(upstream, dict) else {}
        if entry.get("origin") != "copied":
            found.append(f"{MANIFEST_KEY!r}: origin is not copied")
        if upstream.get("repo") != REPO:
            found.append(f"{MANIFEST_KEY!r}: upstream repo is not {REPO}")
        if upstream.get("path") != UPSTREAM_PATH:
            found.append(f"{MANIFEST_KEY!r}: upstream path is not {UPSTREAM_PATH}")
        if not str(upstream.get("ref", "")).startswith(REF_PREFIX):
            found.append(f"{MANIFEST_KEY!r}: upstream ref does not start with {REF_PREFIX}")
        if upstream.get("licence") != "MIT":
            found.append(f"{MANIFEST_KEY!r}: upstream licence is not MIT")

    notices = root / "THIRD_PARTY_NOTICES.md"
    sections = notice_sections(notices.read_text()) if notices.is_file() else []
    mine = [s for s in sections if names_repo(s, REPO)]
    if not mine:
        found.append(f"THIRD_PARTY_NOTICES.md has no section for {REPO}")
    elif not any(COPYRIGHT in s.splitlines() for s in mine):
        found.append(f"the {REPO} notice lacks the line {COPYRIGHT!r}")

    skill = root / SKILL
    if not skill.is_file() or POINTER not in skill.read_text():
        found.append(f"{SKILL} does not point at {POINTER}")
    return found


class RealRepoTest(unittest.TestCase):
    def test_repo_has_no_problems(self) -> None:
        self.assertEqual(reference_problems(ROOT), [])

    def test_reference_is_the_pinned_gstack_file(self) -> None:
        data = (ROOT / REFERENCE).read_bytes()
        self.assertEqual(len(data), 3839)
        self.assertEqual(blob_sha(data), BLOB_SHA)

    def test_manifest_records_a_copied_gstack_entry(self) -> None:
        entry = json.loads((ROOT / "PROVENANCE.json").read_text())["references"][MANIFEST_KEY]
        self.assertEqual(entry["origin"], "copied")
        self.assertEqual(entry["upstream"]["repo"], REPO)
        self.assertEqual(entry["upstream"]["path"], UPSTREAM_PATH)
        self.assertEqual(entry["upstream"]["ref"], "284214fd896f493471b1bb5e98bcdc899a87bcdb")
        self.assertEqual(entry["upstream"]["licence"], "MIT")

    def test_notice_section_has_the_gstack_copyright_line(self) -> None:
        sections = [s for s in notice_sections((ROOT / "THIRD_PARTY_NOTICES.md").read_text())
                    if names_repo(s, REPO)]
        self.assertEqual(len(sections), 1)
        self.assertIn(COPYRIGHT, sections[0].splitlines())
        self.assertIn("Permission is hereby granted", sections[0])


class ReferenceProblemsTest(unittest.TestCase):
    def setUp(self) -> None:
        """A copy of the four files the check reads, in a temp directory."""
        self.root = make_tmp(self)
        for name in FILES:
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, target)

    def edit(self, name: str, old: str, new: str) -> None:
        path = self.root / name
        text = path.read_text()
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1))

    def edit_manifest(self, change) -> None:
        path = self.root / "PROVENANCE.json"
        manifest = json.loads(path.read_text())
        change(manifest)
        path.write_text(json.dumps(manifest))

    def test_complete_tree_has_no_problems(self) -> None:
        self.assertEqual(reference_problems(self.root), [])

    def test_missing_file_is_a_problem(self) -> None:
        (self.root / REFERENCE).unlink()
        self.assertEqual(reference_problems(self.root), [f"{REFERENCE} is missing"])

    def test_edited_file_is_a_problem(self) -> None:
        path = self.root / REFERENCE
        data = bytearray(path.read_bytes())
        data[0] ^= 1
        path.write_bytes(bytes(data))
        self.assertEqual(len(reference_problems(self.root)), 1)
        self.assertIn("not the pinned gstack file", reference_problems(self.root)[0])

    def test_missing_manifest_entry_is_a_problem(self) -> None:
        self.edit_manifest(lambda m: m["references"].pop(MANIFEST_KEY))
        self.assertEqual(reference_problems(self.root),
                         [f"PROVENANCE.json has no references entry {MANIFEST_KEY!r}"])

    def test_entry_missing_ref_or_wrong_repo_is_a_problem(self) -> None:
        self.edit_manifest(lambda m: m["references"][MANIFEST_KEY]["upstream"].pop("ref"))
        self.assertEqual(len(reference_problems(self.root)), 1)
        self.assertIn("upstream ref", reference_problems(self.root)[0])
        self.edit_manifest(lambda m: m["references"][MANIFEST_KEY]["upstream"].update(
            ref="284214fd896f493471b1bb5e98bcdc899a87bcdb", repo="https://github.com/other/gstack"))
        self.assertEqual(len(reference_problems(self.root)), 1)
        self.assertIn("upstream repo", reference_problems(self.root)[0])

    def test_missing_notice_section_is_a_problem(self) -> None:
        (self.root / "THIRD_PARTY_NOTICES.md").write_text("# Third-party notices\n")
        self.assertEqual(reference_problems(self.root), [f"THIRD_PARTY_NOTICES.md has no section for {REPO}"])

    def test_notice_without_the_copyright_line_is_a_problem(self) -> None:
        self.edit("THIRD_PARTY_NOTICES.md", COPYRIGHT, "Copyright (c) 2026 Someone Else")
        self.assertEqual(reference_problems(self.root), [f"the {REPO} notice lacks the line {COPYRIGHT!r}"])

    def test_skill_without_the_pointer_is_a_problem(self) -> None:
        self.edit(SKILL, POINTER, "references/other.md")
        self.assertEqual(reference_problems(self.root), [f"{SKILL} does not point at {POINTER}"])


if __name__ == "__main__":
    unittest.main()
