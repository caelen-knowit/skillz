"""Conventional commits and versions: parse a header, decide the bump, compute the next version."""
import re
from dataclasses import dataclass
from typing import NamedTuple

from errors import Stop

RELEASABLE_TYPES = frozenset({"feat", "fix", "perf", "refactor"})

CONVENTIONAL_HEADER = re.compile(
    r"""
    ^(?P<type>[A-Za-z]+)       # feat, fix, ...
    (?:\((?P<scope>[^)]*)\))?  # optional (scope)
    (?P<bang>!)?               # optional ! marks a breaking change
    :\                         # colon and one space (escaped: the pattern ignores plain spaces)
    (?P<description>.+)$       # the rest, possibly ending in (#123)
    """,
    re.VERBOSE,
)
PR_NUMBER_SUFFIX = re.compile(
    r"""
    \s*\(\#(?P<pr>\d+)\)$  # a trailing (#123), as a squash merge adds it
    """,
    re.VERBOSE,
)
BREAKING_FOOTER = re.compile(
    r"""
    ^BREAKING[\ -]CHANGE:  # a footer line; the same words inside a sentence do not count
    """,
    re.VERBOSE | re.MULTILINE,
)
SEMVER = re.compile(
    r"""
    v?(?P<major>\d+)\.(?P<minor>\d+)\.(?P<patch>\d+)  # 1.2.3, with an optional v
    """,
    re.VERBOSE,
)


@dataclass(frozen=True)
class Commit:
    type: str
    scope: str | None
    description: str
    pr: str | None
    breaking: bool


class Version(NamedTuple):
    major: int
    minor: int
    patch: int

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}"

    @classmethod
    def parse(cls, text: str) -> "Version":
        match = SEMVER.fullmatch(text.strip())
        if not match:
            raise Stop(f"{text!r} is not a version like 1.2.3")
        return cls(int(match["major"]), int(match["minor"]), int(match["patch"]))


def parse_header(subject: str, body: str = "") -> Commit | None:
    """Parse `type(scope)!: description (#n)`; None for anything that is not a conventional header."""
    match = CONVENTIONAL_HEADER.match(subject.strip())
    if not match:
        return None
    description = match["description"]
    pr = PR_NUMBER_SUFFIX.search(description)
    if pr:
        description = description[: pr.start()]
    return Commit(
        type=match["type"].lower(),
        scope=match["scope"],
        description=description,
        pr=pr["pr"] if pr else None,
        breaking=bool(match["bang"]) or bool(BREAKING_FOOTER.search(body)),
    )


def parse_log(records: list[tuple[str, str]]) -> list[Commit]:
    """Commits from (subject, body) pairs, skipping non-conventional ones and release commits."""
    commits = []
    for subject, body in records:
        commit = parse_header(subject, body)
        if commit and not (commit.type == "chore" and commit.scope == "release"):
            commits.append(commit)
    return commits


def is_releasable(commits: list[Commit]) -> bool:
    return any(c.type in RELEASABLE_TYPES or c.breaking for c in commits)


def auto_bump(commits: list[Commit], previous: Version) -> str:
    """The bump `auto` picks: "major", "minor" or "patch".

    A breaking change is major from 1.0.0 on and minor while the version is 0.x (so auto never
    produces 1.0.0); a feat is minor; anything else is patch."""
    breaking = any(c.breaking for c in commits)
    if breaking and previous.major >= 1:
        return "major"
    if breaking or any(c.type == "feat" for c in commits):
        return "minor"
    return "patch"


def next_version(previous: Version, bump: str, commits: list[Commit]) -> Version:
    """`previous` bumped by "major", "minor", "patch" or "auto" (see auto_bump)."""
    if bump == "auto":
        bump = auto_bump(commits, previous)
    match bump:
        case "major":
            new = Version(previous.major + 1, 0, 0)
        case "minor":
            new = Version(previous.major, previous.minor + 1, 0)
        case "patch":
            new = Version(previous.major, previous.minor, previous.patch + 1)
        case _:
            raise Stop(f"unknown bump {bump!r}: use auto, patch, minor or major")
    return new
