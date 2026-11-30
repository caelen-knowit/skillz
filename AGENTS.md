# AGENTS.md

## Agent skills

### Issue tracker

Issues are tracked in this repo's GitHub Issues, using the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default triage labels: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.

## Release

Read by `/ai:release`. How this repo ships a new version of the `ai` plugin:

- **Version file:** `plugins/ai/.claude-plugin/plugin.json` (`version`). Claude Code only offers an update when it changes, so bump it on every release, including the first one. Never bump it in a feature or fix PR.
- **Changelog:** `CHANGELOG.md`. Feature PRs may add notes under `## Unreleased`; the release turns that heading into `## <version> (<date>)`.
- **Tag:** `v<version>` on the release PR's merge commit.
- **GitHub release:** title `v<version>`; notes are the version's grouped changelog entry, the install or upgrade commands (`/plugin marketplace add caelen-knowit/skillz`, `/plugin install ai@skillz`), and a link to `CHANGELOG.md` at the tag.
- **Not part of a release:** the per-skill versions in `PROVENANCE.json`. A PR that changes what a skill does bumps that skill's version itself.
