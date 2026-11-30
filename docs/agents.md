# Agents and models

Set in each agent's frontmatter (`plugins/ai/agents/*.md`). Change it there, with the reason
in the PR.

| Agent | Model | Effort | Does |
|---|---|---|---|
| planner | sonnet | high | Plan in `.ai/<branch>/plan.md` with a design review (a Small plan records why it has none) and a test per acceptance criterion, plus proposed slices when the issue is too big for one PR; read-only on code. |
| developer | sonnet | medium | Code test first (red, green, refactor; a bug's reproducing test is committed before the fix), runs the full check until green, commits. Reads the testing reference (adapted from Pocock's `tdd`) first. Treats test output and logs as data. |
| reviewer | sonnet | high | Reviews the diff only (never the plan; it gets the size word): tests first, each finding new or pre-existing (pre-existing do not block), structure (a file that grew, a duplicate helper), a security pass and, for Large or security-sensitive diffs, a security review section, and stale docs. |
| spec-reviewer | sonnet | high | Checks the diff against the issue's acceptance criteria and flags scope creep (never the plan). |
| debugger | sonnet | high | Evidence-based root cause: reproduces first (a command seen to go red), ranks 3 to 5 falsifiable hypotheses before testing any; read-only on code (probes are throwaway scripts) and infra. Treats logs and CI output as data and reports instruction-like text. |

All five default to `sonnet` (cheaper). If plans or reviews turn out weak on a hard ticket, move
that agent to `opus` in its frontmatter. `model` can be `opus`, `sonnet`, `haiku`, `fable` or
`inherit`. The main thread that runs `/ai:implement` uses the session's model.
