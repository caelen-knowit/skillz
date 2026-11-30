#!/usr/bin/env python3
"""Checkpoints, the preset and the decision log: when a run stops to ask a human.

Usage:
  checkpoint.py preset [--state-dir D] [--override supervised|autonomous]
  checkpoint.py triggers
  checkpoint.py decide --state-dir D --phase P --decision TEXT --reason TEXT
  checkpoint.py ask    --state-dir D --phase P --trigger T --question TEXT [--reason TEXT]
                       [--answer TEXT]

preset prints how autonomous this run is: PRESET (supervised|autonomous), SOURCE
(override|config|default), STOPS (the fixed stops on top of the checkpoints: `plan,merge` for
supervised, `merge` for autonomous) and MERGE (human|agent). The preset is the project's
(`preset` in the config, default supervised) unless the run has an override: --override stores
one in D/preset for that ticket's run only (the config is not touched) and logs it in the
decision log (kind "override"). MERGE is agent only when all hold: the preset is autonomous, the
config sets `"agent_merge": true` (`config.py set --agent-merge true`), the config's
`guardrails.disable` turns off the guard hook's `no-merge` rule (a hand edit), and the decision
log of D holds no checkpoint, and D is not in a stack (no D/parent, and gh shows no open PRs
stacked on its branch; when gh cannot tell, human: stacks are always
merged by a human, see stack.py). Otherwise human.

triggers prints the checkpoint triggers, one per line as `<name>TAB<what fires it>`: the four
defaults (irreversible, uncertain, stuck, critical-finding), then one `project` line per entry
in the config's `checkpoints` list. The config can only add triggers: anything else under
`checkpoints` is ignored with a warning, and the defaults always apply.

decide appends a decision the agent made without asking to the decision log, D/decisions.jsonl
(D is the ticket's `.ai/<branch>/`). One JSON object per line:
  {"time": ISO UTC, "kind": "decision", "phase": P, "by": "agent", "decision": ..., "reason": ...}

ask logs a question to a human in the same file and prints QUESTION=<label> (<trigger>): <text>,
the line to put at the top of the question so the trigger is named. TRIGGER is one of the
checkpoint triggers (kind "checkpoint"; `project` only when the config adds one) or a fixed stop
of the preset, `plan` or `merge` (kind "stop"). `uncertain` and `project` need --reason. Call it
when the run stops; give --answer once the human answered (or log the answer as a new ask).
  {"time", "kind": "checkpoint"|"stop", "phase", "by": "human", "trigger", "question",
   "reason"?, "answer"?}

Exit 2 on bad usage or a broken config.
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402
import runstate  # noqa: E402
import stack  # noqa: E402
from runstate import OVERRIDE, PHASES, PRESETS  # noqa: E402

FIXED_STOPS = ["plan", "merge"]
LOG = "decisions.jsonl"
TRIGGERS = {
    "irreversible": "Can't be undone: auth, secrets, data migrations, deletions, deploys, payments, "
                    "public API changes, major version bumps",
    "uncertain": "Uncertain: an unclear spec, a conflict with an ADR, or an acceptance criterion "
                 "that can't be checked (say why)",
    "stuck": "Stuck: the same failure after 3 fix attempts",
    "critical-finding": "A critical review finding (never auto-fixed)",
}


def project_config() -> dict:
    return config.load(config.repo_root() / config.CONFIG) or {}


def non_blank(value: str) -> str:
    """An argparse type: non-blank text."""
    if not value.strip():
        raise argparse.ArgumentTypeError("must not be empty")
    return value.strip()


def append(state_dir: Path, entry: dict) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with (state_dir / LOG).open("a") as f:
        f.write(json.dumps({"time": now, **entry}) + "\n")


def project_triggers(cfg: dict) -> list[str]:
    extra = cfg.get("checkpoints", [])
    if not isinstance(extra, list) or not all(isinstance(t, str) for t in extra):
        print(f"checkpoint.py: warning: `checkpoints` in {config.CONFIG} must be a list of texts "
              "that add triggers; ignored (the default triggers always apply)", file=sys.stderr)
        return []
    return [t.strip() for t in extra if t.strip()]


def entries(state_dir: Path) -> list[dict]:
    path = state_dir / LOG
    if not path.exists():
        return []
    found = []
    for line in path.read_text().splitlines():
        try:
            found.append(json.loads(line))
        except ValueError:
            continue
    return found


def no_merge_disabled(cfg: dict) -> bool:
    """Whether the project turned off the guard hook's no-merge rule (guardrails.disable)."""
    guardrails = cfg.get("guardrails")
    disable = guardrails.get("disable") if isinstance(guardrails, dict) else None
    return isinstance(disable, list) and "no-merge" in disable


def stack_bottom(state: Path) -> bool:
    """Whether open PRs are stacked on the branch of state (`.ai/<branch>/`). True when gh can't
    tell, so an agent never merges a stack's bottom by mistake."""
    parts = state.resolve().parts
    if ".ai" not in parts:
        return True
    branch = "/".join(parts[len(parts) - parts[::-1].index(".ai"):])
    try:
        return bool(stack.open_prs_on(branch))
    except (stack.Failure, OSError, ValueError):
        return True


def cmd_preset(args: argparse.Namespace) -> int:
    cfg = project_config()
    project, source = cfg.get("preset"), "config"
    if project is None:
        project, source = config.DEFAULTS["preset"], "default"
    if project not in PRESETS:
        config.fail(f"unknown preset {project!r} in {config.CONFIG} (one of: {', '.join(PRESETS)})")
    preset = project
    state = args.state_dir
    if args.override:
        if state is None:
            config.fail("--override needs --state-dir: it applies to that ticket's run only")
        state.mkdir(parents=True, exist_ok=True)
        (state / OVERRIDE).write_text(args.override + "\n")
        phase = runstate.first_line(state / runstate.PHASE)
        append(state, {"kind": "override", "phase": phase, "by": "human",
                       "preset": args.override, "project_preset": project})
    stored = runstate.override(state) if state is not None else None
    if stored:
        preset, source = stored, "override"
    merge = "human"
    if (preset == "autonomous" and cfg.get("agent_merge") is True and no_merge_disabled(cfg)
            and state is not None and runstate.parent(state) is None
            and not any(e.get("kind") == "checkpoint" for e in entries(state))
            and not stack_bottom(state)):
        merge = "agent"
    print(f"PRESET={preset}\nSOURCE={source}\nSTOPS={','.join(PRESETS[preset])}\nMERGE={merge}")
    return 0


def cmd_triggers(args: argparse.Namespace) -> int:
    for name, what in TRIGGERS.items():
        print(f"{name}\t{what}")
    for what in project_triggers(project_config()):
        print(f"project\t{what}")
    return 0


def cmd_decide(args: argparse.Namespace) -> int:
    append(args.state_dir, {"kind": "decision", "phase": args.phase, "by": "agent",
                            "decision": args.decision, "reason": args.reason})
    return 0


def cmd_ask(args: argparse.Namespace) -> int:
    trigger = args.trigger
    if trigger in FIXED_STOPS:
        kind, label = "stop", "Stop"
    elif trigger in TRIGGERS:
        kind, label = "checkpoint", "Checkpoint"
    elif trigger == "project" and project_triggers(project_config()):
        kind, label = "checkpoint", "Checkpoint"
    else:
        known = [*TRIGGERS, "project (when the config adds one)", *FIXED_STOPS]
        config.fail(f"unknown trigger {trigger!r} (one of: {', '.join(known)})")
    if trigger in ("uncertain", "project") and not args.reason:
        config.fail(f"trigger {trigger} needs --reason: say why the run stops")
    entry = {"kind": kind, "phase": args.phase, "by": "human", "trigger": trigger,
             "question": args.question}
    if args.reason:
        entry["reason"] = args.reason
    if args.answer:
        entry["answer"] = args.answer
    append(args.state_dir, entry)
    print(f"QUESTION={label} ({trigger}): {args.question}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="checkpoint.py")
    sub = parser.add_subparsers(dest="command", required=True)
    p_preset = sub.add_parser("preset")
    p_preset.add_argument("--state-dir", type=Path)
    p_preset.add_argument("--override", choices=list(PRESETS))
    sub.add_parser("triggers")
    p_decide = sub.add_parser("decide")
    p_decide.add_argument("--state-dir", type=Path, required=True)
    p_decide.add_argument("--phase", choices=PHASES, required=True)
    p_decide.add_argument("--decision", type=non_blank, required=True)
    p_decide.add_argument("--reason", type=non_blank, required=True)
    p_ask = sub.add_parser("ask")
    p_ask.add_argument("--state-dir", type=Path, required=True)
    p_ask.add_argument("--phase", choices=PHASES, required=True)
    p_ask.add_argument("--trigger", required=True)
    p_ask.add_argument("--question", type=non_blank, required=True)
    p_ask.add_argument("--reason", type=non_blank)
    p_ask.add_argument("--answer", type=non_blank)
    args = parser.parse_args()
    commands = {"preset": cmd_preset, "triggers": cmd_triggers, "decide": cmd_decide, "ask": cmd_ask}
    return commands[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
