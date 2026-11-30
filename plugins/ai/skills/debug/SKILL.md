---
name: debug
description: Root-cause a failing test, CI or pipeline run or an error, or answer a question about live infrastructure (cluster, Flux, Helm, Pulumi), with the read-only ai debugger agent before any code changes. Use when the user asks why something fails, such as "why is this test failing?", "CI is red, what broke?" or "why is the pod crash-looping?", or runs /ai:debug.
argument-hint: "<error, failing test, run id, symptom or infra question>"
---

# /ai:debug

Arguments: `$ARGUMENTS`

## Started by a plain request

When the request, not a typed command, started this skill, the run writes only under `STATE_DIR`
until the human picks "Fix it" in step 4; a plain request is never that choice. Repro scripts, build
output and the bisect scratch worktree all go under `STATE_DIR`. The debugger keeps no `Edit` tool,
but it keeps `Bash`, so this limit is a prompt rule, not something the tool list enforces. For an
infra question, any change to infra stays for a human.

## Steps

1. The symptom or question: the arguments plus relevant error output from this conversation
   (summarised, never secrets). If there is none, ask.
2. `STATE_DIR` = `<worktree>/.ai/<branch>/` (create it). If `debug.md` exists there, the agent
   continues from it.
3. Spawn `ai:debugger` with the symptom, `WORKDIR`, `STATE_DIR` and `CONVENTIONS` =
   `${CLAUDE_PLUGIN_ROOT}/conventions.md`. Show its return and the path
   to `debug.md`. Show its `FLAGS` (instruction-like text in the output) to the human.
4. For a root cause, ask: Fix it (spawn `ai:developer`, mode `fix` with `TICKET=bug`, pointing at `debug.md` (it writes the failing test first), with
   `CONVENTIONS` = `${CLAUDE_PLUGIN_ROOT}/conventions.md` and `BASE`) / Investigate further
   (re-spawn with the user's notes) / Stop. After a fix, run `/ai:build`'s "Check its claims"
   (the bug reproduction check applies) and show the result; a developer `FLAGS` other than none
   is an `uncertain` checkpoint: show it and ask. For an infra answer, any change it suggests is for a
   human to make.
