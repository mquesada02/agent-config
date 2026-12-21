# Issue 746: `audit ledger report`, the ledger part of the draft done report.
import pathlib
import unittest

from audit_support import finding_event, link_event, round_event, status_event
from test_ledger import LedgerCase

PLAN = "plan-review-5.3"


class LedgerReportTest(LedgerCase):
    def report(self):
        return self.audit("ledger", "report", "--worktree", self.repo)

    def lines(self):
        result = self.report()
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.decode().splitlines()

    def test_it_prints_the_highest_round_of_each_loop_phase(self):
        self.write_ledger("feature", [round_event(1), round_event(2), round_event(1, phase="final"),
                                      round_event(1, loop="plan-review-3")])
        self.assertEqual(self.lines(), ["ledger report", "rounds code-review correctness: 2", "rounds code-review final: 1",
                                        "rounds plan-review-3 correctness: 1"])

    def test_it_prints_each_status_with_the_by_id_of_a_superseded_finding(self):
        self.write_ledger("feature", [
            round_event(),
            finding_event("A", kind="Minor"), finding_event("B"), finding_event("C", kind="Minor"),
            finding_event("D", kind="Minor"), finding_event("E", kind="Minor"),
            status_event("B", "fixed"), status_event("C", "deferred"), status_event("D", "rejected"),
            status_event("A", "superseded", by="B"),
        ])
        self.assertEqual(self.lines()[2:], ["finding A Minor a.py:1 superseded by B", "finding B Blocking a.py:1 fixed",
                                            "finding C Minor a.py:1 deferred", "finding D Minor a.py:1 rejected",
                                            "finding E Minor a.py:1 open"])

    def test_the_latest_status_is_in_force_and_clears_the_by_id(self):
        self.write_ledger("feature", [round_event(), finding_event("A", kind="Minor"), finding_event("B"),
                                      status_event("A", "superseded", by="B"), status_event("A", "deferred")])
        self.assertEqual(self.lines()[2], "finding A Minor a.py:1 deferred")

    def test_the_linked_block_is_left_out(self):
        self.write_ledger("src", [round_event(loop=PLAN), finding_event("P1", loop=PLAN)])
        self.write_ledger("feature", [round_event(), finding_event("A", kind="Minor"), link_event()])
        self.assertEqual(self.lines(), ["ledger report", "rounds code-review correctness: 1", "finding A Minor a.py:1 open"])

    def test_the_same_ledger_gives_the_same_text(self):
        self.write_ledger("feature", [round_event(), finding_event("A", kind="Minor")])
        self.assertEqual(self.report().stdout, self.report().stdout)

    def test_it_writes_nothing(self):
        self.write_ledger("feature", [round_event()])
        before = self.raw()
        self.report()
        self.assertEqual(self.raw(), before)

    def test_a_missing_ledger_exits_2(self):
        result = self.report()
        self.assertEqual(result.returncode, 2)
        self.assertIn("ledger unavailable", result.stdout.decode())

    def test_an_invalid_ledger_exits_2(self):
        self.write_ledger("feature", ["not json"])
        self.assertEqual(self.report().returncode, 2)

    def test_extra_arguments_are_refused(self):
        result = self.audit("ledger", "report", "--worktree", self.repo, "--id", "x")
        self.assertEqual(result.returncode, 2)


class RecordsDocTest(unittest.TestCase):
    def test_every_record_has_one_row_that_names_its_failure(self):
        path = pathlib.Path(__file__).resolve().parents[2] / "docs" / "agents" / "records.md"
        rows = [line for line in path.read_text().splitlines() if line.startswith("| ") and not line.startswith("| ---")]
        first_cells = [row.split("|")[1].strip() for row in rows]
        records = [f"`{kind}`" for kind in ("round", "round-retire", "finding", "finding-amend", "verdict", "verdict-retire", "status", "extension",
                                           "extension-amend", "standing-extension", "size-approval", "size-approval-amend", "phase-commit", "link")]
        records += [f"S{n}" for n in range(1, 12)] + ["XC"] + [f"L{n}" for n in range(1, 7)]
        records += ["Draft done report, `ledger report` block", "Draft done report, summary and rulings", "Verdict file"]
        for record in records:
            with self.subTest(record=record):
                self.assertEqual(first_cells.count(record), 1)
        for row in rows:
            with self.subTest(row=row):
                self.assertTrue(row.split("|")[2].strip())


if __name__ == "__main__":
    unittest.main()
