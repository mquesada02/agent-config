# The `standing-extension` ledger event, the `--standing` form of `extension`, and their S5 check against real user input.
import json
import re
import unittest

from audit_support import ask_rows, bash_row, event, extension_event, owner_row, round_event, stamp
from test_brief import read_brief
from test_claude_md import ROOT_CLAUDE_MD, read, section
from test_extension_s5 import HUMAN, ExtensionCase, rounds
from test_ledger import LedgerCase
from test_pre_dispatch import LOOP_3, LOOP_41, PreDispatchCase, at, write_command
from test_pre_dispatch import rounds as pd_rounds

QUOTE = "yes, up to 2 extra rounds are fine"
ASK = "Approve up to 2 extra rounds per loop phase?"
STANDING_AT = 100
EXTENSION_AT = 200
CAPPED = {"loop": "code-review", "phase": "correctness"}
HEAD = "standing-extension 1 (2 rounds)"


def standing(at=STANDING_AT, rounds_=2, quote=QUOTE):
    return event("standing-extension", rounds=rounds_, quote=quote, time=stamp(at))


def citing(at=EXTENSION_AT, standing_number=1, rounds_=1, **where):
    return event("extension", **{**CAPPED, **where}, rounds=rounds_, standing=standing_number, time=stamp(at))


def answer(at=50, question=ASK, call_id="ask1", quote=QUOTE):
    return ask_rows(call_id, {question: f"Sure, {quote}."}, at, question=question)


class StandingLedgerTest(LedgerCase):
    FLAGS = ("--loop", "code-review", "--phase", "correctness", "--rounds", "1")

    def at_cap(self):
        for number in range(1, 6):
            self.ok("round", "--loop", "code-review", "--phase", "correctness", "--round", str(number), "--reviewer", "rev1")

    def test_a_standing_extension_is_written_shown_and_reported(self):
        self.ok("standing-extension", "--rounds", "2", "--quote", QUOTE)
        written = self.written()[-1]
        written.pop("time")
        self.assertEqual(written, {"kind": "standing-extension", "rounds": 2, "quote": QUOTE})
        shown = self.audit("ledger", "show", "--worktree", self.repo).stdout.decode().splitlines()
        self.assertEqual(json.loads(shown[-1])["kind"], "standing-extension")
        self.at_cap()
        self.ok("extension", *self.FLAGS, "--standing", "1")
        report = self.audit("ledger", "report", "--worktree", self.repo).stdout.decode()
        self.assertIn("standing-extension 1: up to 2 rounds per loop phase", report)
        self.assertIn("extension code-review correctness +1 cites standing-extension 1", report)

    def test_a_citing_extension_is_written_without_a_quote(self):
        self.ok("standing-extension", "--rounds", "2", "--quote", QUOTE)
        self.at_cap()
        self.ok("extension", *self.FLAGS, "--standing", "1")
        written = self.written()[-1]
        written.pop("time")
        self.assertEqual(written, {"kind": "extension", "loop": "code-review", "phase": "correctness", "rounds": 1, "standing": 1})

    def test_the_rounds_of_a_standing_extension_are_1_to_5(self):
        for value in ("0", "6", "-1", "abc"):
            with self.subTest(value):
                self.refused("standing-extension", "--rounds", value, "--quote", QUOTE)
        self.ok("standing-extension", "--rounds", "5", "--quote", QUOTE)

    def test_a_standing_extension_needs_its_two_flags_and_no_other(self):
        self.refused("standing-extension", "--rounds", "2")
        self.refused("standing-extension", "--quote", QUOTE)
        self.refused("standing-extension", "--rounds", "2", "--quote", QUOTE, "--loop", "code-review")
        self.refused("standing-extension", "--rounds", "2", "--quote", "short")

    def test_an_extension_with_both_a_quote_and_a_standing_is_refused(self):
        self.ok("standing-extension", "--rounds", "2", "--quote", QUOTE)
        self.at_cap()
        self.refused("extension", *self.FLAGS, "--quote", QUOTE, "--standing", "1")

    def test_an_extension_with_neither_a_quote_nor_a_standing_is_refused(self):
        self.at_cap()
        self.refused("extension", *self.FLAGS)

    def test_an_extension_that_cites_an_unknown_standing_extension_is_refused(self):
        self.at_cap()
        self.refused("extension", *self.FLAGS, "--standing", "1")
        self.ok("standing-extension", "--rounds", "2", "--quote", QUOTE)
        self.refused("extension", *self.FLAGS, "--standing", "2")
        self.refused("extension", *self.FLAGS, "--standing", "0")

    def test_a_citing_extension_still_needs_the_cap_to_be_reached(self):
        self.ok("standing-extension", "--rounds", "2", "--quote", QUOTE)
        self.refused("extension", *self.FLAGS, "--standing", "1")

    def test_an_extension_with_a_quote_is_written_as_before(self):
        self.at_cap()
        self.ok("extension", *self.FLAGS, "--quote", QUOTE)
        self.assertEqual(self.written()[-1]["quote"], QUOTE)

    def test_an_extension_amend_of_a_citing_extension_is_refused(self):
        self.ok("standing-extension", "--rounds", "2", "--quote", QUOTE)
        self.at_cap()
        self.ok("extension", *self.FLAGS, "--standing", "1")
        self.refused("extension-amend", "--extension", "1", "--quote", QUOTE)

    def test_the_help_lists_both_events(self):
        text = self.audit("ledger", "--help").stdout.decode()
        self.assertRegex(text, r"standing-extension\s+--rounds[^\n]*--quote")
        self.assertIn("--standing <n>", text)


class StandingS5Test(ExtensionCase):
    def passes_with(self, events, rows):
        self.passes(rows, events=events)

    def test_a_backed_standing_extension_and_a_citing_extension_pass(self):
        self.passes_with(rounds(5) + [standing(), citing()], answer())

    def test_two_citing_extensions_within_the_limit_pass(self):
        events = rounds(5) + [standing(), citing(), round_event(6, time=stamp(210)), citing(at=220)]
        self.passes_with(events, answer())

    def test_a_citing_extension_past_the_limit_fails(self):
        events = rounds(5) + [standing(rounds_=1), citing(), round_event(6, time=stamp(210)), citing(at=220)]
        self.fails(answer(question="Approve up to 1 extra rounds per loop phase?"),
                   "extension 2 (code-review correctness +1): past the limit of 1 rounds of standing-extension 1 for code-review correctness",
                   events=events)

    def test_one_extension_that_alone_exceeds_the_limit_fails(self):
        events = rounds(5) + [standing(rounds_=1), citing(rounds_=2)]
        self.fails(answer(question="Approve up to 1 extra rounds per loop phase?"),
                   "extension 1 (code-review correctness +2): past the limit of 1 rounds of standing-extension 1 for code-review correctness",
                   events=events)

    def test_each_loop_phase_has_its_own_budget(self):
        final = {"phase": "final"}
        events = (rounds(5) + [standing(rounds_=1), citing(rounds_=1)] + rounds(3, **final) + [citing(at=230, **final)])
        self.passes_with(events, answer(question="Approve up to 1 extra rounds per loop phase?"))

    def test_each_loop_has_its_own_budget(self):
        other = {"loop": "plan-review-3"}
        events = (rounds(5) + [standing(rounds_=1), citing(rounds_=1)] + rounds(5, **other) + [citing(at=230, **other)])
        self.passes_with(events, answer(question="Approve up to 1 extra rounds per loop phase?"))

    def test_a_quote_that_no_answer_holds_fails(self):
        self.fails(answer(quote="something else"), f"{HEAD}: quote not found in real user input",
                   events=rounds(5) + [standing()])

    def test_a_citing_extension_of_an_unbacked_standing_extension_fails(self):
        item = self.s5(answer(quote="something else"), events=rounds(5) + [standing(), citing()])
        self.assertEqual(item["result"], "fail")
        self.assertIn("extension 1 (code-review correctness +1): cites standing-extension 1, which no answer backs", item["evidence"])

    def test_a_question_that_does_not_name_the_rounds_fails(self):
        for question in ("Approve extra rounds?", "Approve up to 12 extra rounds?", "Approve up to 2.5 extra rounds?"):
            with self.subTest(question):
                self.fails(answer(question=question), f"{HEAD}: the question does not name the approved rounds", events=rounds(5) + [standing()])

    def test_a_typed_quote_fails(self):
        self.fails([owner_row(QUOTE, 50, HUMAN)], f"{HEAD}: the quote is in typed user text, not in an AskUserQuestion answer",
                   events=rounds(5) + [standing()])

    def test_an_answer_after_the_event_fails(self):
        self.fails(answer(at=STANDING_AT), f"{HEAD}: the answer is after the event", events=rounds(5) + [standing()])

    def test_one_answer_backs_one_standing_extension(self):
        self.fails(answer(), "standing-extension 2 (2 rounds): the answer already backs another standing-extension",
                   events=rounds(5) + [standing(), standing(at=STANDING_AT + 1)])

    def test_an_extension_with_a_quote_is_checked_as_before(self):
        self.passes([owner_row("please allow one more round", 100, HUMAN)],
                    events=rounds(5) + [extension_event(time=stamp(EXTENSION_AT), quote="please allow one more round")])
        self.fails([], "extension 1 (code-review correctness +1): quote not found in real user input",
                   events=rounds(5) + [extension_event(time=stamp(EXTENSION_AT), quote="please allow one more round")])

    def test_a_standing_extension_with_no_citing_extension_passes_when_backed(self):
        self.passes_with(rounds(1) + [standing()], answer())


class PreDispatchTest(PreDispatchCase):
    """The pre-dispatch view of the plan-review loops keeps the standing-extension events, so that an extension can cite them."""

    WHERE = {"loop": LOOP_3, "phase": "final"}

    def s5_of(self, *events):
        """The S5 item of a pre-dispatch audit of a ledger that holds one standing-extension (limit 1) and `events` after it."""
        self.write_ledger("feature", [*pd_rounds(LOOP_3, "final", 4), round_event(loop=LOOP_41), standing(rounds_=1), *events])
        self.register_session("coordinator", [bash_row(write_command(self.repo), "w1", 50)]
                              + answer(question="Approve up to 1 extra rounds per loop phase?"))
        self.pre_dispatch()
        return self.pd_item("S5")

    def test_a_citing_extension_of_a_plan_review_loop_passes_s5(self):
        item = self.s5_of(citing(**self.WHERE))
        self.assertEqual(item["result"], "pass", item["evidence"])

    def test_a_citing_extension_past_the_limit_fails_s5(self):
        item = self.s5_of(citing(**self.WHERE), round_event(5, time=at(5), **self.WHERE), citing(at=EXTENSION_AT + 10, **self.WHERE))
        self.assertEqual(item["result"], "fail")
        self.assertIn("past the limit of 1 rounds of standing-extension 1 for plan-review-3 final", self.pd_item("S5")["evidence"])


class RuleTextTest(unittest.TestCase):
    def test_claude_md_states_when_the_cap_question_may_be_skipped(self):
        text = section(read(ROOT_CLAUDE_MD), 6)
        bullet = re.search(r"^- `standing-extension`:.*$", text, re.MULTILINE).group(0)
        for phrase in ("`--rounds`", "`--quote`", "AskUserQuestion", "`--standing <n>`", "one worktree", "no other worktree"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, bullet)
        self.assertGreater(text.index("- `standing-extension`:"), text.index("- `extension`:"))
        self.assertIn("The session may skip the cap question only when a backed `standing-extension` of this worktree has rounds left "
                      "for that loop phase", text)

    def test_the_brief_says_a_citing_extension_holds_no_quote(self):
        self.assertIn("`extension` line with `standing` cites a `standing-extension` line", read_brief())


if __name__ == "__main__":
    unittest.main()
