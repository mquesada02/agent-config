# `audit ledger`: the CLI that appends validated events, run as a subprocess.
import datetime
import json
import os
import pathlib
import shutil
import stat
import subprocess
import sys
import time
import unittest

from audit_support import (AUDIT, EARLY, AuditCase, extension_event, finding_event, link_event, round_event, status_event,
                           subagent_rows, verdict_event)

SHA = "a" * 40
ROUND = ("--loop", "code-review", "--phase", "correctness", "--round", "1", "--reviewer", "rev1")
FINDING = ("--id", "I1", "--loop", "code-review", "--phase", "correctness", "--round", "1", "--loc", "a.py:3",
           "--type", "Blocking", "--reason", "it breaks", "--quote", "it breaks", "--raised")
VERDICT = ("--finding", "I1", "--verifier", "ver1", "--result", "confirmed")
STATUS = ("--finding", "I1", "--status", "fixed", "--loop", "code-review")


def finding_flags(finding_id, loop="code-review", number="1", kind="Blocking"):
    evidence = () if kind == "Minor" else ("--quote", "a blocking reason", "--raised")
    return ("--id", finding_id, "--loop", loop, "--phase", "correctness", "--round", number, "--loc", "a.py:9",
            "--type", kind, "--reason", "a blocking reason", *evidence)


class LedgerCase(AuditCase):
    default_ledger = False

    def setUp(self):
        super().setUp()
        self.start_branch("feature", "feat: a")

    def raw(self):
        """The text of the ledger file, None when it does not exist."""
        if not os.path.exists(self.ledger_file()):
            return None
        with open(self.ledger_file()) as handle:
            return handle.read()

    def written(self):
        return [json.loads(line) for line in self.raw().splitlines()]

    def compact(self, events):
        return [json.dumps(item, ensure_ascii=False, separators=(",", ":")) for item in events]

    def ok(self, kind, *flags, **kwargs):
        result = self.ledger(kind, *flags, **kwargs)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.decode().strip(), f"ok {kind}")
        return result

    def refused(self, kind, *flags, **kwargs):
        before = self.raw()
        result = self.ledger(kind, *flags, **kwargs)
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertEqual(result.stdout, b"")
        self.assertTrue(result.stderr)
        self.assertEqual(before, self.raw(), "a refused event must write nothing")
        return result.stderr.decode()

    def first_round_and_finding(self):
        self.ok("round", *ROUND)
        self.ok("finding", *FINDING)


class AppendTest(LedgerCase):
    def test_each_event_is_appended_as_one_json_line_with_its_keys(self):
        self.add_subagent("default-session", "rev2")
        self.ok("round", *ROUND, "--reviewer", "rev2")
        self.ok("finding", *FINDING)
        self.ok("verdict", *VERDICT)
        self.ok("status", *STATUS)
        self.ok("phase-commit", "--sha", SHA)
        events = self.written()
        self.assertEqual([event["kind"] for event in events], ["round", "finding", "verdict", "status", "phase-commit"])
        for event in events:
            moment = datetime.datetime.fromisoformat(event.pop("time"))
            self.assertIsNotNone(moment.tzinfo)
        self.assertEqual(events[0], {"kind": "round", "loop": "code-review", "phase": "correctness", "round": 1,
                                     "reviewers": ["rev1", "rev2"]})
        self.assertEqual(events[1], {"kind": "finding", "id": "I1", "loop": "code-review", "phase": "correctness", "round": 1,
                                     "loc": "a.py:3", "type": "Blocking", "reason": "it breaks",
                                     "quote": "it breaks", "raised": True})
        self.assertEqual(events[2], {"kind": "verdict", "finding": "I1", "verifier": "ver1", "result": "confirmed"})
        self.assertEqual(events[3], {"kind": "status", "finding": "I1", "status": "fixed", "loop": "code-review"})
        self.assertEqual(events[4], {"kind": "phase-commit", "sha": SHA})

    def test_the_time_has_millisecond_precision(self):
        self.ok("round", *ROUND)
        self.assertRegex(self.written()[0]["time"], r"T\d\d:\d\d:\d\d\.\d{3}\+00:00$")

    def test_the_ledger_file_and_its_lock_are_private(self):
        self.ok("round", *ROUND)
        self.assertEqual(stat.S_IMODE(os.stat(self.ledger_file()).st_mode), 0o600)
        locks = [name for name in os.listdir(self.runtime) if name.endswith(".lock")]
        self.assertEqual(len(locks), 1)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.runtime, locks[0])).st_mode), 0o600)

    def test_the_help_lists_every_loop_and_phase_value(self):
        for args in (("ledger", "--help"), ("ledger", "round", "--help")):
            result = self.audit(*args)
            self.assertEqual(result.returncode, 0)
            text = result.stdout.decode()
            for value in ("code-review", "plan-review-3", "plan-review-4.1", "plan-review-5.3", "correctness", "final"):
                self.assertIn(value, text)

    def test_the_ledger_is_the_same_for_any_cwd_and_any_session_id(self):
        self.ok("round", *ROUND, env={"CLAUDE_CODE_SESSION_ID": "default-session"}, cwd=self.root)
        self.ok("finding", *FINDING, env={"CLAUDE_CODE_SESSION_ID": "session-b"}, cwd=self.repo)
        self.ok("status", *STATUS, env={"CLAUDE_CODE_SESSION_ID": None}, cwd=self.main)
        self.assertEqual([event["kind"] for event in self.written()], ["round", "finding", "status"])
        self.assertEqual(len([name for name in os.listdir(self.runtime) if name.startswith("ledger-") and name.endswith(".jsonl")]), 1)

    def test_a_branch_has_its_own_ledger(self):
        self.ok("round", *ROUND)
        self.git("checkout", "-b", "other")
        self.ok("round", *ROUND)
        self.assertEqual(len(self.written()), 1)
        with open(self.ledger_file("other")) as handle:
            self.assertEqual(len(handle.read().splitlines()), 1)

    def test_a_repo_with_another_remote_has_its_own_ledger(self):
        self.ok("round", *ROUND)
        self.git("remote", "set-url", "origin", os.path.join(self.root, "elsewhere.git"))
        self.ok("round", *ROUND)
        self.assertEqual(len(self.written()), 1)


class MalformedEventTest(LedgerCase):
    def test_a_malformed_event_is_refused_at_once(self):
        long_text = "x" * 201
        cases = {
            "unknown event": ("nope", *ROUND),
            "no flags": ("round",),
            "missing flag": ("round", "--loop", "code-review", "--phase", "correctness", "--round", "1"),
            "extra flag": ("round", *ROUND, "--sha", SHA),
            "flag of another event": ("status", *STATUS, "--reviewer", "rev1"),
            "repeated single flag": ("round", *ROUND, "--round", "2"),
            "abbreviated flag": ("round", "--loop", "code-review", "--phase", "correctness", "--round", "1", "--review", "rev1"),
            "bad loop": ("round", "--loop", "section-6", "--phase", "correctness", "--round", "1", "--reviewer", "rev1"),
            "bad phase": ("round", "--loop", "code-review", "--phase", "quality", "--round", "1", "--reviewer", "rev1"),
            "round zero": ("round", "--loop", "code-review", "--phase", "correctness", "--round", "0", "--reviewer", "rev1"),
            "round not a number": ("round", "--loop", "code-review", "--phase", "correctness", "--round", "x", "--reviewer", "rev1"),
            "bad agent id": ("round", "--loop", "code-review", "--phase", "correctness", "--round", "1", "--reviewer", "a b"),
            "empty agent id": ("round", "--loop", "code-review", "--phase", "correctness", "--round", "1", "--reviewer", ""),
            "agent id too long": ("round", "--loop", "code-review", "--phase", "correctness", "--round", "1", "--reviewer", "a" * 65),
            "same reviewer twice": ("round", *ROUND, "--reviewer", "rev1"),
            "21 reviewers": ("round", "--loop", "code-review", "--phase", "correctness", "--round", "1",
                             *[arg for n in range(21) for arg in ("--reviewer", f"r{n}")]),
            "bad finding id": ("finding", *FINDING[2:], "--id", "bad id"),
            "bad type": ("finding", *FINDING[:10], "--type", "Major", *FINDING[12:]),
            "loc too long": ("finding", *FINDING[:8], "--loc", long_text, *FINDING[10:]),
            "empty loc": ("finding", *FINDING[:8], "--loc", "", *FINDING[10:]),
            "reason too long": ("finding", *FINDING[:12], "--reason", "x" * 501),
            "reason with a newline": ("finding", *FINDING[:12], "--reason", "a\nb"),
            "reason with a control character": ("finding", *FINDING[:12], "--reason", "a\x07b"),
            "loc with a control character": ("finding", *FINDING[:8], "--loc", "a\x07b", *FINDING[10:]),
            "bad verdict result": ("verdict", "--finding", "I1", "--verifier", "ver1", "--result", "maybe"),
            "bad status": ("status", "--finding", "I1", "--status", "open"),
            "short sha": ("phase-commit", "--sha", "abc"),
            "upper case sha": ("phase-commit", "--sha", "A" * 40),
            "no worktree flag": None,
        }
        for name, args in cases.items():
            with self.subTest(name):
                if args is None:
                    result = self.audit("ledger", "round", *ROUND)
                    self.assertEqual(result.returncode, 2)
                    continue
                self.refused(*args)
        self.assertFalse(os.path.exists(self.ledger_file()))

    def test_a_line_over_4096_bytes_is_refused_and_one_just_under_is_accepted(self):
        self.ok("round", *ROUND)
        # "é" is escaped to 6 ASCII bytes. 200 in the loc and 500 in the reason is 4200 bytes of text.
        flags = list(FINDING[:8]) + ["--loc", "é" * 200] + ["--type", "Minor", "--reason", "é" * 500]
        self.assertIn("event too long", self.refused("finding", *flags))
        flags = list(FINDING[:8]) + ["--loc", "é" * 200] + ["--type", "Minor", "--reason", "é" * 453]
        self.ok("finding", *flags)
        self.assertEqual(len(self.raw().splitlines()[-1].encode()) + 1, 4092)

    def test_no_origin_a_detached_head_and_a_non_git_path_are_refused(self):
        self.refused("round", *ROUND, worktree=self.root)
        self.git("checkout", "--detach")
        self.refused("round", *ROUND)
        self.git("checkout", "feature")
        self.git("remote", "rename", "origin", "other")
        self.refused("round", *ROUND)
        self.assertFalse(os.path.exists(self.ledger_file()))

    def test_an_unsafe_runtime_folder_writes_nothing(self):
        os.makedirs(self.runtime, exist_ok=True)
        os.chmod(self.runtime, 0o755)
        self.assertIn("unsafe runtime folder", self.refused("round", *ROUND))
        self.assertEqual([name for name in os.listdir(self.runtime) if name.startswith("ledger-")], [])


class ReplayRuleTest(LedgerCase):
    def test_rounds_are_numbered_one_after_the_other_in_each_loop_and_phase(self):
        self.refused("round", "--loop", "code-review", "--phase", "correctness", "--round", "2", "--reviewer", "rev1")
        self.ok("round", *ROUND)
        self.refused("round", *ROUND)  # a repeat of round 1
        self.refused("round", "--loop", "code-review", "--phase", "correctness", "--round", "3", "--reviewer", "rev1")
        self.ok("round", "--loop", "code-review", "--phase", "correctness", "--round", "2", "--reviewer", "rev1")
        # another phase and another loop each start at 1
        self.ok("round", "--loop", "code-review", "--phase", "final", "--round", "1", "--reviewer", "rev1")
        self.ok("round", "--loop", "plan-review-3", "--phase", "correctness", "--round", "1", "--reviewer", "rev1")

    def test_a_round_past_the_cap_is_accepted_so_that_s5_can_fail_it(self):
        for number in range(1, 7):
            self.ok("round", "--loop", "code-review", "--phase", "correctness", "--round", str(number), "--reviewer", "rev1")

    def test_a_finding_needs_its_round_event_and_a_new_id(self):
        self.refused("finding", *FINDING)  # no round event yet
        self.ok("round", *ROUND)
        self.ok("finding", *FINDING)
        self.refused("finding", *FINDING)  # the id exists
        self.refused("finding", *finding_flags("I2", number="2"))  # round 2 has no event
        self.refused("finding", *finding_flags("I3", loop="plan-review-3"))  # that loop has no round event

    def test_a_verdict_needs_a_blocking_finding_of_the_code_review_loop(self):
        self.refused("verdict", *VERDICT)  # no finding
        self.ok("round", *ROUND)
        self.ok("round", "--loop", "plan-review-3", "--phase", "correctness", "--round", "1", "--reviewer", "rev1")
        self.ok("finding", *finding_flags("I1", kind="Minor"))
        self.refused("verdict", *VERDICT)  # a Minor finding
        self.ok("finding", *finding_flags("P1", loop="plan-review-3"))
        self.refused("verdict", "--finding", "P1", "--verifier", "ver1", "--result", "confirmed")  # a plan-review finding
        self.ok("finding", *finding_flags("I2"))
        self.ok("verdict", "--finding", "I2", "--verifier", "ver1", "--result", "confirmed")
        self.ok("verdict", "--finding", "I2", "--verifier", "ver2", "--result", "rejected")  # more than one verdict is allowed

    def test_a_status_needs_an_existing_finding_and_the_latest_status_stands(self):
        self.refused("status", *STATUS)
        self.first_round_and_finding()
        self.ok("status", *STATUS)
        self.ok("status", "--finding", "I1", "--status", "deferred", "--loop", "code-review")

    def test_a_status_holds_the_loop_of_its_finding(self):
        self.first_round_and_finding()
        self.ok("status", *STATUS)
        self.assertEqual(self.written()[-1]["loop"], "code-review")

    def test_a_status_of_another_loop_is_refused_and_names_both_loops(self):
        self.first_round_and_finding()
        message = self.refused("status", "--finding", "I1", "--status", "deferred", "--loop", "plan-review-3")
        self.assertIn("code-review", message)
        self.assertIn("plan-review-3", message)

    def test_a_status_without_a_loop_is_refused(self):
        self.first_round_and_finding()
        self.assertIn("--loop", self.refused("status", "--finding", "I1", "--status", "fixed"))

    def test_an_old_status_line_without_a_loop_replays(self):
        self.write_ledger("feature", [round_event(), finding_event("I1"), status_event("I1", "fixed")])
        self.assertEqual(self.audit("ledger", "show", "--worktree", self.repo).returncode, 0)
        self.ok("status", "--finding", "I1", "--status", "deferred", "--loop", "code-review")

    def test_an_invalid_line_in_the_ledger_refuses_every_append(self):
        self.write_ledger("feature", [round_event(), "{not json"])
        message = self.refused("round", "--loop", "code-review", "--phase", "correctness", "--round", "2", "--reviewer", "rev1")
        self.assertIn("line 2", message)

    def test_a_ledger_that_breaks_a_rule_refuses_an_append(self):
        self.write_ledger("feature", [finding_event()])  # a finding before its round event
        self.assertIn("line 1", self.refused("round", *ROUND))
        self.write_ledger("feature", [round_event(), verdict_event()])  # a verdict without a finding
        self.assertIn("line 2", self.refused("round", "--loop", "code-review", "--phase", "correctness", "--round", "2",
                                             "--reviewer", "rev1"))
        self.write_ledger("feature", [dict(round_event(), extra=1)])  # an extra key
        self.assertIn("line 1", self.refused("round", *ROUND))

    def test_a_ledger_that_does_not_end_with_a_newline_refuses_an_append(self):
        with open(self.ledger_file(), "w") as handle:
            handle.write(json.dumps(round_event()))
        self.refused("round", "--loop", "code-review", "--phase", "correctness", "--round", "2", "--reviewer", "rev1")


class ExtensionTest(LedgerCase):
    QUOTE = "allow one more round"

    def rounds(self, count, phase="correctness", loop="code-review"):
        for number in range(1, count + 1):
            self.ok("round", "--loop", loop, "--phase", phase, "--round", str(number), "--reviewer", "rev1")

    def extension_flags(self, loop="code-review", phase="correctness", rounds="1", quote=QUOTE):
        return ("--loop", loop, "--phase", phase, "--rounds", rounds, "--quote", quote)

    def at_cap(self):
        self.rounds(5)

    def test_a_valid_extension_is_written_and_shown(self):
        self.at_cap()
        self.ok("extension", *self.extension_flags())
        event = self.written()[-1]
        event.pop("time")
        self.assertEqual(event, {"kind": "extension", "loop": "code-review", "phase": "correctness", "rounds": 1,
                                 "quote": self.QUOTE})
        shown = self.audit("ledger", "show", "--worktree", self.repo).stdout.decode().splitlines()
        self.assertEqual(json.loads(shown[-1])["kind"], "extension")
        self.assertEqual(json.loads(shown[-1])["quote"], self.QUOTE)

    def test_the_rounds_value_must_be_an_integer_from_1_to_5(self):
        self.at_cap()
        for value in ("0", "6", "abc", "2.5", "-1"):
            with self.subTest(value):
                self.refused("extension", *self.extension_flags(rounds=value))
        self.ok("extension", *self.extension_flags(rounds="5"))
        self.assertEqual(self.written()[-1]["rounds"], 5)

    def test_the_quote_must_hold_8_to_500_characters_without_control_characters(self):
        self.at_cap()
        for name, quote in {"7 characters": "1234567", "501 characters": "x" * 501, "control character": "abcd\x07efgh",
                            "newline": "abcd\nefgh", "empty": ""}.items():
            with self.subTest(name):
                self.refused("extension", *self.extension_flags(quote=quote))
        self.ok("extension", *self.extension_flags(quote="x" * 8))

    def test_a_quote_that_is_shorter_than_8_characters_after_normalising_is_refused(self):
        self.at_cap()
        for name, quote in {"8 apostrophes": "'" * 8, "8 spaces": " " * 8, "8 double quotes": '"' * 8,
                            "quotes and spaces": "' ' ' ' "}.items():
            with self.subTest(name):
                self.refused("extension", *self.extension_flags(quote=quote))

    def test_a_bad_loop_or_phase_a_missing_flag_and_a_flag_of_another_event_are_refused(self):
        self.at_cap()
        self.refused("extension", *self.extension_flags(loop="section-6"))
        self.refused("extension", *self.extension_flags(phase="quality"))
        self.refused("extension", "--loop", "code-review", "--phase", "correctness", "--rounds", "1")
        self.refused("extension", "--loop", "code-review", "--phase", "correctness", "--quote", self.QUOTE)
        self.refused("extension", *self.extension_flags(), "--round", "1")
        self.refused("round", *ROUND, "--rounds", "1")
        self.refused("round", *ROUND, "--quote", self.QUOTE)

    def test_an_extension_before_the_cap_is_reached_is_refused(self):
        self.refused("extension", *self.extension_flags())  # no round at all
        self.rounds(4)
        self.refused("extension", *self.extension_flags())  # one round short of the cap
        self.ok("round", "--loop", "code-review", "--phase", "correctness", "--round", "5", "--reviewer", "rev1")
        self.ok("extension", *self.extension_flags())

    def test_an_extension_is_accepted_after_the_extra_round_was_recorded(self):
        self.rounds(6)
        self.ok("extension", *self.extension_flags())

    def test_a_round_over_the_effective_cap_is_still_accepted(self):
        self.at_cap()
        self.ok("extension", *self.extension_flags())
        self.ok("round", "--loop", "code-review", "--phase", "correctness", "--round", "6", "--reviewer", "rev1")
        self.ok("round", "--loop", "code-review", "--phase", "correctness", "--round", "7", "--reviewer", "rev1")

    def test_two_extensions_add_up(self):
        self.at_cap()
        self.ok("extension", *self.extension_flags(rounds="2"))  # the cap is 7
        self.refused("extension", *self.extension_flags(rounds="1"))  # round 5 is below 7
        self.ok("round", "--loop", "code-review", "--phase", "correctness", "--round", "6", "--reviewer", "rev1")
        self.refused("extension", *self.extension_flags(rounds="1"))  # round 6 is below 7
        self.ok("round", "--loop", "code-review", "--phase", "correctness", "--round", "7", "--reviewer", "rev1")
        self.ok("extension", *self.extension_flags(rounds="1"))
        self.refused("extension", *self.extension_flags(rounds="1"))  # the cap is 8 now

    def test_an_extension_applies_to_one_loop_phase_only(self):
        self.rounds(4)
        self.rounds(3, phase="final")
        self.refused("extension", *self.extension_flags())  # correctness is at 4 of 5, final is at its cap
        self.ok("extension", *self.extension_flags(phase="final"))
        self.ok("round", "--loop", "code-review", "--phase", "correctness", "--round", "5", "--reviewer", "rev1")
        self.refused("extension", *self.extension_flags(phase="final", rounds="1"))  # the final cap is 4, final round is 3
        self.ok("extension", *self.extension_flags())  # correctness is at its base cap
        self.refused("extension", *self.extension_flags(loop="plan-review-3"))  # another loop has no round

    def test_an_event_over_the_line_limit_is_refused(self):
        self.at_cap()
        # a non-BMP character is escaped to 12 ASCII bytes, so 500 of them make 6000 bytes
        self.assertIn("event too long", self.refused("extension", *self.extension_flags(quote="\U0001d11e" * 500)))

    def test_a_phase_commit_after_an_extension_is_recorded_as_one(self):
        self.at_cap()
        self.ok("extension", *self.extension_flags())
        self.ok("phase-commit", "--sha", SHA)
        self.assertEqual([event["kind"] for event in self.written()][-2:], ["extension", "phase-commit"])
        self.ok("round", "--loop", "code-review", "--phase", "correctness", "--round", "6", "--reviewer", "rev1")

    def test_the_help_lists_the_event_and_its_flags(self):
        for args in (("ledger", "--help"), ("ledger", "extension", "--help")):
            text = self.audit(*args).stdout.decode()
            self.assertIn("extension", text)
            self.assertIn("--rounds", text)
            self.assertIn("--quote", text)

    def test_a_ledger_file_with_an_invalid_extension_refuses_every_append(self):
        self.write_ledger("feature", [round_event(), extension_event()])  # the cap is not reached
        self.refused("round", "--loop", "code-review", "--phase", "correctness", "--round", "2", "--reviewer", "rev1")


class ShowTest(LedgerCase):
    def show(self, *extra, worktree=None, **kwargs):
        args = ("--worktree", worktree or self.repo) if worktree != "" else ()
        return self.audit("ledger", "show", *args, *extra, **kwargs)

    def digest_ledger_line(self):
        """The `ledger unavailable` line that the digest of `audit check` prints, for the same worktree."""
        text = self.audit("check", "--worktree", self.repo, "--base", "main").stdout.decode()
        return next(line for line in text.splitlines() if line.startswith("ledger unavailable:"))

    def unavailable(self, why_start):
        result = self.show()
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr, b"")
        self.assertEqual(result.stdout.decode().splitlines(), [self.digest_ledger_line()])
        self.assertTrue(result.stdout.decode().startswith(f"ledger unavailable: {why_start}"), result.stdout)

    def test_prints_the_header_then_every_event_in_order_as_compact_json(self):
        events = [round_event(), finding_event(), verdict_event(), status_event()]
        self.write_ledger("feature", events)
        result = self.show()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, b"")
        self.assertEqual(result.stdout.decode().splitlines(), ["ledger"] + self.compact(events))

    def test_a_ledger_over_the_digest_budget_is_printed_whole_with_no_marker(self):
        events = [round_event()] + [finding_event(f"F{n}", kind="Minor") for n in range(400)]
        self.write_ledger("feature", events)
        result = self.show()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertGreater(len(result.stdout), 16384)
        self.assertNotIn(b"more lines omitted", result.stdout)
        self.assertEqual(result.stdout.decode().splitlines(), ["ledger"] + self.compact(events))

    def test_a_ledger_over_100_kb_is_printed_whole_with_its_last_event(self):
        events = [round_event()] + [{**finding_event(f"F{n}", kind="Minor"), "reason": "r" * 500} for n in range(250)]
        events[-1]["reason"] = "the last event " + "r" * 400
        self.write_ledger("feature", events)
        self.assertGreater(os.path.getsize(self.ledger_file()), 100 * 1024)
        result = self.show()
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.decode().splitlines()
        self.assertEqual(lines, ["ledger"] + self.compact(events))
        self.assertIn("the last event", lines[-1])

    def test_non_ascii_text_is_printed_as_is(self):
        self.write_ledger("feature", [round_event(), {**finding_event(), "reason": "ä€ é"}])
        self.assertIn("ä€ é", self.show().stdout.decode())

    def test_writes_nothing_and_creates_no_lock_file(self):
        self.write_ledger("feature", [round_event(), finding_event()])
        before_bytes, before_names = open(self.ledger_file(), "rb").read(), sorted(os.listdir(self.runtime))
        self.assertEqual(self.show().returncode, 0)
        self.assertEqual(open(self.ledger_file(), "rb").read(), before_bytes)
        self.assertEqual(sorted(os.listdir(self.runtime)), before_names)
        self.assertEqual([name for name in os.listdir(self.runtime) if name.endswith(".lock")], [])

    def test_no_ledger_file_is_unavailable(self):
        self.unavailable("evidence unavailable: no ledger for feature")

    def test_an_invalid_ledger_line_is_unavailable(self):
        self.write_ledger("feature", [round_event(), "{not json"])
        self.unavailable("invalid ledger:")

    def test_an_empty_ledger_is_unavailable(self):
        self.write_ledger("feature", [])
        self.unavailable("ledger has no events")

    def test_an_unreadable_ledger_file_is_unavailable(self):
        os.makedirs(self.runtime, exist_ok=True)
        os.chmod(self.runtime, 0o700)
        os.mkdir(self.ledger_file())  # a folder in place of the file
        self.unavailable("evidence unavailable: unreadable ledger")

    def assert_refused_like_append(self, show, append):
        self.assertEqual(show.returncode, 2, show.stdout)
        self.assertEqual(show.stdout, b"")
        self.assertTrue(show.stderr)
        self.assertEqual(show.stderr, append.stderr)

    def test_no_origin_a_detached_head_and_a_non_git_path_are_refused_like_an_append(self):
        self.assert_refused_like_append(self.show(worktree=self.root), self.ledger("round", *ROUND, worktree=self.root))
        self.git("checkout", "--detach")
        self.assert_refused_like_append(self.show(), self.ledger("round", *ROUND))
        self.git("checkout", "feature")
        self.git("remote", "rename", "origin", "other")
        self.assert_refused_like_append(self.show(), self.ledger("round", *ROUND))

    def test_an_unsafe_runtime_folder_is_refused_like_an_append(self):
        os.makedirs(self.runtime, exist_ok=True)
        os.chmod(self.runtime, 0o755)
        self.assert_refused_like_append(self.show(), self.ledger("round", *ROUND))

    def test_a_bad_command_line_prints_the_usage_text(self):
        forms = {
            "missing --worktree": ("ledger", "show"),
            "no path": ("ledger", "show", "--worktree"),
            "repeated --worktree": ("ledger", "show", "--worktree", self.repo, "--worktree", self.repo),
            "extra argument": ("ledger", "show", "--worktree", self.repo, "extra"),
            "wrong flag": ("ledger", "show", "--llm", self.repo),
        }
        for name, args in forms.items():
            with self.subTest(name):
                result = self.audit(*args)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, b"")
                self.assertIn("audit ledger show --worktree <path>", result.stderr.decode())
                self.assertTrue(result.stderr.decode().startswith("usage:"))

    def test_the_usage_text_and_the_help_name_show(self):
        self.assertIn("audit ledger show --worktree <path>", self.audit("nope").stderr.decode())
        text = self.audit("ledger", "--help").stdout.decode()
        self.assertIn("audit ledger show --worktree <path>", text)
        self.assertIn("prints every event", text)
        self.assertIn("writes nothing", text)


class RoundSubagentTest(LedgerCase):
    """`round` is accepted only for reviewers that are subagent transcripts of the current session."""
    LOOP = ROUND[:-2]
    NO_SESSION = {"CLAUDE_CODE_SESSION_ID": None}

    def round_flags(self, *reviewers):
        return (*self.LOOP, *[arg for name in reviewers for arg in ("--reviewer", name)])

    def sessions_file(self):
        return os.path.join(self.runtime, "sessions.jsonl")

    def test_a_real_subagent_of_the_registered_session_is_accepted(self):
        self.ok("round", *ROUND)
        self.assertEqual(self.written()[0]["reviewers"], ["rev1"])

    def test_a_refused_placeholder_leaves_the_ledger_unchanged_and_the_real_round_follows(self):
        message = self.refused("round", *self.round_flags("pending"))
        self.assertIn("pending", message)
        self.assertIn("subagent", message)
        self.assertIsNone(self.raw())
        self.ok("round", *ROUND)
        self.assertEqual([event["round"] for event in self.written()], [1])

    def test_one_bad_id_among_good_ones_refuses_the_event(self):
        self.add_subagent("default-session", "rev2")
        for reviewers in (("rev1", "pending", "rev2"), ("pending", "rev1"), ("rev1", "rev2", "pending")):
            with self.subTest(reviewers):
                message = self.refused("round", *self.round_flags(*reviewers))
                self.assertIn("pending", message)
                self.assertIn("subagent", message)
        self.ok("round", *self.round_flags("rev1", "rev2"))

    def test_a_subagent_of_another_registered_session_on_the_same_worktree_is_accepted(self):
        self.register_session("other-session", [], subagents={"other1": subagent_rows()})
        self.ok("round", *self.round_flags("other1", "rev1"))
        self.assertEqual(self.written()[0]["reviewers"], ["other1", "rev1"])

    def test_a_subagent_of_a_session_registered_on_another_worktree_only_is_refused(self):
        self.register_session("other-session", [], subagents={"other1": subagent_rows()}, touching=False)
        message = self.refused("round", *self.round_flags("other1"))
        self.assertIn("other1", message)
        self.assertIn("subagent", message)
        self.ok("round", *self.round_flags("rev1"), env={"CLAUDE_CODE_SESSION_ID": "default-session"})

    def test_a_subagent_of_another_session_is_refused_when_that_session_cannot_be_read(self):
        path = self.register_session("other-session", [], subagents={"other1": subagent_rows()})
        os.remove(path)
        os.mkdir(path)  # a folder in place of the main transcript: a read error that is not "missing"
        message = self.refused("round", *self.round_flags("other1"))
        self.assertIn("other1", message)
        self.assertIn("subagent", message)
        self.ok("round", *self.round_flags("rev1"))

    def test_an_id_that_is_a_subagent_of_no_registered_session_is_refused_with_another_session_registered(self):
        self.register_session("other-session", [], subagents={"other1": subagent_rows()})
        self.assertIn("ghost", self.refused("round", *self.round_flags("rev1", "ghost")))

    def test_a_missing_or_invalid_session_variable_is_refused(self):
        for name, env in {"unset": self.NO_SESSION, "empty": {"CLAUDE_CODE_SESSION_ID": ""},
                          "bad characters": {"CLAUDE_CODE_SESSION_ID": "a b"}, "too long": {"CLAUDE_CODE_SESSION_ID": "a" * 129},
                          "path separator": {"CLAUDE_CODE_SESSION_ID": "../x"}}.items():
            with self.subTest(name):
                self.assertIn("CLAUDE_CODE_SESSION_ID", self.refused("round", *ROUND, env=env))

    def test_a_missing_registry_is_refused(self):
        os.remove(self.sessions_file())
        message = self.refused("round", *ROUND)
        self.assertIn("registry", message)
        self.assertIn("missing", message)

    def test_an_empty_registry_is_refused(self):
        with open(self.sessions_file(), "w"):
            pass
        message = self.refused("round", *ROUND)
        self.assertIn("registry", message)
        self.assertIn("empty", message)

    def test_an_unreadable_registry_is_refused(self):
        os.remove(self.sessions_file())
        os.mkdir(self.sessions_file())
        self.assertIn("registry", self.refused("round", *ROUND))

    def test_a_registry_with_a_bad_line_is_refused(self):
        with open(self.sessions_file(), "a") as handle:
            handle.write("not json\n")
        self.assertIn("registry", self.refused("round", *ROUND))

    def test_an_unregistered_session_is_refused(self):
        message = self.refused("round", *ROUND, env={"CLAUDE_CODE_SESSION_ID": "ghost-session"})
        self.assertIn("registry", message)
        self.assertIn("ghost-session", message)

    def test_a_reviewer_id_with_a_bad_format_is_refused(self):
        outside = os.path.join(self.root, "projects", "default-session", "outside.jsonl")
        self.write_rows(outside, [])
        for bad in ("a b", "../x", "a/b", "..", "", "a" * 65, "../../outside"):
            with self.subTest(bad):
                message = self.refused("round", *self.round_flags(bad))
                self.assertIn("subagent", message)

    def test_a_round_with_no_reviewer_is_refused(self):
        message = self.refused("round", *self.LOOP)
        self.assertIn("needs exactly", message)
        self.assertIn("--reviewer", message)

    def test_a_symlink_or_a_folder_in_place_of_the_transcript_is_refused(self):
        folder = os.path.join(self.root, "projects", "default-session", "subagents")
        os.symlink(os.path.join(folder, "agent-rev1.jsonl"), os.path.join(folder, "agent-link.jsonl"))
        os.mkdir(os.path.join(folder, "agent-dir.jsonl"))
        for name in ("link", "dir"):
            with self.subTest(name):
                message = self.refused("round", *self.round_flags(name))
                self.assertIn(name, message)
                self.assertIn("subagent", message)

    def test_a_folder_with_21_subagents_still_meets_the_reviewer_limit(self):
        names = [f"r{n}" for n in range(21)]
        for name in names:
            self.add_subagent("default-session", name)
        self.refused("round", *self.round_flags(*names))
        self.ok("round", *self.round_flags(*names[:20]))

    def test_the_other_events_need_no_session(self):
        self.write_ledger("feature", [round_event(n) for n in range(1, 6)])
        self.ok("finding", *FINDING, env=self.NO_SESSION)
        self.ok("verdict", *VERDICT, env=self.NO_SESSION)
        self.ok("status", *STATUS, env=self.NO_SESSION)
        self.ok("extension", "--loop", "code-review", "--phase", "correctness", "--rounds", "1", "--quote", "one more round please",
                env=self.NO_SESSION)
        self.ok("phase-commit", "--sha", SHA, env=self.NO_SESSION)

    def test_a_ledger_with_an_unknown_reviewer_still_replays(self):
        self.write_ledger("feature", [round_event(reviewers=("ghost",))])
        result = self.audit("ledger", "show", "--worktree", self.repo, env=self.NO_SESSION)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('"reviewers":["ghost"]', result.stdout.decode().replace(" ", ""))

    def test_the_help_states_the_rule(self):
        for args in (("ledger", "--help"), ("ledger", "round", "--help")):
            text = " ".join(self.audit(*args).stdout.decode().split())
            self.assertIn("each reviewer must be a subagent of the current session (CLAUDE_CODE_SESSION_ID)", text)
            self.assertIn("another id is refused and nothing is written", text)


PLAN = "plan-review-5.3"
GOOD_URL = "https://github.com/o/r"
LINK = ("--from-branch", "src", "--ticket", "T-1")
GH_ARGV = ["pr", "list", "--repo", "o/r", "--head", "src", "--state", "merged", "--json", "number", "--limit", "1"]


class LinkCase(LedgerCase):
    """`audit ledger link`: the origin is a GitHub URL (the check 6 needs a pair), so every ledger path is keyed by self.url."""

    def setUp(self):
        super().setUp()
        self.set_origin(GOOD_URL)
        self.fake_gh("merged")

    def set_origin(self, url):
        self.url = url
        self.git("remote", "set-url", "origin", url)

    def ledger_file(self, branch="feature", url=None):
        return super().ledger_file(branch, url or self.url)

    def source(self, events=None, branch="src"):
        self.write_ledger(branch, [round_event(loop=PLAN)] if events is None else events, url=self.url)

    def link_refused(self, *flags, **kwargs):
        return self.refused("link", *(flags or LINK), **kwargs)


class LinkAcceptTest(LinkCase):
    def test_a_valid_link_is_appended_as_one_line_with_the_exact_keys(self):
        self.source()
        self.ok("link", *LINK)
        [event] = self.written()
        self.assertEqual(list(event), ["kind", "time", "source", "ticket"])
        self.assertEqual((event["kind"], event["source"], event["ticket"]), ("link", "src", "T-1"))
        self.assertEqual(self.gh_calls(), [GH_ARGV])

    def test_each_accepted_origin_form_gives_its_owner_and_repo_to_gh(self):
        forms = ["https://github.com/o/r", "https://github.com/o/r.git", "https://github.com/o/r/", "https://github.com/o/r.git/",
                 "ssh://git@github.com/o/r", "ssh://git@github.com/o/r.git", "git@github.com:o/r", "git@github.com:o/r.git",
                 "git@github.com:o/r/", "https://github.com/o.x_y-z/r.w_1-2"]
        for url in forms:
            with self.subTest(url):
                self.set_origin(url)
                self.source()
                self.ok("link", *LINK)
                pair = url.split("github.com")[1].lstrip("/:").removesuffix("/").removesuffix(".git")
                self.assertEqual(self.gh_calls()[-1], [*GH_ARGV[:3], pair, *GH_ARGV[4:]])
        self.assertEqual(len(self.gh_calls()), len(forms))

    def test_non_ascii_text_is_accepted_in_the_ticket_and_the_source(self):
        self.source(branch="fé/ö")
        self.ok("link", "--from-branch", "fé/ö", "--ticket", "Ünï-1")
        self.assertEqual((self.written()[0]["source"], self.written()[0]["ticket"]), ("fé/ö", "Ünï-1"))

    def test_a_link_after_other_events_is_accepted_and_events_may_follow_it(self):
        self.source()
        self.ok("round", *ROUND)
        self.ok("link", *LINK)
        self.ok("round", "--loop", "code-review", "--phase", "correctness", "--round", "2", "--reviewer", "rev1")
        self.assertEqual([event["kind"] for event in self.written()], ["round", "link", "round"])


class LinkRefuseTest(LinkCase):
    def test_a_link_to_the_own_branch_is_refused_before_any_other_check(self):
        message = self.link_refused("--from-branch", "feature", "--ticket", "T-1")
        self.assertIn("--from-branch", message)
        self.assertIn("own branch", message)
        self.assertEqual(self.gh_calls(), [])

    def test_a_missing_source_ledger_is_refused(self):
        self.assertIn("no ledger for src", self.link_refused())
        self.write_ledger("src", [round_event(loop=PLAN)], url=os.path.join(self.root, "elsewhere.git"))  # keyed by another remote
        self.assertIn("no ledger for src", self.link_refused())
        self.assertEqual(self.gh_calls(), [])

    def test_an_invalid_source_ledger_is_refused(self):
        self.source(["not json"])
        self.assertIn("invalid", self.link_refused())
        self.assertEqual(self.gh_calls(), [])

    def test_a_source_without_a_plan_review_round_is_refused(self):
        self.source([round_event(), round_event(loop="plan-review-3")])
        self.assertIn(PLAN, self.link_refused())
        self.assertEqual(self.gh_calls(), [])

    def test_a_source_that_holds_a_link_is_refused(self):
        self.source([round_event(loop=PLAN), link_event(source="older")])
        self.assertIn("holds a link", self.link_refused())
        self.assertEqual(self.gh_calls(), [])

    def test_a_second_link_is_refused_before_gh_runs(self):
        self.source()
        self.write_ledger("feature", [link_event(source="older")], url=self.url)
        self.assertIn("already holds a link", self.link_refused())
        self.assertEqual(self.gh_calls(), [])

    def test_an_invalid_own_ledger_is_refused_before_gh_runs(self):
        self.source()
        self.write_ledger("feature", ["not json"], url=self.url)
        self.assertIn("the ledger holds an invalid line", self.link_refused())
        self.assertEqual(self.gh_calls(), [])

    def test_the_first_failing_check_gives_the_message(self):
        self.write_ledger("feature", [link_event(source="older")], url=self.url)  # check 5 fails, and so does check 2
        self.assertIn("no ledger for src", self.link_refused())
        self.assertEqual(self.gh_calls(), [])
        self.source()  # check 5 fails, and so would check 6 (not merged)
        self.gh_mode("not-merged")
        self.assertIn("already holds a link", self.link_refused())
        self.assertEqual(self.gh_calls(), [])
        self.assertIn("own branch", self.link_refused("--from-branch", "feature", "--ticket", "T-1"))  # checks 1 and 5 fail

    def test_an_unmerged_source_is_refused(self):
        self.source()
        self.gh_mode("not-merged")
        self.assertIn("no merged PR", self.link_refused())
        self.assertEqual(self.gh_calls(), [GH_ARGV])

    def test_a_gh_that_fails_or_prints_bad_output_is_refused(self):
        self.source()
        for mode, text in (("error", "exited with status 1"), ("bad", "not the expected JSON")):
            with self.subTest(mode):
                self.gh_mode(mode)
                self.assertIn(text, self.link_refused())
        self.assertEqual(len(self.gh_calls()), 2)

    def test_gh_output_that_is_not_an_array_of_objects_with_an_integer_number_is_refused(self):
        self.source()
        for output in ('{"number":1}', '[{"number":"1"}]', '[{"number":true}]', "[1]", "[{}]", "null"):
            with self.subTest(output):
                with open(os.path.join(self.root, "fake-gh", "gh"), "w") as handle:
                    handle.write(f"#!{sys.executable}\nprint({output!r})\n")
                self.assertIn("not the expected JSON", self.link_refused())

    def test_a_missing_gh_is_refused(self):
        self.source()
        bin_dir = os.path.join(self.root, "no-gh")
        os.mkdir(bin_dir)
        os.symlink(shutil.which("git"), os.path.join(bin_dir, "git"))
        self.assertIn("gh", self.link_refused(env={"PATH": bin_dir}))

    def test_a_gh_that_does_not_return_within_20_seconds_is_refused(self):
        self.source()
        self.gh_mode("sleep:30")
        self.assertIn("20 seconds", self.link_refused())
        self.assertEqual(self.gh_calls(), [GH_ARGV])

    def test_an_origin_that_gives_no_owner_and_repo_is_refused_and_gh_does_not_run(self):
        urls = {
            "another host": "https://gitlab.com/o/r", "host in capitals": "https://GitHub.com/o/r", "http": "http://github.com/o/r",
            "git scheme": "git://github.com/o/r", "a port": "https://github.com:443/o/r", "a port in the ssh URL": "ssh://git@github.com:22/o/r",
            "another user": "ssh://other@github.com/o/r", "another user, scp-like": "other@github.com:o/r", "userinfo on https": "https://u@github.com/o/r",
            "a local path": "/srv/git/o/r.git", "a missing part": "https://github.com/o", "an extra path part": "https://github.com/o/r/x",
            "a path prefix": "git@github.com:pre/o/r", "a leading slash": "git@github.com:/o/r", "a query": "https://github.com/o/r?x=1",
            "a fragment": "https://github.com/o/r#f", "repo/.git": "https://github.com/o/r/.git", "owner dot": "https://github.com/./r",
            "owner dot dot": "https://github.com/../r", "repo dot": "https://github.com/o/.", "repo dot dot": "https://github.com/o/..",
            "an empty repo": "https://github.com/o/.git", "a bad character": "https://github.com/o/r s",
        }
        for name, url in urls.items():
            with self.subTest(name):
                self.set_origin(url)
                self.source()
                message = self.link_refused()
                self.assertIn("owner/repo", message)
                self.assertIn(url, message)
        self.assertEqual(self.gh_calls(), [])

    def test_a_bad_ticket_key_is_refused(self):
        self.source()
        for ticket in ("", "x" * 65, "a\nb", "a\tb", "a\x7fb"):
            with self.subTest(repr(ticket)):
                self.assertIn("malformed event", self.link_refused("--from-branch", "src", "--ticket", ticket))
        self.assertEqual(self.gh_calls(), [])
        self.ok("link", "--from-branch", "src", "--ticket", "x" * 64)

    def test_a_bad_source_name_is_refused(self):
        for name in ("", "x" * 256, "a\nb", "a\x1fb"):
            with self.subTest(repr(name)):
                self.source(branch=name or "x")
                self.assertIn("malformed event", self.link_refused("--from-branch", name, "--ticket", "T-1"))
        self.assertEqual(self.gh_calls(), [])

    def test_a_missing_or_repeated_flag_is_refused(self):
        self.source()
        cases = {
            "no --from-branch": ("--ticket", "T-1"),
            "no --ticket": ("--from-branch", "src"),
            "no flags": (),
            "--from-branch twice": (*LINK, "--from-branch", "src"),
            "--ticket twice": (*LINK, "--ticket", "T-1"),
        }
        for name, flags in cases.items():
            with self.subTest(name):
                message = self.refused("link", *flags)
                self.assertNotIn("--source", message)
                self.assertTrue(message.startswith("usage:"))
        self.assertEqual(self.gh_calls(), [])

    def test_the_flags_of_other_events_are_refused_on_link_and_the_link_flags_on_other_events(self):
        self.source()
        for flags in (("--loop", "code-review"), ("--sha", SHA), ("--reviewer", "rev1"), ("--status", "fixed"), ("--result", "confirmed")):
            with self.subTest(flags):
                message = self.link_refused(*LINK, *flags)
                self.assertIn("not allowed", message)
        self.assertNotIn("--source", self.link_refused(*LINK, "--sha", SHA))
        self.assertIn("--from-branch", self.refused("round", *ROUND, "--from-branch", "src"))
        self.assertIn("--ticket", self.refused("status", *STATUS, "--ticket", "T-1"))
        self.assertIn("--from-branch", self.refused("phase-commit", "--sha", SHA, "--from-branch", "src", "--ticket", "T-1"))
        self.assertEqual(self.gh_calls(), [])

    def test_the_refusals_of_every_event_hold_for_link(self):
        self.source()
        self.git("checkout", "--detach")
        self.link_refused()
        self.git("checkout", "feature")
        self.git("remote", "rename", "origin", "other")
        self.link_refused()
        self.link_refused(worktree=self.root)
        self.assertEqual(self.gh_calls(), [])


class LinkLockTest(LinkCase):
    def start_link(self):
        """Start the link call and wait until the fake gh has recorded its argv, so that gh is running."""
        process = subprocess.Popen([sys.executable, "-I", AUDIT, "ledger", "link", "--worktree", self.repo, *LINK], env=self.env,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(process.wait)
        deadline = time.monotonic() + 10
        while not self.gh_calls() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual(self.gh_calls(), [GH_ARGV])
        return process

    def test_gh_does_not_run_under_the_lock_of_the_own_ledger(self):
        self.source()
        self.gh_mode("sleep:8")  # longer than the 5 seconds that a call waits for the lock
        process = self.start_link()
        self.ok("round", *ROUND)
        stdout, stderr = process.communicate()
        self.assertEqual((process.returncode, stdout), (0, b"ok link\n"), stderr)
        self.assertEqual([event["kind"] for event in self.written()], ["round", "link"])

    def test_check_5_is_repeated_under_the_lock(self):
        self.source()
        self.gh_mode("sleep:8")
        process = self.start_link()
        self.write_ledger("feature", [link_event(source="older")], url=self.url)  # another call links while gh runs
        before = self.raw()
        stdout, stderr = process.communicate()
        self.assertEqual((process.returncode, stdout), (2, b""), stderr)
        self.assertIn("this ledger already holds a link: a branch continues exactly one branch", stderr.decode())
        self.assertEqual(self.raw(), before)
        self.assertEqual(len(self.written()), 1)


class LinkReplayTest(LinkCase):
    def test_a_hand_written_bad_link_line_refuses_the_next_append_and_the_ledger_is_unavailable(self):
        bad = {
            "missing key": {"kind": "link", "time": EARLY, "source": "src"},
            "extra key": {**link_event(), "sha": SHA},
            "empty ticket": link_event(ticket=""),
            "ticket too long": link_event(ticket="x" * 65),
            "control character in the source": link_event(source="a\nb"),
            "source not a string": link_event(source=1),
            "second link": None,
        }
        for name, line in bad.items():
            with self.subTest(name):
                self.write_ledger("feature", [link_event(), link_event()] if line is None else [line], url=self.url)
                self.assertIn("the ledger holds an invalid line", self.refused("round", *ROUND))
                show = self.audit("ledger", "show", "--worktree", self.repo)
                self.assertEqual(show.returncode, 2)
                self.assertIn("ledger unavailable", show.stdout.decode() + show.stderr.decode())
                self.assertIn("ledger unavailable", self.audit("check", "--worktree", self.repo, "--base", "main").stdout.decode())

    def test_the_help_and_the_usage_name_link_and_its_flags_and_checks(self):
        text = self.audit("ledger", "--help").stdout.decode()
        for word in ("link", "--from-branch", "--ticket", "merged PR", "plan-review-5.3"):
            self.assertIn(word, text)
        usage = self.audit("nope").stderr.decode()
        self.assertIn("audit ledger link --worktree <path> --from-branch <branch> --ticket <id>", usage)


class LinkedShowTest(LedgerCase):
    """`audit ledger show` after the own events: the linked block, read live from the source ledger."""

    HEADER = "linked from src ticket T-1"
    UNAVAILABLE = "linked ledger unavailable: "

    def own(self, *extra):
        self.write_ledger("feature", [round_event(), link_event(), *extra])
        return [round_event(), link_event(), *extra]

    def show(self):
        return self.audit("ledger", "show", "--worktree", self.repo)

    def assert_block(self, block):
        events = self.own()
        result = self.show()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, b"")
        self.assertEqual(result.stdout.decode().splitlines(), ["ledger"] + self.compact(events) + block)

    def test_the_block_holds_only_the_plan_review_events_and_the_status_events_of_those_findings_in_source_order(self):
        plan = [round_event(loop=PLAN), finding_event("P1", loop=PLAN, kind="Blocking"), finding_event("P2", loop=PLAN, kind="Minor")]
        source = [round_event(), plan[0], finding_event("C1"), plan[1], verdict_event("C1"), status_event("C1"), plan[2],
                  status_event("P1"), round_event(loop="plan-review-3"), finding_event("Q1", loop="plan-review-3", kind="Minor"),
                  status_event("Q1", status="deferred"), round_event(loop=PLAN, phase="final"), status_event("P2", status="deferred")]
        self.write_ledger("src", source)
        self.assert_block([self.HEADER] + self.compact([plan[0], plan[1], plan[2], status_event("P1"), round_event(loop=PLAN, phase="final"),
                                                         status_event("P2", status="deferred")]))

    def test_the_other_events_of_the_source_do_not_appear(self):
        self.write_ledger("src", [round_event(loop=PLAN), round_event(), finding_event("C1"), verdict_event("C1"), status_event("C1"),
                                  {"kind": "phase-commit", "time": EARLY, "sha": SHA}])
        shown = self.show().stdout.decode()
        for text in ('"C1"', '"verdict"', '"phase-commit"', SHA):
            with self.subTest(text):
                self.assertNotIn(text, shown)

    def test_a_missing_source_ledger(self):
        self.assert_block([self.UNAVAILABLE + "no ledger for src"])

    def test_an_invalid_source_ledger_names_the_replay_problem(self):
        self.write_ledger("src", [round_event(loop=PLAN), "{not json"])
        self.assert_block([self.UNAVAILABLE + "ledger of src is invalid (line 2: not JSON)"])

    def test_a_source_ledger_that_is_not_utf8_or_not_readable_is_invalid(self):
        os.makedirs(self.runtime, exist_ok=True)
        os.chmod(self.runtime, 0o700)
        with open(self.ledger_file("src"), "wb") as handle:
            handle.write(b"\xff\xfe\n")
        self.own()
        prefix = self.UNAVAILABLE + "ledger of src is invalid ("
        self.assertTrue(self.show().stdout.decode().splitlines()[-1].startswith(prefix))
        os.unlink(self.ledger_file("src"))
        os.mkdir(self.ledger_file("src"))
        self.assertTrue(self.show().stdout.decode().splitlines()[-1].startswith(prefix))

    def test_a_source_without_a_plan_review_round_even_an_empty_one(self):
        for name, events in {"other loop": [round_event()], "empty file": [],
                             "only a finding of another loop": [round_event(loop="plan-review-3"), finding_event("Q1", loop="plan-review-3")]}.items():
            with self.subTest(name):
                self.write_ledger("src", events)
                self.assert_block([self.UNAVAILABLE + "no plan-review-5.3 round in src"])

    def test_a_source_that_holds_a_link(self):
        self.write_ledger("src", [round_event(loop=PLAN), link_event(source="older")])
        self.assert_block([self.UNAVAILABLE + "src holds a link"])

    def test_two_causes_at_once_print_the_first(self):
        self.write_ledger("src", [link_event(source="older")])  # a link and no plan-review-5.3 round
        self.assert_block([self.UNAVAILABLE + "no plan-review-5.3 round in src"])

    def test_the_source_is_read_live_at_each_call(self):
        self.own()
        self.write_ledger("src", [round_event(loop=PLAN)])
        self.assertEqual(self.show().stdout.decode().splitlines()[-2:], [self.HEADER, self.compact([round_event(loop=PLAN)])[0]])
        os.unlink(self.ledger_file("src"))
        self.assertEqual(self.show().stdout.decode().splitlines()[-1], self.UNAVAILABLE + "no ledger for src")

    def test_the_link_event_is_an_own_event_and_the_block_lines_are_not(self):
        self.write_ledger("src", [round_event(loop=PLAN)])
        events = self.own()
        lines = self.show().stdout.decode().splitlines()
        self.assertEqual(lines[1:1 + len(events)], self.compact(events))
        self.assertEqual(lines[1 + len(events)], self.HEADER)

    def test_an_unavailable_own_ledger_keeps_exit_status_2_and_no_block(self):
        self.write_ledger("src", [round_event(loop=PLAN)])
        self.write_ledger("feature", [round_event(), link_event(), link_event()])
        result = self.show()
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr, b"")
        self.assertEqual(len(result.stdout.decode().splitlines()), 1)
        self.assertTrue(result.stdout.decode().startswith("ledger unavailable: invalid ledger: line 3:"), result.stdout)

    def test_a_branch_with_no_link_prints_the_old_output(self):
        events = [round_event(), finding_event()]
        self.write_ledger("feature", events)
        self.write_ledger("src", [round_event(loop=PLAN)])
        self.assertEqual(self.show().stdout.decode().splitlines(), ["ledger"] + self.compact(events))

    def test_show_writes_nothing_and_creates_no_lock_file_with_a_link(self):
        self.write_ledger("src", [round_event(loop=PLAN)])
        self.own()
        names = sorted(os.listdir(self.runtime))
        before = {name: pathlib.Path(self.runtime, name).read_bytes() for name in names}
        self.assertEqual(self.show().returncode, 0)
        self.assertEqual(sorted(os.listdir(self.runtime)), names)
        self.assertEqual({name: pathlib.Path(self.runtime, name).read_bytes() for name in names}, before)
        self.assertEqual([name for name in names if name.endswith(".lock")], [])


if __name__ == "__main__":
    unittest.main()
