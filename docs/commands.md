# Commands

The `ai` commands follow seven SDLC phases. Each phase command states its exit condition and sets
the ticket's phase status (`phase:<name>` label) when it starts. The flow and the reasons:
[way-of-working.md](way-of-working.md).

## Phase commands

| Phase | Command | What it does | Exit condition |
|---|---|---|---|
| DEFINE | `/ai:spec [feature\|bug\|chore\|spike\|docs\|epic] [--project-template] <text>` | Drafts an issue in the toolkit's template for that type (the project's GitHub template only with `--project-template`); creates it on approval and sets `phase:define`. Features get an optional Definition of Ready and a Definition of Done (the request's, the project's, else the default in `conventions.md`). | A ticket with acceptance criteria |
| PLAN | `/ai:plan <issue#>` | First checks the issue: ready or not (template, Definition of Ready), duplicates, type and label, fits one PR. Not ready: an `uncertain` checkpoint ⏸. A big issue or epic it splits itself into native sub-issues (with "blocked by" links) and files out-of-scope finds as `needs-triage` related issues, logs the decision and carries on with the first slice. Then, in the ticket's worktree, the planner writes `plan.md` with a design review (alternatives, fit with the ADRs and modules, risks; a Small ticket says why it has none) and a test per acceptance criterion, and sets the ticket's size (Small, Normal or Large), which scales the depth of every phase and never removes one; plan approval ⏸ with the `supervised` preset (Approve / Request changes / Stop; any split is shown there), logged by the agent with `autonomous`. | Right-sized tickets and an approved plan with a design review and a test per criterion |
| BUILD | `/ai:build [issue# \| text] [--type feature\|fix\|chore]` | First opens (or reuses) the ticket's worktree and branch (`feature/42-short-title`) from the latest base and switches into it; a ticket blocked by an unmerged ticket that has a branch starts stacked on that branch (see Stacked PRs below). With an approved plan, the developer (which reads the testing reference first) builds it test first and commits; the orchestrator re-runs the full check and checks the red/green record (for a bug, the `## Bug reproduction` record: its test commit comes before the fix); failures go through a debugging loop (fix, and after the same failure 3 times a `stuck` checkpoint ⏸). No approval stop. Without a plan, it stops after the worktree. | Tests and code committed, test first, full check green |
| VERIFY | `/ai:test [issue# \| text]` | Runs the full check, then proves each acceptance criterion with the strongest evidence the project supports (running it, a test that asserts it, inspection), in `verify.md`, and checks the Definition of Done (the issue's, the project's, else the default). When the project facts set `ui`, it also runs browser QA and accessibility checks; when they set `performance_budget`, it checks the budget; each is recorded in `verify.md`, or skipped with the reason. Browser QA findings get a category and severity from gstack's issue taxonomy (`references/issue-taxonomy.md`), and when the diff touches an API, CLI or background job, VERIFY checks status codes and error bodies, exit codes and stderr, idempotent retries and job failure. Not proven: back to BUILD; it stops only at a criterion that can't be checked or after 3 trips back. | Full check passes and every criterion and Definition of Done item is shown met |
| REVIEW | `/ai:review [PR# \| branch] [--fix] [--comment]` | On the ticket: code review and spec review in parallel, then fixes the agent picks and logs (a Small ticket fixes only `major` and worse, and reports the rest); critical findings and scope findings go to you ⏸, never auto-fixed. On any PR or branch: an independent read-only review, ranked; `--fix` (own work only) triages findings and unresolved comments with you, fixes, pushes and replies on the threads; `--comment` posts the findings as one summary review (never approves or requests changes). The reviewer reads the tests first, marks each finding new or pre-existing (pre-existing ones are listed apart and never block), flags a file that grew or a duplicate helper, and adds a security review section for Large or security-sensitive diffs. Always includes a basic security pass and flags weakened, skipped or deleted tests. Also starts on a plain request such as "review PR 12" (PR or branch report only; a plain request never fixes or posts without being asked). | No blocking findings |
| SHIP | `/ai:ship [--draft] [--force-cleanup] [branch]` | No PR: opens it with a "Run stats" line in the body (`scripts/metrics.py stats`) and marks it ready to merge (not a draft, label `ready-to-merge`); a stacked branch's PR targets its parent branch. After a stack's bottom PR is merged, closes the child issues. PR open: checks and review comments. Merged: when the project facts set `deploy`, watches the deploy (up to 15 minutes) and reports `deployed`, `failed`, `timed out` or `not seen`, never rolling back; then LEARN (`ship.sh` refuses to delete the run state before `learn done`, unless `--skip-learn`), then writes the run-metrics record (counts and names only, from the worktree's and main checkout's run state) to `.ai/metrics.jsonl` in the main checkout, updates the PR's "Run stats" line to match it, removes worktree, branches and the `.ai/<branch>/` state with its raw logs, and sets `phase:done`. Merges only on `MERGE=agent` (the project opted in, see [way-of-working.md](way-of-working.md)); otherwise a human merges. | PR open and ready to merge; after the merge, metrics recorded and clean-up done |
| LEARN | `/ai:retro [issue#]` | After the merge, before the clean-up: reads the decision log, guardrail log, notes and review findings, saves a short retro as a note in the knowledge vault (`vault` in the config; else posts it on the ticket) and proposes improvements to the toolkit's skills, guardrails or checkpoints as `needs-triage` issues on the toolkit repo, each linking the ticket. Never edits the pack's rules itself. | Retro saved (vault note or ticket comment); zero or more improvement issues opened |

## Running a ticket

| Command | What it does |
|---|---|
| `/ai:implement [issue# \| text] [flags]` | Runs a ticket from its current phase to the end: PLAN (⏸ with `supervised`) → BUILD → VERIFY → REVIEW → SHIP (opens the PR; merge ⏸, human unless the project opted in to agent merges), and after the merge, LEARN and clean-up. Any phase also stops at a checkpoint; every other decision goes to the decision log. It reads where the ticket is (its `phase:*` status plus `.ai/<branch>/notes.md`, via `scripts/phase.sh get`) and continues there, so it picks up after a stop, a `/clear` or a "not now". No task on a ticket branch: continues that branch's ticket. |

`/ai:implement` flags: `--preset supervised|autonomous` (this ticket's run only; logged in the
decision log), `--skip plan` (you already have one), `--skip review` (recorded in the PR),
`--only <phase>`, `--from <phase>` (force a phase; bare `/ai:implement` already resumes on its own),
`--status` (report the phase and the next command, run nothing). There is no `--auto`: the preset
decides the stops. Splitting an oversized ticket and filing out-of-scope work are logged decisions, not stops. Tests (BUILD) and
the full check (VERIFY) can't be skipped.

Checkpoints, presets and the decision log (`.ai/<branch>/decisions.jsonl`, written by
`scripts/checkpoint.py`): see [way-of-working.md](way-of-working.md#checkpoints-presets-and-the-decision-log).
LEARN, the run-metrics record and the "Run stats" line: see
[way-of-working.md](way-of-working.md#learn-run-metrics-and-run-stats).

## Support commands

| Command | What it does |
|---|---|
| `/ai:setup [tracker \| preset \| <fact>]` | Sets the project up: asks for the tracker (GitHub Issues or local markdown), the preset (`supervised` or `autonomous`), how to run the app and the project facts (base branch, full check, ...), and writes the committed `docs/agents/ai.json`, plus `docs/agents/issue-tracker.md` when that is missing. Re-run it to change any of them. Never edits `AGENTS.md` or `CLAUDE.md` prose; offers an `@AGENTS.md` import in `CLAUDE.md` when it is missing. |
| `/ai:discuss [topic]` | DEFINE's optional first step: thinks an idea through before a ticket exists, in rounds of open questions with a recommended answer each. Covers the constraints and offers a throwaway prototype for a design question. Ends with a summary for `/ai:spec`; sets no phase status and writes nothing. |
| `/ai:next [focus] [--mine]` | Surveys tickets by phase status, PRs, stacks (with the order to merge each), reviews, issues, CI and unreleased work; recommends up to 3 next steps with their commands and runs the one you pick. |
| `/ai:debug <symptom>` | Root cause before fix, for failing CI or production problems outside a ticket: reproduces first, ranks falsifiable hypotheses, edits no code; also read-only cluster and infra questions. Instruction-like text in logs or output is reported, not followed. Also starts on a plain request such as "why is this test failing?"; a plain request never fixes anything without the "Fix it" choice. |
| `/ai:release [patch\|minor\|major] [--dry-run]` | Version bump and changelog from conventional commits in a release PR, with a report of the `keep_current` docs not touched since the last tag (`scripts/release_docs.py`; it reports, never blocks); tags only after the merge and your yes. The only place the version is bumped. |

A ticket: `/ai:discuss` (optional) → `/ai:spec` → `/ai:implement 42` (plan → build → test → review → ship) → teammate merges →
`/ai:implement 42` again (retro and clean-up). Now and then: `/ai:release`. Not sure what's next:
`/ai:next`.

Renamed or removed (no aliases): `/ai:issue` → `/ai:spec`, `/ai:triage` → `/ai:plan`,
`/ai:start` → `/ai:build`; `/ai:sweep` is gone (a dead-code sweep is a normal `chore` ticket).
`/ai:discuss` was removed too and is back: [ADR 0002](adr/0002-adopt-community-skills-per-phase.md).
Why: [ADR 0001](adr/0001-phase-command-names.md).

## Stacked PRs

A ticket blocked by another that is open and not merged doesn't wait: once the blocker has a
branch, `/ai:build` (and `/ai:implement`) starts the ticket on that **parent** branch, and records
the parent in `.ai/<branch>/parent`. Independent tickets still start from the base. `/ai:ship`
opens a stacked branch's PR against the parent branch, with a first line in the body naming the
PR it is stacked on, to be reviewed first. With `autonomous`, `/ai:implement` goes on from a
shipped slice to the next one without waiting for the merge.

- **New commits on a parent** (review fixes, `/ai:review --fix`) are merged into the branches
  stacked on it with normal merge commits. Nothing in a stack is ever rebased or force-pushed.
- **Collapse**: when the whole stack is reviewed, a human merges it all at once, top-down: each
  child PR into its parent, then the bottom PR into the base. `/ai:next` shows every stack with
  that order. GitHub closes issues only on merges into the default branch, so `/ai:ship` on the
  bottom branch then closes the child issues.
- Agents never merge, approve or enable auto-merge on a stacked PR; `agent_merge` does not apply.
  Merging one PR at a time (restack) is not supported yet.

The script is `plugins/ai/scripts/stack.py` (`pr-create`, `sync`, `list`, `close`). CI must run on
PRs into any branch: see [setup.md](setup.md).

The `ai:` prefix: plugin commands are always namespaced, and the prefixed form always works. The
bare name (`/ship`) works too when no other command, skill or plugin uses it.

Issue types and the branch `/ai:build` makes: `feature` → `feature/`, `bug` → `fix/`, `chore`,
`spike` and `docs` → `chore/`. An `epic` is split into native sub-issues by `/ai:plan` and never
built itself; a `spike` is investigated and answered with a comment and follow-up tickets.

A guard hook checks Claude's Bash commands and file edits (Edit, Write, MultiEdit, NotebookEdit)
and blocks each of these named default rules:

| Rule | Blocks |
|---|---|
| `no-merge` | PR merges (`gh pr merge`, merge calls through `gh api`) |
| `no-force-push-protected` | force-pushes to protected branches (`AI_PROTECTED_BRANCHES`, default `main,master`) |
| `secrets` | likely secrets (known token shapes such as AWS or GitHub keys, private keys, a long credential-like value assigned to a `password`/`token`/`api_key` name) in a commit's message or added lines, or in the title or body of `gh pr`/`gh issue` `create`, `edit` or `comment`. Placeholders such as `<token>`, `${TOKEN}` or `your-key-here` pass |
| `self-edit` | changes, by a file tool or a Bash write (`>`, `tee`, `sed -i`, `cp`, `mv`, `rm`, `git rm`/`restore`/`checkout --`, ...), to the guard hook and its `hooks.json`, the project config `docs/agents/ai.json` (`/ai:setup` changes it through `scripts/config.py`, which has no option for `guardrails`), Claude Code settings (`.claude/settings.json`, `settings.local.json`, `managed-settings.json`) or CI pipelines (`.github/workflows/`, `.gitlab-ci.yml`, `azure-pipelines.yml`, `Jenkinsfile`, `.circleci/`, `bitbucket-pipelines.yml`). A human makes those changes |
| `destructive-outside-worktree` | `rm -r`/`rm -f`, `find -delete`, `git reset --hard` and `git clean -f` aimed outside the git worktree Claude runs in (the system temp directory is allowed); the same command inside the worktree runs |
| `conventional-commit` | commit messages that are not Conventional Commits |
| `conventional-pr-title` | PR titles that are not Conventional Commit headers |
| `branch-name` | new branch names that don't match `AI_BRANCH_PATTERN` (default `<feature\|fix\|chore>/<slug>`) |

Core rules, which can't be disabled: `no-force-push-protected`, `secrets`, `self-edit`.

Because `self-edit` covers `docs/agents/ai.json`, an agent can't turn a guardrail off, raise the
preset or allow itself to merge by editing the config. `/ai:setup` (which only you can start)
writes it with `scripts/config.py set`, a command you see and approve (unless your permission
settings allow it without asking); the
`guardrails` object has no `config.py` option, so you edit it by hand.

A project adds rules, or turns off non-core ones, in the `guardrails` object of its
`docs/agents/ai.json`:

```json
"guardrails": {
  "rules": [{"name": "no-terraform-apply", "pattern": "\\bterraform\\s+apply\\b", "reason": "Apply from CI."}],
  "disable": ["branch-name"]
}
```

A project rule blocks any Bash command line its `pattern` (a Python regex) matches, with
`[<name>] <reason>`, and is logged like the defaults. A core rule in `disable`, a rule without a name
or valid pattern, or one reusing a default rule's name is ignored, and the hook shows a warning.
The hook catches mistakes; it is not a security boundary, and branch protection on GitHub still
applies. Weakening tests to make a check pass can't be detected by a hook; reviewers check for it.

The block message starts with the rule name, e.g. `[branch-name] Branch name ...`. Each block is
also appended as one JSON line to `.ai/<branch>/guard-log.jsonl` in the ticket's worktree (git-ignored
with `.ai/`, see [setup.md](setup.md)): `time`, `rule`, `command` (`<redacted>` for a `secrets`
block), `branch`, `ticket` (the number in
the branch name), `phase` (the first line of `.ai/<branch>/phase`, if that file exists) and `reason`
(the Bash call's description, if any). Without a `.ai/<branch>/` directory nothing is logged and the
block still happens. Conventions: [plugins/ai/conventions.md](../plugins/ai/conventions.md).

