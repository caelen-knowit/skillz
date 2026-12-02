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
import sys
from datetime import datetime, timezone
from pathlib import Path

import commits as commit_rules
import changelog
import git_repo
import manifests
from commits import Commit, Version
from errors import Stop

STOP = 10
VERIFY_FAILED = 11

RELEASE_DIR = ".github/release"


def release_file(root: Path, name: str) -> Path:
    return root / RELEASE_DIR / name


def today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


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
            entry = changelog.render_entry(commits, version, args.date or today(), read_template(root, "changelog-entry.md"))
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
        entry_text = changelog.render_entry(commits, args.version, args.date or today(),
                                            read_template(root, "changelog-entry.md"))
        url = args.repo_url or git_repo.origin_url(root)
        changelog_path = root / "CHANGELOG.md"
        updated = (changelog.parse(changelog_path.read_text())
                   .with_entry(entry_text, args.version)
                   .with_link(f"[{args.version}]: {url}/compare/v{previous}...v{args.version}"))
        writes[changelog_path] = updated.render()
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
            current = changelog.parse((root / "CHANGELOG.md").read_text())
        except OSError:
            current = changelog.Changelog()
        if not current.has_entry(args.version):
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
        entry = changelog.parse((root / "CHANGELOG.md").read_text()).entry_for(args.version)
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
