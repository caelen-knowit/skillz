#!/usr/bin/env python3
"""Report which docs were not touched since the last release: the docs check of /ai:release.

Usage:
  release_docs.py [--since REF] PATH...

PATH is a file or directory (the project's keep_current docs, minus the changelog and version
file, which the release itself writes), relative to the current directory. For each one prints
one line:
  UPDATED=<path>   a commit since REF touched it (for a directory: anything under it)
  STALE=<path>     it exists and no commit since REF touched it
  MISSING=<path>   it does not exist
then STALE_COUNT=<n> and MISSING_COUNT=<n>. Without --since (or with an empty one: a first
release, no tag) only existence is checked: every path that exists is UPDATED.

This reports and never blocks: "touched since the tag" is a proxy for "updated for the release",
and cannot tell a doc that needed no change. Exit 0 whatever it finds. Exit 2 on bad usage,
outside a git repository, a REF git does not know, or a path outside the repository.
"""

import argparse
import subprocess
import sys
from pathlib import Path
from typing import NoReturn


def fail(message: str) -> NoReturn:
    print(f"release_docs.py: {message}", file=sys.stderr)
    sys.exit(2)


def git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], capture_output=True, text=True)


def touched_since(ref: str, path: str) -> bool:
    out = git("log", "--format=%H", "-1", f"{ref}..HEAD", "--", path)
    if out.returncode != 0:
        fail(f"git log failed for {path}: {out.stderr.strip()}")
    return bool(out.stdout.strip())


def main() -> int:
    parser = argparse.ArgumentParser(prog="release_docs.py")
    parser.add_argument("--since", default="")
    parser.add_argument("paths", nargs="+", metavar="PATH")
    args = parser.parse_args()

    top = git("rev-parse", "--show-toplevel")
    if top.returncode != 0:
        fail("run inside a git repository")
    root = Path(top.stdout.strip()).resolve()
    for path in args.paths:
        if not Path(path).resolve().is_relative_to(root):
            fail(f"{path} is outside the repository")
    if args.since and git("rev-parse", "--verify", "--quiet", "--end-of-options",
                          f"{args.since}^{{commit}}").returncode != 0:
        fail(f"unknown ref {args.since}")

    stale = missing = 0
    for path in args.paths:
        if not Path(path).exists():
            print(f"MISSING={path}")
            missing += 1
        elif not args.since or touched_since(args.since, path):
            print(f"UPDATED={path}")
        else:
            print(f"STALE={path}")
            stale += 1
    print(f"STALE_COUNT={stale}\nMISSING_COUNT={missing}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
