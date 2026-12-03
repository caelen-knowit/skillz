# Skill evals

Behaviour checks for the skills, in the format of Anthropic's `skill-creator` plugin
(`evals.json`: a prompt, the expected output and assertions per case). The unit tests in
`tests/` check that each `SKILL.md` *says* the right things; these check what a model *does*
when it follows one.

Only skills without side effects have a set so far: `discuss`, `spec` (it stops at its
Create / Edit / Cancel question) and `next` (read-only until a pick; needs `gh` and a repo).

Run them with `/skill-creator:skill-creator` ("run the evals in evals/<skill>"). The results
go to a workspace outside the repo; nothing here is run by the full check.
