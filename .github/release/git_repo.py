"""The only module that runs git. Every function takes the repository root."""
import re
import subprocess
from pathlib import Path

from errors import ExitCode, Stop

RECORD_SEPARATOR = "\x1e"  # starts each commit in `git log` output (ASCII "record separator")
FIELD_SEPARATOR = "\x1f"  # between a commit's subject and its body (ASCII "unit separator")
LOG_FORMAT = "--format=%x1e%s%x1f%b"  # the same two separators, as git spells them

GITHUB_REMOTE = re.compile(
    r"""
    github\.com[:/]   # https://github.com/owner/name or git@github.com:owner/name
    (?P<repo>.+?)     # owner/name
    (?:\.git)?$       # an optional .git suffix
    """,
    re.VERBOSE,
)


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    """Run git in `root`; never raises on a non-zero exit, callers read `returncode`."""
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=False)


def last_tag(root: Path) -> str:
    """The newest `v*` tag reachable from HEAD; Stop when there is none."""
    res = _git(root, "describe", "--tags", "--abbrev=0", "--match", "v*")
    tag = res.stdout.strip()
    if res.returncode != 0 or not tag:
        raise Stop("no v* tag found: tag the current baseline (for example v0.1.0) before releasing",
                   ExitCode.NOTHING_TO_RELEASE)
    return tag


def squash_subjects_since(root: Path, tag: str) -> list[tuple[str, str]]:
    """(subject, body) of each first-parent commit after `tag`, newest first."""
    out = _git(root, "log", "--first-parent", LOG_FORMAT, f"{tag}..HEAD").stdout
    records = []
    for record in out.split(RECORD_SEPARATOR):
        if record.strip():
            subject, _, body = record.partition(FIELD_SEPARATOR)
            records.append((subject, body))
    return records


def _has_origin(root: Path) -> bool:
    return "origin" in _git(root, "remote").stdout.split()


def tag_exists(root: Path, tag: str) -> bool:
    """True when the tag exists locally or, if there is an `origin`, there."""
    if _git(root, "rev-parse", "-q", "--verify", f"refs/tags/{tag}").returncode == 0:
        return True
    if _has_origin(root):
        return bool(_git(root, "ls-remote", "--tags", "origin", f"refs/tags/{tag}").stdout.strip())
    return False


def remote_branch_exists(root: Path, branch: str) -> bool:
    if not _has_origin(root):
        return False
    return bool(_git(root, "ls-remote", "--heads", "origin", f"refs/heads/{branch}").stdout.strip())


def origin_url(root: Path) -> str:
    """The https URL of the GitHub repository behind `origin`; Stop when it is not one."""
    match = GITHUB_REMOTE.search(_git(root, "remote", "get-url", "origin").stdout.strip())
    if not match:
        raise Stop("cannot work out the repository URL: pass --repo-url")
    return f"https://github.com/{match['repo']}"
