"""Shared names and readers for a ticket's run state, `.ai/<branch>/` in its worktree.

Imported by checkpoint.py, metrics.py and the session-start hook so the phase list, the presets
and how the small state files are read live in one place. phase.sh keeps its own bash copy of
PHASES; tests/test_phase.py checks the two match.
"""

import os
import re
from pathlib import Path

# The SDLC phases in order (phase.sh adds `done` after learn).
PHASES = ["define", "plan", "build", "verify", "review", "ship", "learn"]
# Each preset and its fixed stops on top of the checkpoints.
PRESETS = {"supervised": ["plan", "merge"], "autonomous": ["merge"]}
OVERRIDE = "preset"  # the run's --preset override, first line of <state>/preset
PHASE = "phase"  # the current phase, first line of <state>/phase
PARENT = "parent"  # a stacked branch's parent branch, first line of <state>/parent (start.sh)


def first_line(path: Path) -> str | None:
    """The stripped first line of a file, None when it is missing, unreadable or blank."""
    try:
        line = path.read_text().split("\n", 1)[0].strip()
    except (OSError, UnicodeDecodeError):
        return None
    return line or None


def override(state: Path) -> str | None:
    """The run's preset override in state, None when there is none or it is not a preset."""
    stored = first_line(state / OVERRIDE)
    return stored if stored in PRESETS else None


def issue_of(branch: str) -> str | None:
    """The ticket number in a branch name, None when it has none. The convention is
    <type>/<n>-<slug>; a project with its own AI_BRANCH_PATTERN gives the number as a named group
    `issue` in it, else its branches are read by the convention."""
    custom = os.environ.get("AI_BRANCH_PATTERN", "")
    if "(?P<issue>" in custom:
        match = re.fullmatch(custom, branch)
        return str(int(match.group("issue"))) if match and match.group("issue") else None
    match = re.match(r"[^/]+/(\d+)-", branch)
    return str(int(match.group(1))) if match else None


def state_dir(worktree: Path, branch: str) -> Path:
    """A branch's run state directory in its worktree."""
    return worktree / ".ai" / branch


def parent(state: Path) -> str | None:
    """The parent branch a stacked ticket branch was started on, None when it is not stacked."""
    return first_line(state / PARENT)
