"""Release script: a thin wrapper around commitizen (pinned and hashed in requirements.txt), which
reads its settings from cz.json at the repository root. The release workflow calls it; every
subcommand takes --root (default `.`):

  release.py plan --bump auto|patch|minor|major [--github]
      prints version=X and previous=vY
  release.py prepare --version X                    bump the files, add the entry; no commit or tag
  release.py verify (--version X | --title "chore(release): X") [--github]
      every line of the version files that matches its pattern, and CHANGELOG.md, hold X

Reasons to stop go to stderr. Exit codes: 0 ok, 10 nothing to release, 11 verify failed, 1 other.

--github is for the workflow and reads GITHUB_OUTPUT, GITHUB_STEP_SUMMARY and RUNNER_TEMP from the
environment. plan writes version= and previous= to GITHUB_OUTPUT and the release PR body to
RUNNER_TEMP/pr-body.md; verify writes version=. When there is nothing to release or verify fails,
the reason goes to GITHUB_STEP_SUMMARY and no version is written. plan then exits 0, so the
workflow skips its later steps; verify exits 11 (a failed release check is a red run, as is any other
error, exit 1; both are in the summary too).
See docs/contributing.md ("Releases").
"""
import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

PLUGIN_JSON = "plugins/ai/.claude-plugin/plugin.json"
NOTHING_TO_BUMP = (3, 21)  # commitizen's exit codes for "no commits" and "no eligible commits"
INSTALL_HINT = "pip install --require-hashes -r .github/release/requirements.txt"


HEADINGS = {10: "Nothing released", 11: "No release"}  # summary heading by exit code


class Stop(Exception):
    """A reason to end the run, printed to stderr; `code` is the exit code."""

    def __init__(self, reason: str, code: int = 1) -> None:
        super().__init__(reason)
        self.code = code


def cz(root: Path, *args: str, ok: tuple[int, ...] = (0,)) -> str:
    """Run commitizen in `root`; return stdout. An exit code outside `ok` stops the run."""
    if importlib.util.find_spec("commitizen") is None:
        raise Stop(f"commitizen is not installed: {INSTALL_HINT}")
    run = subprocess.run([sys.executable, "-c", "from commitizen.cli import main; main()", *args],
                         cwd=root, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if run.returncode not in ok:
        tail = (run.stderr.strip() or run.stdout.strip()).splitlines()[-1:] or ["no output"]
        raise Stop(f"cz {' '.join(args)} failed ({run.returncode}): {tail[0]}")
    return run.stdout if run.returncode == 0 else ""


def need(var: str) -> str:
    """The value of an environment variable that --github requires."""
    if not os.environ.get(var):
        raise Stop(f"{var} is not set")
    return os.environ[var]


def append(var: str, text: str) -> None:
    """Append to the file named by the environment variable `var` (GITHUB_OUTPUT, GITHUB_STEP_SUMMARY)."""
    with open(need(var), "a") as fh:
        fh.write(text)


PR_INTRO = """Release {v}: the version bump and the generated changelog entry.

Edit CHANGELOG.md in this PR if the entry needs changes. GitHub generates the release notes from the merged PRs.
Merging this PR tags v{v} and publishes the GitHub release.

"""


def cmd_plan(args: argparse.Namespace) -> None:
    root = Path(args.root)
    if args.github:
        for var in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY", "RUNNER_TEMP"):
            need(var)
    previous = "v" + cz(root, "version", "--project").strip()
    version = cz(root, "bump", "--get-next", ok=(0, *NOTHING_TO_BUMP)).strip()
    if not version:
        raise Stop(f"nothing releasable since {previous}: no feat, fix, perf, refactor or breaking change", 10)
    if args.bump != "auto":  # an explicit bump sets the size; it never forces a release
        version = cz(root, "bump", "--get-next", "--increment", args.bump.upper()).strip()
    lines = f"version={version}\nprevious={previous}\n"
    if not args.github:
        sys.stdout.write(lines)
        return
    entry = cz(root, "changelog", "--dry-run", "--incremental", "--unreleased-version", f"v{version}")
    (Path(need("RUNNER_TEMP")) / "pr-body.md").write_text(PR_INTRO.format(v=version) + entry.strip("\n") + "\n")
    append("GITHUB_OUTPUT", lines)


def cmd_prepare(args: argparse.Namespace) -> None:
    if not re.fullmatch(r"\d+\.\d+\.\d+", args.version):
        raise Stop(f"{args.version!r} is not a version like 1.2.3")
    cz(Path(args.root), "bump", "--version-files-only", "--changelog", "--yes", args.version)


def version_files(root: Path) -> dict[str, str]:
    """path -> regex of the lines that hold the version: plugin.json, then cz.json's version_files."""
    config = json.loads((root / "cz.json").read_text())["commitizen"]
    files = {PLUGIN_JSON: '"version"'}
    for entry in config.get("version_files", []):
        path, _, pattern = entry.partition(":")
        files[path] = pattern
    return files


def cmd_verify(args: argparse.Namespace) -> None:
    root = Path(args.root)
    version = args.version
    if args.github:
        for var in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY"):
            need(var)
    if args.title is not None:
        m = re.fullmatch(r"chore\(release\): (\d+\.\d+\.\d+)", args.title)
        if not m:
            raise Stop(f"the title {args.title!r} is not 'chore(release): ' and a version like 1.2.3", 11)
        version = m[1]
    holds = re.compile(rf"(?<![\w.]){re.escape(version)}(?![\w.])")
    problems = []
    for path, pattern in version_files(root).items():
        try:
            lines = [ln for ln in (root / path).read_text().splitlines() if re.search(pattern, ln)]
        except OSError as exc:
            problems.append(f"{path}: cannot read: {exc.strerror}")
            continue
        if not lines:
            problems.append(f"{path}: no {pattern or 'line'} with {version}")
        for ln in lines:
            if not holds.search(ln):
                problems.append(f"{path}: {ln.strip()!r} does not hold {version}")
    try:
        changelog = (root / "CHANGELOG.md").read_text()
    except OSError:
        changelog = ""
    if not re.search(rf"(?m)^## v{re.escape(version)} \(", changelog):
        problems.append(f"CHANGELOG.md has no entry for {version}")
    if problems:
        raise Stop("\n".join(problems), 11)
    if args.github:
        append("GITHUB_OUTPUT", f"version={version}\n")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    # name -> (function, exit code that is a normal stop under --github)
    for name, func, quiet in (("plan", cmd_plan, 10), ("prepare", cmd_prepare, None), ("verify", cmd_verify, None)):
        p = sub.add_parser(name)
        p.set_defaults(func=func, quiet=quiet)
        p.add_argument("--root", default=".")
        if name != "prepare":
            p.add_argument("--github", action="store_true")
    sub.choices["plan"].add_argument("--bump", choices=["auto", "patch", "minor", "major"], default="auto")
    sub.choices["prepare"].add_argument("--version", required=True)
    which = sub.choices["verify"].add_mutually_exclusive_group(required=True)
    which.add_argument("--version")
    which.add_argument("--title")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        args.func(args)
    except (Stop, OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        code = exc.code if isinstance(exc, Stop) else 1
        if getattr(args, "github", False) and "GITHUB_STEP_SUMMARY" in os.environ:
            heading = HEADINGS.get(code, "Release failed")
            append("GITHUB_STEP_SUMMARY", f"### {heading}\n{exc}\n")
        return 0 if getattr(args, "github", False) and code == args.quiet else code
    return 0


if __name__ == "__main__":
    sys.exit(main())
