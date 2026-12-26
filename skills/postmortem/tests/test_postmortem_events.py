# Spec #1330 sections 6, 6.1, 6.2, 6.7, 6.10, 6.11 and 7.1 to 7.4 for the events `call-denied`, `command-repeated`, `worker-stopped`
# and `owner-input` (ticket #1339), with the edge cases B18, B19, B23, B26, C44 and C45 of section 12.
import json
import os
import resource
import shutil
import subprocess
import sys
import unittest

from helper_postmortem import (SCRIPT, SKILL, PostmortemCase, at, bash, date_ago, denied, failed, message, notice, notice_text, queued, result, say, started,
                               typed, use)

WORKER_PREAMBLE = "You are a dispatched worker. Report with --dispatch-id ctx_1."
SUCCESSOR_WITH_HANDLE = ("Read /tmp/h.md and follow it. You are the successor of Orca terminal term_1. "
                         "Close that terminal only after your takeover is done.")
SUCCESSOR_WITHOUT_HANDLE = ("Read /tmp/h.md and follow it. The session you replace did not run in an Orca terminal. "
                            "When your takeover is done, tell the user to close the old session.")
SUCCESSOR_WORKER = "You are a worker successor. Wait. An Orca dispatch arrives soon. When it does, read /tmp/h.md before you act on it."
TOKEN = "ghp_" + "Ab3" * 12
SECRET_PARTS = [TOKEN[start:start + 6] for start in range(0, len(TOKEN) - 5)]


class EventCase(PostmortemCase):
    def run_events(self, rows, session="s1", branch="main", **more):
        """Writes one session (and the sessions of `more`) and collects. Each row gets the cwd of the main checkout and a branch."""
        for name, items in {session: rows, **more}.items():
            self.session(name, self.place(items, branch))
        return self.collected()

    def place(self, rows, branch="main"):
        placed = []
        for item in rows:
            if not isinstance(item, str):
                item = {"cwd": self.main, **item}
                if branch is not None:
                    item.setdefault("gitBranch", branch)
            placed.append(item)
        return placed

    def collected(self, since=30):
        data = self.collect(since=since)
        self.out = os.path.join(self.root, f"out{self.count}")
        return data

    def events(self, data, kind):
        return [event for event in data["events"] if event["event"] == kind]

    def only(self, data, kind):
        found = self.events(data, kind)
        self.assertEqual(len(found), 1, data["events"])
        return found[0]

    def batches(self):
        texts = []
        for name in sorted(os.listdir(self.out)):
            if name != "run.json":
                with open(os.path.join(self.out, name), encoding="utf-8") as handle:
                    texts.append(handle.read())
        return "\n".join(texts)


class DeniedCallTest(EventCase):
    def denial(self, kind, name="Bash", tool_input=None):
        return [typed(0, "go"), use(10, "c1", name, tool_input or {"command": "git push"}), denied(20, "c1", kind), say(80)]

    def test_each_denial_kind_of_the_row(self):
        for kind in ("permission-rule", "automode-blocked", "automode-unavailable"):
            with self.subTest(kind):
                data = self.run_events(self.denial(kind))
                event = self.only(data, "call-denied")
                self.assertEqual((event["session"], event["row"], event["minutes"]), ("s1", 3, round(70 / 60, 4)))

    def test_the_kinds_that_are_left_out(self):
        for kind in ("user-rejected", "interrupted", "cancelled"):
            with self.subTest(kind):
                self.assertEqual(self.events(self.run_events(self.denial(kind)), "call-denied"), [])

    def test_a_denied_call_of_another_tool(self):
        data = self.run_events(self.denial("permission-rule", "Edit", {"file_path": "/etc/x", "old_string": "a", "new_string": "b"}))
        self.only(data, "call-denied")

    def test_a_denied_call_is_no_failed_call(self):
        rows = [typed(0, "go")]
        for number in range(3):
            rows += [bash(10 + number * 10, f"c{number}", "make x"), denied(15 + number * 10, f"c{number}", "permission-rule")]
        data = self.run_events(rows)
        self.assertEqual(self.events(data, "command-repeated"), [])
        self.assertEqual(len(self.events(data, "call-denied")), 3)

    def test_no_reply_after_the_denial_is_not_measured(self):
        data = self.run_events(self.denial("permission-rule")[:-1])
        self.assertIsNone(self.only(data, "call-denied")["minutes"])

    def test_a_denial_before_the_from_time_is_no_event(self):
        self.state(marker=at(100))
        for item in [self.denial("permission-rule") + [typed(200, "more")]]:
            self.session("s1", self.place(item))
        self.assertEqual(self.events(self.collected(since=None), "call-denied"), [])


class RepeatedCommandTest(EventCase):
    def runs(self, count, commands=None, results=failed):
        rows = [typed(0, "go")]
        for number in range(count):
            command = commands[number] if commands else "make build"
            rows += [bash(10 + number * 60, f"c{number}", command), results(40 + number * 60, f"c{number}")]
        return rows

    def test_three_failures_are_one_event_with_their_minutes(self):
        event = self.only(self.run_events(self.runs(4)), "command-repeated")
        self.assertEqual((event["row"], event["minutes"]), (9, 3.5))  # from the first call (10 s) to the last failed result (220 s)

    def test_two_failures_are_no_event(self):
        self.assertEqual(self.events(self.run_events(self.runs(2)), "command-repeated"), [])

    def test_two_failures_and_a_success_are_no_event(self):
        rows = self.runs(2) + [bash(200, "ok", "make build"), result(210, "ok")]
        self.assertEqual(self.events(self.run_events(rows), "command-repeated"), [])

    def test_commands_are_compared_without_white_space_and_suffix(self):
        commands = ["make  build", "make build || echo command-failed", "  make\n build  "]
        self.only(self.run_events(self.runs(3, commands)), "command-repeated")

    def test_another_command_does_not_count(self):
        self.assertEqual(self.events(self.run_events(self.runs(3, ["make a", "make b", "make a"])), "command-repeated"), [])

    def test_the_error_flag_fails_a_call(self):
        self.only(self.run_events(self.runs(3, results=lambda seconds, call: result(seconds, call, "boom", error=True))),
                  "command-repeated")

    def test_the_words_command_failed_elsewhere_do_not_fail_a_call(self):
        rows = self.runs(3, results=lambda seconds, call: result(seconds, call, "command-failed\nall good"))
        self.assertEqual(self.events(self.run_events(rows), "command-repeated"), [])

    def test_failures_before_the_from_time_do_not_count(self):
        self.state(marker=at(50))
        self.session("s1", self.place(self.runs(3)))
        self.assertEqual(self.events(self.collected(since=None), "command-repeated"), [])

    def test_each_transcript_counts_alone(self):
        self.session("s1", self.place(self.runs(2)))
        self.subagent("s1", self.place(self.runs(2)))
        self.assertEqual(self.events(self.collected(), "command-repeated"), [])

    def test_a_subagent_transcript_is_read(self):
        self.session("s1", self.place([typed(0, "go")]))
        rows = self.runs(3)
        rows[0] = message(0, "user", "brief")  # a subagent brief has no origin
        self.subagent("s1", self.place(rows))
        self.only(self.collected(), "command-repeated")


class LargeOutputTest(EventCase):
    def runs(self, path):
        rows = [typed(0, "go")]
        for number in range(3):
            data = {"stdout": "start of a long output", "stderr": "", "persistedOutputPath": path, "persistedOutputSize": 99999}
            rows += [bash(10 + number * 10, f"c{number}", "make build"), result(15 + number * 10, f"c{number}", "start", data=data)]
        return rows

    def test_the_output_is_read_from_its_file(self):
        path = self.write(os.path.join(self.root, "out.txt"), "x\n" * 5000 + "command-failed\n")
        data = self.run_events(self.runs(path))
        self.only(data, "command-repeated")
        self.assertEqual(data["unknown_results"], 0)

    def test_a_successful_large_output(self):
        path = self.write(os.path.join(self.root, "out.txt"), "command-failed\n" + "x\n" * 5000)
        self.assertEqual(self.events(self.run_events(self.runs(path)), "command-repeated"), [])

    def test_a_missing_file_is_not_failed_and_is_counted(self):
        data = self.run_events(self.runs(os.path.join(self.root, "gone.txt")))
        self.assertEqual(self.events(data, "command-repeated"), [])
        self.assertEqual(data["unknown_results"], 3)
        self.assertEqual(self.output["unknown_results"], 3)

    def test_a_file_that_cannot_be_read_refuses(self):
        path = self.folder("a-folder-as-output")
        self.session("s1", self.place(self.runs(path)))
        self.refused("output file cannot be read", "--out", self.out_folder(), "--since", "2000-01-01")


class BackgroundCommandTest(EventCase):
    def runs(self, ending):
        rows = [typed(0, "go")]
        for number in range(3):
            start = 100 * number + 10
            rows += [bash(start, f"c{number}", "make build", run_in_background=True), started(start + 1, f"c{number}"),
                     say(start + 2), ending(start + 70, f"c{number}")]
        return rows

    def test_a_failed_notice_fails_the_call_and_b19_minutes_go_to_the_notice(self):
        data = self.run_events(self.runs(lambda seconds, call: notice(seconds, call, status="failed", code=1)))
        event = self.only(data, "command-repeated")
        self.assertEqual(event["minutes"], 4.5)  # 10 s to 280 s: the call to the notice of the last run
        self.assertEqual(event["row"], 13)

    def test_a_queued_notice_fails_the_call(self):
        ending = lambda seconds, call: queued(seconds, notice_text(call, status="failed", code=1), "task-notification", "task-notification")
        self.only(self.run_events(self.runs(ending)), "command-repeated")

    def test_a_completed_notice(self):
        self.assertEqual(self.events(self.run_events(self.runs(lambda seconds, call: notice(seconds, call))), "command-repeated"), [])

    def test_a_quoted_notice_in_a_report_fails_nothing(self):
        ending = lambda seconds, call: typed(seconds, "report: " + notice_text(call, status="failed", code=1), origin="peer")
        self.assertEqual(self.events(self.run_events(self.runs(ending)), "command-repeated"), [])

    def test_a_call_that_moved_to_the_background_reads_its_output_file(self):
        path = self.write(os.path.join(self.root, "task.output"), "x\ncommand-failed\n")
        rows = [typed(0, "go")]
        for number in range(3):
            start = 100 * number + 10
            rows += [bash(start, f"c{number}", "make build"), started(start + 1, f"c{number}", timedOutAfterMs=1),
                     notice(start + 70, f"c{number}", output_file=path)]
        self.only(self.run_events(rows), "command-repeated")


class WorkerStoppedTest(EventCase):
    def call(self, command, extra=()):
        return [typed(0, "go"), *extra, bash(10, "c1", command), result(20, "c1")]

    def found(self, command, extra=()):
        return self.events(self.run_events(self.call(command, extra)), "worker-stopped")

    def test_each_call_of_the_row_and_b18(self):
        for command in ("orca orchestration worker-stop --dispatch ctx_1 --json",
                        "orca-ide orchestration worker-abandon --dispatch ctx_1",
                        "orca-dev orchestration worker-start --retry-of ctx_1 --task task_1",
                        "orca-ide orchestration worker-start --retry-of=ctx_1 --task task_1",
                        "cd /tmp && timeout 60 /usr/bin/orca-ide orchestration worker-stop --dispatch ctx_1",
                        "orca-ide orchestration send --type escalation --subject 'Blocked: no access' --body x",
                        "orca-ide orchestration send --type=escalation --subject Blocked",
                        "orca-ide orchestration send --type worker_done --subject x --outcome failed",
                        "orca-ide orchestration send --type worker_done \\\n  --body 'a\nb' --outcome=failed"):
            with self.subTest(command):
                found = self.found(command)
                self.assertEqual(len(found), 1)
                self.assertEqual((found[0]["row"], found[0]["minutes"]), (2, None))

    def test_the_near_misses(self):
        for command in ("orca-ide orchestration worker-start --task task_1 --spec x",
                        "orca-ide orchestration send --type worker_done --subject x --outcome succeeded",
                        "orca-ide orchestration send --type status --subject 'worker-stop escalation'",
                        "grep -r 'orca orchestration worker-stop' docs",
                        "echo orca orchestration worker-stop",
                        "LC_ALL=C echo orca orchestration worker-stop",
                        "if true; then echo orca orchestration worker-stop; fi",
                        "orca-ide orchestration worker-show --dispatch ctx_1",
                        "orca-ide orchestration send --type escalation --subject 'Worker handover: successor term_2'"):
            with self.subTest(command):
                self.assertEqual(self.found(command), [])

    def test_a_denied_call_stops_no_worker(self):
        rows = [typed(0, "go"), bash(10, "c1", "orca orchestration worker-stop --dispatch ctx_1"), denied(20, "c1", "permission-rule")]
        self.assertEqual(self.events(self.run_events(rows), "worker-stopped"), [])

    def test_a_context_handover_is_no_event(self):
        handover = [result(5, "c0", "Worker handover: successor term_2 of dispatch ctx_1")]
        for command in ("orca orchestration worker-stop --dispatch ctx_1", "orca orchestration worker-abandon --dispatch=ctx_1",
                        "orca orchestration worker-start --retry-of ctx_1 --task t"):
            with self.subTest(command):
                self.assertEqual(self.found(command, handover), [])

    def test_the_handover_row_of_another_session(self):
        data = self.run_events(self.call("orca orchestration worker-stop --dispatch ctx_1"),
                               other=[typed(5, "Worker handover: dispatch ctx_1", origin="peer")])
        self.assertEqual(self.events(data, "worker-stopped"), [])

    def test_a_handover_text_of_another_dispatch_or_later_or_apart(self):
        for extra in ([result(5, "c0", "Worker handover: dispatch ctx_2")],
                      [result(30, "c0", "Worker handover: dispatch ctx_1")],
                      [result(4, "c0", "Worker handover: successor term_2"), result(5, "c9", "dispatch ctx_1")]):
            with self.subTest(extra):
                self.assertEqual(len(self.found("orca orchestration worker-stop --dispatch ctx_1", extra)), 1)


class OwnerInputTest(EventCase):
    def test_a_first_input_has_0_minutes(self):
        event = self.only(self.run_events([typed(0, "use tabs"), say(60)]), "owner-input")
        self.assertEqual((event["row"], event["minutes"]), (1, 0))

    def test_the_minutes_are_those_of_the_turn_before(self):
        data = self.run_events([typed(0, "go"), say(120), typed(1000, "no, not that"), say(1010)])
        self.assertEqual([event["minutes"] for event in self.events(data, "owner-input")], [0, 2.0])

    def test_a_queued_input(self):
        data = self.run_events([typed(0, "go"), say(60), queued(90, "stop that"), say(200)])
        self.assertEqual([event["minutes"] for event in self.events(data, "owner-input")], [0, 1.5])

    def test_inputs_of_others_are_no_event(self):
        rows = [typed(0, "report", origin="peer"), typed(10, "<task-notification>x", origin="task-notification"),
                message(20, "user", "<bash-input>ls</bash-input>"), queued(30, "mail", origin="peer")]
        self.assertEqual(self.events(self.run_events(rows), "owner-input"), [])

    def test_a_subagent_brief_with_origin_human_is_no_owner_input(self):
        self.session("s1", self.place([typed(0, "go", origin="peer")]))
        self.subagent("s1", self.place([typed(5, "brief")]))
        self.assertEqual(self.events(self.collected(), "owner-input"), [])

    def test_a_rejected_and_an_interrupted_call(self):
        for kind in ("user-rejected", "interrupted"):
            with self.subTest(kind):
                data = self.run_events([typed(0, "go", origin="peer"), bash(60, "c1", "make x"), denied(600, "c1", kind)])
                event = self.only(data, "owner-input")
                # A rejection is an answer: the wait for it is the owner's. An interrupted call ran.
                self.assertEqual((event["row"], event["minutes"]), (3, 1.0 if kind == "user-rejected" else 10.0))
                self.assertEqual(data["waiting_minutes"], 9.0 if kind == "user-rejected" else 0)

    def asked(self, answer, options=("Alpha (Recommended)", "Beta"), multi=False):
        questions = [{"question": "Which?", "header": "h", "multiSelect": multi, "options": [{"label": label} for label in options]}]
        data = {"questions": questions, "answers": {"Which?": answer}}
        return [typed(0, "go", origin="peer"), use(60, "q1", "AskUserQuestion", {"questions": questions}),
                result(360, "q1", "answered", data=data), say(370)]

    def test_an_answer_that_is_not_the_recommended_option(self):
        for answer in ("Beta", "my own words", "Alpha (Recommended), Beta"):
            with self.subTest(answer):
                data = self.run_events(self.asked(answer))
                event = self.only(data, "owner-input")
                self.assertEqual((event["row"], event["minutes"]), (3, 1.0))
                self.assertEqual(data["waiting_minutes"], 5.0)

    def test_an_accepted_recommended_answer(self):
        data = self.run_events(self.asked("Alpha (Recommended)"))
        self.assertEqual(self.events(data, "owner-input"), [])
        self.assertEqual(data["waiting_minutes"], 5.0)

    def test_the_recommended_options_of_a_multi_select(self):
        options = ("Alpha (Recommended)", "Beta (recommended)", "Gamma")
        data = self.run_events(self.asked("Alpha (Recommended), Beta (recommended)", options, multi=True))
        self.assertEqual(self.events(data, "owner-input"), [])

    def test_a_question_with_no_recommended_option(self):
        self.assertEqual(self.events(self.run_events(self.asked("Beta", ("Alpha", "Beta"))), "owner-input"), [])

    def test_waiting_and_idle_time(self):
        rows = [typed(0, "go"), say(60), typed(660, "answer to you"), say(720),
                typed(1000, "from another session", origin="peer"), say(1060), typed(1360, "owner again"), say(1370)]
        self.assertEqual(self.run_events(rows)["waiting_minutes"], 15.0)  # 600 s and 300 s; the 280 s before the peer input are idle

    def test_c44_a_queued_input_starts_no_turn(self):
        rows = [typed(0, "go"), bash(10, "c1", "make test"), queued(550, "also this"), failed(610, "c1")]
        self.assertEqual(self.run_events(rows)["waiting_minutes"], 0)

    def test_b23_a_mail_notice_is_no_input_of_the_owner(self):
        one = "You have 1 orchestration message. Run `orca orchestration check --terminal term_1`."
        for text in (one, one + "\n\r\n" + one,
                     "You have 2 orchestration messages. Run `orca-ide orchestration check --run run_1 --terminal term_1`.",
                     "You have 3 orchestration messages. Run orca-dev orchestration check."):
            with self.subTest(text):
                data = self.run_events([typed(0, "go", origin="peer"), say(60), typed(600, text), say(610)])
                self.assertEqual(self.events(data, "owner-input"), [])
                self.assertEqual(data["waiting_minutes"], 0)

    def test_a_mail_notice_with_own_words_is_an_input(self):
        text = "You have 1 orchestration message. Run `orca orchestration check`.\nThe replies are there, continue."
        self.only(self.run_events([typed(0, text)]), "owner-input")

    def test_a_successor_prompt_is_no_input_of_the_owner(self):
        for text in (SUCCESSOR_WITH_HANDLE, SUCCESSOR_WITHOUT_HANDLE, SUCCESSOR_WORKER):
            with self.subTest(text):
                data = self.run_events([say(0), typed(600, text), say(610)])
                self.assertEqual(self.events(data, "owner-input"), [])
                self.assertEqual(data["waiting_minutes"], 0)

    def test_a_part_of_a_successor_prompt_is_an_input(self):
        self.only(self.run_events([typed(0, "You are the successor of Orca terminal term_1.")]), "owner-input")


class WorkerSessionTest(EventCase):
    def test_a_dispatch_prompt_and_the_later_inputs_are_no_owner_input(self):
        data = self.run_events([typed(0, WORKER_PREAMBLE), say(60), typed(600, "coordinator text"), queued(610, "more"), say(620)])
        self.assertEqual(self.events(data, "owner-input"), [])
        self.assertEqual(data["waiting_minutes"], 0)

    def test_a_preamble_with_no_origin_makes_a_worker_session(self):
        rows = [message(0, "user", WORKER_PREAMBLE, promptSource="sdk"), typed(10, "coordinator text")]
        self.assertEqual(self.events(self.run_events(rows), "owner-input"), [])

    def test_one_marker_alone_makes_no_worker_session(self):
        self.only(self.run_events([typed(0, "You are a dispatched worker")]), "owner-input")

    def test_a_quote_of_the_markers_makes_no_worker_session(self):
        quoted = "the report says: " + WORKER_PREAMBLE
        for row in (typed(5, quoted, origin="peer"), typed(5, quoted, origin="task-notification"),
                    queued(5, quoted, origin="peer"), result(5, "c0", quoted), say(5, quoted)):
            with self.subTest(row):
                self.only(self.run_events([typed(0, "go"), row]), "owner-input")

    def test_a_subagent_brief_with_the_markers_makes_no_worker_session(self):
        self.session("s1", self.place([typed(0, "go")]))
        self.subagent("s1", self.place([message(5, "user", WORKER_PREAMBLE)]))
        self.only(self.collected(), "owner-input")

    def test_an_owner_answer_and_a_rejection_in_a_worker_session_stay(self):
        data = self.run_events([typed(0, WORKER_PREAMBLE), bash(10, "c1", "make x"), denied(20, "c1", "user-rejected")])
        self.only(data, "owner-input")

    def repeated_across(self, command, worker=True, background=False):
        """A turn of a repeated command with one `command` call of 100 s inside."""
        rows = [typed(0, WORKER_PREAMBLE if worker else "go", origin="human" if worker else "peer")]
        rows += [bash(10, "c0", "make build"), failed(20, "c0"), bash(20, "a1", command, **({"run_in_background": True} if background else {}))]
        rows += [started(21, "a1"), say(22), notice(120, "a1")] if background else [result(120, "a1")]
        rows += [bash(120, "c1", "make build"), failed(130, "c1"), bash(130, "c2", "make build"), failed(140, "c2")]
        return self.only(self.run_events(rows), "command-repeated")["minutes"]

    def test_the_idle_time_of_a_worker_in_ask_and_check_wait(self):
        for command in ("orca orchestration ask --question x", "orca-ide orchestration ask --question x",
                        "orca-dev orchestration ask --question x", "orca-ide orchestration check --terminal t --wait"):
            for background in (False, True):
                with self.subTest(command=command, background=background):
                    # 10 s to 140 s is 130 s, with 100 s of them idle.
                    self.assertEqual(self.repeated_across(command, background=background), 0.5)

    def test_an_ask_in_the_text_of_a_heredoc_is_not_idle(self):
        # Spec section 12, "heredoc of #1339": no event and no idle time.
        command = "bash <<EOF\norca orchestration ask --question x\nEOF"
        self.assertEqual(self.repeated_across(command), round(130 / 60, 4))

    def test_a_call_that_is_no_wait(self):
        for command, worker in (("orca orchestration check --terminal t", True), ("orca orchestration ask --question x", False)):
            with self.subTest(command=command, worker=worker):
                self.assertEqual(self.repeated_across(command, worker=worker), round(130 / 60, 4))

    def test_a_background_command_keeps_its_time_during_an_ask(self):
        rows = [typed(0, WORKER_PREAMBLE)]
        for number in range(3):
            start = 200 * number + 10
            rows += [bash(start, f"c{number}", "make build", run_in_background=True), started(start + 1, f"c{number}"),
                     bash(start + 2, f"a{number}", "orca orchestration ask --question x"), result(start + 100, f"a{number}"),
                     notice(start + 110, f"c{number}", status="failed", code=1)]
        self.assertEqual(self.only(self.run_events(rows), "command-repeated")["minutes"], round(510 / 60, 4))

    def test_a_background_command_without_the_wait_for_the_owner(self):
        rows = [typed(0, "go")]
        for number in range(3):
            start = 1000 * number + 10
            rows += [bash(start, f"c{number}", "make build", run_in_background=True), started(start + 1, f"c{number}"), say(start + 2),
                     typed(start + 302, "and then"), say(start + 303), notice(start + 370, f"c{number}", status="failed", code=1)]
        # 10 s to 2380 s is 2370 s. Three waits of 300 s for the owner are left out of the whole span.
        self.assertEqual(self.only(self.run_events(rows), "command-repeated")["minutes"], round((2370 - 900) / 60, 4))


class NoExportTest(EventCase):
    def test_with_no_branch_each_human_input_stays_a_candidate_and_the_run_says_so(self):
        data = self.run_events([typed(0, WORKER_PREAMBLE)], branch=None)
        self.only(data, "owner-input")
        self.assertIn("worker markers", [item["source"] for item in data["unavailable"]])
        self.assertIn("not told apart", self.batches())

    def test_with_the_export_the_batches_say_nothing_of_it(self):
        data = self.run_events([typed(0, "go")])
        self.assertEqual([item for item in data["unavailable"] if item["source"] == "worker markers"], [])
        self.assertNotIn("not told apart", self.batches())


class MinutesTest(EventCase):
    def parallel(self):
        rows = [typed(0, "go", origin="peer"), bash(10, "c1", "make x"), bash(10, "c2", "make x")]
        return rows + [denied(20, "c1", "permission-rule"), denied(20, "c2", "permission-rule"), say(70)]

    def test_one_minute_of_one_transcript_counts_once_in_a_group(self):
        data = self.run_events(self.parallel())
        self.assertEqual([event["minutes"] for event in self.events(data, "call-denied")], [1.0, 1.0])
        self.assertEqual(data["groups"][0]["minutes"], 1.0)

    def test_the_same_minute_of_two_transcripts_counts_twice(self):
        data = self.run_events(self.parallel(), other=self.parallel())
        self.assertEqual(data["groups"][0]["minutes"], 2.0)

    def test_a_group_with_no_time_is_not_measured(self):
        data = self.run_events([typed(0, "go", origin="peer"), bash(10, "c1", "orca orchestration worker-stop --dispatch d")])
        self.assertIsNone(data["groups"][0]["minutes"])
        self.assertIn("minutes: not measured", self.batches())

    def test_only_used_rows_count(self):
        self.state(marker=at(100))
        rows = [typed(0, "go", origin="peer"), bash(10, "c1", "make x"), say(130), denied(160, "c1", "permission-rule"), say(190)]
        self.session("s1", self.place(rows))
        self.assertEqual(self.only(self.collected(since=None), "call-denied")["minutes"], 1.0)  # 130 s to 190 s

    def test_a_row_that_is_written_after_a_turn_adds_no_time(self):
        rows = [typed(0, "go"), say(60), {"type": "system", "timestamp": at(500)}, {"type": "queue-operation", "timestamp": at(550)},
                message(560, "user", "a row that Claude Code writes itself", isMeta=True), typed(660, "no")]
        data = self.run_events(rows)
        self.assertEqual(self.events(data, "owner-input")[-1]["minutes"], 1.0)
        self.assertEqual(data["waiting_minutes"], 10.0)
        self.assertEqual(self.output["waiting_minutes"], 10.0)

    def test_b23_a_mail_notice_starts_a_turn(self):
        text = "You have 1 orchestration message. Run `orca orchestration check`."
        data = self.run_events([typed(0, "go"), say(60), typed(600, text), say(660), typed(700, "no")])
        self.assertEqual(self.events(data, "owner-input")[-1]["minutes"], 1.0)

    def test_a_denied_call_of_another_tool_is_labelled_by_its_message(self):
        rows = [typed(0, "go", origin="peer"), use(10, "c1", "Edit", {"file_path": "/etc/x"}),
                denied(20, "c1", "permission-rule", "Editing is denied")]
        self.assertEqual(self.run_events(rows)["groups"][0]["label"], "Editing is denied")

    def test_a_moved_call_with_no_output_file_is_counted_as_unknown(self):
        rows = [typed(0, "go", origin="peer"), bash(10, "c1", "make build"), started(11, "c1", timedOutAfterMs=1), notice(70, "c1")]
        self.assertEqual(self.run_events(rows)["unknown_results"], 1)

    def test_a_handover_row_from_before_the_marker(self):
        self.state(marker=at(100))
        rows = [result(5, "c0", "Worker handover: dispatch ctx_1"), typed(150, "go", origin="peer"),
                bash(160, "c1", "orca orchestration worker-stop --dispatch ctx_1")]
        self.session("s1", self.place(rows))
        self.assertEqual(self.events(self.collected(since=None), "worker-stopped"), [])


class EdgeInputTest(EventCase):
    def test_a_denied_result_with_no_call_row_is_still_an_event(self):
        data = self.run_events([typed(0, "go", origin="peer"), denied(20, "c1", "permission-rule", "Denied here"), say(30)])
        self.assertEqual(self.only(data, "call-denied")["minutes"], round(10 / 60, 4))
        self.assertEqual(data["groups"][0]["label"], "Denied here")

    def test_a_queued_input_with_an_image(self):
        prompt = [{"type": "text", "text": "not that file"}, {"type": "image", "source": {}}]
        self.run_events([typed(0, "go", origin="peer"), queued(30, prompt), say(60)])
        self.assertIn("not that file", self.batches())

    def test_an_input_that_is_typed_into_a_worker_is_not_found(self):
        data = self.run_events([typed(0, WORKER_PREAMBLE), say(10), typed(20, "typed by the owner")])
        self.assertEqual(data["events"], [])

    def test_a_write_of_the_run_data_that_fails_after_a_batch_leaves_nothing(self):
        self.run_events([typed(0, "go")])
        limit = os.path.getsize(os.path.join(self.out, "events-1.md")) + 10
        self.assertGreater(os.path.getsize(os.path.join(self.out, "run.json")), limit)
        out = self.out_folder()
        before = self.snapshot()
        done = subprocess.run([sys.executable, "-I", SCRIPT, "collect", "--repo", self.main, "--out", out, "--since", date_ago(30)],
                              env=self.env, capture_output=True, text=True, timeout=120,
                              preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit)))
        self.assertEqual((done.returncode, done.stdout), (2, ""), done.stderr)
        self.assertIn("cannot be written", done.stderr)
        self.assertEqual(self.snapshot(), before)


def of_message(row, message_id):
    row["message"]["id"] = message_id
    return row


class ReviewFindingTest(EventCase):
    """One test or more for each confirmed finding of review round 1."""

    def stopped(self, command):
        return self.events(self.run_events([typed(0, "go"), bash(10, "c1", command), result(20, "c1")]), "worker-stopped")

    def test_a_trailing_comment_is_no_call(self):
        self.assertEqual(self.stopped("ls  # then orca orchestration worker-stop --dispatch ctx_1"), [])
        self.assertEqual(self.stopped("ls;# orca orchestration worker-stop --dispatch ctx_1\nls"), [])
        self.assertEqual(len(self.stopped("orca orchestration send --type escalation --subject '#5 is blocked' # why")), 1)
        self.assertEqual(len(self.stopped("echo a#b\norca orchestration worker-stop --dispatch ctx_1")), 1)

    def test_a_heredoc_body_is_no_call(self):
        call = "orca-ide orchestration send --type escalation --subject x"
        for start, end in (("<<EOF", "EOF"), ("<<'EOF'", "EOF"), ('<< "END"', "END"), ("<<-EOF", "\tEOF")):
            with self.subTest(start):
                self.assertEqual(self.stopped(f"cat > b.md {start}\nit's text\n{call}\n{end}"), [])
                self.assertEqual(len(self.stopped(f"cat > b.md {start}\n{call}\n{end}\n{call}")), 1)
        self.assertEqual(len(self.stopped(f"wc <<< EOF\n{call}")), 1)

    def test_every_notice_of_one_row_is_read(self):
        rows = [typed(0, "go")]
        for number in range(3):
            start = 100 * number + 10
            rows += [bash(start, f"c{number}", "make build", run_in_background=True), started(start + 1, f"c{number}")]
        both = lambda number: notice_text(f"other{number}") + "\n" + notice_text(f"c{number}", status="failed", code=1)
        rows += [typed(400 + number, both(number), origin="task-notification") for number in range(3)]
        self.only(self.run_events(rows), "command-repeated")

    def test_one_transcript_at_a_time_is_in_memory(self):
        line = json.dumps({"type": "assistant", "timestamp": at(0), "cwd": self.main, "message": {"role": "assistant", "content": []}})
        for number in range(12):
            self.session(f"s{number}", [line] * 25000)
        limit = 400 * 1024 * 1024
        done = subprocess.run([sys.executable, "-I", SCRIPT, "collect", "--repo", self.main, "--out", self.out_folder(), "--since",
                               date_ago(30)], env=self.env, capture_output=True, text=True, timeout=120,
                              preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_AS, (limit, limit)))
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])

    def test_a_secret_inside_a_value_of_a_tool_input_is_masked(self):
        secret = "zqxjkvwpmf"
        for tool_input in ({"content": f"password:\n  {secret}"}, {"edits": [{"new_string": f"password: {secret}"}]},
                           {"edits": [{"password": secret}]}, {"password": secret}):
            with self.subTest(tool_input):
                self.run_events([typed(0, "go", origin="peer"), use(10, "c1", "Write", tool_input), denied(20, "c1", "permission-rule")])
                self.assertNotIn(secret, self.batches())

    def test_a_secret_of_a_repeated_command_on_two_lines_is_masked(self):
        secret = "zqxjkvwpmf"
        rows = [typed(0, "go", origin="peer")]
        for number in range(3):
            rows += [bash(10 + number * 10, f"c{number}", f"cat notes\npassword: {secret}"), failed(15 + number * 10, f"c{number}")]
        data = self.run_events(rows)
        self.only(data, "command-repeated")
        self.assertNotIn(secret, self.batches() + json.dumps(data["groups"]))

    def test_the_minutes_of_a_denied_call_go_to_the_next_message_of_the_model(self):
        rows = [typed(0, "go", origin="peer"), of_message(bash(10, "c1", "make x"), "m1"), denied(12, "c1", "permission-rule"),
                of_message(bash(14, "c2", "make y"), "m1"), result(40, "c2"), of_message(say(130), "m2")]
        self.assertEqual(self.only(self.run_events(rows), "call-denied")["minutes"], 2.0)

    def test_a_local_command_with_no_reply_starts_no_turn(self):
        stdout = message(1262, "user", "<local-command-stdout>set</local-command-stdout>")
        for command in ("<command-name>/model</command-name>", "<command-message>model</command-message>"):
            with self.subTest(command):
                data = self.run_events([typed(0, "go"), say(1200), message(1260, "user", command), stdout, typed(1300, "no")])
                self.assertEqual(self.events(data, "owner-input")[-1]["minutes"], 20.0)

    def test_a_command_with_a_reply_starts_a_turn(self):
        for command in ("<command-name>/x</command-name>", "<bash-input>ls</bash-input>"):
            with self.subTest(command):
                rows = [typed(0, "go"), say(60), message(600, "user", command), message(601, "user", "text of the skill", isMeta=True),
                        say(660), typed(700, "no")]
                self.assertEqual(self.events(self.run_events(rows), "owner-input")[-1]["minutes"], 1.0)

    def test_owner_inputs_and_stopped_workers_come_from_used_rows_only(self):
        self.state(marker=at(500))
        questions = [{"question": "Which?", "options": [{"label": "A (Recommended)"}, {"label": "B"}]}]
        rows = [typed(0, "no, not that"), queued(5, "stop"), bash(10, "c1", "orca orchestration worker-stop --dispatch d"),
                denied(20, "c1", "user-rejected"), use(30, "q1", "AskUserQuestion", {"questions": questions}),
                result(40, "q1", data={"answers": {"Which?": "B"}}), bash(50, "c2", "orca orchestration worker-stop --dispatch d"),
                result(60, "c2"), say(600)]
        self.session("s1", self.place(rows))
        self.assertEqual(self.collected(since=None)["events"], [])

    def test_a_failed_stop_counts_and_each_call_of_a_command_is_one_event(self):
        data = self.run_events([typed(0, "go"), bash(10, "c1", "orca orchestration worker-stop --dispatch d"), failed(20, "c1")])
        self.only(data, "worker-stopped")
        two = "orca orchestration worker-stop --dispatch a && orca orchestration worker-abandon --dispatch b"
        self.assertEqual(len(self.stopped(two)), 2)

    def test_with_no_export_an_ask_is_not_idle(self):
        rows = [typed(0, WORKER_PREAMBLE), bash(10, "c0", "make build"), failed(20, "c0"),
                bash(20, "a1", "orca orchestration ask --question x"), result(120, "a1"), bash(120, "c1", "make build"),
                failed(130, "c1"), bash(130, "c2", "make build"), failed(140, "c2")]
        self.assertEqual(self.only(self.run_events(rows, branch=None), "command-repeated")["minutes"], round(130 / 60, 4))

    def test_the_interrupt_marker_moves_the_time(self):
        marker = message(120, "user", [{"type": "text", "text": "[Request interrupted by user]"}])
        data = self.run_events([typed(0, "go"), say(60), marker, typed(600, "no")])
        self.assertEqual(self.events(data, "owner-input")[-1]["minutes"], 2.0)
        self.assertEqual(data["waiting_minutes"], 8.0)

    def test_a_notice_with_another_status_fails_nothing(self):
        rows = [typed(0, "go")]
        for number in range(3):
            start = 100 * number + 10
            rows += [bash(start, f"c{number}", "make build", run_in_background=True), started(start + 1, f"c{number}"),
                     notice(start + 70, f"c{number}", status="killed")]
        self.assertEqual(self.events(self.run_events(rows), "command-repeated"), [])

    def test_a_meta_row_a_summary_and_a_queued_quote_make_no_worker_session(self):
        for row in (message(5, "user", WORKER_PREAMBLE, isMeta=True), message(5, "user", WORKER_PREAMBLE, isCompactSummary=True),
                    queued(5, WORKER_PREAMBLE)):
            with self.subTest(row):
                data = self.run_events([typed(0, "go"), row])
                self.assertIn("go", [group["label"] for group in data["groups"]])


class ShellReaderTest(EventCase):
    """Review round 2: the calls of a command are read with the Bash reader that the hooks share."""

    STOP = "orca orchestration worker-stop --dispatch ctx_1"

    def stopped(self, command):
        return self.events(self.run_events([typed(0, "go"), bash(10, "c1", command), result(20, "c1")]), "worker-stopped")

    def test_the_heredoc_and_comment_forms_of_bash(self):
        for command in (f"cat > n <<\\EOF\n{self.STOP}\nEOF", f"python3 - <<'EOF'\n{self.STOP}\nEOF"):
            with self.subTest(command):
                self.assertEqual(self.stopped(command), [])
        for command in (f"cat > n <<END-MSG\ntext\nEND-MSG\n{self.STOP}", f"x=$((1<<shift))\n{self.STOP}",
                        f"# a note \\\n{self.STOP}"):
            with self.subTest(command):
                self.assertEqual(len(self.stopped(command)), 1)

    def test_a_call_in_a_substitution_or_a_shell_text(self):
        for command in (f"out=$({self.STOP} --json)", f'echo "$({self.STOP})"', f"bash -c '{self.STOP}'", f"eval {self.STOP}"):
            with self.subTest(command):
                self.assertEqual(len(self.stopped(command)), 1)

    def test_a_command_that_only_names_a_call(self):
        for command in (f"which {self.STOP}", f"ag {self.STOP}", f"type {self.STOP}"):
            with self.subTest(command):
                self.assertEqual(self.stopped(command), [])

    def test_a_command_that_the_reader_cannot_split(self):
        self.assertEqual(len(self.stopped(f"echo $'a\\'b' \"\n{self.STOP}")), 1)

    def test_the_text_of_a_heredoc_is_data_when_the_reader_cannot_split(self):
        self.assertEqual(self.stopped(f"echo $'it\\'s'\ncat <<EOF\n{self.STOP}\nEOF"), [])

    def test_every_main_transcript_of_a_session_is_a_main_transcript(self):
        self.session("s1", self.place([typed(0, "first")]), project="p")
        self.session("s1", self.place([typed(5, "second")]), project="q")
        self.assertEqual(len(self.events(self.collected(), "owner-input")), 2)

    def test_the_worker_markers_of_the_second_main_transcript(self):
        self.session("s1", self.place([typed(0, "first")]), project="p")
        self.session("s1", self.place([typed(5, WORKER_PREAMBLE)]), project="q")
        self.assertEqual(self.events(self.collected(), "owner-input"), [])

    def test_quoted_backticks_and_substitutions_are_no_call(self):
        for command in (f"echo 'run `{self.STOP}`'", f"git commit -m 'docs: use `{self.STOP}` to stop'",
                        f"gh issue comment 1 --body 'Stop it with $({self.STOP}).'",
                        f"orca-ide orchestration send --type status --subject s --body 'use `{self.STOP}`'"):
            with self.subTest(command):
                self.assertEqual(self.stopped(command), [])

    def test_the_body_of_a_heredoc_that_no_shell_reads_is_no_call(self):
        for command in (f"git commit -F - <<'EOF'\n{self.STOP}\nEOF", f"git commit -F - <<EOF\n{self.STOP}\nEOF",
                        f"gh issue create --title t --body-file - <<'EOF'\n{self.STOP}\nEOF",
                        f"cat <<EOF | tee f\n{self.STOP}\nEOF", f"cat <<-'EOF' | tee f\n\t{self.STOP}\n\tEOF",
                        f'git commit -m "use bash" -F - <<EOF\n{self.STOP}\nEOF'):
            with self.subTest(command):
                self.assertEqual(self.stopped(command), [])

    def test_the_text_of_a_heredoc_that_a_shell_runs_is_data_too(self):
        # Spec section 12, "heredoc of #1339".
        for first in ("bash <<'EOF'", "sh <<EOF", "cat <<EOF | sh", "cd /tmp && bash <<EOF"):
            with self.subTest(first):
                self.assertEqual(self.stopped(f"{first}\n{self.STOP}\nEOF"), [])

    def test_a_call_outside_a_heredoc_counts_before_and_after_it(self):
        for command in (f"{self.STOP}\nbash <<EOF\n{self.STOP}\nEOF\n{self.STOP}",
                        f"{self.STOP}; cat <<A <<B\nx\nA\ny\nB\n{self.STOP}"):
            with self.subTest(command):
                self.assertEqual(len(self.stopped(command)), 2)

    def test_a_heredoc_inside_a_substitution_is_data(self):
        for command in (f"x=$(cat <<EOF\n{self.STOP}\nEOF\n)", f"x=`cat <<EOF\n{self.STOP}\nEOF\n`",
                        f'git commit -m "$(cat <<EOF\n{self.STOP}\nEOF\n)"'):
            with self.subTest(command):
                self.assertEqual(self.stopped(command), [])

    def test_two_equal_calls_of_one_command_are_two_events(self):
        for command in (f"{self.STOP}; {self.STOP}", f"{self.STOP} && {self.STOP}", f"echo $({self.STOP}); {self.STOP}"):
            with self.subTest(command):
                self.assertEqual(len(self.stopped(command)), 2)


class TimeInsideTurnTest(EventCase):
    """Review round 3."""

    def test_the_time_outside_a_turn_does_not_count(self):
        rows = [typed(0, "go", origin="peer"), bash(10, "c0", "make build"), failed(20, "c0"),
                typed(1000, "next", origin="peer"), bash(1010, "c1", "make build"), failed(1020, "c1"),
                bash(1020, "c2", "make build"), failed(1030, "c2")]
        # 10 s to 20 s and 1000 s to 1030 s. The time from 20 s to the next input is outside a turn.
        self.assertEqual(self.only(self.run_events(rows), "command-repeated")["minutes"], round(40 / 60, 4))

    def test_a_repeated_background_ask_of_a_worker_is_idle(self):
        rows = [typed(0, WORKER_PREAMBLE)]
        for number in range(3):
            start = 200 * number + 10
            rows += [bash(start, f"a{number}", "orca orchestration ask --question x", run_in_background=True),
                     started(start + 1, f"a{number}"), say(start + 2), notice(start + 100, f"a{number}", status="failed", code=1)]
        # The time between the three asks counts, the time of each ask does not.
        self.assertEqual(self.only(self.run_events(rows), "command-repeated")["minutes"], round(200 / 60, 4))


class ReviewRoundFourTest(EventCase):
    STOP = "orca orchestration worker-stop --dispatch ctx_1"

    def stopped(self, command):
        return self.events(self.run_events([typed(0, "go"), bash(10, "c1", command), result(20, "c1")]), "worker-stopped")

    def test_a_heredoc_operator_in_a_comment_or_a_quoted_text_is_none(self):
        for first in ("# write it with <<EOF below", 'git commit -m "explain the <<EOF form"', "echo 'use <<EOF here'",
                      'echo "$(date) use <<EOF here"'):
            with self.subTest(first):
                self.assertEqual(len(self.stopped(f"{first}\n{self.STOP}\ncat > f <<EOF\nx\nEOF")), 1)

    def test_a_heredoc_inside_a_substitution_in_quotes_is_one(self):
        self.assertEqual(self.stopped(f'git commit -m "$(cat <<\'EOF\'\n`{self.STOP}`\nit\'s data\nEOF\n)"'), [])

    def test_a_part_of_the_recommended_options_of_a_multi_select_is_a_correction(self):
        labels = ("Alpha (Recommended)", "Beta (recommended)")
        question = {"question": "Which?", "multiSelect": True, "options": [{"label": label} for label in (*labels, "Gamma")]}
        rows = [typed(0, "go"), use(10, "q1", "AskUserQuestion", {"questions": [question]}),
                result(20, "q1", data={"answers": {"Which?": labels[0]}})]
        self.assertEqual(len(self.events(self.run_events(rows), "owner-input")), 2)

    def test_a_task_notice_starts_a_turn(self):
        rows = [typed(0, "go"), say(60), typed(1000, "<task-notification></task-notification>", origin="task-notification"),
                say(1060), typed(1100, "no")]
        # The turn before the last input runs from the notice at 1000 s to 1060 s.
        self.assertEqual(self.events(self.run_events(rows), "owner-input")[-1]["minutes"], 1.0)

    def test_a_rejected_and_an_interrupted_result_with_no_call_row_are_events(self):
        for kind in ("user-rejected", "interrupted"):
            with self.subTest(kind):
                data = self.run_events([typed(0, "go"), say(5), denied(20, "c9", kind)])
                self.assertEqual(len(self.events(data, "owner-input")), 2)

    def test_an_audit_script_that_cannot_be_loaded_refuses(self):
        self.session("s1", self.place([typed(0, "go"), bash(10, "c1", self.STOP), result(20, "c1")]))
        work = os.path.join(self.root, "copy")
        for part in ("skills/postmortem/scripts", "hooks"):
            shutil.copytree(os.path.join(SKILL, "..", "..", part), os.path.join(work, part))
        self.write(os.path.join(work, "hooks", "workflow-audit", "audit"), "def broken(:\n")
        script = os.path.join(work, "skills", "postmortem", "scripts", "postmortem.py")
        out = self.out_folder()
        done = subprocess.run([sys.executable, "-I", script, "collect", "--repo", self.main, "--out", out, "--since", date_ago(30)],
                              capture_output=True, text=True, env=self.env)
        self.assertEqual((done.returncode, done.stdout), (2, ""), done.stderr)
        self.assertIn("the audit script cannot be loaded", done.stderr)
        self.assertEqual(os.listdir(out) if os.path.isdir(out) else [], [])


class ReviewRoundFiveTest(EventCase):
    STOP = "orca orchestration worker-stop --dispatch ctx_1"

    def stopped(self, command):
        return self.events(self.run_events([typed(0, "go"), bash(10, "c1", command), result(20, "c1")]), "worker-stopped")

    def test_a_denial_with_no_call_row_adds_no_waiting_time(self):
        for kind in ("user-rejected", "interrupted"):
            with self.subTest(kind):
                data = self.run_events([typed(0, "go"), say(5), denied(20, "c9", kind)])
                self.assertEqual(data["waiting_minutes"], 0)

    def test_the_masking_is_the_one_of_the_redaction_rules(self):
        self.session("s1", self.place([typed(0, "go")]))
        work = os.path.join(self.root, "copy")
        for part in ("skills/postmortem/scripts", "hooks"):
            shutil.copytree(os.path.join(SKILL, "..", "..", part), os.path.join(work, part))
        self.write(os.path.join(work, "hooks", "redact-secrets", "redact_rules.py"), "def redact(text):\n    return 'STUBBED'\n")
        script = os.path.join(work, "skills", "postmortem", "scripts", "postmortem.py")
        out = self.out_folder()
        done = subprocess.run([sys.executable, "-I", script, "collect", "--repo", self.main, "--out", out, "--since", date_ago(30)],
                              capture_output=True, text=True, env=self.env)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.out = out
        self.assertIn("label: STUBBED", self.batches())

    def test_the_answers_of_a_multi_select_in_another_order_are_a_correction(self):
        labels = ("Alpha (Recommended)", "Beta (recommended)")
        question = {"question": "Which?", "multiSelect": True, "options": [{"label": label} for label in labels]}
        rows = [typed(0, "go"), use(10, "q1", "AskUserQuestion", {"questions": [question]}),
                result(20, "q1", data={"answers": {"Which?": f"{labels[1]}, {labels[0]}"}})]
        self.assertEqual(len(self.events(self.run_events(rows), "owner-input")), 2)


class RangeAndSubagentTest(EventCase):
    def test_a_row_after_the_start_of_the_run_is_not_used(self):
        rows = [typed(0, "go"), bash(10, "c0", "make build"), failed(20, "c0"), bash(30, "c1", "make build"), failed(40, "c1"),
                bash(10**6, "c2", "make build"), failed(10**6 + 10, "c2")]
        self.assertEqual(self.events(self.run_events(rows), "command-repeated"), [])

    def test_the_wait_for_the_owner_in_a_subagent_transcript(self):
        self.session("s1", self.place([typed(0, "go")]))
        self.subagent("s1", self.place([say(0), bash(10, "c1", "make x"), denied(70, "c1", "user-rejected")]))
        self.assertEqual(self.collected()["waiting_minutes"], 1.0)


class BatchTest(EventCase):
    def denial(self, number, command="git push", text="denied"):
        start = number * 100
        return [bash(start + 10, f"c{number}", command), denied(start + 20, f"c{number}", "permission-rule", text), say(start + 30)]

    def label(self, data):
        return next(group["label"] for group in data["groups"] if group["event"] == "call-denied")

    def test_the_label_replaces_paths_numbers_and_hash_values(self):
        data = self.run_events([typed(0, "go")] + self.denial(1, "cat /home/x/a.txt ./b/c 12 4f3a9bc1d ctx_7433a9d0d7ab defaced"))
        self.assertEqual(self.label(data), "cat <path> <path> <n> <hash> ctx_<hash> defaced")

    def test_the_label_is_the_first_80_characters(self):
        data = self.run_events([typed(0, "go")] + self.denial(1, "x" * 200))
        self.assertEqual(self.label(data), "x" * 80)

    def test_one_group_for_one_id_and_label_with_at_most_5_samples(self):
        rows = [typed(0, "go", origin="peer")]
        for number in range(7):
            rows += self.denial(number, f"git push origin b{number}")
        data = self.run_events(rows)
        group, = data["groups"]
        self.assertEqual((group["event"], group["count"], group["minutes"]), ("call-denied", 7, round(140 / 60, 4)))
        self.assertEqual(self.batches().count("### sample"), 5)
        self.assertEqual({event["group"] for event in data["events"]}, {group["id"]})

    def test_each_owner_input_is_its_own_group(self):
        data = self.run_events([typed(0, "same words"), say(10), typed(20, "same words")])
        self.assertEqual([group["count"] for group in data["groups"]], [1, 1])

    def test_a_sample_has_3_rows_before_and_after_that_hold_something(self):
        rows = [typed(0, "go", origin="peer")] + [say(number, f"before-{number}") for number in range(1, 6)]
        rows += [bash(10, "c1", "git push"), denied(11, "c1", "permission-rule")]
        for number in range(1, 6):
            rows += [message(11 + number, "assistant", [{"type": "thinking", "thinking": "hidden-thought"}]), say(20 + number, f"after-{number}")]
        self.run_events(rows)
        text = self.batches()
        for present in ("before-4", "before-5", "git push", "after-1", "after-2", "after-3"):
            self.assertIn(present, text)
        for absent_text in ("before-3", "after-4", "hidden-thought"):
            self.assertNotIn(absent_text, text)

    def test_each_row_is_cut_at_600_characters(self):
        self.run_events([typed(0, "y" * 2000)])
        longest = max(len(line) for line in self.batches().splitlines())
        self.assertLessEqual(longest, 650)
        self.assertIn("y" * 500, self.batches())
        self.assertNotIn("y" * 601, self.batches())

    def test_a_secret_across_the_cut_leaves_no_part(self):
        for start in (570, 590, 599):
            with self.subTest(start):
                self.run_events([typed(0, "z" * start + " " + TOKEN + " tail"), bash(10, "c1", "curl " + "w" * start + " " + TOKEN),
                                 denied(20, "c1", "permission-rule", "no " + TOKEN)])
                written = self.batches() + json.dumps(json.load(open(os.path.join(self.out, "run.json")))["groups"])
                for part in SECRET_PARTS:
                    self.assertNotIn(part, written)

    def test_batches_hold_whole_groups_and_at_most_60_kb(self):
        rows = []
        for number in range(60):
            rows += [typed(number * 10, f"correction number {number} " + "é" * 700), say(number * 10 + 5, "ö" * 700)]
        data = self.run_events(rows)
        self.assertGreater(len(data["batches"]), 1)
        seen = []
        for name in data["batches"]:
            path = os.path.join(self.out, name)
            self.assertLessEqual(os.path.getsize(path), 60 * 1024)
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            with open(path, encoding="utf-8") as handle:
                seen += [line.split()[1] for line in handle if line.startswith("## ")]
        self.assertEqual(seen, [group["id"] for group in data["groups"]])
        self.assertEqual(sorted(os.listdir(self.out)), sorted(data["batches"] + ["run.json"]))
        self.assertEqual(self.output["batches"], data["batches"])

    def test_one_large_group_stays_in_one_batch(self):
        rows = [typed(0, "go", origin="peer")]
        for number in range(5):
            start = number * 100
            rows += [say(start + step, "€" * 700) for step in range(1, 4)]
            rows += [bash(start + 10, f"c{number}", "git push " + "€" * 700), denied(start + 11, f"c{number}", "permission-rule", "€" * 700)]
            rows += [say(start + 20 + step, "€" * 700) for step in range(3)]
        data = self.run_events(rows)
        self.assertEqual(len(data["batches"]), 1)
        self.assertLessEqual(os.path.getsize(os.path.join(self.out, data["batches"][0])), 60 * 1024)
        self.assertGreaterEqual(self.batches().count("### sample"), 1)

    def test_no_event_writes_no_batch(self):
        data = self.run_events([say(0)])
        self.assertEqual((data["events"], data["groups"], data["batches"]), ([], [], []))


if __name__ == "__main__":
    unittest.main()
