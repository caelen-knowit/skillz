#!/usr/bin/env bash
# Read and record where a ticket is in the seven SDLC phases:
#   define plan build verify review ship learn   (plus done, once LEARN and the clean-up ran)
#
# Usage:
#   phase.sh get   [--issue N] [--state-dir D] [--branch B]
#   phase.sh enter <phase> [--issue N] [--state-dir D] [--note T]   (at least one of the two)
#   phase.sh exit  <phase> --state-dir D [--note T]
#
# Two records, kept in step by enter:
#   tracker     the phase the ticket is in, for the board and for /ai:next. On GitHub (the
#               default) the issue's `phase:<name>` label: enter replaces any other phase:*
#               label, and creates only the phase:* label it needs when the repo lacks it. With
#               `tracker: local` in the project config, a `Phase: <name>` line near the top of
#               the ticket's markdown file (next to its triage `Status:` line); --issue is then
#               the file's path or its number (NN in .scratch/<feature>/issues/NN-<slug>.md,
#               when exactly one file has it). A failed tracker update is a warning
#               (TRACKER=failed), never a failed phase.
#   run state   <D>/notes.md, one event per line: `<ISO time> <phase> started|done [note]`
#               (other events such as `plan approved` or `build checked` are ignored here), and
#               <D>/phase, the current phase name on its first line (read by the guard hook).
#               D is the ticket's `.ai/<branch>/`.
#
# get prints ISSUE, TRACKER, LOCAL (last started/done event), PR (none|open|draft|merged|closed)
# and PHASE: the phase to continue at, or `done`, or `closed` (PR closed without merging).
#   - local run state wins when it exists (a phase started → that phase; done → the next one);
#     otherwise the tracker label; otherwise plan. DEFINE is never resumed: the ticket exists.
#   - with --branch, the PR settles the end: open or draft → ship (waits for a human merge),
#     merged → learn at the earliest, closed → closed, none → at most ship.
#   - a `phase:done` label is final.
# enter prints PHASE and TRACKER (updated|skipped|failed). exit prints PHASE.
# Exit 64 on bad usage, 1 when get cannot read the issue.
set -euo pipefail

die() { echo "phase.sh: $1" >&2; exit "${2:-64}"; }

phases=(define plan build verify review ship learn done)
index() { local i; for i in "${!phases[@]}"; do [[ "${phases[$i]}" == "$1" ]] && { echo "$i"; return; }; done; echo -1; }
later() { (( $(index "$1") > $(index "$2") )); }   # is phase $1 after phase $2?
next_of() { echo "${phases[$(( $(index "$1") + 1 ))]}"; }

[[ $# -gt 0 ]] || die "usage: phase.sh get|enter|exit ..."
cmd="$1"; shift
case "$cmd" in
  get) ;;
  enter|exit)
    [[ $# -gt 0 ]] || die "$cmd needs a phase"
    target="$1"; shift
    [[ "$(index "$target")" -ge 0 ]] || die "unknown phase $target (one of: ${phases[*]})" ;;
  *) die "unknown subcommand $cmd" ;;
esac

issue="" state_dir="" branch="" note=""
while [[ $# -gt 0 ]]; do
  [[ $# -ge 2 ]] || die "option $1 needs a value"
  case "$1" in
    --issue) issue="$2" ;;
    --state-dir) state_dir="$2" ;;
    --branch) [[ "$cmd" == get ]] || die "--branch is only for get"; branch="$2" ;;
    --note) [[ "$cmd" != get ]] || die "--note is not for get"; note="$2" ;;
    *) die "unknown option $1" ;;
  esac
  shift 2
done
# The tracker kind is the project config's `tracker` (github unless it says local).
kind="$(python3 "$(dirname "${BASH_SOURCE[0]}")/config.py" get tracker 2>/dev/null || true)"
[[ "$kind" == local ]] || kind="github"
[[ -z "$issue" || "$kind" == local || "$issue" =~ ^[0-9]+$ ]] || die "--issue must be an issue number"
[[ "$cmd" != exit || -n "$state_dir" ]] || die "exit needs --state-dir"
[[ "$cmd" != enter || -n "$state_dir$issue" ]] || die "enter needs --issue or --state-dir"

# Local markdown tracker: the ticket file for --issue (a path, or a number matching exactly one
# .scratch/*/issues/<NN>-*.md); empty when there is none.
ticket_file() {
  local ref="$1" root n f base found=()
  if [[ -f "$ref" ]]; then echo "$ref"; return; fi
  root="$(git rev-parse --show-toplevel 2>/dev/null)" || return 0
  if [[ -f "$root/$ref" ]]; then echo "$root/$ref"; return; fi
  [[ "$ref" =~ ^[0-9]+$ ]] || return 0
  n=$((10#$ref))
  for f in "$root"/.scratch/*/issues/*.md; do
    base="${f##*/}"
    [[ -f "$f" && "$base" =~ ^([0-9]+)- ]] && (( 10#${BASH_REMATCH[1]} == n )) && found+=("$f")
  done
  [[ ${#found[@]} -ne 1 ]] || echo "${found[0]}"
}

# Write `Phase: <phase>` into a ticket file: replace the Phase line, else add it under the
# `Status:` line, else under the first heading, else at the end.
set_local_phase() {   # $1 file, $2 phase
  local anchor="" tmp
  if ! grep -q '^Phase:' "$1"; then
    if grep -q '^Status:' "$1"; then anchor='^Status:'
    elif grep -q '^# ' "$1"; then anchor='^# '
    fi
  fi
  tmp="$(mktemp)"
  awk -v line="Phase: $2" -v anchor="$anchor" '
    /^Phase:/ { if (!set) print line; set = 1; next }
    { print }
    anchor != "" && !set && $0 ~ anchor { print line; set = 1 }
    END { if (!set) print line }' "$1" > "$tmp" && mv "$tmp" "$1"
}

log_event() {   # $1 event
  mkdir -p "$state_dir"
  printf '%s %s %s%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$target" "$1" "${note:+ $note}" >> "$state_dir/notes.md"
}

if [[ "$cmd" == exit ]]; then
  log_event done
  printf 'PHASE=%s\n' "$target"
  exit 0
fi

if [[ "$cmd" == enter ]]; then
  if [[ -n "$state_dir" ]]; then
    log_event started
    printf '%s\n' "$target" > "$state_dir/phase"
  fi
  status="skipped"
  if [[ -n "$issue" && "$kind" == local ]]; then
    status="failed"
    file="$(ticket_file "$issue")"
    [[ -n "$file" ]] && set_local_phase "$file" "$target" && status="updated"
    [[ "$status" == updated ]] || echo "phase.sh: warning: could not set Phase: $target in ticket $issue" >&2
  elif [[ -n "$issue" ]]; then
    status="failed"
    label="phase:$target"
    if json="$(gh issue view "$issue" --json state,labels 2>/dev/null)"; then
      args=()
      while read -r name; do
        [[ "$name" == phase:* && "$name" != "$label" ]] && args+=(--remove-label "$name")
      done < <(jq -r '.labels[].name' <<<"$json")
      if ! gh label list --search "phase:" --json name 2>/dev/null | jq -e --arg l "$label" 'any(.[]; .name == $l)' >/dev/null; then
        gh label create "$label" --color 0e8a16 --description "ai toolkit: ticket is in the ${target} phase" >/dev/null 2>&1 || true
      fi
      gh issue edit "$issue" ${args[@]+"${args[@]}"} --add-label "$label" >/dev/null 2>&1 && status="updated"
    fi
    [[ "$status" == updated ]] || echo "phase.sh: warning: could not set $label on issue #$issue" >&2
  fi
  printf 'PHASE=%s\nTRACKER=%s\n' "$target" "$status"
  exit 0
fi

tracker=""
if [[ -n "$issue" && "$kind" == local ]]; then
  file="$(ticket_file "$issue")"
  [[ -n "$file" ]] || die "could not find the local ticket $issue" 1
  p="$(awk '/^Phase:/ { print $2; exit }' "$file")"
  [[ -z "$p" || "$(index "$p")" -lt 0 ]] || tracker="$p"
elif [[ -n "$issue" ]]; then
  json="$(gh issue view "$issue" --json state,labels)" || die "could not read issue #$issue with gh" 1
  # The furthest phase:<name> label, in case a failed update left two.
  while read -r name; do
    p="${name#phase:}"
    [[ "$name" == phase:* && "$(index "$p")" -ge 0 ]] || continue
    if [[ -z "$tracker" ]] || later "$p" "$tracker"; then tracker="$p"; fi
  done < <(jq -r '.labels[].name' <<<"$json")
fi

# Local run state: the last "<phase> started|done" event in notes.md.
local_event=""
if [[ -n "$state_dir" && -f "$state_dir/notes.md" ]]; then
  local_event="$(awk -v list="${phases[*]}" '
    BEGIN { n = split(list, p, " "); for (i = 1; i <= n; i++) known[p[i]] = 1 }
    ($2 in known) && ($3 == "started" || $3 == "done") { last = $2 " " $3 }
    END { print last }' "$state_dir/notes.md")"
fi

phase="plan"
if [[ -n "$local_event" ]]; then
  phase="${local_event% *}"
  [[ "${local_event#* }" != done || "$phase" == done ]] || phase="$(next_of "$phase")"
elif [[ -n "$tracker" ]]; then
  phase="$tracker"
fi
[[ "$phase" != define ]] || phase="plan"   # the ticket exists, so DEFINE is done

# The PR settles SHIP and LEARN: an open PR waits in ship for a human to merge it, LEARN needs
# the merge, and a PR closed without merging ends the run.
pr="none"
if [[ -n "$branch" ]]; then
  pr_json="$(gh pr view "$branch" --json state,isDraft 2>/dev/null || true)"
  case "$(jq -r '.state // empty' <<<"${pr_json:-{\}}" 2>/dev/null)" in
    OPEN) pr="open"; [[ "$(jq -r .isDraft <<<"$pr_json")" != true ]] || pr="draft" ;;
    MERGED) pr="merged" ;;
    CLOSED) pr="closed" ;;
  esac
fi
if [[ "$tracker" == done ]]; then
  phase="done"
else
  case "$pr" in
    open|draft) phase="ship" ;;
    merged) later "$phase" ship || phase="learn" ;;
    closed) phase="closed" ;;
    none) [[ -z "$branch" ]] || ! later "$phase" ship || phase="ship" ;;
  esac
fi

printf 'ISSUE=%s\nTRACKER=%s\nLOCAL=%s\nPR=%s\nPHASE=%s\n' "$issue" "$tracker" "$local_event" "$pr" "$phase"
