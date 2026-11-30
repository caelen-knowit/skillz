#!/usr/bin/env python3
"""The few tracker operations the stacking scripts need, on GitHub Issues (through `gh`) or on a
local markdown tracker (`tracker: local` in the project config: tickets are files
.scratch/<feature>/issues/<NN>-<slug>.md, see "Local markdown tracker" in conventions.md).

Usage:
  tracker.py title <ticket>           the ticket's title (local: its first `# ` heading)
  tracker.py open-blockers <ticket>   the open tickets blocking it, one number per line

A local ticket is open unless its `Status:` line says closed, done or wontfix; its blockers are
the numbers on its `Blocked by:` line. On GitHub the blockers are the native blocked-by edges,
else (no dependencies API) a `Blocked by: #n` line in the issue body. Exit 1 when the ticket
can't be read, 2 on bad usage.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402

CLOSED = {"closed", "done", "wontfix"}
BLOCKED_BY = re.compile(r"^\s*\**Blocked by\**:?\**\s*(.*)$", re.IGNORECASE | re.MULTILINE)


class TrackerError(Exception):
    pass


def root() -> Path:
    return config.repo_root()


def kind() -> str:
    """`local` when the project config says so, else `github`."""
    try:
        cfg = config.read(root() / config.CONFIG) or {}
    except ValueError:
        cfg = {}
    return "local" if cfg.get("tracker") == "local" else "github"


def gh(*args: str) -> str:
    result = subprocess.run(["gh", *args], capture_output=True, text=True, cwd=root())
    if result.returncode != 0:
        raise TrackerError(f"gh {' '.join(args[:2])} failed: {result.stderr.strip()}")
    return result.stdout


# --- local markdown tickets -----------------------------------------------------------------

def ticket_file(ref: str) -> Path:
    """The ticket file for a path or a number (NN in .scratch/*/issues/NN-*.md, exactly one)."""
    for path in (Path(ref), root() / ref):
        if path.is_file():
            return path
    if ref.lstrip("#").isdigit():
        n = int(ref.lstrip("#"))
        found = [f for f in root().glob(".scratch/*/issues/*.md")
                 if (m := re.match(r"(\d+)-", f.name)) and int(m.group(1)) == n]
        if len(found) == 1:
            return found[0]
    raise TrackerError(f"no single local ticket file for {ref}")


def local_status(text: str) -> str:
    match = re.search(r"^Status:\s*(.*)$", text, re.MULTILINE)
    return match.group(1).strip().lower() if match else ""


def numbers(line: str) -> list[str]:
    return [str(int(n)) for n in re.findall(r"\d+", line)]


def local_blockers(ref: str) -> list[str]:
    match = BLOCKED_BY.search(ticket_file(ref).read_text())
    if not match:
        return []
    return [n for n in numbers(match.group(1)) if local_status(ticket_file(n).read_text()) not in CLOSED]


def close_local(ref: str, comment: str) -> bool:
    """Set `Status: closed` and add the comment under `## Comments`; False when already closed."""
    path = ticket_file(ref)
    text = path.read_text()
    if local_status(text) in CLOSED:
        return False
    if re.search(r"^Status:.*$", text, re.MULTILINE):
        text = re.sub(r"^Status:.*$", "Status: closed", text, count=1, flags=re.MULTILINE)
    else:
        text = re.sub(r"^(# .*)$", r"\1\n\nStatus: closed", text, count=1, flags=re.MULTILINE)
    if "## Comments" not in text:
        text = text.rstrip("\n") + "\n\n## Comments\n"
    text = text.rstrip("\n") + f"\n\n- {comment}\n"
    path.write_text(text)
    return True


# --- either tracker -------------------------------------------------------------------------

def title(ref: str) -> str:
    if kind() == "local":
        match = re.search(r"^# (.*)$", ticket_file(ref).read_text(), re.MULTILINE)
        if not match:
            raise TrackerError(f"local ticket {ref} has no `# ` title")
        return match.group(1).strip()
    return json.loads(gh("issue", "view", ref, "--json", "title"))["title"]


def open_blockers(ref: str) -> list[str]:
    """The open tickets blocking ref, as plain numbers."""
    if kind() == "local":
        return local_blockers(ref)
    try:
        deps = json.loads(gh("api", f"repos/{{owner}}/{{repo}}/issues/{ref}/dependencies/blocked_by"))
        return [str(d["number"]) for d in deps if str(d.get("state", "")).lower() == "open"]
    except (TrackerError, ValueError, TypeError, KeyError):
        pass
    body = json.loads(gh("issue", "view", ref, "--json", "body")).get("body") or ""
    match = BLOCKED_BY.search(body)
    found = []
    for n in numbers(match.group(1)) if match else []:
        state = json.loads(gh("issue", "view", n, "--json", "state")).get("state", "")
        if str(state).upper() == "OPEN":
            found.append(n)
    return found


def close(ref: str, comment: str) -> bool:
    """Close the ticket with a comment; False when it was already closed."""
    if kind() == "local":
        return close_local(ref, comment)
    state = json.loads(gh("issue", "view", ref, "--json", "state")).get("state", "")
    if str(state).upper() == "CLOSED":
        return False
    gh("issue", "close", ref, "--comment", comment)
    return True


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[1] not in ("title", "open-blockers"):
        print(__doc__, file=sys.stderr)
        return 2
    try:
        if sys.argv[1] == "title":
            print(title(sys.argv[2]))
        else:
            print("\n".join(open_blockers(sys.argv[2])))
    except (TrackerError, ValueError, KeyError) as err:
        print(f"tracker.py: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
