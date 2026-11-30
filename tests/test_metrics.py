"""Tests for plugins/ai/scripts/metrics.py: the sanitised run-metrics record and the "Run stats"
line, built from a ticket's raw run state (`.ai/<branch>/`: guard-log.jsonl, decisions.jsonl,
notes.md, preset). Runs the script in a throwaway git repo."""

import json
import os
import subprocess
import unittest
from datetime import datetime, timezone
from pathlib import Path

from support import make_tmp

SCRIPT = Path(__file__).resolve().parents[1] / "plugins/ai/scripts/metrics.py"
BRANCH = "feature/34-learn"
# Raw text that must never reach the metrics record. The fake key is built from pieces so the
# repo's own secrets guardrail does not block committing this file.
FAKE_KEY = "AKIA" + "IOSFODNN7" + "EXAMPLE"
RAW = [FAKE_KEY, "/home/someone/private", "git push origin main", "RAW-QUESTION", "RAW-ANSWER",
       "RAW-REASON", "RAW-DECISION", "RAW-FAILURE", "RAW-VERIFY"]


FAKE_GH = """#!/usr/bin/env bash
case "$1 $2" in
  "pr view") cat "$FAKE_BODY" ;;
  "pr edit") while [[ $# -gt 0 ]]; do [[ "$1" == --body-file ]] && cp "$2" "$FAKE_EDITED"; shift; done ;;
  *) exit 1 ;;
esac
"""


def jsonl(*entries: dict) -> str:
    return "".join(json.dumps(e) + "\n" for e in entries)


class MetricsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = make_tmp(self)
        self.repo = self.tmp / "repo"
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.repo)], check=True)
        self.state = self.repo / ".ai" / BRANCH
        self.state.mkdir(parents=True)
        self.out_file = self.tmp / "metrics.jsonl"

    def write_full_run(self) -> None:
        """A run with blocks, checkpoints, stops, decisions, retries and timed phases."""
        block = {"time": "2026-11-24T10:05:00Z", "branch": BRANCH, "ticket": 34, "phase": "build",
                 "reason": "RAW-REASON"}
        (self.state / "guard-log.jsonl").write_text(jsonl(
            {**block, "rule": "secrets", "command": f"echo {FAKE_KEY} > /home/someone/private"},
            {**block, "rule": "secrets", "command": f"git commit -m {FAKE_KEY}"},
            {**block, "rule": "no-force-push-protected", "command": "git push origin main --force"},
        ))
        (self.state / "decisions.jsonl").write_text(jsonl(
            {"time": "t", "kind": "override", "phase": None, "by": "human", "preset": "autonomous",
             "project_preset": "supervised"},
            {"time": "t", "kind": "stop", "phase": "plan", "by": "human", "trigger": "plan",
             "question": "RAW-QUESTION", "answer": "RAW-ANSWER"},
            {"time": "t", "kind": "decision", "phase": "build", "by": "agent",
             "decision": "RAW-DECISION", "reason": "RAW-REASON"},
            {"time": "t", "kind": "checkpoint", "phase": "build", "by": "human", "trigger": "uncertain",
             "question": "RAW-QUESTION", "reason": "RAW-REASON"},
            {"time": "t", "kind": "decision", "phase": "verify", "by": "agent",
             "decision": "RAW-DECISION", "reason": "RAW-REASON"},
            {"time": "t", "kind": "stop", "phase": "ship", "by": "human", "trigger": "merge",
             "question": "RAW-QUESTION"},
        ))
        (self.state / "notes.md").write_text(
            "2026-11-24T10:00:00Z plan started\n"
            "plan approved\n"
            "2026-11-24T10:12:00Z plan done\n"
            "2026-11-24T10:12:00Z build started\n"
            "2026-11-24T10:20:00Z build fix-attempt 1 RAW-FAILURE\n"
            "build fix-attempt 2 RAW-FAILURE\n"
            "2026-11-24T10:42:00Z build done\n"
            "2026-11-24T10:42:00Z verify started\n"
            "2026-11-24T10:45:00Z verify failed RAW-VERIFY\n"
            "2026-11-24T10:50:00Z verify done /home/someone/private\n"
        )
        (self.state / "preset").write_text("autonomous\n")

    def run_script(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["python3", str(SCRIPT), *args], cwd=self.repo, capture_output=True, text=True)

    def write(self, *extra: str) -> tuple[subprocess.CompletedProcess[str], list[dict]]:
        result = self.run_script("write", "--state-dir", str(self.state), "--branch", BRANCH,
                                 "--out", str(self.out_file), *extra)
        self.assertEqual(result.returncode, 0, result.stderr)
        records = [json.loads(line) for line in self.out_file.read_text().splitlines()]
        return result, records

    def test_record_has_counts_and_names_per_field(self) -> None:
        self.write_full_run()
        _, records = self.write()
        self.assertEqual(records, [{
            "ticket": 34,
            "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "preset": "autonomous",
            "preset_source": "override",
            "guardrail_blocks": {"no-force-push-protected": 1, "secrets": 2},
            "checkpoints": {"uncertain": 1},
            "stops": {"merge": 1, "plan": 1},
            "retries": {"build": 2, "verify": 1},
            "decisions": {"with_human": 3, "without_human": 2},
            "minutes_per_phase": {"plan": 12, "build": 30, "verify": 8},
        }])

    def test_record_keeps_no_raw_commands_paths_or_log_text(self) -> None:
        self.write_full_run()
        with (self.state / "guard-log.jsonl").open("a") as f:
            f.write(jsonl({"rule": "rm -rf /home/someone/private", "command": "x"}))
        with (self.state / "decisions.jsonl").open("a") as f:
            f.write(jsonl({"kind": "checkpoint", "trigger": f"leak {FAKE_KEY}", "question": "RAW-QUESTION"}))
        result, records = self.write()
        written = self.out_file.read_text() + result.stdout
        for raw in RAW:
            self.assertNotIn(raw, written)
        self.assertEqual(records[0]["guardrail_blocks"]["other"], 1)
        self.assertEqual(records[0]["checkpoints"]["other"], 1)

    def test_a_run_without_logs_counts_zero_and_takes_the_project_preset(self) -> None:
        config = self.repo / "docs/agents/ai.json"
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps({"preset": "autonomous"}))
        result = self.run_script("write", "--state-dir", str(self.state), "--branch", "chore/tidy",
                                 "--out", str(self.out_file))
        self.assertEqual(result.returncode, 0, result.stderr)
        rec = json.loads(self.out_file.read_text())
        self.assertEqual(rec["ticket"], None)
        self.assertEqual((rec["preset"], rec["preset_source"]), ("autonomous", "config"))
        self.assertEqual(rec["guardrail_blocks"], {})
        self.assertEqual(rec["retries"], {"build": 0, "verify": 0})
        self.assertEqual(rec["decisions"], {"with_human": 0, "without_human": 0})
        self.assertEqual(rec["minutes_per_phase"], {})

    def test_run_stats_line_is_built_from_the_same_counts(self) -> None:
        self.write_full_run()
        expected = ("Run stats: preset autonomous (override); guardrail blocks 3 (secrets 2, "
                    "no-force-push-protected 1); checkpoints 1 (uncertain 1); retries 3 (build 2, "
                    "verify 1); decisions 2 without a human, 3 with; 50 min (plan 12, build 30, verify 8)")
        stats = self.run_script("stats", "--state-dir", str(self.state), "--branch", BRANCH)
        self.assertEqual(stats.returncode, 0, stats.stderr)
        self.assertEqual(stats.stdout, expected + "\n")
        result, _ = self.write()
        self.assertIn(f"RUN_STATS={expected}\n", result.stdout)

    def test_run_stats_line_for_a_quiet_run(self) -> None:
        stats = self.run_script("stats", "--state-dir", str(self.state))
        self.assertEqual(stats.stdout, "Run stats: preset supervised; guardrail blocks 0; checkpoints 0; "
                                       "retries 0; decisions 0 without a human, 0 with; 0 min\n")

    def retro(self, vault: Path, *extra: str) -> subprocess.CompletedProcess[str]:
        body = self.tmp / "retro.md"
        body.write_text("## Retro\n\nThe `secrets` guardrail blocked a commit in BUILD.\n")
        return self.run_script("retro", "--state-dir", str(self.state), "--branch", BRANCH,
                               "--vault", str(vault), "--repo", "shop", "--body-file", str(body), *extra)

    def test_retro_note_goes_into_the_vault_with_frontmatter_and_links(self) -> None:
        self.write_full_run()
        vault = self.tmp / "vault"
        result = self.retro(vault, "--improvement", "https://github.com/o/toolkit/issues/9")
        self.assertEqual(result.returncode, 0, result.stderr)
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        note = vault / "retros" / f"{today}-shop-34.md"
        self.assertIn(f"RETRO_NOTE={note}\n", result.stdout)
        text = note.read_text()
        self.assertTrue(text.startswith(
            f"---\ntype: insight\nticket: 34\nrepo: shop\ndate: {today}\npreset: autonomous\n"))
        self.assertIn("[[shop]]", text)
        self.assertIn("The `secrets` guardrail blocked a commit in BUILD.", text)
        self.assertIn("https://github.com/o/toolkit/issues/9", text)
        self.assertIn("Run stats: preset autonomous (override)", text)
        for raw in RAW:
            self.assertNotIn(raw, text)

    def test_retro_note_never_overwrites_an_existing_note(self) -> None:
        vault = self.tmp / "vault"
        first = self.retro(vault)
        second = self.retro(vault)
        self.assertEqual(second.returncode, 0, second.stderr)
        path1 = Path(first.stdout.split("RETRO_NOTE=")[1].strip())
        path2 = Path(second.stdout.split("RETRO_NOTE=")[1].strip())
        self.assertNotEqual(path1, path2)
        self.assertTrue(path2.name.endswith("-shop-34-2.md"))
        self.assertTrue(path1.exists() and path2.exists())

    def test_retro_takes_the_vault_from_the_config_and_fails_without_one(self) -> None:
        body = self.tmp / "retro.md"
        body.write_text("## Retro\n")
        args = ("retro", "--state-dir", str(self.state), "--branch", BRANCH, "--repo", "shop",
                "--body-file", str(body))
        missing = self.run_script(*args)
        self.assertEqual(missing.returncode, 1)
        self.assertIn("vault", missing.stderr)
        config = self.repo / "docs/agents/ai.json"
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps({"vault": str(self.tmp / "kb")}))
        result = self.run_script(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(list((self.tmp / "kb" / "retros").glob("*-shop-34.md"))), 1)

    def test_write_merges_the_counts_of_several_state_dirs(self) -> None:
        self.write_full_run()
        other = self.tmp / "main-checkout/.ai" / BRANCH
        other.mkdir(parents=True)
        (other / "guard-log.jsonl").write_text(jsonl({"rule": "secrets", "command": "x"}))
        (other / "decisions.jsonl").write_text(jsonl({"kind": "decision", "by": "agent"}))
        (other / "notes.md").write_text("2026-11-24T11:00:00Z build fix-attempt 3 RAW-FAILURE\n")
        _, records = self.write("--state-dir", str(other))
        self.assertEqual(records[0]["guardrail_blocks"], {"no-force-push-protected": 1, "secrets": 3})
        self.assertEqual(records[0]["decisions"], {"with_human": 3, "without_human": 3})
        self.assertEqual(records[0]["retries"], {"build": 3, "verify": 1})
        self.assertEqual(records[0]["preset_source"], "override")

    def update_pr(self, body: str) -> tuple[subprocess.CompletedProcess[str], str | None]:
        """Run update-pr against a fake gh whose PR has `body`; return the result and the new body."""
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir(exist_ok=True)
        gh = bin_dir / "gh"
        gh.write_text(FAKE_GH)
        gh.chmod(0o755)
        (self.tmp / "body.md").write_text(body)
        edited = self.tmp / "edited.md"
        env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}",
               "FAKE_BODY": str(self.tmp / "body.md"), "FAKE_EDITED": str(edited)}
        result = subprocess.run(["python3", str(SCRIPT), "update-pr", "--branch", BRANCH, "--run-stats",
                                 "Run stats: preset supervised; final"], cwd=self.repo,
                                capture_output=True, text=True, env=env)
        return result, edited.read_text() if edited.exists() else None

    def test_update_pr_replaces_the_run_stats_line_with_the_final_one(self) -> None:
        body = "Closes #34\n\n## Run stats\n\nRun stats: preset supervised; early\n\n## Risks\n\nn/a\n"
        result, edited = self.update_pr(body)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("PR_BODY=updated", result.stdout)
        self.assertEqual(edited, body.replace("early", "final"))

    def test_update_pr_appends_the_line_when_the_template_has_no_run_stats(self) -> None:
        result, edited = self.update_pr("Closes #34\n\n## Why\n\nBecause.\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(edited, "Closes #34\n\n## Why\n\nBecause.\n\nRun stats: preset supervised; final\n")

    def test_update_pr_fills_an_empty_run_stats_section(self) -> None:
        _, edited = self.update_pr("## Run stats\n\n<!-- the line -->\n\n## Risks\n")
        self.assertEqual(edited, "## Run stats\n\nRun stats: preset supervised; final\n\n<!-- the line -->\n\n## Risks\n")

    def test_write_appends_one_record_per_run(self) -> None:
        self.write()
        _, records = self.write("--issue", "7")
        self.assertEqual([r["ticket"] for r in records], [34, 7])
