"""Tests for plugins/ai/scripts/phase.sh: a ticket's phase status in the tracker (a `phase:<name>`
label) and in the local run state (`.ai/<branch>/notes.md`), with a fake `gh` that logs its
arguments and answers from environment variables."""

import os
import stat
import subprocess
import sys
import unittest
from pathlib import Path

from support import make_tmp

SCRIPT = Path(__file__).resolve().parents[1] / "plugins/ai/scripts/phase.sh"

FAKE_GH = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$FAKE_LOG"
case "$1 $2" in
  "issue view") [[ -n "${FAKE_ISSUE_FAIL:-}" ]] && exit 1; echo "${FAKE_ISSUE_JSON:-{\\"state\\":\\"OPEN\\",\\"labels\\":[]}}" ;;
  "issue edit") [[ -z "${FAKE_EDIT_FAIL:-}" ]] ;;
  "label list") echo "${FAKE_LABELS:-[]}" ;;
  "label create") exit 0 ;;
  "pr view") [[ -n "${FAKE_PR_JSON:-}" ]] || exit 1; echo "$FAKE_PR_JSON" ;;
  "pr ready") exit 0 ;;
  "pr edit") exit 0 ;;
  *) exit 1 ;;
esac
"""


def issue(*names: str, state: str = "OPEN") -> str:
    items = ",".join(f'{{"name":"{n}"}}' for n in names)
    return f'{{"state":"{state}","labels":[{items}]}}'


class PhaseTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = make_tmp(self)
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        gh = bin_dir / "gh"
        gh.write_text(FAKE_GH)
        gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
        self.log = self.tmp / "log"
        self.state = self.tmp / ".ai/feature/42-thing"
        self.env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_LOG": str(self.log)}

    def run_script(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(SCRIPT), *args], cwd=self.tmp, capture_output=True, text=True, env={**self.env, **env})

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []

    @staticmethod
    def parse(out: str) -> dict[str, str]:
        return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)

    def notes(self, *lines: str) -> None:
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "notes.md").write_text("".join(f"2026-11-24T10:00:0{i}Z {l}\n" for i, l in enumerate(lines)))

    def get(self, *extra: str, **env: str) -> dict[str, str]:
        result = self.run_script("get", "--issue", "42", "--state-dir", str(self.state), *extra, **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return self.parse(result.stdout)

    # --- get ---------------------------------------------------------------------------

    def test_new_ticket_starts_at_plan(self) -> None:
        out = self.get()
        self.assertEqual(out["PHASE"], "plan")
        self.assertEqual(out["TRACKER"], "")
        self.assertEqual(out["LOCAL"], "")

    def test_tracker_status_decides_without_local_state(self) -> None:
        out = self.get(FAKE_ISSUE_JSON=issue("enhancement", "phase:review"))
        self.assertEqual(out["TRACKER"], "review")
        self.assertEqual(out["PHASE"], "review")
        self.assertIn("issue view 42 --json state,labels", self.calls())

    def test_defined_ticket_goes_to_plan(self) -> None:
        self.assertEqual(self.get(FAKE_ISSUE_JSON=issue("phase:define"))["PHASE"], "plan")

    def test_stopped_mid_phase_resumes_that_phase(self) -> None:
        self.notes("plan started", "plan done approved", "build started", "build checked")
        out = self.get(FAKE_ISSUE_JSON=issue("phase:build"))
        self.assertEqual(out["LOCAL"], "build started")
        self.assertEqual(out["PHASE"], "build")

    def test_finished_phase_resumes_at_the_next(self) -> None:
        self.notes("plan started", "plan done", "build started", "build done", "fixes started review R1")
        out = self.get(FAKE_ISSUE_JSON=issue("phase:build"))
        self.assertEqual(out["LOCAL"], "build done")
        self.assertEqual(out["PHASE"], "verify")

    def test_local_state_wins_when_work_went_back(self) -> None:
        self.notes("review started", "build started")
        self.assertEqual(self.get(FAKE_ISSUE_JSON=issue("phase:build"))["PHASE"], "build")

    def test_local_state_without_a_tracker(self) -> None:
        self.notes("plan started", "plan done")
        result = self.run_script("get", "--state-dir", str(self.state))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.parse(result.stdout)["PHASE"], "build")
        self.assertEqual(self.calls(), [])

    def test_open_pr_waits_in_ship(self) -> None:
        for events in [("review started", "review done"), ("ship started", "ship done")]:
            with self.subTest(events=events):
                self.notes(*events)
                out = self.get("--branch", "feature/42-thing", FAKE_PR_JSON='{"state":"OPEN","isDraft":false}')
                self.assertEqual(out["PR"], "open")
                self.assertEqual(out["PHASE"], "ship")
        self.assertIn("pr view feature/42-thing --json state,isDraft", self.calls())

    def test_draft_pr_is_reported(self) -> None:
        self.notes("ship started")
        out = self.get("--branch", "b", FAKE_PR_JSON='{"state":"OPEN","isDraft":true}')
        self.assertEqual(out["PR"], "draft")

    def test_merged_pr_goes_to_learn_then_done(self) -> None:
        self.notes("ship started")
        merged = '{"state":"MERGED","isDraft":false}'
        self.assertEqual(self.get("--branch", "b", FAKE_PR_JSON=merged)["PHASE"], "learn")
        self.notes("ship started", "learn started", "learn done")
        self.assertEqual(self.get("--branch", "b", FAKE_PR_JSON=merged)["PHASE"], "done")

    def test_closed_pr_stops_the_run(self) -> None:
        out = self.get("--branch", "b", FAKE_PR_JSON='{"state":"CLOSED","isDraft":false}')
        self.assertEqual(out["PR"], "closed")
        self.assertEqual(out["PHASE"], "closed")

    def test_no_pr_holds_the_run_in_ship(self) -> None:
        self.notes("ship started", "ship done")
        out = self.get("--branch", "b")
        self.assertEqual(out["PR"], "none")
        self.assertEqual(out["PHASE"], "ship")

    def test_done_status_is_final(self) -> None:
        out = self.get(FAKE_ISSUE_JSON=issue("phase:done", state="CLOSED"))
        self.assertEqual(out["PHASE"], "done")

    # --- enter / exit ------------------------------------------------------------------

    def events(self) -> list[str]:
        return [line.split(" ", 1)[1] for line in (self.state / "notes.md").read_text().splitlines()]

    def test_enter_moves_the_tracker_status_and_logs_locally(self) -> None:
        result = self.run_script(
            "enter", "verify", "--issue", "42", "--state-dir", str(self.state), "--note", "full check next",
            FAKE_ISSUE_JSON=issue("enhancement", "phase:build"),
            FAKE_LABELS='[{"name":"phase:build"},{"name":"phase:verify"}]')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.parse(result.stdout), {"PHASE": "verify", "TRACKER": "updated"})
        self.assertIn("issue edit 42 --remove-label phase:build --add-label phase:verify", self.calls())
        self.assertFalse(any(c.startswith("label create") for c in self.calls()))
        self.assertEqual(self.events(), ["verify started full check next"])
        # The guard hook reads the current phase from the first line of this file.
        self.assertEqual((self.state / "phase").read_text(), "verify\n")

    def test_enter_creates_only_its_own_missing_label(self) -> None:
        self.run_script("enter", "plan", "--issue", "42", "--state-dir", str(self.state))
        creates = [c for c in self.calls() if c.startswith("label create")]
        self.assertEqual(len(creates), 1)
        self.assertTrue(creates[0].startswith("label create phase:plan "))
        self.assertIn("issue edit 42 --add-label phase:plan", self.calls())

    def test_enter_keeps_going_when_the_tracker_fails(self) -> None:
        result = self.run_script(
            "enter", "build", "--issue", "42", "--state-dir", str(self.state), FAKE_EDIT_FAIL="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.parse(result.stdout)["TRACKER"], "failed")
        self.assertIn("#42", result.stderr)
        self.assertEqual(self.events(), ["build started"])

    def test_enter_without_an_issue_is_local_only(self) -> None:
        result = self.run_script("enter", "build", "--state-dir", str(self.state))
        self.assertEqual(self.parse(result.stdout)["TRACKER"], "skipped")
        self.assertEqual(self.calls(), [])

    def test_define_has_no_run_state_yet(self) -> None:
        result = self.run_script("enter", "define", "--issue", "42")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.parse(result.stdout)["TRACKER"], "updated")
        self.assertIn("issue edit 42 --add-label phase:define", self.calls())
        self.assertFalse((self.tmp / ".ai").exists())

    def test_exit_logs_done_and_the_next_get_moves_on(self) -> None:
        self.run_script("enter", "review", "--issue", "42", "--state-dir", str(self.state))
        result = self.run_script("exit", "review", "--state-dir", str(self.state), "--note", "no blockers")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.events()[-1], "review done no blockers")
        self.assertEqual(self.get(FAKE_ISSUE_JSON=issue("phase:review"))["PHASE"], "ship")

    # --- local markdown tracker -------------------------------------------------------

    def local_project(self) -> tuple[Path, Path]:
        """A repo whose config says tracker local, with one ticket file; returns (repo, ticket)."""
        repo = self.tmp / "proj"
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        (repo / "docs/agents").mkdir(parents=True)
        (repo / "docs/agents/ai.json").write_text('{"tracker": "local"}')
        ticket = repo / ".scratch/checkout/issues/03-pay.md"
        ticket.parent.mkdir(parents=True)
        ticket.write_text("# Pay by card\n\nStatus: ready-for-agent\n\nWhat to build.\n")
        return repo, ticket

    def run_in(self, cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["bash", str(SCRIPT), *args], cwd=cwd, capture_output=True, text=True,
                              env=self.env)

    def test_local_tracker_keeps_the_phase_in_the_ticket_file(self) -> None:
        repo, ticket = self.local_project()
        rel = ".scratch/checkout/issues/03-pay.md"
        first = self.run_in(repo, "enter", "build", "--issue", rel, "--state-dir", str(self.state))
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(self.parse(first.stdout), {"PHASE": "build", "TRACKER": "updated"})
        self.run_in(repo, "enter", "verify", "--issue", rel, "--state-dir", str(self.state))
        self.assertEqual(ticket.read_text(),
                         "# Pay by card\n\nStatus: ready-for-agent\nPhase: verify\n\nWhat to build.\n")
        self.assertEqual(self.calls(), [])  # no gh for a local tracker

    def test_local_tracker_status_is_read_by_path_or_number(self) -> None:
        repo, ticket = self.local_project()
        ticket.write_text("# Pay by card\n\nStatus: ready-for-agent\nPhase: review\n")
        for ref in (str(ticket), "3", "03"):
            with self.subTest(ref=ref):
                result = self.run_in(repo, "get", "--issue", ref)
                self.assertEqual(result.returncode, 0, result.stderr)
                out = self.parse(result.stdout)
                self.assertEqual((out["TRACKER"], out["PHASE"]), ("review", "review"))
        missing = self.run_in(repo, "get", "--issue", "9")
        self.assertEqual(missing.returncode, 1)
        failed = self.run_in(repo, "enter", "plan", "--issue", "9", "--state-dir", str(self.state))
        self.assertEqual(self.parse(failed.stdout)["TRACKER"], "failed")

    def test_the_phase_list_matches_the_python_scripts(self) -> None:
        sys.path.insert(0, str(SCRIPT.parent))
        import runstate

        line = next(line for line in SCRIPT.read_text().splitlines() if line.startswith("phases=("))
        self.assertEqual(line, f"phases=({' '.join(runstate.PHASES)} done)")

    def test_bad_usage_exits_64(self) -> None:
        state = str(self.state)
        cases = [
            (), ("bogus",), ("enter",), ("enter", "triage", "--state-dir", state),
            ("enter", "plan", "--issue", "x", "--state-dir", state), ("exit", "plan"),
            ("get", "--issue"), ("get", "--colour", "red"),
        ]
        for args in cases:
            with self.subTest(args=args):
                self.assertEqual(self.run_script(*args).returncode, 64)
        self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main()
