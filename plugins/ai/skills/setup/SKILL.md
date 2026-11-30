---
name: setup
description: Set up or change how the toolkit works in this project. Asks for the tracker (GitHub Issues or local markdown), the preset (supervised or autonomous), how to run the app, the optional UI, performance budget and deploy, and the project facts (base branch, full check, coverage, scopes, docs, never-read paths, worktree setup, Definition of Ready / Done, an optional knowledge vault), and writes them to the committed docs/agents/ai.json, and writes docs/agents/issue-tracker.md when it is missing. Safe to re-run. Use when the user runs /ai:setup.
argument-hint: "[tracker | preset | <fact to change>]"
disable-model-invocation: true
---

# /ai:setup

Arguments: `$ARGUMENTS`

Writes the project config `docs/agents/ai.json` (keys: Project facts in
`${CLAUDE_PLUGIN_ROOT}/conventions.md`). It never edits the prose in `AGENTS.md` or `CLAUDE.md`.

1. Gather what is known, as defaults for the questions:
   - `docs/agents/ai.json`, if it exists (a re-run: show the current values).
   - Else the "Agent workflow contract" section in `AGENTS.md` (or `CLAUDE.md`): carry its facts over.
   - `docs/agents/issue-tracker.md`, if it exists: which tracker it describes.
   - The repo: `git remote -v`, the default branch, CI workflows (for the full check), the
     package manifest and README (for how to run the app).
2. Ask, in one round, only what is not settled by the arguments (an argument such as `preset`
   means: ask only that). Show each default; the user confirms or changes it.
   - Tracker: `github` (GitHub Issues) or `local` (markdown files in the repo).
   - Preset: `supervised` (default: stops at checkpoints, at plan approval and at merge) or
     `autonomous` (stops only at checkpoints and at merge, which stays human). See "Checkpoints,
     presets and the decision log" in `${CLAUDE_PLUGIN_ROOT}/conventions.md`.
   - Extra checkpoint triggers, optional (e.g. "changes to the billing module"): they add to the
     four defaults, which can't be removed. Only for `autonomous`: may the agent merge its own PRs
     when no checkpoint fired? Default no. A yes is `--agent-merge true`, and it takes effect only
     once the user also disables the guard's `no-merge` rule by hand (`"guardrails": {"disable":
     ["no-merge"]}` in `docs/agents/ai.json`); say so.
   - How to run the app, if it has one.
   - Optional checks, each empty to unset (`--ui ""`): the UI and how to open it (`--ui`), the
     performance budget and how to measure it (`--performance-budget`), what a merge deploys and
     how to see its outcome (`--deploy`). VERIFY and SHIP run each check only when its fact is set.
   - Knowledge vault, optional: the path to the user's knowledge repo (Obsidian-style markdown).
     When set, LEARN saves each retro there as a note; when not, it comments on the ticket.
   - Base branch, full check command (all tests, lint and type checks; what CI runs), fast
     checks, coverage rule, commit scopes, docs that must stay current, paths never to read,
     files to copy into new worktrees, worktree setup command, Definition of Ready and Done.
3. Write it from the repository root, passing only what was asked or changed:
   `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/config.py" set --tracker <t> --preset <p> --base-branch <b> --full-check "<cmd>" ...`
   Repeat a list option per item (`--commit-scope api --commit-scope web`); a list option replaces
   the whole list. All options: the script's header. It prints `CONFIG`, `CHANGED`, `OFFER_IMPORT`.
   If it fails, show the error and stop. Pass on any warning. Never write `docs/agents/ai.json`
   with a file tool or a shell redirect: the guard's `self-edit` rule blocks that, so agents can't
   change their own guardrails, preset or merge rights. `config.py set` is the way in, and the
   user sees and approves it. The `guardrails` object has no option: the user edits it by hand.
4. `OFFER_IMPORT=yes`: `CLAUDE.md` does not import `AGENTS.md`, so Claude Code does not load
   `AGENTS.md`. Offer to add the import. Only on a yes:
   `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/config.py" import-agents` (appends a marked
   `@AGENTS.md` section to the end of `CLAUDE.md`, nothing else).
5. Tracker doc: after `set`, run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/config.py" tracker-doc`. It
   writes `docs/agents/issue-tracker.md` for the chosen tracker only when that file is missing and
   never overwrites it (`TRACKER_DOC`, `CHANGED`). If the file already exists and describes another
   tracker, say so and leave it: the user decides. Never write a second copy.
6. Check that `.ai/` and `.claude/worktrees/` are git-ignored (`git check-ignore`); if not, offer
   to add them to `.gitignore`.
7. Answer in at most 6 lines: config path, changed or not, tracker, preset, anything still unset,
   and that the user commits `docs/agents/ai.json` (and `docs/agents/issue-tracker.md` if it was
   written, and `CLAUDE.md` if the import was added). An
   `AGENTS.md` contract section may stay as it is: the config wins where both have a fact.
