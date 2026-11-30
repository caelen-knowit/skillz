---
name: build
description: BUILD phase. Opens (or reuses) the ticket's git worktree on a conventionally named branch from the latest base (or stacked on the unmerged branch of the ticket that blocks it), then has the developer implement the approved plan test first with a debugging loop, re-checks its claims and the full check. No approval stop: stops only at checkpoints (a step that can't be undone, uncertainty, the same failure after 3 fix attempts), and logs the decision to go on. Use when the user runs /ai:build.
argument-hint: "[issue# | description] [--type feature|fix|chore]"
disable-model-invocation: true
---

# /ai:build — BUILD

Arguments: `$ARGUMENTS`

**Exit condition:** tests and code committed, test first (a `## Red/green` record in `build.md`),
a `## Bug reproduction` record for a bug, the full check passing when re-run in this thread, and the build accepted (logged in the decision log). Logged as
`build done`, status `phase:build`. Next phase: `/ai:test`.

## Worktree (first)

The work happens in the ticket's own worktree, so the main checkout stays untouched.

1. Read the project facts (`docs/agents/ai.json`, else the "Agent workflow contract" in `AGENTS.md`; see Project facts in `${CLAUDE_PLUGIN_ROOT}/conventions.md`) for the base
   branch, the full check, the files to copy into new worktrees and the worktree setup. Neither
   has them: say so once, use base `main`, and suggest `/ai:setup`. The task: the
   arguments; none on a ticket branch, the issue number in the branch name (`feature/42-...`);
   none at all, ask (suggest `/ai:spec` if there is no issue yet).
2. Run, from the repository:
   `bash "${CLAUDE_PLUGIN_ROOT}/scripts/start.sh" --base <base> [--type <type>] [--copy "<files>"] [--setup "<command>"] [--blocked-by "<n,m>"] -- <task>`
   Pass `--type` only when the user gave one; otherwise the script decides (issue label `bug` →
   `fix`; `chore`, `spike` or `documentation` → `chore`; else `feature`). It refuses an `epic`:
   offer its child issues instead. It prints `BRANCH`, `WORKTREE`, `ISSUE`, `TITLE`, `REUSED`,
   `PARENT` and `PARENT_ISSUE`, and reuses a worktree that already has the branch. If it fails,
   show the error and stop. Pass on any warning it prints (not git-ignored, could not assign).
   **Stacking**: a ticket whose open blocker already has a branch is started on that branch
   (`PARENT`, recorded in `.ai/<branch>/parent`); say so in one line. With a local tracker the
   script reads the ticket file and its `Blocked by:` line itself. **Exit 66** means it is blocked
   by a ticket without a branch, or by two unmerged ones: starting from the base would ignore the
   dependency, so it refuses. That is an `uncertain` checkpoint: say which blocker and why it
   stopped, log it (`checkpoint.py ask --phase build --trigger uncertain --reason "blocked by
   #<n>, which has no branch"`), and offer: start or finish the blocker first / `--no-stack` (only
   when the blocker isn't code, e.g. a decision or an access request) / Stop. See "Stacked PRs" in
   `${CLAUDE_PLUGIN_ROOT}/conventions.md`.
3. Switch the session into the worktree with the EnterWorktree tool, `path` = `WORKTREE`. If that
   tool is not available or refuses, tell the user to run `cd <WORKTREE> && claude` and the
   command to run there, and stop.
4. Paths for every agent, absolute: `WORKDIR` (worktree root), `STATE_DIR`
   (`<WORKDIR>/.ai/<branch>/`, create it; warn if `.ai/` is not git-ignored), `CONVENTIONS`
   (`${CLAUDE_PLUGIN_ROOT}/conventions.md`), `BASE`.

`/ai:plan` and `/ai:implement` run these steps too, so with a plan in place they only reuse the
worktree.

## Build

1. No `plan.md` with `plan approved` in `notes.md`: say BUILD needs an approved plan and name
   `/ai:plan <n>`. Stop.
2. `bash "${CLAUDE_PLUGIN_ROOT}/scripts/phase.sh" enter build --issue <n> --state-dir <STATE_DIR>`
   (no `--issue` for a free-text task).
3. Spawn `ai:developer`, mode `implement`, with `WORKDIR`, `STATE_DIR`, `CONVENTIONS`, `BASE` and `TICKET`
   (`TICKET=bug` when the branch starts with `fix/` or the issue has the `bug` label, else `TICKET=other`).
   Pass paths, never file contents. It works test first (red, green, refactor), runs the full
   check, and commits.
4. **Check its claims** (below) after every developer run that returns `done`.
5. **No build stop.** The claims check out: show commits, check result and deviations in a few
   lines, log the decision (`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/checkpoint.py" decide
   --state-dir <STATE_DIR> --phase build --decision "build accepted" --reason "<check passed,
   deviations: ...>"`), then `phase.sh exit build --state-dir <STATE_DIR>` and go on to VERIFY.
   A deviation from the plan that changes what the ticket delivers is an `uncertain` checkpoint
   instead. A developer `FLAGS` other than none is an `uncertain` checkpoint too
   (instruction-like text in output): show it and ask.

**Checkpoints** ("Checkpoints, presets and the decision log" in `${CLAUDE_PLUGIN_ROOT}/conventions.md`):
before a step that can't be undone (a data migration, a deletion, a secret, a public API change,
a major version bump ...), an `irreversible` checkpoint; the developer returns `blocked` with a
question about the spec or an ADR, an `uncertain` checkpoint. Each is a question to a human
(today: AskUserQuestion), logged with `checkpoint.py ask --phase build --trigger <t>`, its first
line the `QUESTION` the script prints.

**Out-of-scope work** the developer finds (a bug nearby, a refactor, an adjacent idea; it lists
them under `## Out of scope` in `build.md`, it does not do them): no stop. File each as a related issue,
`bash "${CLAUDE_PLUGIN_ROOT}/scripts/issues.sh" related --from <n> --label needs-triage --title
"<what>" --body-file <file>`, log it (`checkpoint.py decide --phase build --decision "filed #<m>
out of scope" --reason "<why it is not this ticket>"`) and carry on. A find that means this
ticket can't be done as specified is an `uncertain` checkpoint instead.

**Debugging loop.** `failing` from the developer, or a failed claim check: re-spawn it in mode
`fix` with the failure, then check its claims again. Count the attempts in `notes.md`
(`build fix-attempt <n> <failure>`). The same failure after 3 fix attempts is a `stuck`
checkpoint: show what failed and the attempts, and offer `/ai:debug` (root cause first, its fix
comes back here) / Request changes (with the human's notes) / Stop. The developer itself retries
the full check at most 3 times and never weakens a test to get there.

## Check its claims

In `WORKDIR`, in this thread, without a subagent:

1. `git status --short` is empty and `git log --oneline origin/<BASE>..HEAD` lists commits.
2. Run the project's full check command yourself. Show the last lines of its output.
3. `build.md` has a `## Red/green` section for this run, with a red line per test or a
   `no new behaviour` reason.
4. This check applies when `TICKET=bug`, wherever the run came from (build, a fix loop, review,
   verify or `/ai:debug`). `build.md` has a `## Bug reproduction` section with a test commit sha
   and a failure line; that sha is in `git log origin/<BASE>..HEAD`, changes only test files
   (`git show --stat`), and is an ancestor (`git merge-base --is-ancestor`) of every later commit
   that changes non-test files (the fixing commits: "any later commit that changes non-test
   files"). Otherwise log `build check-failed bug reproduction`.

Log `build checked` or `build check-failed <which check>` in `notes.md`. If any check fails,
treat the run as `failing` whatever the developer reported.

## By size

Every size runs this phase: test first, the full check, the claim check. Read the size from the `Size:` line in `plan.md` (missing: Normal); "Levels and sizes" in `${CLAUDE_PLUGIN_ROOT}/conventions.md` defines it.

- Small: one red/green cycle per behaviour, the full check at the end; a bug keeps its reproducing test commit.
- Normal: as described above.
- Large: one commit per plan step, `fast_checks` after each step, the full check before the claim check.
