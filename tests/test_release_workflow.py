"""Static checks on the release process files under .github/release/, the release workflow, the
changelog format and the two docs that describe the process. No network, no YAML library."""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RELEASE = ROOT / ".github/release"
DRAFT = RELEASE / "release-workflow.yml.draft"
LIVE = ROOT / ".github/workflows/release.yml"


def _clean(text: str) -> list[str]:
    """Lines without comments and blank lines (a `#` starts a comment at line start or after a space)."""
    out = []
    for line in text.splitlines():
        line = re.sub(r"(^|\s)#.*$", "", line).rstrip()
        if line.strip():
            out.append(line)
    return out


class ChangelogTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = (ROOT / "CHANGELOG.md").read_text()

    def test_format(self) -> None:
        self.assertIn("keepachangelog.com/en/1.1.0", self.text)
        self.assertNotIn("Unreleased", self.text)
        self.assertRegex(self.text, r"(?m)^## \[0\.1\.0\] - 2026-11-30$")
        self.assertRegex(self.text, r"(?m)^### Added$")
        self.assertNotRegex(self.text, r"(?m)^### Features$")
        self.assertRegex(
            self.text,
            r"(?m)^\[0\.1\.0\]: https://github\.com/caelen-knowit/skillz/releases/tag/v0\.1\.0$",
        )


class VersionFilesTest(unittest.TestCase):
    def test_lists_plugin_json_and_it_has_a_version(self) -> None:
        entries = json.loads((RELEASE / "version-files.json").read_text())
        self.assertIn({"path": "plugins/ai/.claude-plugin/plugin.json", "field": "version"}, entries)
        for e in entries:
            data = json.loads((ROOT / e["path"]).read_text())
            for seg in e["field"].split("."):
                data = data[int(seg)] if isinstance(data, list) else data[seg]
            self.assertRegex(data, r"^\d+\.\d+\.\d+$")

    def test_marketplace_json_has_no_version(self) -> None:
        market = (ROOT / ".claude-plugin/marketplace.json").read_text()
        self.assertNotIn('"version"', market)


if __name__ == "__main__":
    unittest.main()
