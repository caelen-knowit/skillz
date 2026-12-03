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

The full check is `python3 -m unittest discover -s tests`, run from the repo root. It needs
Python 3 (3.10+), bash, git and jq, plus the pinned packages of the release script (commitizen
and its dependencies, see Releases): no network once they are installed, no `gh` (the scripts' tests put a fake
`gh` on PATH) and no git identity. CI installs the packages with
`pip install --require-hashes -r .github/release/requirements.txt`, then runs the same command on
every pull request (any base branch, so stacked PRs too) and on every push to `main`; a red check
blocks merging once the repo requires it.

Locally, without the packages the release tests are skipped with a message naming the install
command; with the environment variable `CI` set they fail instead. To run everything, let `uv` make
the environment: `uv run --no-project --with-requirements .github/release/requirements.txt python3 -m unittest discover -s tests`
(this does not verify the hashes; the `pip install --require-hashes` line above does).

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

Changes go through PR review. Don't bump `version` in a feature or fix PR, and don't edit
`CHANGELOG.md` there: the release workflow does both (see Releases).

## Releases

A maintainer starts a release on demand; nothing is pushed directly to `main` and nothing runs on a
schedule. The flow has two stages in one workflow (`.github/workflows/release.yml`):

1. **Run the workflow by hand** (Actions, "release", from `main`) with a `bump` input: `auto`
   (default), `patch`, `minor` or `major`. It works out the version from the squash-merged PR
   titles since the last `v*` tag, bumps the version files, writes a changelog entry, runs the
   full check and opens a `chore(release): <version>` PR from `chore/release-<version>`, authored
   by the release GitHub App. If nothing is releasable or the full check fails, it changes nothing
   and says why in the run summary. An explicit `patch`, `minor` or `major` forces a release only
   when something is releasable; with `auto` the commits decide.
2. **A human reviews and merges that PR.** Edit `CHANGELOG.md` in the PR if the entry needs it.
   commitizen lists a breaking change (`feat!:`) under its type with no marker, so add
   **BREAKING** to those lines by hand.
   On merge the workflow checks that the version files and `CHANGELOG.md` hold the version, runs the
   full check, tags `v<version>` on the squash commit and publishes the GitHub release; GitHub
   generates the release notes (`gh release create --generate-notes`).

With `auto`, `fix` gives a patch, `feat` a minor, and a breaking change (`!` in the PR title; the
squash commit's body is empty, so a `BREAKING CHANGE:` footer never reaches `main`) a minor while the version is 0.x (`major_version_zero`), so `auto`
never produces 1.0.0; choose `major` by hand for that, then remove `major_version_zero` from
`cz.json`. The repository allows squash merges only, with the PR title as the commit subject
(a repository setting): commitizen reads the commit subjects since the last tag with its own
conventional-commit rules, and `CHANGELOG.md` is in its own format (`## v0.2.0 (2026-12-02)`,
then `### Added`, `### Fixed`, `### Changed`), so a release inserts the new entry above the
latest one.

The pieces:

- [cz.json](../cz.json): the one settings file ([commitizen](https://commitizen-tools.github.io/commitizen/) finds it at the repo root): tag format `v$version`, the change types, and `version_files`, the files that carry the version (`path:regex`, today `plugins/ai/.claude-plugin/plugin.json:"version"`). Add a manifest there and the next release bumps it, with no code change.
- [release.py](../.github/release/release.py): a thin wrapper the workflow calls. `plan` (the next version, `cz bump --get-next`; exit 10 and a reason on stderr if nothing is releasable), `prepare` (`cz bump --version-files-only --changelog`: no commit, no tag) and `verify` (exit 11 and the reasons unless the version files and `CHANGELOG.md` hold the version; `--title "chore(release): X"` takes the version from a PR title). With `--github`, `plan` and `verify` write their outputs to `$GITHUB_OUTPUT` (`plan` also writes the release PR body), and a reason goes to the step summary: `plan --github` exits 0 when nothing is releasable (the workflow skips its later steps), while `verify --github` exits 11 when the check fails or the PR title is bad, so the run after the merge is red and nothing is tagged. A missing `GITHUB_OUTPUT`, `GITHUB_STEP_SUMMARY` or `RUNNER_TEMP` is an error (exit 1). Tested in `tests/test_release.py` against throwaway git repos.
- [requirements.in](../.github/release/requirements.in) and [requirements.txt](../.github/release/requirements.txt): the one direct dependency (`commitizen==4.20.1`) and the lock with every package and its hashes. Install with `pip install --require-hashes -r .github/release/requirements.txt` (Python 3.10 or newer). To update: change `requirements.in`, then `uv pip compile --generate-hashes --python-version 3.10 .github/release/requirements.in -o .github/release/requirements.txt`, and commit both.

Try it locally without changing anything (needs `uv`):
`uv run --no-project --with-requirements .github/release/requirements.txt python3 .github/release/release.py plan --bump auto`.

One-time setup by a human: create a GitHub App with Contents and Pull requests read and write,
installed on this repo only; add the repository variable `RELEASE_APP_ID` and the secret
`RELEASE_APP_PRIVATE_KEY`; allow squash merges only; require the `check` status on `main`.
The App token (not `GITHUB_TOKEN`) opens the PR so that `check` runs on it.

Publishing a tag and a release is not undone by reverting the PR: delete the release and the tag
(`git push origin :refs/tags/v<version>`) by hand, then revert the release PR. Afterwards update
the installed plugin: `/plugin marketplace update skillz`, then update `ai` in `/plugin`.
