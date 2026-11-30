"""Keeps ADR 0002 (adopt community skills per phase) complete.

It needs a heading for each of the seven phases, the three packs it chooses from, the slices of #13
that take over each open item, and the statement that /ai:discuss returns. ADR 0001 must link to
it. The checks look at structure (headings, names, issue numbers), never at prose. No network.
"""

import re
import unittest
from pathlib import Path

DOCS = Path(__file__).resolve().parents[1] / "docs/adr"
PHASES = ("DEFINE", "PLAN", "BUILD", "VERIFY", "REVIEW", "SHIP", "LEARN")
PACKS = ("Pocock", "Osmani", "gstack")
SLICES = tuple(range(50, 57))


def adr_0002() -> Path:
    found = sorted(DOCS.glob("0002-*.md"))
    assert len(found) == 1, f"expected one docs/adr/0002-*.md, found {len(found)}"
    return found[0]


def adr_problems(text: str) -> list[str]:
    """Everything missing from the ADR text; empty when it is complete."""
    found = []
    headings = re.findall(r"^#{2,4} (.+)$", text, re.M)
    for phase in PHASES:
        if not any(h.strip().upper().startswith(phase) for h in headings):
            found.append(f"no heading for phase {phase}")
    for pack in PACKS:
        if pack not in text:
            found.append(f"does not name {pack}")
    for number in SLICES:
        if f"#{number}" not in text:
            found.append(f"does not mention slice #{number}")
    if not re.search(r"/ai:discuss.*\breturns?\b|\breturns?\b.*/ai:discuss", text):
        found.append("does not say /ai:discuss returns")
    return found


COMPLETE = (
    "".join(f"## {p}\n\n" for p in PHASES)
    + "Pocock, Osmani and gstack.\n"
    + " ".join(f"#{n}" for n in SLICES)
    + "\n`/ai:discuss` returns.\n"
)


class AdrTest(unittest.TestCase):
    def test_adr_0002_is_complete(self) -> None:
        self.assertEqual(adr_problems(adr_0002().read_text()), [])

    def test_adr_0001_links_to_adr_0002(self) -> None:
        text = next(DOCS.glob("0001-*.md")).read_text()
        self.assertIn(adr_0002().name, text)


class AdrProblemsTest(unittest.TestCase):
    def test_a_complete_text_has_no_problems(self) -> None:
        self.assertEqual(adr_problems(COMPLETE), [])

    def test_a_missing_phase_heading_is_reported(self) -> None:
        text = COMPLETE.replace("## VERIFY\n\n", "")
        self.assertEqual(adr_problems(text), ["no heading for phase VERIFY"])

    def test_a_phase_named_only_in_prose_has_no_heading(self) -> None:
        text = COMPLETE.replace("## LEARN\n\n", "LEARN is covered below.\n")
        self.assertEqual(adr_problems(text), ["no heading for phase LEARN"])

    def test_a_missing_pack_or_slice_is_reported(self) -> None:
        text = COMPLETE.replace("gstack", "x").replace("#53", "x")
        self.assertEqual(adr_problems(text), ["does not name gstack", "does not mention slice #53"])

    def test_discuss_not_returning_is_reported(self) -> None:
        text = COMPLETE.replace("`/ai:discuss` returns.", "")
        self.assertEqual(adr_problems(text), ["does not say /ai:discuss returns"])


if __name__ == "__main__":
    unittest.main()
