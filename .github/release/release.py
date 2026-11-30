#!/usr/bin/env python3
"""Release script for this repo: works out the next version, writes the changelog entry, bumps the
version files and builds the release notes. The release workflow is a thin shell around it.

Usage (all subcommands take --root, default: the current directory):
  release.py plan --bump auto|patch|minor|major [--github-output FILE]
  release.py prepare --version X --previous vY [--date D] [--repo-url U]
  release.py verify --version X
  release.py notes --version X --repo owner/name

Exit codes: 0 ok, 10 nothing to release (plan stops, reason on stdout, no change), 11 verify failed,
1 any other error. Stdlib only. See docs/contributing.md ("Releases").
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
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
    except Stop as stop:
        print(stop)
        return STOP
    lines = f"version={version}\nprevious={tag}\n"
    sys.stdout.write(lines)
    if args.github_output:
        with open(args.github_output, "a") as fh:
            fh.write(lines)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--root", default=".")

    p = sub.add_parser("plan")
    common(p)
    p.add_argument("--bump", choices=["auto", "patch", "minor", "major"], default="auto")
    p.add_argument("--github-output")
    p.set_defaults(func=cmd_plan)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
