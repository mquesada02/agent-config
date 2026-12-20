# A repo with no remote (local-only): `audit ledger` keys the ledger by the repo path; every check that needs a remote refuses.
import os
import unittest

from audit_support import PASSING_LLM, AuditCase, round_event

ROUND = ("--loop", "code-review", "--phase", "correctness", "--round", "1", "--reviewer", "rev1")
FINDING = ("--id", "I1", "--loop", "code-review", "--phase", "correctness", "--round", "1", "--loc", "a.py:3",
           "--type", "Minor", "--reason", "it is slow")
STATUS = ("--finding", "I1", "--status", "deferred", "--loop", "code-review")
MESSAGE = b"this repo has no remote (local-only)"


class LocalOnlyCase(AuditCase):
    default_ledger = False

    def setUp(self):
        super().setUp()
        self.start_branch("feature", "feat: a")
        self.git("remote", "remove", "origin")

    def local_key(self):
        return "local-only\0" + os.path.realpath(os.path.join(self.main, ".git"))

    def local_ledger_file(self, branch="feature"):
        return self.ledger_file(branch, url=self.local_key())

    def ok(self, kind, *flags):
        result = self.ledger(kind, *flags)
        self.assertEqual(result.returncode, 0, result.stderr)

    def report(self):
        return self.audit("ledger", "report", "--worktree", self.repo, env={"CLAUDE_CODE_SESSION_ID": "default-session"})


class LedgerTest(LocalOnlyCase):
    def test_round_finding_status_and_report_work_without_a_remote(self):
        self.ok("round", *ROUND)
        self.ok("finding", *FINDING)
        self.ok("status", *STATUS)
        self.assertTrue(os.path.exists(self.local_ledger_file()))
        report = self.report()
        self.assertEqual(report.returncode, 0, report.stderr)
        self.assertIn(b"I1", report.stdout)

    def test_two_branches_get_two_ledgers(self):
        self.ok("round", *ROUND)
        self.git("checkout", "-b", "other")
        self.ok("round", *ROUND)
        self.assertTrue(os.path.exists(self.local_ledger_file("feature")))
        self.assertTrue(os.path.exists(self.local_ledger_file("other")))
        self.assertNotEqual(self.local_ledger_file("feature"), self.local_ledger_file("other"))

    def test_a_repo_with_a_remote_keeps_its_ledger_name(self):
        self.git("remote", "add", "origin", self.origin)
        self.ok("round", *ROUND)
        self.assertTrue(os.path.exists(self.ledger_file()))
        self.assertFalse(os.path.exists(self.local_ledger_file()))

    def test_link_is_refused_with_the_local_only_message(self):
        self.write_ledger("src", [round_event(loop="plan-review-5.3")], url=self.local_key())
        result = self.ledger("link", "--from-branch", "src", "--ticket", "T-1")
        self.assertEqual(result.returncode, 2)
        self.assertIn(MESSAGE, result.stderr)
        self.assertNotIn(b"\0", result.stderr)

    def test_a_remote_other_than_origin_is_still_refused(self):
        self.git("remote", "add", "other", self.origin)
        result = self.ledger("round", *ROUND)
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"no remote URL for origin", result.stderr)
        self.assertFalse(os.path.exists(self.local_ledger_file()))


class RemoteCommandsTest(LocalOnlyCase):
    def assert_local_only_refusal(self, result):
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn(MESSAGE, result.stderr)
        self.assertIn(b"CLAUDE.md section 6 step 5", result.stderr)
        self.assertEqual(self.record_files(), [])

    def test_check_is_refused(self):
        self.assert_local_only_refusal(self.audit("check", "--worktree", self.repo, "--base", "main"))

    def test_record_is_refused(self):
        self.assert_local_only_refusal(self.record())

    def test_the_pr_gate_denies_with_the_local_only_message(self):
        reason = self.denial(self.gate("gh pr create --title t --body b"))
        self.assertIsNotNone(reason)
        self.assertTrue(reason.startswith("this repo has no remote (local-only)"), reason)

    def test_a_leftover_origin_ref_does_not_change_the_local_only_refusals(self):
        self.git("update-ref", "refs/remotes/origin/feature", "HEAD")
        reason = self.denial(self.gate("gh pr create --title t --body b"))
        self.assertTrue(reason.startswith("this repo has no remote (local-only)"), reason)
        self.assert_local_only_refusal(self.audit("check", "--worktree", self.repo, "--base", "main"))
        self.assert_local_only_refusal(self.record())

    def test_pre_dispatch_is_refused(self):
        self.write_llm({"L1": PASSING_LLM["L1"]})
        self.assert_local_only_refusal(self.audit(
            "record", "--pre-dispatch", "--worktree", self.repo, "--map", "1", "--llm", self.llm_path,
            env={"CLAUDE_CODE_SESSION_ID": "default-session"}))

    def test_small_dispatch_is_refused(self):
        self.assert_local_only_refusal(self.audit(
            "record", "--small-dispatch", "--issue", "1", "--worktree", self.repo,
            env={"CLAUDE_CODE_SESSION_ID": "default-session"}))


if __name__ == "__main__":
    unittest.main()
