"""Tests for plugins/ai/scripts/issues.sh with a fake `gh` that logs its arguments."""

import os
import stat
import subprocess
import unittest
from pathlib import Path

from support import make_tmp

SCRIPT = Path(__file__).resolve().parents[1] / "plugins/ai/scripts/issues.sh"

FAKE_GH = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$FAKE_LOG"
case "$1 $2" in
  "label list") echo "${FAKE_LABELS:-[]}" ;;
  "issue create")
    if [[ "$3" == "--help" ]]; then
      echo "      --blocked-by"; [[ -z "${FAKE_NO_PARENT:-}" ]] && echo "      --parent number"; exit 0
    fi
    [[ -z "${FAKE_CREATE_FAIL:-}" ]] || { echo "boom" >&2; exit 1; }
    while [[ $# -gt 0 ]]; do
      [[ "$1" == "--body-file" ]] && cp "$2" "$FAKE_BODY"
      shift
    done
    echo "https://github.com/o/r/issues/77" ;;
  *) exit 1 ;;
esac
"""


class IssuesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = make_tmp(self)
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        gh = bin_dir / "gh"
        gh.write_text(FAKE_GH)
        gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
        self.log = self.tmp / "log"
        self.body_out = self.tmp / "body-out"
        self.body = self.tmp / "body.md"
        self.body.write_text("## Problem\n\nSomething.\n")
        self.env = {
            **os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "FAKE_LOG": str(self.log), "FAKE_BODY": str(self.body_out),
        }

    def run_script(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True, env={**self.env, **env})

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []

    def create_calls(self) -> list[str]:
        return [c for c in self.calls() if c.startswith("issue create") and "--help" not in c]

    @staticmethod
    def parse(out: str) -> dict[str, str]:
        return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)

    def sub(self, *extra: str, **env: str) -> subprocess.CompletedProcess[str]:
        return self.run_script(
            "sub", "--parent", "12", "--title", "Slice one", "--body-file", str(self.body), *extra, **env)

    def test_sub_creates_linked_issue(self) -> None:
        result = self.sub("--blocked-by", "31,32")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.parse(result.stdout),
            {"ISSUE": "77", "URL": "https://github.com/o/r/issues/77", "PARENT": "12"})
        (call,) = self.create_calls()
        self.assertIn("--parent 12", call)
        self.assertIn("--blocked-by 31,32", call)
        self.assertIn("--title Slice one", call)
        self.assertIn(f"--body-file {self.body}", call)

    def test_related_appends_reference_and_is_standalone(self) -> None:
        result = self.run_script("related", "--from", "12", "--title", "Bug seen", "--body-file", str(self.body))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.parse(result.stdout),
            {"ISSUE": "77", "URL": "https://github.com/o/r/issues/77", "FROM": "12"})
        self.assertTrue(self.body_out.read_text().rstrip().endswith("Related to #12"))
        (call,) = self.create_calls()
        self.assertNotIn("--parent", call)
        self.assertNotIn("--blocked-by", call)
        self.assertEqual(self.body.read_text(), "## Problem\n\nSomething.\n")  # caller's file untouched

    def test_related_does_not_duplicate_reference(self) -> None:
        self.body.write_text("Text\n\nRelated to #12\n")
        self.run_script("related", "--from", "12", "--title", "T", "--body-file", str(self.body))
        self.assertEqual(self.body_out.read_text().count("Related to #12"), 1)

    def test_related_appends_when_body_mentions_longer_number(self) -> None:
        self.body.write_text("Text\n\nRelated to #123\n")
        self.run_script("related", "--from", "12", "--title", "T", "--body-file", str(self.body))
        self.assertTrue(self.body_out.read_text().rstrip().endswith("Related to #12"))

    def test_existing_label_is_applied_unknown_is_skipped(self) -> None:
        labels = '[{"name":"enhancement"},{"name":"enhancement-extra"}]'
        ok = self.sub("--label", "enhancement", FAKE_LABELS=labels)
        self.assertIn("--label enhancement", self.create_calls()[0])
        self.assertEqual(ok.stderr, "")
        self.log.unlink()
        skipped = self.sub("--label", "enhance", FAKE_LABELS=labels)
        self.assertEqual(skipped.returncode, 0, skipped.stderr)
        self.assertNotIn("--label", self.create_calls()[0])
        self.assertIn("enhance", skipped.stderr)

    def test_never_assigns_closes_or_creates_labels(self) -> None:
        labels = '[{"name":"x"}]'
        self.sub("--blocked-by", "5", "--label", "x", FAKE_LABELS=labels)
        self.run_script(
            "related", "--from", "12", "--title", "T", "--body-file", str(self.body),
            "--label", "x", FAKE_LABELS=labels)
        text = "\n".join(self.calls())
        for word in ("--assignee", "--add-assignee", "close", "reopen", "label create"):
            self.assertNotIn(word, text)

    def test_bad_usage_exits_64(self) -> None:
        body = str(self.body)
        cases = [
            ("sub", "--title", "T", "--body-file", body),
            ("sub", "--parent", "abc", "--title", "T", "--body-file", body),
            ("sub", "--parent", "12", "--title", "T", "--body-file", body, "--blocked-by", "3,x"),
            ("sub", "--parent", "12", "--title", "T", "--body-file", str(self.tmp / "missing.md")),
            ("sub", "--parent", "12", "--body-file", body),
            ("related", "--from", "12", "--title", "T"),
            ("bogus",),
            (),
        ]
        for args in cases:
            with self.subTest(args=args):
                self.assertEqual(self.run_script(*args).returncode, 64)
        self.assertEqual(self.create_calls(), [])

    def test_gh_without_parent_support_fails_clearly(self) -> None:
        result = self.sub(FAKE_NO_PARENT="1")
        self.assertEqual(result.returncode, 1)
        self.assertIn("--parent", result.stderr)
        self.assertEqual(self.create_calls(), [])

    def test_create_failure_prints_no_issue(self) -> None:
        result = self.sub(FAKE_CREATE_FAIL="1")
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("ISSUE=", result.stdout)


if __name__ == "__main__":
    unittest.main()
