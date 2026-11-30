#!/usr/bin/env bash
# Create (or reuse) the worktree and branch for a ticket.
#
# Usage: start.sh [--type feature|fix|chore] [--base main] [--copy "a b"] [--setup "cmd"]
#                 [--blocked-by "a,b" | --no-stack] <issue# | description>
#        start.sh --rename <issue#>   (run inside the worktree)
#
# Prints KEY=value lines (BRANCH, WORKTREE, ISSUE, TITLE, REUSED, PARENT, PARENT_ISSUE) for the
# caller to read.
#
# Tracker: GitHub Issues through gh, or with `tracker: local` in the project config the ticket's
# markdown file (title from its `# ` heading, no labels, no assignee; never gh).
#
# Stacking (`stack.py parent-for`): a new worktree for an issue branches from origin/<base>,
# unless the issue has an open blocker (native blocked-by edges, a `Blocked by:` line, or
# --blocked-by) whose branch exists. Then it branches from that unmerged parent branch, PARENT
# and PARENT_ISSUE name it, and the parent is recorded in the run state (`stack.py parent --set`).
# Refused (exit 66) when an open blocker has no branch yet or more than one open blocker has one.
# --no-stack ignores blockers (for a blocker that is not code). A reused worktree reports the
# parent from its run state.
# --rename turns the current branch into the issue's branch in place (used when /ai:implement
# splits an issue and continues with the first sub-issue): it renames the branch, moves
# .ai/<old>/ to .ai/<new>/, keeps the worktree and also prints RENAMED_FROM. It refuses on the
# base or a protected branch, when the branch has commits beyond origin/<base>, or when the new
# branch name is taken.
# Branch: <type>/<issue#>-<slug> (or <type>/<slug> without an issue).
# Worktree: <repo>/.claude/worktrees/<branch with / replaced by ->, based on origin/<base>.
set -euo pipefail

type="" base="main" copy="" setup="" rename="" stack="yes" blocked_by=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --type) type="$2"; shift 2 ;;
    --base) base="$2"; shift 2 ;;
    --copy) copy="$2"; shift 2 ;;
    --setup) setup="$2"; shift 2 ;;
    --rename) rename="yes"; shift ;;
    --no-stack) stack="no"; shift ;;
    --blocked-by) blocked_by=(--blocked-by "$2"); shift 2 ;;
    --) shift; break ;;
    -*) echo "start.sh: unknown option $1" >&2; exit 64 ;;
    *) break ;;
  esac
done
task="${*:-}"
[[ -n "$task" ]] || { echo "start.sh: give an issue number or a description" >&2; exit 64; }

# The main checkout, also when called from inside another worktree.
root="$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")"
scripts="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
kind="$(cd "$root" && python3 "$scripts/config.py" get tracker 2>/dev/null || true)"
[[ "$kind" == local ]] || kind="github"

# Assign the issue to me (GitHub only: a local ticket has no assignee).
assign() {
  [[ "$kind" == github ]] || return 0
  (cd "$root" && gh issue edit "$1" --add-assignee @me >/dev/null 2>&1) \
    || echo "start.sh: warning: could not assign issue #$1" >&2
}

issue="" title="$task"
if [[ "$task" =~ ^#?([0-9]+)$ ]]; then
  issue="${BASH_REMATCH[1]}"
  if [[ "$kind" == local ]]; then
    title="$(cd "$root" && python3 "$scripts/tracker.py" title "$issue")" \
      || { echo "start.sh: could not read the local ticket $issue" >&2; exit 1; }
    labels=""
  else
    json="$(cd "$root" && gh issue view "$issue" --json title,labels)" \
      || { echo "start.sh: could not read issue #$issue with gh" >&2; exit 1; }
    title="$(jq -r .title <<<"$json")"
    labels="$(jq -r '.labels[].name | ascii_downcase' <<<"$json")"
  fi
  if grep -qx epic <<<"$labels"; then
    echo "start.sh: #$issue is an epic; start one of its child issues instead" >&2; exit 65
  fi
  if [[ -z "$type" ]]; then
    if grep -qx bug <<<"$labels"; then type="fix"
    elif grep -qxE 'chore|spike|documentation|docs' <<<"$labels"; then type="chore"
    else type="feature"; fi
  fi
fi
type="${type:-feature}"
[[ "$type" =~ ^(feature|fix|chore)$ ]] || { echo "start.sh: --type must be feature, fix or chore" >&2; exit 64; }

# Slug: lower case, words joined by -, at most five words and 40 characters.
slug="$(tr '[:upper:]' '[:lower:]' <<<"$title" | sed -E 's/[^a-z0-9]+/ /g' | awk '{for (i = 1; i <= NF && i <= 5; i++) printf "%s%s", (i > 1 ? "-" : ""), $i}')"
slug="${slug:0:40}"; slug="${slug%-}"
[[ -n "$slug" ]] || slug="work"
branch="$type/${issue:+$issue-}$slug"
worktree="$root/.claude/worktrees/${branch//\//-}"

if [[ -n "$rename" ]]; then
  [[ -n "$issue" ]] || { echo "start.sh: --rename needs an issue number" >&2; exit 64; }
  current="$(git branch --show-current)"
  [[ -n "$current" ]] || { echo "start.sh: run --rename on a branch, inside its worktree" >&2; exit 1; }
  here="$(git rev-parse --show-toplevel)"
  if [[ "$current" != "$branch" ]]; then
    if [[ "$current" == "$base" ]] || grep -qxF "$current" <<<"$(tr ',' '\n' <<<"${AI_PROTECTED_BRANCHES:-main,master}")"; then
      echo "start.sh: refusing to rename $current: it is the base or a protected branch" >&2; exit 1
    fi
    git fetch --quiet origin "$base"
    ahead="$(git rev-list --count "origin/$base..HEAD")"
    if [[ "$ahead" != 0 ]]; then
      echo "start.sh: $current has $ahead commit(s) beyond origin/$base; not renaming" >&2; exit 1
    fi
    if git show-ref --verify --quiet "refs/heads/$branch"; then
      echo "start.sh: branch $branch already exists; not renaming" >&2; exit 1
    fi
    # Make sure the state dir can move before the branch is renamed, so a failure leaves both as they were.
    move=""
    if [[ -d "$here/.ai/$current" ]]; then
      if [[ -e "$here/.ai/$branch" ]]; then
        echo "start.sh: .ai/$branch already exists; not renaming (move or remove it first)" >&2; exit 1
      fi
      mkdir -p "$(dirname "$here/.ai/$branch")" \
        || { echo "start.sh: cannot create .ai/$(dirname "$branch"); not renaming" >&2; exit 1; }
      move="yes"
    fi
    git branch -m "$current" "$branch"
    if [[ -n "$move" ]] && ! mv "$here/.ai/$current" "$here/.ai/$branch"; then
      git branch -m "$branch" "$current"
      echo "start.sh: could not move .ai/$current to .ai/$branch; branch name restored" >&2; exit 1
    fi
  fi
  assign "$issue"
  printf 'BRANCH=%s\nWORKTREE=%s\nISSUE=%s\nTITLE=%s\nREUSED=yes\nRENAMED_FROM=%s\n' \
    "$branch" "$here" "$issue" "$title" "$current"
  exit 0
fi

[[ ${#blocked_by[@]} -eq 0 || "${blocked_by[1]}" =~ ^[0-9]+(,[0-9]+)*$ ]] \
  || { echo "start.sh: --blocked-by must be comma-separated issue numbers" >&2; exit 64; }

stack_py() { (cd "$root" && python3 "$scripts/stack.py" "$@"); }

# Reuse a worktree that already has this branch checked out.
existing="$(git -C "$root" worktree list --porcelain | awk -v ref="refs/heads/$branch" '
  /^worktree / { path = substr($0, 10) } $0 == "branch " ref { print path }')"
reused="no" stacking="$(printf 'PARENT=\nPARENT_ISSUE=')"
if [[ -n "$existing" ]]; then
  worktree="$existing"; reused="yes"
  stacking="$(stack_py parent "$branch")"
else
  git -C "$root" fetch --quiet origin "$base"
  mkdir -p "$(dirname "$worktree")"
  if git -C "$root" show-ref --verify --quiet "refs/heads/$branch"; then
    git -C "$root" worktree add --quiet "$worktree" "$branch"
  else
    from="origin/$base" parent=""
    if [[ -n "$issue" && "$stack" == yes ]]; then
      stacking="$(stack_py parent-for "$issue" ${blocked_by[@]+"${blocked_by[@]}"})" || exit $?
      parent="$(sed -n 's/^PARENT=//p' <<<"$stacking")"
      if [[ -n "$parent" ]]; then
        from="$parent"
        ! git -C "$root" show-ref --verify --quiet "refs/remotes/origin/$parent" || from="origin/$parent"
      fi
    fi
    git -C "$root" worktree add --quiet --no-track -b "$branch" "$worktree" "$from"
    [[ -z "$parent" ]] || stacking="$(stack_py parent "$branch" --set "$parent")"
  fi
  for f in $copy; do
    if [[ -e "$root/$f" && ! -e "$worktree/$f" ]]; then
      mkdir -p "$(dirname "$worktree/$f")"; cp -p "$root/$f" "$worktree/$f"
    fi
  done
  if [[ -n "$setup" ]]; then
    (cd "$worktree" && bash -c "$setup") >&2 || echo "start.sh: setup command failed: $setup" >&2
  fi
fi

git -C "$root" check-ignore -q "$worktree" \
  || echo "start.sh: warning: .claude/worktrees/ is not git-ignored in $root" >&2
[[ -z "$issue" ]] || assign "$issue"

printf 'BRANCH=%s\nWORKTREE=%s\nISSUE=%s\nTITLE=%s\nREUSED=%s\n%s\n' \
  "$branch" "$worktree" "$issue" "$title" "$reused" "$stacking"
