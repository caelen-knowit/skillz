#!/usr/bin/env bash
# Clean up after a ticket's PR is merged: remove its worktree, delete the local and remote
# branch, prune, and fast-forward the local base branch. Before that, the ticket's run state
# (.ai/<branch>/, in the worktree or the main checkout) becomes one sanitised run-metrics record
# appended to <main checkout>/.ai/metrics.jsonl (metrics.py write; prints METRICS= and RUN_STATS=),
# and is then deleted with its raw guardrail and decision logs (REMOVED_RUN_STATE=).
#
# Usage: ship.sh [--base main] [--force] [--skip-learn] <branch>
#
# The run state is LEARN's input, so it is kept until LEARN ran: with run state and no
# `learn done` event in its notes.md, ship.sh refuses (run /ai:retro first) unless --skip-learn.
# The metrics record merges every state dir it finds (worktree and main checkout). After writing
# it, the PR body's "Run stats" line is set to the record's line (metrics.py update-pr; prints
# PR_BODY=), so the PR shows what was stored.
#
# Refuses a protected branch (AI_PROTECTED_BRANCHES, default main,master, and the base).
# Refuses when the worktree has uncommitted changes, or when gh does not report the branch's PR
# as MERGED (squash merges leave no merge commit to check), or while open PRs are stacked on the
# branch (they would lose their base; merge them into it first). --force skips these checks.
set -euo pipefail

base="main" force="no" skip_learn="no"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --base) base="$2"; shift 2 ;;
    --force) force="yes"; shift ;;
    --skip-learn) skip_learn="yes"; shift ;;
    --) shift; break ;;
    -*) echo "ship.sh: unknown option $1" >&2; exit 64 ;;
    *) break ;;
  esac
done
branch="${1:-}"
[[ -n "$branch" ]] || { echo "ship.sh: give the branch to clean up" >&2; exit 64; }
# Protected branches: AI_PROTECTED_BRANCHES (comma-separated), default main,master; the base too.
IFS=',' read -ra protected <<<"${AI_PROTECTED_BRANCHES:-main,master}"
for p in "$base" ${protected[@]+"${protected[@]}"}; do
  [[ "$branch" != "${p// /}" ]] || { echo "ship.sh: refusing to clean up protected branch $branch" >&2; exit 1; }
done

root="$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")"
worktree="$(git -C "$root" worktree list --porcelain | awk -v ref="refs/heads/$branch" '
  /^worktree / { path = substr($0, 10) } $0 == "branch " ref { print path }')"
[[ "$worktree" != "$root" ]] || { echo "ship.sh: $branch is checked out in the main checkout" >&2; exit 1; }

if [[ "$force" == "no" ]]; then
  if [[ -n "$worktree" && -n "$(git -C "$worktree" status --porcelain)" ]]; then
    echo "ship.sh: $worktree has uncommitted changes; commit or discard them, or use --force" >&2; exit 1
  fi
  state="$(cd "$root" && gh pr view "$branch" --json state -q .state 2>/dev/null || true)"
  [[ "$state" == "MERGED" ]] \
    || { echo "ship.sh: the PR for $branch is ${state:-not found}, not MERGED; use --force to clean up anyway" >&2; exit 1; }
  # Stacked PRs that still target this branch would lose their base: merge them first (collapse).
  # Fail closed: when gh can't tell, keep the branch.
  stacked="$(cd "$root" && python3 "$(dirname "${BASH_SOURCE[0]}")/stack.py" stacked-on "$branch")" \
    || { echo "ship.sh: could not check whether open PRs are stacked on $branch; not cleaning up (use --force to clean up anyway)" >&2; exit 1; }
  stacked="$(sed -n 's/^STACKED=//p' <<<"$stacked" | tr '\n' ' ')"
  [[ -z "$stacked" ]] \
    || { echo "ship.sh: open PRs are stacked on $branch: ${stacked% }; merge them into it first (collapse), or use --force" >&2; exit 1; }
fi

# Run metrics, then the raw run state: write the sanitised record (counts and names only) to
# <main checkout>/.ai/metrics.jsonl, which outlives the worktree, then delete .ai/<branch>/ with
# its raw guardrail and decision logs, in the worktree and in the main checkout.
state_dirs=()
for dir in ${worktree:+"$worktree/.ai/$branch"} "$root/.ai/$branch"; do
  [[ -d "$dir" ]] && state_dirs+=("$dir")
done
if [[ ${#state_dirs[@]} -gt 0 ]]; then
  learned="no" metrics_args=()
  for dir in ${state_dirs[@]+"${state_dirs[@]}"}; do
    metrics_args+=(--state-dir "$dir")
    grep -Eqs '^[^ ]+ learn done( |$)' "$dir/notes.md" && learned="yes"
  done
  if [[ "$skip_learn" == "no" && "$learned" == "no" ]]; then
    echo "ship.sh: LEARN has not run for $branch (no 'learn done' in notes.md); run /ai:retro first," \
         "or use --skip-learn to delete the run state without a retro" >&2
    exit 1
  fi
  scripts="$(dirname "${BASH_SOURCE[0]}")"
  if out="$(python3 "$scripts/metrics.py" write ${metrics_args[@]+"${metrics_args[@]}"} \
              --branch "$branch" --out "$root/.ai/metrics.jsonl")"; then
    printf '%s\n' "$out"
    run_stats="$(sed -n 's/^RUN_STATS=//p' <<<"$out")"
    [[ -z "$run_stats" ]] \
      || (cd "$root" && python3 "$scripts/metrics.py" update-pr --branch "$branch" --run-stats "$run_stats")
  else
    echo "ship.sh: warning: could not write the run metrics; removing the raw logs anyway" >&2
  fi
  for dir in ${state_dirs[@]+"${state_dirs[@]}"}; do
    rm -rf -- "$dir"
    parent="$(dirname "$dir")"
    while [[ "$parent" == "$root/.ai/"* || "$parent" == "${worktree:-/nonexistent}/.ai/"* ]] \
          && rmdir -- "$parent" 2>/dev/null; do
      parent="$(dirname "$parent")"
    done
    echo "REMOVED_RUN_STATE=$dir"
  done
fi

if [[ -n "$worktree" ]]; then
  remove_args=()
  [[ "$force" == "yes" ]] && remove_args+=(--force)
  git -C "$root" worktree remove ${remove_args[@]+"${remove_args[@]}"} "$worktree"
  echo "REMOVED_WORKTREE=$worktree"
fi
git -C "$root" worktree prune
if git -C "$root" show-ref --verify --quiet "refs/heads/$branch"; then
  git -C "$root" branch -D "$branch" >/dev/null
  echo "DELETED_BRANCH=$branch"
fi
if git -C "$root" ls-remote --exit-code --heads origin "$branch" >/dev/null 2>&1; then
  git -C "$root" push --quiet origin --delete "$branch" && echo "DELETED_REMOTE=$branch"
fi
git -C "$root" fetch --quiet --prune origin

# Bring the local base branch up to date without touching whatever the main checkout is doing.
if [[ "$(git -C "$root" branch --show-current)" == "$base" ]]; then
  if [[ -z "$(git -C "$root" status --porcelain --untracked-files=no)" ]] \
     && git -C "$root" merge --quiet --ff-only "origin/$base" 2>/dev/null; then
    echo "UPDATED_BASE=$base"
  fi
elif git -C "$root" fetch --quiet origin "$base:$base" 2>/dev/null; then
  echo "UPDATED_BASE=$base"
fi
