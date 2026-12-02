#!/usr/bin/env python3
"""Release script for this repo: works out the next version, writes the changelog entry, bumps the
version files and builds the release notes. The release workflow is a thin shell around it.

This file is the command line only. The work is in its siblings in this folder:
  commits.py     conventional commits, versions, the bump rule
  changelog.py   CHANGELOG.md as preamble / entries / links, and entry rendering
  manifests.py   the files that carry the version (version-files.json) and their fields
  git_repo.py    the only module that runs git
  errors.py      Stop and the exit codes

Usage (all subcommands take --root, default: the current directory):
  release.py plan --bump auto|patch|minor|major [--entry-out FILE] [--date D] [--github-output FILE]
  release.py prepare --version X --previous vY [--date D] [--repo-url U]
  release.py verify --version X
  release.py notes --version X --repo owner/name

Output: `plan` prints version=... and previous=... on stdout; the notes go to stdout for `notes`.
Every reason to stop goes to stderr. Exit codes: 0 ok, 10 nothing to release (plan, no change),
11 verify failed, 1 any other error. Stdlib only. See docs/contributing.md ("Releases").
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import changelog
import commits as commit_rules
import git_repo
import manifests
from commits import Commit, Version
from errors import ExitCode, Stop

RELEASE_DIR = ".github/release"
CHANGELOG_FILE = "CHANGELOG.md"
ENTRY_TEMPLATE = "changelog-entry.md"
NOTES_TEMPLATE = "release-notes.md"
BUMP_CHOICES = ["auto", "patch", "minor", "major"]


def today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def read_template(root: Path, name: str) -> str:
    try:
        return (root / RELEASE_DIR / name).read_text()
    except OSError as exc:
        raise Stop(f"cannot read {RELEASE_DIR}/{name}: {exc}") from None


def commits_since(root: Path, tag: str) -> list[Commit]:
    return commit_rules.parse_log(git_repo.squash_subjects_since(root, tag))


def cmd_plan(args: argparse.Namespace) -> None:
    root = Path(args.root)
    tag = git_repo.last_tag(root)
    commits = commits_since(root, tag)
    if not commit_rules.is_releasable(commits):
        raise Stop(f"nothing releasable since {tag}: no feat, fix, perf, refactor or breaking change",
                   ExitCode.NOTHING_TO_RELEASE)
    version = str(commit_rules.next_version(Version.parse(tag), args.bump, commits))
    if git_repo.tag_exists(root, f"v{version}"):
        raise Stop(f"tag v{version} already exists", ExitCode.NOTHING_TO_RELEASE)
    if git_repo.remote_branch_exists(root, f"chore/release-{version}"):
        raise Stop(f"branch chore/release-{version} already exists on origin", ExitCode.NOTHING_TO_RELEASE)
    if args.entry_out:
        template = read_template(root, ENTRY_TEMPLATE)
        Path(args.entry_out).write_text(changelog.render_entry(commits, version, args.date or today(), template))
    lines = f"version={version}\nprevious={tag}\n"
    sys.stdout.write(lines)
    if args.github_output:
        with open(args.github_output, "a") as fh:
            fh.write(lines)


def cmd_prepare(args: argparse.Namespace) -> None:
    root = Path(args.root)
    previous = args.previous.lstrip("v")
    Version.parse(args.version)
    Version.parse(previous)
    writes: dict[Path, str] = {}  # collected first, so a failure writes nothing
    for entry in manifests.read_version_files(root):
        path = root / entry.path
        try:
            writes[path] = manifests.bump_text(path.read_text(), entry.field, previous, args.version)
        except (OSError, ValueError, Stop) as exc:
            raise Stop(f"{entry.path}: {exc}") from None
    commits = commits_since(root, f"v{previous}")
    entry_text = changelog.render_entry(commits, args.version, args.date or today(),
                                        read_template(root, ENTRY_TEMPLATE))
    url = args.repo_url or git_repo.origin_url(root)
    changelog_path = root / CHANGELOG_FILE
    updated = (changelog.parse(changelog_path.read_text())
               .with_entry(entry_text, args.version)
               .with_link(f"[{args.version}]: {url}/compare/v{previous}...v{args.version}"))
    writes[changelog_path] = updated.render()
    for path, text in writes.items():
        path.write_text(text)


def version_problems(root: Path, version: str) -> list[str]:
    """Everything that stops `version` from being released, one line each."""
    problems = []
    try:
        files = manifests.read_version_files(root)
    except Stop as stop:
        return [str(stop)]
    for entry in files:
        try:
            found = manifests.get_field(json.loads((root / entry.path).read_text()), entry.field)
        except (OSError, ValueError, Stop) as exc:
            problems.append(f"{entry.path}: cannot read {entry.field}: {exc}")
            continue
        if found != version:
            problems.append(f"{entry.path}: {entry.field} is {found!r}, expected {version!r}")
    try:
        current = changelog.parse((root / CHANGELOG_FILE).read_text())
    except OSError:
        current = changelog.Changelog()
    if not current.has_entry(version):
        problems.append(f"{CHANGELOG_FILE} has no entry for {version}")
    if git_repo.tag_exists(root, f"v{version}"):
        problems.append(f"tag v{version} already exists")
    return problems


def cmd_verify(args: argparse.Namespace) -> None:
    problems = version_problems(Path(args.root), args.version)
    if problems:
        raise Stop("\n".join(problems), ExitCode.VERIFY_FAILED)


def cmd_notes(args: argparse.Namespace) -> None:
    root = Path(args.root)
    entry = changelog.parse((root / CHANGELOG_FILE).read_text()).entry_for(args.version)
    body = (read_template(root, NOTES_TEMPLATE)
            .replace("{{version}}", args.version)
            .replace("{{repo}}", args.repo)
            .replace("{{entry}}", entry.rstrip("\n")))
    sys.stdout.write(body)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)

    def command(name: str, func) -> argparse.ArgumentParser:
        p = sub.add_parser(name)
        p.add_argument("--root", default=".")
        p.set_defaults(func=func)
        return p

    p = command("plan", cmd_plan)
    p.add_argument("--bump", choices=BUMP_CHOICES, default="auto")
    p.add_argument("--entry-out")
    p.add_argument("--date")
    p.add_argument("--github-output")

    p = command("prepare", cmd_prepare)
    p.add_argument("--version", required=True)
    p.add_argument("--previous", required=True)
    p.add_argument("--date")
    p.add_argument("--repo-url")

    p = command("verify", cmd_verify)
    p.add_argument("--version", required=True)

    p = command("notes", cmd_notes)
    p.add_argument("--version", required=True)
    p.add_argument("--repo", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        args.func(args)
    except Stop as stop:
        reason, code = str(stop), stop.code
    except OSError as exc:
        reason, code = str(exc), ExitCode.ERROR
    else:
        return ExitCode.OK
    print(reason, file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
