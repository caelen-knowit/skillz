"""Checks that the planner prompt and the plan skill state the design review and test rules.

Both are prompts an LLM follows, so there is no code to run: each test reads the real
`planner.md` or plan `SKILL.md` and asserts the rule is written there. A test fails when the
rule is edited out or weakened. No network.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/ai"


def flat(path: Path) -> str:
    """The file's text with whitespace collapsed, so line wrapping does not matter."""
    return " ".join(path.read_text().split())


def section(text: str, heading: str) -> str:
    match = re.search(rf"^## {re.escape(heading)}\b[^\n]*\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    return match.group(1) if match else ""


class PlannerTemplateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.raw = (PLUGIN / "agents/planner.md").read_text()
        self.text = flat(PLUGIN / "agents/planner.md")

    def test_design_review_sits_between_approach_and_changes(self) -> None:
        at = [self.raw.find(f"## {h} ") for h in ("Approach", "Design review", "Changes")]
        self.assertTrue(0 <= at[0] < at[1] < at[2], at)

    def test_small_plan_skips_the_review_with_a_reason(self) -> None:
        self.assertIn("Small: one line `Skipped — <why>`", self.text)

    def test_normal_and_large_name_alternatives_fit_and_risks(self) -> None:
        self.assertIn("Normal and Large: three parts", self.text)
        for part in ("Alternatives", "Fit", "Risks"):
            self.assertIn(f"`**{part}**`", self.text)

    def test_alternatives_need_at_least_two_designs_with_one_chosen(self) -> None:
        self.assertIn("at least two designs as a numbered list, the chosen one marked `(chosen)`", self.text)

    def test_adr_conflict_is_an_open_question_not_settled_in_the_review(self) -> None:
        self.assertIn("is not settled here: it is an open question", self.text)

    def test_tests_table_has_a_row_per_criterion(self) -> None:
        self.assertIn("one row per acceptance criterion", self.text)
        self.assertIn("| Acceptance criterion | Test (file::name) | Proves |", self.text)

    def test_criterion_without_a_test_says_inspection_with_a_location(self) -> None:
        self.assertIn("`inspection: <where>`, never an empty cell", self.text)

    def test_test_depth_scales_with_size(self) -> None:
        tests = " ".join(section(self.raw, "Tests").split())
        self.assertIn("Small: one test per criterion", tests)
        self.assertIn("Normal: the happy path + at least one failure mode", tests)
        self.assertIn("Large: also edge cases, the existing tests that could break", tests)

    def test_size_never_removes_sections(self) -> None:
        self.assertIn("never which sections it has", self.text)


class PlanSkillTest(unittest.TestCase):
    def setUp(self) -> None:
        raw = (PLUGIN / "skills/plan/SKILL.md").read_text()
        self.approval = " ".join(section(raw, "4. Plan approval").split())
        self.by_size = " ".join(section(raw, "By size").split())

    def test_approval_requires_a_design_review_per_size(self) -> None:
        self.assertIn("`## Design review`", self.approval)
        self.assertIn("Normal and Large: Alternatives, Fit and Risks, with at least two designs", self.approval)
        self.assertIn("Small: a line `Skipped — <why>` with a reason", self.approval)

    def test_approval_requires_a_tests_row_per_criterion(self) -> None:
        self.assertIn("a `## Tests` table with a row per acceptance criterion", self.approval)
        self.assertIn("test or `inspection: <where>`", self.approval)

    def test_missing_section_triggers_one_replan_then_goes_on_naming_the_gap(self) -> None:
        self.assertIn("re-plan once with that note first", self.approval)
        self.assertIn("name the gap at the plan stop", self.approval)

    def test_stop_returns_without_replanning_except_for_a_missing_section(self) -> None:
        self.assertIn("without re-planning, except for a missing section", self.approval)

    def test_by_size_names_the_design_review_for_each_size(self) -> None:
        small, normal, large = (re.search(rf"- {s}:(.*?)(?=- (?:Normal|Large):|\Z)", self.by_size).group(1)
                                for s in ("Small", "Normal", "Large"))
        self.assertIn("no design review (the plan says why)", small)
        self.assertIn("one test per criterion", small)
        self.assertIn("design review (alternatives, fit, risks)", normal)
        self.assertIn("rollback step by step in the design review", large)
        self.assertIn("existing tests that could break", large)


class ImplementSkillTest(unittest.TestCase):
    def test_resume_replans_only_for_a_missing_section(self) -> None:
        text = flat(PLUGIN / "skills/implement/SKILL.md")
        self.assertIn("no re-plan, except for a missing `Size:`, design review or Tests section", text)


if __name__ == "__main__":
    unittest.main()
