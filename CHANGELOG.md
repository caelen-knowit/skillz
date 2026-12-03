# Changelog

## Unreleased

### Other

- The `/` menu descriptions of the typed-only commands and the plugin description are one short
  line each; the rules stay in the skill bodies.
- Skills point to `conventions.md` for where the project facts live, how the local tracker
  works and how size is read, instead of repeating it.
- `/ai:ship`'s clean-up steps are numbered 1 to 6 (were 0, 0a, 1 to 4), and BUILD, REVIEW,
  SHIP and `/ai:implement` say why behind four rules: the claim check, the reviewer never seeing
  the plan, no rebase in a stack, and passing paths to agents.
- `/ai:next` pre-approves the read-only `gh` and `git` commands of its survey (`allowed-tools`).
- `/ai:discuss` words each question so that "yes" accepts the recommended answer, with an
  example and the reason.
- `evals/` holds behaviour evals for `discuss`, `spec` and `next` in the skill-creator format.

## 0.1.0 (2026-11-30)

First public release of the `ai` plugin in the `skillz` marketplace. Install with
`/plugin marketplace add caelen-knowit/skillz`, then `/plugin install ai@skillz`.

### Features

- Seven SDLC phases, each with a command, an exit condition and a `phase:*` status on the ticket:
  `/ai:spec` (DEFINE), `/ai:plan` (PLAN), `/ai:build` (BUILD), `/ai:test` (VERIFY),
  `/ai:review` (REVIEW), `/ai:ship` (SHIP) and `/ai:retro` (LEARN). `/ai:implement <#>` runs a
  ticket from its current phase to the end.
- `/ai:discuss` thinks an idea through before the ticket; `/ai:next`, `/ai:debug` and
  `/ai:release` round out the commands. `review` and `debug` also start on a plain request such
  as "review PR 12"; every other command runs only when typed.
- `/ai:setup` writes the committed project config (`docs/agents/ai.json`): tracker (GitHub Issues
  or local markdown), preset, full check, base branch, never-read paths, Definition of Ready and
  Done, optional UI, performance budget, deploy and knowledge vault.
- Checkpoints instead of per-phase stops (can't be undone, uncertain, stuck, critical review
  finding), with `supervised` and `autonomous` presets. Every other decision is logged; merging
  stays human by default.
- Guardrails enforced by a hook: no merges, no force-pushes to protected branches, no secrets in
  commits, PRs or issues, no edits to the guardrails or CI, no destructive commands outside the
  worktree, conventional commits, branch names and PR titles. Every block is logged.
- Ticket levels (epic, ticket) and sizes (Small, Normal, Large) that scale the depth of every
  phase. PLAN splits oversized tickets into sub-issues; dependent slices become stacked PRs,
  merged together by collapse.
- Test-first BUILD (a bug fix starts with a failing test), a design review and test strategy in
  the plan, VERIFY per acceptance criterion with optional browser QA, accessibility and
  performance checks, and a reviewer that reads tests first, separates pre-existing findings and
  runs a security pass next to a spec reviewer.
- LEARN posts a retro on the ticket (or saves it to a knowledge vault) and proposes improvements
  as issues. Each PR gets a Run stats line, and a sanitised run-metrics record is kept.
- Adopted community skills (Matt Pocock's `skills`, Addy Osmani's `agent-skills`, Garry Tan's
  `gstack`) are credited with their upstream and licence in `PROVENANCE.json` and
  `THIRD_PARTY_NOTICES.md`.
