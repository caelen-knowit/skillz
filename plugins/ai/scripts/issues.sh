#!/usr/bin/env bash
# Create one GitHub issue linked to another: the shared step for splitting work.
# PLAN (split) and BUILD (out-of-scope finds) call it without a stop and log each as a
# decision (checkpoint.py decide). One issue per call.
#
# Usage:
#   issues.sh sub     --parent N --title T --body-file F [--blocked-by "a,b"] [--label L]
#   issues.sh related --from N   --title T --body-file F [--label L]
#
# sub:     in-scope slice, created as a native sub-issue of N. Create slices in dependency
#          order and pass the numbers already created to --blocked-by.
# related: out-of-scope find, a standalone issue whose body ends with "Related to #N".
#          Never a sub-issue, never blocked.
# --label is applied only if the repo already has that exact label; otherwise it is skipped
# with a note on stderr. This script never creates labels, assigns, closes or reopens.
#
# Prints KEY=value lines: ISSUE, URL and PARENT (sub) or FROM (related).
# Exit 64 on bad usage, 1 if gh fails (or lacks --parent). No retries: the caller reports
# what exists.
set -euo pipefail

die() { echo "issues.sh: $1" >&2; exit "${2:-64}"; }

[[ $# -gt 0 ]] || die "usage: issues.sh sub|related ..."
mode="$1"; shift
[[ "$mode" == sub || "$mode" == related ]] || die "unknown subcommand $mode"

ref="" title="" body="" blocked="" label=""
while [[ $# -gt 0 ]]; do
  [[ $# -ge 2 ]] || die "option $1 needs a value"
  case "$1" in
    --parent) [[ "$mode" == sub ]] || die "--parent is only for sub"; ref="$2" ;;
    --from) [[ "$mode" == related ]] || die "--from is only for related"; ref="$2" ;;
    --title) title="$2" ;;
    --body-file) body="$2" ;;
    --blocked-by) [[ "$mode" == sub ]] || die "--blocked-by is only for sub"; blocked="$2" ;;
    --label) label="$2" ;;
    *) die "unknown option $1" ;;
  esac
  shift 2
done

[[ "$ref" =~ ^[0-9]+$ ]] || die "$([[ $mode == sub ]] && echo --parent || echo --from) must be an issue number"
[[ -n "$title" ]] || die "--title is required"
[[ -n "$body" && -f "$body" ]] || die "--body-file must be an existing file"
[[ -z "$blocked" || "$blocked" =~ ^[0-9]+(,[0-9]+)*$ ]] || die "--blocked-by must be comma-separated issue numbers"

if [[ "$mode" == sub ]]; then
  create_help="$(gh issue create --help 2>/dev/null || true)"
  [[ "$create_help" == *--parent* ]] \
    || die "this gh does not support sub-issues ('gh issue create --parent'); upgrade gh (tested with 2.97)" 1
fi

args=(--title "$title")
if [[ "$mode" == sub ]]; then
  args+=(--parent "$ref" --body-file "$body")
  [[ -z "$blocked" ]] || args+=(--blocked-by "$blocked")
else
  tmp="$(mktemp)"; trap 'rm -f "$tmp"' EXIT
  cp "$body" "$tmp"
  if ! grep -qE "Related to #${ref}([^0-9]|$)" "$tmp"; then
    printf '\n\nRelated to #%s\n' "$ref" >> "$tmp"
  fi
  args+=(--body-file "$tmp")
fi

if [[ -n "$label" ]]; then
  if gh label list --search "$label" --json name 2>/dev/null | jq -e --arg l "$label" 'any(.[]; .name == $l)' >/dev/null; then
    args+=(--label "$label")
  else
    echo "issues.sh: label '$label' does not exist; skipped (labels are never created)" >&2
  fi
fi

url="$(gh issue create ${args[@]+"${args[@]}"})" || die "gh issue create failed" 1
number="${url##*/}"
[[ "$number" =~ ^[0-9]+$ ]] || die "could not read the issue number from: $url" 1

printf 'ISSUE=%s\nURL=%s\n' "$number" "$url"
if [[ "$mode" == sub ]]; then printf 'PARENT=%s\n' "$ref"; else printf 'FROM=%s\n' "$ref"; fi
