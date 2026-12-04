# `audit run-declared` and the S2 acceptance of its transcript runs.
import glob
import os
import unittest

from audit_support import AUDIT, notification_user_row, result_row
from test_transcripts import TranscriptCase

HIDDEN = "hidden-value-7f3a"
HELPER = "python3 -I {audit} run-declared --worktree {wt}"
MENTION = 'orca orchestration send --body "Re-ran the audit run-declared helper"'  # a call that only says the word


class RunDeclaredTest(TranscriptCase):
    def test_it_runs_the_declared_command_in_the_worktree_root_and_prints_no_command_text(self):
        self.fake_gh()
        self.test_command = f"echo ran-in-$(pwd) # {HIDDEN}"
        self.branch()
        result = self.audit("run-declared", "--worktree", self.wt, cwd=self.tmp)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.decode().strip(), f"ran-in-{os.path.realpath(self.wt)}")
        self.assertNotIn(HIDDEN, (result.stdout + result.stderr).decode())
        self.assertEqual(self.gh_calls(), [])  # no network tool
        self.assertEqual(glob.glob(os.path.join(self.runtime, "ledger-*")), [])  # no ledger event

    def test_it_returns_the_exit_status_of_the_declared_command(self):
        for status in (0, 1, 3):
            with self.subTest(status=status):
                self.setUp()
                self.test_command = f"touch marker.txt && exit {status}"
                self.branch()
                self.assertEqual(self.audit("run-declared", "--worktree", self.wt, cwd=self.tmp).returncode, status)
                self.assertTrue(os.path.exists(os.path.join(self.wt, "marker.txt")))

    def test_a_declaration_problem_none_and_a_bad_command_line_are_refused_with_status_2(self):
        for command in ("none", None):
            with self.subTest(declared=command):
                self.setUp()
                self.test_command = command or "make test"
                self.branch({} if command else {"CLAUDE.md": "# no section\n"})
                result = self.audit("run-declared", "--worktree", self.wt)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, b"")
                self.assertNotIn("make test", result.stderr.decode())
        self.test_command = "touch marker.txt"
        for args in ((), ("--worktree",), ("--worktree", "relative"), ("--worktree", self.wt, "extra"), (self.wt,)):
            with self.subTest(args=args):
                self.assertEqual(self.audit("run-declared", *args).returncode, 2)
        self.assertFalse(os.path.exists(os.path.join(self.wt, "marker.txt")))


    def test_the_usage_text_says_the_worktree_is_a_literal_absolute_path(self):
        result = self.audit()
        self.assertEqual(result.returncode, 2)
        self.assertIn("audit run-declared --worktree <literal absolute path>", result.stderr.decode())


class S2HelperTest(TranscriptCase):
    def fill(self, template):
        """`template` with {wt}, {audit} and {other} replaced; the worktree is new after each setUp."""
        return template.replace("{wt}", self.wt).replace("{audit}", AUDIT).replace("{other}", os.path.join(self.tmp, "other"))

    def s2(self, *rows, edit_first=True):
        self.register_session("s1", [self.own_edit("e1", 10), *rows] if edit_first else [*rows, self.own_edit("e1", 10)])
        return self.items()

    def ran(self, template, call_id="b1", seconds=20, is_error=None, **extra):
        return [self.run_row(self.fill(template), call_id, seconds, **extra), result_row(call_id, seconds + 1, is_error=is_error)]

    def each(self, templates, rows, result, text=None):
        for template in templates:
            with self.subTest(command=template):
                self.setUp()
                os.mkdir(os.path.join(self.tmp, "other"))
                self.assert_item(self.s2(*rows(template)), "S2", result, text)

    def test_a_helper_run_after_the_last_edit_passes_in_each_accepted_form(self):
        self.each((HELPER, HELPER.replace("{audit}", "~/.claude/hooks/workflow-audit/audit"), HELPER.replace("{audit}", os.path.realpath(AUDIT)),
                   "cd {wt} && " + HELPER, "git status && " + HELPER), self.ran, "pass")

    def test_a_helper_run_with_the_redact_pre_suffix_passes_when_its_stdout_is_clean(self):
        self.each((HELPER + " || echo command-failed",),
                  lambda template: [self.run_row(self.fill(template), "b1", 20), result_row("b1", 21, stdout="OK")], "pass")

    def test_a_background_helper_run_passes_on_its_notification_and_fails_on_a_failed_one(self):
        for notice, verdict in ((notification_user_row("b1"), "pass"), (notification_user_row("b1", status="failed", code=1), "fail")):
            self.each((HELPER,), lambda template: [*self.ran(template, background=True), notice], verdict)

    def test_a_helper_run_counts_from_any_shell_folder(self):
        for cwd in ("{other}", "/", "{wt}/sub"):
            for background, notices in ((False, ()), (True, (notification_user_row("b1"),))):
                with self.subTest(cwd=cwd, background=background):
                    self.setUp()
                    os.mkdir(os.path.join(self.tmp, "other"))
                    self.assert_item(self.s2(*self.ran(HELPER, cwd=self.fill(cwd), background=background), *notices), "S2", "pass")

    def test_a_helper_run_after_a_cd_to_the_worktree_counts_from_any_shell_folder(self):
        self.each(("cd {wt} && " + HELPER, "git -C {wt} status && " + HELPER), lambda template: self.ran(template, cwd="/"), "pass")

    def test_a_step_before_a_helper_run_keeps_its_rule_whatever_the_shell_folder(self):
        for template, cause in (("cd {other} && " + HELPER, "other than the audited worktree"), ("echo hi && " + HELPER, "not allowed"),
                                ("git status && " + HELPER, "does not run in the audited worktree")):
            with self.subTest(command=template):
                self.setUp()
                os.mkdir(os.path.join(self.tmp, "other"))
                self.assert_item(self.s2(*self.ran(template, cwd="/")), "S2", "fail", cause)

    def test_a_direct_run_outside_the_root_fails_and_its_cause_names_the_cd_step(self):
        os.mkdir(os.path.join(self.wt, "sub"))
        self.assert_item(self.s2(*self.ran("make test", cwd=os.path.join(self.wt, "sub"))), "S2", "fail",
                         "a `cd <the worktree root> &&` step before it is allowed")

    def test_a_refused_helper_run_keeps_its_cause_before_a_call_that_only_mentions_the_word(self):
        os.mkdir(os.path.join(self.tmp, "other"))
        rows = [*self.ran("cd {other} && " + HELPER, call_id="b1", seconds=20), *self.ran(MENTION, call_id="b2", seconds=30)]
        self.assert_item(self.s2(*rows), "S2", "fail", "other than the audited worktree")

    def test_a_refused_direct_run_keeps_its_cause_before_a_later_mention(self):
        os.mkdir(os.path.join(self.wt, "sub"))
        rows = [*self.ran("make test", call_id="b1", seconds=20, cwd=os.path.join(self.wt, "sub")), *self.ran(MENTION, call_id="b2", seconds=30)]
        self.assert_item(self.s2(*rows), "S2", "fail", "root folder of the audited worktree")

    def test_with_only_mention_calls_the_cause_is_the_mention_cause(self):
        self.assert_item(self.s2(*self.ran(MENTION)), "S2", "fail", "the `run-declared` call is not `python3 -I")

    def test_a_helper_call_with_a_non_literal_worktree_gets_its_own_cause_after_a_redirected_run(self):
        cause = "does not name the audited worktree as a literal absolute path"
        for word in ("$PWD", '"$PWD"', "~/x", "$(pwd)", "`pwd`", "${PWD}", "{wt}$X", ".", "wt", "../wt", '"{wt}"'):
            for prefix in ("", "cd {wt} && "):
                with self.subTest(word=word, prefix=prefix):
                    self.setUp()
                    template = prefix + HELPER.replace("{wt}", word)
                    rows = [*self.ran("make test > out.txt", call_id="b1", seconds=20), *self.ran(template, call_id="b2", seconds=30)]
                    self.assert_item(self.s2(*rows), "S2", "fail", cause)

    def test_a_non_literal_helper_call_alone_gets_its_own_cause_and_never_passes(self):
        self.assert_item(self.s2(*self.ran(HELPER.replace("{wt}", "$PWD"))), "S2", "fail", "does not name the audited worktree as a literal absolute path")

    def test_a_literal_helper_call_after_a_non_literal_one_passes(self):
        rows = [*self.ran(HELPER.replace("{wt}", "$PWD"), call_id="b1", seconds=20), *self.ran(HELPER, call_id="b2", seconds=30)]
        self.assert_item(self.s2(*rows), "S2", "pass")

    def test_a_helper_call_with_a_bad_form_but_a_literal_worktree_keeps_its_current_cause(self):
        self.assert_item(self.s2(*self.ran(HELPER + " extra")), "S2", "fail", "the `run-declared` call is not `python3 -I")

    def test_a_literal_worktree_with_attached_punctuation_keeps_the_generic_cause(self):
        for suffix in (">log", ";echo done", "|tail"):
            with self.subTest(suffix=suffix):
                self.setUp()
                items = self.s2(*self.ran(HELPER + suffix))
                self.assert_item(items, "S2", "fail", "the `run-declared` call is not `python3 -I")
                self.assertNotIn("literal absolute path", items["S2"]["evidence"])

    def test_a_helper_run_before_the_last_edit_or_with_an_error_status_fails(self):
        self.setUp()
        self.assert_item(self.s2(*self.ran(HELPER, call_id="b0", seconds=5), edit_first=False), "S2", "fail", "only before the last edit")
        self.each((HELPER,), lambda template: self.ran(template, is_error=True), "fail", "failed")

    def test_a_helper_run_for_another_worktree_or_in_a_bad_form_does_not_count(self):
        forms = (HELPER.replace("{wt}", "{other}"), HELPER.replace("{wt}", "."), HELPER.replace("{wt}", "{wt}/../{wt}"),
                 HELPER.replace("python3 -I", "python3"), HELPER.replace("{audit}", "/elsewhere/audit"), HELPER.replace("{audit}", "audit"),
                 HELPER + " extra", HELPER + " | tail -1", HELPER + " > out.txt", HELPER + " && ls", "FOO=1 " + HELPER,
                 "bash -c '" + HELPER + "'", "echo " + HELPER, HELPER.replace(" --worktree ", " --worktree="))
        self.each(forms, self.ran, "fail")


if __name__ == "__main__":
    unittest.main()
