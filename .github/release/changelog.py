"""CHANGELOG.md as data: a preamble, the entries (newest first) and the link block, parsed once and
rendered back; plus rendering one new entry from commits and a template."""
import re
from dataclasses import dataclass, field

from commits import Commit
from errors import Stop

CHANGELOG_ENTRY_HEAD = re.compile(
    r"""
    ^\#\#\ \[(?P<version>[^\]]+)\]  # "## [1.2.3]", or "## [Unreleased]"
    (?:\ -\ .*)?$                   # optionally " - 2026-01-01" and the like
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

SECTION_BY_TYPE = {"feat": "Added", "fix": "Fixed", "perf": "Changed", "refactor": "Changed"}
SECTION_ORDER = ("Added", "Fixed", "Changed")  # breaking changes are always in Changed
TYPE_ORDER = tuple(SECTION_BY_TYPE)  # within a section: feat, fix, perf, refactor
BREAKING_SECTION = "Changed"


@dataclass
class Entry:
    version: str  # the text between the brackets of the head line
    text: str  # the head line and everything under it, without trailing blank lines


@dataclass
class Changelog:
    preamble: str = ""
    entries: list[Entry] = field(default_factory=list)  # newest first, as in the file
    links: list[str] = field(default_factory=list)

    def render(self) -> str:
        blocks = [self.preamble.strip("\n")] if self.preamble.strip() else []
        blocks += [entry.text for entry in self.entries]
        if self.links:
            blocks.append("\n".join(self.links))
        return "\n\n".join(blocks) + "\n"

    def with_entry(self, entry_text: str, version: str) -> "Changelog":
        """A copy with `entry_text` as the newest entry."""
        return Changelog(self.preamble, [Entry(version, entry_text.strip("\n")), *self.entries], self.links)

    def with_link(self, link: str) -> "Changelog":
        """A copy with `link` above the other links."""
        return Changelog(self.preamble, self.entries, [link, *self.links])

    def has_entry(self, version: str) -> bool:
        return any(entry.version == version for entry in self.entries)

    def entry_for(self, version: str) -> str:
        for entry in self.entries:
            if entry.version == version:
                return entry.text + "\n"
        raise Stop(f"CHANGELOG.md has no entry for {version}")


def parse(text: str) -> Changelog:
    """Split CHANGELOG.md into preamble, entries and the link block at the end."""
    lines = text.splitlines()
    end = len(lines)
    while end > 0 and (LINK_REFERENCE.match(lines[end - 1]) or not lines[end - 1].strip()):
        end -= 1
    links = [line for line in lines[end:] if LINK_REFERENCE.match(line)]
    body = lines[:end]

    preamble: list[str] = []
    entries: list[list[str]] = []
    for line in body:
        if CHANGELOG_ENTRY_HEAD.match(line):
            entries.append([line])
        elif entries:
            entries[-1].append(line)
        else:
            preamble.append(line)

    def make(entry_lines: list[str]) -> Entry:
        head = CHANGELOG_ENTRY_HEAD.match(entry_lines[0])
        return Entry(head["version"], "\n".join(entry_lines).strip("\n"))

    return Changelog("\n".join(preamble).strip("\n"),[make(e) for e in entries], links)


def _line(commit: Commit) -> str:
    scope = f"**{commit.scope}:** " if commit.scope else ""
    mark = "**BREAKING** " if commit.breaking else ""
    pr = f" (#{commit.pr})" if commit.pr else ""
    return f"- {mark}{scope}{commit.description}{pr}"


def _section(commit: Commit) -> str | None:
    return BREAKING_SECTION if commit.breaking else SECTION_BY_TYPE.get(commit.type)


def _rank(commit: Commit) -> tuple[int, int]:
    """Order inside a section: breaking changes first, then by type."""
    if commit.breaking:
        return (0, 0)
    return (1, TYPE_ORDER.index(commit.type))


def render_sections(commits: list[Commit]) -> str:
    """The `### Added`, `### Fixed`, `### Changed` sections for `commits` (newest first, as git
    lists them); each lists oldest first, and empty sections are left out."""
    oldest_first = list(reversed(commits))
    blocks = []
    for name in SECTION_ORDER:
        members = sorted((c for c in oldest_first if _section(c) == name), key=_rank)
        if members:
            blocks.append(f"### {name}\n\n" + "\n".join(_line(c) for c in members))
    return "\n\n".join(blocks)


def render_entry(commits: list[Commit], version: str, date: str, template: str) -> str:
    """One changelog entry from the template's `{{version}}`, `{{date}}` and `{{sections}}`."""
    out = (template.replace("{{version}}", version)
           .replace("{{date}}", date)
           .replace("{{sections}}", render_sections(commits)))
    return out.rstrip("\n") + "\n"
