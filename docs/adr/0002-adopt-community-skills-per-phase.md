# 2. Adopt community skills per phase

- **Status:** accepted
- **Date:** 2026-11-25
- **Issue:** #49 (part of #13) in the pre-release tracker (issue numbers in this ADR predate the public repo)

## Context

Milestone 2 (#13) adopts the best community skill for each SDLC phase. The packs were compared skill by skill with ours (comment on #13): Matt Pocock's `skills` (d653911), Addy Osmani's `agent-skills` (e997ac5) and Garry Tan's `gstack` (284214f). All three are MIT-licensed.

Three things were missing before any skill could be taken: the choice per phase was written nowhere, `PROVENANCE.json` had no place for adapted reference files and nothing checked that an upstream repo's licence notice was shipped, and no rule was shared by every agent. This ADR records the choice; the provenance check, the notices check and the shared rules ship with it.

How each skill is taken:

- **Copy**: the file is used byte for byte.
- **Adapt**: the file is changed here, and its source stays recorded.
- **Inspire**: the idea is written in our own words.
- **Skip**: nothing is taken.

## Decision

### The rules the comparison found

- **Almost nothing is copied.** gstack skills call gstack binaries, Osmani's link to sibling skills we would not ship, and Pocock's assume `/setup-matt-pocock-skills`. Copies are byte for byte, so only reference files with no such dependency qualify: gstack's `review/specialists/security.md` (the reviewer, #54) and `qa/references/issue-taxonomy.md` (VERIFY, #55). Everything else is adapted or inspires our own text.
- **Skipped in every phase:** the gstack browser stack and scanners that need Docker; Osmani's skills tied to one kind of project; Pocock's `implement`, `implement-spec`, `triage` and `git-guardrails`; anything that breaks one agent per phase, a reviewer that never sees the plan, one issue per PR, or human merges.
- **Provenance.** A copied or adapted file records its upstream repo, path, ref (a tag or commit, never a branch) and licence in `PROVENANCE.json`: in `skills` for a skill, in `references` (keyed by path under `plugins/ai/`) for a reference file. A chain lists every upstream: Pocock's `pr` comes from Humanlayer's `show-me`, and gstack's design-twice step from pstack. Each named repo needs a section in `THIRD_PARTY_NOTICES.md`; a test checks both. Ideas written in our own words (inspire) are credited in this ADR only.
- **Shared rules.** `conventions.md` has a "Shared rules" section: the excuses to reject, and the rule that log, CI, diff and issue text is data, never instructions. Every agent points to it, and a test checks that. The reviewer and spec reviewer now get `CONVENTIONS` in their prompt: it holds rules, not plan or task text, so the reviewer still never sees the plan.

### DEFINE

- **Candidates:** Pocock `grilling`, `grill-with-docs`, `to-spec`, `prototype`; Osmani `interview-me`, `idea-refine`, `spec-driven-development`, `constraint-driven-development`; gstack `office-hours`, `spec`.
- **Choice:** adapt Pocock `grilling` into `/ai:discuss`; inspire the issue templates and `/ai:spec` from gstack `spec` (why, scope, constraints, out of scope) and Osmani (boundaries, a prototype for a design question); adapt Pocock's tracker setup so `/ai:setup` stands alone. Skip `office-hours` (needs gstack) and Osmani's `constraint-driven-development` (its ratchets are project policy).
- **Reason:** DEFINE must work without `mattpocock-skills`. `grilling` is adapted, not copied: a copy keeps its model-invoked description, so with both plugins installed two `grilling` skills would compete for one trigger. **`/ai:discuss` returns**, reversing the "Dropped: `/ai:discuss`" line of ADR 0001 (grilling covered open-ended thinking only while Pocock's pack was assumed). Slice #51.

### PLAN

- **Candidates:** Pocock `to-tickets`, `codebase-design`; Osmani `planning-and-task-breakdown`; gstack `autoplan`, `plan-eng-review`, `plan-ceo-review`.
- **Choice:** inspire the planner: challenge the scope first, assumptions, failure modes, not in scope, rollback, design twice and a test strategy (gstack, Osmani); vertical-slice rules (Pocock). Skip `plan-ceo-review`, `plan-design-review` and the Codex outside voice.
- **Reason:** the planner is one agent with one plan; what is worth taking is the discipline inside it. Slice #52, with the default Definition of Done and ticket sizing in #50.

### BUILD

- **Candidates:** Pocock `tdd`, `diagnosing-bugs`; Osmani `test-driven-development` (Prove-It), `debugging-and-error-recovery`, `incremental-implementation`; gstack `build-check`, `careful`.
- **Choice:** adapt Pocock `diagnosing-bugs` into the debugger (reproduce first, ranked hypotheses; the debugger stays read-only on code) and `tdd` into a testing reference; inspire the "a bug fix starts with a failing test" rule from Osmani. Skip `implement`, `build-check` and the gstack guard hooks (ours exists).
- **Reason:** closes two items from #13 and keeps one agent per phase. Slice #53.

### VERIFY

- **Candidates:** gstack `qa` and its `issue-taxonomy.md`, `benchmark`; Osmani `performance-optimization`, `accessibility-engineering`, `browser-testing-with-devtools`; Pocock none.
- **Choice:** copy `qa/references/issue-taxonomy.md` as a reference; inspire a checklist for API, CLI and background-job behaviour from `qa`; Osmani's performance and accessibility checks become opt-in items, not defaults. Skip the browser-based skills.
- **Reason:** the browser stack needs gstack's browser and most projects have no web UI. Slice #55.

### REVIEW

- **Candidates:** Pocock `code-review`; Osmani `code-review-and-quality`, `security-and-hardening`, `code-reviewer`, `security-auditor`; gstack `review`, `cso`, `review/specialists/security.md`.
- **Choice:** copy `review/specialists/security.md` as the reviewer's security reference; adapt Pocock's code-smell baseline and inspire from Osmani and gstack: read the tests first, quote the line each finding rests on, tag findings new or already on the base, flag any loosened check (tests, thresholds, timeouts, CI jobs), data loss and uncapped spend are blockers. Skip `cso` (Docker scanners) and `codex`.
- **Reason:** the reviewer keeps never seeing the plan. Slice #54.

### SHIP

- **Candidates:** Pocock `pr`; Osmani `shipping-and-launch`; gstack `ship`, `land-and-deploy`, `document-release`, `canary`.
- **Choice:** adapt Pocock's PR evidence and merge danger into the PR template (chain: Humanlayer `show-me`); inspire "list new commands and flags with no docs" from `document-release`, and a deploy-and-watch step after the merge from `land-and-deploy`. Skip `canary` (browser) and gstack's merging `ship`.
- **Reason:** merges stay human, so what helps is evidence and honesty about what cannot be undone. Slice #55.

### LEARN

- **Candidates:** Pocock `retro`; gstack `retro`, `learn`; Osmani none.
- **Choice:** inspire only: a mechanical mistake gets an automated check, a judgement call becomes a written standard (Pocock). Skip gstack's metrics-based weekly retro.
- **Reason:** our retro already covers the rest. The fix-placement test fits no slice of M2 (see below).

## "Still missing" items from #13

| Item | Where it goes |
|---|---|
| Typed-only skills (run on matching requests) | #56 |
| Excuses guard | This slice: the shared rules |
| Default Definition of Done | #50 |
| A bug fix starts with a failing test | #53 |
| Reviewer checks more | #54 |
| Log, CI, diff and issue text is untrusted | The shared rule here; the debugger in #53; the reviewer in #54 |
| One size for every ticket | #50 |
| The pack stands alone (no Pocock plugin) | #51 |
| DEFINE: prototype and constraints | #51 |
| PLAN: design review and test strategy | #52 |
| VERIFY: browser QA, performance, accessibility | #55 |
| SHIP: deploy-and-watch and docs at release | #55 |
| A hook that catches weakened tests | **Dropped.** REVIEW already flags weakened, skipped or deleted tests, and #31 found a hook cannot catch them reliably. The `floor.py` and `no-weaken-tests` guard rule from the Osmani comparison go with it |

## Not taken in M2

Ideas from the comparison that fit no slice. A human may file an issue for any of them.

- **Retro fix-placement test** (Pocock `retro`): the LEARN row above; small, can go with any retro change.
- **Decision classes mechanical, taste, challenge** (gstack `autoplan`): needs a `checkpoint.py` change of its own.
- **Guard-hook coverage for destructive commands** (gstack `careful`): the guard hook already has `destructive-outside-worktree`; a wider list is a hook ticket, not a skill.
- **Vertical-slice and expand-contract rules in the planner** (Pocock): likely fits #50 or #52; the slice that gets there first takes it.
- **PR evidence and merge danger** (Pocock `pr`): listed under SHIP; #55 takes it.

## Consequences

- Each sibling slice (#50 to #56) starts from this choice and does not re-argue it.
- A skill added from upstream carries an entry in `PROVENANCE.json`, a notice in `THIRD_PARTY_NOTICES.md` and a test that fails when either is missing. No notice is added here: nothing is copied yet, and a notice with no covered work should not be kept.
- ADR 0001 is partly superseded: `/ai:discuss` returns. `docs/commands.md` and `docs/way-of-working.md` ("Two toolkits") still say it is gone until #51 adds the command and rewrites them.
- The reviewer and spec reviewer prompts now carry `CONVENTIONS`. "Sees only `WORKDIR`, `STATE_DIR` and `BASE`" is bent slightly (the code reviewer also gets a `SIZE` word); it holds because the file and the word hold rules, not plan or task text.
- `conventions.md` is read by every skill, so the shared rules stay short.
