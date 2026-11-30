# 1. Phase command names

- **Status:** accepted; partly superseded by [ADR 0002](0002-adopt-community-skills-per-phase.md) (`/ai:discuss` returns)
- **Date:** 2026-11-24
- **Issue:** #29 (part of #25) in the pre-release tracker (issue numbers in this ADR predate the public repo)

## Context

The toolkit is being reorganised around seven SDLC phases: DEFINE, PLAN, BUILD, VERIFY, REVIEW, SHIP and LEARN (#25). Each phase needs a command, and one command needs to run a ticket through all of them.

The pack takes the best ideas from Matt Pocock's `skills`, Addy Osmani's `agent-skills` and Garry Tan's `gstack`, so names that people already know from those packs are worth reusing. The commands they use:

| Phase | Osmani | gstack | Pocock | `ai` before |
|---|---|---|---|---|
| DEFINE | `/spec` | `/office-hours` | `/grill-with-docs`, `/to-spec` | `/ai:issue`, `/ai:discuss` |
| PLAN | `/plan` | `/plan-eng-review` (and other `/plan-*` reviews) | `/to-tickets` | `/ai:triage`, plan stage |
| BUILD | `/build` | `/build-check` | `/tdd`, `/implement` | `/ai:start`, execute stage |
| VERIFY | `/test` | `/qa` | none | none |
| REVIEW | `/review` | `/review`, `/cso` | `/code-review` | `/ai:review` |
| SHIP | `/ship` | `/ship`, `/land-and-deploy` | `/pr` | `/ai:ship` |
| LEARN | none | `/retro`, `/learn` | `/retro` | none |
| Run all | `/build auto` | a chain of skills | `/implement`, `/implement-spec` | `/ai:implement` |

## Decision

**Phase commands:**

| Phase | Command |
|---|---|
| DEFINE | `/ai:spec` |
| PLAN | `/ai:plan` |
| BUILD | `/ai:build` |
| VERIFY | `/ai:test` |
| REVIEW | `/ai:review` |
| SHIP | `/ai:ship` |
| LEARN | `/ai:retro` |

The docs keep the phase names for the stages. The commands use the verbs people already know, the same way Osmani's DEFINE phase has a `/spec` command.

- **`plan`, not `triage`.** Checking whether a ticket is ready and splitting it become the first step inside PLAN. Pocock's `/triage` means moving issues between labels; a second meaning would confuse people.
- **`test` means "prove it works".** It shows every acceptance criterion is met, not just that tests pass. Writing tests stays in BUILD (TDD).
- **`retro`, not `learn`.** It's the known name for the activity, and `learn` stays free for the knowledge plugin.

**Running everything: `/ai:implement <#>`, resuming from where the ticket is.** It reads the ticket's current phase (its status in the tracker, plus the local run state) and continues from there through LEARN. DEFINE produced the ticket, so it isn't part of the run.

**No `auto` flag.** The project's preset (`supervised` or `autonomous`) decides how often a run stops. Osmani's `/build auto` behaves like `supervised`. A per-run override, `--preset supervised|autonomous`, applies to one ticket only and is recorded in the run metrics.

**Old names are removed with no aliases:**

| Old | New |
|---|---|
| `/ai:issue` | `/ai:spec` |
| `/ai:triage` | `/ai:plan` |
| `/ai:start` | `/ai:build` |

**Support commands** stay outside the phases, and only where no phase covers the job:

| Command | Job |
|---|---|
| `/ai:setup` | Configures a project |
| `/ai:next` | Picks the next ticket nothing blocks |
| `/ai:debug` | Investigates failing CI or production problems outside a ticket |
| `/ai:release` | Bundles many tickets into a version |

**Dropped:**
- `/ai:discuss`: grilling covers open-ended thinking. (Reversed by [ADR 0002](0002-adopt-community-skills-per-phase.md): it returns.)
- `/ai:sweep`: a dead-code sweep is a normal ticket.

## Consequences

- Users of Osmani's pack see the commands they know.
- `/ai:implement` keeps its name and now means "run this ticket to the end, from wherever it is". That means each phase must update the ticket's status in the tracker.
- Command names and phase names differ for three phases (DEFINE/`spec`, VERIFY/`test`, LEARN/`retro`). The way-of-working doc must show the mapping.
- Removing the old names without aliases breaks muscle memory once. It's acceptable while the repo is private, has few users, and the changelog lists the renames.
- `mattpocock-skills` is installed alongside, so `/implement` (Pocock's) and `/ai:implement` (ours) both exist. The docs must say which one is this project's way of working (#32).
