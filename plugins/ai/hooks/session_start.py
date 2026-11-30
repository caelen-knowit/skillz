#!/usr/bin/env python3
"""SessionStart hook: add a short context block about the ai toolkit to every session.

Reads the SessionStart event (JSON) on stdin and prints the block as additionalContext. The
project config is read with scripts/config.py. It never fails a session start.
"""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import config  # noqa: E402
import runstate  # noqa: E402

PHASES = ", ".join(p.upper() for p in runstate.PHASES)
MAX_CHARS = 2000  # Claude Code caps hook context at 10,000 characters; stay well under
MAX_VALUE = 40  # longest config value shown


def git(cwd: Path, *args: str) -> str:
    try:
        out = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def run_override(root: Path) -> str | None:
    """The current ticket run's --preset override, from .ai/<branch>/preset, if valid."""
    branch = git(root, "branch", "--show-current")
    if not branch:
        return None
    return runstate.override(root / ".ai" / branch)


def project_root(cwd: str) -> Path:
    """The git toplevel of cwd, else cwd itself."""
    try:
        out = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=cwd or None,
                             capture_output=True, text=True, timeout=5)
        if out.returncode == 0:
            return Path(out.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        pass
    return Path(cwd or ".")


def block(root: Path) -> str:
    lines = ["## ai toolkit", f"This project follows the SDLC phases {PHASES}."]
    try:
        project = config.read(root / config.CONFIG)
    except ValueError:
        lines.append(f"Warning: the project config `{config.CONFIG}` is unreadable or not a JSON object; "
                     "fix it or re-run `/ai:setup`.")
    else:
        if project is None:
            lines.append("No project config yet: suggest running `/ai:setup`.")
        else:
            preset = project.get("preset", config.DEFAULTS["preset"])
            if preset not in runstate.PRESETS:
                lines.append(f"Warning: `{config.CONFIG}` has an unknown preset "
                             f"{str(preset)[:MAX_VALUE]!r} (one of: {', '.join(runstate.PRESETS)}); "
                             "fix it with `/ai:setup`. Until then the default applies.")
                preset = config.DEFAULTS["preset"]
            override = run_override(root)
            if override:
                lines.append(f"Project config: `{config.CONFIG}` (preset: {override}, overridden for "
                             f"this run; project preset {preset}).")
            else:
                lines.append(f"Project config: `{config.CONFIG}` (preset: {preset}).")
    return "\n".join(lines)[:MAX_CHARS]


def main() -> int:
    try:
        event = json.loads(sys.stdin.read() or "{}")
        cwd = event.get("cwd", "") if isinstance(event, dict) else ""
        context = block(project_root(cwd if isinstance(cwd, str) else ""))
    except Exception:  # never fail a session start
        context = f"## ai toolkit\nThis project follows the SDLC phases {PHASES}."
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": context}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
