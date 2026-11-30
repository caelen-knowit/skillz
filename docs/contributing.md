# Adding to the toolkit

Everything lives in `plugins/ai/` so one install brings it all:

```
plugins/ai/
  skills/<name>/SKILL.md    # becomes /ai:<name>; description says when to use it
  agents/<name>.md          # subagent: prompt, tools, model
  commands/<name>.md        # plain saved prompt (prefer a skill)
  hooks/                    # hooks.json + scripts
  scripts/                  # helpers the skills call (start.sh, ship.sh, issues.sh, phase.sh, config.py,
                            #   checkpoint.py, metrics.py, runstate.py, stack.py, tracker.py, release_docs.py)
  templates/                # issue and PR templates
```

- Keep skills generic; project-specific facts belong in the project's config
  (`docs/agents/ai.json`, see Project facts in `plugins/ai/conventions.md`), its rules in its `AGENTS.md`.
- Every skill is typed-only (`disable-model-invocation: true`) except `review` and `debug`, which are read-only until the human chooses a change. A new skill keeps the key unless it is added to the allow-list in `tests/test_skill_invocation.py` in the same PR.
- Add a row to the command table in [commands.md](commands.md) and update
  [way-of-working.md](way-of-working.md) if the flow changes.
- A phase skill states its exit condition at the top, sets the ticket's status with
  `scripts/phase.sh enter <phase>` when it starts and logs `phase.sh exit <phase>` when the exit
  condition is met. DEFINE (`/ai:spec`) is the exception: it runs before the ticket has a
  worktree or `.ai/<branch>/`, so it only sets the tracker status (`enter define --issue <n>`) and
  logs no `exit`; PLAN's start marks it done.
- Renaming or removing a command: add it to the "Renamed or removed" table in `CHANGELOG.md`.

See [concepts.md](concepts.md) for when to use a skill, agent, command or hook.

To add a line every session should see (e.g. a pointer to a knowledge index), add it to
`block()` in `plugins/ai/hooks/session_start.py` with a test in `tests/test_session_start.py`;
keep it to one short line, the block is capped at 2,000 characters.

## Record where each skill comes from

Every skill folder in `plugins/ai/skills/` needs an entry in [PROVENANCE.json](../PROVENANCE.json)
at the repo root, keyed by the folder name. When you add, rename or remove a skill, update the
manifest in the same PR. `tests/test_provenance.py` fails if a folder has no entry or an entry has
no folder.

- A skill written here: `"<name>": {"origin": "original", "version": "0.1.0"}`.
- A skill taken from another repo is `copied` (used as is) or `adapted` (changed here). It also
  needs `upstream` with the repo, the path of the skill in that repo, the ref (a tag or commit,
  never a branch) and the licence:

  ```json
  "<name>": {
    "origin": "adapted",
    "version": "0.1.0",
    "upstream": {"repo": "https://github.com/<owner>/<repo>", "path": "skills/<name>", "ref": "v1.2.0", "licence": "MIT"}
  }
  ```

  Then add the upstream copyright and licence notice to
  [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md): one `## ` section per upstream repo, with
  the repo URL and a `Copyright (c)` line. `tests/test_provenance.py` fails if a repo named in the
  manifest has no such section.
- A chain (an upstream that itself adapted another) makes `upstream` a list of those objects, one
  per repo; each is checked and each needs its notice.
- A copied or adapted reference file (under `plugins/ai/references/`) goes in the `references`
  section, keyed by its path under `plugins/ai/`, with the same fields as a skill:
  `"references/testing.md": {"origin": "adapted", "version": "0.1.0", "upstream": {...}}`. The
  test fails for a reference file with no entry, and for an entry with no file.
- Ideas written in your own words are not recorded here; credit them in the ADR that chose them.

`version` is the skill's own version, separate from the plugin version below: bump it in the PR that
changes what the skill does.

## Run the check

The full check is `python3 -m unittest discover -s tests`, run from the repo root. It needs only
Python 3 (3.10+), bash, git and jq: no network, no `gh` (the scripts' tests put a fake `gh` on
PATH) and no git identity. CI runs the same command on every pull request (any base branch, so
stacked PRs too) and on every push to `main`; a red check blocks merging once the repo requires it.

A test that needs a temp directory uses `make_tmp` from `tests/support.py`, never a bare
`tempfile.mkdtemp()`. `tests/test_temp_hygiene.py` fails with the module name and the leftover
entries if a test leaves anything in the temp directory.

## Develop the plugin

```bash
claude plugin validate .                            # marketplace manifest
claude plugin validate plugins/ai                   # plugin manifest, agents, skills, hooks
claude --plugin-dir ~/code/skillz/plugins/ai   # try local changes in any project
python3 -m unittest discover -s tests               # the full check: hook, script, provenance and setup tests (fake gh)
```

Changes go through PR review. Don't bump `version` in a feature or fix PR. A feature PR that
changes what users type or see may add a short note under `## Unreleased` in `CHANGELOG.md`.

## Release a new version

Run `/ai:release` on an up-to-date `main`. It reads this repo's rules from the Release section of
[AGENTS.md](../AGENTS.md), opens a `chore(release): <version>` PR, and after the merge offers
the tag, the tag push and the GitHub release, each behind its own yes. Then update the installed
plugin: `/plugin marketplace update skillz`, then update `ai` in `/plugin`.
