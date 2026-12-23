# Text tests of tickets #100, #164, #166, #489, #494, #574 and #577: the rules in CLAUDE.md (sections 6, 7, 8, 10, 11, 13, 14 and 16) and the test-command declaration of this repo.
import contextlib
import importlib.util
import io
import json
import os
import re
import runpy
import shutil
import sys
import tempfile
import unittest
import unittest.mock

from audit_support import HERE, AuditCase

REPO = os.path.dirname(os.path.dirname(HERE))
ROOT_CLAUDE_MD = os.path.join(REPO, "CLAUDE.md")
PROJECT_CLAUDE_MD = os.path.join(REPO, ".claude", "CLAUDE.md")
DOCKER_MD = os.path.join(REPO, "docs", "agents", "docker.md")
DECLARATION_ERRORS = ("expected exactly one '### Test command' section",
                      "the '### Test command' section needs exactly one non-empty fenced block")


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def section(text, number):
    """The text of `## <number>. <title>`, up to the next `## ` heading."""
    match = re.search(r"^## %d\. .*?(?=^## |\Z)" % number, text, re.DOTALL | re.MULTILINE)
    assert match, f"CLAUDE.md has no section {number}"
    return match.group(0)


def declared_commands(text):
    """The fenced blocks of the `### Test command` sections of a CLAUDE.md."""
    blocks = []
    for body in re.findall(r"^### Test command\n(.*?)(?=^#{1,3} |\Z)", text, re.DOTALL | re.MULTILINE):
        blocks.append(re.findall(r"^```[^\n]*\n(.*?)^```", body, re.DOTALL | re.MULTILINE))
    return blocks


class RuleTextCase(unittest.TestCase):
    def assert_in(self, text, *phrases):
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def assert_not_in(self, text, *phrases):
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                self.assertNotIn(phrase, text)


class SectionSixTest(RuleTextCase):
    def setUp(self):
        self.text = section(read(ROOT_CLAUDE_MD), 6)

    def test_the_ledger_is_written_through_audit_ledger_with_seven_event_kinds(self):
        self.assert_in(self.text, "~/.claude/hooks/workflow-audit/audit ledger <event> --worktree <path>", "`audit ledger`",
                       "- `round`:", "- `finding`:", "- `finding-amend`:", "- `verdict`:", "- `status`:", "- `extension`:",
                       "- `phase-commit`:")

    def test_the_status_bullet_names_the_required_loop_and_the_refusal_of_another_loop(self):
        bullet = re.search(r"^- `status`:.*$", self.text, re.MULTILINE).group(0)
        self.assert_in(bullet, "`--finding`, `--status` and `--loop`", "`--loop` is required", "must be the loop of `--finding`",
                       "refuses a status event of another loop (exit 2, nothing written)")

    def test_the_finding_amend_bullet_names_the_repair_the_quote_rule_and_the_unchanged_fields(self):
        bullet = re.search(r"^- `finding-amend`:.*$", self.text, re.MULTILINE).group(0)
        self.assert_in(bullet, "`--id`", "`--reason`", "`--quote`", "`--raised`", "repairs the reason of an existing finding",
                       "the same quote rule as `finding`", "The latest amendment is in force",
                       "type, loop, phase, round, location and status never change")
        self.assertGreater(self.text.index("- `finding-amend`:"), self.text.index("- `finding`:"))
        self.assertLess(self.text.index("- `finding-amend`:"), self.text.index("- `verdict`:"))

    def test_the_round_bullet_says_reviewer_ids_are_subagents_of_the_loop_session_and_a_round_is_written_after_its_reviewers_ran(self):
        bullet = re.search(r"^- `round`:.*$", self.text, re.MULTILINE).group(0)
        self.assert_in(bullet, "reviewer agent ids", "is a subagent of the loop session", "`audit ledger` refuses another id",
                       "(exit 2, nothing written)", "write the `round` event only after its reviewers ran",
                       "another registered session that touches the same worktree", "a successor may record the round of its predecessor's reviewers")

    def test_the_finding_bullet_names_quote_and_raised(self):
        bullet = re.search(r"^- `finding`:.*$", self.text, re.MULTILINE).group(0)
        self.assert_in(bullet, "`--quote`", "`--raised`", "Every Blocking finding, in every loop, needs `--quote`")

    def test_the_finding_bullet_names_the_three_raised_cases_the_quote_source_and_the_verifier(self):
        bullet = re.search(r"^- `finding`:.*$", self.text, re.MULTILINE).group(0)
        self.assert_in(bullet, "The quote must be in the reason and, unless the finding is raised, in what that round's reviewers wrote",
                       "`--raised` marks each Blocking finding that the loop session raises itself, that is, one that no reviewer of the round "
                       "reported as Blocking with that quote: a raise of section 7 step 3 (c), a section 6 spec mismatch, or any other Blocking "
                       "finding that the loop session finds in a code-review loop.",
                       "It needs `--quote`, which is not matched against the reviewers.",
                       "For the first two cases the quote comes from the map or the spec.",
                       "For the third case the quote is the evidence that section 6 names for its type: the quoted code, the quoted statement, "
                       "or the sentence that states the concrete failure.",
                       "A raised finding of a code-review loop still needs its verifier and its `verdict` event, as every Blocking finding of "
                       "that loop does.",
                       "The plan-review loops keep their own rule: they have no verifier.")

    def test_a_false_statement_in_a_document_is_blocking_with_its_evidence(self):
        self.assert_in(self.text, "A false statement in a document is a bug, so it is always Blocking.",
                       "Its evidence is the quoted statement and the fact that contradicts it.")

    def test_the_evidence_of_a_rejected_blocking_finding_is_not_judged_but_its_quote_is_still_needed(self):
        self.assert_in(self.text, "The audit does not judge the evidence of a rejected Blocking finding, that is, one whose latest "
                       "`status` is `rejected` and, in a code-review loop, that also has a `rejected` verdict (a plan-review loop has no "
                       "verifier, so there the status is enough), but its `finding` event still needs `--quote`, because the finding is "
                       "written before its verifier answers.")

    def test_the_quote_is_the_evidence_of_the_finding(self):
        bullet = re.search(r"^- `finding`:.*$", self.text, re.MULTILINE).group(0)
        self.assert_in(bullet, "the quoted spec line for a spec mismatch (for a spec conflict one of its two quoted lines, with both in the reason)", "the quoted code for a section 0 break",
                       "the sentence of the reviewer that states the concrete failure",
                       "the quoted statement for a false statement in a document",
                       "In a plan-review loop it is the line that the finding rests on (section 7)")

    def test_the_finding_amend_bullet_says_every_blocking_finding_needs_a_quote(self):
        bullet = re.search(r"^- `finding-amend`:.*$", self.text, re.MULTILINE).group(0)
        self.assert_in(bullet, "every Blocking finding needs `--quote`")

    def test_the_extension_bullet_follows_the_phase_commit_bullet(self):
        self.assertGreater(self.text.index("- `extension`:"), self.text.index("- `phase-commit`:"))

    def test_one_answer_backs_one_extension_and_the_extension_amend_bullet_follows_the_extension_bullet(self):
        self.assert_in(self.text, "One owner answer backs one `extension` event: ask one question per loop phase.")
        bullet = re.search(r"^- `extension-amend`:.*$", self.text, re.MULTILINE).group(0)
        self.assert_in(bullet, "`--extension`", "`--quote`", "after the capped round and not after the amendment",
                       "The loop, phase and rounds never change")
        self.assertGreater(self.text.index("- `extension-amend`:"), self.text.index("- `extension`:"))
        self.assertLess(self.text.index("- `extension-amend`:"), self.text.index("- `size-approval`:"))

    def test_the_round_retire_bullet_follows_the_round_bullet_and_says_when_xc_skips_the_check(self):
        bullet = re.search(r"^- `round-retire`:.*$", self.text, re.MULTILINE).group(0)
        self.assert_in(bullet, "`--loop`, `--phase`, `--round <n>` and `--by <m>`", "a later round of the same loop phase",
                       "(exit 2, nothing written)", "when m is not after n, or when n is retired already",
                       'XC then skips the "started before the previous round" check of round n only when round m passes that check on its own',
                       "Every other XC check of round n still runs", "the cap of the phase still counts round n")
        self.assertGreater(self.text.index("- `round-retire`:"), self.text.index("- `round`:"))
        self.assertLess(self.text.index("- `round-retire`:"), self.text.index("- `finding`:"))

    def test_the_verdict_retire_bullet_follows_the_round_retire_bullet_and_says_when_xc_skips_the_check(self):
        bullet = re.search(r"^- `verdict-retire`:.*$", self.text, re.MULTILINE).group(0)
        self.assert_in(bullet, "`--finding`, `--verifier <old agent id>` and `--by <new agent id>`", "wrote a later `verdict` for the same finding",
                       "(exit 2, nothing written)", "when the new verifier is the old verifier, or when that verdict is retired already",
                       'XC then skips the "started before the previous round" check of the retired verdict only when the new verifier passes that check on its own',
                       "Every other XC check of the retired verdict still runs", "both verdicts stay on the ledger")
        self.assertGreater(self.text.index("- `verdict-retire`:"), self.text.index("- `round-retire`:"))
        self.assertLess(self.text.index("- `verdict-retire`:"), self.text.index("- `finding`:"))

    def test_the_reviewer_rules_keep_two_reviewers_skip_unwritten_taste_set_no_cap_and_mark_a_failed_reviewer_not_run(self):
        paragraph = re.search(r"^Reviewer rules\..*?(?=^Ledger:)", self.text, re.DOTALL | re.MULTILINE).group(0)
        self.assert_in(paragraph,
                       "The loop session puts these rules in the brief of every code-review reviewer (this section and section 7 step 5.5)",
                       "The Standards axis and the Spec axis are two reviewers in every round, also on a small diff. Do not merge them.",
                       "A reviewer reports no note that no written rule backs (`CLAUDE.md`, including the Blocking types of this section, an ADR in `docs/adr/`, a repo doc, or the spec of the task).",
                       "The Standards axis reports broken written rules only.",
                       "A Blocking finding keeps its evidence rule above.",
                       "A reviewer reports every finding that a written rule backs. No number limits Minor or Blocking findings.",
                       'A reviewer that fails or returns no report, or that ran longer than 1 hour (from its first to its last user or assistant entry of its transcript) '
                       'even when it returned a report, is "not run", never a reviewer with zero findings.',
                       "The loop session starts it again before it writes the `round` event. The `round` event lists only reviewers that reported.",
                       "For each new deny, guard, alarm, log group, check or runbook block, the Standards axis finds its siblings outside the diff "
                       "(the existing blocks of the same kind for the same resource) and compares their verbs, resource forms, guards and tests. "
                       "A difference with no stated reason is a finding.",
                       "A spec decision that conflicts with a written rule of `CLAUDE.md`, an ADR or a repo doc is a finding. "
                       "The Spec axis quotes both lines. It is Blocking with both quotes as evidence.")
        self.assertGreater(self.text.index("Reviewer rules."), self.text.index("- **Fixer**"))
        self.assertLess(self.text.index("Reviewer rules."), self.text.index("Ledger: the loop session"))

    def test_reviewers_and_verifiers_send_one_bash_call_per_response_and_resend_a_refused_call_exactly(self):
        paragraph = re.search(r"^Reviewer rules\..*?(?=^Ledger:)", self.text, re.DOTALL | re.MULTILINE).group(0)
        self.assert_in(paragraph,
                       "- **One Bash call per response.** The loop session also puts this rule in the brief of every reviewer and verifier.",
                       'every rewritten call after the first one in a response is refused with "no verdict"',
                       "So send each Bash call in its own response.",
                       'When a call is refused with "no verdict", resend it exactly as the refusal quotes it, alone in the next response.')

    def test_the_session_that_got_the_approval_writes_the_extension_with_an_absolute_worktree_path(self):
        self.assert_in(self.text, "At a cap, the session that asked the user and got the approval writes the `extension` event "
                       "(for a worker, the coordinator), with `--worktree` as an absolute path (never `~` or `$HOME`) "
                       "and the owner's own words as the quote.")

    def test_the_final_phase_step_has_the_rebase_rule(self):
        step = re.search(r"^3\. \*\*Final phase\.\*\*.*$", self.text, re.MULTILINE).group(0)
        self.assert_in(step, "If the base branch moves after the quality-phase commit, rebase, record the rebased commit with a new "
                       "`phase-commit` event, and run one more final round when its patch-id differs.")

    def test_the_quality_phase_step_orders_simplify_after_the_phase_commit_write_and_has_the_simplify_repair(self):
        step = re.search(r"^2\. \*\*Quality phase \(once\)\.\*\*.*?^3\. ", self.text, re.MULTILINE | re.DOTALL).group(0)
        self.assert_in(step, "Then run /simplify once, in a response after the `phase-commit` write returned "
                       "(audit check S11 needs this call between a `phase-commit` event and the first final round after it)",
                       "To repair a skipped or misordered /simplify: write a new `phase-commit` event for the current HEAD, "
                       "check that the write succeeded, call /simplify, then run a final round (step 3) on the diff since that commit.")

    def test_a_cap_approval_is_asked_in_the_own_terminal_and_a_relayed_quote_is_repaired(self):
        self.assert_in(self.text,
                       "The session that asks the owner and writes the `extension` event asks in its own terminal with AskUserQuestion, "
                       "also when the owner routes other questions through a coordinator. A relayed answer does not count for S5. "
                       "The session may also tell its coordinator.",
                       "If an extension was written with a relayed quote, ask again in the own terminal and write an `extension-amend` "
                       "event with the new answer.")

    def test_the_audit_step_sits_between_the_report_and_the_caps(self):
        steps = re.findall(r"^(\d)\. (?:\*\*([^*]+)\.\*\*)?", self.text, re.MULTILINE)
        self.assertEqual([number for number, _ in steps], list("1234567"))
        self.assertEqual({number: name for number, name in steps if name}, {
            "1": "Correctness phase", "2": "Quality phase (once)", "3": "Final phase", "4": "Report", "5": "Audit"})

    def test_the_audit_step_names_the_brief_the_push_the_pr_and_the_fail_rule(self):
        self.assert_in(self.text, "Before you tell the user that the task is done", "write the draft done report to your scratchpad",
                       "After your last commit, run the declared test command alone, exactly as written, in the root folder of the worktree. "
                       "Nothing goes before it except allowed `cd` or `git` steps joined by `&&`, and nothing goes after it. "
                       "A background run (`run_in_background`) with no redirect counts. Instead of typing the declared command, you may run "
                       "`python3 -I ~/.claude/hooks/workflow-audit/audit run-declared --worktree <path>` in the same alone form, with `<path>` as the literal "
                       "absolute path of the worktree (S2 reads the command text and expands no shell variable such as `$PWD`). Push the branch.",
                       "~/.claude/hooks/workflow-audit/auditor-brief.md",
                       "Give it the worktree path, the path of the draft done report, the path of the verdict file and the PR target "
                       "(the base branch of the PR).",
                       "`audit check`", "`audit record`", "open the PR with `gh pr create`",
                       "On a fail, report each failed item with its evidence and ask the user", "Do not fix the failed items yourself",
                       "`! gh pr create`", "the coordinator audits it")


class LocalOnlyRepoRuleTest(RuleTextCase):
    def test_section_6_step_5_runs_the_review_loop_and_skips_push_audit_and_pr(self):
        self.assert_in(section(read(ROOT_CLAUDE_MD), 6),
                       "A task in a local-only repo (a git repo with no remote) runs steps 1 to 4 with the ledger, "
                       "and is not pushed, audited or opened as a PR; the session reports the `audit ledger report` block to the owner.")

    def test_section_8_ends_a_local_only_task_at_a_commit_the_owner_merges_locally(self):
        self.assert_in(section(read(ROOT_CLAUDE_MD), 8),
                       "Exception: in a local-only repo (a git repo with no remote) the task ends at a commit on a `<type>/<description>` branch, "
                       "with no push, audit or PR, and the owner merges the branch locally.")

    def test_section_10_works_a_local_only_repo_in_place_with_no_worktree_and_no_cleanup(self):
        self.assert_in(section(read(ROOT_CLAUDE_MD), 10),
                       "A local-only repo (a git repo with no remote) is worked in place, on a `<type>/<description>` branch, "
                       "with no Orca worktree and no cleanup command.")


class SectionSevenTest(RuleTextCase):
    def setUp(self):
        self.text = section(read(ROOT_CLAUDE_MD), 7)

    def test_the_steps_are_authorized_in_advance_and_the_next_step_starts_at_once(self):
        self.assert_in(self.text, "**Steps are authorized in advance**: the owner authorizes every step of sections 6, 7 and 8 in advance",
                       "including the outward-facing ones: issues, comments, PRs, pushes, worker dispatch, and the post-merge issue filing and cleanup",
                       "After a step ends, the session starts the next step at once, in the same turn",
                       "The session does not end a turn by asking the owner to continue")

    def test_the_advance_authorization_lists_the_stops(self):
        self.assert_in(self.text, "The session stops only at a stop that this file defines:",
                       "a question for the owner (grilling, an `ask`, an ask condition of the \"Rulings\" rule)", "a cap", "a failed audit",
                       "the stops of section 8 before a merge command (a merge conflict, a failed CI run, and no CI run within about 10 minutes)",
                       "a `!` command that the owner must run (for example a merge that auto mode blocks)",
                       "confirmation before a destructive action, "
                       "and every other place where this file says to stop or to ask the owner (for example sections 10, 11, 14 and 16)")

    def test_the_advance_authorization_lets_the_cleanup_command_run_without_asking(self):
        self.assert_in(self.text, "The post-merge cleanup command (`~/.claude/hooks/worktree-cleanup/cleanup`) is not a destructive action for this rule: "
                       "it is the authorized cleanup path of sections 8 and 13, so the session runs it without asking")

    def test_a_next_action_line_names_an_owner_action_only_at_a_stop(self):
        self.assert_in(self.text, "A \"next action\" line for the owner (for example from an output style) names an owner action only when one of those stops applies; "
                       "otherwise the session does the next step itself")

    def test_the_advance_authorization_excludes_merges_and_denied_actions(self):
        self.assert_in(self.text, "This authorization does not cover a merge, a destructive action, a force push, or any action that a hook or the permission mode denies")

    def test_grilling_asks_in_ranked_batches_with_a_recommended_answer(self):
        self.assert_in(self.text, "**Grilling in batches** (steps 1, 2 and 5.1):",
                       "grilling sends one batch per round, in one `AskUserQuestion` call",
                       "A batch holds at most 4 questions, ranked with the most important first",
                       "Each question puts its recommended answer first, with \"(Recommended)\" in its label",
                       "A question that depends on an earlier answer, or a real uncertainty beyond the first 4, goes in the next round: it is asked later, not dropped",
                       "Skip a question that the code, the docs or the request answers, and decide mechanical choices without asking",
                       "A worker sends the same batch in one Orca `ask` to the coordinator; the coordinator asks the owner with one `AskUserQuestion` call and sends all answers back in one `reply`")

    def test_the_one_at_a_time_grilling_sentence_is_cancelled_by_name(self):
        self.assert_in(self.text,
                       "This rule cancels the grilling skill sentence \"Ask the questions one at a time, waiting for feedback on each question before continuing.\"",
                       "It covers only grilling: caps, failed audits, size approvals and extensions keep their own rules")

    def test_rulings_rule_states_its_scope_the_ruling_form_and_the_worker_done_list(self):
        self.assert_in(self.text, "**Rulings** (steps 5.1 to 5.5, and the main session when it runs a ticket of step 4 itself; other sessions keep the rules of sections 1 and 6):",
                       "the worker decides each choice that the spec, the map, the ticket or the repo already settles. It does not ask or grill for that choice",
                       "`Ruling: <what>, <why>, <cost if wrong>`", "it lists every ruling in its `worker_done` report (a main session: in its done report and the PR body)",
                       "The coordinator passes the list to the owner with the PR report")

    def test_rulings_rule_lists_the_six_ask_conditions(self):
        self.assert_in(self.text, "The worker sends an `ask` only when one of these holds:",
                       "- (1) The action is irreversible.", "- (2) The action is security-sensitive.",
                       "- (3) The action has an effect outside the worktree.", "- (4) The spec is so broken that every path is a guess.",
                       "- (5) The choice would add a temporary fix or workaround, add hidden coupling or weaken security (section 0), so it is an ask, not a ruling.",
                       "- (6) The spec has several defensible readings that change what gets built (section 1: \"present them - don't pick silently\").",
                       "Review caps and failed audits still stop the worker, as section 6 steps 5 and 6 say")

    def test_rulings_rule_narrows_sections_1_and_6_and_step_5_1(self):
        self.assert_in(self.text, "This rule narrows section 1 (\"If uncertain, ask.\"), section 6 item 7 and the step 5.1 grilling for these workers",
                       "5.1. run /mattpocock-skills:wayfinder to get an overview of the map, grilling the user again if needed (only on an ask condition of the section 7 \"Rulings\" rule).")
        self.assert_in(section(read(ROOT_CLAUDE_MD), 1), "If uncertain, ask. (Narrowed for the workers of section 7 \"Rulings\".)")
        self.assert_in(section(read(ROOT_CLAUDE_MD), 1),
                       "If something is unclear, stop. Name what's confusing. Ask. (Narrowed for the workers of section 7 \"Rulings\".)")
        self.assert_in(section(read(ROOT_CLAUDE_MD), 6), "7. If you're unsure of anything, ask the user. (Narrowed for the workers of section 7 \"Rulings\".)")

    def test_the_full_ticket_steps_cover_only_the_tickets_of_step_4(self):
        self.assert_in(self.text,
                       "every ticket of step 4 (the tickets that `/mattpocock-skills:to-tickets` made from a map) runs steps 5.1 to 5.5, even a small one, "
                       "except that steps 5.2 and 5.3 run only when the ticket changes or adds a decision that the general spec does not hold (step 5.1). "
                       "A single ticket filed to track a small task is not a ticket of step 4: it follows the small-task path.")

    def test_tickets_carry_the_detail_and_steps_5_2_and_5_3_are_conditional(self):
        self.assert_in(self.text,
                       "Each ticket carries its acceptance criteria, each one testable, and links to the general spec sections that it implements.",
                       "A ticket without testable acceptance criteria or without its spec links is a Blocking finding of `plan-review-4.1`.",
                       "The worker executes each of these steps, except that steps 5.2 and 5.3 run only on the condition of step 5.1:",
                       "Then decide whether the ticket changes or adds a decision that the general spec does not hold. "
                       "If not, skip steps 5.2 and 5.3, write the ruling `Ruling: skip steps 5.2 and 5.3, <why>, <cost if wrong>` "
                       "and list it in the `worker_done` report. If yes, run steps 5.2 and 5.3.",
                       "The ticket spec holds only the new or changed decisions and links to the general spec for the rest.",
                       "When steps 5.2 and 5.3 were skipped, implement the ticket from its acceptance criteria and the linked general spec sections.",
                       "5.4. After the plan-review loop ends, or after step 5.1 when steps 5.2 and 5.3 were skipped, run /mattpocock-skills:implement to implement the spec.",
                       "Do not go off-topic of the ticket spec, or of the ticket and its linked general spec sections when steps 5.2 and 5.3 were skipped;")
        self.assertLess(self.text.index("4. /mattpocock-skills:to-tickets"), self.text.index("4.1. Review the tickets"))

    def test_the_worker_pushes_and_reports_the_branch_and_the_worktree(self):
        self.assert_in(self.text, "5.6. Push the branch.", "the branch name, the worktree path and the list of rulings in the `worker_done` report",
                       "When steps 5.2 and 5.3 were skipped, also put the ticket's links to the general spec sections there, as one line `Spec sections: <link 1>, <link 2>`.",
                       "Do not open the PR")
        self.assertLess(self.text.index("`Spec sections: <link 1>, <link 2>`"), self.text.index("Do not open the PR"))

    def test_the_coordinator_audits_on_worker_done_and_opens_the_pr_after_a_pass(self):
        self.assert_in(self.text, "When a `worker_done` arrives, the coordinator audits the ticket as in section 6 step 5",
                       "This replaces the manual evidence check", "After a pass, the coordinator opens the PR with `gh pr create`")

    def test_the_coordinator_copies_the_skip_ruling_and_the_spec_sections_line_into_the_draft_done_report(self):
        self.assert_in(self.text, "For a ticket that skipped steps 5.2 and 5.3, the draft done report copies the skip ruling "
                       "and the `Spec sections:` line of the `worker_done` report, each as its own line.")

    def test_the_main_session_runs_the_pre_dispatch_audit_before_the_first_dispatch(self):
        self.assert_in(self.text, "Before the first dispatch, the main section 7 session runs the pre-dispatch audit",
                       "`audit record --pre-dispatch --worktree <path> --map <issue> --llm <file>`",
                       "It gives it the PR target (the base branch of the PR) with the worktree path and the map issue.",
                       "This replaces the manual step 4.1 evidence check", "A hook blocks `orchestration worker-start` until this audit passes",
                       "a plain `worker-start --retry-of` for a worker handover is exempt",
                       "a plain `worker-start --worktree path:<absolute path>` into a worktree on a `research/*` branch (section 8)",
                       "A context-handoff successor of the main session runs the audit again before its next dispatch")

    def test_dependent_tickets_run_in_a_new_worker_per_ticket_one_ticket_at_a_time(self):
        self.assert_in(self.text,
                       "A ticket of a chain follows the chain rules below this list.",
                       "A ticket is dependent when it has a blocking edge to or from another ticket of step 4.",
                       "A chain is a set of tickets that blocking edges connect, directly or through other tickets.",
                       "Step 5 dispatches one worker per independent ticket, as above, and one worker per ticket of a chain, started one after the other.",
                       "A chain runs its tickets in blocking order, an order that puts each ticket after the tickets that block it.",
                       "A chain runs one ticket at a time, because `worker_done` settles the Dispatch of a worker, so one worker cannot report a second ticket.",
                       "For the first ticket, and after the owner merges the PR of each ticket, the coordinator creates the child worktree of the next ticket "
                       "as section 10 says, based on the new tip of the development branch (section 10), and starts a new worker in it with "
                       "`worker-start --worktree path:<that path>`.",
                       "The spec of that worker is the chain brief: the current ticket, the tickets that the chain already merged (with their PR links), "
                       "and the tickets still to come.",
                       "Each chain worker runs steps 5.1 to 5.6 for its one ticket, with absolute paths, and ends with `worker_done`.",
                       "A failed audit or a merge conflict of one ticket stops the chain.",
                       "does not start the worker of the next ticket until the owner decides.")
        self.assert_in(section(read(ROOT_CLAUDE_MD), 10),
                       "- Every ticket gets its own child worktree, also in a chain (section 7 step 5): its parent (lineage) is the coordinator's worktree, "
                       "and its git base is the development branch (`develop` when the repo has one, else the default branch), "
                       "not the coordinator's branch. When the development branch is not the repo default base, "
                       "pass `--base-branch <development branch>` to `orca worktree create`.")
        self.assert_not_in(section(read(ROOT_CLAUDE_MD), 10), "Every Orca ticket worker gets its own child worktree",
                           "its git base is the repository's default branch")
        self.assert_not_in(self.text, "based on the new `main`")

    def test_both_small_dispatch_forms_use_the_development_branch_as_git_base(self):
        self.assert_in(self.text,
                       "`orca agent launch --agent claude --model sonnet --worktree path:<absolute path> --prompt <text>`. "
                       "The git base of the worktree is the development branch, as section 10 says: "
                       "add `--base-branch <development branch>` to the create command when the development branch is not the repo default base.",
                       "after the record step for `<n>`, with the same git base rule (the development branch, "
                       "and `--base-branch <development branch>` when it is not the repo default base, as section 10 says).")

    def test_section_seven_names_the_linear_form_of_the_small_task_dispatch_path(self):
        self.assert_in(section(read(ROOT_CLAUDE_MD), 7),
                       "`--issue` takes the Linear key (for example `ENG-42`) and the step reads the ticket with `orca linear issue <key> --comments --json`",
                       "Any read failure refuses.",
                       "The create needs `--issue <n>`, or `--linear-issue <key>` (a Linear key or a Linear URL of that key), and a record for `<n>` or for the key.")

    def test_a_chain_has_no_next_ticket_ask_and_no_session_that_outlives_worker_done(self):
        self.assert_not_in(self.text,
                           "one chain worker per chain",
                           "next-ticket `ask`",
                           "keeps one session",
                           "waits for the `reply` in the foreground",
                           "sends its path in the `reply`",
                           "until the chain worker ends")
        self.assert_not_in(section(read(ROOT_CLAUDE_MD), 8), "until the chain worker ends", "stay until the chain")

    def test_the_coordinator_cleans_a_merged_chain_worktree_like_any_other_ticket(self):
        self.assert_in(self.text,
                       "After the merge and the post-merge filing of the deferred Minor findings (section 8), the coordinator runs the cleanup command "
                       "of section 8 for the worktree of that ticket, as for any other ticket.")

    def test_the_step_3_and_step_4_1_loops_share_one_worktree_until_the_pre_dispatch_audit_passes(self):
        rule = "The step 3 and step 4.1 plan-review loops run in one worktree"
        self.assert_in(self.text, rule, "The cleanup of that worktree waits until the pre-dispatch audit passes.")
        self.assertLess(self.text.index("4.1. Review the tickets"), self.text.index(rule))
        self.assertLess(self.text.index(rule), self.text.index("5. For each one of the created tickets"))
        self.assert_in(section(read(ROOT_CLAUDE_MD), 8), "the worktree that holds the step 3 and step 4.1 plan-review ledger stays until the pre-dispatch audit passes (section 7)")

    def test_the_plan_review_loops_use_their_loop_names_in_the_ledger(self):
        self.assert_in(self.text, "`plan-review-3`, `plan-review-4.1` or `plan-review-5.3`")

    def test_the_plan_review_loop_names_quote_and_raised(self):
        self.assert_in(self.text, "`--quote` (required for every Blocking finding)", "`--raised`")

    def test_the_plan_review_loop_names_finding_amend_as_the_repair_of_a_missing_quote(self):
        self.assert_in(self.text, "repairs a finding whose reason lacks its quote with `finding-amend`")

    def test_the_spec_cap_rule_turns_the_cap_round_findings_into_edge_case_rows(self):
        rule = self.text[self.text.index("Spec cap rule"):self.text.index("This loop differs from section 6")]
        self.assert_in(rule, "the spec loops `plan-review-3` and `plan-review-5.3`, in phase (a) and in phase (c)",
                       "the ticket loop `plan-review-4.1` is not covered",
                       "at the cap round of such a phase", "one row of an \"Edge cases\" table in the spec",
                       "an input or state, the expected result and the finding id", "marks each one fixed in the ledger",
                       "runs no further round of that phase and asks no owner question",
                       "After the cap of (a), the loop goes on to (b) and (c). After the cap of (c), the loop ends.")

    def test_a_finding_that_is_not_a_testable_row_still_asks_the_owner(self):
        self.assert_in(self.text, "A confirmed Blocking finding that cannot be stated as a testable row",
                       "a contradiction with a decision on the map, or a requirement that no test can check",
                       "the session stops and asks the user, as in (d)",
                       "The owner can still approve extra rounds with an `extension` event")

    def test_the_implementation_adds_one_test_per_row_and_a_missing_test_is_a_spec_mismatch(self):
        self.assert_in(self.text, "adds one test per row of the table",
                       "a missing test for a row is a spec mismatch, so it is Blocking")

    def test_steps_a_c_and_d_point_to_the_spec_cap_rule(self):
        self.assertEqual(self.text.count("apply the spec cap rule below"), 2)
        self.assert_in(self.text, "and the rows that the spec cap rule added to the Edge cases table",
                       "except where the spec cap rule ends the phase")
        self.assertLess(self.text.index("(d) When the loop ends"), self.text.index("Spec cap rule (the spec loops"))

    def test_the_manual_evidence_checks_are_gone(self):
        self.assert_not_in(self.text, "checks evidence for each step", "checks the following evidence for the step 4.1 review",
                           "A worker's claim without evidence counts as not done")

    def test_the_worker_channel_to_the_user_is_unchanged(self):
        self.assert_in(self.text, "A worker has no direct channel to the user.")

    def test_a_worker_never_ends_its_turn_while_an_ask_a_test_run_or_a_ci_watch_is_open(self):
        self.assert_in(self.text, "A worker never ends its turn while an `ask`, a background test run or a CI watch is open.",
                       "It waits on them in the foreground (a blocking wait with no short timeout)",
                       "or it keeps working on parts that they do not touch")

    def test_a_worker_sends_one_bash_call_per_response_and_resends_a_refused_call_exactly(self):
        self.assert_in(self.text,
                       'A worker follows the reviewer rule "One Bash call per response" (section 6): it sends each Bash call in its own response, '
                       'and it resends a call that auto mode refuses with "no verdict" exactly, alone in the next response.')

    def test_the_coordinator_confirms_a_new_turn_after_every_reply_and_wakes_the_worker_if_not(self):
        self.assert_in(self.text, "After every `reply` to a worker, the coordinator reads the worker's terminal and confirms that a new turn started.",
                       "If not, it sends the answer or a wake prompt to the terminal", "and checks again")


class SectionNineTest(RuleTextCase):
    def test_each_agent_call_names_sonnet_and_the_hook_denies_the_rest(self):
        self.assert_in(section(read(ROOT_CLAUDE_MD), 9),
                       'Each `Agent` call names `model: "sonnet"`. `subagent_type: "fork"` is not allowed, because a fork ignores `model`.',
                       "The hook `~/.claude/hooks/subagent-model/check_subagent_model.py` denies every `Agent` call "
                       "that does not follow these two rules.")


class SectionsEightAndElevenTest(RuleTextCase):
    def test_every_task_in_a_git_repo_ends_with_a_pr(self):
        self.assert_in(section(read(ROOT_CLAUDE_MD), 8), "Every task in a git repo ends with a PR, opened with `gh pr create` after a passing audit",
                       "A hook blocks `gh pr create` until a passing audit record exists for the pushed commit",
                       "Only the user may override a failed audit, by running `! gh pr create` themselves")

    def test_section_eleven_names_the_open_ask_rule_for_workers(self):
        self.assert_in(section(read(ROOT_CLAUDE_MD), 11),
                       "- A worker never ends its turn while an `ask`, a background test run or a CI watch is open (section 7).")

    def test_the_pr_rule_is_the_first_line_of_section_eight(self):
        lines = section(read(ROOT_CLAUDE_MD), 8).splitlines()
        first = next(line for line in lines[1:] if line.strip())
        self.assertTrue(first.startswith("Every task in a git repo ends with a PR"), first)

    def test_the_auditor_subagent_is_an_allowed_agent_use(self):
        self.assert_in(section(read(ROOT_CLAUDE_MD), 11), "- The auditor subagent: section 6 step 5 and section 7.")


class FreshCiRuleTest(RuleTextCase):
    """Ticket #494: the section 8 fresh-CI rule, in the order that the session meets its steps."""

    def setUp(self):
        text = section(read(ROOT_CLAUDE_MD), 8)
        start = text.index("Before you give the owner the merge command")
        self.rule = text[start:text.index("After merging, run", start)]
        pairs = [(int(match.group(1)), line) for line in self.rule.splitlines() if (match := re.match(r"(\d+)\. ", line))]
        numbers = [number for number, _ in pairs]
        self.assertEqual(len(numbers), len(set(numbers)), f"the fresh-CI rule repeats a step number: {numbers}")
        self.steps = dict(pairs)

    def step(self, number):
        self.assertIn(number, self.steps, f"the fresh-CI rule has no step {number}")
        return self.steps[number]

    def test_the_rule_still_skips_a_pr_without_ci_checks(self):
        self.assert_in(self.rule, "Skip this check when the PR has no CI checks.")

    def test_the_check_is_an_ancestry_check_not_a_time_comparison(self):
        self.assert_in(self.step(3), "if the base tip is an ancestor of that head "
                                     "(`git merge-base --is-ancestor <base tip> <tested head>`), go to step 6.")
        self.assert_not_in(self.rule, "Compare the time")

    def test_the_git_merge_uses_the_fetched_base(self):
        self.assert_in(self.rule, "`git merge` of the fetched base and a push")

    def test_the_pr_head_is_fetched_with_the_base_before_the_check(self):
        self.assert_in(self.rule, "1. Fetch the base branch and the PR head: `git fetch origin <base> pull/<n>/head`.")

    def test_the_fetch_makes_the_tested_head_available_locally(self):
        self.assert_in(self.step(1), "The fetch brings the PR head into the local clone, so a tested head that was on the PR branch is there for step 3.")

    def test_a_tested_head_missing_from_the_local_clone_counts_as_stale(self):
        self.assert_in(self.step(3), "First check that the tested head is in the local clone: `git cat-file -e <tested head>^{commit}`. "
                                     "If it is missing (for example after a force push), the CI result is stale: go to step 4.")

    def test_the_missing_head_check_comes_before_the_merge_base_command(self):
        step_3 = self.step(3)
        self.assertLess(step_3.index("git cat-file -e"), step_3.index("git merge-base"))
        self.assertLess(step_3.index("the CI result is stale: go to step 4"), step_3.index("git merge-base"))

    def test_a_base_tip_that_is_not_an_ancestor_goes_to_step_4_unless_the_base_delta_has_no_file_change(self):
        self.assert_in(self.step(3), "If it is not, check whether the base side brings a file change: ",
                       "when `git merge-base --all <tested head> <base tip>` prints exactly one line and ",
                       "`git diff --quiet <tested head>...<base tip>` exits 0, go to step 6",
                       "git-flow release",
                       "Otherwise, go to step 4.")

    def test_the_no_file_change_check_comes_after_the_stale_head_check_and_the_ancestry_check(self):
        step_3 = self.step(3)
        self.assertLess(step_3.index("the CI result is stale: go to step 4"), step_3.index("git diff --quiet"))
        self.assertLess(step_3.index("git merge-base --is-ancestor"), step_3.index("git diff --quiet"))

    def test_step_4_opens_with_the_two_cases_that_lead_to_it(self):
        self.assert_in(self.step(4), "4. If the base tip is not an ancestor of the tested head, or the tested head is stale, merge the base into the PR branch:")
        self.assert_not_in(self.step(4), "Otherwise")

    def test_the_worktree_of_the_pr_branch_is_found_and_fast_forwarded_after_the_rest_update(self):
        self.assert_in(self.step(4), "After the REST call, find the worktree of the PR branch with `git worktree list` (match the branch name). "
                                     "In that worktree, run `git pull --ff-only origin <PR branch>`, so that it holds the new PR head.")

    def test_the_pull_names_the_remote_branch_and_needs_no_upstream(self):
        self.assert_in(self.step(4), "This needs no upstream on the branch.")

    def test_a_pr_with_no_run_goes_to_the_wait_step(self):
        self.assert_in(self.rule, "2. If no run exists for the PR, go to step 6.")

    def test_a_merge_conflict_means_report_and_ask(self):
        self.assert_in(self.rule, "5. On a merge conflict, give no merge command: report the conflicting files to the owner and ask how to go on. "
                                  "Do not resolve them on your own.")

    def test_a_running_or_missing_run_means_a_blocking_watch_then_tell_the_owner(self):
        self.assert_in(self.rule, "with a blocking `gh pr checks --watch`, not a poll loop. "
                                  "If no run appears for the head within about 10 minutes, tell the owner and stop.")

    def test_a_red_run_means_report_with_the_link_and_ask(self):
        self.assert_in(self.rule, "7. If the run fails, give no merge command: report the failing check with its link to the owner and ask how to go on. "
                                  "Do not fix it on your own.")

    def test_the_updated_head_is_audited_again_only_in_the_named_cases(self):
        self.assert_in(self.step(8), "8. If you merged the base in step 4, run the section 6 step 5 audit again on the new head only when one of these holds: ",
                       "the merge had a conflict, or was a local `git merge` instead of the update-branch call; ",
                       "or the declared CI check is not green on the new head.")
        self.assert_in(self.step(9), "9. Give the merge command only after the run is green and, when step 8 requires a new audit, the audit passed.")

    def test_a_merge_commit_check_uses_the_first_and_second_parent(self):
        self.assert_in(self.step(8), "the new head is not a merge commit whose first parent is the audited head and whose second parent is the fetched base tip ",
                       "(so the branch holds another commit after the last passing audit)")

    def test_a_repo_with_no_ci_check_line_still_gets_the_audit(self):
        self.assert_in(self.step(8), "the repo declares no `CI check:` line in its `### Test command` section; ")

    def test_a_clean_update_branch_merge_with_a_green_declared_check_needs_no_new_audit(self):
        self.assert_in(self.step(8), "Otherwise the green declared CI check on the new head (step 6) is enough, ",
                       "and the audit record and the done report stay the ones of the audited head, so the done report and the PR body need not name the update-branch merge.")

    def test_the_steps_come_in_the_order_the_session_meets_them(self):
        marks = {1: "1. Fetch", 2: "2. If no run exists", 3: "3. Find the head", 4: "4. If the base tip is not an ancestor",
                 5: "5. On a merge conflict", 6: "6. Wait for the CI run", 7: "7. If the run fails", 8: "8. If you merged",
                 9: "9. Give the merge command"}
        self.assertEqual(sorted(self.steps), list(marks))
        for number, mark in marks.items():
            self.assertTrue(self.step(number).startswith(mark), self.step(number))
        positions = [self.rule.index(mark) for mark in marks.values()]
        self.assertEqual(positions, sorted(positions))

    def test_the_merge_options_and_the_conflict_rule_sit_on_separate_lines(self):
        self.assertIn("update-branch", self.step(4))
        self.assertNotIn("conflict", self.step(4))
        self.assertNotIn("update-branch", self.step(5))

    def test_rebase_stays_banned_without_restating_the_general_force_push_ban(self):
        self.assert_in(self.rule, "Never rebase a PR branch for this: a rebase rewrites audited commits and needs a force-push.")
        self.assert_not_in(self.rule, "Never rebase and force-push")


class DeferredMinorsFilingRuleTest(RuleTextCase):
    """Ticket #657: the post-merge step that files the deferred Minor findings."""

    def setUp(self):
        self.root = read(ROOT_CLAUDE_MD)
        self.section8 = section(self.root, 8)
        start = self.section8.index("After the merge and before the cleanup, file")
        self.rule = self.section8[start:self.section8.index("After merging, run", start)]

    def test_section_six_step_four_points_to_the_post_merge_step(self):
        section_6 = section(self.root, 6)
        self.assert_in(section_6, "Leave them unfixed in this task, because fixing them would reopen the review. "
                       "After the merge, the filer that section 8 names files them as an issue.\n5.")
        self.assert_not_in(section_6, "the main session for its own task, the coordinator for a worker's PR")

    def test_the_audit_step_puts_the_ledger_report_in_the_done_report_word_for_word(self):
        self.assert_in(section(self.root, 6), "After your last ledger event, run "
                       "`python3 -I ~/.claude/hooks/workflow-audit/audit ledger report --worktree <path>` "
                       "and put its output in the draft done report word for word.",
                       "the id, type, location and status of each finding (fixed, deferred, superseded, rejected)",
                       "so the draft done report lists the deferred Minor findings through it",
                       "Add the summary and the rulings by hand; do not write the block from memory.",
                       "A ledger event written after the block makes L3 fail, so run the command again.")

    def test_the_pr_body_lists_the_deferred_minor_findings_and_the_rulings(self):
        self.assert_in(section(self.root, 8), "The PR body lists the deferred Minor findings "
                       "(the Minor lines with the status `deferred` in the `audit ledger report` block of the draft done report) "
                       "and the rulings of section 7.")

    def test_the_step_names_who_files_for_a_main_session_task_and_for_a_worker_pr(self):
        self.assert_in(self.rule, "the session that ran the section 6 review loop files it",
                       "the coordinator files it, from the `worker_done` report")

    def test_the_issue_holds_the_pr_link_numbered_items_the_triage_line_and_the_labels(self):
        self.assert_in(self.rule, "one issue", "links the PR", "lists each finding as a numbered item",
                       "\"Each item needs a triage decision: fix, or accept with a reason.\"",
                       "`needs-triage` plus `bug` or `enhancement`")

    def test_no_issue_without_findings_or_for_a_pr_closed_unmerged(self):
        self.assert_in(self.rule, "File no issue when the PR has no deferred Minor findings, or when it is closed unmerged.")

    def test_the_tracker_fallback_privacy_and_no_approval_rules(self):
        self.assert_in(self.rule, "`docs/agents/issue-tracker.md`", "With no configured tracker, list the findings in your report.",
                       "generic content only, as section 16 says", "There is no approval step",
                       "list the issue link in your report to the owner")

    def test_the_issue_is_filed_with_gh_issue_create_and_a_body_file(self):
        self.assert_in(self.rule, "`gh issue create --title <title> --label <label> --body-file <file>`")

    def test_the_step_sits_before_the_cleanup_sentence(self):
        self.assertLess(self.section8.index("After the merge and before the cleanup, file"),
                        self.section8.index("After merging, run `~/.claude/hooks/worktree-cleanup/cleanup"))


class ContextStopRuleTest(RuleTextCase):
    """Ticket #489: section 11 bans context as a reason to stop. One test per required line."""

    def setUp(self):
        self.text = section(read(ROOT_CLAUDE_MD), 11)

    def test_the_narrow_ban(self):
        self.assert_in(self.text, "Context size is never a reason to stop, to end a session, or to suggest a fresh session.")

    def test_only_the_context_handoff_hook_ends_a_session_for_context(self):
        self.assert_in(self.text, "Only the context-handoff hook ends a session for context. "
                                  "Main sessions (plain and coordinator) and Orca workers keep working until it blocks them.")

    def test_one_session_may_resolve_several_wayfinder_tickets_in_a_row(self):
        self.assert_in(self.text, "One session may resolve several `/mattpocock-skills:wayfinder` tickets in a row.")

    def test_charting_a_map_does_not_end_the_session(self):
        self.assert_in(self.text, "Charting a map does not end the session. The same session may go on to work the frontier.")

    def test_the_wayfinder_one_ticket_sentence_is_cancelled_with_its_research_exception(self):
        self.assert_in(self.text, "the `/mattpocock-skills:wayfinder` sentence \"never resolve more than one ticket per session\" "
                                  "(the whole sentence, with its research-ticket exception)")

    def test_the_wayfinder_charting_stop_is_cancelled(self):
        self.assert_in(self.text, "the `/mattpocock-skills:wayfinder` charting step "
                                  "\"Stop — charting is one session's work; it hand-resolves nothing\"")

    def test_the_ask_matt_fresh_thread_advice_is_cancelled(self):
        self.assert_in(self.text, "the `/mattpocock-skills:ask-matt` advice to `/handoff` and continue in a fresh thread")

    def test_a_general_clause_cancels_any_other_skill_text(self):
        self.assert_in(self.text, "any other skill text that says to stop, end a session or start a fresh session for context reasons")

    def test_to_tickets_sizing_stays_as_sizing(self):
        self.assert_in(self.text, "`/mattpocock-skills:to-tickets` sizes each slice for one fresh context window. "
                                  "That is ticket sizing, not a reason to stop.")

    def test_every_stop_that_is_not_about_context_keeps_working(self):
        self.assert_in(self.text, "Every stop that is not about context keeps working: caps, questions for the owner, a failed audit, "
                                  "confirmation before a destructive action, and any stop defined for a reason other than context.")

    def test_every_subagent_prompt_says_not_to_stop_for_context_and_to_finish_the_task(self):
        self.assert_in(self.text, "Say in the prompt of every subagent that it must not stop or suggest a fresh session for context, "
                                  "and that it must finish the task.")

    def test_the_subagent_prompt_line_sits_in_the_bullet_after_the_read_only_line(self):
        lines = self.text.splitlines()
        read_only = next(i for i, line in enumerate(lines) if "Say \"read-only\" in the prompt" in line)
        self.assertIn("must not stop or suggest a fresh session for context", lines[read_only + 1])

    def test_every_subagent_prompt_says_to_send_one_bash_call_per_response(self):
        self.assert_in(self.text, 'Also say that it must send each Bash call in its own response (the reviewer rule "One Bash call per response" of section 6), '
                                  "so this covers the auditor and every other subagent that you spawn.")

    def test_briefs_stay_sized_for_one_subagent(self):
        self.assert_in(self.text, "Size each brief for one subagent: one review axis, one finding to verify, or one audit.")

    def test_headless_sessions_are_covered_with_auto_compact_as_the_backstop(self):
        self.assert_in(self.text, "Headless sessions are covered too. The hook skips them; auto-compact is their backstop.")


class ResearchBranchRuleTest(RuleTextCase):
    """Ticket #574: the research-branch rule in section 8 and its cancellation of the wayfinder wording in section 11."""

    def setUp(self):
        self.section8 = section(read(ROOT_CLAUDE_MD), 8)
        start = self.section8.index("A research branch is named")
        self.rule = self.section8[start:self.section8.index("\n\n", start)]

    def test_the_rule_names_the_branch_the_file_the_base_and_the_session_that_commits(self):
        self.assert_in(self.rule, "`research/<description>`", "`docs/research/<description>.md`",
                       "The base is `develop` when the repo has one, else `main`.",
                       "the session that started the research (the wayfinder session or a coordinator)")

    def test_the_rule_uses_the_code_path_review_audit_pr_squash_and_cleanup(self):
        self.assert_in(self.rule, "section 6 review loop", "the audit and the PR (section 6 step 5)",
                       "The owner squash-merges the PR.", "After the merge, the cleanup rule below applies.")

    def test_the_rule_covers_only_research_branches(self):
        self.assert_in(self.rule, "This rule covers only `research/*` branches.")

    def test_the_rule_sits_after_the_merge_bullets_and_before_the_fresh_ci_rule_and_the_cleanup_rule(self):
        text = self.section8
        self.assertGreater(text.index("A research branch is named"), text.index("- if not, create a merge commit"))
        self.assertLess(text.index("A research branch is named"), text.index("Before you give the owner the merge command"))
        self.assertLess(text.index("A research branch is named"), text.index("After merging, run `~/.claude/hooks/worktree-cleanup/cleanup"))

    def test_section_eleven_cancels_the_wayfinder_throwaway_wording_in_the_cancelled_list(self):
        text = section(read(ROOT_CLAUDE_MD), 11)
        entry = "the `/mattpocock-skills:wayfinder` wording \"throwaway `research/<name>` branch\""
        self.assert_in(text, entry, "replaced by the research-branch rule of section 8")
        self.assertGreater(text.index(entry), text.index("These plugin rules are cancelled"))
        self.assertLess(text.index(entry), text.index("any other skill text that says to stop"))


class WorktreeCleanupRuleTest(RuleTextCase):
    """Ticket #166: sections 8, 10 and 13 name the cleanup command as the only cleanup path."""

    COMMAND = "~/.claude/hooks/worktree-cleanup/cleanup"
    FINISH_FIRST = "finish the report and the memory update first"

    def test_sections_eight_ten_and_thirteen_name_the_command(self):
        for number in (8, 10, 13):
            with self.subTest(section=number):
                self.assertIn(self.COMMAND, section(read(ROOT_CLAUDE_MD), number))

    def test_section_eight_makes_the_command_the_only_path_and_states_the_refusal_rule(self):
        text = section(read(ROOT_CLAUDE_MD), 8)
        self.assert_in(text, "is the only cleanup path", "On a refusal, fix the cause or ask the user")
        self.assert_not_in(text, "delete the remote branch, remove the worktree (section 10)")

    def test_section_eight_says_the_command_switches_to_the_development_branch_not_the_pr_base(self):
        """Issue #869: a stacked PR has a feature branch as its base, so the switch target is not the base."""
        text = section(read(ROOT_CLAUDE_MD), 8)
        self.assert_in(text, "switches the main checkout to the development branch (`develop` when the repo has one, else the default branch")
        self.assert_not_in(text, "switches the main checkout to the **base** branch")

    def test_section_eight_says_to_finish_the_report_and_memory_update_after_the_command_in_its_paragraph(self):
        paragraph = next(part for part in section(read(ROOT_CLAUDE_MD), 8).split("\n\n") if self.COMMAND in part)
        self.assertIn(self.FINISH_FIRST, paragraph)
        self.assertGreater(paragraph.index(self.FINISH_FIRST), paragraph.index(self.COMMAND))

    def test_sections_seven_eight_and_thirteen_name_the_abandon_form_with_the_owner_approval_rule(self):
        """Issue #1252: a never-pushed branch with no PR is removed by `--abandon` after the owner approves it, and a bundle backup stays."""
        text = read(ROOT_CLAUDE_MD)
        self.assert_in(section(text, 7), "The `--abandon` form drops a never-pushed branch from the disk, "
                       "so the session asks the owner with AskUserQuestion before it runs it.")
        self.assert_in(section(text, 8), "For a branch that was never pushed and has no PR, run "
                       "`~/.claude/hooks/worktree-cleanup/cleanup --abandon <worktree path>` instead, after the owner approves it (section 7)",
                       "it first saves the branch as a git bundle in `<worktree path>-backup-YYYY-MM-DD/`",
                       "removes nothing when that backup fails")
        self.assert_in(section(text, 13), "For a branch that was never pushed and has no PR, use `cleanup --abandon <worktree path>` "
                       "after the owner approves it (section 7)", "it keeps a bundle backup of the branch in a dated backup folder")

    def test_section_thirteen_names_the_command_as_the_only_exception_and_keeps_the_user_overrides_out(self):
        self.assert_in(section(read(ROOT_CLAUDE_MD), 13), "the only exceptions to this rule",
                       "the user's `!` overrides are user actions, not session exceptions")

    def test_section_thirteen_allows_own_folder_cleanup_only_for_a_script_and_not_for_an_inline_call(self):
        """Issue #1213: /tmp is cleared only at boot, so a script removes the temp folder that it made itself."""
        text = section(read(ROOT_CLAUDE_MD), 13)
        self.assert_in(text, "The system clears `/tmp` only at boot", "Own-folder cleanup:",
                       "the temporary folder that the same script made with `mktemp -d` or `tempfile`",
                       "an `EXIT` trap", "a context manager", "it deletes only that folder",
                       "once per mutation of a mutation test", "An inline Bash call is not covered",
                       "The cleanup command, `git rm -r` without `-f` and the own-folder cleanup are the only exceptions")
        self.assert_not_in(text, "`/tmp`, which the system clears")

    def test_section_thirteen_allows_git_rm_r_without_force(self):
        """Issue #979: a tracked folder is deleted with `git rm -r` without `-f`, so every deleted file stays in the git history."""
        self.assert_in(section(read(ROOT_CLAUDE_MD), 13), "use `git rm -r <path>` without `-f` or `--force`",
                       "git refuses to delete a file with uncommitted changes")


class DockerCleanupRuleTest(RuleTextCase):
    """Ticket #164: section 14 and docs/agents/docker.md say that the cleanup command refuses on a stack in the target worktree."""

    COMMAND = "~/.claude/hooks/worktree-cleanup/cleanup"

    def test_section_fourteen_states_the_refusal_and_the_removal_by_hand(self):
        self.assert_in(section(read(ROOT_CLAUDE_MD), 14), self.COMMAND, "refuses", "by hand")

    def test_docker_md_states_the_refusal_the_removal_by_hand_and_ask_first(self):
        self.assert_in(read(DOCKER_MD), self.COMMAND, "refuses", "by hand", "ask first")


class TestCommandDeclarationTest(unittest.TestCase):
    def test_only_the_project_claude_md_holds_one_declaration_with_one_block(self):
        self.assertEqual(declared_commands(read(ROOT_CLAUDE_MD)), [])
        blocks = declared_commands(read(PROJECT_CLAUDE_MD))
        self.assertEqual(len(blocks), 1)
        self.assertEqual(len(blocks[0]), 1)

    def test_the_project_declares_doc_tests_outside_the_fence(self):
        text = re.sub(r"^```.*?^```", "", read(PROJECT_CLAUDE_MD), flags=re.DOTALL | re.MULTILINE)
        body = re.search(r"^### Test command\n(.*?)(?=^#{1,3} |\Z)", text, re.DOTALL | re.MULTILINE).group(1)
        self.assertEqual(re.findall(r"^Doc tests:.*$", body, re.MULTILINE), ["Doc tests: yes"])

    def command(self):
        return declared_commands(read(PROJECT_CLAUDE_MD))[0][0].strip()

    def test_one_sentence_comes_before_the_fence(self):
        body = re.search(r"^### Test command\n(.*?)^```", read(PROJECT_CLAUDE_MD), re.DOTALL | re.MULTILINE).group(1).strip()
        self.assertEqual(len(re.findall(r"[.!?](?:\s|$)", body)), 1, body)

    def test_the_command_is_the_two_process_runner_on_one_line(self):
        command = self.command()
        self.assertEqual(command.count("\n"), 0)
        self.assertEqual(command, "python3 scripts/run-tests.py")
        self.assertNotIn("|", command.replace("||", ""))  # no pipe: a piped run does not count

    def test_the_command_covers_every_folder_that_holds_a_test_file(self):
        folders = set()
        for top in ("hooks", "skills"):
            for folder, _, names in os.walk(os.path.join(REPO, top)):
                relative = os.path.relpath(folder, REPO)
                # The repo of an eval case is fixture data, not a test of this repo.
                fixture = re.match(r"skills/[^/]+/evals/[^/]+/repo(/|$)", relative)
                if not fixture and any(re.fullmatch(r"test_.*\.py", name) for name in names):
                    folders.add(relative)
        self.assertTrue(folders)
        spec = importlib.util.spec_from_file_location("run_tests", os.path.join(REPO, "scripts", "run-tests.py"))
        runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runner)
        listed = [folder for group in runner.GROUPS for folder in group]
        self.assertEqual(sorted(listed), sorted(folders))  # a folder in no group, or in two groups, fails

    def test_the_runner_starts_its_children_by_an_absolute_path_when_started_by_a_relative_path(self):
        relative = os.path.relpath(os.path.join(REPO, "scripts", "run-tests.py"), tempfile.gettempdir())
        previous = os.getcwd()
        os.chdir(tempfile.gettempdir())
        started = []

        def fake_popen(argv, **options):
            started.append(argv)
            return unittest.mock.Mock(wait=lambda: 0)

        try:
            with unittest.mock.patch("subprocess.Popen", fake_popen), contextlib.redirect_stdout(io.StringIO()), \
                    unittest.mock.patch.object(sys, "argv", [relative]):
                with self.assertRaises(SystemExit) as raised:
                    runpy.run_path(relative, run_name="__main__")  # __file__ stays the relative path, as in `python3 relative/run-tests.py`
        finally:
            os.chdir(previous)
        self.assertEqual(raised.exception.code, 0)
        self.assertEqual(len(started), 2)
        for argv in started:
            self.assertTrue(os.path.isabs(argv[1]), argv)
            self.assertTrue(os.path.isfile(argv[1]), argv)


class SectionSixteenTest(RuleTextCase):
    """Ticket #577: section 16 tells every session to file a config problem on this repo."""

    def setUp(self):
        self.text = section(read(ROOT_CLAUDE_MD), 16)

    def test_the_scope_names_the_tracked_files_and_the_exclusions(self):
        self.assert_in(self.text, "a file that this repo tracks in `~/.claude`", "files an issue on `mquesada02/agent-config` itself",
                       "Third-party plugins, Orca and Claude Code itself are out of scope.")

    def test_a_main_session_and_a_worker_file_and_a_subagent_reports_a_finding(self):
        self.assert_in(self.text, "a main session (plain or coordinator) and an Orca worker, directly with `gh`",
                       "A subagent cannot (section 11): it reports the problem to its session as a finding")

    def test_duplicates_are_searched_in_open_and_closed_issues(self):
        self.assert_in(self.text, "search open and closed issues", "comment only when you have a new case or new evidence",
                       "file a new issue that links it")

    def test_there_is_no_approval_step_and_the_link_goes_in_the_report(self):
        self.assert_in(self.text, "No approval step: file it on your own with `gh issue create --title <title> --label <label> --body-file <file>`, "
                       "then list the issue link in your report to the owner (a worker: in its report to its coordinator, section 7).")

    def test_the_issue_is_filed_with_gh_issue_create_and_a_body_file(self):
        self.assert_in(self.text, "`gh issue create --title <title> --label <label> --body-file <file>`")

    def test_labels_and_header_are_named(self):
        self.assert_in(self.text, "`needs-triage` plus `bug` or `enhancement`", "`> *This was generated by AI.*`")

    def test_the_header_is_not_the_forbidden_attribution(self):
        self.assert_in(self.text, "This header is not the Claude Code attribution that section 8 forbids.")

    def test_a_failed_search_or_call_is_reported_and_nothing_is_filed_blind(self):
        self.assert_in(self.text, "Failed calls: when the duplicate search or the `gh` call fails, do not file blind; "
                       "list the problem and the failure in your report to the owner (a worker: in its report to its coordinator, section 7).")

    def test_the_content_is_generic_because_the_repo_is_public(self):
        self.assert_in(self.text, "The repo is public, so write generic content only.", "with a neutral example",
                       "give no data or credentials")

    def test_the_path_ban_leaves_the_tracked_files_of_this_repo_allowed(self):
        self.assert_in(self.text, "path outside the tracked files of this repo")

    def test_section_eleven_says_a_subagent_cannot_run_a_gh_write(self):
        self.assert_in(section(read(ROOT_CLAUDE_MD), 11), "A subagent cannot run a `gh` write: the hook denies it.")

    def test_the_session_continues_and_asks_the_owner_when_blocked(self):
        self.assert_in(self.text, "continue with your own task", "If the config problem blocks it, say so in your report and ask the owner how to go on")


class WorkerHandoverAllowRuleTest(RuleTextCase):
    """Issue #1165: the auto mode allow entry of the worker handover covers the settled-Task start form, with strict conditions."""

    def setUp(self):
        with open(os.path.join(REPO, "settings.json"), encoding="utf-8") as handle:
            entries = [entry for entry in json.load(handle)["autoMode"]["allow"] if entry.startswith("Orca Worker Handover:")]
        self.assertEqual(len(entries), 1)
        self.entry = entries[0]

    def test_the_entry_lists_the_settled_task_start_form(self):
        self.assert_in(self.entry, "`orchestration worker-start --spec-file <file> --worktree path:<path> --terminal <handle>`")

    def test_the_settled_task_start_has_its_conditions(self):
        self.assert_in(self.entry, "the escalation lists it, a `worker-stop` result in the same session holds `alreadySettled=true` for that Dispatch, "
                       "the worktree and terminal values are those of the escalation, and the spec file is one that the coordinator wrote itself.")

    def test_the_existing_conditions_stay(self):
        self.assert_in(self.entry, "The escalation must appear in a tool result of the coordinator's own Orca mailbox",
                       "Each command must match the escalation exactly", "never a placeholder such as `<new handle>`")


class IssueFilingAllowRuleTest(RuleTextCase):
    """Ticket #665: the auto mode allow entry that lets a session file the issues of sections 8 and 16."""

    def setUp(self):
        with open(os.path.join(REPO, "settings.json"), encoding="utf-8") as handle:
            self.auto_mode = json.load(handle)["autoMode"]
        entries = [entry for entry in self.auto_mode["allow"] if entry.startswith("Issue Filing:")]
        self.assertEqual(len(entries), 1)
        self.entry = entries[0]

    def test_the_entry_names_who_may_file_and_that_a_subagent_may_not(self):
        self.assert_in(self.entry, "A main session or an Orca worker (not a subagent)", "made by a subagent do not match")

    def test_the_entry_names_both_command_forms(self):
        self.assert_in(self.entry, "`gh issue create --title <title> --label <label> --body-file <file>`",
                       "the equivalent `gh api` POST to `repos/<owner>/<repo>/issues`")

    def test_the_entry_limits_each_section_to_its_own_tracker(self):
        self.assert_in(self.entry, "Section 8 files only on the issue tracker that is configured for the repo the session works in.",
                       "Section 16 files only on `mquesada02/agent-config`.")

    def test_the_entry_names_the_section_seven_and_required_skill_case_on_the_configured_tracker(self):
        self.assert_in(self.entry, "section 7 or a skill that section 7 requires (a spec, a map or a ticket)",
                       "Section 7 and the skills that it requires (for example `to-spec`, `to-tickets`, `wayfinder`) file a spec, a map or a ticket "
                       "only on the issue tracker that is configured for the repo the session works in.")

    def test_the_entry_names_the_owner_directed_case_with_its_tracker_limit(self):
        self.assert_in(self.entry, "the owner in the current session (a follow-up or a ticket that the owner asked for or approved)",
                       "The owner directs an issue on the issue tracker that is configured for the repo the session works in, "
                       "or on a repo that the owner named in the current session.")

    def test_the_reason_names_the_new_cases(self):
        self.assert_in(self.entry, "Not Interfere With Workloads: the owner wrote the rules of sections 7, 8 and 16",
                       "said that no approval step is needed for sections 8 and 16, and directs the owner-named issues.")

    def test_the_entry_allows_create_only(self):
        self.assert_in(self.entry, "Create only: an edit, close, comment, reopen or label change of an existing issue")

    def test_the_create_only_clause_excludes_only_repos_that_the_rules_do_not_name(self):
        self.assert_in(self.entry, "a command for a repo that these rules do not name, and any call that the transcript shows as made by a subagent do not match.")

    def test_the_other_entries_and_the_subagent_soft_deny_stay(self):
        self.assertEqual([entry.split(":")[0] for entry in self.auto_mode["allow"]],
                         ["$defaults", "Orca Worker Handover", "Orca Successor Takeover", "Issue Filing"])
        self.assertTrue(any(entry.startswith("Subagent Remote Writes:") for entry in self.auto_mode["soft_deny"]))


class AuditReadsTheDeclarationTest(AuditCase):
    """`audit check` reads this repo's declaration without a declaration error."""

    def declaration_errors(self, remove_root_declaration):
        self.start_branch("feature", "feat(audit): add a thing")
        if remove_root_declaration:
            self.git("rm", "-q", "CLAUDE.md")
        os.mkdir(os.path.join(self.repo, ".claude"))
        shutil.copy(PROJECT_CLAUDE_MD, os.path.join(self.repo, ".claude", "CLAUDE.md"))
        self.git("add", ".claude/CLAUDE.md")
        self.git("commit", "-q", "-m", "docs: declare the test command")
        self.git("push", "-q", "origin", "feature")
        checked = self.audit("check", "--worktree", self.repo, "--base", "main")
        self.assertEqual(checked.returncode, 0, checked.stderr)
        lines = checked.stdout.decode().splitlines()
        start = next(index for index, line in enumerate(lines) if line.startswith("S2 "))
        evidence = []
        for line in lines[start + 1:]:
            if not line.startswith("  "):
                break
            evidence.append(line.strip())
        return [line for line in evidence if line.startswith(DECLARATION_ERRORS)]

    def test_this_repos_declaration_is_accepted(self):
        self.assertEqual(self.declaration_errors(remove_root_declaration=True), [])

    def test_the_check_would_notice_a_second_declaration(self):
        self.assertEqual(len(self.declaration_errors(remove_root_declaration=False)), 1)


if __name__ == "__main__":
    unittest.main()
