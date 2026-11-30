"""Keeps the `ai` plugin standalone: no skill, agent or doc names the community skill pack it was
adapted from, or its commands, except as credit (PROVENANCE.json, THIRD_PARTY_NOTICES.md, the
README's credits section, the ADRs, and an adapted file's first-line attribution comment). Also checks the structure of /ai:discuss and that the
docs describe one toolkit. Structure only, never prose. No network.
"""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", ".ai", ".claude", "tests", "__pycache__"}
SKIP_PATHS = {"docs/adr", "PROVENANCE.json", "THIRD_PARTY_NOTICES.md"}
PACK_COMMANDS = (
    "grilling", "grill-with-docs", "grill-me", "to-spec", "to-tickets", "tdd", "diagnosing-bugs",
    "domain-modeling", "improve-codebase-architecture", "wayfinder", "implement-spec", "triage",
    "code-review", "setup-matt-pocock-skills",
)
MENTION = re.compile(
    r"mattpocock|matt-pocock"
    r"|(?<![\w./:-])/(?:" + "|".join(PACK_COMMANDS) + r")(?![\w-])",
    re.IGNORECASE,
)
CREDITS_HEADING = re.compile(r"^## Credits\s*$")


def mentions(text: str) -> list[str]:
    """What in the text names the pack or one of its slash commands."""
    return [m.group(0) for m in MENTION.finditer(text)]


def without_credits(text: str) -> str:
    """The README text without the section under its `## Credits` heading."""
    kept, skipping = [], False
    for line in text.splitlines():
        if CREDITS_HEADING.match(line):
            skipping = True
        elif skipping and line.startswith("## "):
            skipping = False
        kept.append("" if skipping else line)  # blank, so line numbers stay true
    return "\n".join(kept)


ATTRIBUTION_HEADER = re.compile(r"^<!-- Adapted from https://github\.com/\S+ .*-->\s*$")


def without_attribution_header(text: str) -> str:
    """The text with an adapted file's first-line `<!-- Adapted from <url> ... -->` blanked: that
    line is a credit (the same credit PROVENANCE.json and THIRD_PARTY_NOTICES.md hold)."""
    first, sep, rest = text.partition("\n")
    return ("" + sep + rest) if ATTRIBUTION_HEADER.match(first) else text


def scanned_text(rel: str, text: str) -> str:
    text = without_attribution_header(text)
    return without_credits(text) if rel == "README.md" else text


def hits_in(rel: str, text: str) -> list[str]:
    """`path:line` of every mention in a file, [] for files that may credit the pack."""
    if rel in SKIP_PATHS or any(rel.startswith(p + "/") for p in SKIP_PATHS):
        return []
    return [
        f"{rel}:{n}"
        for n, line in enumerate(scanned_text(rel, text).splitlines(), 1)
        if mentions(line)
    ]


def repo_files() -> list[Path]:
    return [
        p for p in sorted(ROOT.rglob("*"))
        if p.is_file() and not SKIP_DIRS & set(p.relative_to(ROOT).parts)
    ]


def repo_hits() -> list[str]:
    found = []
    for path in repo_files():
        try:
            text = path.read_text()
        except (UnicodeDecodeError, OSError):
            continue  # a binary file
        found.extend(hits_in(str(path.relative_to(ROOT)), text))
    return found


def headings(text: str) -> list[str]:
    return [m.group(1).strip() for m in re.finditer(r"^#+\s+(.*)$", text, re.MULTILINE)]


def front_matter(text: str) -> dict[str, str]:
    match = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
    fields = {}
    for line in (match.group(1).splitlines() if match else []):
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields


def discuss_problems(text: str) -> list[str]:
    """What /ai:discuss's SKILL.md lacks in structure: front matter, a constraints heading and a
    prototype heading."""
    found = []
    fields = front_matter(text)
    if fields.get("name") != "discuss":
        found.append("front matter name is not discuss")
    if fields.get("disable-model-invocation") != "true":
        found.append("front matter does not set disable-model-invocation: true")
    for word in ("constraints", "prototype"):
        if not any(word in h.lower() for h in headings(text)):
            found.append(f"no heading names {word}")
    return found


def two_toolkits_headings(text: str) -> list[str]:
    return [h for h in headings(text) if re.search(r"two toolkits", h, re.IGNORECASE)]


class MentionsTest(unittest.TestCase):
    def test_the_pack_name_in_any_form_is_a_hit(self) -> None:
        for text in ("mattpocock-skills", "https://github.com/mattpocock/skills", "matt-pocock", "MattPocock"):
            with self.subTest(text=text):
                self.assertTrue(mentions(text), text)

    def test_the_packs_slash_commands_are_hits(self) -> None:
        for command in PACK_COMMANDS:
            with self.subTest(command=command):
                self.assertEqual(mentions(f"run `/{command}` first"), [f"/{command}"])
                self.assertEqual(mentions(f"/{command}"), [f"/{command}"])

    def test_our_own_prefixed_commands_and_plain_words_are_not_hits(self) -> None:
        for text in (
            "/ai:triage", "/ai:review", "/ai:discuss", "the person Pocock", "grilling", "a triage label",
            "docs/code-review/notes", "skills/tdd/SKILL.md", "/triaged", "/tdd-helper",
        ):
            with self.subTest(text=text):
                self.assertEqual(mentions(text), [])


class HitsTest(unittest.TestCase):
    mention = "see `mattpocock-skills` for more\n"

    def test_a_mention_in_a_skill_file_is_reported_with_its_line(self) -> None:
        self.assertEqual(
            hits_in("plugins/ai/skills/x/SKILL.md", "line one\n" + self.mention),
            ["plugins/ai/skills/x/SKILL.md:2"],
        )

    def test_credit_places_may_name_the_pack(self) -> None:
        for rel in ("docs/adr/0002-x.md", "PROVENANCE.json", "THIRD_PARTY_NOTICES.md"):
            with self.subTest(rel=rel):
                self.assertEqual(hits_in(rel, self.mention), [])

    def test_the_readme_may_name_the_pack_only_under_credits(self) -> None:
        readme = "# Title\n\n## Credits\n\n" + self.mention + "\n## Docs\n\nplain\n"
        self.assertEqual(hits_in("README.md", readme), [])
        outside = "# Title\n" + self.mention + "\n## Credits\n\nthanks\n"
        self.assertEqual(hits_in("README.md", outside), ["README.md:2"])
        after = readme + self.mention
        self.assertEqual(hits_in("README.md", after), ["README.md:10"])

    def test_credits_in_another_file_do_not_excuse_a_mention(self) -> None:
        self.assertEqual(hits_in("docs/x.md", "## Credits\n\n" + self.mention), ["docs/x.md:3"])

    def test_an_adapted_files_attribution_header_is_a_credit(self) -> None:
        header = ("<!-- Adapted from https://github.com/mattpocock/skills (skills/engineering/tdd), "
                  "commit abc, MIT. See THIRD_PARTY_NOTICES.md. -->\n")
        rel = "plugins/ai/references/testing.md"
        self.assertEqual(hits_in(rel, header + "\n# Testing\n"), [])
        self.assertEqual(hits_in(rel, header + "\n" + self.mention), [f"{rel}:3"])
        self.assertEqual(hits_in(rel, "# Testing\n" + header), [f"{rel}:2"])


class RepoTest(unittest.TestCase):
    def test_no_skill_agent_or_doc_names_the_pack_outside_credits(self) -> None:
        self.assertEqual(repo_hits(), [])

    def test_the_way_of_working_describes_one_toolkit(self) -> None:
        text = (ROOT / "docs/way-of-working.md").read_text()
        self.assertEqual(two_toolkits_headings(text), [])

    def test_a_two_toolkits_heading_is_found(self) -> None:
        self.assertEqual(
            two_toolkits_headings("# A\n\n## Two toolkits: `ai` and another\n\ntext\n"),
            ["Two toolkits: `ai` and another"],
        )
        self.assertEqual(two_toolkits_headings("# A\n\nTwo toolkits in prose\n"), [])


class DiscussTest(unittest.TestCase):
    def test_discuss_skill_has_the_expected_structure(self) -> None:
        path = ROOT / "plugins/ai/skills/discuss/SKILL.md"
        self.assertTrue(path.is_file(), "plugins/ai/skills/discuss/SKILL.md is missing")
        self.assertEqual(discuss_problems(path.read_text()), [])

    def test_discuss_is_recorded_as_adapted_from_the_grilling_skill(self) -> None:
        entry = json.loads((ROOT / "PROVENANCE.json").read_text())["skills"]["discuss"]
        self.assertEqual(entry["origin"], "adapted")
        self.assertIn("grilling", entry["upstream"]["path"])

    def test_commands_doc_lists_discuss(self) -> None:
        rows = [
            line for line in (ROOT / "docs/commands.md").read_text().splitlines()
            if line.startswith("|") and "/ai:discuss" in line
        ]
        self.assertTrue(rows, "docs/commands.md has no table row for /ai:discuss")

    def test_a_skill_without_the_two_headings_reports_both(self) -> None:
        text = "---\nname: discuss\ndisable-model-invocation: true\n---\n\n# /ai:discuss\n\n## Rounds\n"
        self.assertEqual(discuss_problems(text), ["no heading names constraints", "no heading names prototype"])

    def test_wrong_front_matter_is_reported(self) -> None:
        text = "---\nname: grill\n---\n\n## Constraints\n\n## Prototype\n"
        self.assertEqual(
            discuss_problems(text),
            ["front matter name is not discuss", "front matter does not set disable-model-invocation: true"],
        )


if __name__ == "__main__":
    unittest.main()
