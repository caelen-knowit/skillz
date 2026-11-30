"""Pins this repo's own setup: its committed config, the contributing docs and, once a human
adds it, the CI workflow. Stdlib only, no network, no YAML library."""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "docs/agents/ai.json"
CONTRIBUTING = ROOT / "docs/contributing.md"
WORKFLOWS = sorted((ROOT / ".github/workflows").glob("*.yml"))
FULL_CHECK = "python3 -m unittest discover -s tests"


def _clean(text: str) -> list[str]:
    """Lines without comments and blank lines (a `#` starts a comment at line start or after a space)."""
    out = []
    for line in text.splitlines():
        line = re.sub(r"(^|\s)#.*$", "", line).rstrip()
        if line.strip():
            out.append(line)
    return out


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _unquote(word: str) -> str:
    return word.strip().strip("\"'")


def triggers(text: str) -> dict[str, tuple[str, list[str]]]:
    """Map each event under the top-level `on:` to (inline value, nested lines).

    Supported spellings: `on: push`, `on: [a, b]`, and a block map or list under `on:`."""
    lines = _clean(text)
    found: dict[str, tuple[str, list[str]]] = {}
    for i, line in enumerate(lines):
        m = re.match(r"""^["']?on["']?\s*:\s*(.*)$""", line)
        if not m:
            continue
        rest = m.group(1).strip()
        if rest.startswith("["):
            for name in rest.strip("[]").split(","):
                if name.strip():
                    found[_unquote(name)] = ("", [])
            return found
        if rest:
            return {_unquote(rest): ("", [])}
        body = []
        for nxt in lines[i + 1:]:
            if _indent(nxt) == 0:
                break
            body.append(nxt)
        if not body:
            return found
        base = _indent(body[0])
        current = None
        for nxt in body:
            if _indent(nxt) == base:
                item = re.match(r"""^\s*(?:-\s+)?["']?([\w-]+)["']?\s*(?::\s*(.*))?$""", nxt)
                current = item.group(1) if item else None
                if current:
                    found[current] = ((item.group(2) or "").strip(), [])
            elif current:
                found[current][1].append(nxt)
        return found
    return found


def _branch_values(inline: str, nested: list[str]) -> list[str] | None:
    """The values of a `branches:` filter, or None when there is no such filter."""
    text = [inline] if inline else []
    text += nested
    for i, line in enumerate(text):
        m = re.search(r"""["']?branches["']?\s*:\s*(.*)$""", line)
        if not m:
            continue
        rest = m.group(1).strip().strip("{}").strip()
        if rest.startswith("["):
            return [_unquote(v) for v in rest.strip("[]").split(",") if v.strip()]
        if rest:
            return [_unquote(rest)]
        values = []
        for nxt in text[i + 1:]:
            item = re.match(r"^\s*-\s+(.*)$", nxt)
            if not item:
                break
            values.append(_unquote(item.group(1)))
        return values
    return None


def _has_filter(inline: str, nested: list[str]) -> bool:
    return any(re.search(r"""["']?branches(-ignore)?["']?\s*:""", l) for l in [inline] + nested)


def pull_request_unfiltered(text: str) -> bool:
    """True when `pull_request` is a trigger under `on:` with no branches filter."""
    t = triggers(text)
    return "pull_request" in t and not _has_filter(*t["pull_request"])


def push_limited_to_main(text: str) -> bool:
    """True when `push` is a trigger under `on:` limited to exactly `branches: main`."""
    t = triggers(text)
    return "push" in t and _branch_values(*t["push"]) == ["main"]


def runs_full_check(text: str) -> bool:
    """True when a `run:` step (inline or block scalar) holds the full check, not a comment."""
    lines = _clean(text)
    for i, line in enumerate(lines):
        m = re.match(r"^\s*(?:-\s+)?run\s*:\s*(.*)$", line)
        if not m:
            continue
        rest = m.group(1).strip()
        if re.match(r"^[|>][+-]?\d*$", rest):
            cmds = []
            for nxt in lines[i + 1:]:
                if _indent(nxt) <= _indent(line):
                    break
                cmds.append(nxt.strip())
        else:
            cmds = [_unquote(rest)]
        if FULL_CHECK in cmds:
            return True
    return False


class RepoConfig(unittest.TestCase):
    def config(self) -> dict:
        self.assertTrue(CONFIG.is_file(), "docs/agents/ai.json is missing")
        return json.loads(CONFIG.read_text())

    def test_facts(self):
        cfg = self.config()
        self.assertEqual(cfg.get("tracker"), "github")
        self.assertEqual(cfg.get("preset"), "supervised")
        self.assertEqual(cfg.get("base_branch"), "main")
        self.assertEqual(cfg.get("full_check"), FULL_CHECK)
        self.assertNotIn("run_app", cfg)

    def test_contributing_documents_the_check(self):
        text = CONTRIBUTING.read_text()
        self.assertIn(self.config()["full_check"], text)
        self.assertRegex(text, r"\bCI\b")
        self.assertIn("Run the check", text)


class WorkflowMatcher(unittest.TestCase):
    OPEN = "on:\n  pull_request:   # any base\n  push:\n    branches: [main]\n"
    FILTERED = "on:\n  pull_request:\n    branches: [main]\n  push:\n    branches: [main]\n"

    def test_unfiltered_pull_request_passes(self):
        self.assertTrue(pull_request_unfiltered(self.OPEN))

    def test_filtered_pull_request_fails(self):
        self.assertFalse(pull_request_unfiltered(self.FILTERED))

    def test_missing_pull_request_fails(self):
        self.assertFalse(pull_request_unfiltered("on:\n  push:\n"))

    def test_push_limited_to_main(self):
        self.assertTrue(push_limited_to_main(self.OPEN))
        self.assertFalse(push_limited_to_main("on:\n  push:\n    branches: [dev]\n"))

    def test_flow_list_of_events(self):
        self.assertTrue(pull_request_unfiltered("on: [pull_request, push]\n"))
        self.assertFalse(push_limited_to_main("on: [pull_request, push]\n"))

    def test_quoted_and_block_list_branches(self):
        self.assertTrue(push_limited_to_main('on:\n  push:\n    branches: ["main"]\n'))
        self.assertTrue(push_limited_to_main("on:\n  push:\n    branches:\n      - main\n"))
        self.assertFalse(push_limited_to_main("on:\n  push:\n    branches:\n      - main\n      - dev\n"))

    def test_pull_request_must_sit_under_on(self):
        text = "on:\n  push:\n    branches: [main]\nenv:\n  pull_request:\n"
        self.assertFalse(pull_request_unfiltered(text))
        self.assertFalse(pull_request_unfiltered("on:\n  pull_request: {branches: [main]}\n"))

    def test_full_check_must_be_a_run_step(self):
        self.assertTrue(runs_full_check(f"steps:\n  - run: {FULL_CHECK}\n"))
        self.assertTrue(runs_full_check(f"steps:\n  - name: x\n    run: |\n      {FULL_CHECK}\n"))
        self.assertFalse(runs_full_check(f"steps:\n  # run: {FULL_CHECK}\n"))
        self.assertFalse(runs_full_check(f"steps:\n  - name: {FULL_CHECK}\n"))

    def test_drafted_workflow_passes(self):
        draft = (
            "name: check\non:\n  pull_request:        # no branch filter\n  push:\n    branches: [main]\n"
            "permissions:\n  contents: read\njobs:\n  check:\n    runs-on: ubuntu-latest\n    steps:\n"
            "      - uses: actions/checkout@abc # v7\n        with:\n          persist-credentials: false\n"
            f"      - name: Full check\n        run: {FULL_CHECK}\n"
        )
        self.assertTrue(pull_request_unfiltered(draft))
        self.assertTrue(push_limited_to_main(draft))
        self.assertTrue(runs_full_check(draft))


@unittest.skipUnless(WORKFLOWS, "no workflow added yet (human step)")
class Workflow(unittest.TestCase):
    def test_some_workflow_runs_the_full_check_on_every_pr_and_main(self):
        ok = [
            w for w in WORKFLOWS
            if runs_full_check(w.read_text())
            and pull_request_unfiltered(w.read_text())
            and push_limited_to_main(w.read_text())
        ]
        self.assertTrue(ok, (
            "no workflow runs the full check on every pull_request and push to main; expected "
            "`on:` with `pull_request:` (no branches filter) and `push:` with `branches: [main]` "
            "(or a one-item block list), and a `run:` step with the full check"
        ))


if __name__ == "__main__":
    unittest.main()
