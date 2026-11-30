#!/usr/bin/env python3
"""Release script for this repo: works out the next version, writes the changelog entry, bumps the
version files and builds the release notes. The release workflow is a thin shell around it.

Usage (all subcommands take --root, default: the current directory):
  release.py plan --bump auto|patch|minor|major [--entry-out FILE] [--date D] [--github-output FILE]
  release.py prepare --version X --previous vY [--date D] [--repo-url U]
  release.py verify --version X
  release.py notes --version X --repo owner/name

Exit codes: 0 ok, 10 nothing to release (plan stops, reason on stdout, no change), 11 verify failed,
1 any other error. Stdlib only. See docs/contributing.md ("Releases").
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
STOP = 10
VERIFY_FAILED = 11

HEADER = re.compile(r"^(?P<type>[A-Za-z]+)(?:\((?P<scope>[^)]*)\))?(?P<bang>!)?: (?P<text>.+)$")
BREAKING_LINE = re.compile(r"(?m)^BREAKING[ -]CHANGE:")
RELEASABLE = {"feat", "fix", "perf", "refactor"}


class Stop(Exception):
    """A reason to end without changing anything."""


def git(root: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=check)


def parse_subject(subject: str, body: str = "") -> dict | None:
    """Parse `type(scope)!: text (#n)`; None for anything that is not a conventional header."""
    m = HEADER.match(subject.strip())
    if not m:
        return None
    text = m["text"]
    pr = re.search(r"\s*\(#(\d+)\)$", text)
    if pr:
        text = text[: pr.start()]
    return {
        "type": m["type"].lower(),
        "scope": m["scope"],
        "text": text,
        "pr": pr.group(1) if pr else None,
        "breaking": bool(m["bang"]) or bool(BREAKING_LINE.search(body)),
    }


def parse_version(text: str) -> tuple[int, int, int]:
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", text.strip())
    if not m:
        raise Stop(f"{text!r} is not a version like 1.2.3")
    return int(m[1]), int(m[2]), int(m[3])


def decide_bump(commits: list[dict], previous: tuple[int, int, int], bump: str) -> tuple[int, int, int]:
    major, minor, patch = previous
    if bump == "auto":
        breaking = any(c["breaking"] for c in commits)
        feat = any(c["type"] == "feat" for c in commits)
        if breaking and major >= 1:
            bump = "major"
        elif breaking or feat:
            bump = "minor"
        else:
            bump = "patch"
    if bump == "major":
        return major + 1, 0, 0
    if bump == "minor":
        return major, minor + 1, 0
    return major, minor, patch + 1


def last_tag(root: Path) -> str:
    res = git(root, "describe", "--tags", "--abbrev=0", "--match", "v*", check=False)
    tag = res.stdout.strip()
    if res.returncode != 0 or not tag:
        raise Stop("no v* tag found: tag the current baseline (for example v0.1.0) before releasing")
    return tag


def commits_since(root: Path, tag: str) -> list[dict]:
    out = git(root, "log", "--first-parent", "--format=%x1e%s%x1f%b", f"{tag}..HEAD").stdout
    commits = []
    for record in out.split("\x1e"):
        if not record.strip():
            continue
        subject, _, body = record.partition("\x1f")
        parsed = parse_subject(subject, body)
        if parsed and not (parsed["type"] == "chore" and parsed["scope"] == "release"):
            commits.append(parsed)
    return commits


def has_remote(root: Path) -> bool:
    return "origin" in git(root, "remote").stdout.split()


def tag_exists(root: Path, tag: str) -> bool:
    if git(root, "rev-parse", "-q", "--verify", f"refs/tags/{tag}", check=False).returncode == 0:
        return True
    if has_remote(root):
        res = git(root, "ls-remote", "--tags", "origin", f"refs/tags/{tag}", check=False)
        return bool(res.stdout.strip())
    return False


def remote_branch_exists(root: Path, branch: str) -> bool:
    if not has_remote(root):
        return False
    res = git(root, "ls-remote", "--heads", "origin", f"refs/heads/{branch}", check=False)
    return bool(res.stdout.strip())


RELEASE_DIR = ".github/release"
LINK = re.compile(r"^\[[^\]]+\]: \S")


def release_file(root: Path, name: str) -> Path:
    return root / RELEASE_DIR / name


def today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _walk(data, segments: list[str]):
    cur = data
    for seg in segments:
        try:
            cur = cur[int(seg)] if isinstance(cur, list) else cur[seg]
        except (KeyError, IndexError, ValueError, TypeError):
            raise Stop(f"field {'.'.join(segments)} not found") from None
    return cur


def bump_file(text: str, field: str, previous: str, new: str) -> str:
    """Return `text` with the string at dotted `field` changed from `previous` to `new`.

    Only that value is replaced in the text, so formatting stays. The result is re-parsed and
    must differ from the original in that one field only; else Stop (nothing is written)."""
    segments = field.split(".")
    data = json.loads(text)
    current = _walk(data, segments)
    if current != previous:
        raise Stop(f"field {field} is {current!r}, expected {previous!r}")
    expected = json.loads(text)
    parent = _walk(expected, segments[:-1])
    parent[int(segments[-1]) if isinstance(parent, list) else segments[-1]] = new
    pattern = re.compile(r'("%s"\s*:\s*)"%s"' % (re.escape(segments[-1]), re.escape(previous)))
    for m in pattern.finditer(text):
        candidate = text[: m.start()] + m.group(1) + json.dumps(new) + text[m.end():]
        try:
            if json.loads(candidate) == expected:
                return candidate
        except ValueError:
            continue
    raise Stop(f"could not change only field {field} in the text")


def render_entry(commits: list[dict], version: str, date: str, template: str) -> str:
    def line(c: dict) -> str:
        scope = f"**{c['scope']}:** " if c["scope"] else ""
        mark = "**BREAKING** " if c["breaking"] else ""
        pr = f" (#{c['pr']})" if c["pr"] else ""
        return f"- {mark}{scope}{c['text']}{pr}"

    ordered = list(reversed(commits))
    groups = [
        ("Added", [c for c in ordered if c["type"] == "feat" and not c["breaking"]]),
        ("Fixed", [c for c in ordered if c["type"] == "fix" and not c["breaking"]]),
        ("Changed", [c for c in ordered if c["breaking"]]
         + [c for c in ordered if c["type"] == "perf" and not c["breaking"]]
         + [c for c in ordered if c["type"] == "refactor" and not c["breaking"]]),
    ]
    sections = "\n\n".join(f"### {name}\n\n" + "\n".join(line(c) for c in items)
                           for name, items in groups if items)
    out = template.replace("{{version}}", version).replace("{{date}}", date).replace("{{sections}}", sections)
    return out.rstrip("\n") + "\n"


def insert_entry(changelog: str, entry: str) -> str:
    m = re.search(r"(?m)^## \[", changelog)
    if m:
        at = m.start()
    else:
        lines = changelog.splitlines(keepends=True)
        at = len(changelog)
        for ln in reversed(lines):
            if LINK.match(ln) or not ln.strip():
                at -= len(ln)
            else:
                break
    return changelog[:at].rstrip("\n") + "\n\n" + entry.rstrip("\n") + "\n\n" + changelog[at:].lstrip("\n")


def insert_link(changelog: str, link: str) -> str:
    lines = changelog.splitlines()
    i = len(lines)
    while i > 0 and (LINK.match(lines[i - 1]) or not lines[i - 1].strip()):
        i -= 1
    while i < len(lines) and not LINK.match(lines[i]):
        i += 1
    if i == len(lines):
        return changelog.rstrip("\n") + "\n\n" + link + "\n"
    return "\n".join(lines[:i] + [link] + lines[i:]) + "\n"


def extract_entry(changelog: str, version: str) -> str:
    m = re.search(r"(?m)^## \[%s\] - .*$" % re.escape(version), changelog)
    if not m:
        raise Stop(f"CHANGELOG.md has no entry for {version}")
    rest = changelog[m.end():]
    end = re.search(r"(?m)^## \[|^\[[^\]]+\]: \S", rest)
    body = rest[: end.start()] if end else rest
    return (m.group(0) + body).strip("\n") + "\n"


def version_files(root: Path) -> list[dict]:
    path = release_file(root, "version-files.json")
    try:
        entries = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise Stop(f"cannot read {RELEASE_DIR}/version-files.json: {exc}") from None
    for e in entries:
        if not isinstance(e, dict) or "path" not in e or "field" not in e:
            raise Stop(f"{RELEASE_DIR}/version-files.json: every entry needs path and field")
    return entries


def read_template(root: Path, name: str) -> str:
    try:
        return release_file(root, name).read_text()
    except OSError as exc:
        raise Stop(f"cannot read {RELEASE_DIR}/{name}: {exc}") from None


def repo_url(root: Path) -> str:
    res = git(root, "remote", "get-url", "origin", check=False)
    m = re.search(r"github\.com[:/](.+?)(?:\.git)?$", res.stdout.strip())
    if not m:
        raise Stop("cannot work out the repository URL: pass --repo-url")
    return f"https://github.com/{m[1]}"


def cmd_plan(args: argparse.Namespace) -> int:
    root = Path(args.root)
    try:
        tag = last_tag(root)
        commits = commits_since(root, tag)
        if not any(c["type"] in RELEASABLE or c["breaking"] for c in commits):
            raise Stop(f"nothing releasable since {tag}: no feat, fix, perf, refactor or breaking change")
        new = decide_bump(commits, parse_version(tag), args.bump)
        version = ".".join(map(str, new))
        if tag_exists(root, f"v{version}"):
            raise Stop(f"tag v{version} already exists")
        if remote_branch_exists(root, f"chore/release-{version}"):
            raise Stop(f"branch chore/release-{version} already exists on origin")
        if args.entry_out:
            entry = render_entry(commits, version, args.date or today(), read_template(root, "changelog-entry.md"))
            Path(args.entry_out).write_text(entry)
    except Stop as stop:
        print(stop)
        return STOP
    lines = f"version={version}\nprevious={tag}\n"
    sys.stdout.write(lines)
    if args.github_output:
        with open(args.github_output, "a") as fh:
            fh.write(lines)
    return 0


def cmd_prepare(args: argparse.Namespace) -> int:
    root = Path(args.root)
    try:
        previous = args.previous.lstrip("v")
        parse_version(args.version)
        parse_version(previous)
        writes: dict[Path, str] = {}
        for entry in version_files(root):
            path = root / entry["path"]
            try:
                text = path.read_text()
                writes[path] = bump_file(text, entry["field"], previous, args.version)
            except (OSError, ValueError) as exc:
                raise Stop(f"{entry['path']}: {exc}") from None
        commits = commits_since(root, f"v{previous}")
        entry_text = render_entry(commits, args.version, args.date or today(),
                                  read_template(root, "changelog-entry.md"))
        url = args.repo_url or repo_url(root)
        changelog_path = root / "CHANGELOG.md"
        changelog = insert_entry(changelog_path.read_text(), entry_text)
        changelog = insert_link(changelog, f"[{args.version}]: {url}/compare/v{previous}...v{args.version}")
        writes[changelog_path] = changelog
    except (Stop, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    for path, text in writes.items():
        path.write_text(text)
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    root = Path(args.root)
    problems = []
    try:
        for entry in version_files(root):
            try:
                found = _walk(json.loads((root / entry["path"]).read_text()), entry["field"].split("."))
            except (OSError, ValueError, Stop) as exc:
                problems.append(f"{entry['path']}: cannot read {entry['field']}: {exc}")
                continue
            if found != args.version:
                problems.append(f"{entry['path']}: {entry['field']} is {found!r}, expected {args.version!r}")
        try:
            changelog = (root / "CHANGELOG.md").read_text()
        except OSError:
            changelog = ""
        if not re.search(r"(?m)^## \[%s\] - " % re.escape(args.version), changelog):
            problems.append(f"CHANGELOG.md has no entry for {args.version}")
        if tag_exists(root, f"v{args.version}"):
            problems.append(f"tag v{args.version} already exists")
    except Stop as stop:
        problems.append(str(stop))
    if problems:
        print("\n".join(problems))
        return VERIFY_FAILED
    return 0


def cmd_notes(args: argparse.Namespace) -> int:
    root = Path(args.root)
    try:
        entry = extract_entry((root / "CHANGELOG.md").read_text(), args.version)
        body = (read_template(root, "release-notes.md")
                .replace("{{entry}}", entry.rstrip("\n"))
                .replace("{{version}}", args.version)
                .replace("{{repo}}", args.repo))
    except (Stop, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    sys.stdout.write(body)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--root", default=".")

    p = sub.add_parser("plan")
    common(p)
    p.add_argument("--bump", choices=["auto", "patch", "minor", "major"], default="auto")
    p.add_argument("--entry-out")
    p.add_argument("--date")
    p.add_argument("--github-output")
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("prepare")
    common(p)
    p.add_argument("--version", required=True)
    p.add_argument("--previous", required=True)
    p.add_argument("--date")
    p.add_argument("--repo-url")
    p.set_defaults(func=cmd_prepare)

    p = sub.add_parser("verify")
    common(p)
    p.add_argument("--version", required=True)
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("notes")
    common(p)
    p.add_argument("--version", required=True)
    p.add_argument("--repo", required=True)
    p.set_defaults(func=cmd_notes)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
