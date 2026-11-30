---
name: release
description: Prepare a release - work out the next version from conventional commits since the last tag, update the version files and changelog on a release branch, run the full check and open a release PR. Tags only after the merge and an explicit yes. Use when the user runs /ai:release.
argument-hint: "[patch|minor|major] [--dry-run]"
disable-model-invocation: true
---

# /ai:release

Arguments: `$ARGUMENTS`

A release is a PR like any other: reviewed and merged by a human. This skill prepares it and,
after the merge, offers the tag. It never merges, never publishes packages or images, and never
pushes a tag without a yes.

## Setup

1. Read the project facts (`docs/agents/ai.json`, else the "Agent workflow contract" in `AGENTS.md`; see Project facts in `${CLAUDE_PLUGIN_ROOT}/conventions.md`): base branch, full check; and
   from `AGENTS.md` any release section (version files, changelog path, tag format). If there is none, look for
   the version in `pyproject.toml`, `package.json` or a plugin manifest and say which you will
   change; a changelog is `CHANGELOG.md` (create it if missing, after asking).
2. Refuse unless on the base branch (or a fresh worktree of it) with a clean tree up to date
   with `origin/<base>`.

## Work out the version

1. Last tag: `git describe --tags --abbrev=0`. No tag: the first release, use all commits and
   propose the version already in the version file, unless the project's release section says
   otherwise.
2. Commits since: `git log <tag>..HEAD --format=%s%n%b`. Bump: a `!` header or a
   `BREAKING CHANGE` footer means major, any `feat` means minor, otherwise patch. A bump named in
   the arguments overrides this; say if it differs from the commits. While the major version is
   `0`, breaking changes bump minor.
3. Nothing releasable (only `chore`, `docs`, `test`, `ci`): say so and stop.
4. **Docs check.** The project's `keep_current` docs should be updated for the release:
   `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/release_docs.py" --since <tag> <paths>`, the paths
   being every `keep_current` path except the changelog and the version file, which this release
   writes. No tag: run it without
   `--since`, so it only checks that the docs exist. It prints `UPDATED=`, `STALE=` (no commit
   touched it since the tag) or `MISSING=` per path, and the counts. It reports and never blocks:
   "touched since the tag" is a proxy, and a doc may need no change. No `keep_current` in the
   project facts: skip it and say so.

## Prepare

1. Changelog entry, grouped: Breaking, Features, Fixes, Other (`perf`, `refactor`, `build`,
   user-facing `docs`), one line per change, with the PR or issue number if the subject has one.
   When the base is squash-merged, one line per PR: `git log --first-parent <tag>..HEAD`. Drop
   `chore(release)`, merge and automated commits. If the changelog already has an
   `## Unreleased` section (notes feature PRs added), the entry replaces that heading with
   `## <version> (<date>)`, the grouped list goes first and the existing notes stay below it.
   Show the version and the entry in full, and the `STALE=` and `MISSING=` lines from the docs
   check (or that all were updated) before the Create / Edit / Cancel question, so the human may
   update a doc first. With `--dry-run` stop here. Otherwise ask: Create /
   Edit / Cancel.
2. Create `chore/release-<version>` from the latest `origin/<base>` (worktree like `/ai:build`'s "Worktree" steps).
   Update the version files and prepend the entry to the changelog.
3. Run the full check. If it fails, stop and suggest `/ai:debug`.
4. Commit `chore(release): <version>`, then continue as `/ai:ship` does to open the PR (title is
   the commit header; the body lists the changelog entry, and its `Docs updated` section of the
   PR body lists the docs check result: which `keep_current` docs were updated, which are
   `STALE` or `MISSING`).

## After the merge

Run `/ai:ship` to clean up. Then ask before tagging: show `git tag -a v<version> -m "..."` on the
merge commit of `origin/<base>`. Create it locally on a yes. Pushing the tag, and creating a
GitHub release from it, are separate: ask for each, because tags may trigger deployments.
Release notes follow the project's release section; without one, use the version's changelog
entry.
