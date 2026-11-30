#!/usr/bin/env python3
"""Read and write the project config: the script part of /ai:setup.

The config is docs/agents/ai.json in the project (committed, next to the docs/agents/ tracker
docs). It holds the project facts the skills, agents and hooks read; see "Project facts" in the
plugin's conventions.md.

Usage:
  config.py set [--tracker github|local] [--preset supervised|autonomous] [--base-branch B]
                [--full-check CMD] [--fast-checks CMD] [--run-app TEXT] [--coverage-rule TEXT]
                [--ui TEXT] [--performance-budget TEXT] [--deploy TEXT]
                [--worktree-setup CMD] [--vault PATH] [--commit-scope S]... [--keep-current PATH]...
                [--never-read PATH]... [--worktree-copy PATH]...
                [--definition-of-ready ITEM]... [--definition-of-done ITEM]...
                [--checkpoint TRIGGER]... [--agent-merge true|false]
  config.py import-agents
  config.py tracker-doc [--tracker github|local]
  config.py get KEY

set creates the config or updates it in place: only the options given change, other keys
(also ones this script does not know) are kept, and the file is not touched when nothing
changed. A repeatable option replaces the whole list; give it once with "" to empty the list. --ui, --performance-budget
and --deploy given an empty or blank value remove the key (unset means "not declared"); every other
text option stores what it is given.
Prints CONFIG=<path>, CHANGED=yes|no and OFFER_IMPORT=yes|no. OFFER_IMPORT=yes means AGENTS.md
and CLAUDE.md both exist and CLAUDE.md does not import AGENTS.md, so Claude Code ignores
AGENTS.md: ask the user before running import-agents. set never touches either file.

import-agents appends an "@AGENTS.md" line to CLAUDE.md inside a marked section this script owns,
after the existing text, which it never changes. Safe to repeat. Prints CHANGED=yes|no.

tracker-doc writes docs/agents/issue-tracker.md, the doc that says how the skills use the tracker,
from the template in the plugin's references/ folder: the tracker is the --tracker option, else
the one in the config. It writes only when that file is missing and never overwrites one. Prints
TRACKER_DOC=<path> and CHANGED=yes|no.

get prints one fact from the config: a text value on one line, a list one item per line.
ui, performance_budget and deploy are optional: unset means the phase skips that check and says
why. preset defaults to "supervised". Exit 1 with no output when the config or the key is missing
(the caller then falls back to the "Agent workflow contract" in AGENTS.md).

Exit 2 on bad usage, on a config that is not valid JSON (never overwritten), when
import-agents lacks one of the two files, or when tracker-doc has no known tracker or template.
"""

import argparse
import json
import re
import subprocess
import sys
from typing import NoReturn
from pathlib import Path

CONFIG = Path("docs/agents/ai.json")
TRACKER_DOC = Path("docs/agents/issue-tracker.md")
REFERENCES = Path(__file__).resolve().parents[1] / "references"
DEFAULTS = {"preset": "supervised"}
TEXT = {  # key: option name
    "base_branch": "base-branch", "full_check": "full-check", "fast_checks": "fast-checks",
    "run_app": "run-app", "coverage_rule": "coverage-rule", "worktree_setup": "worktree-setup",
    "vault": "vault", "ui": "ui", "performance_budget": "performance-budget", "deploy": "deploy",
}
OPTIONAL = ("ui", "performance_budget", "deploy")  # an empty value unsets these, not the other text facts
CHOICES = {"tracker": ["github", "local"], "preset": ["supervised", "autonomous"]}
BOOLS = {"agent_merge": "agent-merge"}  # key: option name; given as true|false
LISTS = {  # key: option name
    "commit_scopes": "commit-scope", "keep_current": "keep-current", "never_read": "never-read",
    "worktree_copy": "worktree-copy", "definition_of_ready": "definition-of-ready",
    "definition_of_done": "definition-of-done", "checkpoints": "checkpoint",
}
IMPORT_LINE = re.compile(r"^\s*@(\./)?AGENTS\.md\s*$", re.MULTILINE)
IMPORT_SECTION = (
    "<!-- ai:setup begin (managed by /ai:setup; edit outside this block) -->\n"
    "@AGENTS.md\n"
    "<!-- ai:setup end -->\n"
)


def fail(message: str) -> NoReturn:
    print(f"config.py: {message}", file=sys.stderr)
    sys.exit(2)


def repo_root() -> Path:
    out = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if out.returncode != 0:
        fail("run inside a git repository")
    return Path(out.stdout.strip())


def read(path: Path) -> dict | None:
    """The config at path, None when there is none. Raises ValueError when it is unreadable or
    not a JSON object. For callers that must not exit, such as hooks."""
    if not path.exists():
        return None
    try:
        config = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise ValueError(f"{path} is not valid JSON ({e}); fix or remove it") from e
    if not isinstance(config, dict):
        raise ValueError(f"{path} must hold a JSON object")
    return config


def load(path: Path) -> dict | None:
    """The config at path, None when there is none. Exits 2 when it is not a JSON object."""
    try:
        return read(path)
    except ValueError as e:
        fail(str(e))


def cmd_set(args: argparse.Namespace) -> int:
    root = repo_root()
    path = root / CONFIG
    old = load(path)
    config = {**DEFAULTS, **(old or {})}
    for key in CHOICES:
        value = getattr(args, key)
        if value is not None:
            config[key] = value
    for key in TEXT:
        value = getattr(args, key)
        if value is None:
            continue
        if key in OPTIONAL and not value.strip():
            config.pop(key, None)
        else:
            config[key] = value
    for key in BOOLS:
        value = getattr(args, key)
        if value is not None:
            config[key] = value == "true"
    for key in LISTS:
        values = getattr(args, key)
        if values is not None:
            config[key] = [v for v in values if v.strip()]
    if config.get("tracker") == "github":
        try:
            ok = subprocess.run(["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"],
                                cwd=root, capture_output=True, text=True).returncode == 0
        except FileNotFoundError:
            ok = False
        if not ok:
            print("config.py: warning: gh cannot see a GitHub repo here (not logged in, or no remote)",
                  file=sys.stderr)
    changed = config != old
    if changed:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(config, indent=2) + "\n")
    print(f"CONFIG={path}\nCHANGED={'yes' if changed else 'no'}")
    print(f"OFFER_IMPORT={'yes' if needs_import(root) else 'no'}")
    return 0


def needs_import(root: Path) -> bool:
    agents, claude = root / "AGENTS.md", root / "CLAUDE.md"
    return agents.exists() and claude.exists() and not IMPORT_LINE.search(claude.read_text())


def cmd_import_agents() -> int:
    root = repo_root()
    claude = root / "CLAUDE.md"
    if not ((root / "AGENTS.md").exists() and claude.exists()):
        fail("import-agents needs both AGENTS.md and CLAUDE.md")
    changed = needs_import(root)
    if changed:
        text = claude.read_text()
        separator = "" if not text or text.endswith("\n\n") else ("\n" if text.endswith("\n") else "\n\n")
        claude.write_text(text + separator + IMPORT_SECTION)
    print(f"CHANGED={'yes' if changed else 'no'}")
    return 0


def cmd_tracker_doc(tracker: str | None) -> int:
    root = repo_root()
    tracker = tracker or (load(root / CONFIG) or {}).get("tracker")
    if tracker not in CHOICES["tracker"]:
        fail(f"tracker-doc needs --tracker github|local or a tracker in {CONFIG} (got {tracker!r})")
    template = REFERENCES / f"issue-tracker-{tracker}.md"
    if not template.is_file():
        fail(f"missing template {template}")
    path = root / TRACKER_DOC
    changed = not path.exists() and not path.is_symlink()
    if changed:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(template.read_text())
    print(f"TRACKER_DOC={path}\nCHANGED={'yes' if changed else 'no'}")
    return 0


def cmd_get(key: str) -> int:
    config = load(repo_root() / CONFIG) or {}
    value = config.get(key, DEFAULTS.get(key))
    if value is None:
        return 1
    for line in value if isinstance(value, list) else [value]:
        print(line if isinstance(line, str) else json.dumps(line))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="config.py")
    sub = parser.add_subparsers(dest="command", required=True)
    p_set = sub.add_parser("set")
    for key, choices in CHOICES.items():
        p_set.add_argument(f"--{key}", choices=choices)
    for key, option in TEXT.items():
        p_set.add_argument(f"--{option}", dest=key)
    for key, option in BOOLS.items():
        p_set.add_argument(f"--{option}", dest=key, choices=["true", "false"])
    for key, option in LISTS.items():
        p_set.add_argument(f"--{option}", dest=key, action="append")
    sub.add_parser("import-agents")
    sub.add_parser("tracker-doc").add_argument("--tracker")
    sub.add_parser("get").add_argument("key")
    args = parser.parse_args()
    if args.command == "get":
        return cmd_get(args.key)
    if args.command == "import-agents":
        return cmd_import_agents()
    if args.command == "tracker-doc":
        return cmd_tracker_doc(args.tracker)
    return cmd_set(args)


if __name__ == "__main__":
    sys.exit(main())
