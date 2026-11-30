#!/usr/bin/env python3
"""Stacked PRs: a ticket branch started on an unmerged parent branch (start.sh records the parent
in .ai/<branch>/parent) and its PR stacked on the parent's PR. Stacks are merged all at once
(collapse), top-down, by a human. Nothing here merges a PR, rebases or force-pushes.

Usage:
  stack.py pr-create --base B --title T --body-file F [--draft] [--branch X]
  stack.py sync [X]
  stack.py list --base B
  stack.py close <bottom PR# | bottom branch> --base B
  stack.py stacked-on <branch>
  stack.py parent-for <ticket> [--blocked-by "a,b"]
  stack.py parent <branch> [--set P]

pr-create opens the PR for branch X (default: the current branch) with `gh pr create`. A stacked
branch's PR targets its parent branch, and its body starts with a line naming the parent's PR
and saying to review that one first; the parent's PR must be open. Any other PR targets B with
the body as given. Prints URL, BASE, PARENT and PARENT_PR.

sync brings branch X's (default: the current branch) pushed commits, such as review fixes, into
every branch stacked on it, and theirs in turn: in each child's worktree (found through its
.ai/<child>/parent) it merges origin/X (after a fetch; X's unpushed commits stay out) with a
normal merge commit (never a rebase) and pushes the child with a plain push when it is on origin
(a child not on origin passes nothing on to its own children). Prints one line per child: MERGED=<child> or
UP_TO_DATE=<child>, PUSHED=<child>, and CONFLICT=<child> (the merge is aborted, the child left as
it was) or SKIPPED=<child> (uncommitted changes); those two exit 1.

list prints the open stacks (an open PR into B with open PRs stacked on it) from `gh pr list`:
STACKS=<count>, then per stack STACK=#<bottom> <- #<next> <- ... and its collapse order, one
MERGE=#<pr> <head> into <its base> line per PR, children into their parents from the top down,
the bottom PR into B last. ORPHAN=#<pr> ... names an open PR whose base branch has no open PR
(its parent was merged alone: a restack, not supported yet). RETARGETED=#<pr> ... names an open PR into B
whose body says it was stacked on a PR that is now merged: the parent was merged alone and,
with GitHub's "automatically delete head branches" on, GitHub moved the PR onto B silently. Its
diff against B now holds only its own commits if the parent was merged with a merge commit; after
a squash merge it also shows the parent's commits again (a restack, not supported yet).

close runs after any merged PR's clean-up and acts after a collapse, once a stack's bottom PR
is merged into B: GitHub closes issues only on merges into the default branch, so it closes the
issue (from the branch name, <type>/<n>-...) of every PR merged up the stack into the bottom
one: each created after the PR it was stacked on and merged before the bottom PR, so old PRs
from a reused branch name and PRs merged after the bottom are left alone. Prints
CLOSED=#<issue> per issue, ALREADY_CLOSED=#<issue>, and NOT_MERGED=#<pr> for a stacked PR still
open (its issue stays open). A PR merged into another branch than B is no stack bottom:
STACK_BOTTOM=no, exit 0. Refuses (exit 1) while the PR is not merged.

stacked-on prints STACKED=#<pr> <head> for each open PR whose base is the branch (none: no
output). Exit 1 when gh can't tell, so a caller deleting the branch can fail closed (ship.sh).

parent-for decides where a new ticket branch starts (start.sh): its open blockers (tracker.py:
native blocked-by edges or a `Blocked by:` line; --blocked-by gives them instead) and their
branches (<type>/<n>-..., local or on origin). Prints PARENT (the one open blocker's branch, or
empty: start from the base) and PARENT_ISSUE. Exit 66 when an open blocker has no branch yet,
or more than one open blocker has one (a branch stacks on one parent).

parent prints PARENT and PARENT_ISSUE recorded in branch's run state (in its worktree); --set P
records P there first.

Exit 2 on bad usage, 1 when git or gh fails, the parent's PR is not open, a child could not be
synced, or the stack is not collapsed.
"""

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runstate  # noqa: E402
import tracker  # noqa: E402


class Failure(Exception):
    pass


def run(*cmd: str, cwd: Path | None = None) -> str:
    result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if result.returncode != 0:
        raise Failure(f"{' '.join(cmd[:3])} failed: {result.stderr.strip() or result.stdout.strip()}")
    return result.stdout


def git(*args: str, cwd: Path | None = None) -> str:
    return run("git", *args, cwd=cwd).strip()


def gh_json(*args: str) -> object:
    return json.loads(run("gh", *args) or "null")


def parent_of(worktree: Path, branch: str) -> str | None:
    return runstate.parent(runstate.state_dir(worktree, branch))


def pr_of(branch: str) -> dict | None:
    """The newest PR whose head is branch, None when there is none."""
    try:
        return gh_json("pr", "view", branch, "--json", "number,url,state,baseRefName")  # type: ignore[return-value]
    except Failure:
        return None


def worktrees() -> dict[str, Path]:
    """Every branch checked out in a worktree of this repository, with the worktree's path."""
    found, path = {}, None
    for line in git("worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            path = Path(line[len("worktree "):])
        elif line.startswith("branch refs/heads/") and path is not None:
            found[line[len("branch refs/heads/"):]] = path
    return found


def children(branch: str, trees: dict[str, Path]) -> list[str]:
    """The branches stacked on branch that have a worktree here."""
    return sorted(b for b, path in trees.items() if parent_of(path, b) == branch)


def succeeds(*cmd: str, cwd: Path) -> bool:
    return subprocess.run(cmd, cwd=cwd, capture_output=True).returncode == 0


def sync_child(parent: str, child: str, path: Path) -> bool:
    """Merge origin's copy of parent into child; False when it could not. Only pushed commits are
    merged, so a parent's unpushed work never reaches origin through its children."""
    if git("status", "--porcelain", cwd=path):
        print(f"SKIPPED={child} uncommitted changes in {path}")
        return False
    ref = f"refs/remotes/origin/{parent}"
    if (not succeeds("git", "show-ref", "--verify", "--quiet", ref, cwd=path)
            or succeeds("git", "merge-base", "--is-ancestor", ref, "HEAD", cwd=path)):
        print(f"UP_TO_DATE={child}")
        return True
    if not succeeds("git", "merge", "--no-edit", "--no-ff", ref, cwd=path):
        succeeds("git", "merge", "--abort", cwd=path)
        print(f"CONFLICT={child} merging origin/{parent}; merge it by hand in {path}")
        return False
    print(f"MERGED={child}")
    if succeeds("git", "show-ref", "--verify", "--quiet", f"refs/remotes/origin/{child}", cwd=path):
        git("push", "--quiet", "origin", child, cwd=path)
        print(f"PUSHED={child}")
    return True


def cmd_sync(args: argparse.Namespace) -> int:
    branch = args.branch or git("branch", "--show-current")
    git("fetch", "--quiet", "origin")
    trees = worktrees()
    ok, todo = True, [branch]
    while todo:  # breadth first: a child is merged (and pushed) before its own children
        node = todo.pop(0)
        for child in children(node, trees):
            if sync_child(node, child, trees[child]):
                todo.append(child)
            else:
                ok = False
    return 0 if ok else 1


def prs(state: str) -> list[dict]:
    return gh_json("pr", "list", "--state", state, "--limit", "10000",  # type: ignore[return-value]
                   "--json", "number,headRefName,baseRefName,state,body")


def stacked_on(head: str, pulls: list[dict]) -> list[dict]:
    return sorted((p for p in pulls if p["baseRefName"] == head), key=lambda p: p["number"])


def with_descendants(pr: dict, pulls: list[dict]) -> list[dict]:
    """pr and every PR stacked on it, parents before children."""
    found = [pr]
    for child in stacked_on(pr["headRefName"], pulls):
        found += with_descendants(child, pulls)
    return found


STACKED_ON = re.compile(r"\AStacked on #(\d+)")  # the first line pr-create writes


def retargeted(pr: dict, base: str) -> str | None:
    """The merged PR this open PR into base was stacked on, when GitHub moved it onto base (the
    parent was merged alone and its branch deleted); None otherwise."""
    match = STACKED_ON.match(pr.get("body") or "")
    if pr["baseRefName"] != base or not match:
        return None
    try:
        parent = gh_json("pr", "view", match.group(1), "--json", "state")
    except Failure:
        return None
    return match.group(1) if isinstance(parent, dict) and parent.get("state") == "MERGED" else None


def merge_order(pr: dict, pulls: list[dict]) -> list[dict]:
    """The collapse order: children into their parents from the top down, pr itself last."""
    order = []
    for child in stacked_on(pr["headRefName"], pulls):
        order += merge_order(child, pulls)
    return order + [pr]


def cmd_list(args: argparse.Namespace) -> int:
    pulls = prs("open")
    heads = {p["headRefName"] for p in pulls}
    roots = [p for p in sorted(pulls, key=lambda p: p["number"])
             if p["baseRefName"] == args.base and stacked_on(p["headRefName"], pulls)]
    print(f"STACKS={len(roots)}")
    for root in roots:
        print("STACK=" + " <- ".join(f"#{p['number']}" for p in with_descendants(root, pulls)))
        for p in merge_order(root, pulls):
            print(f"MERGE=#{p['number']} {p['headRefName']} into {p['baseRefName']}")
    for p in sorted(pulls, key=lambda p: p["number"]):
        if p["baseRefName"] != args.base and p["baseRefName"] not in heads:
            print(f"ORPHAN=#{p['number']} {p['headRefName']} targets {p['baseRefName']}, which has no open PR")
        elif (merged := retargeted(p, args.base)) is not None:
            print(f"RETARGETED=#{p['number']} {p['headRefName']} was stacked on #{merged}, which is merged; "
                  f"it now targets {args.base}")
    return 0


PR_FIELDS = "number,headRefName,baseRefName,state,createdAt,mergedAt"


def merged_into_stack(bottom: dict) -> list[dict]:
    """The merged PRs stacked above bottom that reached the base with it: each one created after
    the PR it is stacked on (not an old PR from a reused branch name) and merged before bottom."""
    found, todo = [], [bottom]
    while todo:
        node = todo.pop(0)
        for p in gh_json("pr", "list", "--state", "merged", "--base", node["headRefName"],  # type: ignore[union-attr]
                         "--limit", "10000", "--json", PR_FIELDS):
            if (p.get("createdAt") or "") >= (node.get("createdAt") or "") \
                    and (p.get("mergedAt") or "~") <= (bottom.get("mergedAt") or ""):
                found.append(p)
                todo.append(p)
    return sorted(found, key=lambda p: p["number"])


def cmd_close(args: argparse.Namespace) -> int:
    bottom = gh_json("pr", "view", args.bottom, "--json", PR_FIELDS)
    if not isinstance(bottom, dict) or bottom.get("state") != "MERGED":
        raise Failure(f"PR {args.bottom} is not merged into {args.base}; merge the stack first (collapse)")
    if bottom.get("baseRefName") != args.base:
        print(f"STACK_BOTTOM=no: #{bottom['number']} was merged into {bottom.get('baseRefName')}")
        return 0
    above = merged_into_stack(bottom)
    for node in [bottom, *above]:
        for p in open_prs_on(node["headRefName"]):
            print(f"NOT_MERGED=#{p['number']} {p['headRefName']} is still open; its issue stays open")
    for p in above:
        issue = runstate.issue_of(p["headRefName"])
        if issue is None:
            continue
        comment = (f"Merged into {args.base} with #{bottom['number']} (stacked PRs merged together): "
                   f"#{p['number']} went into `{p['baseRefName']}`.")
        print(f"CLOSED=#{issue}" if tracker.close(issue, comment) else f"ALREADY_CLOSED=#{issue}")
    return 0


def branches_of(issue: str) -> list[str]:
    """The branches of a ticket, local or on origin (as fetched)."""
    refs = git("for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes/origin").splitlines()
    names = {re.sub(r"^refs/(heads|remotes/origin)/", "", r) for r in refs}
    return sorted(n for n in names if n != "HEAD" and runstate.issue_of(n) == str(int(issue)))


def cmd_parent_for(args: argparse.Namespace) -> int:
    if args.blocked_by is not None:
        blockers = [str(int(n)) for n in args.blocked_by.split(",") if n.strip()]
    else:
        try:
            blockers = tracker.open_blockers(args.issue)
        except (tracker.TrackerError, ValueError, KeyError) as err:
            print(f"stack.py: warning: could not read what blocks #{args.issue} ({err}); not stacking",
                  file=sys.stderr)
            blockers = []
    parents, unstarted = [], []
    if blockers:
        git("fetch", "--quiet", "origin")
    for n in blockers:
        found = branches_of(n)
        if len(found) > 1:
            print(f"stack.py: #{n} has more than one branch ({', '.join(found)}); remove the stale one",
                  file=sys.stderr)
            return 66
        (parents.extend(found) if found else unstarted.append(f"#{n}"))
    if unstarted:
        print(f"stack.py: #{args.issue} is blocked by {', '.join(unstarted)}, which has no branch yet; "
              "start or finish that first (or --no-stack when the blocker is not code)", file=sys.stderr)
        return 66
    if len(parents) > 1:
        print(f"stack.py: #{args.issue} is blocked by several unmerged tickets ({', '.join(parents)}); a "
              "branch stacks on one parent, so merge all but one first (or --no-stack)", file=sys.stderr)
        return 66
    print_parent(parents[0] if parents else None)
    return 0


def print_parent(parent: str | None) -> None:
    print(f"PARENT={parent or ''}\nPARENT_ISSUE={(runstate.issue_of(parent) if parent else '') or ''}")


def cmd_parent(args: argparse.Namespace) -> int:
    worktree = worktrees().get(args.branch)
    if worktree is None:
        raise Failure(f"{args.branch} has no worktree")
    state = runstate.state_dir(worktree, args.branch)
    if args.set:
        state.mkdir(parents=True, exist_ok=True)
        (state / runstate.PARENT).write_text(args.set + "\n")
    print_parent(runstate.parent(state))
    return 0


def open_prs_on(branch: str) -> list[dict]:
    """The open PRs whose base is branch; Failure when gh can't tell."""
    found = gh_json("pr", "list", "--state", "open", "--base", branch, "--json", "number,headRefName")
    if not isinstance(found, list):
        raise Failure(f"gh pr list gave no list for the PRs stacked on {branch}")
    return sorted(found, key=lambda p: p["number"])


def cmd_stacked_on(args: argparse.Namespace) -> int:
    for p in open_prs_on(args.branch):
        print(f"STACKED=#{p['number']} {p['headRefName']}")
    return 0


def cmd_pr_create(args: argparse.Namespace) -> int:
    branch = args.branch or git("branch", "--show-current")
    worktree = worktrees().get(branch)
    parent = parent_of(worktree, branch) if worktree else None
    body = Path(args.body_file).read_text()
    base, parent_pr = args.base, ""
    if parent:
        pr = pr_of(parent)
        if pr is None or pr.get("state") != "OPEN":
            state = pr.get("state") if pr else "missing"
            raise Failure(f"{branch} is stacked on {parent}, whose PR is {state}, not OPEN; open the "
                          "parent's PR first (a merged parent needs a restack, not supported yet)")
        base, parent_pr = parent, str(pr["number"])
        body = (f"Stacked on #{parent_pr} (`{parent}`): review #{parent_pr} first. Merge the stack "
                f"together, top-down (collapse; `/ai:next` shows the order).\n\n{body}")
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as tmp:
        tmp.write(body)
    cmd = ["pr", "create", "--base", base, "--head", branch, "--title", args.title, "--body-file", tmp.name]
    if args.draft:
        cmd.append("--draft")
    try:
        url = run("gh", *cmd).strip().splitlines()[-1]
    finally:
        Path(tmp.name).unlink()
    print(f"URL={url}\nBASE={base}\nPARENT={parent or ''}\nPARENT_PR={parent_pr}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="stack.py", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    create = sub.add_parser("pr-create")
    create.add_argument("--base", required=True)
    create.add_argument("--title", required=True)
    create.add_argument("--body-file", required=True)
    create.add_argument("--draft", action="store_true")
    create.add_argument("--branch")
    sync = sub.add_parser("sync")
    sync.add_argument("branch", nargs="?")
    listing = sub.add_parser("list")
    listing.add_argument("--base", required=True)
    close = sub.add_parser("close")
    close.add_argument("bottom")
    close.add_argument("--base", required=True)
    stacked = sub.add_parser("stacked-on")
    stacked.add_argument("branch")
    parent_for = sub.add_parser("parent-for")
    parent_for.add_argument("issue")
    parent_for.add_argument("--blocked-by")
    parent_cmd = sub.add_parser("parent")
    parent_cmd.add_argument("branch")
    parent_cmd.add_argument("--set")
    args = parser.parse_args()
    commands = {"pr-create": cmd_pr_create, "sync": cmd_sync, "list": cmd_list, "close": cmd_close,
                "stacked-on": cmd_stacked_on, "parent-for": cmd_parent_for, "parent": cmd_parent}
    try:
        return commands[args.cmd](args)
    except (Failure, tracker.TrackerError, OSError, ValueError) as err:
        print(f"stack.py: {err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
