# `size-approval-amend`: a new owner answer backs an earlier size-approval; S5 judges that approval by its latest amendment.
# Also: S5 reads a number with comma groups of three digits ("1,100") as the whole number 1100.
import json
import re
import unittest

from audit_support import ask_rows, event, stamp
from test_brief import read_brief
from test_claude_md import ROOT_CLAUDE_MD, read, section
from test_extension_s5 import ExtensionCase
from test_ledger import LedgerCase
from test_size_approval import APPROVED_AT, HEAD, NOT_FOUND, QUOTE, size_approval

NEW = "yes, approve the larger size"
LATER = "yes, go on with this size now"
ASK = "Approve about 300 changed lines?"
AMENDED_AT = 300


def amend(number=1, quote=NEW, at=AMENDED_AT):
    return event("size-approval-amend", approval=number, quote=quote, time=stamp(at))


def answer(at=250, quote=NEW, question=ASK, call_id="ask2"):
    return ask_rows(call_id, {question: f"Sure, {quote}."}, at, question=question)


class AmendS5Test(ExtensionCase):
    def test_a_new_answer_after_the_approval_backs_it(self):
        self.passes(answer(), events=[size_approval(), amend()])

    def test_the_same_ledger_without_the_amendment_fails(self):
        self.fails(answer(), NOT_FOUND, events=[size_approval()])

    def test_an_answer_that_names_the_size_in_another_form_does_not_back_the_original_but_the_amendment_does(self):
        bad = "Approve about three hundred changed lines?"
        rows = ask_rows("ask1", {bad: f"Sure, {QUOTE}."}, 100, question=bad)
        self.fails(rows, f"{HEAD}: the question does not name the approved size", events=[size_approval()])
        self.setUp()
        self.passes(rows + answer(), events=[size_approval(), amend()])

    def test_the_amendment_quote_must_be_in_real_user_input(self):
        self.fails(answer(quote="something else"), NOT_FOUND, events=[size_approval(), amend()])

    def test_the_question_of_the_new_answer_must_name_the_size(self):
        self.fails(answer(question="Approve the change?"), f"{HEAD}: the question does not name the approved size",
                   events=[size_approval(), amend()])

    def test_an_answer_before_the_original_event_fails(self):
        # ask_rows stamps the answer row one second after the question row; the original event is stamped APPROVED_AT
        for at, counts in ((APPROVED_AT - 2, False), (APPROVED_AT - 1, False), (APPROVED_AT, True)):
            with self.subTest(at=at):
                self.setUp()
                events = [size_approval(), amend()]
                if counts:
                    self.passes(answer(at=at), events=events)
                else:
                    self.fails(answer(at=at), f"{HEAD}: the answer is not after the original size-approval", events=events)

    def test_an_answer_after_the_amendment_fails(self):
        self.fails(answer(at=AMENDED_AT), f"{HEAD}: the answer is after the event", events=[size_approval(), amend()])

    def test_one_answer_does_not_back_an_approval_and_the_amendment_of_another(self):
        events = [size_approval(), size_approval(at=290, quote=NEW), amend(1, NEW)]
        self.fails(answer(), "size-approval 2 (300 lines): the answer already backs another size-approval", events=events)

    def test_the_amendment_replaces_the_own_quote_of_the_approval(self):
        # the original quote is backed, the amendment quote is not: the amendment is in force, so the approval fails
        rows = ask_rows("ask1", {ASK: f"Sure, {QUOTE}."}, 100, question=ASK)
        self.fails(rows, NOT_FOUND, events=[size_approval(), amend()])

    def test_the_latest_amendment_is_in_force(self):
        events = [size_approval(), amend(1, NEW, 260), amend(1, LATER, 270)]
        self.fails(answer(), NOT_FOUND, events=events)
        self.setUp()
        self.passes(answer() + answer(at=255, quote=LATER, call_id="ask3"), events=events)

    def test_an_amendment_does_not_change_the_lines(self):
        self.fails(answer(question="Approve about 400 changed lines?"), f"{HEAD}: the question does not name the approved size",
                   events=[size_approval(), amend()])


class SizeApprovalSeparatorTest(ExtensionCase):
    def case(self, question, lines=1100):
        quote = "yes, approve it"
        events = [size_approval(lines=lines, quote=quote)]
        rows = ask_rows("ask1", {question: f"Sure, {quote}."}, 100, question=question)
        return rows, events, f"size-approval 1 ({lines} lines): the question does not name the approved size"

    def test_a_number_with_a_thousands_separator_names_the_size(self):
        for question in ("Do you approve a size of 1,100 lines?", "Approve 1,100.", "Approve 1,100?", "Approve 1100 lines?"):
            with self.subTest(question):
                self.setUp()
                rows, events, _ = self.case(question)
                self.passes(rows, events=events)

    def test_a_longer_number_does_not_name_the_size(self):
        for question in ("Approve 11,100 lines?", "Approve 1,1000 lines?", "Approve 1,100,000 lines?", "Approve 1,100.5 lines?",
                         "Approve 21100 lines?", "Approve 1,200 lines?"):
            with self.subTest(question):
                self.setUp()
                rows, events, reason = self.case(question)
                self.fails(rows, reason, events=events)


class AmendLedgerTest(LedgerCase):
    def with_approval(self):
        self.ok("size-approval", "--lines", "1100", "--quote", QUOTE)

    def test_an_amendment_of_an_earlier_approval_is_written_and_shown(self):
        self.with_approval()
        self.ok("size-approval-amend", "--approval", "1", "--quote", NEW)
        written = self.written()[-1]
        written.pop("time")
        self.assertEqual(written, {"kind": "size-approval-amend", "approval": 1, "quote": NEW})
        shown = self.audit("ledger", "show", "--worktree", self.repo).stdout.decode().splitlines()
        self.assertEqual(json.loads(shown[-1])["approval"], 1)

    def test_an_amendment_of_a_missing_approval_is_refused(self):
        self.refused("size-approval-amend", "--approval", "1", "--quote", NEW)
        self.with_approval()
        for number in ("2", "0", "-1", "x"):
            with self.subTest(number=number):
                self.refused("size-approval-amend", "--approval", number, "--quote", NEW)
        self.assertEqual(len(self.written()), 1)

    def test_a_short_quote_is_refused(self):
        self.with_approval()
        for quote in ("1234567", "x" * 501, "abcd\nefgh", "''''''''", ""):
            with self.subTest(quote=quote):
                self.refused("size-approval-amend", "--approval", "1", "--quote", quote)

    def test_an_amendment_cannot_change_the_lines(self):
        self.with_approval()
        for flags in (("--lines", "300"), ("--extension", "1"), ("--rounds", "1")):
            with self.subTest(flags=flags):
                self.refused("size-approval-amend", "--approval", "1", "--quote", NEW, *flags)

    def test_a_missing_flag_is_refused(self):
        self.with_approval()
        self.refused("size-approval-amend", "--approval", "1")
        self.refused("size-approval-amend", "--quote", NEW)

    def test_the_approval_flag_is_refused_for_other_events(self):
        self.refused("size-approval", "--lines", "300", "--quote", QUOTE, "--approval", "1")

    def test_the_help_lists_the_amend_event(self):
        text = self.audit("ledger", "--help").stdout.decode()
        self.assertRegex(text, r"size-approval-amend\s+--approval[^\n]*--quote")


class DocsTest(unittest.TestCase):
    def test_claude_md_lists_the_amend_event_after_the_size_approval_event(self):
        text = section(read(ROOT_CLAUDE_MD), 6)
        bullet = re.search(r"^- `size-approval-amend`:.*$", text, re.MULTILINE).group(0)
        for phrase in ("`--approval`", "`--quote`", "`--lines`"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, bullet)
        self.assertGreater(text.index("- `size-approval-amend`:"), text.index("- `size-approval`:"))

    def test_the_brief_names_the_amend_event(self):
        reading = read_brief().split("## Reading the ledger", 1)[1].split("## Reading the sessions", 1)[0]
        self.assertIn("`size-approval-amend`", reading)


if __name__ == "__main__":
    unittest.main()
