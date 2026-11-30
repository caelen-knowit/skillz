"""Keeps the ticket levels, sizes and the default Definition of Done in step across the pack.

conventions.md defines two levels (epic, ticket), three sizes and a default Definition of Done.
The planner writes a `Size:` line in plan.md, and each phase skill has a `## By size` section.
Size scales depth, never which phases run. The checks are structural: pure helpers over the
markdown, each tried on a good and a bad text, then run on the real files. No network.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/ai"
CONVENTIONS = PLUGIN / "conventions.md"
PLANNER = PLUGIN / "agents/planner.md"
SKILLS = PLUGIN / "skills"
PHASE_SKILLS = ("spec", "plan", "build", "test", "review", "ship", "retro")
SIZES = ("Small", "Normal", "Large")
LEVELS = {"epic", "ticket"}
# Words that only ever mean a level of work (not theme or program, which have other uses).
FORBIDDEN_LEVEL_WORDS = ("initiative", "milestone", "portfolio", "level above")
DEFAULT_DOD = "Default Definition of Done"
SIZE_LINE = re.compile(r"^Size: (Small|Normal|Large) — \S.*$", re.M)


def section(text: str, heading: str) -> str:
    """The text under `## <heading>` up to the next `## ` heading; empty when absent."""
    match = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    return match.group(1) if match else ""


def level_rows(text: str) -> list[str]:
    """First cells of the level table rows in the 'Levels and sizes' section, lower case."""
    rows = []
    for line in section(text, "Levels and sizes").splitlines():
        if not line.startswith("|"):
            continue
        cell = line.strip("|").split("|")[0].strip().strip("`").lower()
        if cell and cell != "level" and not set(cell) <= set("-: "):
            rows.append(cell)
    return rows


def levels_problems(text: str) -> list[str]:
    rows = set(level_rows(text))
    found = [f"level {name!r} is missing" for name in sorted(LEVELS - rows)]
    found += [f"unexpected level {name!r}" for name in sorted(rows - LEVELS)]
    if len(level_rows(text)) != len(rows):
        found.append("a level is listed twice")
    return found


def forbidden_words(text: str) -> list[str]:
    return [w for w in FORBIDDEN_LEVEL_WORDS if re.search(rf"\b{w}s?\b", text, re.I)]


def size_definition_problems(text: str) -> list[str]:
    body = section(text, "Levels and sizes")
    found = [f"size {s} is not defined" for s in SIZES if not re.search(rf"^- {s}\b", body, re.M)]
    if "never which phases run" not in body:
        found.append("does not say size never changes which phases run")
    return found


def planner_template_problems(text: str) -> list[str]:
    lines = [line for line in text.splitlines() if line.startswith("Size:")]
    if not lines:
        return ["the plan.md template has no Size: line"]
    found = [f"Size: line does not name {s}" for s in SIZES if s not in lines[0]]
    if "reason" not in lines[0]:
        found.append("Size: line has no reason slot")
    return found


def plan_problems(text: str) -> list[str]:
    """Problems of a plan.md header: it needs `Size: Small|Normal|Large — <reason>`."""
    return [] if SIZE_LINE.search(text) else ["plan.md has no valid 'Size: <size> — <reason>' line"]


def by_size_problems(text: str) -> list[str]:
    body = section(text, "By size")
    if not body:
        return ["no '## By size' section"]
    found = [f"no '{s}:' line" for s in SIZES if not re.search(rf"^- {s}:", body, re.M)]
    if "Every size runs this phase" not in body:
        found.append("does not say every size runs this phase")
    if re.search(r"\bskip", body, re.I):
        found.append("uses the word 'skip'")
    return found


def default_dod_problems(text: str) -> list[str]:
    body = section(text, DEFAULT_DOD)
    items = re.findall(r"^- \[ \] (.*)$", body, re.M)
    if len([i for i in items if i.strip()]) < 4:
        return ["fewer than four checkbox items"]
    return []


def precedence_problems(text: str) -> list[str]:
    """The Definition of Done order: the issue's own, then the project facts, then the default."""
    body = " ".join(section(text, DEFAULT_DOD).split())  # a paragraph may wrap over lines
    own = body.find("issue's own")
    facts = body.find("project facts", own)
    if own >= 0 and facts >= 0 and body.find("default", facts) >= 0:
        return []
    return ["the text does not give the order: issue's own, project facts, default"]


def refers_to_default_dod(text: str) -> bool:
    return DEFAULT_DOD in text


def section_after(text: str, heading: str) -> str:
    """Text from a heading line to the next `## ` heading (for headings with a number prefix)."""
    match = re.search(rf"^{re.escape(heading)}\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    return match.group(1) if match else ""


GOOD_CONVENTIONS = """## Levels and sizes

| Level | Is |
|---|---|
| `epic` | big |
| `ticket` | one PR |

- Small: a typo.
- Normal: the default.
- Large: many parts.

Size scales depth, never which phases run.

## Default Definition of Done

Order: the issue's own, else the project facts, else this default.

- [ ] One
- [ ] Two
- [ ] Three
- [ ] Four
"""

GOOD_BY_SIZE = """## By size

Every size runs this phase.

- Small: short.
- Normal: as usual.
- Large: more.
"""


class LevelsTest(unittest.TestCase):
    def test_good_text_has_exactly_two_levels(self) -> None:
        self.assertEqual(levels_problems(GOOD_CONVENTIONS), [])

    def test_a_third_level_is_reported(self) -> None:
        text = GOOD_CONVENTIONS.replace("| `ticket` | one PR |", "| `ticket` | one PR |\n| `story` | x |")
        self.assertIn("unexpected level 'story'", levels_problems(text))

    def test_a_missing_level_is_reported(self) -> None:
        text = GOOD_CONVENTIONS.replace("| `epic` | big |\n", "")
        self.assertIn("level 'epic' is missing", levels_problems(text))

    def test_conventions_describes_exactly_two_levels(self) -> None:
        self.assertEqual(levels_problems(CONVENTIONS.read_text()), [])

    def test_a_forbidden_word_is_found(self) -> None:
        self.assertEqual(forbidden_words("Each Milestone has epics"), ["milestone"])
        self.assertEqual(forbidden_words("an epic has tickets"), [])

    def test_docs_mention_no_level_above_epic(self) -> None:
        files = [CONVENTIONS, ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]
        for path in files:
            with self.subTest(path=path.name):
                self.assertEqual(forbidden_words(path.read_text()), [])


class SizeDefinitionTest(unittest.TestCase):
    def test_good_text_defines_three_sizes(self) -> None:
        self.assertEqual(size_definition_problems(GOOD_CONVENTIONS), [])

    def test_a_missing_size_or_phase_rule_is_reported(self) -> None:
        text = GOOD_CONVENTIONS.replace("- Large: many parts.\n", "").replace("never which phases run", "x")
        found = size_definition_problems(text)
        self.assertIn("size Large is not defined", found)
        self.assertIn("does not say size never changes which phases run", found)

    def test_conventions_defines_the_sizes(self) -> None:
        self.assertEqual(size_definition_problems(CONVENTIONS.read_text()), [])


class PlannerContractTest(unittest.TestCase):
    def test_template_with_a_size_line_passes(self) -> None:
        text = "Issue: #1\nSize: <Small|Normal|Large> — <reason>\n## Context"
        self.assertEqual(planner_template_problems(text), [])

    def test_template_without_a_size_line_fails(self) -> None:
        self.assertEqual(planner_template_problems("Issue: #1\n## Context"),
                         ["the plan.md template has no Size: line"])

    def test_template_without_a_reason_slot_fails(self) -> None:
        self.assertIn("Size: line has no reason slot",
                      planner_template_problems("Size: <Small|Normal|Large>"))

    def test_planner_requires_a_size_line(self) -> None:
        self.assertEqual(planner_template_problems(PLANNER.read_text()), [])

    def test_plan_problems_accepts_a_valid_size(self) -> None:
        header = "# Plan: x\nSize: Large — spans several components\n"
        self.assertEqual(plan_problems(header), [])

    def test_plan_problems_rejects_bad_sizes(self) -> None:
        for text in ("# Plan: x\n", "Size: Medium — x\n", "Size: Small\n", "Size: Small — \n"):
            with self.subTest(text=text):
                self.assertTrue(plan_problems(text))

    def test_plan_skill_requires_the_size_line_before_approval(self) -> None:
        text = (SKILLS / "plan/SKILL.md").read_text()
        self.assertIn("`Size:`", section_after(text, "## 4. Plan approval"))


class BySizeTest(unittest.TestCase):
    def test_good_section_passes(self) -> None:
        self.assertEqual(by_size_problems(GOOD_BY_SIZE), [])

    def test_missing_large_line_fails(self) -> None:
        self.assertIn("no 'Large:' line", by_size_problems(GOOD_BY_SIZE.replace("- Large: more.\n", "")))

    def test_the_word_skip_fails(self) -> None:
        self.assertIn("uses the word 'skip'", by_size_problems(GOOD_BY_SIZE.replace("short", "skip it")))

    def test_missing_section_fails(self) -> None:
        self.assertEqual(by_size_problems("# Skill\n"), ["no '## By size' section"])

    def test_the_seven_phase_skills_exist(self) -> None:
        for name in PHASE_SKILLS:
            with self.subTest(skill=name):
                self.assertTrue((SKILLS / name / "SKILL.md").is_file())

    def test_every_phase_skill_has_a_by_size_section(self) -> None:
        for name in PHASE_SKILLS:
            with self.subTest(skill=name):
                self.assertEqual(by_size_problems((SKILLS / name / "SKILL.md").read_text()), [])


class DefaultDefinitionOfDoneTest(unittest.TestCase):
    def test_good_text_passes(self) -> None:
        self.assertEqual(default_dod_problems(GOOD_CONVENTIONS), [])
        self.assertEqual(precedence_problems(GOOD_CONVENTIONS), [])

    def test_section_without_items_fails(self) -> None:
        self.assertTrue(default_dod_problems(f"## {DEFAULT_DOD}\n\nNothing.\n"))
        self.assertTrue(default_dod_problems("# no section\n"))

    def test_wrong_precedence_fails(self) -> None:
        text = GOOD_CONVENTIONS.replace("the issue's own, else the project facts, else this default",
                                        "this default, else the project facts")
        self.assertTrue(precedence_problems(text))

    def test_conventions_has_the_default_and_the_order(self) -> None:
        text = CONVENTIONS.read_text()
        self.assertEqual(default_dod_problems(text), [])
        self.assertEqual(precedence_problems(text), [])

    def test_a_skill_that_names_only_project_facts_fails(self) -> None:
        self.assertFalse(refers_to_default_dod("Definition of Done in the project facts"))

    def test_spec_and_test_refer_to_the_default(self) -> None:
        for name in ("spec", "test"):
            with self.subTest(skill=name):
                self.assertTrue(refers_to_default_dod((SKILLS / name / "SKILL.md").read_text()))

    def test_spec_no_longer_removes_the_done_section_of_a_feature(self) -> None:
        text = (SKILLS / "spec/SKILL.md").read_text()
        self.assertNotIn("If neither has it, remove that section.", text)


if __name__ == "__main__":
    unittest.main()
