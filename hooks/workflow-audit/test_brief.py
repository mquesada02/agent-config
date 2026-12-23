import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from audit_support import HERE, AuditCase, round_event

BRIEF = os.path.join(HERE, "auditor-brief.md")
GITIGNORE = os.path.join(HERE, "..", "..", ".gitignore")
AUDIT_PATH = "~/.claude/hooks/workflow-audit/audit"


def read_brief():
    with open(BRIEF, encoding="utf-8") as handle:
        return handle.read()


class BriefTextTest(unittest.TestCase):
    def setUp(self):
        self.text = read_brief()
        self.full, _, self.variant = self.text.partition("## Pre-dispatch variant")

    def ledger_section(self):
        return self.full.split("## Reading the ledger", 1)[1].split("## Reading the sessions", 1)[0]

    def l1_item(self):
        return self.full.split("- **L1.**", 1)[1].split("- **L2.**", 1)[0]

    def l6_item(self):
        return self.full.split("- **L6.**", 1)[1].split("## Reading the ledger", 1)[0]

    def test_l6_covers_only_the_tickets_of_step_4(self):
        self.assertIn("This rule covers only the tickets of step 4 (made by `/mattpocock-skills:to-tickets` from a map). "
                      "A single ticket filed to track a small task follows the small-task path: it is not judged as a ticket of step 4, "
                      "and its code-review rounds are enough.", self.l6_item())

    def test_l6_passes_a_research_branch_unless_it_shows_a_sign_of_a_ticket_of_step_4(self):
        item = self.l6_item()
        for phrase in ("A research ticket of a map (section 7 step 1) is not a ticket of step 4.",
                       "On a branch whose name starts with `research/`, L6 passes with the evidence \"research branch\"",
                       "no linked block (`linked from` or `linked ledger unavailable`), "
                       "no `plan-review-5.3` round in the own events, "
                       "and no skip ruling `Ruling: skip steps 5.2 and 5.3`",
                       "With such a sign, judge the branch by the rules above.",
                       "Read the branch name with `git -C <worktree> rev-parse --abbrev-ref HEAD`",
                       "do not trust only the branch name that the session passes",
                       "If the command fails, apply the rules above (fail closed)."):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, item)

    def test_l6_passes_a_ticket_with_the_spec_form_or_the_skip_ruling_form(self):
        item = self.l6_item()
        for phrase in ("Form (a): the spec link and the plan-review rounds exist",
                       "Form (b): the draft done report holds the ruling `Ruling: skip steps 5.2 and 5.3, <why>, <cost if wrong>` "
                       "and the ticket's links to the general spec sections, both as lines of the draft done report. "
                       "Check only that these lines are there: do not judge whether the links are correct, because the step 4.1 review does that.",
                       "A passing pair of lines: `Ruling: skip steps 5.2 and 5.3, the ticket adds no decision that the general spec lacks, "
                       "the ticket spec is not reviewed on its own` and `Spec sections: <link to a general spec section>` with at least one link.",
                       "A ticket with no plan-review rounds in either place and without form (b) fails."):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, item)

    def test_l1_judges_the_reason_in_force_and_s10_results_are_s_results(self):
        l1 = self.l1_item()
        for phrase in ("reason in force", "latest amendment",
                       "A raised finding (`\"raised\":true`) is a Blocking finding that the loop session raised itself: no reviewer of the "
                       "round reported it as Blocking with that quote.",
                       "Its quote is not matched against reviewer text.",
                       "For a raise of section 7 step 3 (c) and for a section 6 spec mismatch, the quote comes from the map or the spec.",
                       "For any other Blocking finding that the loop session found in a code-review loop, the quote is the evidence that "
                       "section 6 names for its type: the quoted code, the quoted statement, or the sentence that states the concrete failure."):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, l1)
        self.assertNotIn("as before this change", self.text)
        self.assertIn("S10 results are S results, which you never write", self.full)
        self.assertIn("reason in force", self.variant.split("**L1, pre-dispatch.**", 1)[1])

    def test_l3_compares_the_done_report_with_the_current_ledger_report_word_for_word(self):
        l3 = self.full.split("- **L3.**", 1)[1].split("- **L4.**", 1)[0]
        for phrase in ("`python3 -I ~/.claude/hooks/workflow-audit/audit ledger report --worktree <worktree>` word for word",
                       "Run that command yourself", "exits with a status other than 0 (evidence unavailable)",
                       "missing, changed or out of order", "`superseded by <id>`", "makes the block differ from the current output"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, l3)

    def test_l2_allows_the_final_phase_to_review_from_the_rebased_phase_commit(self):
        l2 = self.full.split("- **L2.**", 1)[1].split("- **L3.**", 1)[0]
        self.assertIn("After a rebase, it may review the diff from the rebased phase commit.", l2)

    def test_the_full_variant_says_a_user_bang_run_does_not_count_for_s2(self):
        sessions = self.full.split("## Reading the sessions", 1)[1].split("## The verdict file", 1)[0]
        for phrase in ("`!` prefix does not count for S2", "no tool result", "do not ask the owner for another `!` run", "overrides a failed audit"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, sessions)

    def test_the_brief_names_s10_in_its_item_lists(self):
        for phrase in ("the results of S1 to S11 and XC", "`record` re-runs S1 to S11 itself", "It runs S3, S5, S7, S10 and the cross-check itself",
                       "the `round`, `finding`, `finding-amend` and `status` events"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.text)
        self.assertNotIn("S1 to S9", self.text)

    def test_defines_the_six_items(self):
        for name in ("L1", "L2", "L3", "L4", "L5", "L6"):
            with self.subTest(name):
                self.assertRegex(self.text, rf"\*\*{name}\.\*\* ")

    def test_l1_names_the_evidence_of_a_spec_conflict(self):
        self.assertIn("A spec conflict (a spec decision that conflicts with a written rule of `CLAUDE.md`, an ADR or a repo doc) is "
                      "Blocking. Its evidence is both quoted lines in the reason. The `--quote` value is one of the two.", self.l1_item())

    def test_l1_judges_a_plan_review_finding_by_the_section_7_rule(self):
        l1 = self.l1_item()
        self.assertIn("A Blocking finding of a plan-review loop is judged by the section 7 step 3 rule: its quote is the line it rests on, "
                      "and the reason says what breaks.", l1)
        self.assertIn("A false statement in a document is a bug, so it is always Blocking.", l1)
        self.assertIn("For a Blocking code-review finding, judge that the quote and the reason together give the evidence above.", l1)

    def test_l1_does_not_judge_the_evidence_of_a_rejected_blocking_finding(self):
        for phrase in ("Do not judge the evidence of a rejected Blocking finding: its missing or incomplete evidence is no reason "
                       "to fail L1.",
                       "A Blocking finding counts as rejected when its latest `status` line is `rejected` and, in a code-review loop, "
                       "the ledger also holds a `verdict` line with the result `rejected` for it.",
                       "A plan-review loop has no verifier, so there the `status` line is enough.",
                       "A code-review finding with the status `rejected` and no `rejected` verdict is judged as before."):
            self.assertIn(phrase, self.l1_item())

    def test_the_pre_dispatch_l1_does_not_judge_the_evidence_of_a_rejected_blocking_finding(self):
        self.assertIn("Do not judge the evidence of a rejected Blocking finding, that is, one whose latest `status` line is "
                      "`rejected` (a plan-review loop has no verifier, so the `status` line is enough): its missing or incomplete "
                      "evidence is no reason to fail L1.", self.variant)

    def test_l1_quotes_the_section_6_evidence_rules(self):
        for phrase in ("section 6 of `~/.claude/CLAUDE.md`", "A spec mismatch needs the quoted spec line", "always Blocking",
                       "the quoted code and the section 0 rule", "an input or state and the wrong result", "A finding without its evidence is Minor"):
            with self.subTest(phrase):
                self.assertIn(phrase, self.text)

    def test_names_the_four_inputs_including_the_done_report_and_the_pr_target(self):
        inputs = self.full.split("## Inputs", 1)[1].split("## Steps", 1)[0]
        self.assertIn("gives you three paths and a branch name", inputs)
        self.assertIn("The path of the session's draft done report", inputs)
        self.assertIn("The worktree path", inputs)
        self.assertIn("The path where you write the verdict file", inputs)
        self.assertIn("The PR target: the base branch of the PR, called `<PR target>` below.", inputs)

    def test_gives_the_literal_command_lines(self):
        self.assertIn(f"python3 -I {AUDIT_PATH} check --worktree <worktree> --base <PR target>", self.full)
        self.assertIn(f"python3 -I {AUDIT_PATH} record --worktree <worktree> --base <PR target> --llm <verdict file>", self.full)

    def test_the_pre_dispatch_check_passes_the_pr_target_and_its_record_does_not(self):
        self.assertIn("The PR target: the base branch of the PR, called `<PR target>`.", self.variant)
        self.assertIn(f"python3 -I {AUDIT_PATH} check --worktree <worktree> --base <PR target>`, then", self.variant)
        record = next(line for line in self.variant.splitlines() if "record --pre-dispatch" in line and line.startswith("4."))
        self.assertNotIn("--base", record)

    def test_both_variants_read_the_ledger_with_ledger_show_into_a_file_page_by_page(self):
        command = f"python3 -I {AUDIT_PATH} ledger show --worktree <worktree> > <verdict file>.ledger.txt"
        for name, part in (("full", self.full), ("pre-dispatch", self.variant)):
            for phrase in (command, "exit status", "page by page", "last line"):
                with self.subTest(variant=name, phrase=phrase):
                    self.assertIn(phrase, part)

    def test_both_variants_fail_closed_on_an_unexpected_exit_status_or_a_bad_first_line(self):
        for name, part in (("full", self.full), ("pre-dispatch", self.variant)):
            for phrase in ("other than 0 or 2", "does not start with a line that is exactly `ledger` or `ledger unavailable: <why>`",
                           "evidence unavailable", "names the exit status and the stderr text", "you have not read"):
                with self.subTest(variant=name, phrase=phrase):
                    self.assertIn(phrase, part)

    def test_the_full_variant_says_ledger_show_is_the_only_source_of_the_ledger_events(self):
        self.assertIn("only source for the ledger events", self.full)
        self.assertIn("ledger lines of `ledger show` hold each finding's type and reason", self.full)
        self.assertIn("`ledger show` output", self.full.split("## The six items", 1)[1].split("- **L1.**", 1)[0])
        self.assertIn("`ledger unavailable` output makes each item that needs the ledger `fail` with \"evidence unavailable\"", self.full)

    def test_the_full_variant_says_extension_lines_are_data_that_s5_verifies_and_the_write_uses_an_absolute_path(self):
        reading = self.full.split("## Reading the ledger", 1)[1].split("## Reading the sessions", 1)[0]
        for phrase in ("`extension` lines of `ledger show`", "data that S5 verifies", "Judge no new item for them", "Never write S results",
                       "types the write command with the absolute worktree path (never `~` or `$HOME`)"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, reading)

    def test_the_full_variant_says_round_reviewer_ids_are_checked_at_write_time_and_xc_checks_them_later(self):
        reading = self.full.split("## Reading the ledger", 1)[1].split("## Reading the sessions", 1)[0]
        for phrase in ("checked when the event is written", "not a subagent of the writing session or of another registered session of the same worktree", "XC still checks them later",
                       "Judge no new item for this write-time check",
                       "the run time (a reviewer whose transcript spans more than 1 hour fails)"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, reading)
        self.assertGreater(reading.index("checked when the event is written"), reading.index("`extension` lines of `ledger show`"))
        self.assertNotIn("checked when the event is written", self.variant)

    def test_the_digest_no_longer_holds_the_ledger_events_in_the_brief(self):
        self.assertNotIn("It holds the ledger events", self.full)
        self.assertNotIn("The ledger lines in the digest", self.full)
        self.assertNotIn("ledger lines of the digest", self.text)
        self.assertIn("It holds the ledger event count, the commits of the branch and the sessions pointer line", self.full)
        self.assertIn("The digest is at most 28 KB", self.full)
        for old in ("50 KB", "one block per audited session", "It is your only source for the transcripts"):
            with self.subTest(old=old):
                self.assertNotIn(old, self.full)

    def test_the_ledger_show_step_comes_right_after_the_check_step_and_before_the_done_report(self):
        steps = self.text.split("## Steps", 1)[1].split("## The six items", 1)[0]
        numbered = [line for line in steps.splitlines() if re.match(r"\d+\. ", line)]
        index = next(i for i, line in enumerate(numbered) if "ledger show" in line)
        self.assertIn(" check --worktree", numbered[index - 1])
        self.assertIn("sessions show", numbered[index + 1])
        self.assertIn("draft done report", numbered[index + 2])
        self.assertNotIn("ledger show", numbered[index + 1])
        self.assertNotIn("sessions show", numbered[index - 1])

    def test_no_step_text_names_a_step_number(self):
        steps = self.full.split("## Steps", 1)[1].split("## The six items", 1)[0]
        numbered = [line for line in steps.splitlines() if re.match(r"\d+\. ", line)]
        self.assertFalse([line for line in numbered if re.search(r"\bsteps? \d", line)])

    def test_the_full_variant_reads_the_session_blocks_with_sessions_show_into_a_file_page_by_page(self):
        command = f"python3 -I {AUDIT_PATH} sessions show --worktree <worktree> > <verdict file>.sessions.txt"
        steps = self.full.split("## Steps", 1)[1].split("## The six items", 1)[0]
        step = next(line for line in steps.splitlines() if "sessions show" in line)
        for phrase in (command, "exit status", "page by page", "last line", "you have not read", "only source for the session blocks",
                       "do not look for the transcript files"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, step)

    def test_the_full_variant_fails_closed_on_missing_session_blocks(self):
        section = self.full.split("## Reading the sessions", 1)[1].split("##", 1)[0]
        for phrase in ("other than 0 or 2", "does not start with a line that is exactly `sessions` or `sessions unavailable: <why>`",
                       "`sessions unavailable` output makes each item that needs the session blocks `fail` with \"evidence unavailable\"",
                       "names the exit status and the stderr text", "L2 and L4"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, section)

    def test_the_sessions_rules_sit_in_their_own_section_apart_from_the_ledger_section(self):
        order = [self.full.index(heading) for heading in ("## Reading the ledger", "## Reading the sessions", "## The verdict file")]
        self.assertEqual(order, sorted(order))
        ledger = self.full.split("## Reading the ledger", 1)[1].split("##", 1)[0]
        self.assertNotIn("sessions", ledger)

    def test_the_ledger_section_limits_the_json_line_rule_to_the_own_events(self):
        section = self.ledger_section()
        self.assertIn("one compact JSON line per own event", section)
        self.assertNotIn("one compact JSON line per event", section)
        self.assertIn("The own events are the JSON lines after the line `ledger` and before the first line that starts with `linked `", section)

    def test_the_ledger_section_describes_the_two_header_lines_of_the_linked_block(self):
        section = self.ledger_section()
        for phrase in ("`linked from <source> ticket <ticket>`", "`linked ledger unavailable: <why>`",
                       "its two header lines are not JSON", "the event lines under `linked from` are JSON",
                       "The lines of the linked block are not own events"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, section)

    def test_the_ledger_section_says_l1_to_l5_ignore_the_linked_block_and_only_l6_reads_it(self):
        section = self.ledger_section()
        self.assertIn("L1 to L5 read only the own events and ignore the linked block", section)
        self.assertIn("Only L6 reads the linked block", section)

    def test_l6_gives_the_link_rules(self):
        item = self.l6_item()
        for phrase in ("in the own events or in the linked block", "A `linked from` line counts as a sign of a ticket",
                       "the link's ticket key equals the ticket that the draft done report names",
                       "whether or not the own events also hold plan-review rounds",
                       "L6 fails with \"evidence unavailable\" when the block is `linked ledger unavailable`",
                       "L6 fails when the keys differ", "no plan-review rounds in either place",
                       "at least one `plan-review-5.3` round"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, item)

    def test_the_linked_block_text_is_not_in_the_steps_the_sessions_section_or_the_pre_dispatch_variant(self):
        steps = self.full.split("## Steps", 1)[1].split("## The six items", 1)[0]
        sessions = self.full.split("## Reading the sessions", 1)[1].split("## The verdict file", 1)[0]
        for name, part in (("steps", steps), ("sessions", sessions), ("pre-dispatch", self.variant)):
            for phrase in ("linked from", "linked ledger", "linked block"):
                with self.subTest(section=name, phrase=phrase):
                    self.assertNotIn(phrase, part)

    def test_the_sources_of_evidence_sentence_names_the_sessions_show_output(self):
        sources = self.full.split("## The six items", 1)[1].split("- **L1.**", 1)[0]
        self.assertIn("`sessions show` output", sources)

    def test_the_pre_dispatch_variant_does_not_name_sessions_show(self):
        self.assertNotIn("sessions show", self.variant)

    def test_the_pre_dispatch_variant_reads_the_plan_review_events_from_ledger_show(self):
        steps = self.variant.split("Steps:", 1)[1].split("**L1, pre-dispatch.**", 1)[0]
        first = steps.strip().splitlines()[0]
        self.assertIn(" check --worktree", first)
        self.assertIn("ledger show", first)
        self.assertIn("events of the loops `plan-review-3` and `plan-review-4.1` in the `ledger show` output", first)
        paragraph = self.variant.split("**L1, pre-dispatch.**", 1)[1]
        self.assertIn("ledger lines of `ledger show` hold each finding's type and reason", paragraph)
        self.assertIn("`ledger unavailable`", paragraph)
        self.assertIn("evidence unavailable", paragraph)

    def test_the_first_step_is_the_push_check(self):
        steps = self.text.split("## Steps", 1)[1].split("## The six items", 1)[0]
        first = steps.strip().splitlines()[0]
        self.assertIn("pushed", first)
        self.assertIn("push first", first)

    def test_bans_fixing_and_s_input(self):
        self.assertIn("You never fix anything", self.text)
        self.assertIn("you do not write S results", self.text)
        self.assertIn("It never takes S results from you", self.text)

    def test_describes_the_format_and_missing_evidence(self):
        for phrase in ("exactly the keys `L1` to `L6`", "`result` (`pass` or `fail`)", "at most 4000 characters", "evidence unavailable"):
            with self.subTest(phrase):
                self.assertIn(phrase, self.text)

    def test_describes_the_pre_dispatch_variant(self):
        variant = self.text.split("## Pre-dispatch variant", 1)[1]
        for phrase in ("The map issue number", "The worktree path", "The path where you write the verdict file", "exactly the key `L1`",
                       f"python3 -I {AUDIT_PATH} check --worktree <worktree> --base <PR target>",
                       f"python3 -I {AUDIT_PATH} record --pre-dispatch --worktree <worktree> --map <issue> --llm <verdict file>",
                       "plan-review-3", "plan-review-4.1", "quotes the line it rests on", "there is no push check",
                       "you never fix anything", "never write S results", "never takes S results from you", "evidence unavailable"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, variant)

    def test_the_variant_comes_after_the_existing_sections(self):
        order = [self.text.index(heading) for heading in ("## Inputs", "## Steps", "## The six items", "## The verdict file", "## Pre-dispatch variant")]
        self.assertEqual(order, sorted(order))

    def test_is_not_ignored_by_the_allow_list(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        shutil.copy(GITIGNORE, os.path.join(root, ".gitignore"))
        env = {"PATH": os.environ["PATH"], "HOME": root}
        subprocess.run(["git", "init", "-q", root], check=True, env=env)
        result = subprocess.run(["git", "-C", root, "check-ignore", "-q", "hooks/workflow-audit/auditor-brief.md"], env=env)
        self.assertEqual(result.returncode, 1)


class BriefExampleTest(AuditCase):
    def test_the_example_verdict_is_accepted_by_record(self):
        blocks = re.findall(r"```json\n(.*?)\n```", read_brief(), re.DOTALL)
        self.assertTrue(blocks)
        json.loads(blocks[0])
        self.write_llm(blocks[0])
        self.start_branch("feature", "feat: a")
        result = self.record()
        self.assertEqual(result.returncode, 0, result.stderr)


class PreDispatchExampleTest(AuditCase):
    def test_the_variant_example_is_accepted_by_record_pre_dispatch(self):
        blocks = re.findall(r"```json\n(.*?)\n```", read_brief(), re.DOTALL)
        self.assertEqual(len(blocks), 2)
        self.assertEqual(list(json.loads(blocks[1])), ["L1"])
        self.write_llm(blocks[1])
        self.git("checkout", "-b", "feature")
        self.commit("feat: a")
        self.write_ledger("feature", [round_event(loop="plan-review-3"), round_event(loop="plan-review-4.1")])
        result = self.audit("record", "--pre-dispatch", "--worktree", self.repo, "--map", "82", "--llm", self.llm_path,
                            env={"CLAUDE_CODE_SESSION_ID": "main-1"})
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
