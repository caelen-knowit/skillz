"""Tests for stacked PRs: start.sh starting a ticket on its unmerged blocker's branch, and
stack.py (the stacked PR's base and body, merging a parent into its children, listing stacks with
their merge order, closing the child issues after a collapse).

Each test builds a bare "origin", a clone with a main branch, and a fake `gh` that answers from a
JSON file (FAKE_GH_STATE) and logs every call (FAKE_GH_LOG), so nothing touches GitHub.
"""

import json
import os
import re
import stat
import subprocess
import unittest
from pathlib import Path

from support import make_tmp

SCRIPTS = Path(__file__).resolve().parents[1] / "plugins/ai/scripts"

# State: {"issues": {"<n>": {"title", "labels": [{"name"}], "state"}},
#         "blocked_by": {"<n>": [{"number", "state"}]},
#         "prs": [{"number", "headRefName", "baseRefName", "state", "title", "url", "isDraft"}]}
FAKE_GH = r'''#!/usr/bin/env python3
import json, os, re, sys
args = sys.argv[1:]
with open(os.environ["FAKE_GH_LOG"], "a") as log:
    log.write(json.dumps(args) + "\n")
path = os.environ["FAKE_GH_STATE"]
state = json.load(open(path))

def opt(name, default=None):
    return args[args.index(name) + 1] if name in args else default

def fields(obj):
    keys = opt("--json", "").split(",")
    return {k: obj.get(k) for k in keys if k}

head = " ".join(args[:2])
if head in os.environ.get("FAKE_GH_FAIL", "").split(","):
    sys.exit(1)
if head == "issue view":
    issue = state.get("issues", {}).get(args[2].lstrip("#"))
    if issue is None:
        sys.exit(1)
    print(json.dumps(fields(issue)))
elif head in ("issue edit", "issue comment"):
    pass
elif head == "issue close":
    state["issues"].setdefault(args[2], {})["state"] = "CLOSED"
    json.dump(state, open(path, "w"))
elif args[0] == "api":
    m = re.search(r"issues/(\d+)/dependencies/blocked_by$", args[1])
    if not m or "blocked_by" not in state:
        sys.exit(1)
    print(json.dumps(state["blocked_by"].get(m.group(1), [])))
elif head == "pr view":
    found = [p for p in state.get("prs", []) if args[2] in (p["headRefName"], str(p["number"]))]
    if not found:
        print("no pull requests found", file=sys.stderr)
        sys.exit(1)
    pr = fields(found[-1])
    print(pr[opt("-q")[1:]] if opt("-q") else json.dumps(pr))
elif head == "pr list":
    prs = state.get("prs", [])
    want = opt("--state", "open").upper()
    if want != "ALL":
        prs = [p for p in prs if p["state"] == want]
    if opt("--base"):
        prs = [p for p in prs if p["baseRefName"] == opt("--base")]
    if opt("--head"):
        prs = [p for p in prs if p["headRefName"] == opt("--head")]
    print(json.dumps([fields(p) for p in prs]))
elif head == "pr create":
    number = 100 + len(state.get("prs", []))
    head_branch = opt("--head")
    state.setdefault("prs", []).append({
        "number": number, "headRefName": head_branch, "baseRefName": opt("--base"),
        "state": "OPEN", "title": opt("--title"), "isDraft": "--draft" in args,
        "body": open(opt("--body-file")).read(), "url": f"https://example.test/pull/{number}"})
    json.dump(state, open(path, "w"))
    print(f"https://example.test/pull/{number}")
else:
    sys.exit(1)
'''


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout


def parse(out: str) -> dict[str, str]:
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


class StackTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = make_tmp(self)
        self.env = {
            **os.environ,
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
            "FAKE_GH_STATE": str(self.tmp / "gh.json"), "FAKE_GH_LOG": str(self.tmp / "gh.log"),
        }
        self.env.pop("AI_PROTECTED_BRANCHES", None)
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        gh = bin_dir / "gh"
        gh.write_text(FAKE_GH)
        gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
        self.env["PATH"] = f"{bin_dir}:{self.env['PATH']}"
        self.gh_state({"issues": {}, "blocked_by": {}, "prs": []})

        origin = self.tmp / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
        self.repo = self.tmp / "repo"
        subprocess.run(["git", "clone", "-q", str(origin), str(self.repo)], check=True, capture_output=True)
        (self.repo / ".gitignore").write_text(".claude/worktrees/\n.ai/\n")
        git(self.repo, "add", ".gitignore")
        self.commit(self.repo, "chore: init")
        git(self.repo, "push", "-q", "origin", "main")

    # --- helpers ----------------------------------------------------------------------------

    def gh_state(self, state: dict | None = None) -> dict:
        path = Path(self.env["FAKE_GH_STATE"])
        if state is not None:
            path.write_text(json.dumps(state))
        return json.loads(path.read_text())

    def gh_calls(self) -> list[list[str]]:
        path = Path(self.env["FAKE_GH_LOG"])
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def issue(self, number: int, title: str, blocked_by: dict[int, str] | None = None) -> None:
        state = self.gh_state()
        state["issues"][str(number)] = {"title": title, "labels": [{"name": "enhancement"}], "state": "OPEN"}
        state.setdefault("blocked_by", {})[str(number)] = [{"number": n, "state": s} for n, s in (blocked_by or {}).items()]
        self.gh_state(state)

    def pr(self, number: int, head: str, base: str, state: str = "OPEN", created: str = "2026-11-01T10:00:00Z",
           merged: str | None = None, body: str = "") -> None:
        data = self.gh_state()
        if state == "MERGED" and merged is None:
            merged = "2026-11-20T10:00:00Z"
        data["prs"].append({"number": number, "headRefName": head, "baseRefName": base, "state": state,
                            "title": f"feat: {head}", "isDraft": False, "createdAt": created,
                            "mergedAt": merged, "body": body,
                            "url": f"https://example.test/pull/{number}"})
        self.gh_state(data)

    def commit(self, cwd: Path, message: str, name: str | None = None) -> None:
        if name:
            (cwd / name).write_text(message)
            git(cwd, "add", name)
        subprocess.run(["git", "-C", str(cwd), "commit", "-q", "-m", message], check=True, env=self.env)

    def run_in(self, cwd: Path, script: str, *args: str) -> subprocess.CompletedProcess[str]:
        cmd = ["python3" if script.endswith(".py") else "bash", str(SCRIPTS / script), *args]
        return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, env=self.env)

    def start(self, number: int, *args: str) -> dict[str, str]:
        result = self.run_in(self.repo, "start.sh", *args, str(number))
        self.assertEqual(result.returncode, 0, result.stderr)
        return parse(result.stdout)

    def started_with_commit(self, number: int, title: str, file: str, **blocked: str) -> dict[str, str]:
        """Start ticket `number` (blocked by the given {"<n>": state}), commit `file` and push."""
        self.issue(number, title, {int(n.lstrip("_")): s for n, s in blocked.items()})
        out = self.start(number)
        worktree = Path(out["WORKTREE"])
        self.commit(worktree, f"feat: {file}", file)
        git(worktree, "push", "-q", "origin", out["BRANCH"])
        return out

    # --- starting on a parent branch --------------------------------------------------------

    def test_a_ticket_blocked_by_an_unmerged_ticket_starts_on_its_branch(self) -> None:
        parent = self.started_with_commit(10, "Slice one", "one.txt")
        self.issue(11, "Slice two", {10: "open"})
        out = self.start(11)
        self.assertEqual(out["BRANCH"], "feature/11-slice-two")
        self.assertEqual(out["PARENT"], parent["BRANCH"])
        self.assertEqual(out["PARENT_ISSUE"], "10")
        worktree = Path(out["WORKTREE"])
        self.assertTrue((worktree / "one.txt").exists())  # branched from the parent
        self.assertEqual((worktree / ".ai/feature/11-slice-two/parent").read_text(), "feature/10-slice-one\n")

    def test_an_independent_ticket_still_starts_from_the_base(self) -> None:
        self.started_with_commit(10, "Slice one", "one.txt")
        for number, blocked in [(11, {}), (12, {10: "closed"})]:
            with self.subTest(blocked=blocked):
                self.issue(number, f"Slice {number}", blocked)
                out = self.start(number)
                self.assertEqual(out["PARENT"], "")
                worktree = Path(out["WORKTREE"])
                self.assertFalse((worktree / "one.txt").exists())
                self.assertFalse(list((worktree / ".ai").glob("**/parent")))

    def test_a_ticket_blocked_by_an_unstarted_ticket_is_refused(self) -> None:
        self.issue(10, "Slice one")
        self.issue(11, "Slice two", {10: "open"})
        result = self.run_in(self.repo, "start.sh", "11")
        self.assertEqual(result.returncode, 66)
        self.assertIn("#10", result.stderr)
        self.assertNotIn("feature/11-slice-two", git(self.repo, "branch", "--list"))

    def test_a_ticket_blocked_by_two_unmerged_tickets_is_refused(self) -> None:
        self.started_with_commit(10, "Slice one", "one.txt")
        self.started_with_commit(12, "Slice three", "three.txt")
        self.issue(11, "Slice two", {10: "open", 12: "open"})
        result = self.run_in(self.repo, "start.sh", "11")
        self.assertEqual(result.returncode, 66)
        self.assertIn("one parent", result.stderr)

    def test_blockers_can_be_given_for_a_local_tracker_and_stacking_turned_off(self) -> None:
        parent = self.started_with_commit(10, "Slice one", "one.txt")
        self.issue(11, "Slice two")  # no native edge: the local ticket's Blocked by line says 10
        state = self.gh_state()
        del state["blocked_by"]
        self.gh_state(state)
        out = self.start(11, "--blocked-by", "10")
        self.assertEqual(out["PARENT"], parent["BRANCH"])
        self.issue(12, "Slice three", {10: "open"})
        flat = self.start(12, "--no-stack")
        self.assertEqual(flat["PARENT"], "")

    def test_without_the_dependencies_api_a_blocked_by_line_in_the_body_counts(self) -> None:
        parent = self.started_with_commit(10, "Slice one", "one.txt")
        self.issue(11, "Slice two")
        state = self.gh_state()
        del state["blocked_by"]  # the dependencies API fails
        state["issues"]["11"]["body"] = "Blocked by: #10\n\n## What\n"
        self.gh_state(state)
        out = self.start(11)
        self.assertEqual(out["PARENT"], parent["BRANCH"])

    def test_a_local_tracker_reads_the_ticket_file_and_never_calls_gh(self) -> None:
        self.local_tracker({"10-a": "# Slice one\n\nStatus: ready-for-agent\n",
                            "11-b": "# Slice two\n\nStatus: ready-for-agent\nBlocked by: 10\n",
                            "12-c": "# Slice three\n\nStatus: ready-for-agent\nBlocked by: 09\n",
                            "09-z": "# Done one\n\nStatus: closed\n"})
        first = self.start(10)
        self.assertEqual(first["BRANCH"], "feature/10-slice-one")
        self.commit(Path(first["WORKTREE"]), "feat: one", "one.txt")
        out = self.start(11)
        self.assertEqual(out["BRANCH"], "feature/11-slice-two")
        self.assertEqual(out["PARENT"], "feature/10-slice-one")
        self.assertTrue((Path(out["WORKTREE"]) / "one.txt").exists())
        self.assertEqual(self.start(12)["PARENT"], "")  # its blocker is closed
        self.assertEqual(self.gh_calls(), [])

    def test_a_reused_worktree_reports_its_parent(self) -> None:
        parent = self.started_with_commit(10, "Slice one", "one.txt")
        self.issue(11, "Slice two", {10: "open"})
        self.start(11)
        again = self.start(11)
        self.assertEqual(again["REUSED"], "yes")
        self.assertEqual(again["PARENT"], parent["BRANCH"])

    # --- the stacked PR ---------------------------------------------------------------------

    def body_file(self, text: str = "Closes #11\n\n## Why\n\nBecause.\n") -> Path:
        path = self.tmp / "body.md"
        path.write_text(text)
        return path

    def stacked_pair(self) -> tuple[dict[str, str], dict[str, str]]:
        """#10 started with a commit and its PR #50 open; #11 stacked on it with a commit."""
        parent = self.started_with_commit(10, "Slice one", "one.txt")
        self.pr(50, parent["BRANCH"], "main")
        child = self.started_with_commit(11, "Slice two", "two.txt", _10="open")
        return parent, child

    def test_a_stacked_pr_targets_its_parent_and_says_what_to_review_first(self) -> None:
        parent, child = self.stacked_pair()
        result = self.run_in(Path(child["WORKTREE"]), "stack.py", "pr-create", "--base", "main",
                             "--title", "feat: slice two", "--body-file", str(self.body_file()))
        self.assertEqual(result.returncode, 0, result.stderr)
        out = parse(result.stdout)
        self.assertEqual(out["BASE"], parent["BRANCH"])
        self.assertEqual(out["PARENT_PR"], "50")
        created = self.gh_state()["prs"][-1]
        self.assertEqual(created["baseRefName"], parent["BRANCH"])
        self.assertEqual(created["headRefName"], child["BRANCH"])
        self.assertEqual(out["URL"], created["url"])
        first = created["body"].split("\n\n", 1)[0]
        self.assertIn("Stacked on #50", first)
        self.assertIn("review #50 first", first)
        self.assertIn("Closes #11", created["body"])

    def test_a_stacked_pr_opened_from_the_main_checkout_still_targets_its_parent(self) -> None:
        parent, child = self.stacked_pair()
        result = self.run_in(self.repo, "stack.py", "pr-create", "--base", "main", "--branch", child["BRANCH"],
                             "--title", "feat: slice two", "--body-file", str(self.body_file()))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.gh_state()["prs"][-1]["baseRefName"], parent["BRANCH"])

    def test_an_unstacked_pr_targets_the_base_with_the_body_as_given(self) -> None:
        out = self.started_with_commit(10, "Slice one", "one.txt")
        result = self.run_in(Path(out["WORKTREE"]), "stack.py", "pr-create", "--base", "main", "--draft",
                             "--title", "feat: slice one", "--body-file", str(self.body_file("Closes #10\n")))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(parse(result.stdout)["BASE"], "main")
        created = self.gh_state()["prs"][-1]
        self.assertEqual((created["baseRefName"], created["body"], created["isDraft"]), ("main", "Closes #10\n", True))

    def test_a_stacked_pr_is_refused_when_the_parent_pr_is_not_open(self) -> None:
        parent, child = self.stacked_pair()
        state = self.gh_state()
        state["prs"][0]["state"] = "MERGED"
        self.gh_state(state)
        result = self.run_in(Path(child["WORKTREE"]), "stack.py", "pr-create", "--base", "main",
                             "--title", "feat: slice two", "--body-file", str(self.body_file()))
        self.assertEqual(result.returncode, 1)
        self.assertIn("MERGED", result.stderr)
        self.assertEqual(len(self.gh_state()["prs"]), 1)

    # --- a parent's new commits reach its children ------------------------------------------

    def test_a_parents_new_commits_are_merged_into_its_children_and_theirs(self) -> None:
        parent, child = self.stacked_pair()
        self.pr(51, child["BRANCH"], parent["BRANCH"])
        grandchild = self.started_with_commit(12, "Slice three", "three.txt", _11="open")
        self.assertEqual(grandchild["PARENT"], child["BRANCH"])
        child_tip = git(self.repo, "rev-parse", f"origin/{child['BRANCH']}").strip()
        self.commit(Path(parent["WORKTREE"]), "fix: review finding", "fix.txt")
        git(Path(parent["WORKTREE"]), "push", "-q", "origin", parent["BRANCH"])

        result = self.run_in(self.repo, "stack.py", "sync", parent["BRANCH"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"MERGED={child['BRANCH']}", result.stdout)
        self.assertIn(f"MERGED={grandchild['BRANCH']}", result.stdout)
        self.assertIn(f"PUSHED={child['BRANCH']}", result.stdout)
        for ticket in (child, grandchild):
            worktree = Path(ticket["WORKTREE"])
            self.assertTrue((worktree / "fix.txt").exists())
            parents = git(worktree, "log", "-1", "--format=%P").split()
            self.assertEqual(len(parents), 2)  # a merge commit, not a rebase
        # The pushed child only moved forward: its old tip is still in its history (no force-push).
        git(self.repo, "fetch", "-q", "origin")
        git(self.repo, "merge-base", "--is-ancestor", child_tip, f"origin/{child['BRANCH']}")

        again = self.run_in(self.repo, "stack.py", "sync", parent["BRANCH"])
        self.assertIn(f"UP_TO_DATE={child['BRANCH']}", again.stdout)

    def test_a_conflicting_merge_is_aborted_and_reported(self) -> None:
        parent, child = self.stacked_pair()
        self.commit(Path(child["WORKTREE"]), "feat: child edit", "one.txt")
        self.commit(Path(parent["WORKTREE"]), "fix: parent edit", "one.txt")
        git(Path(parent["WORKTREE"]), "push", "-q", "origin", parent["BRANCH"])
        result = self.run_in(Path(parent["WORKTREE"]), "stack.py", "sync")
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"CONFLICT={child['BRANCH']}", result.stdout)
        worktree = Path(child["WORKTREE"])
        self.assertEqual(git(worktree, "status", "--porcelain"), "")
        self.assertEqual((worktree / "one.txt").read_text(), "feat: child edit")

    def test_unpushed_parent_commits_are_not_published_through_its_children(self) -> None:
        parent, child = self.stacked_pair()
        self.commit(Path(parent["WORKTREE"]), "wip: not pushed yet", "wip.txt")
        result = self.run_in(self.repo, "stack.py", "sync", parent["BRANCH"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"UP_TO_DATE={child['BRANCH']}", result.stdout)
        self.assertFalse((Path(child["WORKTREE"]) / "wip.txt").exists())

    def test_a_child_with_uncommitted_changes_is_skipped(self) -> None:
        parent, child = self.stacked_pair()
        self.commit(Path(parent["WORKTREE"]), "fix: review finding", "fix.txt")
        (Path(child["WORKTREE"]) / "wip.txt").write_text("wip")
        result = self.run_in(self.repo, "stack.py", "sync", parent["BRANCH"])
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"SKIPPED={child['BRANCH']}", result.stdout)
        self.assertFalse((Path(child["WORKTREE"]) / "fix.txt").exists())

    # --- stacks and their merge order -------------------------------------------------------

    def test_list_shows_each_stack_and_its_top_down_merge_order(self) -> None:
        self.pr(50, "feature/10-a", "main")
        self.pr(51, "feature/11-b", "feature/10-a")
        self.pr(52, "feature/12-c", "feature/11-b")
        self.pr(53, "fix/13-alone", "main")  # not a stack
        self.pr(60, "feature/20-x", "main")
        self.pr(61, "feature/21-y", "feature/20-x")
        self.pr(70, "feature/30-old", "main", state="MERGED")
        self.pr(71, "feature/31-orphan", "feature/30-old")
        result = self.run_in(self.repo, "stack.py", "list", "--base", "main")
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertIn("STACKS=2", lines)
        self.assertIn("STACK=#50 <- #51 <- #52", lines)
        first = lines.index("STACK=#50 <- #51 <- #52")
        self.assertEqual(lines[first + 1:first + 4], [
            "MERGE=#52 feature/12-c into feature/11-b",
            "MERGE=#51 feature/11-b into feature/10-a",
            "MERGE=#50 feature/10-a into main",
        ])
        self.assertIn("STACK=#60 <- #61", lines)
        self.assertNotIn("#53", result.stdout)
        self.assertIn("ORPHAN=#71 feature/31-orphan targets feature/30-old, which has no open PR", lines)

    def test_list_flags_a_stacked_pr_that_github_retargeted_to_the_base(self) -> None:
        # The bottom was merged alone and its branch auto-deleted: GitHub moved #61 onto main.
        self.pr(60, "feature/20-x", "main", state="MERGED")
        self.pr(61, "feature/21-y", "main", body="Stacked on #60 (`feature/20-x`): review #60 first.\n\nCloses #21\n")
        self.pr(62, "feature/22-z", "main", body="Closes #22\n")
        result = self.run_in(self.repo, "stack.py", "list", "--base", "main")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("RETARGETED=#61 feature/21-y was stacked on #60, which is merged; it now targets main",
                      result.stdout.splitlines())
        self.assertNotIn("#62", result.stdout)

    def test_list_with_no_stacks(self) -> None:
        self.pr(53, "fix/13-alone", "main")
        result = self.run_in(self.repo, "stack.py", "list", "--base", "main")
        self.assertEqual(result.stdout.splitlines(), ["STACKS=0"])

    # --- after a collapse -------------------------------------------------------------------

    def collapsed(self, top_state: str = "MERGED") -> None:
        for n, title in [(10, "A"), (11, "B"), (12, "C")]:
            self.issue(n, title)
        self.pr(50, "feature/10-a", "main", state="MERGED", created="2026-11-02T10:00:00Z",
                merged="2026-11-20T12:00:00Z")
        self.pr(51, "feature/11-b", "feature/10-a", state="MERGED", created="2026-11-03T10:00:00Z",
                merged="2026-11-20T11:00:00Z")
        self.pr(52, "feature/12-c", "feature/11-b", state=top_state, created="2026-11-04T10:00:00Z",
                merged="2026-11-20T10:00:00Z" if top_state == "MERGED" else None)
        self.pr(53, "fix/13-other", "main", state="MERGED")

    def closed_issues(self) -> list[str]:
        return [call[2] for call in self.gh_calls() if call[:2] == ["issue", "close"]]

    def test_close_closes_the_child_issues_once_the_bottom_pr_is_merged(self) -> None:
        self.collapsed()
        result = self.run_in(self.repo, "stack.py", "close", "feature/10-a", "--base", "main")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sorted(self.closed_issues()), ["11", "12"])  # #10 closes with its own PR
        self.assertIn("CLOSED=#11", result.stdout)
        self.assertIn("CLOSED=#12", result.stdout)
        close = next(c for c in self.gh_calls() if c[:3] == ["issue", "close", "11"])
        self.assertIn("#50", close[close.index("--comment") + 1])

    def test_close_leaves_a_child_whose_pr_is_still_open(self) -> None:
        self.collapsed(top_state="OPEN")
        result = self.run_in(self.repo, "stack.py", "close", "50", "--base", "main")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.closed_issues(), ["11"])
        self.assertIn("NOT_MERGED=#52", result.stdout)

    def test_close_ignores_prs_merged_outside_this_collapse(self) -> None:
        self.collapsed()
        self.issue(14, "Old")
        self.issue(15, "Late")
        # An old PR from an earlier branch of the same name, merged before this stack existed.
        self.pr(40, "feature/14-old", "feature/10-a", state="MERGED", created="2026-10-01T10:00:00Z",
                merged="2026-10-02T10:00:00Z")
        # Merged into the bottom's branch after the bottom went into main: it never reached main.
        self.pr(55, "feature/15-late", "feature/10-a", state="MERGED", created="2026-11-05T10:00:00Z",
                merged="2026-11-21T10:00:00Z")
        result = self.run_in(self.repo, "stack.py", "close", "feature/10-a", "--base", "main")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sorted(self.closed_issues()), ["11", "12"])

    def local_tracker(self, tickets: dict[str, str]) -> dict[str, Path]:
        """Config tracker local plus ticket files {"NN-slug": text}; returns their paths."""
        (self.repo / "docs/agents").mkdir(parents=True, exist_ok=True)
        (self.repo / "docs/agents/ai.json").write_text('{"tracker": "local"}')
        paths = {}
        for name, text in tickets.items():
            path = self.repo / f".scratch/checkout/issues/{name}.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            paths[name] = path
        return paths

    def test_close_with_a_local_tracker_closes_the_ticket_files(self) -> None:
        self.collapsed()
        files = self.local_tracker({
            "11-b": "# B\n\nStatus: ready-for-agent\n\nWhat.\n",
            "12-c": "# C\n\nStatus: ready-for-agent\n\n## Comments\n\n- earlier note\n",
        })
        result = self.run_in(self.repo, "stack.py", "close", "feature/10-a", "--base", "main")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.closed_issues(), [])  # never gh for a local ticket
        self.assertIn("CLOSED=#11", result.stdout)
        for name in ("11-b", "12-c"):
            text = files[name].read_text()
            self.assertIn("Status: closed\n", text)
            self.assertNotIn("ready-for-agent", text)
            comments = text.split("## Comments", 1)[1]
            self.assertIn("#50", comments)
        self.assertIn("- earlier note", files["12-c"].read_text())

    def test_close_is_a_no_op_for_a_merged_pr_that_is_not_a_stack_bottom(self) -> None:
        self.collapsed()
        for ref in ("fix/13-other", "feature/11-b"):  # no PRs stacked on it; merged into its parent
            with self.subTest(ref=ref):
                result = self.run_in(self.repo, "stack.py", "close", ref, "--base", "main")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.closed_issues(), [])

    def test_close_refuses_before_the_bottom_pr_is_merged_into_the_base(self) -> None:
        self.collapsed()
        state = self.gh_state()
        state["prs"][0]["state"] = "OPEN"
        self.gh_state(state)
        result = self.run_in(self.repo, "stack.py", "close", "feature/10-a", "--base", "main")
        self.assertEqual(result.returncode, 1)
        self.assertIn("not merged into main", result.stderr)
        self.assertEqual(self.closed_issues(), [])

    # --- clean-up -----------------------------------------------------------------------------

    def test_ship_keeps_a_branch_that_open_prs_are_stacked_on(self) -> None:
        parent, child = self.stacked_pair()
        state = self.gh_state()
        state["prs"][0]["state"] = "MERGED"  # merged alone, before the PR stacked on it
        self.gh_state(state)
        self.pr(51, child["BRANCH"], parent["BRANCH"])
        result = self.run_in(self.repo, "ship.sh", "--skip-learn", parent["BRANCH"])
        self.assertEqual(result.returncode, 1)
        self.assertIn("#51", result.stderr)
        self.assertTrue(Path(parent["WORKTREE"]).exists())
        self.assertIn(parent["BRANCH"], git(self.repo, "ls-remote", "--heads", "origin"))

    def test_ship_keeps_the_branch_when_it_cannot_tell_whether_prs_are_stacked_on_it(self) -> None:
        parent = self.started_with_commit(10, "Slice one", "one.txt")
        self.pr(50, parent["BRANCH"], "main", state="MERGED")
        self.env["FAKE_GH_FAIL"] = "pr list"
        result = self.run_in(self.repo, "ship.sh", "--skip-learn", parent["BRANCH"])
        self.assertEqual(result.returncode, 1)
        self.assertIn("could not check", result.stderr)
        self.assertTrue(Path(parent["WORKTREE"]).exists())
        self.assertIn(parent["BRANCH"], git(self.repo, "ls-remote", "--heads", "origin"))


if __name__ == "__main__":
    unittest.main()
