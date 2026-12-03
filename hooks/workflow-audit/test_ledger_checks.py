# S3 to S6 and the agent-id cross-check XC, through `audit record` with ledgers written straight into the runtime folder.
import os
import unittest

from audit_support import (EARLY, LATE, AuditCase, edit_row, event, extension_event, finding_event, link_event, phase_commit_event, round_event,
                           status_event, subagent_rows, verdict_event)

FINAL = {"phase": "final"}


class LedgerChecksCase(AuditCase):
    default_ledger = False

    def setUp(self):
        super().setUp()
        self.tip = self.start_branch("feature", "feat: a")
        self.sessions = 0

    def agents(self, touching=True, **agents):
        """Register one more audited session whose subagents are `agents`: id -> rows. They touch the worktree unless `touching` is False."""
        self.sessions += 1
        path = os.path.join(self.repo, f"b{self.sessions}.txt")
        self.register_session(f"more-{self.sessions}", [edit_row(path, "t9", 3)], subagents=agents, touching=touching)

    def items(self, events=None, raw=None):
        if events is not None or raw is not None:
            self.write_ledger("feature", events if events is not None else raw)
        result = self.record()
        self.assertIn(result.returncode, (0, 1), result.stderr)
        self.returncode = result.returncode
        return {item["id"]: item for item in self.read_record(self.tip)["items"]}

    def check(self, items, name, result, text=None):
        self.assertEqual(items[name]["result"], result, items[name]["evidence"])
        if text is not None:
            self.assertIn(text, items[name]["evidence"])


class S3Test(LedgerChecksCase):
    def test_a_valid_ledger_with_every_finding_closed_passes(self):
        items = self.items([round_event(), finding_event(kind="Minor"), status_event(status="deferred")])
        self.check(items, "S3", "pass", "3 events, 1 findings, none open")

    def test_no_ledger_is_evidence_unavailable(self):
        self.check(self.items(), "S3", "fail", "evidence unavailable: no ledger for feature")

    def test_an_empty_ledger_fails(self):
        self.check(self.items(raw=[]), "S3", "fail", "ledger has no events")

    def test_an_invalid_line_fails_with_its_number(self):
        items = self.items(raw=[round_event(), "{not json"])
        self.check(items, "S3", "fail", "invalid ledger: line 2")
        for name in ("S4", "S5", "S6", "XC"):
            self.check(items, name, "fail", "evidence unavailable")

    def test_an_event_that_breaks_a_rule_fails(self):
        self.check(self.items(raw=[finding_event()]), "S3", "fail", "line 1")

    def test_an_unreadable_ledger_is_evidence_unavailable(self):
        os.makedirs(self.runtime, exist_ok=True)
        os.mkdir(self.ledger_file())  # a directory in place of the file
        self.check(self.items(), "S3", "fail", "evidence unavailable: unreadable ledger")

    def test_a_finding_without_a_status_fails_and_is_listed(self):
        items = self.items([round_event(), finding_event("I1", kind="Minor"), finding_event("I2", kind="Minor"), status_event("I2")])
        self.check(items, "S3", "fail", "1 findings have no status")
        self.assertIn("I1 a.py:1", items["S3"]["evidence"])
        self.assertNotIn("I2", items["S3"]["evidence"])

    def test_the_latest_status_stands_and_a_status_closes_the_finding(self):
        events = [round_event(), finding_event(kind="Minor"), status_event(status="deferred"), status_event(status="fixed")]
        self.check(self.items(events), "S3", "pass")

    def test_a_correctness_round_at_the_cap_lets_findings_stay_open_with_a_note(self):
        events = [round_event(n) for n in range(1, 6)] + [finding_event("I1", n=5), finding_event("I2", n=5, kind="Minor")]
        items = self.items(events)
        self.check(items, "S3", "pass", "stopped at cap: 2 open findings")
        self.assertIn("I1 a.py:1", items["S3"]["evidence"])

    def test_a_spec_loop_whose_cap_round_findings_are_fixed_with_no_later_round_passes_s3_and_s5(self):
        for loop, phase, cap in (("plan-review-3", "correctness", 5), ("plan-review-5.3", "final", 3)):
            with self.subTest(loop=loop, phase=phase):
                events = [round_event(n, loop=loop, phase=phase) for n in range(1, cap + 1)]
                events += [finding_event("P1", loop=loop, phase=phase, n=cap, quote="the line"), status_event("P1", loop=loop)]
                items = self.items(events)
                self.check(items, "S3", "pass", "none open")
                self.check(items, "S5", "pass", "none past a cap")

    def test_a_spec_loop_finding_left_open_before_the_cap_round_still_fails_s3(self):
        events = [round_event(n, loop="plan-review-3") for n in range(1, 5)] + [finding_event("P1", loop="plan-review-3", n=4, quote="the line")]
        self.check(self.items(events), "S3", "fail", "1 findings have no status")

    def test_a_final_round_at_the_cap_lets_findings_of_any_phase_of_that_loop_stay_open(self):
        events = ([round_event(1), finding_event("I1", kind="Minor")]
                  + [round_event(n, **FINAL) for n in range(1, 4)])
        self.check(self.items(events), "S3", "pass", "stopped at cap: 1 open findings")

    def test_a_round_at_the_extended_cap_lets_findings_stay_open(self):
        events = ([round_event(n) for n in range(1, 6)] + [extension_event(), round_event(6), finding_event("I1", n=6)])
        self.check(self.items(events), "S3", "pass", "stopped at cap: 1 open findings")

    def test_after_an_extension_and_before_the_extra_round_the_findings_are_not_exempt(self):
        events = [round_event(n) for n in range(1, 6)] + [extension_event(), finding_event("I1", n=5)]
        self.check(self.items(events), "S3", "fail", "1 findings have no status")

    def test_two_extensions_add_up_in_s3(self):
        events = ([round_event(n) for n in range(1, 6)] + [extension_event(), round_event(6), extension_event(),
                  finding_event("I1", n=6)])
        self.check(self.items(events), "S3", "fail", "1 findings have no status")  # the cap is 7 and round 6 is below it
        self.check(self.items(events + [round_event(7)]), "S3", "pass", "stopped at cap: 1 open findings")

    def test_a_correctness_extension_does_not_raise_the_final_cap(self):
        events = ([round_event(n) for n in range(1, 6)] + [extension_event(), finding_event("I1", n=5)]
                  + [round_event(n, **FINAL) for n in range(1, 3)])
        self.check(self.items(events), "S3", "fail", "1 findings have no status")

    def test_a_final_extension_does_not_raise_the_correctness_cap(self):
        events = ([round_event(n, **FINAL) for n in range(1, 4)] + [extension_event(**FINAL)]
                  + [round_event(n) for n in range(1, 5)] + [finding_event("I1", n=4)])
        self.check(self.items(events), "S3", "fail", "1 findings have no status")

    def test_a_cap_in_one_loop_does_not_let_another_loop_leave_findings_open(self):
        events = ([round_event(n) for n in range(1, 6)] + [round_event(1, loop="plan-review-3"),
                  finding_event("P1", loop="plan-review-3", kind="Minor")])
        items = self.items(events)
        self.check(items, "S3", "fail", "1 findings have no status")

    def test_rounds_below_the_cap_do_not_exempt(self):
        events = [round_event(n) for n in range(1, 5)] + [finding_event("I1", n=4, kind="Minor")]
        self.check(self.items(events), "S3", "fail")

    def test_events_written_under_two_session_ids_are_read_back_as_one_ledger(self):
        loop = ("--loop", "code-review", "--phase", "correctness")
        self.assertEqual(self.ledger("round", *loop, "--round", "1", "--reviewer", "rev1",
                                     env={"CLAUDE_CODE_SESSION_ID": "default-session"}, cwd=self.main).returncode, 0)
        self.assertEqual(self.ledger("finding", "--id", "I1", *loop, "--round", "1", "--loc", "a.py:1", "--type", "Minor",
                                     "--reason", "r", env={"CLAUDE_CODE_SESSION_ID": "session-b"}).returncode, 0)
        self.assertEqual(self.ledger("status", "--finding", "I1", "--status", "fixed", "--loop", "code-review",
                                     env={"CLAUDE_CODE_SESSION_ID": "session-c"}, cwd=self.root).returncode, 0)
        self.check(self.items(), "S3", "pass", "3 events, 1 findings, none open")


class S4Test(LedgerChecksCase):
    def blocking(self, verifier="ver1", result="confirmed"):
        return [round_event(), finding_event(), verdict_event(verifier=verifier, result=result)]

    def test_a_blocking_finding_with_a_sonnet_verifier_passes(self):
        self.agents(ver1=subagent_rows())
        self.check(self.items(self.blocking()), "S4", "pass", "1 Blocking findings")

    def test_a_rejected_verdict_counts(self):
        self.agents(ver1=subagent_rows())
        self.check(self.items(self.blocking(result="rejected")), "S4", "pass")

    def test_a_blocking_finding_without_a_verdict_fails(self):
        self.check(self.items([round_event(), finding_event()]), "S4", "fail", "I1: no verdict")

    def test_a_verifier_that_is_not_in_a_transcript_fails(self):
        self.check(self.items(self.blocking(verifier="ghost")), "S4", "fail", "I1: no verdict by a Sonnet subagent")

    def test_a_verifier_that_is_not_sonnet_fails(self):
        for model in ("claude-opus-5-5", "claude-haiku-5-5", None):
            with self.subTest(model=model):
                self.agents(ver1=subagent_rows(model=model))
                self.check(self.items(self.blocking()), "S4", "fail", "I1: no verdict by a Sonnet subagent")

    def test_one_non_sonnet_row_makes_the_agent_not_sonnet(self):
        self.agents(ver1=subagent_rows(extra_models=("claude-opus-5-5",)))
        self.check(self.items(self.blocking()), "S4", "fail")

    def test_a_synthetic_row_among_sonnet_rows_is_ignored(self):
        self.agents(ver1=subagent_rows(extra_models=("<synthetic>",)))
        self.check(self.items(self.blocking()), "S4", "pass")

    def test_only_synthetic_rows_are_not_sonnet(self):
        self.agents(ver1=subagent_rows(model="<synthetic>"))
        self.check(self.items(self.blocking()), "S4", "fail")

    def test_a_subagent_without_assistant_rows_is_not_sonnet(self):
        self.agents(ver1=subagent_rows()[:1])
        self.check(self.items(self.blocking()), "S4", "fail")

    def test_a_second_verdict_by_a_sonnet_verifier_is_enough(self):
        self.agents(ver2=subagent_rows())
        events = self.blocking(verifier="ghost") + [verdict_event(verifier="ver2")]
        self.check(self.items(events), "S4", "pass")

    def test_a_blocking_finding_of_a_plan_review_loop_needs_no_verdict(self):
        events = [round_event(loop="plan-review-3"), finding_event("P1", loop="plan-review-3")]
        self.check(self.items(events), "S4", "pass", "no Blocking finding")

    def test_a_minor_finding_needs_no_verdict(self):
        self.check(self.items([round_event(), finding_event(kind="Minor")]), "S4", "pass")

    def test_without_a_blocking_finding_no_transcript_is_needed(self):
        os.unlink(os.path.join(self.runtime, "sessions.jsonl"))
        items = self.items([round_event(), finding_event(kind="Minor")])
        self.check(items, "S4", "pass")
        self.check(items, "XC", "fail", "evidence unavailable")

    def test_unreadable_transcripts_fail_with_a_blocking_finding(self):
        os.unlink(os.path.join(self.runtime, "sessions.jsonl"))
        self.check(self.items(self.blocking()), "S4", "fail", "evidence unavailable")


class S5Test(LedgerChecksCase):
    def test_rounds_up_to_the_caps_pass(self):
        events = [round_event(n) for n in range(1, 6)] + [round_event(n, **FINAL) for n in range(1, 4)]
        events += [round_event(n, loop="plan-review-4.1") for n in range(1, 6)]
        self.check(self.items(events), "S5", "pass")

    def test_a_sixth_correctness_round_fails(self):
        self.check(self.items([round_event(n) for n in range(1, 7)]), "S5", "fail", "code-review correctness: round 6 is past the cap of 5")

    def test_a_fourth_final_round_fails(self):
        events = [round_event(n, **FINAL) for n in range(1, 5)]
        self.check(self.items(events), "S5", "fail", "code-review final: round 4 is past the cap of 3")

    def test_the_plan_review_loops_have_the_same_caps(self):
        for loop in ("plan-review-3", "plan-review-4.1", "plan-review-5.3"):
            with self.subTest(loop=loop):
                self.check(self.items([round_event(n, loop=loop) for n in range(1, 7)]), "S5", "fail", f"{loop} correctness: round 6")
                self.check(self.items([round_event(n, loop=loop, **FINAL) for n in range(1, 5)]), "S5", "fail", f"{loop} final: round 4")


class S6Test(LedgerChecksCase):
    def events(self, *commits):
        return [round_event(), *commits, round_event(1, **FINAL)]

    def test_an_ancestor_commit_before_the_first_final_round_passes(self):
        parent = self.git("rev-parse", "HEAD~1")
        self.check(self.items(self.events(phase_commit_event(parent))), "S6", "pass", f"{parent[:7]} is an ancestor of HEAD")

    def test_the_head_commit_itself_is_an_ancestor(self):
        self.check(self.items(self.events(phase_commit_event(self.tip))), "S6", "pass")

    def test_no_phase_commit_fails(self):
        self.check(self.items(self.events()), "S6", "fail", "no phase-commit before the last final round")

    def test_a_phase_commit_after_the_last_final_round_fails(self):
        events = [round_event(), round_event(1, **FINAL), phase_commit_event(self.tip)]
        self.check(self.items(events), "S6", "fail", "no phase-commit before")

    def test_a_commit_that_is_not_an_ancestor_of_head_fails(self):
        self.git("checkout", "-q", "-b", "side")
        side = self.commit("feat: side")
        self.git("checkout", "-q", "feature")
        self.check(self.items(self.events(phase_commit_event(side))), "S6", "fail", f"{side[:7]} is not an ancestor of HEAD")

    def test_an_unknown_commit_fails(self):
        self.check(self.items(self.events(phase_commit_event("b" * 40))), "S6", "fail", "unknown commit bbbbbbb")

    def test_the_last_phase_commit_before_the_first_final_round_decides(self):
        parent = self.git("rev-parse", "HEAD~1")
        self.check(self.items(self.events(phase_commit_event("b" * 40), phase_commit_event(parent))), "S6", "pass")
        self.check(self.items(self.events(phase_commit_event(parent), phase_commit_event("b" * 40))), "S6", "fail", "unknown commit")

    def test_the_first_final_round_of_the_code_review_loop_is_the_one_that_counts(self):
        events = [round_event(), round_event(1, loop="plan-review-3", **FINAL), phase_commit_event(self.tip), round_event(1, **FINAL)]
        self.check(self.items(events), "S6", "pass")

    def test_without_a_final_round_of_the_code_review_loop_it_passes_with_a_note(self):
        self.check(self.items([round_event()]), "S6", "pass", "no section 6 final round")
        self.check(self.items([round_event(1, loop="plan-review-3", **FINAL)]), "S6", "pass", "no section 6 final round")


class S6RebaseTest(LedgerChecksCase):
    """A rebase after the quality-phase commit rewrites the commit recorded before the first final round."""

    def setUp(self):
        super().setUp()
        self.original = self.commit("feat: phase", name="phase.txt")
        self.git("checkout", "-q", "main")
        self.commit("chore: main moves", name="main.txt")
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "feature")
        self.git("rebase", "-q", "main")
        self.rebased = self.git("rev-parse", "HEAD")
        self.git("push", "-q", "--force", "origin", "feature")
        self.tip = self.rebased

    def events(self, *after_final):
        return [round_event(), phase_commit_event(self.original), round_event(1, **FINAL), *after_final]

    def test_a_rebase_without_a_patch_change_passes_with_the_new_phase_commit(self):
        items = self.items(self.events(phase_commit_event(self.rebased)))
        self.check(items, "S6", "pass", f"rebased phase-commit {self.rebased[:7]} has the patch-id of phase-commit {self.original[:7]}")

    def test_a_rebase_without_a_new_phase_commit_fails(self):
        self.check(self.items(self.events()), "S6", "fail", f"phase-commit {self.original[:7]} is not an ancestor of HEAD")

    def change_the_patch(self):
        with open(os.path.join(self.repo, "phase.txt"), "w") as handle:
            handle.write("resolved differently")
        self.git("commit", "-q", "-a", "--amend", "--no-edit")
        self.tip = self.git("rev-parse", "HEAD")
        self.git("push", "-q", "--force", "origin", "feature")

    def test_a_changed_patch_with_a_final_round_after_the_new_phase_commit_passes(self):
        self.change_the_patch()
        items = self.items(self.events(phase_commit_event(self.tip), round_event(2, **FINAL)))
        self.check(items, "S6", "pass", f"phase-commit {self.tip[:7]} is an ancestor of HEAD")

    def test_a_changed_patch_without_a_final_round_after_the_new_phase_commit_fails(self):
        self.change_the_patch()
        items = self.items(self.events(phase_commit_event(self.tip)))
        self.check(items, "S6", "fail", f"rebased phase-commit {self.tip[:7]} has a different patch-id")
        self.check(items, "S6", "fail", "no final round follows it")

    def side_commit(self):
        self.git("checkout", "-q", "-b", "side")
        side = self.commit("feat: side", name="side.txt")
        self.git("checkout", "-q", "feature")
        return side

    def test_a_later_phase_commit_that_is_not_an_ancestor_of_head_fails(self):
        side = self.side_commit()
        self.check(self.items(self.events(phase_commit_event(side))), "S6", "fail", f"rebased phase-commit {side[:7]} is not an ancestor of HEAD")

    def test_a_later_phase_commit_with_a_final_round_after_it_still_needs_to_be_an_ancestor(self):
        side = self.side_commit()
        self.check(self.items(self.events(phase_commit_event(side), round_event(2, **FINAL))), "S6", "fail", "is not an ancestor of HEAD")

    def test_an_unknown_later_phase_commit_fails(self):
        self.check(self.items(self.events(phase_commit_event("b" * 40))), "S6", "fail", "unknown commit bbbbbbb")


class S6LastReviewedTest(LedgerChecksCase):
    """S6 compares the newest phase commit with the newest phase commit that a final round follows, by the patch-id of the whole branch diff."""

    def setUp(self):
        super().setUp()
        self.original = self.commit("feat: phase", name="phase.txt")
        self.second = self.commit("feat: more", name="more.txt")
        self.git("checkout", "-q", "main")
        self.commit("chore: main moves", name="main.txt")
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "feature")

    def push_tip(self):
        self.git("push", "-q", "--force", "origin", "feature")
        self.tip = self.git("rev-parse", "HEAD")

    def events(self, rebased):
        """The shape of issue 559: the review loop is redone, a final round follows the last content change, then a rebase."""
        return [round_event(), phase_commit_event(self.original), round_event(1, **FINAL), phase_commit_event(self.second),
                round_event(2, **FINAL), phase_commit_event(rebased)]

    def test_a_rebase_with_the_whole_branch_patch_id_of_the_last_reviewed_commit_passes(self):
        self.git("rebase", "-q", "main")
        self.push_tip()
        items = self.items(self.events(self.tip))
        self.check(items, "S6", "pass", f"rebased phase-commit {self.tip[:7]} has the patch-id of phase-commit {self.second[:7]}")

    def test_a_rebase_without_the_base_branch_ref_is_evidence_unavailable(self):
        self.git("rebase", "-q", "main")
        self.push_tip()
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        items = self.items(self.events(self.tip))
        self.check(items, "S6", "fail", "evidence unavailable: no such ref origin/main")

    def test_a_rebase_that_changes_an_earlier_commit_but_keeps_the_last_commit_diff_fails(self):
        self.git("reset", "-q", "--hard", "main")
        with open(os.path.join(self.repo, "phase.txt"), "w") as handle:
            handle.write("resolved differently")
        self.git("add", "phase.txt")
        self.git("commit", "-q", "-m", "feat: phase")
        self.git("cherry-pick", self.second)
        self.push_tip()
        items = self.items(self.events(self.tip))
        self.check(items, "S6", "fail", f"rebased phase-commit {self.tip[:7]} has a different patch-id than phase-commit {self.second[:7]}")


class S6LaterPhaseCommitTest(LedgerChecksCase):
    """The reviewed phase commit is an ancestor of HEAD, and a newer phase commit follows the last final round."""

    def setUp(self):
        super().setUp()
        self.reviewed = self.tip

    def events(self, newest):
        return [round_event(), phase_commit_event(self.reviewed), round_event(1, **FINAL), phase_commit_event(newest)]

    def push_tip(self):
        self.git("push", "-q", "--force", "origin", "feature")
        self.tip = self.git("rev-parse", "HEAD")

    def test_a_newer_phase_commit_with_new_content_fails(self):
        newest = self.commit("feat: new content", name="new.txt")
        self.push_tip()
        self.check(self.items(self.events(newest)), "S6", "fail", f"phase-commit {newest[:7]} has new content after the last final round")

    def test_a_newer_phase_commit_with_the_same_whole_branch_patch_id_passes(self):
        self.git("commit", "-q", "--allow-empty", "-m", "chore: no change")
        newest = self.git("rev-parse", "HEAD")
        self.push_tip()
        self.check(self.items(self.events(newest)), "S6", "pass", f"phase-commit {self.reviewed[:7]} is an ancestor of HEAD")

    def test_an_unknown_newer_phase_commit_fails(self):
        self.check(self.items(self.events("b" * 40)), "S6", "fail", "unknown commit bbbbbbb")

    def test_a_missing_base_ref_is_evidence_unavailable(self):
        newest = self.commit("feat: new content", name="new.txt")
        self.push_tip()
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        self.check(self.items(self.events(newest)), "S6", "fail", "evidence unavailable: no such ref origin/main")

    def test_the_newest_of_two_later_phase_commits_decides(self):
        self.git("commit", "-q", "--allow-empty", "-m", "chore: no change")
        same = self.git("rev-parse", "HEAD")
        newest = self.commit("feat: new content", name="new.txt")
        self.push_tip()
        events = self.events(same) + [phase_commit_event(newest)]
        self.check(self.items(events), "S6", "fail", f"phase-commit {newest[:7]} has new content after the last final round")

    def test_a_final_round_after_the_newer_phase_commit_passes(self):
        newest = self.commit("feat: new content", name="new.txt")
        self.push_tip()
        events = self.events(newest) + [round_event(2, **FINAL)]
        self.check(self.items(events), "S6", "pass", f"phase-commit {newest[:7]} is an ancestor of HEAD")


class LinkIsolationTest(LedgerChecksCase):
    def test_a_link_between_the_phase_commit_and_the_final_round_does_not_replace_the_phase_commit(self):
        parent = self.git("rev-parse", "HEAD~1")
        events = [round_event(), phase_commit_event(parent), link_event(), round_event(1, **FINAL)]
        self.check(self.items(events), "S6", "pass", f"phase-commit {parent[:7]} is an ancestor of HEAD")

    def test_a_link_changes_only_the_event_count_of_s3(self):
        parent = self.git("rev-parse", "HEAD~1")
        events = [round_event(), phase_commit_event(parent), round_event(1, **FINAL)]
        without = self.items(events)
        code_without = self.returncode
        with_link = self.items(events + [link_event()])
        self.assertEqual(self.returncode, code_without)
        results = lambda items: {name: item["result"] for name, item in items.items() if name != "S10"}
        self.assertEqual(results(with_link), results(without))
        self.assertEqual((without["S10"]["result"], with_link["S10"]["result"]), ("pass", "fail"))  # S10 also judges the linked block: this link has no source ledger
        self.assertIn("evidence unavailable: linked ledger unavailable", with_link["S10"]["evidence"])
        self.assertEqual(without["S3"]["evidence"], "3 events, 0 findings, none open")
        self.assertEqual(with_link["S3"]["evidence"], "4 events, 0 findings, none open")
        for name in ("S4", "S5", "S6", "XC"):
            self.assertEqual(with_link[name]["evidence"], without[name]["evidence"], name)


class CrossCheckTest(LedgerChecksCase):
    def test_reviewers_that_are_sonnet_subagents_in_order_pass(self):
        self.agents(rev2=subagent_rows(start=LATE))
        events = [round_event(), round_event(2, reviewers=["rev2"])]
        # a round event's time is the time of the write; here it is EARLY, so a subagent that starts at LATE follows round 1
        self.check(self.items(events), "XC", "pass", "2 reviewers and verifiers checked")

    def test_a_reviewer_that_ran_61_minutes_fails_with_its_id_and_run_time(self):
        self.agents(rev1=subagent_rows(run_seconds=61 * 60))
        self.check(self.items([round_event()]), "XC", "fail", "reviewer rev1 of code-review correctness round 1: ran 61 minutes, more than the 60 minute limit")

    def test_a_reviewer_that_ran_59_minutes_and_one_that_ran_exactly_60_pass(self):
        self.agents(rev1=subagent_rows(run_seconds=59 * 60), rev2=subagent_rows(run_seconds=60 * 60))
        self.check(self.items([round_event(reviewers=["rev1", "rev2"])]), "XC", "pass")

    def test_a_retired_round_is_not_exempt_from_the_run_time(self):
        self.agents(rev1=subagent_rows(run_seconds=61 * 60), rev2=subagent_rows(start=LATE))
        events = [round_event(), round_event(2, reviewers=["rev2"]),
                  event("round-retire", loop="code-review", phase="correctness", round=1, by=2)]
        self.check(self.items(events), "XC", "fail", "reviewer rev1 of code-review correctness round 1: ran 61 minutes")

    def test_a_verifier_that_ran_over_an_hour_is_not_judged_by_the_run_time(self):
        self.agents(ver9=subagent_rows(run_seconds=61 * 60))
        self.check(self.items([round_event(), finding_event("I1"), verdict_event("I1", "ver9")]), "XC", "pass")

    def test_an_id_that_is_not_in_a_transcript_fails(self):
        self.check(self.items([round_event(reviewers=["rev1", "ghost"])]), "XC", "fail", "reviewer ghost of code-review correctness round 1: not a subagent")

    def test_a_reviewer_that_is_not_sonnet_fails(self):
        self.agents(rev2=subagent_rows(model="claude-opus-5-5"))
        self.check(self.items([round_event(reviewers=["rev2"])]), "XC", "fail", "not a Sonnet subagent")

    def test_a_reviewer_that_started_before_the_previous_round_fails(self):
        self.agents(rev2=subagent_rows(start=EARLY))
        events = [round_event(), round_event(2, reviewers=["rev2"])]
        self.check(self.items(events), "XC", "fail", "reviewer rev2 of code-review correctness round 2: started before the previous round")

    def test_starting_at_the_time_of_the_previous_round_is_too_early(self):
        self.agents(rev2=subagent_rows(start=LATE))
        events = [round_event(time=LATE), round_event(2, reviewers=["rev2"])]
        self.check(self.items(events), "XC", "fail", "started before the previous round")

    def test_the_first_round_of_a_loop_has_no_lower_bound(self):
        self.agents(rev2=subagent_rows(start=EARLY))
        events = [round_event(time=LATE, reviewers=["rev1"]), round_event(1, loop="plan-review-3", reviewers=["rev2"])]
        self.check(self.items(events), "XC", "pass")

    def test_the_bound_is_the_previous_round_of_the_same_loop_in_any_phase(self):
        self.agents(rev2=subagent_rows(start=EARLY), rev3=subagent_rows(start=LATE))
        events = [round_event(), round_event(1, reviewers=["rev2"], **FINAL)]
        self.check(self.items(events), "XC", "fail", "reviewer rev2 of code-review final round 1")
        events = [round_event(), round_event(1, reviewers=["rev3"], **FINAL)]
        self.check(self.items(events), "XC", "pass")

    def test_another_loop_does_not_set_the_bound(self):
        self.agents(rev2=subagent_rows(start=EARLY))
        events = [round_event(loop="plan-review-3", reviewers=["rev1"], time=LATE), round_event(reviewers=["rev2"])]
        self.check(self.items(events), "XC", "pass")

    def test_a_verifier_must_start_after_the_round_before_its_findings_round(self):
        self.agents(ver1=subagent_rows(start=EARLY), ver2=subagent_rows(start=LATE), rev3=subagent_rows(start=LATE))
        base = [round_event(), round_event(2, reviewers=["rev3"], time=LATE), finding_event("I1", n=2)]
        self.check(self.items(base + [verdict_event("I1", "ver1")]), "XC", "fail", "verifier ver1 of I1: started before")
        self.check(self.items(base + [verdict_event("I1", "ver2")]), "XC", "pass")

    def test_a_verifier_of_a_first_round_finding_has_no_lower_bound(self):
        self.agents(ver1=subagent_rows(start=EARLY))
        self.check(self.items([round_event(), finding_event("I1"), verdict_event("I1", "ver1")]), "XC", "pass")

    def test_a_start_time_that_cannot_be_read_is_unavailable_when_a_bound_applies(self):
        rows = subagent_rows(start=LATE)
        del rows[0]["timestamp"]
        self.agents(rev2=rows)
        events = [round_event(), round_event(2, reviewers=["rev2"])]
        self.check(self.items(events), "XC", "fail", "evidence unavailable: no readable start time")
        self.check(self.items([round_event(reviewers=["rev2"])]), "XC", "pass")

    def test_a_row_with_no_readable_time_does_not_move_the_end_of_the_run(self):
        rows = subagent_rows(run_seconds=61 * 60)
        del rows[-1]["timestamp"]
        self.agents(rev1=rows)
        self.check(self.items([round_event()]), "XC", "pass")
        rows = subagent_rows(run_seconds=61 * 60)
        rows.append({**rows[0], "type": "assistant", "message": {"model": "claude-sonnet-5-5", "content": [{"type": "text", "text": "x"}]}})
        del rows[-1]["timestamp"]
        self.agents(rev1=rows)
        self.check(self.items([round_event()]), "XC", "fail", "ran 61 minutes")

    def test_unreadable_transcripts_fail(self):
        os.unlink(os.path.join(self.runtime, "sessions.jsonl"))
        self.check(self.items([round_event()]), "XC", "fail", "evidence unavailable")


class TrackerOnlySubagentTest(LedgerChecksCase):
    """A subagent that the ledger names and that never touches the worktree (a plan-review reviewer that reads only the tracker)."""

    def test_a_sonnet_reviewer_passes_xc(self):
        self.agents(touching=False, rev2=subagent_rows())
        self.check(self.items([round_event(reviewers=["rev2"])]), "XC", "pass", "1 reviewers and verifiers checked")

    def test_a_sonnet_verifier_passes_s4_and_xc(self):
        self.agents(touching=False, ver9=subagent_rows())
        items = self.items([round_event(), finding_event("I1"), verdict_event("I1", "ver9")])
        self.check(items, "S4", "pass")
        self.check(items, "XC", "pass")

    def test_a_reviewer_that_is_not_sonnet_fails_xc_and_is_not_judged_by_s7(self):
        self.agents(touching=False, rev2=subagent_rows(model="claude-opus-5-5"))
        items = self.items([round_event(reviewers=["rev2"])])
        self.check(items, "XC", "fail", "reviewer rev2 of code-review correctness round 1: not a Sonnet subagent")
        self.check(items, "S7", "pass")

    def test_a_verifier_that_is_not_sonnet_fails_s4_and_xc(self):
        self.agents(touching=False, ver9=subagent_rows(model="claude-opus-5-5"))
        items = self.items([round_event(), finding_event("I1"), verdict_event("I1", "ver9")])
        self.check(items, "S4", "fail", "I1: no verdict by a Sonnet subagent")
        self.check(items, "XC", "fail", "verifier ver9 of I1: not a Sonnet subagent")

    def test_a_reviewer_that_started_before_the_previous_round_fails_xc(self):
        self.agents(touching=False, rev2=subagent_rows(start=EARLY))
        events = [round_event(), round_event(2, reviewers=["rev2"])]
        self.check(self.items(events), "XC", "fail", "reviewer rev2 of code-review correctness round 2: started before the previous round")

    def test_an_id_of_a_session_that_does_not_touch_the_worktree_fails_xc(self):
        self.register_session("elsewhere", [edit_row(os.path.join(self.root, "not-the-worktree.txt"), "t8", 3)],
                              subagents={"foreign": subagent_rows()}, touching=False)
        self.check(self.items([round_event(reviewers=["foreign"])]), "XC", "fail", "reviewer foreign of code-review correctness round 1: not a subagent of an audited transcript")

    def test_an_id_in_no_transcript_fails_xc(self):
        self.agents(touching=False, rev2=subagent_rows())
        self.check(self.items([round_event(reviewers=["ghost"])]), "XC", "fail", "reviewer ghost of code-review correctness round 1: not a subagent of an audited transcript")


class RecordItemsTest(LedgerChecksCase):
    def test_the_record_lists_the_new_items_in_order_and_a_passing_ledger_passes(self):
        result = self.record_with([round_event()])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([item["id"] for item in self.read_record(self.tip)["items"]],
                         ["S1", "S2", "S3", "S4", "S5", "S6", "XC", "S7", "S8", "S9", "S10", "S11", "L1", "L2", "L3", "L4", "L5", "L6"])
        self.assertEqual(result.stdout.decode().splitlines()[:11], ["S1 pass", "S2 pass", "S3 pass", "S4 pass", "S5 pass", "S6 pass", "XC pass", "S7 pass", "S8 pass", "S9 pass", "S10 pass"])

    def test_a_failed_ledger_item_fails_the_record(self):
        result = self.record_with([round_event(n) for n in range(1, 7)])
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.read_record(self.tip)["result"], "fail")

    def record_with(self, events):
        self.write_ledger("feature", events)
        return self.record()


if __name__ == "__main__":
    unittest.main()
