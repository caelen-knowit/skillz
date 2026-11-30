#!/usr/bin/env python3
"""Run metrics: the sanitised numbers a ticket's run leaves behind, and its "Run stats" line.

Usage:
  metrics.py stats --state-dir D [--state-dir D2]... [--branch B] [--issue N]
  metrics.py write --state-dir D [--state-dir D2]... [--branch B] [--issue N] [--out FILE]
  metrics.py retro --state-dir D --body-file F [--branch B] [--issue N] [--vault DIR] [--repo NAME]
                   [--improvement URL]...
  metrics.py update-pr --branch B --run-stats LINE

stats, write and retro read the raw run state in D (the ticket's `.ai/<branch>/`): the guard
hook's block log (guard-log.jsonl), the decision log (decisions.jsonl), notes.md (phase events,
`build fix-attempt` and `verify failed` lines) and the run's preset override (preset). Missing
files count as empty. A run whose state is split over several dirs (the worktree's and the main
checkout's `.ai/<branch>/`) gives each with its own --state-dir: their counts are merged.

The record holds counts and names only, never commands, paths, questions, answers or reasons:
  {"ticket": N|null, "date": "YYYY-MM-DD" (UTC), "preset", "preset_source": override|config|default,
   "guardrail_blocks": {rule: n}, "checkpoints": {trigger: n}, "stops": {plan|merge: n},
   "retries": {"build": n, "verify": n}, "decisions": {"with_human": n, "without_human": n},
   "minutes_per_phase": {phase: n}}
A rule or trigger name that is not a plain name (lowercase letters, digits, dashes) counts as
`other`. Decisions with a human are the checkpoints and stops; without, the agent's decisions.
Minutes per phase add up each `<phase> started` to its `done` (or to the next phase's start).

stats prints the one-line "Run stats" summary built from the same counts, for the PR body.
write appends the record as one JSON line to FILE (default: `.ai/metrics.jsonl` in the main
checkout, which outlives the ticket's worktree and is git-ignored with the rest of `.ai/`), then
prints METRICS=<file> and RUN_STATS=<line>. The ticket is --issue, else the number in the branch
name (`<type>/<N>-...`), else null.

retro saves the LEARN retro as a note in the user's knowledge vault (--vault, else `vault` in
the project config): `<vault>/retros/<YYYY-MM-DD>-<repo>-<ticket>.md`, with `-2`, `-3`... added
rather than overwriting a note that exists. The note is Obsidian-style markdown: YAML
frontmatter (type: insight, ticket, repo, date, preset), a `[[<repo>]]` link, the body from F
(the retro the agent wrote, already sanitised: names, never raw log text), the improvement issue
links and the "Run stats" line. Nothing is committed or pushed in the vault. --repo defaults to
the main checkout's folder name. Prints RETRO_NOTE=<path>; exit 1 when no vault is set.

update-pr puts LINE into the body of the branch's PR (gh pr view/edit): it replaces the
existing `Run stats:` line, else goes under an empty "Run stats" heading, else is appended at the
end. SHIP's clean-up calls it with the final record's line, so the PR shows what was stored.
Prints PR_BODY=updated|unchanged|failed; a failure is a warning, never an error.

Exit 2 on bad usage.
"""

import argparse
import json
import re
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402
import runstate  # noqa: E402
from runstate import PHASES, PRESETS  # noqa: E402

NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")


def name(value: object) -> str:
    return value if isinstance(value, str) and NAME.fullmatch(value) else "other"


def jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    found = []
    for line in path.read_text(errors="replace").splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            found.append(entry)
    return found


def git_root(path: Path) -> Path | None:
    out = subprocess.run(["git", "-C", str(path), "rev-parse", "--show-toplevel"],
                         capture_output=True, text=True)
    return Path(out.stdout.strip()) if out.returncode == 0 else None


def preset(states: list[Path]) -> tuple[str, str]:
    for state in states:
        stored = runstate.override(state)
        if stored:
            return stored, "override"
    existing = [s for s in states if s.exists()]
    root = git_root(existing[0]) if existing else None
    try:
        cfg = (config.read(root / config.CONFIG) if root else None) or {}
    except ValueError:
        cfg = {}
    if cfg.get("preset") in PRESETS:
        return cfg["preset"], "config"
    return config.DEFAULTS["preset"], "default"


def notes(state: Path) -> list[tuple[datetime | None, list[str]]]:
    """notes.md as (time or None, words after the time) per line."""
    path = state / "notes.md"
    lines = []
    for line in path.read_text(errors="replace").splitlines() if path.exists() else []:
        words = line.split()
        when = None
        if words and TIME.fullmatch(words[0]):
            when = datetime.strptime(words[0], "%Y-%m-%dT%H:%M:%SZ")
            words = words[1:]
        if words:
            lines.append((when, words))
    return lines


def minutes_per_phase(events: list[tuple[datetime | None, list[str]]]) -> dict[str, int]:
    seconds: Counter[str] = Counter()
    open_phase, since = None, None
    for when, words in events:
        if when is None or len(words) < 2 or words[0] not in PHASES or words[1] not in ("started", "done"):
            continue
        if open_phase is not None and (words[1] == "started" or words[0] == open_phase):
            seconds[open_phase] += max(0, (when - since).total_seconds())
            open_phase = None
        if words[1] == "started":
            open_phase, since = words[0], when
    return {p: round(seconds[p] / 60) for p in PHASES if p in seconds}


def ticket_of(branch: str | None, issue: int | None) -> int | None:
    if issue is not None:
        return issue
    match = re.match(r"[^/]+/(\d+)-", branch or "")
    return int(match.group(1)) if match else None


def record(states: list[Path], branch: str | None, issue: int | None) -> dict:
    """The record for one run whose state may be split over several dirs (worktree and main
    checkout): their logs are merged."""
    blocks = Counter(name(e.get("rule")) for s in states for e in jsonl(s / "guard-log.jsonl"))
    log = [e for s in states for e in jsonl(s / "decisions.jsonl")]
    checkpoints = Counter(name(e.get("trigger")) for e in log if e.get("kind") == "checkpoint")
    stops = Counter(name(e.get("trigger")) for e in log if e.get("kind") == "stop")
    events = [event for s in states for event in notes(s)]
    retries = {
        "build": sum(1 for _, w in events if w[:2] == ["build", "fix-attempt"]),
        "verify": sum(1 for _, w in events if w[:2] == ["verify", "failed"]),
    }
    chosen, source = preset(states)
    return {
        "ticket": ticket_of(branch, issue),
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "preset": chosen,
        "preset_source": source,
        "guardrail_blocks": dict(sorted(blocks.items())),
        "checkpoints": dict(sorted(checkpoints.items())),
        "stops": dict(sorted(stops.items())),
        "retries": retries,
        "decisions": {
            "with_human": sum(checkpoints.values()) + sum(stops.values()),
            "without_human": sum(1 for e in log if e.get("kind") == "decision"),
        },
        "minutes_per_phase": minutes_per_phase(sorted((e for e in events if e[0]), key=lambda e: e[0])),
    }


def part(label: str, counts: dict[str, int], unit: str = "", biggest_first: bool = True) -> str:
    """`<label><total>[unit] (<name> <n>, ...)`; no brackets when all are zero."""
    total = sum(counts.values())
    items = sorted(counts.items(), key=lambda kv: -kv[1]) if biggest_first else counts.items()
    shown = [f"{k} {v}" for k, v in items if v]
    return f"{label}{total}{unit}" + (f" ({', '.join(shown)})" if shown else "")


def run_stats(rec: dict) -> str:
    preset_part = rec["preset"] + (" (override)" if rec["preset_source"] == "override" else "")
    decisions = rec["decisions"]
    return "; ".join([
        f"Run stats: preset {preset_part}",
        part("guardrail blocks ", rec["guardrail_blocks"]),
        part("checkpoints ", rec["checkpoints"]),
        part("retries ", rec["retries"]),
        f"decisions {decisions['without_human']} without a human, {decisions['with_human']} with",
        part("", rec["minutes_per_phase"], " min", biggest_first=False),
    ])


def cmd_stats(args: argparse.Namespace) -> int:
    print(run_stats(record(args.state_dir, args.branch, args.issue)))
    return 0


def default_out() -> Path:
    out = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                         capture_output=True, text=True)
    if out.returncode != 0:
        config.fail("run inside a git repository, or give --out")
    return Path(out.stdout.strip()).parent / ".ai/metrics.jsonl"


def cmd_write(args: argparse.Namespace) -> int:
    rec = record(args.state_dir, args.branch, args.issue)
    out = args.out or default_out()
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("a") as f:
        f.write(json.dumps(rec) + "\n")
    print(f"METRICS={out}\nRUN_STATS={run_stats(rec)}")
    return 0


def vault_of(states: list[Path], given: Path | None) -> Path | None:
    if given is not None:
        return given
    existing = [s for s in states if s.exists()]
    root = git_root(existing[0] if existing else Path.cwd())
    try:
        cfg = (config.read(root / config.CONFIG) if root else None) or {}
    except ValueError:
        cfg = {}
    vault = cfg.get("vault")
    return Path(vault) if isinstance(vault, str) and vault.strip() else None


def free_path(folder: Path, stem: str) -> Path:
    """folder/stem.md, or stem-2.md, stem-3.md... when it exists: never overwrite a note."""
    path, n = folder / f"{stem}.md", 1
    while path.exists():
        n += 1
        path = folder / f"{stem}-{n}.md"
    return path


def retro_note(rec: dict, repo: str, body: str, improvements: list[str]) -> str:
    ticket = rec["ticket"] if rec["ticket"] is not None else "none"
    lines = ["---", "type: insight", f"ticket: {ticket}", f"repo: {repo}", f"date: {rec['date']}",
             f"preset: {rec['preset']}", "tags: [retro]", "---", "",
             f"# Retro: {repo} #{ticket}", "", f"Repo: [[{repo}]]", "", body.strip(), ""]
    if improvements:
        lines += ["## Improvements proposed", "", *[f"- {url}" for url in improvements], ""]
    lines += [run_stats(rec), ""]
    return "\n".join(lines)


def cmd_retro(args: argparse.Namespace) -> int:
    vault = vault_of(args.state_dir, args.vault)
    if vault is None:
        print(f"metrics.py: no vault: give --vault or set `vault` in {config.CONFIG}", file=sys.stderr)
        return 1
    rec = record(args.state_dir, args.branch, args.issue)
    repo = args.repo or default_out().parent.parent.name
    repo = re.sub(r"[^A-Za-z0-9._-]+", "-", repo).strip("-") or "repo"
    folder = vault.expanduser() / "retros"
    folder.mkdir(parents=True, exist_ok=True)
    ticket = rec["ticket"] if rec["ticket"] is not None else "none"
    path = free_path(folder, f"{rec['date']}-{repo}-{ticket}")
    path.write_text(retro_note(rec, repo, args.body_file.read_text(), args.improvement or []))
    print(f"RETRO_NOTE={path}")
    return 0


RUN_STATS_LINE = re.compile(r"^Run stats:.*$", re.MULTILINE)
RUN_STATS_HEADING = re.compile(r"^#+ Run stats[ \t]*\n", re.MULTILINE)


def with_run_stats(body: str, line: str) -> str:
    """body with its Run stats line replaced by line; in an empty Run stats section, the line goes
    right under the heading; with no section, it is appended at the end."""
    if RUN_STATS_LINE.search(body):
        return RUN_STATS_LINE.sub(lambda _: line, body, count=1)
    heading = RUN_STATS_HEADING.search(body)
    if heading:
        return f"{body[:heading.end()]}\n{line}\n{body[heading.end():]}"
    return f"{body.rstrip()}\n\n{line}\n"


def cmd_update_pr(args: argparse.Namespace) -> int:
    status = "failed"
    try:
        view = subprocess.run(["gh", "pr", "view", args.branch, "--json", "body", "-q", ".body"],
                              capture_output=True, text=True)
        if view.returncode == 0:
            body = view.stdout
            new = with_run_stats(body, args.run_stats)
            status = "unchanged"
            if new != body:
                with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
                    f.write(new)
                try:
                    edit = subprocess.run(["gh", "pr", "edit", args.branch, "--body-file", f.name],
                                          capture_output=True, text=True)
                finally:
                    Path(f.name).unlink(missing_ok=True)
                status = "updated" if edit.returncode == 0 else "failed"
    except OSError:
        status = "failed"
    if status == "failed":
        print(f"metrics.py: warning: could not update the Run stats line of the PR for {args.branch}",
              file=sys.stderr)
    print(f"PR_BODY={status}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="metrics.py", description="Run metrics and Run stats.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_pr = sub.add_parser("update-pr")
    p_pr.add_argument("--branch", required=True)
    p_pr.add_argument("--run-stats", required=True)
    for cmd in ("stats", "write", "retro"):
        p = sub.add_parser(cmd)
        p.add_argument("--state-dir", type=Path, required=True, action="append")
        p.add_argument("--branch")
        p.add_argument("--issue", type=int)
        if cmd == "write":
            p.add_argument("--out", type=Path)
        if cmd == "retro":
            p.add_argument("--body-file", type=Path, required=True)
            p.add_argument("--vault", type=Path)
            p.add_argument("--repo")
            p.add_argument("--improvement", action="append")
    args = parser.parse_args()
    commands = {"write": cmd_write, "stats": cmd_stats, "retro": cmd_retro, "update-pr": cmd_update_pr}
    return commands[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
