# Spec #1330 sections 3.6, 6, 6.3, 6.4, 6.5, 6.7, 6.9, 7.1, 7.2 and 10.5 for the events `audit-failed`, `cap-reached`, `cap-passed`,
# `tests-failed`, `tests-repeated` and `work-discarded` (ticket #1340), with the edge cases B17, B19, B24, B25, C44 and F29 of section 12.
import hashlib
import json
import os
import unittest

from helper_postmortem import ORIGIN, at, bash, date_ago, denied, failed, notice, queued, result, say, started, typed, use
from test_postmortem_events import EventCase

TEST = "python3 scripts/run-tests.py"


class WorkCase(EventCase):
    def declare(self, command=TEST):
        self.write(os.path.join(self.main, "CLAUDE.md"), f"### Test command\n\n```\n{command}\n```\n")
        self.git(self.main, "add", "CLAUDE.md")
        self.git(self.main, "commit", "-q", "-m", "declare")

    def runtime(self, name, content):
        folder = os.path.join(self.tmp, "claude-workflow-audit")
        os.makedirs(folder, mode=0o700, exist_ok=True)
        os.chmod(self.write(os.path.join(folder, name), content), 0o600)

    def ledger(self, events, branch="main"):
        name = hashlib.sha256(f"{ORIGIN}\n{branch}".encode()).hexdigest()
        self.runtime(f"ledger-{name}.jsonl", "".join(json.dumps(event) + "\n" for event in events))

    def record(self, seconds, items, branch="main", sha="a" * 40):
        self.runtime(f"{sha}.json", json.dumps({"sha": sha, "remote_url": ORIGIN, "branch": branch, "base": "main", "time": at(seconds),
                                                "items": items, "result": "fail"}))

    def gh(self, pulls=(), code=0):
        path = os.path.join(self.root, "bin", "gh")
        data = self.write(os.path.join(self.root, "gh.json"), json.dumps(list(pulls)))
        self.write(path, f"#!/bin/sh\ncat '{data}'\nexit {code}\n")

    def minutes(self, event, seconds):
        self.assertAlmostEqual(event["minutes"], seconds / 60, places=3)


# ---- audit-failed ----

CHECK = "python3 -I ~/.claude/hooks/workflow-audit/audit check --worktree /w/a --base main"
RECORD = "python3 -I ~/.claude/hooks/workflow-audit/audit record --worktree /w/a --base main --llm /tmp/l.json"
PRE = "python3 -I ~/.claude/hooks/workflow-audit/audit record --pre-dispatch --worktree /w/a --map 1 --llm /tmp/l.json"
FAIL = "S1 pass\nS2 fail\nL1 fail\nresult fail"
OK = "S1 pass\nresult pass"


class AuditFailedTest(WorkCase):
    def calls(self, *pairs):
        rows = [typed(0, "go")]
        for number, (command, text) in enumerate(pairs):
            rows += [bash(10 + number * 100, f"c{number}", command), failed(40 + number * 100, f"c{number}", text)]
        return rows

    def test_a_failed_check_is_an_event_with_its_items(self):
        data = self.run_events(self.calls((CHECK, FAIL)) + [say(100)])
        event = self.only(data, "audit-failed")
        self.minutes(event, 60)  # from the failed result (40 s) to the end of the transcript (100 s)
        self.assertEqual([group["label"] for group in data["groups"] if group["event"] == "audit-failed"], ["S2 L1"])

    def test_the_item_xc_is_a_failed_item(self):
        data = self.run_events(self.calls((CHECK, "S1 pass\nXC fail\nresult fail")))
        self.assertEqual([group["label"] for group in data["groups"] if group["event"] == "audit-failed"], ["XC"])

    def test_near_misses(self):
        for command, text in ((CHECK, OK), ("grep -c 'result fail' notes", FAIL), ("cat audit.txt", FAIL)):
            with self.subTest(command):
                self.assertEqual(self.events(self.run_events(self.calls((command, text))), "audit-failed"), [])

    def test_the_failed_calls_of_one_worktree_are_one_event_and_end_at_the_next_audit_call(self):
        data = self.run_events(self.calls((CHECK, FAIL), (RECORD, FAIL), (CHECK, OK)) + [say(400)])
        event = self.only(data, "audit-failed")
        self.minutes(event, 70 + 70)  # 40 s to 110 s and 140 s to 210 s

    def test_another_worktree_is_another_event(self):
        data = self.run_events(self.calls((CHECK, FAIL), (CHECK.replace("/w/a", "/w/b"), FAIL)))
        self.assertEqual(len(self.events(data, "audit-failed")), 2)

    def test_b17_a_check_before_a_pre_dispatch_record_is_no_event(self):
        data = self.run_events(self.calls((CHECK, FAIL), (PRE, OK)))
        self.assertEqual(self.events(data, "audit-failed"), [])
        data = self.run_events(self.calls((CHECK, FAIL), (PRE, FAIL)))
        self.assertEqual(self.only(data, "audit-failed")["row"], 5)  # only the record counts

    def test_b17_only_a_later_pre_dispatch_record_of_the_same_worktree_counts(self):
        for name, calls in (("another worktree", ((CHECK, FAIL), (PRE.replace("/w/a", "/w/b"), OK))),
                            ("before the check", ((PRE, OK), (CHECK, FAIL)))):
            with self.subTest(name):
                self.only(self.run_events(self.calls(*calls)), "audit-failed")

    def test_a_variable_in_the_worktree_path_is_read_from_the_folder_of_its_call(self):
        check = CHECK.replace("/w/a", '"$PWD"')
        pre = PRE.replace("/w/a", '"${PWD}"')
        data = self.run_events(self.calls((f"cd /w/a && {check}", FAIL), (f"cd /w/b && {check}", FAIL)))
        self.assertEqual(len(self.events(data, "audit-failed")), 2)
        self.only(self.run_events(self.calls((f"cd /w/a && {check}", FAIL), (f"cd /w/b && {pre}", OK))), "audit-failed")
        self.assertEqual(self.events(self.run_events(self.calls((CHECK, FAIL), (f"cd /w/a && {pre}", OK))), "audit-failed"), [])

    def test_a_worktree_path_that_the_text_does_not_give_is_its_own_path(self):
        check = CHECK.replace("/w/a", '"$W"')
        data = self.run_events(self.calls((check, FAIL), (check, FAIL)))
        self.assertEqual(len(self.events(data, "audit-failed")), 2)
        self.only(self.run_events(self.calls((check, FAIL), (PRE.replace("/w/a", '"$W"'), OK))), "audit-failed")

    def test_the_failed_calls_of_two_transcripts_are_two_events(self):
        self.subagent("s1", self.place(self.calls((CHECK, FAIL))))
        data = self.run_events(self.calls((CHECK, FAIL)))
        self.assertEqual(len(self.events(data, "audit-failed")), 2)

    def test_the_record_inside_the_tolerance_of_5_seconds_adds_its_evidence(self):
        items = [{"id": "S2", "result": "fail", "evidence": "no declared run TOKEN"}, {"id": "S1", "result": "pass", "evidence": "fine"}]
        for seconds, inside in ((5, True), (45, True), (4, False), (46, False)):
            with self.subTest(seconds):
                self.record(seconds, items)
                data = self.run_events(self.calls((RECORD, FAIL)))  # the call is at 10 s and its result at 40 s
                event = self.only(data, "audit-failed")
                self.assertEqual(event.get("evidence"), ["S2: no declared run TOKEN"] if inside else [])
                self.assertEqual("no declared run" in self.batches(), inside)

    def test_a_check_call_gets_no_evidence_of_a_record(self):
        self.record(30, [{"id": "S2", "result": "fail", "evidence": "no declared run"}])
        data = self.run_events(self.calls((CHECK, FAIL)))  # the record is inside the time of the check
        self.assertEqual(self.only(data, "audit-failed").get("evidence"), [])
        self.assertNotIn("no declared run", self.batches())

    def test_the_output_of_a_large_result_is_read_from_its_file(self):
        path = self.write(os.path.join(self.root, "output.txt"), FAIL + "\ncommand-failed\n")
        rows = [typed(0, "go"), bash(10, "c1", CHECK), result(40, "c1", data={"stdout": "S1 pass", "persistedOutputPath": path})]
        self.only(self.run_events(rows), "audit-failed")
        os.remove(path)
        data = self.run_events(rows)
        self.assertEqual(self.events(data, "audit-failed"), [])
        self.assertEqual(data["unknown_results"], 1)

    def test_an_output_file_that_cannot_be_read_refuses(self):
        rows = [typed(0, "go"), bash(10, "c1", CHECK), result(40, "c1", error=True, data={"persistedOutputPath": self.folder("dir")})]
        self.session("s1", self.place(rows))
        self.refused("an output file cannot be read", "--since", date_ago(30), "--out", self.out_folder())

    def test_only_the_item_lines_of_the_output_name_failed_items(self):
        text = "S1 fail\n  pytest fail\n  L2 fail\nresult fail\ndigest 9 bytes\n--- digest ---\ntool fail\nL3 fail"
        data = self.run_events(self.calls((CHECK, text)))
        self.assertEqual([group["label"] for group in data["groups"] if group["event"] == "audit-failed"], ["S1"])

    def test_two_audit_calls_in_one_bash_call_keep_their_worktrees(self):
        both = f"{CHECK}; {CHECK.replace('/w/a', '/w/b')}"
        for text in (f"{FAIL}\n{OK}", f"{OK}\n{FAIL}",
                     f"{FAIL}\ndigest 2 bytes\n--- digest ---\nxx\nS3 fail\nresult fail"):
            with self.subTest(text):
                data = self.run_events(self.calls((both, text), (CHECK, "S4 fail\nresult fail")))
                labels = sorted(group["label"] for group in data["groups"] if group["event"] == "audit-failed")
                # the later call of /w/a joins the event of /w/a
                expected = {f"{FAIL}\n{OK}": ["S2 L1 S4"], f"{OK}\n{FAIL}": ["S2 L1", "S4"]}.get(text, ["S2 L1 S4", "S3"])
                self.assertEqual(labels, expected)

    def test_a_result_that_no_call_of_the_command_can_be_given_to(self):
        other = CHECK.replace('/w/a', '/w/b')
        refused = "no branch to check\nS2 fail\nresult fail"  # one result for two calls
        for joint, events in (("; ", 2), ("\n", 2), (" && ", 1), (" &&\n", 1), (" \\\n && ", 1), (" && \\\n ", 1)):
            with self.subTest(joint):
                data = self.run_events(self.calls((f"{CHECK}{joint}{other}", refused), (CHECK, FAIL)))
                self.assertEqual(len(self.events(data, "audit-failed")), events)

    def test_a_denied_audit_call_is_no_event(self):
        rows = [typed(0, "go"), bash(10, "c1", CHECK), denied(20, "c1", "permission-rule", text=FAIL)]
        self.assertEqual(self.events(self.run_events(rows), "audit-failed"), [])

    def test_a_relative_worktree_follows_the_cd_before_it(self):
        relative = CHECK.replace("/w/a", ".")
        data = self.run_events(self.calls((f"cd /w/a && {relative}", FAIL), (f"cd /w/b && {relative}", FAIL)))
        self.assertEqual(len(self.events(data, "audit-failed")), 2)

    def test_the_evidence_is_masked(self):
        token = "ghp_" + "Ab3" * 12
        self.record(30, [{"id": "S2", "result": "fail", "evidence": f"saw {token}"}])
        data = self.run_events(self.calls((RECORD, FAIL)))
        self.assertNotIn(token, self.batches() + json.dumps(data["events"]))

    def test_a_secret_of_an_evidence_block_is_masked(self):
        value = "Synthetic" + "Value-12345"
        self.record(30, [{"id": "S2", "result": "fail", "evidence": f"password: |\n  {value}"}])
        data = self.run_events(self.calls((RECORD, FAIL)))
        self.assertNotIn(value, self.batches() + json.dumps(data["events"]))

    def test_a_redirection_is_not_the_worktree_of_an_audit_call(self):
        check = CHECK.replace("--worktree /w/a", "--worktree >log /w/a")
        data = self.run_events(self.calls((check, FAIL), (CHECK, OK)) + [say(400)])
        self.minutes(self.only(data, "audit-failed"), 70)  # the passed call of the same worktree ends it
        data = self.run_events(self.calls((CHECK.replace("audit check", "audit 2>&1 check"), FAIL)))
        self.only(data, "audit-failed")

    def test_a_background_audit_call_reads_the_output_of_its_notice(self):
        path = self.write(os.path.join(self.root, "output.txt"), FAIL + "\n")
        rows = [typed(0, "go"), bash(10, "c1", CHECK, run_in_background=True), started(11, "c1"),
                notice(40, "c1", output_file=path)]
        self.only(self.run_events(rows), "audit-failed")


# ---- cap-reached and cap-passed ----

def round_event(seconds, number, loop="code-review", phase="correctness", reviewers=None):
    return {"kind": "round", "time": at(seconds), "loop": loop, "phase": phase, "round": number,
            "reviewers": reviewers or [f"r{number}{phase[0]}"]}


def finding(number, ident, kind="Blocking", loop="code-review", phase="correctness", reason="breaks the rule here"):
    return {"kind": "finding", "time": at(1), "id": ident, "loop": loop, "phase": phase, "round": number, "loc": "a.py:1", "type": kind,
            "reason": reason}


def verdict(ident, outcome):
    return {"kind": "verdict", "time": at(1), "finding": ident, "verifier": "v1", "result": outcome}


def status(ident, value):
    return {"kind": "status", "time": at(1), "finding": ident, "status": value}


class CapTest(WorkCase):
    def review(self, rounds, extra=(), phase="correctness", loop="code-review", reviewers=True):
        """A ledger of `rounds` rounds at 100 s, 200 s, ... and a session whose main transcript waits at each of them."""
        events = []
        for number in range(1, rounds + 1):
            events.append(round_event(number * 100, number, loop, phase))
            events += [item for item in extra if item.get("round") == number]
        events += [item for item in extra if "round" not in item]
        self.ledger(events)
        rows = [typed(0, "go")] + [say(number * 100 - 10, f"round {number}") for number in range(1, rounds + 1)] + [say(1000)]
        self.session("s1", self.place(rows))
        if reviewers:
            for number in range(1, rounds + 1):
                self.subagent("s1", self.place([say(number * 100 + 5)]), agent=f"agent-r{number}{phase[0]}")

    def test_the_round_of_the_base_cap_with_a_confirmed_finding(self):
        self.review(7, [finding(5, "F1"), verdict("F1", "confirmed"), finding(6, "F2"), verdict("F2", "confirmed")])
        data = self.collected()
        event = self.only(data, "cap-reached")
        self.minutes(event, 200)  # from the round of the cap (500 s) to the last round of the phase (700 s)
        self.assertEqual((event["session"], event["row"]), ("s1", 6))  # the last row of the main transcript before 500 s
        group = next(group for group in data["groups"] if group["event"] == "cap-reached")
        self.assertEqual(group["label"], "code-review correctness")
        self.assertIn("finding F1 a.py:1: breaks the rule here", self.batches())
        self.minutes(self.only(data, "cap-passed"), 100)

    def test_a_secret_at_the_start_of_a_finding_reason_is_masked(self):
        values = ["Synthetic" + "Value-12345", "Synthetic" + "Value-67890"]
        reasons = [f"password: {values[0]}", f"- api_key: {values[1]}"]  # a ledger reason is one line
        self.review(5, [finding(5, f"F{number}", reason=reason) for number, reason in enumerate(reasons)]
                    + [verdict("F0", "confirmed")])
        data = self.collected()
        self.only(data, "cap-reached")
        self.assertIn("finding F1 ", self.batches())
        for value in values:
            self.assertNotIn(value, self.batches() + json.dumps(data["events"]))

    def test_the_cap_event_uses_the_main_transcript_that_holds_the_reviewers(self):
        self.review(7, [finding(5, "F1"), verdict("F1", "confirmed")])
        self.session("s1", self.place([say(1, "an older main of the same session")]), project="a-old")  # it sorts first
        event = self.only(self.collected(), "cap-reached")
        self.minutes(event, 200)
        self.assertEqual(event["row"], 6)

    def test_a_retired_round_is_still_a_round_of_its_number(self):
        retired = {"kind": "round-retire", "time": at(650), "loop": "code-review", "phase": "correctness", "round": 5, "by": 6}
        self.review(6)  # for the transcripts; the ledger follows, with the retire event after its later round
        rounds = [round_event(number * 100, number) for number in range(1, 7)]
        self.ledger(rounds[:5] + [finding(5, "F1"), verdict("F1", "confirmed"), rounds[5], retired])
        self.only(self.collected(), "cap-reached")

    def test_the_final_phase_has_its_own_base_cap(self):
        self.review(4, [finding(3, "F1", phase="final"), verdict("F1", "confirmed")], phase="final")
        data = self.collected()
        self.only(data, "cap-reached")
        self.only(data, "cap-passed")

    def test_a_round_below_the_cap_is_no_event(self):
        self.review(4, [finding(4, "F1"), verdict("F1", "confirmed")])
        data = self.collected()
        self.assertEqual(self.events(data, "cap-reached") + self.events(data, "cap-passed"), [])

    def test_a_cap_round_with_only_rejected_findings_is_no_cap_reached(self):
        self.review(5, [finding(5, "F1"), verdict("F1", "confirmed"), verdict("F1", "rejected"), finding(5, "F2", kind="Minor")])
        self.assertEqual(self.events(self.collected(), "cap-reached"), [])

    def test_a_code_review_finding_with_no_verdict_is_not_confirmed(self):
        self.review(5, [finding(5, "F1"), status("F1", "fixed")])
        self.assertEqual(self.events(self.collected(), "cap-reached"), [])

    def test_a_finding_of_another_phase_with_the_same_round_number_does_not_count(self):
        self.review(3, phase="final")  # for the transcripts of the final reviewers
        self.review(3)  # for those of the correctness reviewers and the main one; the ledger follows
        rounds = [round_event(number * 100, number, phase=phase) for phase in ("correctness", "final") for number in (1, 2, 3)]
        self.ledger(rounds + [finding(3, "F1"), verdict("F1", "confirmed")])
        self.assertEqual(self.events(self.collected(), "cap-reached"), [])

    def test_the_cap_minutes_end_at_the_last_round_of_their_phase(self):
        self.review(6, [finding(5, "F1"), verdict("F1", "confirmed")])
        rounds = [round_event(number * 100, number) for number in range(1, 7)]
        self.ledger(rounds + [round_event(900, 1, phase="final"), finding(5, "F1"), verdict("F1", "confirmed")])
        self.minutes(self.only(self.collected(), "cap-reached"), 100)  # from 500 s to 600 s

    def test_only_the_blocking_findings_of_the_cap_round_count(self):
        loop = "plan-review-3"  # a plan-review finding counts with no verdict
        self.review(5, [finding(4, "F1", loop=loop), finding(5, "M1", kind="Minor", loop=loop)], loop=loop)
        self.assertEqual(self.events(self.collected(), "cap-reached"), [])
        self.review(5, [finding(4, "F1", loop=loop), finding(5, "F2", loop=loop), finding(5, "M1", kind="Minor", loop=loop)], loop=loop)
        self.only(self.collected(), "cap-reached")
        self.assertIn("finding F2 ", self.batches())
        for other in ("finding F1 ", "finding M1 "):
            self.assertNotIn(other, self.batches())

    def test_a_plan_review_finding_is_confirmed_unless_rejected(self):
        for value, found in ((None, 1), ("fixed", 1), ("rejected", 0)):
            with self.subTest(value):
                loop = "plan-review-3"
                closed = [status("F1", value)] if value else []
                self.review(5, [finding(5, "F1", loop=loop), *closed], loop=loop)
                data = self.collected()
                self.assertEqual(len(self.events(data, "cap-reached")), found)
                self.assertEqual([group["label"] for group in data["groups"] if group["event"] == "cap-reached"],
                                 ["plan-review-3 correctness"] * found)  # the digits of a loop name are no mask

    def test_a_round_is_counted_only_in_the_run_that_holds_the_last_row_of_its_first_reviewer(self):
        self.review(5, [finding(5, "F1"), verdict("F1", "confirmed")])
        self.only(self.collected(), "cap-reached")  # the last row of the reviewer is at 505 s
        self.state(marker=at(504))
        self.only(self.collected(since=None), "cap-reached")
        self.state(marker=at(505))  # the next run: the round is not counted again
        self.assertEqual(self.events(self.collected(since=None), "cap-reached"), [])

    def test_the_first_reviewer_of_a_round_decides_its_run(self):
        self.review(4)
        events = [round_event(number * 100, number) for number in range(1, 5)]
        events += [round_event(500, 5, reviewers=["first", "second"]), finding(5, "F1"), verdict("F1", "confirmed")]
        self.ledger(events)
        self.subagent("s1", self.place([say(505)]), agent="agent-first")
        self.subagent("s1", self.place([say(705)]), agent="agent-second")
        self.state(marker=at(600))
        self.assertEqual(self.events(self.collected(since=None), "cap-reached"), [])
        self.state(marker=at(504))
        self.only(self.collected(since=None), "cap-reached")

    def test_a_missing_reviewer_transcript_is_counted(self):
        self.review(5, [finding(5, "F1"), verdict("F1", "confirmed")], reviewers=False)
        data = self.collected()
        self.assertEqual(self.events(data, "cap-reached"), [])
        self.assertEqual(data["rounds_without_transcript"], 5)
        self.assertEqual(self.output["rounds_without_transcript"], 5)

    def test_the_reviewers_of_a_running_session_are_left_for_later(self):
        self.review(5, [finding(5, "F1"), verdict("F1", "confirmed")])
        self.running("s1")
        data = self.collected()
        self.assertEqual((self.events(data, "cap-reached"), data["rounds_without_transcript"]), ([], 0))

    def test_a_round_with_many_findings_stays_in_a_batch_of_60_kb(self):
        many = [finding(5, f"F{number}", reason="é" * 480) for number in range(150)]
        self.review(5, many + [verdict("F1", "confirmed")])
        data = self.collected()
        for name in data["batches"]:
            self.assertLessEqual(os.path.getsize(os.path.join(self.out, name)), 60 * 1024)
        self.assertIn("finding F0 a.py:1", self.batches())
        self.assertIn("more lines are left out", self.batches())
        self.assertEqual(len(self.only(data, "cap-reached")["findings"]), 150)

    def test_the_findings_in_the_sample_are_masked(self):
        token = "ghp_" + "Ab3" * 12
        self.review(5, [finding(5, "F1", reason=f"leaks {token} here"), verdict("F1", "confirmed")])
        self.collected()
        self.assertNotIn(token, self.batches())


# ---- tests-failed and tests-repeated ----

class TestRunCase(WorkCase):
    def setUp(self):
        super().setUp()
        self.declare()

    def run_of(self, seconds, call, command=TEST, ok=True, **extra):
        end = result(seconds + 30, call) if ok else failed(seconds + 30, call)
        return [{**bash(seconds, call, command), **extra}, {**end, **extra}]

    def failed_runs(self, command, ok=False):
        data = self.run_events([typed(0, "go")] + self.run_of(10, "c1", command, ok=ok))
        return self.events(data, "tests-failed")

    def repeated(self, between=(), first=TEST, second=TEST, **more):
        rows = [typed(0, "go")] + self.run_of(10, "c1", first) + list(between) + self.run_of(200, "c2", second)
        return self.events(self.run_events(rows, **more), "tests-repeated")


class TestFailedTest(TestRunCase):
    def test_a_failed_run_and_a_passed_run(self):
        event, = self.failed_runs(TEST)
        self.minutes(event, 30)
        self.assertEqual(self.failed_runs(TEST, ok=True), [])

    def test_the_forms_of_a_run(self):
        audit = "python3 -I ~/.claude/hooks/workflow-audit/audit run-declared --worktree /w"
        for command in (f"cd {self.main} && {TEST}", f"cd {self.main} && git pull -q 2>&1 && {TEST}", "python3   scripts/run-tests.py",
                        f"{TEST} || echo command-failed", audit, f"cd {self.main} && {audit}", f"cd {self.main} &&\n{TEST}",
                        f"cd {self.main} &&\n  git pull &&\n  {TEST}", f"cd {self.main} &&\n{audit}"):
            with self.subTest(command):
                self.assertEqual(len(self.failed_runs(command)), 1)

    def test_what_is_no_run(self):
        for command in (f"{TEST} -v", f"{TEST} > log", f"{TEST} | tail -5", f"{TEST}; echo done", f"{TEST} && echo ok",
                        f"ls && {TEST}", f"git status; ls && {TEST}", f"git status\nls && {TEST}", f"ls\n{TEST}",
                        f"echo '{TEST}'", f"git log && echo {TEST}",
                        "python3 -I ~/.claude/hooks/workflow-audit/audit run-declared --worktree /w | tail"):
            with self.subTest(command):
                self.assertEqual(self.failed_runs(command), [])

    def test_a_shell_form_outside_the_list_does_not_stop_the_run(self):
        # spec 12, "shell forms of #1340": such a call can be missed or read wrong, the other calls still give their events
        forms = ("for f in a; do git -C $f reset --hard; done", f"if true; then {TEST}; fi", "cd <(ls) && git pull",
                 "cat <<< 'git commit' && git reset --hard $((1+2))", "git commit -m 'not closed", "f() { cd ${1:-x}; } && git pull")
        rows = [typed(0, "go")]
        for number, form in enumerate(forms):
            rows += self.run_of(10 + 40 * number, f"f{number}", form)
        data = self.run_events(rows + self.run_of(400, "c1", ok=False))
        self.assertEqual([event["row"] for event in self.events(data, "tests-failed")], [len(rows) + 1])  # the row of the last call

    def test_a_denied_run_is_no_run(self):
        data = self.run_events([typed(0, "go"), bash(10, "c1", TEST), denied(20, "c1", "permission-rule")])
        self.assertEqual(self.events(data, "tests-failed"), [])

    def test_a_redirection_before_the_worktree_of_run_declared_or_before_a_cd(self):
        audit = "python3 -I ~/.claude/hooks/workflow-audit/audit"
        for command in (f"{audit} run-declared --worktree 2>&1 /w", f"{audit} run-declared --worktree >log /w",
                        f"{audit} run-declared 2>&1 --worktree /w", f"2>&1 cd /w && {TEST}", f">log cd /w && {TEST}"):
            with self.subTest(command):
                self.only(self.run_events(self.run_of(10, "c1", command, ok=False)), "tests-failed")
        for command in (f"{audit} run-declared --worktree /w >log", f"{audit} run-declared --worktree /w 2>&1"):
            with self.subTest(command):
                self.assertEqual(self.events(self.run_events(self.run_of(10, "c1", command, ok=False)), "tests-failed"), [])

    def test_a_quoted_folder_that_starts_with_a_redirection_sign_is_the_folder(self):
        for quoted in ("'>old'", '">old"'):
            with self.subTest(quoted):
                run = f"cd {quoted} && {TEST}"  # the folder is inside the worktree of the row, the home folder is not
                rows = [typed(0, "go")] + self.run_of(10, "c1", run) + self.run_of(100, "c2", run)
                self.only(self.run_events(rows), "tests-repeated")

    def test_b19_a_background_run_has_its_own_duration(self):
        rows = [typed(0, "go"), bash(10, "c1", TEST, run_in_background=True), started(11, "c1"), say(12), typed(200, "status?"),
                say(210), notice(310, "c1", status="failed", code=1), say(320)]
        event = self.only(self.run_events(rows), "tests-failed")
        self.minutes(event, 300 - (200 - 12))  # the call to its notice, without the wait for the owner

    def test_a_git_step_with_a_redirection_separates_the_runs(self):
        for step in ("2>&1 git pull", "2>/dev/null git pull", "git 2>&1 pull", "git fetch && 2>&1 git pull"):
            with self.subTest(step):
                run = f"{step} && {TEST}"
                rows = [typed(0, "go")] + self.run_of(10, "c1", TEST) + self.run_of(100, "c2", run)
                self.assertEqual(self.events(self.run_events(rows), "tests-repeated"), [])

    def test_a_quote_inside_a_word_hides_no_run(self):
        for step in ('git -c core.x=">" pull', 'git log --format="%h;%s"', 'git commit -m"a && b"', "git commit -m'a|b'",
                     "git log --grep=a\\;b"):
            with self.subTest(step):
                rows = [typed(0, "go")] + self.run_of(10, "c1", f"{step} && {TEST}", ok=False)
                self.only(self.run_events(rows), "tests-failed")

    def test_a_folder_with_quotes_or_escapes_is_the_folder_of_the_run(self):
        for folder in ("\\>old", "a\\ b", 'a" b"', '"a b"/c'):
            with self.subTest(folder):
                run = f"cd {folder} && {TEST}"  # inside the worktree of the row
                rows = [typed(0, "go")] + self.run_of(10, "c1", run) + self.run_of(100, "c2", run)
                self.only(self.run_events(rows), "tests-repeated")

    def test_b19_a_background_run_with_no_notice_is_not_measured(self):
        rows = [typed(0, "go"), bash(10, "c1", TEST), result(20, "c1"), bash(100, "c2", TEST, run_in_background=True),
                started(101, "c2"), say(320)]
        event = self.only(self.run_events(rows), "tests-repeated")
        self.assertIsNone(event["minutes"])

    def test_c44_a_queued_input_inside_the_run_ends_no_waiting_time(self):
        rows = [typed(0, "go"), bash(10, "c1", TEST), queued(550, "also this"), failed(610, "c1")]
        data = self.run_events(rows)
        self.minutes(self.only(data, "tests-failed"), 600)
        self.assertEqual(data["waiting_minutes"], 0)

    def test_a_row_before_the_from_time_gives_no_event(self):
        rows = [typed(0, "go"), bash(10, "a", CHECK), failed(40, "a", FAIL)] + self.run_of(100, "t", ok=False)
        rows += [bash(200, "r", "git reset --hard"), result(210, "r"), say(600)]
        self.session("s1", self.place(rows))
        self.state(marker=at(500))
        data = self.collected(since=None)
        for kind in ("audit-failed", "tests-failed", "work-discarded"):
            with self.subTest(kind):
                self.assertEqual(self.events(data, kind), [])

    def test_no_declared_command_is_not_checked(self):
        self.write(os.path.join(self.main, "CLAUDE.md"), "no section\n")
        self.git(self.main, "commit", "-q", "-am", "remove")
        data = self.run_events([typed(0, "go")] + self.run_of(10, "c1", ok=False))
        self.assertEqual(self.events(data, "tests-failed"), [])
        self.assertEqual([item["event"] for item in data["not_checked"]], ["tests-failed", "tests-repeated"])
        self.assertIn("### Test command", data["not_checked"][0]["reason"])
        self.assertEqual(self.output["not_checked"], data["not_checked"])

    def test_the_reason_when_the_declared_command_is_not_known(self):
        data = self.run_events([typed(0, "go")])
        self.assertEqual(data["not_checked"], [])
        data = self.run_events([typed(0, "go")], branch=None)  # no branch, so no export call
        self.assertEqual({item["reason"] for item in data["not_checked"]}, {"the declared test command is not available"})

    def test_a_declared_command_means_both_are_checked(self):
        self.assertEqual(self.run_events([typed(0, "go")])["not_checked"], [])


class TestRepeatedTest(TestRunCase):
    def test_two_runs_with_nothing_between_them(self):
        event, = self.repeated()
        self.assertEqual(event["row"], 4)
        self.minutes(event, 30)

    def test_one_run_is_no_repeat(self):
        self.assertEqual(self.events(self.run_events([typed(0, "go")] + self.run_of(10, "c1")), "tests-repeated"), [])

    def test_b19_a_repeated_background_run_has_its_own_duration(self):
        rows = [typed(0, "go")] + self.run_of(10, "c1") + [bash(200, "c2", TEST, run_in_background=True), started(201, "c2"),
                                                           say(202), typed(400, "status?"), say(410), notice(500, "c2"), say(510)]
        event = self.only(self.run_events(rows), "tests-repeated")
        self.minutes(event, 300 - (400 - 202))

    def edit(self, path, name="Edit", ok=True):
        key = "notebook_path" if name == "NotebookEdit" else "file_path"
        return [use(100, "e1", name, {key: path}), result(101, "e1", error=not ok)]

    def test_an_edit_separates_two_runs(self):
        for name in ("Edit", "Write", "NotebookEdit"):
            with self.subTest(name):
                self.assertEqual(self.repeated(self.edit(os.path.join(self.main, "a.py"), name)), [])

    def test_edits_that_separate_nothing(self):
        self.assertEqual(len(self.repeated(self.edit(os.path.join(self.main, "a.py"), ok=False))), 1)
        self.assertEqual(len(self.repeated(self.edit(os.path.join(self.root, "elsewhere.py")))), 1)
        self.assertEqual(len(self.repeated(self.edit(os.path.join(self.linked, "a.py")))), 1)

    def diff(self, value):
        return [bash(100, "d1", "make gen"), result(101, "d1", data={"stdout": "", "bashEditDiff": value})]

    def test_the_edit_diff_of_a_bash_call(self):
        inside = os.path.join(self.main, "a.py")
        for value in ({"changedFiles": [inside]}, {"createdFiles": [inside]}, {"deletedFiles": [inside]},
                      {"files": [{"filePath": inside}]}, {"files": [], "unavailable": True}, {"files": [], "shared": True}):
            with self.subTest(value):
                self.assertEqual(self.repeated(self.diff(value)), [])
        for value in ({"changedFiles": [os.path.join(self.linked, "a.py")]}, {"files": []},
                      {"changedFiles": [os.path.join(self.root, "x")], "shared": True}):
            with self.subTest(value):
                self.assertEqual(len(self.repeated(self.diff(value))), 1)

    def test_the_result_of_a_run_separates_nothing(self):
        for data in ({"bashEditDiff": {"changedFiles": [os.path.join(self.main, "a.snap")]}}, {"gitOperation": {"commit": {}}}):
            with self.subTest(data=list(data)):
                first = [bash(10, "c1", TEST), result(40, "c1", data={"stdout": "", **data})]
                self.assertEqual(len(self.events(self.run_events([typed(0, "go")] + first + self.run_of(200, "c2")),
                                                 "tests-repeated")), 1)
                rows = [typed(0, "go")] + self.run_of(200, "c2")
                self.assertEqual(len(self.repeated_in(rows, s2=self.place([typed(1, "go")] + first))), 1)

    def repeated_in(self, rows, **more):
        return self.events(self.run_events(rows, **more), "tests-repeated")

    def test_a_diff_that_names_no_file_separates_the_runs_of_every_worktree(self):
        run = f"cd {self.linked} && {TEST}"
        for value, found in (({"files": [], "unavailable": True}, 0), ({"files": [], "shared": True}, 0), ({"files": []}, 1)):
            with self.subTest(value):
                self.assertEqual(len(self.repeated(self.diff(value), first=run, second=run)), found)

    def test_a_change_in_the_reply_of_a_run_is_ordered_by_its_call(self):
        operation = {"commit": {"sha": "abc", "kind": "committed"}}
        inside = os.path.join(self.main, "a.py")
        for change in (self.edit(inside), self.diff({"changedFiles": [inside]}), self.git_call("git pull"),
                       self.git_call("git commit -m x"), self.git_call("make release", operation=operation)):
            call, end = ({**row} for row in change)
            with self.subTest(change[0]):
                for seconds, found in ((200, 0), (10, 1)):  # in the reply of the second run, in the reply of the first one
                    first, second = self.run_of(10, "c1"), self.run_of(200, "c2")
                    reply = [{**call, "timestamp": at(seconds - 1)}, None, {**end, "timestamp": at(seconds + 1)}, None]
                    pair = second if seconds == 200 else first
                    reply[1], reply[3] = pair
                    rows = [typed(0, "go")] + (first + reply if seconds == 200 else reply + second)
                    self.assertEqual(len(self.repeated_in(rows)), found)

    def test_a_change_of_another_session_that_runs_while_a_run_starts_separates(self):
        for begin, end in ((5, 20), (190, 300), (5, 300)):
            with self.subTest((begin, end)):
                other = self.place([typed(1, "go"), bash(begin, "g1", "git pull"), result(end, "g1")])
                self.assertEqual(self.repeated(s2=other), [])

    def git_call(self, command, ok=True, operation=None, cwd=None):
        data = {"stdout": "", **({"gitOperation": operation} if operation else {})}
        end = result(101, "g1", data=data) if ok else failed(101, "g1")
        extra = {"cwd": cwd} if cwd else {}
        return [{**bash(100, "g1", command), **extra}, {**end, **extra}]

    def test_each_git_step_that_can_move_the_commit(self):
        for step in ("pull", "merge x", "rebase x", "reset HEAD~1", "checkout x", "switch x", "restore a", "cherry-pick x",
                     "revert x", "am p", "apply p", "stash"):
            with self.subTest(step):
                self.assertEqual(self.repeated(self.git_call(f"git {step}")), [])

    def test_git_calls_that_separate_nothing(self):
        for between in (self.git_call("git status"), self.git_call("git fetch"), self.git_call("git pull", ok=False),
                        self.git_call("git commit -m x", ok=False),
                        self.git_call("git pull", cwd=self.linked), self.git_call(f"git -C {self.linked} pull", cwd=self.linked),
                        self.git_call("git commit -m x", operation={"commit": {}}, cwd=self.linked)):
            with self.subTest(between[0]):
                self.assertEqual(len(self.repeated(between)), 1)

    def test_a_commit_separates(self):
        operation = {"commit": {"sha": "abc", "kind": "committed"}}
        for between in (self.git_call("make release", operation=operation),
                        self.git_call(f"git -C {self.main} commit -m x", operation=operation, cwd=self.linked),
                        self.git_call("git commit -m x", operation=operation)):
            with self.subTest(between[0]):
                self.assertEqual(self.repeated(between), [])

    def test_a_commit_behind_a_cd_into_another_worktree_separates_nothing(self):
        operation = {"commit": {"sha": "abc", "kind": "committed"}}
        for command in (f"cd {self.linked} && git commit -m x", "cd && git commit -m x",
                        f"git -C {self.trees} -C feat-linked commit -m x"):
            with self.subTest(command):
                cwd = self.linked if command.startswith("git -C") else None
                self.assertEqual(len(self.repeated(self.git_call(command, operation=operation, cwd=cwd))), 1)
        relative = f"git -C {self.root} -C repos/widget-main pull"
        self.assertEqual(self.repeated(self.git_call(relative, cwd=self.linked)), [])

    def test_a_run_behind_a_bare_cd_is_no_run_of_the_rows_worktree(self):
        for command in (f"cd && {TEST}", f"cd -- && {TEST}"):
            with self.subTest(command):
                self.assertEqual(self.repeated(first=command), [])

    def test_a_redirection_of_a_cd_is_not_its_folder(self):
        for redirection in (">/dev/null", "2>/dev/null", "> /dev/null", "2> /dev/null", "2>&1", "&>/dev/null"):
            with self.subTest(redirection):
                into = f"cd {self.linked} {redirection} && {TEST}"
                self.assertEqual(self.repeated(first=into), [])  # the first run is in the linked worktree, the second in main
                self.assertEqual(len(self.repeated(first=into, second=f"cd {self.linked} && {TEST}")), 1)
                self.assertEqual(len(self.repeated(self.git_call(f"cd {self.linked} {redirection} && git pull"))), 1)
        self.assertEqual(len(self.repeated(first=f"cd >/dev/null {self.main} && {TEST}")), 1)
        self.assertEqual(self.repeated(first=f"cd 2>/dev/null && {TEST}"), [])  # a bare cd

    def test_home_in_a_path_is_the_home_folder(self):
        linked = os.path.relpath(self.linked, self.home)
        for folder in (f'"$HOME/{linked}"', f"${{HOME}}/{linked}"):
            with self.subTest(folder):
                self.assertEqual(self.repeated(first=f"cd {folder} && {TEST}"), [])  # the first run is in the linked worktree
                into = f"cd {folder} && {TEST}"
                self.assertEqual(len(self.repeated(first=into, second=into)), 1)

    def test_a_folder_of_digits_before_a_redirection_is_a_folder(self):
        os.makedirs(os.path.join(self.main, "2026"))
        for redirection in (">/dev/null", "> /dev/null", "2>&1"):
            with self.subTest(redirection):
                run = f"cd 2026 {redirection} && {TEST}"  # inside the worktree of the row, the home folder is not
                self.assertEqual(len(self.repeated(first=run, second=run)), 1)

    def test_a_commit_behind_a_cd_with_no_known_folder_separates_the_runs(self):
        operation = {"commit": {"sha": "abc", "kind": "committed"}}
        for folder in ('"$WT"', '"$(git rev-parse --show-toplevel)"', "-"):
            for command, more in ((f"cd {folder} && git commit -m x", {"operation": operation}), (f"cd {folder} && git pull", {})):
                with self.subTest(command):
                    self.assertEqual(self.repeated(self.git_call(command, **more)), [])

    def test_a_change_outside_the_time_of_the_two_runs_separates_nothing(self):
        path = os.path.join(self.main, "a.py")
        for seconds in (1, 500):  # before the first run, after the second run
            with self.subTest(seconds):
                change = [use(seconds, "e1", "Edit", {"file_path": path}), result(seconds + 1, "e1")]
                rows = [typed(0, "go")] + self.run_of(10, "c1") + self.run_of(200, "c2")
                rows = rows[:1] + change + rows[1:] if seconds < 10 else rows + change
                self.assertEqual(len(self.events(self.run_events(rows), "tests-repeated")), 1)

    def test_b24_a_commit_step_with_no_git_operation(self):
        self.assertEqual(self.repeated(self.git_call("git commit -m x")), [])

    def test_the_folder_of_a_git_step_follows_a_cd(self):
        self.assertEqual(self.repeated(self.git_call(f"cd {self.main} && git pull", cwd=self.linked)), [])

    def test_the_folder_of_a_run_is_the_folder_of_its_last_cd(self):
        two = f"cd {self.linked} && cd {self.main} && {TEST}"
        self.assertEqual(len(self.repeated(first=two, second=f"cd {self.main} && {TEST}")), 1)
        self.assertEqual(self.repeated(first=two, second=f"cd {self.linked} && {TEST}"), [])

    def test_a_cd_inside_a_subshell_or_a_script_ends_there(self):
        other = self.linked
        for command in (f"(cd {other} && make) && git pull", f"x=$(cd {other} && ls) && git pull",
                        f"bash -c 'cd {other} && make' && git pull", f"( cd {other}; make ); git pull"):
            with self.subTest(command):
                self.assertEqual(self.repeated(self.git_call(command)), [])
        self.assertEqual(len(self.repeated(self.git_call(f"(cd {other} && git pull)"))), 1)

    def test_a_git_step_behind_a_wrapper(self):
        for command in ("timeout 600 git pull", "timeout -s KILL 60 git pull", "sudo -u dev git pull", "nice -n 5 git pull",
                        "git --config-env user.name=HOME pull", "git --attr-source HEAD pull"):
            with self.subTest(command):
                self.assertEqual(self.repeated(self.git_call(command)), [])
        for command in ("sudo grep git pull", "timeout 60 make git pull"):
            with self.subTest(command):
                self.assertEqual(len(self.repeated(self.git_call(command))), 1)

    def test_each_kind_of_change_of_another_session(self):
        operation = {"commit": {"sha": "abc", "kind": "committed"}}
        inside = os.path.join(self.main, "a.py")
        for change in (self.edit(inside, "Write"), self.edit(inside, "NotebookEdit"), self.diff({"changedFiles": [inside]}),
                       self.git_call("make release", operation=operation), self.git_call("git commit -m x"),
                       self.git_call("git pull")):
            with self.subTest(change[0]):
                self.assertEqual(self.repeated(s2=self.place([typed(90, "go")] + change)), [])

    def test_f29_a_git_step_before_the_command_separates_also_when_the_call_failed(self):
        rows = [typed(0, "go")] + self.run_of(10, "c1") + self.run_of(200, "c2", f"git pull && {TEST}", ok=False)
        data = self.run_events(rows)
        self.assertEqual(self.events(data, "tests-repeated"), [])
        self.only(data, "tests-failed")

    def test_a_change_in_another_session_of_the_run(self):
        other = self.place([typed(90, "go")] + self.edit(os.path.join(self.main, "a.py")))
        self.assertEqual(self.repeated(s2=other), [])
        run = self.place([typed(90, "go")] + self.run_of(100, "o1"))
        self.assertEqual(len(self.repeated(s2=run)), 2)  # the run of the other session is a run of the same worktree

    def test_a_session_that_started_in_a_subfolder_takes_no_change_from_its_worktree(self):
        folder = os.path.join(self.main, "sub")
        os.makedirs(folder)
        other = self.place([{**typed(1, "go"), "cwd": folder}])
        operation = {"commit": {"sha": "abc", "kind": "committed"}}
        for change in (self.edit(os.path.join(folder, "x.py")), self.diff({"changedFiles": [os.path.join(folder, "x.py")]}),
                       self.git_call("git commit -m x", operation=operation, cwd=folder), self.git_call("git pull", cwd=folder)):
            with self.subTest(change[0]):
                self.assertEqual(self.repeated(change, s2=other), [])
        self.assertEqual(self.repeated(second=f"git -C {folder} pull && {TEST}", s2=other), [])
        nested = os.path.join(self.main, "nested")
        self.git(self.main, "worktree", "add", "-q", "-b", "feat/nested", nested)
        self.assertEqual(len(self.repeated(self.edit(os.path.join(nested, "x.py")), s2=other)), 1)

    def test_the_folder_of_the_run_and_the_longest_path(self):
        nested = os.path.join(self.main, "nested")
        self.git(self.main, "worktree", "add", "-q", "-b", "feat/nested", nested)
        self.assertEqual(self.repeated(second=f"cd {nested} && {TEST}"), [])  # another worktree, inside the main checkout
        self.assertEqual(len(self.repeated(second=f"cd {self.main} && {TEST}")), 1)
        helper = "python3 -I ~/.claude/hooks/workflow-audit/audit run-declared --worktree "
        self.assertEqual(len(self.repeated(second=helper + self.main)), 1)
        self.assertEqual(self.repeated(second=helper + self.linked), [])
        self.assertEqual(self.repeated(self.edit(os.path.join(nested, "a.py")), second=TEST)[0]["row"], 6)

    def test_pwd_in_a_path_is_the_folder_of_the_shell(self):
        helper = "python3 -I ~/.claude/hooks/workflow-audit/audit run-declared --worktree "
        for word in ('"$PWD"', "$PWD", '"${PWD}"', "'$PWD'", "'${PWD}'"):
            with self.subTest(word):
                self.assertEqual(len(self.repeated(first=helper + word, second=helper + word)), 1)
        operation = {"commit": {"sha": "abc", "kind": "committed"}}
        self.assertEqual(self.repeated(self.git_call('cd "$PWD" && git commit -m x', operation=operation)), [])
        into = f"cd {self.linked} && {TEST}"  # `git -C x -C "$PWD"` is the folder of the shell, not one below x
        call = self.git_call(f'git -C {self.linked} -C "$PWD" pull')
        self.assertEqual(len(self.repeated(call, first=into, second=into)), 1)

    def test_the_start_folder_of_a_session_is_a_worktree(self):
        removed = os.path.join(self.trees, "removed")
        self.session("s1", [{"cwd": removed, "gitBranch": "main", **item} for item in [typed(0, "go")] + self.run_of(10, "c1") + self.run_of(200, "c2")])
        self.assertEqual(len(self.events(self.collected(), "tests-repeated")), 1)

    def test_a_first_run_before_the_from_time_gives_no_repeat(self):
        self.state(marker=at(100))  # FM32: a known limit
        self.session("s1", self.place([typed(0, "go")] + self.run_of(10, "c1") + self.run_of(200, "c2")))
        self.assertEqual(self.events(self.collected(since=None), "tests-repeated"), [])


# ---- work-discarded ----

def pull(number=7, branch="feat/gone", seconds=50, merged=None, title="A synthetic title", fork=False):
    return {"isCrossRepository": fork, "number": number, "title": title, "headRefName": branch, "closedAt": at(seconds), "mergedAt": merged,
            "url": f"https://github.com/acme-org/widget-app/pull/{number}"}


class WorkDiscardedTest(WorkCase):
    CLEANUP = "~/.claude/hooks/worktree-cleanup/cleanup"

    def discarded(self, rows, **more):
        return self.events(self.run_events(rows, **more), "work-discarded")

    def command(self, command, ok=True):
        return [typed(0, "go"), bash(100, "c1", command), result(110, "c1") if ok else failed(110, "c1")]

    def test_reset_hard_and_revert(self):
        for command in ("git reset --hard HEAD~1", f"git -C {self.main} revert abc"):
            with self.subTest(command):
                self.assertEqual(len(self.discarded(self.command(command))), 1)

    def test_near_misses(self):
        for command in ("git reset HEAD~1", "git reset --soft HEAD~1", "git revert --abort", "git revert --quit",
                        "echo git reset --hard",
                        f"{self.CLEANUP} /w/a", "cleanup --abandon /w/a"):
            with self.subTest(command):
                self.assertEqual(self.discarded(self.command(command)), [])

    def test_a_call_that_failed_or_was_denied_discards_nothing(self):
        self.assertEqual(self.discarded(self.command(f"{self.CLEANUP} --abandon /w/a", ok=False)), [])
        rows = [typed(0, "go"), bash(100, "c1", "git reset --hard"), denied(110, "c1", "permission-rule")]
        self.assertEqual(self.discarded(rows), [])

    def test_a_discard_before_the_failing_step_of_its_call_counts(self):
        for command in ("git reset --hard origin/main && make test", "git revert abc && make test",
                        f"{self.CLEANUP} --abandon /w/a; make test"):
            with self.subTest(command):
                self.assertEqual(len(self.discarded(self.command(command, ok=False))), 1)
        for command in ("git reset --hard nothing", "make x && git reset --hard", "git reset --hard x && echo done",
                        "git reset --hard x && echo a && printf b", "echo git reset --hard x && make test",
                        f"echo {self.CLEANUP} --abandon /w/a && make test"):
            with self.subTest(command):
                self.assertEqual(self.discarded(self.command(command, ok=False)), [])

    def test_a_failing_search_after_a_discard_is_the_failing_step(self):
        for command in ("git reset --hard x && grep -q TODO a.py", "git revert abc; rg TODO",
                        f"{self.CLEANUP} --abandon /w/a && which nothing && echo done"):
            with self.subTest(command):
                self.assertEqual(len(self.discarded(self.command(command, ok=False))), 1)

    def test_a_redirection_or_a_substitution_is_no_command_after_the_discard(self):
        for command in ("git reset --hard x 2>&1", "git reset --hard x >&2", "git reset --hard x &> log", "git reset --hard x >| log",
                        "git reset --hard x > log 2>&1", '(git reset --hard x) 2>&1', "{ git reset --hard x; }",
                        "if true; then git reset --hard x; fi", "for a in b; do git reset --hard x; done",
                        "git reset --hard $(git merge-base HEAD origin/main)", 'git reset --hard "$(cat ref)"',
                        "git revert `git log -1 --format=%h`", "git reset --hard x < <(cat ref)",
                        f'{self.CLEANUP} --abandon "$(git rev-parse --show-toplevel)"', 'git reset --hard x && echo "$(date)"'):
            with self.subTest(command):
                self.assertEqual(self.discarded(self.command(command, ok=False)), [])

    def test_a_redirection_hides_no_git_step_and_no_folder(self):
        for command in ("2>&1 git reset --hard x", ">log git revert abc", "git >log reset --hard x", "git -C >log /w reset --hard x",
                        "git -c 2>&1 a=b reset --hard x", "timeout 2>&1 60 git reset --hard x", ">log FOO=1 git reset --hard x",
                        "bash -c '>log git reset --hard x'"):
            with self.subTest(command):
                self.assertEqual(len(self.discarded(self.command(command))), 1)

    def test_a_quoted_redirection_sign_stays_a_word(self):
        for command in ("bash -c 'git reset --hard \">x\"'", "git -C '>x' reset --hard", "git commit -m '>' && git reset --hard"):
            with self.subTest(command):
                self.assertEqual(len(self.discarded(self.command(command))), 1)

    def test_a_command_that_cannot_be_split_still_gives_its_discard(self):
        broken = "echo $'a\\'b'"
        for command in (f"{broken} && git reset --hard", f"{broken}; git revert abc", f"{broken} && (git reset --hard)",
                        f"{broken} && if true; then git reset --hard; fi", f"{broken} && 2>&1 git reset --hard"):
            with self.subTest(command):
                self.assertEqual(len(self.discarded(self.command(command))), 1)

    def test_a_redirection_hides_no_orchestration_call(self):
        send = "orca-ide orchestration send --type "
        cases = ((f"{send}>log escalation", 1), (f"{send}worker_done --outcome 2>&1 failed", 1),
                 ("orca-ide 2>&1 orchestration worker-stop --dispatch d1", 1), ("orca-ide orchestration >log worker-abandon", 1),
                 (f'{send}escalation --subject 2>&1 "Worker handover: x"', 0), (f"{send}escalation --subject '>x'", 1))
        for command, events in cases:
            with self.subTest(command):
                self.assertEqual(len(self.events(self.run_events(self.command(command)), "worker-stopped")), events)

    def test_the_substitution_of_a_closing_word_is_not_the_failing_command(self):
        for command in ("while read r; do git reset --hard $r; done < <(cat refs)", "{ git reset --hard x; } > $(mktemp)",
                        "{ git reset --hard x; } 2> >(tee log)", "( git reset --hard x ) > $(mktemp)", "git reset --hard x 2>&1 > $(mktemp)",
                        "if true; then git reset --hard x; fi >> log.$(date +%s)"):
            with self.subTest(command):
                self.assertEqual(self.discarded(self.command(command, ok=False)), [])
        for command in ("git reset --hard x; x=$(false)", "git reset --hard x; x=$(false) 2>&1", "git reset --hard x; > $(mktemp)"):
            with self.subTest(command):
                self.assertEqual(len(self.discarded(self.command(command, ok=False))), 1)

    def test_a_quoted_redirection_sign_keeps_the_next_command(self):
        for command in ('echo "<patch>" | git reset --hard', "printf '->' | git revert HEAD", "echo \\> & git reset --hard"):
            with self.subTest(command):
                self.assertEqual(len(self.discarded(self.command(command))), 1)

    def test_a_discard_before_the_last_command_counts_with_redirections_and_substitutions(self):
        for command in ("git reset --hard x 2>&1 | tail -3", "git reset --hard x >&2 && make $(cat f)", "x=$(git reset --hard y) && make",
                        "make && x=$(git reset --hard y) && false", "git reset --hard x && (cd a && make test)",
                        'bash -c "git reset --hard x && make"'):
            with self.subTest(command):
                self.assertEqual(len(self.discarded(self.command(command, ok=False))), 1)

    def test_the_minutes_of_reset_hard_go_from_the_last_commit_with_rows_before_the_from_time(self):
        rows = [typed(0, "go"), bash(10, "a", "git commit -m x"), result(20, "a", data={"stdout": "", "gitOperation": {"commit": {}}}),
                say(200), bash(300, "b", "git reset --hard"), result(310, "b")]
        self.state(marker=at(250))
        self.session("s1", self.place(rows))
        event, = self.events(self.collected(since=None), "work-discarded")
        self.minutes(event, 280)

    def test_the_commit_of_b24_counts_and_a_commit_of_another_worktree_does_not(self):
        rows = [typed(0, "go"), bash(10, "a", "git commit -m x"), result(20, "a"),
                {**bash(50, "o", f"git -C {self.linked} commit -m y"), "cwd": self.linked}, result(60, "o"),
                bash(300, "b", "git reset --hard"), result(310, "b")]
        event, = self.discarded(rows)
        self.minutes(event, 280)

    def test_a_commit_in_the_reply_of_the_reset_is_the_last_commit(self):
        rows = [typed(0, "go"), bash(10, "a", "git commit -m x"), result(20, "a"), bash(300, "b", "git commit -m y"),
                bash(301, "c", "git reset --hard"), result(302, "b"), result(310, "c")]
        event, = self.discarded(rows)
        self.minutes(event, 0)

    def test_a_commit_before_the_reset_in_its_call_is_the_last_commit(self):
        cases = (("git commit -m y && git reset --hard", True, 0), ("git commit -m y; git reset --hard; false", False, 280),
                 ("git reset --hard x && git commit -m y", True, 280), (f"cd {self.linked} && git commit -m y && cd {self.main} && git reset --hard", True, 280))
        for command, ok, minutes in cases:
            with self.subTest(command):
                rows = [typed(0, "go"), bash(10, "a", "git commit -m x"), result(20, "a"), bash(300, "b", command),
                        result(310, "b") if ok else failed(310, "b")]
                event, = self.discarded(rows)
                self.minutes(event, minutes)

    def test_reset_hard_with_no_commit_and_revert_are_not_measured(self):
        for command in ("git reset --hard", "git revert abc"):
            with self.subTest(command):
                self.assertIsNone(self.discarded(self.command(command))[0]["minutes"])

    def test_a_wrapped_reset_hard(self):
        self.assertEqual(len(self.discarded(self.command("timeout 60 git reset --hard"))), 1)

    def test_a_redirection_before_the_cleanup_path_is_not_the_path(self):
        self.work_session("w1", os.path.join(self.trees, "gone"))
        for number, options in enumerate(("--abandon 2>&1", "--abandon >log", "--abandon > log", "2>/dev/null --abandon",
                                          "--closed-unmerged --base 2>&1 develop")):
            with self.subTest(options):
                self.state(marker=at(500), sessions={})
                command = f"{self.CLEANUP} {options} {self.trees}/gone"
                self.session("s1", self.place([typed(600, "go"), bash(610, f"c{number}", command), result(620, f"c{number}")]))
                event, = self.events(self.collected(since=None), "work-discarded")
                self.minutes(event, 90)

    def test_the_value_of_base_is_not_the_cleanup_path(self):
        self.work_session("w1", os.path.join(self.trees, "gone"))
        for number, options in enumerate(("--closed-unmerged --base develop", "--base develop --closed-unmerged")):
            with self.subTest(options):
                self.state(marker=at(500), sessions={})
                command = f"{self.CLEANUP} {options} {self.trees}/gone"
                self.session("s1", self.place([typed(600, "go"), bash(610, f"c{number}", command), result(620, f"c{number}")]))
                event, = self.events(self.collected(since=None), "work-discarded")
                self.minutes(event, 90)

    def test_home_in_the_cleanup_path_is_the_home_folder(self):
        gone = os.path.join(self.trees, "gone")
        self.work_session("w1", gone)
        self.state(marker=at(500), sessions={})
        command = f'{self.CLEANUP} --abandon "$HOME/{os.path.relpath(gone, self.home)}"'
        self.session("s1", self.place([typed(600, "go"), bash(610, "c1", command), result(620, "c1")]))
        event, = self.events(self.collected(since=None), "work-discarded")
        self.minutes(event, 90)

    def test_a_relative_cleanup_path_follows_the_cd_before_it(self):
        self.work_session("w1", os.path.join(self.trees, "gone"))
        for number, path in enumerate(("gone", '"$PWD/gone"')):
            with self.subTest(path):
                self.state(marker=at(500), sessions={})
                command = f"cd {self.trees} && {self.CLEANUP} --abandon {path}"
                self.session("s1", self.place([typed(600, "go"), bash(610, f"c{number}", command), result(620, f"c{number}")]))
                event, = self.events(self.collected(since=None), "work-discarded")
                self.minutes(event, 90)

    def test_the_branch_of_a_closed_pull_request_is_a_private_name(self):
        self.gh([pull(branch="feat/only-on-github")])
        self.assertIn("feat/only-on-github", self.run_events([say(0)])["private_names"])

    def test_the_branch_of_a_fork_is_no_branch_of_the_repo(self):
        self.gh([pull(branch="main", fork=True)])
        self.work_session("w1", self.main, branch="main")
        event = self.only(self.collected(), "work-discarded")
        self.assertIsNone(event["minutes"])

    def test_a_session_of_another_repo_adds_no_minutes_to_a_pull_request(self):
        foreign = os.path.join(self.trees, "foreign")
        self.init_repo(foreign)
        self.gh([pull()])
        self.work_session("x1", foreign)
        self.assertIsNone(self.only(self.run_events([say(0)]), "work-discarded")["minutes"])

    def work_session(self, name, folder, branch="feat/gone"):
        rows = [typed(0, "go"), say(30), typed(40, "more", origin="peer"), say(100)]
        self.session(name, [{"cwd": folder, "gitBranch": branch, **item} for item in rows])

    def test_the_minutes_of_a_cleanup_are_the_turns_of_the_sessions_of_the_worktree(self):
        gone = os.path.join(self.trees, "gone")
        self.work_session("w1", gone)
        self.work_session("w2", os.path.join(self.trees, "other"), branch="feat/other")
        self.work_session("w3", gone)
        self.running("w3")
        self.state(marker=at(500), sessions={})
        for flag in ("--closed-unmerged", "--abandon"):
            with self.subTest(flag):
                self.session("s1", self.place([typed(600, "go"), bash(610, "c1", f"{self.CLEANUP} {flag} {gone}"), result(620, "c1")]))
                event, = self.events(self.collected(since=None), "work-discarded")
                self.minutes(event, 90)  # 0 to 30 s and 40 to 100 s of w1, although all are before the from time
                self.assertEqual(len(event["spans"]), 1)

    def test_the_minutes_of_a_cleanup_hold_the_turns_of_the_subagents(self):
        gone = os.path.join(self.trees, "gone")
        self.work_session("w1", gone)  # 0 to 30 s and 40 to 100 s
        self.subagent("w1", self.place([{"cwd": gone, **item} for item in (typed(200, "go"), say(250))]))
        self.state(marker=at(500), sessions={})
        self.session("s1", self.place([typed(600, "go"), bash(610, "c1", f"{self.CLEANUP} --abandon {gone}"), result(620, "c1")]))
        event, = self.events(self.collected(since=None), "work-discarded")
        self.minutes(event, 140)

    def test_a_closed_pull_request(self):
        self.gh([pull(title="Drop token ghp_" + "Ab3" * 12)])
        self.work_session("w1", os.path.join(self.trees, "gone"))
        data = self.collected()
        event = self.only(data, "work-discarded")
        self.minutes(event, 90)
        self.assertEqual((event["session"], event["row"]), (None, None))
        self.assertEqual(event["pull_request"]["url"], "https://github.com/acme-org/widget-app/pull/7")
        self.assertEqual([group["label"] for group in data["groups"] if group["event"] == "work-discarded"], ["closed pull request"])
        text = self.batches()
        for part in ("number: 7", "title: Drop token", "branch: feat/gone", f"closed: {at(50)}",
                     "link: https://github.com/acme-org/widget-app/pull/7"):
            self.assertIn(part, text)
        self.assertNotIn("Ab3Ab3", text)
        self.assertIn("feat/gone", data["private_names"])

    def test_pull_requests_that_are_no_event(self):
        for item in (pull(seconds=-40 * 86400), pull(merged=at(50)), pull(seconds=10**6)):
            with self.subTest(item["closedAt"]):
                self.gh([item])
                self.assertEqual(self.events(self.run_events([say(0)]), "work-discarded"), [])

    def test_a_pull_request_closed_before_the_marker(self):
        self.gh([pull(seconds=50)])
        self.state(marker=at(60))
        self.assertEqual(self.events(self.collected(since=None), "work-discarded"), [])

    def test_the_branch_of_a_session_is_the_one_of_its_first_row_that_has_one(self):
        self.gh([pull()])
        rows = [typed(0, "go"), say(30, gitBranch="feat/first"), say(60, gitBranch="feat/gone")]
        self.session("w1", [{"cwd": self.main, **item} for item in rows])
        self.assertIsNone(self.only(self.collected(), "work-discarded")["minutes"])

    def test_a_full_page_of_pull_requests_is_not_available(self):
        self.gh([pull(number) for number in range(1000)])
        data = self.run_events([say(0)])
        self.assertIn("not complete", self.unavailable(data)[0]["reason"])
        self.assertEqual(data["events"], [])

    def test_a_pull_request_with_no_session_is_not_measured(self):
        self.gh([pull()])
        self.assertIsNone(self.only(self.run_events([say(0)]), "work-discarded")["minutes"])

    def unavailable(self, data):
        return [item for item in data["unavailable"] if item["source"] == "pull requests"]

    def test_a_failed_gh_call_names_the_source_and_the_run_goes_on(self):
        for code, pulls in ((1, []), (0, [{"number": 1}])):
            with self.subTest(code):
                self.gh(pulls, code)
                data = self.run_events([say(0)])
                self.assertEqual(len(self.unavailable(data)), 1)
                self.assertEqual(self.ids(data["sessions"]["read"]), ["s1"])

    def test_a_repo_that_is_not_on_github(self):
        self.git(self.main, "remote", "set-url", "origin", "https://git.invalid/acme/widget.git")
        self.gh([pull()])
        data = self.run_events([say(0)])
        self.assertIn("not on GitHub", self.unavailable(data)[0]["reason"])
        self.assertEqual(data["events"], [])


if __name__ == "__main__":
    unittest.main()
