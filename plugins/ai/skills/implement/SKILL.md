---
name: implement
description: Run a ticket from its current phase to the end - PLAN, BUILD, VERIFY, REVIEW, SHIP, then LEARN after the merge - by following each phase skill in turn. Stops only at checkpoints (can't be undone, uncertain, stuck, critical review finding) and at the project preset's fixed stops (supervised - plan approval and merge; autonomous - merge only), and logs every decision made without asking. Reads where the ticket is (its phase status in the tracker plus the local run state) and continues from there, so it resumes after a pause. With no task, continues the current ticket branch. Use when the user runs /ai:implement.
argument-hint: "[issue# | description] [--preset supervised|autonomous] [--skip plan,review] [--only <phase>] [--from <phase>] [--status]"
disable-model-invocation: true
---

# /ai:implement

Arguments: `$ARGUMENTS`

`/ai:implement <#>` runs a ticket from its current phase to the end. DEFINE produced the ticket
(`/ai:spec`), so it is not part of the run. The phases, each with its own skill and exit
condition:

| Phase | Skill (`${CLAUDE_PLUGIN_ROOT}/skills/<name>/SKILL.md`) | Fixed stop |
|---|---|---|
| PLAN | `plan` (readiness and splitting first, then the plan) | `supervised`: plan approval |
| BUILD | `build` (worktree first, then test-first build) | none |
| VERIFY | `test` | none |
| REVIEW | `review`, "Ticket review" (code + spec review, then fixes) | none |
| SHIP | `ship`, "No PR yet" | merge, in every preset: the run ends and waits for it |
| LEARN | `retro` (retro, improvement proposals), then SHIP's clean-up (run metrics, raw logs deleted) | none |

On top of those, any phase stops at a **checkpoint**: `irreversible`, `uncertain` (say why),
`stuck` (same failure after 3 fix attempts), `critical-finding`, or one of the project's own.
Every stop is a question to a human (today: in the chat), logged with `checkpoint.py ask`; every
decision made without asking goes to the decision log with `checkpoint.py decide`. Both, and the
presets: "Checkpoints, presets and the decision log" in `${CLAUDE_PLUGIN_ROOT}/conventions.md`.

You can't call other `/ai:*` commands directly: read each phase's `SKILL.md` and follow it
exactly as if the user had typed it, with the paths below, including its checkpoints and the
preset's stops. Spawn agents with the Agent tool; pass paths, mode and task, **never file
contents**. Keep only each agent's short return in this thread; show it to the user with the
path of the file it wrote.

## 1. Where the ticket is

1. The task: an issue number (`12`, `#12`) or a description in the arguments. None: on a ticket
   branch the issue number in the branch name (`feature/42-...`), else the title in `plan.md`;
   on the base or a protected branch (`echo "$AI_PROTECTED_BRANCHES"`, default `main,master`)
   ask for one (suggest `/ai:spec` or `/ai:next` if there is none).
2. Setup: read the project facts (`docs/agents/ai.json`, else the "Agent workflow contract" in `AGENTS.md`; see Project facts in `${CLAUDE_PLUGIN_ROOT}/conventions.md`) (base branch, full check); none: base `main`, and suggest `/ai:setup`. Run
   `/ai:build`'s "Worktree" steps with the task: it reuses the ticket's worktree if one exists
   and gives `WORKDIR`, `STATE_DIR`, `CONVENTIONS`, `BASE`, `BRANCH`. An `epic` is refused there:
   offer `/ai:plan <n>` to split it. Then read the phase:
   `bash "${CLAUDE_PLUGIN_ROOT}/scripts/phase.sh" get --issue <n> --state-dir <STATE_DIR> --branch <BRANCH>`
   (no `--issue` for a free-text task). It prints `TRACKER` (the `phase:*` label), `LOCAL` (the
   last `<phase> started|done` in `notes.md`), `PR` and `PHASE`, where the run continues.
3. The preset: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/checkpoint.py" preset --state-dir <STATE_DIR>`
   (with `--override <p>` when `--preset <p>` was given). It prints `PRESET`, `SOURCE`
   (`override` stays for this ticket's later runs), `STOPS` and `MERGE`. Follow `STOPS` in
   every phase skill.
4. Inside the phase, the files say where it stopped: `plan.md` without `plan approved` → the
   plan step with the existing plan (no re-plan, except for a missing `Size:`, design review or Tests section); `build` started but no `build checked` after
   it → the developer again; both review files and no `fixes` event after them → the fix step
   with the existing files.
5. Say in one line where it resumes and why (`PHASE`, `PRESET`, quote the last line of
   `notes.md`). When `TRACKER` and `LOCAL` disagree, say so: the local run state wins, and
   entering the phase corrects the tracker. Uncommitted changes: an `uncertain` checkpoint (list
   them; Continue / Stop).
6. `PHASE` is `done`: say so (SHIP's clean-up if the worktree still exists). `closed`: the PR
   was closed without merging; say so and that `/ai:ship` can clean up. Stop.

`--status`: steps 1 to 5 without creating a worktree (no worktree → `PHASE` from the tracker
only). Answer in at most 6 lines: the phase, the preset, what blocks it, and the command that
runs next. Stop.

## 2. Run the phases

From `PHASE` on, in order: PLAN → BUILD → VERIFY → REVIEW → SHIP. Each phase skill sets the
ticket's status when it starts (`phase.sh enter`) and logs `<phase> done` when its exit condition
is met (`phase.sh exit`); go on to the next phase only after that, without asking. A stop the
human answers with Stop, or a phase that cannot meet its exit condition, ends the run with a
summary and the command that resumes it (bare `/ai:implement` in the worktree).

- **SHIP** opens the PR (draft or ready by the ship skill's rule, logged as a decision) and ends
  at the **merge stop**: a question to a human, "ready to merge" (or, for a draft, what keeps it
  a draft). This ticket's run ends there: merging is a human's job.
- **After SHIP**, when the ticket is a slice (a sub-issue of a split ticket or epic): under
  `autonomous`, the run goes on to the next slice without waiting for the merge. The next slice
  is the parent's first open sub-issue, in order, that has not started (no `phase:*` status past
  `define`) and whose open blockers are all slices that already have a branch (shipped, stacked
  or merged), at most one of them unmerged (a branch stacks on one parent):
  `gh issue view <parent> --json subIssues`, and each one's blockers as in
  `docs/agents/issue-tracker.md`. A slice with two unmerged blockers that both have branches is
  skipped: it waits until all but one are merged (`start.sh` would refuse it, exit 66); log
  that as a decision too. Log it (`checkpoint.py decide --phase ship --decision "next
  slice #<m>" --reason "#<n> shipped; #<m> stacks on it"`) and run section 1 with it: `start.sh`
  stacks it on its blocker's branch ("Stacked PRs" in `${CLAUDE_PLUGIN_ROOT}/conventions.md`).
  No such slice, or `supervised`: end, naming the next slice and `/ai:implement <m>`.
- **After the merge**, `/ai:implement` again finds `PHASE=learn`: follow the retro skill, then
  "PR merged → clean up" in the ship skill.

## Flags

| Flag | Effect |
|---|---|
| `--preset supervised\|autonomous` | This ticket's run only: overrides the project's preset, kept in the run state for later resumes and logged in the decision log. |
| `--skip plan` | Use an existing `plan.md` (or a plan pasted in the arguments, saved there). The plan approval still follows the preset. |
| `--skip review` | No REVIEW phase. Logged as `review skipped` and as a decision, shown in the PR, which is then opened as a draft. |
| `--only <phase>` | Run just that phase (`plan`, `build`, `verify`, `review`, `ship`), then stop. |
| `--from <phase>` | Start at that phase instead of `PHASE`, with the existing state files. |
| `--status` | Report where the ticket is and stop (see above). |

There is no `--auto`: the preset decides how often a run stops (ADR 0001). PLAN splits an oversized
ticket itself (sub-issues with `blocked by` edges) and BUILD files out-of-scope work as
`needs-triage` issues; both are logged decisions, not stops, and the run carries on with the
first slice. A ticket that isn't ready still stops (`uncertain`). BUILD always includes tests and
VERIFY the full check; neither can be skipped.

## Summary at the end of a run

`git log --oneline origin/<BASE>..HEAD`, the phase log from `notes.md`, the decisions made
without asking (`decisions.jsonl`, one line each: phase, decision), open findings (`R` and `S`),
criteria not proven (`verify.md`), skipped phases, and the next step.

Never approve or enable auto-merge; merge only when SHIP's step 7 prints `MERGE=agent`, and never
a stacked PR (a stack is merged together by a human: collapse).
