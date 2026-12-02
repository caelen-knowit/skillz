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
import sys
from datetime import datetime, timezone
from pathlib import Path

import commits as commit_rules
import git_repo
import manifests
from commits import Commit, Version
from errors import Stop

STOP = 10
VERIFY_FAILED = 11

RELEASE_DIR = ".github/release"
LINK = re.compile(r"^\[[^\]]+\]: \S")


def release_file(root: Path, name: str) -> Path:
    return root / RELEASE_DIR / name


def today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def render_entry(commits: list[Commit], version: str, date: str, template: str) -> str:
    def line(c: Commit) -> str:
        scope = f"**{c.scope}:** " if c.scope else ""
        mark = "**BREAKING** " if c.breaking else ""
        pr = f" (#{c.pr})" if c.pr else ""
        return f"- {mark}{scope}{c.description}{pr}"

    ordered = list(reversed(commits))
    groups = [
        ("Added", [c for c in ordered if c.type == "feat" and not c.breaking]),
        ("Fixed", [c for c in ordered if c.type == "fix" and not c.breaking]),
        ("Changed", [c for c in ordered if c.breaking]
         + [c for c in ordered if c.type == "perf" and not c.breaking]
         + [c for c in ordered if c.type == "refactor" and not c.breaking]),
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


def read_template(root: Path, name: str) -> str:
    try:
        return release_file(root, name).read_text()
    except OSError as exc:
        raise Stop(f"cannot read {RELEASE_DIR}/{name}: {exc}") from None


def commits_since(root: Path, tag: str) -> list[Commit]:
    return commit_rules.parse_log(git_repo.squash_subjects_since(root, tag))


def cmd_plan(args: argparse.Namespace) -> int:
    root = Path(args.root)
    try:
        tag = git_repo.last_tag(root)
        commits = commits_since(root, tag)
        if not commit_rules.is_releasable(commits):
            raise Stop(f"nothing releasable since {tag}: no feat, fix, perf, refactor or breaking change")
        version = str(commit_rules.next_version(Version.parse(tag), args.bump, commits))
        if git_repo.tag_exists(root, f"v{version}"):
            raise Stop(f"tag v{version} already exists")
        if git_repo.remote_branch_exists(root, f"chore/release-{version}"):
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
        Version.parse(args.version)
        Version.parse(previous)
        writes: dict[Path, str] = {}
        for entry in manifests.read_version_files(root):
            path = root / entry.path
            try:
                text = path.read_text()
                writes[path] = manifests.bump_text(text, entry.field, previous, args.version)
            except (OSError, ValueError, Stop) as exc:
                raise Stop(f"{entry.path}: {exc}") from None
        commits = commits_since(root, f"v{previous}")
        entry_text = render_entry(commits, args.version, args.date or today(),
                                  read_template(root, "changelog-entry.md"))
        url = args.repo_url or git_repo.origin_url(root)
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
        for entry in manifests.read_version_files(root):
            try:
                data = json.loads((root / entry.path).read_text())
                found = manifests.get_field(data, entry.field)
            except (OSError, ValueError, Stop) as exc:
                problems.append(f"{entry.path}: cannot read {entry.field}: {exc}")
                continue
            if found != args.version:
                problems.append(f"{entry.path}: {entry.field} is {found!r}, expected {args.version!r}")
        try:
            changelog = (root / "CHANGELOG.md").read_text()
        except OSError:
            changelog = ""
        if not re.search(r"(?m)^## \[%s\] - " % re.escape(args.version), changelog):
            problems.append(f"CHANGELOG.md has no entry for {args.version}")
        if git_repo.tag_exists(root, f"v{args.version}"):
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
                .replace("{{version}}", args.version)
                .replace("{{repo}}", args.repo)
                .replace("{{entry}}", entry.rstrip("\n")))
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
