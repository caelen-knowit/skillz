"""Release script for this repo: works out the next version, writes the changelog entry, bumps the
version files and builds the release notes. The release workflow is a thin shell around it.

commitizen (pinned, hashed: requirements.txt) works out the next version and renders the changelog
entry; this script adds what it does not do. The files, all in this folder:
  repo_cz.py     commitizen with this repo's commit rules (first-parent commits only)
  cz.toml        commitizen's settings
  changelog-entry.md.j2, release-notes.md.j2   the Jinja templates
  changelog.py   compare links, and cutting one version's entry out of CHANGELOG.md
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
11 verify failed, 1 any other error. See docs/contributing.md ("Releases").
"""
import argparse
import importlib.util
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import changelog
import git_repo
import manifests
from errors import ExitCode, Stop

RELEASE_DIR = ".github/release"
CHANGELOG_FILE = "CHANGELOG.md"
CZ_LAUNCHER = "repo_cz.py"
CZ_CONFIG = "cz.toml"
NOTES_TEMPLATE = "release-notes.md.j2"
BUMP_CHOICES = ["auto", "patch", "minor", "major"]
CZ_NO_COMMITS_FOUND = 3  # commitizen exit codes meaning "nothing to bump"
CZ_NO_COMMITS_TO_BUMP = 21
INSTALL_HINT = "pip install --require-hashes -r .github/release/requirements.txt"
VERSION = re.compile(r"\d+\.\d+\.\d+")


def today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def run_cz(root: Path, *args: str) -> subprocess.CompletedProcess:
    """Run commitizen with this repo's rules and settings, in `root`; callers read `returncode`."""
    if importlib.util.find_spec("commitizen") is None:
        raise Stop(f"commitizen is not installed: {INSTALL_HINT}")
    release_dir = root / RELEASE_DIR
    command = [sys.executable, str(release_dir / CZ_LAUNCHER), "--config", str(release_dir / CZ_CONFIG), *args]
    return subprocess.run(command, cwd=root, capture_output=True, text=True, check=False)


def cz_stdout(root: Path, *args: str) -> str:
    result = run_cz(root, *args)
    if result.returncode != 0:
        raise Stop(f"commitizen {args[0]} failed: {(result.stderr or result.stdout).strip()}")
    return result.stdout


def next_version(root: Path, previous_tag: str, bump: str) -> str:
    """The version commitizen derives from the commits since `previous_tag`. Stops when nothing is
    releasable, also for an explicit bump (commitizen would bump anyway)."""
    # only while 0.x: a breaking change is a minor, so `auto` never gives 1.0.0 (the flag is an
    # error from 1.0.0 on)
    zero_ver = ["--major-version-zero"] if previous_tag.startswith("v0.") else []
    auto = run_cz(root, "bump", "--get-next", *zero_ver)
    if auto.returncode in (CZ_NO_COMMITS_FOUND, CZ_NO_COMMITS_TO_BUMP):
        raise Stop(f"nothing releasable since {previous_tag}: no feat, fix, perf, refactor or breaking change",
                   ExitCode.NOTHING_TO_RELEASE)
    if auto.returncode != 0:
        raise Stop(f"commitizen bump failed: {(auto.stderr or auto.stdout).strip()}")
    if bump == "auto":
        return auto.stdout.strip()
    return cz_stdout(root, "bump", "--get-next", "--increment", bump.upper()).strip()


def changelog_args(version: str, date: str) -> list[str]:
    """commitizen's arguments for the entry of `version`, incremental: only the new entry changes."""
    return ["changelog", "--incremental", "--unreleased-version", f"v{version}", "--extra", f"date={date}"]


def cmd_plan(args: argparse.Namespace) -> None:
    root = Path(args.root)
    tag = git_repo.last_tag(root)
    version = next_version(root, tag, args.bump)
    if git_repo.tag_exists(root, f"v{version}"):
        raise Stop(f"tag v{version} already exists", ExitCode.NOTHING_TO_RELEASE)
    if git_repo.remote_branch_exists(root, f"chore/release-{version}"):
        raise Stop(f"branch chore/release-{version} already exists on origin", ExitCode.NOTHING_TO_RELEASE)
    if args.entry_out:
        entry = cz_stdout(root, *changelog_args(version, args.date or today()), "--dry-run")
        Path(args.entry_out).write_text(entry.strip("\n") + "\n")
    lines = f"version={version}\nprevious={tag}\n"
    sys.stdout.write(lines)
    if args.github_output:
        with open(args.github_output, "a") as fh:
            fh.write(lines)


def cmd_prepare(args: argparse.Namespace) -> None:
    root = Path(args.root)
    previous = args.previous.lstrip("v")
    for given in (args.version, previous):
        if not VERSION.fullmatch(given):
            raise Stop(f"{given!r} is not a version like 1.2.3")
    writes: dict[Path, str] = {}  # collected first, so a failure writes nothing
    for entry in manifests.read_version_files(root):
        path = root / entry.path
        try:
            writes[path] = manifests.bump_text(path.read_text(), entry.field, previous, args.version)
        except (OSError, ValueError, Stop) as exc:
            raise Stop(f"{entry.path}: {exc}") from None
    cz_stdout(root, *changelog_args(args.version, args.date or today()))  # writes CHANGELOG.md
    for path, text in writes.items():
        path.write_text(text)
    url = args.repo_url or git_repo.origin_url(root)
    changelog_path = root / CHANGELOG_FILE
    changelog_path.write_text(changelog.add_link(
        changelog_path.read_text(), f"[{args.version}]: {url}/compare/v{previous}...v{args.version}"))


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
        text = (root / CHANGELOG_FILE).read_text()
    except OSError:
        text = ""
    if not changelog.has_entry(text, version):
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
    entry = changelog.entry_for((root / CHANGELOG_FILE).read_text(), args.version)
    try:
        import jinja2
    except ImportError:
        raise Stop(f"jinja2 is not installed: {INSTALL_HINT}") from None
    template_dir = root / RELEASE_DIR
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(template_dir), undefined=jinja2.StrictUndefined,
                             keep_trailing_newline=True)
    try:
        template = env.get_template(NOTES_TEMPLATE)
    except jinja2.TemplateNotFound:
        raise Stop(f"cannot read {RELEASE_DIR}/{NOTES_TEMPLATE}") from None
    sys.stdout.write(template.render(entry=entry.rstrip("\n"), version=args.version, repo=args.repo))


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
