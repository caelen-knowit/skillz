"""The two things done to CHANGELOG.md text outside commitizen: add a compare link and cut one
version's entry out (commitizen renders new entries and leaves everything else as it is)."""
import re

from errors import Stop

ENTRY_HEAD = re.compile(
    r"""
    ^\#\#\ \[(?P<version>[^\]]+)\]  # "## [1.2.3]", optionally followed by " - 2026-01-01"
    """,
    re.VERBOSE,
)
LINK_REFERENCE = re.compile(
    r"""
    ^\[[^\]]+\]:\   # "[1.2.3]: " a link reference definition
    \S              # followed by the URL
    """,
    re.VERBOSE,
)


def has_entry(text: str, version: str) -> bool:
    return any((m := ENTRY_HEAD.match(line)) and m["version"] == version for line in text.splitlines())


def entry_for(text: str, version: str) -> str:
    """The entry of `version`: its head line down to the next entry or the link block."""
    entry: list[str] = []
    inside = False
    for line in text.splitlines():
        head = ENTRY_HEAD.match(line)
        if head:
            inside = head["version"] == version
        elif LINK_REFERENCE.match(line):
            inside = False
        if inside:
            entry.append(line)
    if not entry:
        raise Stop(f"CHANGELOG.md has no entry for {version}")
    return "\n".join(entry).strip("\n") + "\n"


def add_link(text: str, link: str) -> str:
    """`text` with `link` above the first link reference, or at the end when there is none."""
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if LINK_REFERENCE.match(line):
            return "\n".join([*lines[:index], link, *lines[index:]]) + "\n"
    return text.rstrip("\n") + f"\n\n{link}\n"
