"""Checks the two references adapted from Matt Pocock's skills: testing (from `tdd`) for the
developer and diagnosing-bugs for the debugger (#61).

`reference_problems` reports a missing or empty file, a missing or incomplete manifest entry, a
missing licence notice and an agent that no longer points at its reference. It runs on the real
repo and on broken copies in temp directories. No network.
"""

import json
import re
import shutil
import unittest
from pathlib import Path

from support import make_tmp
from test_provenance import names_repo, notice_sections

ROOT = Path(__file__).resolve().parents[1]
REPO = "https://github.com/mattpocock/skills"
REF = "d65391149dbb5fe76478e76fa8d5122b2aa5a70e"
COPYRIGHT = "Copyright (c) 2026 Matt Pocock"
ADAPTED = {
    "references/testing.md": ("skills/engineering/tdd", "plugins/ai/agents/developer.md"),
    "references/diagnosing-bugs.md": ("skills/engineering/diagnosing-bugs", "plugins/ai/agents/debugger.md"),
}
FILES = ("PROVENANCE.json", "THIRD_PARTY_NOTICES.md",
         *(f"plugins/ai/{key}" for key in ADAPTED), *(agent for _, agent in ADAPTED.values()))
UNSHIPPED = ("codebase-design", "/code-review", "setup-matt-pocock-skills", "hitl-loop", "[DEBUG-")


def reference_problems(root: Path) -> list[str]:
    """What is wrong with the adapted references under root; empty when it is all in place."""
    found = []
    manifest_file = root / "PROVENANCE.json"
    manifest = json.loads(manifest_file.read_text()) if manifest_file.is_file() else {}
    for key, (upstream_path, agent) in ADAPTED.items():
        file = root / "plugins/ai" / key
        if not file.is_file() or not file.read_text().strip():
            found.append(f"plugins/ai/{key} is missing or empty")
        entry = manifest.get("references", {}).get(key)
        if not entry:
            found.append(f"PROVENANCE.json has no references entry {key!r}")
        else:
            upstream = entry.get("upstream")
            upstream = upstream if isinstance(upstream, dict) else {}
            if entry.get("origin") != "adapted":
                found.append(f"{key!r}: origin is not adapted")
            if upstream.get("repo") != REPO:
                found.append(f"{key!r}: upstream repo is not {REPO}")
            if not str(upstream.get("path", "")).startswith(upstream_path):
                found.append(f"{key!r}: upstream path does not start with {upstream_path}")
            if not re.fullmatch(r"[0-9a-f]{40}", str(upstream.get("ref", ""))):
                found.append(f"{key!r}: upstream ref is not a full commit sha")
            if upstream.get("licence") != "MIT":
                found.append(f"{key!r}: upstream licence is not MIT")
        agent_file = root / agent
        pointer = f"`{key}` in the directory of `CONVENTIONS`"
        if not agent_file.is_file() or pointer not in " ".join(agent_file.read_text().split()):
            found.append(f"{agent} does not point at {key}")

    notices = root / "THIRD_PARTY_NOTICES.md"
    sections = notice_sections(notices.read_text()) if notices.is_file() else []
    mine = [s for s in sections if names_repo(s, REPO)]
    if not mine:
        found.append(f"THIRD_PARTY_NOTICES.md has no section for {REPO}")
    elif not any(COPYRIGHT in s.splitlines() for s in mine):
        found.append(f"the {REPO} notice lacks the line {COPYRIGHT!r}")
    return found


class RealRepoTest(unittest.TestCase):
    def test_repo_has_no_problems(self) -> None:
        self.assertEqual(reference_problems(ROOT), [])

    def test_references_exist_and_are_not_empty(self) -> None:
        for key in ADAPTED:
            text = (ROOT / "plugins/ai" / key).read_text()
            self.assertGreater(len(text.strip()), 500, key)
            self.assertIn(REPO, text[:400], key)
            self.assertIn(REF[:7], text[:400], key)

    def test_references_name_no_unshipped_upstream_dependency(self) -> None:
        for key in ADAPTED:
            text = (ROOT / "plugins/ai" / key).read_text()
            for name in UNSHIPPED:
                self.assertNotIn(name, text, f"{key} mentions {name}")
            self.assertNotIn("Skill tool", text, key)

    def test_manifest_records_both_adaptations(self) -> None:
        references = json.loads((ROOT / "PROVENANCE.json").read_text())["references"]
        for key, (upstream_path, _) in ADAPTED.items():
            entry = references[key]
            self.assertEqual(entry["origin"], "adapted")
            self.assertEqual(entry["upstream"]["repo"], REPO)
            self.assertEqual(entry["upstream"]["path"], upstream_path)
            self.assertEqual(entry["upstream"]["ref"], REF)
            self.assertEqual(entry["upstream"]["licence"], "MIT")

    def test_notice_has_the_pocock_copyright_line(self) -> None:
        sections = [s for s in notice_sections((ROOT / "THIRD_PARTY_NOTICES.md").read_text())
                    if names_repo(s, REPO)]
        self.assertEqual(len(sections), 1)
        self.assertIn(COPYRIGHT, sections[0].splitlines())
        self.assertIn("Permission is hereby granted", sections[0])


class ReferenceProblemsTest(unittest.TestCase):
    def setUp(self) -> None:
        """A copy of the files the check reads, in a temp directory."""
        self.root = make_tmp(self)
        for name in FILES:
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, target)

    def edit(self, name: str, old: str, new: str) -> None:
        path = self.root / name
        text = path.read_text()
        self.assertIn(old, text)
        path.write_text(text.replace(old, new))

    def edit_manifest(self, change) -> None:
        path = self.root / "PROVENANCE.json"
        manifest = json.loads(path.read_text())
        change(manifest)
        path.write_text(json.dumps(manifest))

    def test_complete_tree_has_no_problems(self) -> None:
        self.assertEqual(reference_problems(self.root), [])

    def test_missing_reference_file_is_a_problem(self) -> None:
        for key in ADAPTED:
            (self.root / "plugins/ai" / key).unlink()
            self.assertEqual(reference_problems(self.root), [f"plugins/ai/{key} is missing or empty"])
            shutil.copy(ROOT / "plugins/ai" / key, self.root / "plugins/ai" / key)

    def test_missing_manifest_entry_is_a_problem(self) -> None:
        self.edit_manifest(lambda m: m["references"].pop("references/testing.md"))
        self.assertEqual(reference_problems(self.root),
                         ["PROVENANCE.json has no references entry 'references/testing.md'"])

    def test_entry_with_a_branch_instead_of_a_commit_ref_is_a_problem(self) -> None:
        self.edit_manifest(lambda m: m["references"]["references/testing.md"]["upstream"].update(ref="main"))
        self.assertEqual(reference_problems(self.root),
                         ["'references/testing.md': upstream ref is not a full commit sha"])

    def test_wrong_repo_or_missing_path_is_a_problem(self) -> None:
        self.edit_manifest(lambda m: m["references"]["references/testing.md"]["upstream"].update(
            repo="https://github.com/other/skills"))
        self.assertEqual(len(reference_problems(self.root)), 1)
        self.assertIn("upstream repo", reference_problems(self.root)[0])
        self.edit_manifest(lambda m: m["references"]["references/testing.md"]["upstream"].update(
            repo=REPO, path="skills/other"))
        self.assertEqual(len(reference_problems(self.root)), 1)
        self.assertIn("upstream path", reference_problems(self.root)[0])

    def test_missing_notice_is_a_problem(self) -> None:
        (self.root / "THIRD_PARTY_NOTICES.md").write_text("# Third-party notices\n")
        self.assertEqual(reference_problems(self.root), [f"THIRD_PARTY_NOTICES.md has no section for {REPO}"])

    def test_notice_without_copyright_line_is_a_problem(self) -> None:
        self.edit("THIRD_PARTY_NOTICES.md", COPYRIGHT, "Copyright (c) 2026 Someone Else")
        self.assertEqual(reference_problems(self.root), [f"the {REPO} notice lacks the line {COPYRIGHT!r}"])

    def test_agent_without_the_pointer_is_a_problem(self) -> None:
        for key, (_, agent) in ADAPTED.items():
            self.edit(agent, f"`{key}`", "`other.md`")
            self.assertEqual(reference_problems(self.root), [f"{agent} does not point at {key}"])
            shutil.copy(ROOT / agent, self.root / agent)


if __name__ == "__main__":
    unittest.main()
