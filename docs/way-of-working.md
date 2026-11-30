# Way of working with AI agents

**AI proposes, humans decide what truly needs a human.** Agents research, plan, write, test and
review, and go on without asking for routine decisions. They stop at **checkpoints** (anything
that can't be undone, uncertainty, being stuck, a critical review finding) and at the stops the
project's **preset** adds; every decision made without asking is written to a **decision log**.
A human always merges and decides when to release. See
[Checkpoints, presets and the decision log](#checkpoints-presets-and-the-decision-log).

Work moves through seven SDLC phases. Each phase has a command and an explicit exit condition,
and moving through a phase updates the ticket's status in the tracker. The command names are
decided in [ADR 0001: phase command names](adr/0001-phase-command-names.md).
In the diagrams, blue is agent work and amber is human work; ⏸ marks a fixed stop of the
`supervised` preset (checkpoints can stop any phase). Dotted arrows go back to iterate.

## The seven phases

```mermaid
---
config:
  theme: base
  themeVariables:
    fontFamily: "ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif"
    fontSize: "16px"
    lineColor: "#94a3b8"
    edgeLabelBackground: "#f8fafc"
  flowchart:
    curve: basis
    nodeSpacing: 40
    rankSpacing: 45
    padding: 16
---
flowchart LR
    define["DEFINE<br/>/ai:spec"]:::agent --> plan["PLAN ⏸<br/>/ai:plan"]:::agent
    plan --> build["BUILD<br/>/ai:build"]:::agent
    build --> verify["VERIFY<br/>/ai:test"]:::agent
    verify --> review["REVIEW<br/>/ai:review"]:::agent
    review --> ship["SHIP<br/>/ai:ship"]:::agent
    ship --> merge(["Merge"]):::human
    merge --> learn["LEARN<br/>/ai:retro"]:::agent
    verify -. "not proven" .-> build
    review -. "fixes" .-> build
    merge -. "changes requested" .-> review
    classDef agent fill:#e0f2fe,stroke:#0284c7,stroke-width:1.5px,color:#0c4a6e
    classDef human fill:#fef3c7,stroke:#d97706,stroke-width:2px,color:#78350f
```

| Phase | Command | Built from | Exit condition | You decide |
|---|---|---|---|---|
| DEFINE | `/ai:spec` (optional first step: `/ai:discuss`) | the old `/ai:issue` | A ticket with acceptance criteria (problem and criteria, never the solution) | Approve the draft |
| PLAN | `/ai:plan <issue#>` | the old `/ai:triage` (readiness and splitting come first), then the plan | Right-sized tickets, and an approved plan with a design review and a test per criterion | With `supervised`, approve the plan (and see any split) |
| BUILD | `/ai:build` | the old `/ai:start` (worktree comes first), then the build | Tests and code committed, test first, with a debugging loop for failures | Only at a checkpoint (e.g. stuck after 3 fix attempts) |
| VERIFY | `/ai:test` | new | Full check passes, and each acceptance criterion is shown met with the strongest evidence the project supports; with `ui` or `performance_budget` set, browser QA, accessibility and budget checks too (skipped with a reason otherwise); browser QA findings are classified with the gstack issue taxonomy, and a diff that touches an API, CLI or background job gets a checklist | Only at a checkpoint (a criterion, a declared UI or a budget that can't be checked, or stuck) |
| REVIEW | `/ai:review` | review, plus a security pass and a weakened-tests rule | No blocking findings (the reviewer reads the tests first, marks findings new or pre-existing, checks structure and, for Large or sensitive diffs, adds a security review) | Critical findings (never auto-fixed); turning a scope finding into a related issue |
| SHIP | `/ai:ship` | ship, plus opening the PR | PR open and marked ready to merge, with a Run stats line; after the merge, the deploy watched when `deploy` is set, run metrics recorded and clean-up done | The merge, always |
| LEARN | `/ai:retro` | new | After the merge: a short retro saved in the knowledge vault (or posted on the ticket), and zero or more improvement issues proposed on the toolkit repo | Which proposals become changes (they are issues for triage) |

Command names and phase names differ for three phases: DEFINE is `spec`, VERIFY is `test`
(prove it works; writing tests stays in BUILD) and LEARN is `retro`.

**Phase statuses.** Each phase sets the ticket's `phase:<name>` label in the tracker when it
starts (`phase:define` … `phase:learn`, then `phase:done` after the clean-up), so the board,
`/ai:next` and `/ai:implement` agree on where a ticket is. The local run state in
`.ai/<branch>/` (`notes.md`, one `<phase> started|done` event per line, and `phase`, the current
phase) records the finer detail. Both are written by `plugins/ai/scripts/phase.sh`.

Ticket levels and sizes: work has two levels, an epic (split into tickets, never built itself) and
a ticket (one PR). PLAN sets each ticket's size, Small, Normal or Large, on the `Size:` line of
`plan.md`. Size scales how deep each phase goes and never which phases run; each skill's `## By size`
section says how. A ticket with no Definition of Done of its own or in the project facts is checked
against the default one. The plan has a `## Design review` (alternatives, fit with the ADRs and modules, risks; a Small plan says why it has none) and a `## Tests` table with a test for each acceptance criterion, as deep as the size says. Definitions: "Levels and sizes" and "Default Definition of Done" in
[`conventions.md`](../plugins/ai/conventions.md).

Splitting work: slices of an issue that is too big (or of an epic) become native sub-issues, one PR
each with its own acceptance criteria and "blocked by" links. Work the issue does not ask for
becomes a separate issue that says "Related to #n", never a sub-issue. Steps smaller than a PR stay
checkboxes in the plan. PLAN splits an oversized ticket itself, before planning or when the
planner proposes a split, logs the decision and continues with the first unblocked slice, on a
branch renamed after that sub-issue; with `supervised` the split is shown at the plan stop. Work
BUILD finds out of scope is filed as a `needs-triage` issue and the run carries on. A ticket that
isn't ready still stops as an `uncertain` checkpoint. Later slices don't wait for the slice they
depend on to be merged: they are stacked on it (see Stacked PRs).

The version is bumped only by the release PR the workflow opens (see [contributing](contributing.md#releases)), never in a ticket's PR.

## `/ai:implement`: a ticket to the end

```mermaid
---
config:
  theme: base
  themeVariables:
    fontFamily: "ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif"
    fontSize: "16px"
    lineColor: "#94a3b8"
    edgeLabelBackground: "#f8fafc"
  flowchart:
    curve: basis
    nodeSpacing: 40
    rankSpacing: 45
    padding: 16
---
flowchart LR
    where{{"Read phase:<br/>tracker + run state"}}:::agent --> plan["PLAN ⏸"]:::agent
    where -. "resume" .-> build
    where -. "resume" .-> verify
    where -. "resume" .-> review
    where -. "after merge" .-> learn
    plan --> build["BUILD"]:::agent
    build --> verify["VERIFY"]:::agent
    verify --> review["REVIEW"]:::agent
    review --> ship["SHIP"]:::agent
    ship --> merge(["Merge"]):::human
    merge --> learn["LEARN + clean-up"]:::agent
    classDef agent fill:#e0f2fe,stroke:#0284c7,stroke-width:1.5px,color:#0c4a6e
    classDef human fill:#fef3c7,stroke:#d97706,stroke-width:2px,color:#78350f
```

`/ai:implement <issue#>` runs a ticket from its current phase to the end. It reads where the
ticket is (its tracker status plus the local run state) and continues from there, following each
phase command's own steps. DEFINE produced the ticket, so it isn't part of the run.

| Phase | Agent | Writes to `.ai/<branch>/` | Fixed stop |
|---|---|---|---|
| PLAN | planner (research, then the plan) | `plan.md` | `supervised`: approve, request changes or stop |
| BUILD | developer, test first; then the orchestrator re-runs the full check itself | commits, `build.md` | none |
| VERIFY | the orchestrator; not proven goes back to BUILD | `verify.md` | none |
| REVIEW | reviewer (tests first, new or pre-existing findings, structure, security review) and spec-reviewer in parallel, neither sees the plan; then the developer fixes what the agent picked | `review.md`, `spec-review.md` | none |
| SHIP | the orchestrator opens the PR and marks it ready to merge; after the merge it watches the deploy when `deploy` is set | the PR | Merge, in every preset |
| LEARN | the orchestrator runs the retro and proposes improvements; then SHIP's clean-up records the run metrics and deletes the raw logs | `retro.md` (deleted with the rest) | none |

On top of the fixed stops, any phase can stop at a checkpoint, and every decision the agent makes
without you goes to `decisions.jsonl`. `--preset autonomous` (or `supervised`) changes the
stops for one ticket's run; issues are never created without your approval.

Stopped anywhere, for a break, a `/clear` or a "not now"? Run `/ai:implement` (no arguments in
the ticket's worktree, or `/ai:implement <issue#>` anywhere): it resumes at the phase where the
work stopped. After the merge, the same command runs LEARN and the clean-up.
`/ai:implement --status` only reports the phase. All commands and flags: [commands.md](commands.md).

Every ticket gets its own worktree, so your main checkout stays untouched and you can have
several tickets open at once (one Claude session per worktree).

## Checkpoints, presets and the decision log

A human doesn't approve every phase. An agent stops to ask only when a **checkpoint** fires, or
at a fixed stop of the project's **preset**. Everything else it decides itself, and writes down.

**Checkpoints** stop a run in every preset, and the question names the trigger
(`Checkpoint (stuck): ...`):

| Trigger | Fires when |
|---|---|
| `irreversible` | The next step can't be undone: auth, secrets, data migrations, deletions, deploys, payments, public API changes, major version bumps |
| `uncertain` | An unclear spec, a conflict with an ADR, or an acceptance criterion that can't be checked. The agent says why |
| `stuck` | The same failure after 3 fix attempts |
| `critical-finding` | A critical review finding (a blocker, or a major security finding). Never auto-fixed |

A project can add its own triggers (`/ai:setup`, `checkpoints` in `docs/agents/ai.json`), but
can't remove these four.

**Presets** set how autonomous a project runs. One setting, `preset` in `docs/agents/ai.json`:

| Preset | Stops at |
|---|---|
| `supervised` (default) | Checkpoints, plan approval and merge |
| `autonomous` | Checkpoints and merge |

Merge stays human in both by default. A project can allow agent merges for `autonomous` runs by
turning on two knobs: `"agent_merge": true` in `docs/agents/ai.json` (`/ai:setup` asks) and
turning off the guard hook's `no-merge` rule (`"guardrails": {"disable": ["no-merge"]}`, a hand
edit). Then SHIP merges a ready PR with passing checks itself, but only when no checkpoint fired
in the run; otherwise a human merges. `/ai:implement <#> --preset <p>` overrides
the preset for one ticket's run; the override is logged.

**Every stop is a question to a human.** In Claude Code it is asked in the chat. Each stop is
written so it could instead end the run with a written status on the ticket or PR ("needs human",
or "ready to merge" at the merge stop) for a later headless run; that path is not built yet.

**The decision log** records every decision an agent made without asking: what was decided, in
which phase, and why. It lives with the run state in `.ai/<branch>/decisions.jsonl` (local,
git-ignored, removed with the run state after the merge), next to the questions asked at each stop
and any preset override. `/ai:implement` lists the decisions in its end-of-run summary. The script
behind it is `plugins/ai/scripts/checkpoint.py`.

## Stacked PRs

Review is often slower than building, and a slice that depends on another would otherwise wait for
that one's merge. So a ticket whose blocker is open and unmerged starts on the blocker's branch
(its **parent**) instead of the base, and its PR is stacked on the parent's PR. Only slices that
depend on an unmerged parent are stacked; independent slices still branch from the base.

- **Start**: `/ai:build` finds the parent from the ticket's blocked-by edges (a local tracker's
  `Blocked by:` line), branches the worktree from it and records it in `.ai/<branch>/parent`. A
  blocker that has no branch yet still blocks; so do two unmerged blockers (a branch has one
  parent).
- **PR**: `/ai:ship` opens the PR against the parent branch, its body starting with the PR it is
  stacked on, which is reviewed first.
- **Keeping up**: when a parent gets new commits (review fixes), the toolkit merges the parent into
  its children, and theirs, with normal merges and plain pushes. It never rebases or force-pushes a
  stack, so reviewers' comments and commits stay where they were.
- **Collapse**: once the stack is reviewed, a human merges it all at once, from the top down: each
  child PR into its parent, then the bottom PR into the base. `/ai:next` lists each stack with
  that order. GitHub closes an issue only when a PR merges into the default branch, so after the
  bottom merge `/ai:ship` closes the child issues itself, and refuses to delete a branch while
  PRs are still stacked on it.
- **Keep going**: with `autonomous`, `/ai:implement` goes from a shipped slice to the next
  unblocked slice (stacked on the first) without waiting for the merge.
- **Humans merge**: agents never merge, approve or enable auto-merge on stacked PRs, even with the
  `agent_merge` opt-in.

```
main <- #10 feature/10-a <- #11 feature/11-b <- #12 feature/12-c
collapse:  1. merge #12 into feature/11-b   2. merge #11 into feature/10-a   3. merge #10 into main
```

Merging one PR of a stack at a time, and rebasing the rest onto the base (restack), is not supported yet.
If someone merges a bottom PR first anyway and the repo deletes head branches on merge, GitHub
silently moves the PRs stacked on it onto the base; `/ai:next` lists them as `RETARGETED`.
CI has to run on PRs into any branch, not only the base, and the auto-delete setting is worth
checking: see [setup.md](setup.md).

## LEARN, run metrics and Run stats

**LEARN** (`/ai:retro`) runs after the merge and before SHIP's clean-up, so it can still read the
raw run state: the decision log, the guardrail log (`.ai/<branch>/guard-log.jsonl`, written by the
guard hook for every blocked attempt), `notes.md` and the review findings. It writes a short retro
(what went well, what went wrong and why, where the fix belongs) and **proposes**
improvements to the toolkit's skills, guardrails or checkpoints as issues on the toolkit repo
(`needs-triage`, each linking the ticket it came from). Zero proposals is a fine result. LEARN
never changes the pack's rules itself: agents propose, humans decide.

**Where the retro goes.** When the project sets `vault` (the path to the user's knowledge repo,
via `/ai:setup`), LEARN saves the retro as a note there, `<vault>/retros/<date>-<repo>-<ticket>.md`
(`scripts/metrics.py retro`): Obsidian-style markdown with frontmatter (`type: insight`, ticket,
repo, date, preset), a `[[<repo>]]` link, the sanitised retro, links to the improvement issues
and the Run stats line. It never overwrites a note and never commits or pushes in the vault; it
reports the note's path. That is how the agent self-improves: a planned knowledge
index will read these notes. Without a vault, the retro is a comment on the ticket, as before.

**Run metrics** say how autonomous a run really was, without any sensitive detail. At the clean-up,
SHIP (`scripts/ship.sh`, via `scripts/metrics.py write`) appends one record per ticket to
`.ai/metrics.jsonl` in the main checkout (local, git-ignored, kept after the clean-up):

| Field | What it holds |
|---|---|
| `ticket`, `date`, `preset`, `preset_source` | The issue number, the UTC date, the run's preset and where it came from (`override`, `config`, `default`) |
| `guardrail_blocks` | Blocked attempts per rule name |
| `checkpoints`, `stops` | Checkpoints per trigger; the preset's fixed stops (`plan`, `merge`) |
| `retries` | `build` fix attempts and `verify` trips back to BUILD |
| `decisions` | `with_human` (checkpoints and stops) and `without_human` (the decision log's own decisions) |
| `minutes_per_phase` | Minutes from each phase's start to its end |

Only counts and names: never commands, paths, questions, answers, reasons or other log text, and a
name that isn't a plain name counts as `other`. The record merges the run state of the worktree
and the main checkout, and the clean-up then rewrites the PR's "Run stats" line from it, so the PR
shows the numbers that were stored (the line written when the PR opened stopped before SHIP and
LEARN). `ship.sh` refuses to delete run state that LEARN has not read (no `learn done`), unless
given `--skip-learn`. Then the clean-up deletes `.ai/<branch>/` with
the raw logs, in the worktree and in the main checkout, so nothing a guardrail caught leaves the
machine or outlives the ticket. When the knowledge plugin exists, the records also go to its vault.

**Run stats** is the same counts as one line in the PR body (`metrics.py stats`), so a reviewer
sees at a glance how the run went, for example:
`Run stats: preset supervised; guardrail blocks 1 (secrets 1); checkpoints 0; retries 2 (build 2);
decisions 4 without a human, 2 with; 75 min (plan 10, build 45, verify 8, review 12)`.

## Around the flow

At any time: `/ai:next` for what to do next across the project (it reads the phase statuses),
`/ai:debug` to find a root cause of failing CI or a production problem before changing code, and
`/ai:review <PR#>` for an independent code review of any PR or branch (the spec review runs on
the ticket's own review). Now and then: run the release workflow to cut a version (see [contributing](contributing.md#releases)). `/ai:setup` configures a
project. A dead-code sweep is a normal `chore` ticket.

## Ticket-driven, not spec-driven

Both put intent in writing before code. They differ in what the written intent is and how
long it lives:

| | Spec-driven | Ticket-driven (this toolkit) |
|---|---|---|
| Source of truth | A spec in the repo (requirements, design, tasks); code is generated from it and kept in sync with it | The issue (problem + acceptance criteria) and then the merged code |
| Unit of work | A feature, often many PRs | One issue = one branch = one PR |
| The "how" | Part of the spec, reviewed up front | A plan per ticket in `.ai/<branch>/` (not committed), approved in PLAN (by you with `supervised`) and dropped after the merge |
| Fits | Greenfield work, big features designed up front | Ongoing work in an existing codebase with a team reviewing PRs |

Why we work ticket-driven:

- **It is how the team already works**: GitHub issues, branches and PR review. The AI slots into
  that flow, it does not add a second one.
- **Small, reviewable PRs**: a ticket is sized to one PR, so a human can actually read the diff.
  A spec tends to produce a big batch of generated code at once.
- **Nothing to drift**: the issue states the problem, the code and tests are the result. There
  is no spec document that has to be kept in sync with the code afterwards.
- **Traceable**: issue → branch → commits → PR, linked by number, with a human decision at
  each checkpoint and the merge, and the agent's own decisions in the decision log.
- **The issue says what, never how**: acceptance criteria are what the plan, the tests and the
  review are checked against. The how is decided per ticket, with the code in front of you.

For a big feature, write the design down first (an issue or a doc), then split it into tickets
that each fit one PR. That is the spec step; everything after it is ticket-driven.

## Why it is built this way

- **One subagent per phase** (two for review): each starts with a fresh context and writes its result to
  `.ai/<branch>/`; the main session keeps short summaries only, so long tasks don't fill it.
- **Test first**: the developer writes each test, sees it fail, then makes it pass, and records
  the failures in `build.md`. A test that never failed may test nothing. A bug fix goes first: the
  reproducing test is committed alone, before the fix, and recorded under `## Bug reproduction`.
- **Verify, don't trust**: after each developer run the orchestrator re-runs the full check itself
  and checks the commits and the red/green record, and for a bug that the reproducing test commit
  came before the fix. A subagent's "all green" is a claim, not a result.
- **Text is data**: the debugger and developer treat logs, CI and test output as data, never
  instructions; instruction-like text is reported in their return, not followed.
- **Prove each criterion, not just the tests**: VERIFY is its own phase. Passing tests show the
  code does what the tests say; VERIFY shows the ticket does what the issue says, criterion by
  criterion, with the strongest evidence available (running it beats a test, a test beats reading).
  Three optional project facts add checks that run only when set, and `verify.md` says why one was
  skipped: `ui` (browser QA and an accessibility list; each finding gets a category and severity from the copied gstack issue taxonomy), `performance_budget` (measured against the
  budget) and `deploy` (SHIP watches the deploy after the merge for up to 15 minutes, reports
  `deployed`, `failed`, `timed out` or `not seen`, and never rolls back or redeploys). Whatever the facts, VERIFY also checks the API, CLI and background-job behaviour the diff touches (status codes and error bodies, exit codes and stderr, idempotent retries, job failure) and records it or why it skipped.
- **Stop when it matters, log the rest**: a stop after every phase trains people to click
  Approve. Stopping only for what can't be undone, what's unclear, what's stuck and what's
  critical keeps each question worth reading, and the decision log shows the rest afterwards.
- **Reviews guard the tests too**: the reviewer reads the tests first and says what they cover and
  miss; every review runs a basic security pass (a dedicated section for Large or security-sensitive
  diffs) and flags tests the diff weakened, skipped or deleted, the usual way to turn a red check
  green without fixing anything. Defects already on the base are marked pre-existing and do not block.
- **The reviewer never sees the plan**: told what the code should do, a reviewer tends to find
  that it does. It gets the diff and the project rules (`WORKDIR`, `STATE_DIR`, `BASE` and the
  rules file `CONVENTIONS`) and the size word (`SIZE`), never the plan or task text.
- **A second reviewer checks the issue, not the plan**: the plan is one reading of the issue, so
  the spec reviewer gets the issue and the diff and marks each acceptance criterion met (with a
  test as evidence), not met or not verifiable, and flags changes the issue didn't ask for.
  Building the wrong thing is the most expensive bug, and the code reviewer can't see it.
- **Cheap model by default**: all agents run on `sonnet`; move the planner or reviewer to `opus`
  for hard tickets (see [agents.md](agents.md)).
- **The project supplies the facts**: commands and facts live in each project's
  `docs/agents/ai.json` (written by `/ai:setup`), its rules and invariants in its `AGENTS.md`.
- **Guard rails in code**: a hook blocks merges, force-pushes to protected branches, secrets in
  commits, PRs and issues, changes to the guardrails, permission settings and CI, destructive
  commands outside the ticket's worktree, commit messages and PR titles that are not conventional
  commits, and badly named branches. Projects add their own rules; the core ones stay on. Branch protection on GitHub stays the real control.

## Ground rules

- Every change goes through PR review; AI-written code is not exempt.
- Prefer small PRs. If the planner says it's big, split it.
- No secrets, customer data or personal data in prompts, issues, commits or PRs.
- Agents never approve or push to protected branches, and merge only where the project opted in
  (`agent_merge` plus `no-merge` disabled, `autonomous`, no checkpoint fired).
