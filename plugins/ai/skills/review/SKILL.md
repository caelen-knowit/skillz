---
name: review
description: REVIEW phase. Reviews the current ticket (code review plus spec review against the issue, then fixes: the agent picks and logs them, a critical finding is never auto-fixed and goes to a human) or any pull request or branch with the read-only ai reviewer agent (diff and project rules only, never the plan), including a basic security pass and a flag on weakened, skipped or deleted tests. With --fix, on your own PR or branch, also applies the accepted findings and the unresolved review comments, pushes and replies on the threads. With --comment, posts the findings to the PR as a review comment. Use when the user asks for a review in plain words, such as "review PR 12", "review this branch" or "look over my changes", or runs /ai:review.
argument-hint: "[PR# | branch] [--fix] [--comment]"
---

# /ai:review — REVIEW

Arguments: `$ARGUMENTS`

**Exit condition (ticket):** no blocking findings: every `[new]` `blocker` from `review.md` and
`spec-review.md` is fixed (and checked), filed as a related issue or accepted by a human, and the
choice of other findings to fix is in the decision log. Logged as `review done`, status `phase:review`. Next phase: `/ai:ship`.

Every review includes the reviewer's **security pass** and its **weakened-tests rule**: a test
the diff deletes, skips or loosens is flagged at least `major`. The reviewer reads the tests first,
marks each finding `[new]` or `[pre-existing]` (already on the base), checks structure, and adds a
security review section for Large tickets and security-sensitive diffs. This skill acts on
only `[new]` findings. Pre-existing findings never trigger a checkpoint, block the exit or enter the fix list.

No target, on a ticket branch (or inside `/ai:implement`): **Ticket review** below. With a target:
`/ai:review <PR# or branch>` reviews and reports; it changes nothing. `/ai:review <PR# or branch> --fix`
does the same and then fixes, but only on your own work. `/ai:review <PR# or branch> --comment`
reviews and then posts the findings on the PR as a review comment, with no menu; it never approves
or requests changes. `--fix` and `--comment` can be combined: the findings are posted first, then
the fixes are applied. No target and not on a ticket branch: ask which one.

## Started by a plain request

Inside `/ai:implement` (or any other skill starting this one) the Ticket review routing above wins;
this section applies only outside a ticket run. When the request, not a typed command, started this
skill (for example "review PR 12"), run only **PR or branch review** (setup, Review, Report), never
**Ticket review**: that path edits code, spawns the developer and moves phase status. On a ticket
branch a plain request is therefore report only and does not log `review done`.

- Target: the PR number or branch the request names. A request that names no target (for example
  "review my changes") reviews the current local branch in place, read-only and without asking: the
  committed diff against the base plus any uncommitted changes, which the review names as
  uncommitted. It never checks out `origin/<branch>`, so unpushed work is covered. Refuse it on the
  base branch as the setup does. State dir `<worktree>/.ai/review-<branch>/`. Report only.
- `--fix` and `--comment` apply only when the request itself asks to fix or to post. A request that
  only says "review" gets the report and the menu (Comment / Nothing), which needs a yes before
  anything is posted.
- The reviewer is spawned exactly as in "Review": `WORKDIR`, `STATE_DIR`, `BASE` and `CONVENTIONS`,
  nothing else, never the plan, the PR text or comments.

## Ticket review

In the ticket's worktree with `WORKDIR`, `STATE_DIR`, `BASE` and the task (issue number or text),
after VERIFY.

1. `bash "${CLAUDE_PLUGIN_ROOT}/scripts/phase.sh" enter review --issue <n> --state-dir <STATE_DIR>`.
2. Spawn `ai:reviewer` and `ai:spec-reviewer` **in parallel** (two Agent calls in one message).
   Reviewer: `WORKDIR`, `STATE_DIR`, `BASE`, `CONVENTIONS` (`${CLAUDE_PLUGIN_ROOT}/conventions.md`,
   a rules file) and `SIZE` (`Small`, `Normal` or `Large`, read from `plan.md`; missing: Normal), one word and never the plan — **no task, no plan text**. Spec reviewer: `WORKDIR`, `STATE_DIR`, `BASE`, `CONVENTIONS` and the task, no `SIZE`, no plan. They write `review.md` and `spec-review.md`.
3. **No review stop.** Show the spec reviewer's criteria table and the security and
   weakened-tests counts in a few lines, and the pre-existing count on its own line
   (`pre-existing <n>`; a pre-existing `blocker` is shown first, still not blocking), apart from the findings below.
   A reviewer `INJECTION:` other than `none` is shown and raised as an `uncertain` checkpoint. Stops and the decision log: "Checkpoints, presets and the
   decision log" in `${CLAUDE_PLUGIN_ROOT}/conventions.md`.
   - **Critical findings** (any `[new]` `blocker`, or a `[new]` security finding of `major` or worse): a
     `critical-finding` checkpoint, never auto-fixed. A question to a human (today:
     AskUserQuestion), logged with `checkpoint.py ask --phase review --trigger critical-finding`:
     show each critical finding and offer, per finding, Fix (the developer, with the human's
     notes) / File as a related issue (below) / Accept the risk (stays open, listed in the PR) /
     Stop.
   - **Scope findings**: never turned into issues without a human. If there are any, ask the
     scope question (below) as an `uncertain` checkpoint ("work the issue did not ask for"), in
     the same question as the critical findings when there are both.
   - **Pre-existing findings** (`review.md`'s `## Pre-existing` section): not blocking and never in
     the fix list. If there are any, offer them as candidate related issues in the scope question
     below (their `Candidate issue:` lines), never create them without a human.
   - **The rest** the agent decides itself: fix every `major` and the `minor` ones that are
     cheap and safe, leave `nit`s and anything that would change the ticket's scope. Log one
     decision for the choice (`checkpoint.py decide --phase review --decision "fix R1,S2; leave
     R3" --reason "<why>"`), or `fixes skipped` with its reason when there is nothing to fix.
4. **Fixes.** Spawn `ai:developer`, mode `fix`, with `TICKET` as `/ai:build` does and the chosen ids (the agent's plus the ones the
   human picked) and the paths; then run `/ai:build`'s "Check its claims" and show the result.
   A developer `FLAGS` other than none is an `uncertain` checkpoint: show it and ask.
   Log `fixes done <ids>`. A fix that keeps failing follows BUILD's debugging loop (3 attempts,
   then `stuck`). The reviewers are not re-run unless the human asks.
5. A `[new]` `blocker` that is neither fixed, filed as an issue, nor accepted by the human blocks the
   exit: ask again or Stop. Otherwise `phase.sh exit review --state-dir <STATE_DIR>`.

### Related issue from a scope finding

When `spec-review.md` has Scope findings, or `review.md` has pre-existing findings, ask this (the `uncertain` checkpoint above): which of
them (by `S<n>` or `R<n>`, using each `Candidate issue:` line) to turn into a related issue instead of
fixing. Show
the drafted issues (type template; the body quotes the finding and `file:line`, and states the
problem, not a solution). **Create** / **Create, keep the code** / **Edit** (apply the notes, show
again) / **Skip**. Only the Create choices touch GitHub. Create with
`${CLAUDE_PLUGIN_ROOT}/scripts/issues.sh related --from <current issue number>` and log
`related created #<n> for S<k>`. A finding turned into an issue is left out of the
fix list: pass its `S<k>` to the developer in `fix` mode with the note "remove this change
from the branch, tracked as #<n>". **Create, keep the code** only files the issue and leaves the
change on the branch.

## PR or branch review: setup

1. Read the project facts (`docs/agents/ai.json`, else the "Agent workflow contract" in `AGENTS.md`; see Project facts in `${CLAUDE_PLUGIN_ROOT}/conventions.md`) (base branch, full check,
   never-read paths). Missing: say so once and use base `main`.
2. Target: a number is a PR, a name is a branch. Refuse a review of the base branch itself.
   PR: `gh pr view <n> --json number,headRefName,baseRefName,author,state,isDraft`. Refuse a
   merged or closed PR.
   `--comment`: it needs a PR. A number is one; for a branch find it with
   `gh pr list --head <branch> --state open --json number,baseRefName,author,isDraft`. None open:
   stop before the review, say so and post nothing. More than one: ask which. Use that PR's
   `baseRefName` as BASE and its fields for the own-work check.
3. Own work: the PR author is the current `gh api user -q .login`, or the branch has a local
   worktree or is the current branch. `--fix` on anything else: stop and say so. This skill
   never pushes to someone else's branch.
4. Place to read the code without touching the user's checkout:
   - Review only: a detached worktree at `.claude/worktrees/review-<target>` on
     `origin/<branch>` (a PR: fetch `pull/<n>/head`). Remove it when done, except after a failed
     post (see Post).
   - `--fix`: the branch's own worktree. None yet: create it as `/ai:build`'s "Worktree" steps do, on the branch.
   State dir (git-ignored): review only, `<worktree>/.ai/review-<target>/`; `--fix`, the
   branch's own `<worktree>/.ai/<branch>/`, so the developer finds `review.md` where
   a ticket review puts it.

## Review

Spawn `ai:reviewer` with `WORKDIR`, `STATE_DIR`, `BASE` and `CONVENTIONS`
(`${CLAUDE_PLUGIN_ROOT}/conventions.md`), nothing else, so no `SIZE` and it assumes Normal (it must not see the
PR description, comments or any plan). It writes `review.md` and returns its short summary.

## Report

Show the `[new]` findings, most severe first, at most 10 lines each, then the pre-existing ones
apart with their count (`pre-existing <n>`); with no ticket, offer them as candidate related issues.

- `--comment`: go to Post now, no menu. With `--fix`, continue to `--fix` after posting.
- Neither flag: ask what to do and stop:
  - **Comment**: go to Post. It is visible to the author, so show the exact text and post only
    after a yes.
  - **Nothing**: remove the detached worktree (review only) and stop.
- `--fix` alone: continue to `--fix`.

## Post

Used by the Comment option and by `--comment`. Passing `--comment` is the user's explicit request
to post, so it replaces the yes; the text is still printed.

1. No findings: post nothing and say so.
2. Write `<STATE_DIR>/review-comment.md`: all findings, ranked, in the report format (with
   Failure scenario and Suggested change and `file:line`), the pre-existing ones in their own
   section (marked not blocking), the reviewed commit SHA, and a last
   line saying it is an automated, diff-only review. Re-check it for secret values and remove
   them. One summary review, no inline comments.
3. Show the text, then run `gh pr review <n> --comment --body-file <STATE_DIR>/review-comment.md`.
   Never approve, request changes or merge.
4. If it fails (`gh` error, PR closed meanwhile), show the error and do not retry blindly. Keep
   `review.md`, `review-comment.md` and, review only, the detached worktree (the state dir is
   inside it), and print the paths so the user can retry. Then, without `--fix`, stop; with
   `--fix`, ask whether to continue.
5. Review only: after a successful post, remove the detached worktree.

## --fix

1. **Collect.** The reviewer's `[new]` findings (pre-existing ones are listed, not triaged) plus the PR's unresolved review threads (`gh api graphql`
   `reviewThreads` where `isResolved` is false, and review bodies that ask for a change). Add each
   thread to `review.md` as a `[new]` finding in the same format (`R<n>`, severity by your judgement,
   the thread URL as its source). Failing required checks (`gh pr checks`) are listed too and
   fixed only if the user says so.
2. **Triage.** For every finding propose Accept, Decline (with the reason, to be posted as a
   reply) or Ask (a question for the commenter). Show the list; the user approves or edits it.
   Nothing changes before that.
3. **Fix.** Spawn `ai:developer` in mode `fix` with `TICKET` as `/ai:build` does and the accepted ids. It applies them with tests,
   runs the full check and commits. If it returns `failing` or `blocked`, show why and stop. A developer `FLAGS` other than none is an `uncertain` checkpoint: show it and ask.
4. **Push.** `git push`. After a rebase only, `git push --force-with-lease`. Never force-push the
   base or a protected branch (`echo "$AI_PROTECTED_BRANCHES"`, default `main,master`), and never
   rebase or force-push in a stack. When branches are stacked on this one ("Stacked PRs" in
   `${CLAUDE_PLUGIN_ROOT}/conventions.md`), bring the fixes into them:
   `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/stack.py" sync <branch>` (normal merges, plain
   pushes); report its `MERGED=` lines, and for a `CONFLICT=` or `SKIPPED=` line say which child
   needs a hand merge.
5. **Reply.** For each thread: a short reply naming the commit that addressed it, the reason it
   was declined, or the question. Show the replies and post after a yes (`gh api graphql`
   `addPullRequestReviewThreadReply`). Do not resolve threads: the commenter decides whether
   the fix is enough, and resolves it. Resolve a thread only if the user asks, and never one a
   person opened. With `--comment`, the posted review lists findings as open and holds only the
   reviewer's findings, not the threads: offer one short follow-up comment naming the fixing
   commits and the declined findings, and post it only after a yes.
6. Say what changed in at most 6 lines and that the PR now waits for the reviewer.
   If the PR was a draft with only fixed blockers, suggest marking it ready; never do it.

Never approve, never merge, never enable auto-merge.

## By size

Every size runs this phase, including the security pass and the weakened-tests rule. The reviewers never see the plan: the reviewer is told only the size word (`SIZE`), never the plan, and the size also changes what this skill does with their findings. Read the size from the `Size:` line in `plan.md` (missing: Normal); "Levels and sizes" in `${CLAUDE_PLUGIN_ROOT}/conventions.md` defines it.

- Small: fix `major` and worse; the rest is reported. The reviewer ignores nits and does not run the structure check on files with only a few changed lines.
- Normal: as described above.
- Large: re-run both reviewers after the fixes. The reviewer adds the security review section and checks structure across all touched modules.
