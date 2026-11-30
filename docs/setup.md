# Use it in a project

Needs `git`, `gh` (logged in), `jq`, `bash` and `python3` on the machine.
`gh` must support sub-issues (`gh issue create --parent`); tested with 2.97. `/ai:plan` and
`/ai:next` need it.

1. In the project's committed `.claude/settings.json`:

   ```json
   {
     "extraKnownMarketplaces": {
       "skillz": { "source": { "source": "github", "repo": "caelen-knowit/skillz" } }
     },
     "enabledPlugins": { "ai@skillz": true },
     "env": { "AI_PROTECTED_BRANCHES": "main,master" }
   }
   ```

   Teammates are prompted to trust it once. For yourself only:
   `/plugin marketplace add caelen-knowit/skillz`, then `/plugin install ai@skillz`.

   `AI_PROTECTED_BRANCHES` lists the branches agents never commit to, force-push or delete
   (default `main,master`; add e.g. `prod`). Protect the same branches on GitHub too: the hook
   catches mistakes, it is not a security boundary.

   `AI_BRANCH_PATTERN` (optional) is the full-match Python regex new branch names must match,
   for a project whose `AGENTS.md` names branches differently. Default:
   `(feature|fix|chore)/[a-z0-9]([a-z0-9.-]*[a-z0-9])?`.
2. Add `.ai/` and `.claude/worktrees/` to `.gitignore`. `.ai/<branch>/` holds each ticket's local run
   state: the plan, notes, the decision log (`decisions.jsonl`) and the guard hook's block log
   (`guard-log.jsonl`).
3. Run `/ai:setup` in the project. It asks for:
   - the tracker: GitHub Issues or local markdown files (how to use it stays in
     `docs/agents/issue-tracker.md`, which `/ai:setup` writes when it is missing; with local files the
     phase status is a `Phase:` line in each ticket file, see "Local markdown tracker" in
     [plugins/ai/conventions.md](../plugins/ai/conventions.md))
   - the preset: `supervised` (default: stops at checkpoints, plan approval and merge) or
     `autonomous` (stops only at checkpoints and merge; merge stays human), and optional extra
     checkpoint triggers (they add to the four defaults, which can't be removed). With
     `autonomous` it also asks whether the agent may merge its own PRs (`agent_merge`, default
     no); that takes effect only when you also disable the guard's `no-merge` rule by hand in
     `guardrails`, see [commands.md](commands.md)
   - how to run the app, if it has one
   - optionally, the UI and how to open it (`ui`), a performance budget and how to measure it
     (`performance_budget`), and what a merge deploys and how to see its outcome (`deploy`):
     VERIFY and SHIP run each check only when its fact is set, and say why when it is not
   - the project facts: base branch, full check command (what CI runs) and fast checks,
     coverage rule, commit scopes, docs that must stay current, paths never to read, files to
     copy into new worktrees, worktree setup, Definition of Ready and Done
   - optionally, the path to your knowledge vault (an Obsidian-style markdown repo): LEARN then
     saves each ticket's retro there as a note (`retros/<date>-<repo>-<ticket>.md`) instead of
     commenting on the ticket. The vault path is personal, so set it when it is the same for the
     whole team (e.g. `~/vault`), or leave it out

   and writes them to `docs/agents/ai.json`. Commit that file. Re-run `/ai:setup` to change
   anything; a re-run with the same answers changes nothing. It never edits the prose in
   `AGENTS.md` or `CLAUDE.md`. When both exist and `CLAUDE.md` doesn't import `AGENTS.md`, it
   offers to add an `@AGENTS.md` line in a marked section at the end of `CLAUDE.md`: Claude Code
   ignores `AGENTS.md` when a `CLAUDE.md` exists, unless it is imported.

   `/ai:spec` copies the Definition of Ready / Done into new feature issues, and `/ai:plan`
   checks issues against Ready; leave Ready empty if the project doesn't use it. Without a
   Definition of Done the default one in `conventions.md` applies.

   The config file, its keys and how scripts read one fact
   (`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/config.py" get <key>`): Project facts in
   [plugins/ai/conventions.md](../plugins/ai/conventions.md).

   **Fallback (before `/ai:setup`):** a project without `docs/agents/ai.json` still works from
   an "Agent workflow contract" section in its `AGENTS.md`, as before; a fact missing from the
   config is also read from there. That section looks like this:

   ```markdown
   ## Agent workflow contract

   Used by the ai agents (github.com/caelen-knowit/skillz).

   - Base branch: `main`
   - Full check command: `<what CI runs>`; fast checks: `<lint/format/types>`
   - Coverage rule: `<e.g. 100% gate>`
   - Commit scopes: `<scope>`, `<scope>`
   - Docs that must stay current: `AGENTS.md`, `DEVELOPERS.md`, `<dir>/README.md`
   - Never read: `<paths with customer data or secrets>`
   - Copy into new worktrees: `<untracked local config, e.g. .env>`
   - Worktree setup: `<e.g. uv sync>`
   - Definition of Ready (optional, features): `<e.g. design approved; dependencies available>`
   - Definition of Done (optional, features; without one the default in conventions.md applies): `<e.g. docs updated; deployed to staging>`
   ```

4. Optional: copy `plugins/ai/templates/` into `.github/` (PR template, issue templates).
5. Let CI run on PRs into any branch. A stacked PR targets its parent's branch, not the base (see
   Stacked PRs in [way-of-working.md](way-of-working.md)), so a workflow limited to the base
   (`pull_request: branches: [main]`) never checks it. Use an unfiltered trigger:

   ```yaml
   on:
     pull_request:
     push:
       branches: [main]
   ```

   Also check GitHub's "Automatically delete head branches" setting:
   `gh api repos/{owner}/{repo} --jq .delete_branch_on_merge`. With `true`, merging a stack's
   bottom PR before the PRs stacked on it deletes its branch, and GitHub silently moves those PRs
   onto the base. Collapse (top-down) never hits this; if it happens anyway, `/ai:next` lists the
   moved PRs as `RETARGETED`. Either turn the setting off, or make sure everyone merges stacks
   top-down.

## How the toolkit loads into a session

- **Instruction files**: Claude Code loads `CLAUDE.md` (and `AGENTS.md` only when `CLAUDE.md`
  imports it, or when there is no `CLAUDE.md`), so the project's own rules depend on which files
  it has.
- **Session-start hook** (`plugins/ai/hooks/session_start.py`): the one thing that reaches every
  session, whatever instruction files the project uses. It adds a short block saying the project
  follows the SDLC phases DEFINE, PLAN, BUILD, VERIFY, REVIEW, SHIP, LEARN, and where the config
  lives (`docs/agents/ai.json`) with its preset, or the current ticket run's `--preset` override
  (`.ai/<branch>/preset`), named as an override. Without a config it suggests `/ai:setup`; a
  broken config or an unknown preset gives a one-line warning. It never fails a session start, and the block is
  capped at 2,000 characters.
- **Skills and agents** load from the plugin when Claude or you call them; the guard hook runs
  before every Bash command.
