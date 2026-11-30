# AGENTS.md

## Agent skills

### Issue tracker

Issues are tracked in this repo's GitHub Issues, using the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default triage labels: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.

## Release

Read by `/ai:release`. This repo releases through a workflow: a maintainer runs it by hand, it opens a `chore(release): <version>` PR from a GitHub App bot, and merging that PR tags and publishes. See `docs/contributing.md` ("Releases").

- **Version files:** listed in `.github/release/version-files.json` (today `plugins/ai/.claude-plugin/plugin.json`, `version`). Claude Code only offers an update when it changes. The release PR bumps them; never bump them in a feature or fix PR.
- **Changelog:** `CHANGELOG.md`, Keep a Changelog format. The release workflow generates the entry from the squash-merged PR titles, using `.github/release/changelog-entry.md`; feature PRs do not edit it.
- **Tag:** `v<version>` on the release PR's merge commit, created by the workflow (`.github/workflows/release.yml`) when that PR merges.
- **GitHub release:** title `v<version>`; notes come from `.github/release/release-notes.md`: the version's entry from the merged `CHANGELOG.md`, the install or upgrade commands (`/plugin marketplace add caelen-knowit/skillz`, `/plugin install ai@skillz`), and a link to `CHANGELOG.md` at the tag.
- **Until #14 lands:** release this repo with the workflow, not by preparing the release PR with `/ai:release`.
- **Not part of a release:** the per-skill versions in `PROVENANCE.json`. A PR that changes what a skill does bumps that skill's version itself.
