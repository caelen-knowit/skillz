---
name: spec
description: DEFINE phase. Draft a GitHub issue (feature, bug, chore, spike, docs or epic) in the toolkit's own template from an idea, bug report or the conversation, show it for approval, then create it and set its phase status. Uses the project's GitHub template only when asked. States the problem and acceptance criteria, never the solution. Use when the user runs /ai:spec.
argument-hint: "[feature|bug|chore|spike|docs|epic] [--project-template] <idea, bug report or context>"
disable-model-invocation: true
---

# /ai:spec — DEFINE

Arguments: `$ARGUMENTS`

**Tracker:** the commands below are for GitHub Issues. With `tracker: local` in the project facts, do the same on the ticket files: "Local markdown tracker" in `${CLAUDE_PLUGIN_ROOT}/conventions.md` and `docs/agents/issue-tracker.md`.

**Exit condition:** a ticket in the tracker with observable acceptance criteria, status
`phase:define`. Next phase: `/ai:plan <n>` (or `/ai:implement <n>`, which runs PLAN to LEARN).

Do this in the main thread, which has the conversation's context. Open thinking before a ticket
exists happens in `/ai:discuss`, before this command; this command turns the result into the ticket.

1. Type: the first word if it is one in the table below, else decide from the description and
   say which you chose. No description → ask for one.

   | Type | For | Label | Next step after creating |
   |---|---|---|---|
   | `feature` | New or changed behaviour | `enhancement` | `/ai:implement <n>` |
   | `bug` | Something broken | `bug` | `/ai:implement <n>` (or `/ai:debug` first) |
   | `chore` | Maintenance: dependencies, CI, tooling, refactor, tech debt, a dead-code sweep | `chore` | `/ai:implement <n>` |
   | `spike` | A time-boxed question to answer before deciding | `spike` | Investigate, post findings as a comment, open follow-ups with `/ai:spec` |
   | `docs` | Missing or wrong documentation | `documentation` | `/ai:implement <n>` |
   | `epic` | Work too big for one PR; split into child issues | `epic` | `/ai:plan <n>` to create the child issues as sub-issues |

2. Read the Issues section of `${CLAUDE_PLUGIN_ROOT}/conventions.md`. Template: always
   `${CLAUDE_PLUGIN_ROOT}/templates/issue-<type>.md`, even if the project has its own under
   `.github/ISSUE_TEMPLATE/`. Use the project's template instead only when the arguments contain
   `--project-template` or the user says to use the project's template. Then take the one for
   that type, or the closest one (and say so), and fall back to the plugin's if there is none.
   Say which template you used.
3. Feature only, Definition of Ready and Definition of Done: fill each from what the user gave,
   else from the Definition of Ready / Done in the project facts (`docs/agents/ai.json`, else the "Agent workflow contract" in `AGENTS.md`; see Project facts in `${CLAUDE_PLUGIN_ROOT}/conventions.md`) (one checkbox per item).
   No Definition of Ready from either: remove that section. No Definition of Done from either:
   fill it from the Default Definition of Done in `${CLAUDE_PLUGIN_ROOT}/conventions.md`, one
   checkbox per item. Other types never get these sections.
4. Read only enough code and docs to name affected components and constraints correctly. Check
   for duplicates: `gh issue list --search "<keywords>" --state all --limit 10`. For an epic,
   propose the child issues as one line each, each sized to one PR (they are linked as
   sub-issues after creation, by `/ai:plan`).
5. Show the title and body in full, plus possible duplicates. Ask: Create / Edit / Cancel.
   Acceptance criteria missing or not observable: say so and offer Edit first; a ticket without
   them does not meet the exit condition.
6. On Create: write the body to a scratch file and run
   `gh issue create --title "<title>" --body-file <file>`, adding the type's label only if
   `gh label list --search <label>` shows the repo has it (never create labels). Then set the
   phase status: `bash "${CLAUDE_PLUGIN_ROOT}/scripts/phase.sh" enter define --issue <n>` (pass
   on its warning if `TRACKER=failed`). Print the URL and the type's next step from the table.

## By size

Every size runs this phase. Size does not exist yet: PLAN sets it, so nothing here scales and
every ticket gets the same template.

- Small: as described above.
- Normal: as described above.
- Large: as described above; a ticket too big for one PR is split in PLAN, not here.
