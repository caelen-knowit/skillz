"""Checks which skills the model may start on its own (#56).

Only `review` and `debug` may: every other skill sets `disable-model-invocation: true`. The
prompts are text an LLM follows, so the safety rules for a plain request are asserted as text
in the real `SKILL.md` files. No network.
"""

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import make_tmp  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/ai"
SKILLS = PLUGIN / "skills"
INVOCABLE = {"review", "debug"}
TYPED_ONLY = {"build", "discuss", "implement", "next", "plan", "release", "retro", "setup", "ship", "spec", "test"}


def flat(text: str) -> str:
    """The text with whitespace collapsed, so line wrapping does not matter."""
    return " ".join(text.split())


def section(text: str, heading: str) -> str:
    """The text under `## <heading>` up to the next `## ` heading; empty when absent."""
    match = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    return match.group(1) if match else ""


def frontmatter(text: str) -> dict[str, str]:
    """The `key: value` lines of the leading `---` block."""
    match = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not match:
        return {}
    fields = {}
    for line in match.group(1).splitlines():
        key, sep, value = line.partition(":")
        if sep and not line.startswith(" "):
            fields[key.strip()] = value.strip()
    return fields


def invocation_problems(skills_dir: Path, invocable: set[str]) -> list[str]:
    """One problem per skill that breaks the rule; empty when the tree is right."""
    found = {p.parent.name: frontmatter(p.read_text()) for p in sorted(skills_dir.glob("*/SKILL.md"))}
    if not found:
        return [f"no skills found in {skills_dir}"]
    problems = [f"{name}: expected skill is missing" for name in sorted(invocable - set(found))]
    for name, fields in found.items():
        value = fields.get("disable-model-invocation")
        if name in invocable and value is not None:
            problems.append(f"{name}: must not set disable-model-invocation (found {value})")
        elif name not in invocable and value != "true":
            problems.append(f"{name}: disable-model-invocation must be true (found {value})")
    return problems


def write_skill(root: Path, name: str, key: str | None) -> None:
    line = f"disable-model-invocation: {key}\n" if key is not None else ""
    path = root / name / "SKILL.md"
    path.parent.mkdir(parents=True)
    path.write_text(f"---\nname: {name}\ndescription: x\n{line}---\n\n# {name}\n")


class HelperTest(unittest.TestCase):
    def tree(self, **keys: str | None) -> Path:
        root = make_tmp(self)
        for name, key in keys.items():
            write_skill(root, name, key)
        return root

    def test_a_good_tree_has_no_problems(self) -> None:
        root = self.tree(review=None, debug=None, plan="true")
        self.assertEqual(invocation_problems(root, INVOCABLE), [])

    def test_another_skill_without_the_key_is_reported(self) -> None:
        root = self.tree(review=None, debug=None, plan=None)
        self.assertEqual(
            invocation_problems(root, INVOCABLE), ["plan: disable-model-invocation must be true (found None)"]
        )

    def test_another_skill_with_false_is_reported(self) -> None:
        root = self.tree(review=None, debug=None, plan="false")
        self.assertEqual(
            invocation_problems(root, INVOCABLE), ["plan: disable-model-invocation must be true (found false)"]
        )

    def test_review_or_debug_setting_the_key_is_reported(self) -> None:
        root = self.tree(review="true", debug=None, plan="true")
        self.assertEqual(
            invocation_problems(root, INVOCABLE), ["review: must not set disable-model-invocation (found true)"]
        )

    def test_a_missing_invocable_skill_is_reported(self) -> None:
        root = self.tree(review=None, plan="true")
        self.assertEqual(invocation_problems(root, INVOCABLE), ["debug: expected skill is missing"])

    def test_an_empty_skills_dir_is_reported(self) -> None:
        root = make_tmp(self)
        self.assertEqual(invocation_problems(root, INVOCABLE), [f"no skills found in {root}"])

    def test_section_helper_returns_empty_for_a_missing_heading(self) -> None:
        self.assertEqual(section("## A\nx\n", "B"), "")
        self.assertEqual(section("## A\nx\n## B\ny\n", "A"), "x\n")


class RealSkillsTest(unittest.TestCase):
    def test_only_review_and_debug_are_model_invocable(self) -> None:
        self.assertEqual(invocation_problems(SKILLS, INVOCABLE), [])

    def test_the_other_skills_are_exactly_the_typed_only_ones(self) -> None:
        names = {p.name for p in SKILLS.iterdir() if (p / "SKILL.md").exists()}
        self.assertEqual(names, INVOCABLE | TYPED_ONLY)


def skill(name: str) -> str:
    return (SKILLS / name / "SKILL.md").read_text()


class DescriptionTest(unittest.TestCase):
    def test_review_description_names_plain_requests(self) -> None:
        description = frontmatter(skill("review"))["description"]
        self.assertIn("review PR 12", description)
        self.assertIn("/ai:review", description)

    def test_debug_description_names_plain_requests(self) -> None:
        description = frontmatter(skill("debug"))["description"]
        self.assertIn("why is this test failing?", description)
        self.assertIn("/ai:debug", description)

    def test_descriptions_no_longer_say_typed_only(self) -> None:
        for name in INVOCABLE:
            self.assertNotIn("Use when the user runs", frontmatter(skill(name))["description"])


class ReviewPlainRequestTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = skill("review")
        self.plain = flat(section(self.text, "Started by a plain request"))

    def test_section_exists_and_routes_to_pr_or_branch_review(self) -> None:
        self.assertIn("PR or branch review", self.plain)
        self.assertRegex(self.plain, r"never .*Ticket review")

    def test_fix_and_comment_need_the_request_to_ask(self) -> None:
        self.assertIn("`--fix` and `--comment` apply only when the request itself asks", self.plain)

    def test_reviewer_spawn_has_no_plan_or_size_text(self) -> None:
        spawn = flat(section(self.text, "Review"))
        self.assertIn("nothing else", spawn)
        self.assertIn("must not see the PR description, comments or any plan", spawn)
        self.assertNotIn("SIZE", self.plain)
        self.assertIn("never the plan", self.plain)

    def test_a_named_target_is_used(self) -> None:
        self.assertIn("the PR number or branch the request names", self.plain)

    def test_no_target_reviews_the_current_branch_report_only_without_asking(self) -> None:
        self.assertIn("names no target", self.plain)
        self.assertIn("current local branch", self.plain)
        self.assertIn("without asking", self.plain)
        self.assertIn("report only", self.plain)

    def test_no_target_reviews_local_branch_in_place_never_origin(self) -> None:
        self.assertIn("in place", self.plain)
        self.assertIn("read-only", self.plain)
        self.assertIn("uncommitted", self.plain)
        self.assertIn("never checks out `origin/<branch>`", self.plain)

    def test_ticket_run_keeps_ticket_review_routing(self) -> None:
        self.assertIn("Inside `/ai:implement`", self.plain)
        self.assertIn("applies only outside a ticket run", self.plain)


class DebugPlainRequestTest(unittest.TestCase):
    def setUp(self) -> None:
        self.plain = flat(section(skill("debug"), "Started by a plain request"))

    def test_section_limits_writes_to_state_dir_until_fix_is_chosen(self) -> None:
        self.assertIn("writes only under `STATE_DIR`", self.plain)
        self.assertIn("bisect scratch worktree", self.plain)
        self.assertIn("prompt rule", self.plain)
        self.assertIn('until the human picks "Fix it"', self.plain)

    def test_a_plain_request_is_not_the_fix_it_choice(self) -> None:
        self.assertIn("a plain request is never that choice", self.plain)
        self.assertIn("any change to infra stays for a human", self.plain)

    def test_debugger_agent_has_no_edit_tool_and_writes_only_under_state_dir(self) -> None:
        agent = (PLUGIN / "agents/debugger.md").read_text()
        tools = frontmatter(agent)["tools"].split(", ")
        self.assertNotIn("Edit", tools)
        self.assertIn("Use `Write` only for files under `STATE_DIR`", flat(agent))


if __name__ == "__main__":
    unittest.main()
