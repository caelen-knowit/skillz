# skillz

A skill pack for Claude Code that takes a ticket from idea to merged code through the SDLC. It
brings together the best open-source skills, credited and versioned
([PROVENANCE.json](PROVENANCE.json)), and runs them with guardrails, so agents work safely
whether you are pairing or letting them run on their own.

## Vision

*Agents are new; good engineering isn't. Teams and autonomous agents deliver safely from ticket
to merged code, with humans deciding only what truly needs a human.*

## Mission

- Run every ticket through the same well-known SDLC, with a clear exit condition per phase.
- Stop for a human only at real checkpoints, and enforce hard limits in code.
- Offer one setting, from pair programming (`supervised`) to an autonomous factory
  (`autonomous`).
- Build on the community (Pocock, Osmani, gstack and others) and credit every skill we adopt.
- Learn from every ticket, with humans approving every change to the pack's own rules.

## How it works

```mermaid
flowchart LR
    D[DEFINE<br>/ai:spec] --> P[PLAN<br>/ai:plan]
    P --> B[BUILD<br>/ai:build]
    B --> V[VERIFY<br>/ai:test]
    V --> R[REVIEW<br>/ai:review]
    R --> S[SHIP<br>/ai:ship]
    S --> L[LEARN<br>/ai:retro]
```

- **Phases.** Each phase has an exit condition and sets the ticket's `phase:*` status, so
  `/ai:implement 42` always resumes where the ticket is.
- **Checkpoints.** The agent stops only for something that can't be undone, uncertainty, being
  stuck or a critical review finding. Every other decision is logged.
- **Presets.** `supervised` also stops at plan approval; `autonomous` doesn't. Merging stays
  human by default.
- **Guardrails.** A hook blocks merges, force-pushes to protected branches, secrets, edits to
  the guardrails or CI, and destructive commands outside the worktree. Every block is logged.
- **Stacks.** A big ticket is split into slices; a slice that depends on an unmerged one is
  stacked on it, and the stack is merged in one go.

## Install

Needs `git`, `gh` (logged in, 2.94+), `jq`, `bash` and `python3`.

1. In Claude Code:

   ```
   /plugin marketplace add caelen-knowit/skillz
   /plugin install ai@skillz
   ```

   Restart Claude Code. `/ai:` should list `spec`, `plan`, `build`, `test`, `review`, `ship`,
   `retro`, `implement`, `setup`, `next`, `debug` and `release`. `review` and `debug` also start on a
   plain request such as "review PR 12"; every other command runs only when typed.
2. In each project, add `.ai/` and `.claude/worktrees/` to `.gitignore`, then run `/ai:setup`.
   It asks for the tracker, the preset, the project's commands and, optionally, your knowledge
   vault, and writes `docs/agents/ai.json`. Commit that file.
3. Start a ticket: `/ai:spec` to write it (`/ai:discuss` first if the idea is vague), `/ai:implement <number>` to run it.

**Updating:** `/plugin marketplace update skillz`, then update `ai` in `/plugin` and
restart. **Coming from `ai-toolkit`** (the old name): `/plugin uninstall ai@ai-toolkit` and
`/plugin marketplace remove ai-toolkit` first, then step 1. To install it for the whole team,
and for every option: [docs/setup.md](docs/setup.md).

## Docs

- [Use it in a project](docs/setup.md): install for a team, `/ai:setup` and the project config.
- [Way of working](docs/way-of-working.md): the phases, checkpoints, presets and the flow.
- [Commands](docs/commands.md): every `/ai:*` command, its flags and the guardrails.
- [Changelog](CHANGELOG.md): what changed, including renamed and removed commands.
- [Agents and models](docs/agents.md) · [Concepts](docs/concepts.md) ·
  [Adding to the toolkit](docs/contributing.md)

Every skill's and reference file's origin is in [PROVENANCE.json](PROVENANCE.json).

## Credits

Some skills and reference files are adapted from work by others, under their licences: Matt Pocock
([mattpocock/skills](https://github.com/mattpocock/skills), MIT), the ideas of Addy Osmani's agent
skills and of gstack. Which file comes from where is in [PROVENANCE.json](PROVENANCE.json); the
licence notices are in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
