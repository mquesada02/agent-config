# Issue 1259: the `verdict-retire` ledger event. It writes through the command line and lets XC accept the verdict of a reused verifier
# when a later verdict of the same finding comes from a verifier that is in order on its own.
import json
import unittest

from audit_support import LATE, EARLY, event, finding_event, round_event, subagent_rows, verdict_event
from test_ledger import LedgerCase, finding_flags
from test_ledger_checks import LedgerChecksCase

ROUND = ("--loop", "code-review", "--phase", "correctness")


def retire(finding="I1", verifier="early", by="late", **extra):
    return event("verdict-retire", finding=finding, verifier=verifier, by=by, **extra)


def retire_flags(finding="I1", verifier="ver1", by="ver2"):
    return ("--finding", finding, "--verifier", verifier, "--by", by)


class VerdictRetireWriteTest(LedgerCase):
    def setUp(self):
        super().setUp()
        self.ok("round", *ROUND, "--round", "1", "--reviewer", "rev1")
        self.ok("finding", *finding_flags("I1"))
        self.ok("verdict", "--finding", "I1", "--verifier", "ver1", "--result", "confirmed")
        self.ok("verdict", "--finding", "I1", "--verifier", "ver2", "--result", "confirmed")

    def test_a_retire_of_an_earlier_verdict_by_a_later_verifier_is_written_and_shown(self):
        self.ok("verdict-retire", *retire_flags())
        written = self.written()[-1]
        self.assertEqual({key: written[key] for key in ("kind", "finding", "verifier", "by")},
                         {"kind": "verdict-retire", "finding": "I1", "verifier": "ver1", "by": "ver2"})
        shown = self.audit("ledger", "show", "--worktree", self.repo).stdout.decode().splitlines()
        self.assertEqual(json.loads(shown[-1])["by"], "ver2")

    def test_a_finding_with_no_verdict_is_refused(self):
        self.ok("finding", *finding_flags("I2"))
        self.assertIn("no verdict of I2 from verifier ver1", self.refused("verdict-retire", *retire_flags("I2")))

    def test_an_unknown_finding_is_refused(self):
        self.assertIn("no verdict of I9 from verifier ver1", self.refused("verdict-retire", *retire_flags("I9")))

    def test_an_old_verifier_with_no_verdict_of_that_finding_is_refused(self):
        self.assertIn("no verdict of I1 from verifier ghost", self.refused("verdict-retire", *retire_flags(verifier="ghost")))

    def test_a_verdict_of_another_finding_does_not_count(self):
        self.ok("finding", *finding_flags("I2"))
        self.ok("verdict", "--finding", "I2", "--verifier", "ver3", "--result", "confirmed")
        self.assertIn("no verdict of I1 from verifier ver3 after", self.refused("verdict-retire", *retire_flags(by="ver3")))

    def test_a_new_verifier_with_no_verdict_is_refused(self):
        self.assertIn("no verdict of I1 from verifier ver9 after", self.refused("verdict-retire", *retire_flags(by="ver9")))

    def test_a_new_verdict_that_comes_before_the_old_one_is_refused(self):
        self.assertIn("no verdict of I1 from verifier ver1 after the verdict of verifier ver2",
                      self.refused("verdict-retire", *retire_flags(verifier="ver2", by="ver1")))

    def test_the_new_verifier_must_be_another_verifier(self):
        self.assertIn("cannot replace its own verdict", self.refused("verdict-retire", *retire_flags(by="ver1")))

    def test_a_verdict_is_retired_once(self):
        self.ok("verdict", "--finding", "I1", "--verifier", "ver3", "--result", "confirmed")
        self.ok("verdict-retire", *retire_flags())
        self.assertIn("retired already", self.refused("verdict-retire", *retire_flags(by="ver3")))

    def test_by_must_be_an_agent_id(self):
        for value in ("a b", "x" * 65, "a/b"):
            with self.subTest(value=value):
                self.assertIn("bad by", self.refused("verdict-retire", *retire_flags(by=value)))

    def test_a_missing_flag_and_a_foreign_flag_are_refused(self):
        self.refused("verdict-retire", "--finding", "I1", "--verifier", "ver1")
        self.refused("verdict-retire", *retire_flags(), "--result", "confirmed")

    def test_the_retire_leaves_both_verdicts_on_the_ledger(self):
        self.ok("verdict-retire", *retire_flags())
        self.assertEqual([item["kind"] for item in self.written()].count("verdict"), 2)

    def test_the_help_text_names_the_event(self):
        text = self.audit("ledger", "--help").stdout.decode()
        self.assertIn("verdict-retire --finding <id> --verifier <old agent id> --by <new agent id>", text)


class VerdictRetireXcTest(LedgerChecksCase):
    """Round 1 is stamped EARLY. A verifier that starts at EARLY is out of order for a finding of round 2; one that starts at LATE is in order."""

    def setUp(self):
        super().setUp()
        self.agents(late=subagent_rows(start=LATE), late2=subagent_rows(start=LATE), early=subagent_rows(start=EARLY),
                    early2=subagent_rows(start=EARLY), opus=subagent_rows(model="claude-opus-5-5", start=LATE))

    def xc(self, events):
        return self.items(events)["XC"]

    def base(self, *verifiers):
        return [round_event(1), round_event(2, reviewers=["late"]), finding_event("I1", n=2)] + [verdict_event("I1", name) for name in verifiers]

    def test_a_reused_verifier_fails_without_a_retire(self):
        item = self.xc(self.base("early", "late"))
        self.assertEqual(item["result"], "fail")
        self.assertIn("verifier early of I1: started before the previous round", item["evidence"])

    def test_an_in_order_new_verifier_retires_the_old_verdict(self):
        self.check(self.items(self.base("early", "late") + [retire()]), "XC", "pass", "4 reviewers and verifiers checked")

    def test_a_new_verifier_that_is_also_out_of_order_still_fails(self):
        item = self.xc(self.base("early", "early2") + [retire(by="early2")])
        self.assertEqual(item["result"], "fail")
        self.assertIn("verifier early of I1: started before the previous round", item["evidence"])
        self.assertIn("verifier early2 of I1: started before the previous round", item["evidence"])

    def test_a_chain_of_retires_cannot_pass_an_out_of_order_verdict(self):
        item = self.xc(self.base("early", "early2", "late") + [retire(by="early2"), retire(verifier="early2", by="late")])
        self.assertEqual(item["result"], "fail")
        self.assertIn("verifier early of I1: started before the previous round", item["evidence"])
        self.assertNotIn("verifier early2", item["evidence"])

    def test_a_new_verifier_that_is_not_a_subagent_does_not_replace(self):
        item = self.xc(self.base("early", "ghost") + [retire(by="ghost")])
        self.assertEqual(item["result"], "fail")
        self.assertIn("verifier early of I1: started before the previous round", item["evidence"])
        self.assertIn("verifier ghost of I1: not a subagent of an audited transcript", item["evidence"])

    def test_every_other_check_of_the_retired_verdict_still_runs(self):
        item = self.xc(self.base("opus", "ghost", "late") + [retire(verifier="opus"), retire(verifier="ghost")])
        self.assertEqual(item["result"], "fail")
        self.assertIn("verifier opus of I1: not a Sonnet subagent", item["evidence"])
        self.assertIn("verifier ghost of I1: not a subagent of an audited transcript", item["evidence"])

    def test_a_new_verifier_that_is_not_sonnet_fails_on_its_own_check(self):
        item = self.xc(self.base("early", "opus") + [retire(by="opus")])
        self.assertEqual(item["result"], "fail")
        self.assertIn("verifier opus of I1: not a Sonnet subagent", item["evidence"])
        self.assertNotIn("verifier early", item["evidence"])

    def test_a_retire_does_not_reach_another_finding_of_the_same_verifier(self):
        events = self.base("early", "late") + [finding_event("I2", n=2), verdict_event("I2", "early"), retire()]
        item = self.xc(events)
        self.assertEqual(item["result"], "fail")
        self.assertIn("verifier early of I2: started before the previous round", item["evidence"])
        self.assertNotIn("of I1", item["evidence"])

    def test_a_new_verifier_with_an_unreadable_start_time_does_not_replace(self):
        rows = subagent_rows(start=LATE)
        del rows[0]["timestamp"]
        self.agents(nostart=rows)
        item = self.xc(self.base("early", "nostart") + [retire(by="nostart")])
        self.assertEqual(item["result"], "fail")
        self.assertIn("verifier early of I1: started before the previous round", item["evidence"])

    def test_a_retire_with_no_new_verdict_makes_the_ledger_invalid_and_xc_fails_closed(self):
        item = self.xc(self.base("early") + [retire()])
        self.assertEqual(item["result"], "fail")
        self.assertIn("evidence unavailable: ledger is invalid", item["evidence"])

    def test_s4_is_unchanged_by_a_retire(self):
        self.check(self.items(self.base("early", "late") + [retire()]), "S4", "pass")


class VerdictRetireReportTest(LedgerCase):
    def test_the_report_lists_a_retired_verdict(self):
        self.write_ledger("feature", [round_event(1), finding_event("I1"), verdict_event("I1", "ver1"), verdict_event("I1", "ver2"),
                                      retire(verifier="ver1", by="ver2")])
        result = self.audit("ledger", "report", "--worktree", self.repo)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.decode().splitlines(),
                         ["ledger report", "rounds code-review correctness: 1", "finding I1 Blocking a.py:1 open",
                          "verdict-retire I1 verifier ver1 by ver2"])


if __name__ == "__main__":
    unittest.main()
