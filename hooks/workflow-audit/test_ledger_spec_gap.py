# Issue 1130: `audit ledger finding` and `finding-amend` refuse a Minor finding with spec-gap wording unless it has --not-spec-gap.
import os
import unittest

from test_ledger import ROUND, LedgerCase

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

MISSING_TEST_WORDS = ("missing test", "lacks a test", "without a test", "no unit test", "does not test", "test does not cover",
                      "not covered by a test", "not covered by tests")
CODE_WORDS = ("spec says", "spec case", "spec line", "no test", "not tested", "untested", "untestable", "cannot be tested",
              "does not assert", "does not check", *MISSING_TEST_WORDS)
PLAN_WORDS = ("no test", "untestable", "cannot be tested", "not testable", *MISSING_TEST_WORDS)
PLAN = "plan-review-3"
WHY = "the note is about a style rule, not a spec line"


def finding(loop, reason, *extra, finding_id="M1", kind="Minor"):
    if kind == "Blocking":
        extra += ("--quote", reason, "--raised")
    return ("--id", finding_id, "--loop", loop, "--phase", "correctness", "--round", "1", "--loc", "a.py:3", "--type", kind,
            "--reason", reason, *extra)


class SpecGapCase(LedgerCase):
    def setUp(self):
        super().setUp()
        self.ok("round", *ROUND)
        self.ok("round", "--loop", PLAN, "--phase", "correctness", "--round", "1", "--reviewer", "rev1")

    def report(self):
        result = self.audit("ledger", "report", "--worktree", self.repo)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.decode().splitlines()


class FindingTest(SpecGapCase):
    def test_each_code_review_word_is_refused(self):
        for word in CODE_WORDS:
            with self.subTest(word=word):
                message = self.refused("finding", *finding("code-review", f"the test {word} here"))
                self.assertIn(word, message)
                self.assertIn("--not-spec-gap", message)

    def test_each_plan_review_word_is_refused(self):
        for word in PLAN_WORDS:
            with self.subTest(word=word):
                self.assertIn(word, self.refused("finding", *finding(PLAN, f"the rule is {word} here")))

    def test_the_words_ignore_case_and_white_space(self):
        self.refused("finding", *finding("code-review", "The Spec  SAYS A and B"))

    def test_the_plan_review_loops_do_not_refuse_the_bare_word_spec(self):
        for reason in ("the spec says A", "the spec case is vague", "the spec line is long"):
            with self.subTest(reason=reason):
                self.ok("finding", *finding(PLAN, reason, finding_id=f"P{len(reason)}"))

    def test_a_plain_minor_finding_passes(self):
        self.ok("finding", *finding("code-review", "the name is long"))

    def test_a_minor_reason_about_tests_without_a_gap_phrase_passes(self):
        for loop in ("code-review", PLAN):
            with self.subTest(loop=loop):
                self.ok("finding", *finding(loop, "rename the test helper", finding_id=f"T{len(loop)}"))

    def test_a_blocking_finding_with_spec_gap_words_passes(self):
        self.ok("finding", *finding("code-review", "spec says A and B but the test checks A", kind="Blocking"))

    def test_the_override_passes_and_is_stored_and_reported(self):
        self.ok("finding", *finding("code-review", "the spec says A", "--not-spec-gap", WHY))
        self.assertEqual(self.written()[-1]["not_spec_gap"], WHY)
        self.assertEqual(self.report()[-1], f"finding M1 Minor a.py:3 open not-spec-gap: {WHY}")

    def test_the_override_is_refused_on_a_blocking_finding(self):
        self.refused("finding", *finding("code-review", "it breaks", "--not-spec-gap", WHY, kind="Blocking"))

    def test_an_empty_override_is_refused(self):
        self.refused("finding", *finding("code-review", "the spec says A", "--not-spec-gap", ""))

    def test_a_finding_without_the_override_has_a_plain_report_line(self):
        self.ok("finding", *finding("code-review", "the name is long"))
        self.assertEqual(self.report()[-1], "finding M1 Minor a.py:3 open")


class AmendTest(SpecGapCase):
    def setUp(self):
        super().setUp()
        self.ok("finding", *finding("code-review", "the name is long"))

    def amend(self, reason, *extra):
        return ("--id", "M1", "--reason", reason, *extra)

    def test_an_amendment_with_spec_gap_words_is_refused(self):
        self.assertIn("spec says", self.refused("finding-amend", *self.amend("now the spec says A")))

    def test_an_amendment_with_the_override_passes_and_the_report_shows_it(self):
        self.ok("finding-amend", *self.amend("now the spec says A", "--not-spec-gap", WHY))
        self.assertEqual(self.report()[-1], f"finding M1 Minor a.py:3 open not-spec-gap: {WHY}")

    def test_the_override_of_the_finding_is_not_inherited_by_an_amendment(self):
        self.ok("finding", *finding("code-review", "the spec says A", "--not-spec-gap", WHY, finding_id="M2"))
        self.refused("finding-amend", "--id", "M2", "--reason", "the spec says B")

    def test_an_amendment_without_the_override_drops_it_from_the_report(self):
        self.ok("finding", *finding("code-review", "the spec says A", "--not-spec-gap", WHY, finding_id="M2"))
        self.ok("finding-amend", "--id", "M2", "--reason", "the name is long")
        self.assertEqual(self.report()[-1], "finding M2 Minor a.py:3 open")

    def test_the_override_is_refused_on_an_amendment_of_a_blocking_finding(self):
        self.ok("finding", *finding("code-review", "it breaks", finding_id="B1", kind="Blocking"))
        self.refused("finding-amend", "--id", "B1", "--reason", "it breaks", "--quote", "it breaks", "--raised", "--not-spec-gap", WHY)


class DocsTest(unittest.TestCase):
    def text(self, *parts):
        with open(os.path.join(ROOT, *parts)) as handle:
            return handle.read()

    def test_claude_md_names_the_reviewer_rule_and_the_flag(self):
        text = self.text("CLAUDE.md")
        self.assertIn("**Spec gaps are Blocking.**", text)
        self.assertIn("--not-spec-gap", text.split("- `finding`:", 1)[1].split("- `finding-amend`:", 1)[0])

    def test_the_auditor_brief_fails_l1_on_a_reason_that_does_not_hold(self):
        l1 = self.text("hooks", "workflow-audit", "auditor-brief.md").split("- **L1.**", 1)[1].split("- **L2.**", 1)[0]
        self.assertIn("`--not-spec-gap`", l1)
        self.assertIn("still fails L1", l1)

    def test_the_plan_review_skill_asks_for_untestable_requirements_in_the_final_phase(self):
        self.assertIn("requirement that no test can check", self.text("skills", "plan-review", "SKILL.md"))
