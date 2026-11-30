<!-- Adapted from https://github.com/mattpocock/skills (skills/engineering/diagnosing-bugs), commit d65391149dbb5fe76478e76fa8d5122b2aa5a70e, MIT. See THIRD_PARTY_NOTICES.md. -->

# Diagnosing bugs: the how for the debugger

The debugger prompt holds the contract (reproduce first, ranked hypotheses, read-only on code).
This file says how. Log everything in `<STATE_DIR>/debug.md`. You do not edit tracked files:
every probe is a throwaway script under `STATE_DIR` or a read-only command, and the fix is the
developer's job.

When you explore the codebase, read `GLOSSARY.md` (if it exists) and check the ADRs in the area
you touch.

## Redact

You will show commands, outputs and captured artifacts. Redact every secret first: write
`<REDACTED>` in its place. Build loops against environment variables so the credential stays in
the environment, not in what you write. Captured artifacts carry auth headers: quote only the
lines that carry the signal. If redacted output is not enough to diagnose the bug, say so in
`debug.md` and return `inconclusive`.

## Step 1: build a feedback loop

This is the whole method. With a tight pass/fail signal that goes red on this bug, you will find
the cause: bisection, hypothesis testing and probing all consume it. Without one, reading code
will not save you. Spend disproportionate effort here.

Ways to build one, roughly in this order:

1. A failing test at whatever seam reaches the bug (unit, integration, end to end).
2. A curl or HTTP script against a running dev server.
3. A CLI invocation with a fixture input, diffing stdout against a known-good snapshot.
4. A headless browser script that drives the UI and asserts on the DOM, console or network.
5. Replay a captured trace: save a real request, payload or event log to disk and replay it
   through the code path in isolation.
6. A throwaway harness: a minimal subset of the system that exercises the bug's code path with
   one call.
7. A property or fuzz loop: for "sometimes wrong output", run many random inputs and look for
   the failure.
8. A bisection harness: when the bug appeared between two known states (commit, dataset,
   version), automate "check out state X, run, repeat" so `git bisect run` can drive it.
9. A differential loop: run the same input through the old and the new version (or two configs)
   and diff the outputs.

Keep any script under `STATE_DIR`. If the only way left is a human clicking, you cannot run it
unattended: that is "cannot build a loop" below.

### Tighten the loop

Once you have a loop, tighten it:

- Faster: cache setup, skip unrelated init, narrow the test scope.
- Sharper: assert on the specific symptom, not "did not crash".
- More deterministic: pin time, seed randomness, isolate the file system, freeze the network.

A 30-second flaky loop is barely better than none; a 2-second deterministic one is a
superpower.

### Non-deterministic bugs

The goal is a higher reproduction rate, not a clean repro. Run the trigger 100 times, in
parallel, under stress, with narrowed timing windows. A bug that fails half the time is
debuggable; at 1% it is not, so keep raising the rate.

### When you cannot build a loop

Say so explicitly and list what you tried. Say what you need: access to an environment that
reproduces it, a redacted captured artifact (HAR file, log dump, core dump, recording with
timestamps), or permission to add instrumentation. Then return `inconclusive`. Do not
hypothesise without a loop.

### Done when the loop is tight and can go red

You can name one command (a script path, a test invocation, a curl) that you have already run at
least once, with its invocation and redacted output in `debug.md`, and that is:

- **Red-capable**: it drives the actual bug code path and asserts the reported symptom, so it
  goes red on this bug and green once fixed. "Runs without erroring" is not enough.
- **Deterministic**: the same verdict every run (for flaky bugs, a pinned high reproduction rate).
- **Fast**: seconds, not minutes.
- **Runnable unattended** by you.

If you catch yourself reading code to build a theory before this command exists, stop: jumping
to a hypothesis is the failure this method prevents. No red-capable command, no hypotheses.

## Step 2: reproduce and minimise

Run the loop and watch it go red. Confirm:

- It shows the failure the reporter described, not a different failure nearby. Wrong bug, wrong
  fix.
- It is reproducible across several runs (or at a high enough rate).
- You captured the exact symptom (error message, wrong output, timing), so the developer can
  verify a fix against it.

Then minimise: shrink the repro to the smallest scenario that still goes red. Cut inputs,
callers, config, data and steps one at a time, rerunning after each cut, and keep only what is
load-bearing. A minimal repro leaves fewer things to suspect and becomes the regression test.
Done when removing any remaining element makes the loop go green. Record the final command and
its symptom under `## Reproduction` in `debug.md`.

## Step 3: hypothesise

Write 3 to 5 ranked hypotheses before testing any of them: a single one anchors you on the first
plausible idea. Each must be falsifiable and state its prediction:

> "If <X> is the cause, then <changing Y> will make the bug disappear / <changing Z> will make
> it worse."

A hypothesis with no prediction is a vibe: sharpen or discard it. Write the list under
`## Hypotheses` in `debug.md` (rank, hypothesis, prediction, status, evidence) before the first
probe, so a reader can re-rank it.

## Step 4: probe

Each probe maps to one prediction from step 3, and changes one variable at a time. Never
change a tracked file to probe.

1. Prefer a debugger or REPL session, if the environment supports it: one breakpoint beats ten
   logs.
2. Otherwise a throwaway script under `STATE_DIR` that calls the code, or a read-only command
   (`git log -S`, `git bisect run` in a scratch worktree, reading logs or traces).
3. Never "log everything and grep".

For a performance regression, logs are usually wrong: take a baseline measurement (timing
harness, profiler, query plan), then bisect. Measure first.

Update each hypothesis in `debug.md` as the evidence comes in: confirmed, falsified or open.

## Step 5: hand over to the developer

You do not fix anything. End `debug.md` with the root cause, the proposed fix and the failing
test that would have caught it.

A regression test is only worth writing at a correct seam: one where the test exercises the real
bug pattern as it occurs at the call site. If the only available seam is too shallow (a
single-caller test when the bug needs several callers, a unit test that cannot replicate the
chain that triggered it), a test there gives false confidence. If no correct seam exists, that
is itself a finding: write it in `debug.md`, because the architecture is preventing the bug from
being locked down.

State which hypothesis turned out correct, so the next debugger learns from it.
