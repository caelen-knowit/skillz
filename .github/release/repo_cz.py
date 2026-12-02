"""commitizen with this repo's commit rules, run as `python repo_cz.py <cz arguments>`.

The rules class is registered here instead of installed as a plugin package, so the only
dependencies are the hashed ones in requirements.txt. Differences from stock conventional commits:
  * only first-parent commits count: a squash-merged PR title is the commit subject, and the
    commits inside a merged branch do not;
  * every `type(scope)!:` subject is read (stock drops `chore(deps)!:` from the changelog);
  * a body counts only through its `BREAKING CHANGE:` lines (stock reads every body line as a
    possible subject, so a `feat: ...` line in a PR description would bump the version).
"""
import re
import sys

from commitizen.cli import main
from commitizen.cz import registry
from commitizen.cz.conventional_commits import ConventionalCommitsCz

RULES_NAME = "repo_cz"  # `name` in cz.toml
BREAKING_FOOTER = re.compile(r"BREAKING[ -]CHANGE:")


class RepoCz(ConventionalCommitsCz):
    # a subject `type(scope)!: message`, or a `BREAKING CHANGE:` footer line
    commit_parser = (
        r"^(?P<change_type>\w+|BREAKING[\- ]CHANGE)"  # feat, fix, chore, ...
        r"(?:\((?P<scope>[^()\r\n]*)\))?"  # optional (scope)
        r"(?P<breaking>!)?"  # optional ! marks a breaking change
        r":\s(?P<message>.*)"  # the rest, possibly ending in (#123)
    )

    def changelog_message_builder_hook(self, message, commit):
        """One line per commit: its subject, plus a BREAKING CHANGE footer as a marker. Other
        body paragraphs that look like `type: text` are not changes."""
        if message["change_type"].startswith("BREAKING") or commit.title.endswith(message["message"]):
            return message
        return None

    def filter_commits_before_bump(self, commits):
        kept = self.filter_commits(commits)
        for commit in kept:
            commit.body = "\n".join(line for line in commit.body.splitlines() if BREAKING_FOOTER.match(line))
        return kept

    def filter_commits(self, commits):
        """Follow the first parent from the newest commit (commitizen lists newest first)."""
        by_rev = {commit.rev: commit for commit in commits}
        kept, rev = [], commits[0].rev if commits else None
        while rev in by_rev:
            kept.append(by_rev[rev])
            rev = by_rev[rev].parents[0] if by_rev[rev].parents else None
        return kept


if __name__ == "__main__":
    registry[RULES_NAME] = RepoCz
    sys.exit(main())
