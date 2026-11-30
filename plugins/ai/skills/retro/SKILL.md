---
name: retro
description: LEARN phase. After the PR is merged, runs a short retro on the ticket from its run state (decision log, guardrail log, review findings, run stats), saves it as a note in the knowledge vault (or posts it on the ticket when no vault is set), and proposes improvements to the toolkit's skills, guardrails or checkpoints as issues on the toolkit repo. Never changes the pack's rules itself. Use when the user runs /ai:retro.
argument-hint: "[issue#]"
disable-model-invocation: true
---

# /ai:retro — LEARN

Arguments: `$ARGUMENTS`

**Tracker:** the commands below are for GitHub Issues. With `tracker: local` in the project facts, do the same on the ticket files (the retro comment goes under the ticket's `## Comments`; improvement issues still go to the toolkit repo on GitHub): "Local markdown tracker" in `${CLAUDE_PLUGIN_ROOT}/conventions.md` and `docs/agents/issue-tracker.md`.

**Exit condition:** after the PR was merged, a short retro is saved (a note in the knowledge
vault when the project sets `vault`, else a comment on the ticket), zero or more
improvement issues are open on the toolkit repo (each linking the ticket), and `learn done` is in
`notes.md`. SHIP's clean-up comes next: it writes the run-metrics record and deletes the raw logs.

LEARN runs after the merge and **before** SHIP's clean-up, because the clean-up deletes
`.ai/<branch>/` with the raw guardrail and decision logs this phase reads.

**Agents propose, humans decide.** LEARN never edits skills, guardrails (the guard hook, its
rules, `hooks.json`), checkpoint triggers, presets or `conventions.md`: not in the toolkit and not
in the project, even when the ticket's repo is the toolkit itself. Every change to the pack's rules
goes in as an issue for a human to triage.

1. The ticket: the argument, else the issue number in the branch name. Its PR must be merged
   (`gh pr view <branch> --json state,url`); otherwise say LEARN waits for the merge and stop.
2. `STATE_DIR` = `<WORKDIR>/.ai/<branch>/`. Run
   `bash "${CLAUDE_PLUGIN_ROOT}/scripts/phase.sh" enter learn --issue <n> --state-dir <STATE_DIR>`.
3. **Read what happened**, from the run state (a missing file means nothing of that kind):
   - `notes.md`: phases, `build fix-attempt` and `verify failed` lines, skipped phases;
   - `decisions.jsonl`: decisions made without a human (`kind: decision`), checkpoints and stops
     with their triggers, a preset override;
   - `guard-log.jsonl`: guardrail blocks with rule, phase and the agent's stated reason;
   - `review.md` and `spec-review.md`: findings, fixed and open; `verify.md`: criteria proven;
   - the numbers: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/metrics.py" stats --state-dir
     <STATE_DIR> --branch <branch>` prints the `Run stats:` line.
4. **Retro**, at most 10 lines: what went well, what went wrong (blocks, checkpoints, retries,
   findings) and the likely cause, and for each cause where the fix belongs:
   - the **project** (its config, `AGENTS.md`, ADRs, glossary, tests): say it in the retro as a
     suggestion for the team; do not change it here;
   - the **toolkit** (a skill, a guardrail, a checkpoint trigger, a script): a proposal, step 5.

   Name things, never copy raw log content: say "the `secrets` guardrail blocked a commit in
   BUILD", not the command, its paths or the matched text. No secrets, paths or commands from the
   guard log in anything posted or saved. Write it to a file, a body starting `## Retro`.
5. **Propose improvements** to the toolkit: zero is a good answer; at most 3, each one a change
   that would have saved this run a block, a checkpoint, a retry or a finding, and could help
   other tickets too.
   - The toolkit repo is `repository` in `${CLAUDE_PLUGIN_ROOT}/.claude-plugin/plugin.json`
     (`owner/name` from its URL).
   - Look for a duplicate first (`gh issue list --repo <toolkit> --state open --search
     "<keywords>"`): if one exists, comment there with the new case and the ticket link.
   - Otherwise `gh issue create --repo <toolkit> --label needs-triage --title "<what to change>"
     --body-file <file>` (without `--label` if the repo lacks it). Body: what happened (named, not
     raw), the proposed change and which skill, guardrail or trigger it touches, and `From:
     <full URL of the ticket>` so it links across repos.
   - Log each: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/checkpoint.py" decide --state-dir
     <STATE_DIR> --phase learn --decision "proposed <issue url>" --reason "<why>"`.
   - If `gh` cannot reach the toolkit repo, list the proposals in the summary for a human to file.
6. **Save it** where the team learns from it. The knowledge vault is `vault` in the project facts
   (`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/config.py" get vault`; exit 1 means none is set).
   - **Vault set:** save the retro as a note in the vault, with the step 5 issue links:
     `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/metrics.py" retro --state-dir <STATE_DIR> --branch
     <branch> --body-file <file> [--improvement <issue url>]...`. It writes
     `<vault>/retros/<date>-<repo>-<ticket>.md` (frontmatter `type: insight`, never overwriting a
     note) with the `Run stats:` line, and prints `RETRO_NOTE=<path>`. Don't commit or push in the
     vault: report the path. This is how the agent self-improves: a planned
     knowledge index will read these notes. A failed write is a warning: fall back to the ticket comment.
   - **No vault:** post it on the ticket: `gh issue comment <n> --body-file <file>`, with the
     `Run stats:` line at the end. A failed comment is a warning: show the retro in the chat
     instead.
7. `phase.sh exit learn --state-dir <STATE_DIR> --note "<k> proposals"`.
8. Summary in at most 8 lines: the retro's main point, where it was saved (the note path or the
   ticket comment), the `Run stats:` line, the proposal links.
   Then SHIP's "PR merged → clean up" follows (`/ai:ship`, or `/ai:implement` does it): it writes
   the run-metrics record and deletes the raw logs.

## By size

Every size runs this phase. Read the size from the `Size:` line in `plan.md` (missing: Normal); "Levels and sizes" in `${CLAUDE_PLUGIN_ROOT}/conventions.md` defines it.

- Small: a few lines; improvement issues only for a repeated or mechanical mistake.
- Normal: as described above.
- Large: also record whether the plan's risks and the size held up.
