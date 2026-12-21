import datetime
import json
import os
import shutil
import unittest

from cleanup_support import CleanupCase, git

FLAG = "--abandon"


class AbandonTest(CleanupCase):
    """Issue #1252: a never-pushed branch with commits and no PR is removed after a verified bundle backup."""

    def setUp(self):
        super().setUp()
        git("push", "-q", "origin", "--delete", self.BRANCH, cwd=self.wt, env=self.env)
        self.stub("gh pr list", "[]")
        self.backup = f"{self.wt}-backup-{datetime.date.today().isoformat()}"

    def stub_prs(self, prs):
        self.stub("gh pr list", json.dumps(prs))

    def assert_kept(self):
        self.assertTrue(os.path.isdir(self.wt))
        self.assertTrue(self.local_has(self.BRANCH))
        self.assertEqual(self.rm_calls(), [])

    def test_a_never_pushed_branch_with_no_pr_is_removed_after_a_verified_bundle(self):
        result = self.run_cleanup(FLAG, self.wt)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        bundle = self.starts(result, "Bundle: ")[0][len("Bundle: "):]
        self.assertEqual(os.path.dirname(bundle), self.backup)
        git("bundle", "verify", bundle, cwd=self.main, env=self.env)
        heads = self.git_out(self.main, "bundle", "list-heads", bundle)
        self.assertIn(f"{self.tip} refs/heads/{self.BRANCH}", heads)
        names = [line.split(":")[0] for line in self.lines(result)]
        for name in ("Remote branch", "Switch and pull", "Worktree", "Local branch"):
            self.assertIn(name, names)
        self.assertIn("Remote branch: skipped, no remote ref", self.lines(result))
        self.assertFalse(os.path.exists(self.wt))
        self.assertFalse(self.local_has(self.BRANCH))
        self.assertEqual(self.git_out(self.main, "branch", "--show-current"), "main")

    def test_the_bundle_holds_every_commit_since_the_base(self):
        self.commit(self.wt, "more.txt")
        tip = self.git_out(self.wt, "rev-parse", "HEAD")
        result = self.run_cleanup(FLAG, self.wt)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        bundle = self.starts(result, "Bundle: ")[0][len("Bundle: "):]
        self.assertIn(f"{tip} refs/heads/{self.BRANCH}", self.git_out(self.main, "bundle", "list-heads", bundle))
        git("fetch", "-q", bundle, f"refs/heads/{self.BRANCH}:refs/heads/restored", cwd=self.main, env=self.env)
        log = self.git_out(self.main, "log", "--format=%s", "main..restored")
        self.assertEqual(log.splitlines(), ["more.txt", "work.txt"])

    def test_a_branch_present_on_origin_is_refused_and_nothing_changes(self):
        git("push", "-q", "origin", self.BRANCH, cwd=self.wt, env=self.env)
        result = self.run_cleanup(FLAG, self.wt)
        self.assertEqual(result.returncode, 1)
        self.assertTrue(self.starts(result, "Abandon: feat is on origin"))
        self.assert_kept()
        self.assertFalse(os.path.exists(self.backup))

    def test_a_pr_of_any_state_is_refused_and_nothing_changes(self):
        for state in ("OPEN", "CLOSED", "MERGED"):
            with self.subTest(state=state):
                self.stub_prs([{"number": 5, "state": state}])
                result = self.run_cleanup(FLAG, self.wt)
                self.assertEqual(result.returncode, 1)
                self.assertTrue(self.starts(result, "Abandon: the branch has a PR (5)"))
                self.assert_kept()
                self.assertFalse(os.path.exists(self.backup))

    def test_the_pr_list_asks_for_every_state(self):
        self.run_cleanup(FLAG, self.wt)
        self.assertIn(f"gh pr list --head {self.BRANCH} --state all --json number,state", self.calls())

    def test_a_tip_already_on_the_base_is_refused_with_the_plain_form_hint(self):
        git("push", "-q", "origin", f"{self.tip}:refs/heads/main", cwd=self.wt, env=self.env)
        result = self.run_cleanup(FLAG, self.wt)
        self.assertEqual(result.returncode, 1)
        self.assertTrue(self.starts(result, "Abandon: the tip ") and "use the plain form" in self.starts(result, "Abandon: the tip ")[0])
        self.assert_kept()
        self.assertFalse(os.path.exists(self.backup))

    def test_an_unreadable_pr_list_is_refused(self):
        self.stub("gh pr list", "not json")
        result = self.run_cleanup(FLAG, self.wt)
        self.assertEqual(result.returncode, 1)
        self.assertTrue(self.starts(result, "Abandon: could not read the PRs"))
        self.assert_kept()

    def test_a_failed_gh_read_is_refused(self):
        self.stub("gh pr list", "", rc=1, stderr="boom")
        result = self.run_cleanup(FLAG, self.wt)
        self.assertEqual(result.returncode, 1)
        self.assertTrue(self.starts(result, "Abandon: could not read the PRs"))
        self.assert_kept()

    def test_an_unreadable_default_branch_is_refused(self):
        self.stub("gh repo view", "", rc=1, stderr="boom")
        result = self.run_cleanup(FLAG, self.wt)
        self.assertEqual(result.returncode, 1)
        self.assertTrue(self.starts(result, "Abandon: could not read the default branch"))
        self.assert_kept()

    def test_a_failed_ls_remote_is_refused(self):
        git("remote", "set-url", "origin", os.path.join(self.root, "missing.git"), cwd=self.main, env=self.env)
        result = self.run_cleanup(FLAG, self.wt)
        self.assertEqual(result.returncode, 1)
        self.assertTrue(self.starts(result, "Abandon: could not read origin"))
        self.assert_kept()
        self.assertFalse(os.path.exists(self.backup))

    def test_a_failed_bundle_write_removes_nothing(self):
        with open(self.backup, "w") as f:
            f.write("a file where the backup folder should be")
        result = self.run_cleanup(FLAG, self.wt)
        self.assertEqual(result.returncode, 1)
        self.assertTrue(self.starts(result, "Abandon: no bundle backup, nothing removed"))
        self.assert_kept()
        self.assertEqual(self.starts(result, "Bundle: "), [])

    def test_with_no_fork_point_the_bundle_holds_the_whole_branch(self):
        real = shutil.which("git")
        shim = os.path.join(self.bin, "git")
        with open(shim, "w") as f:
            f.write(f'#!/bin/sh\ncase " $* " in *" merge-base --is-ancestor "*) ;; *" merge-base "*) exit 1;; esac\nexec {real} "$@"\n')
        os.chmod(shim, 0o755)
        result = self.run_cleanup(FLAG, self.wt)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        bundle = self.starts(result, "Bundle: ")[0][len("Bundle: "):]
        verified = git("bundle", "verify", bundle, cwd=self.main, env=self.env)
        self.assertIn("The bundle records a complete history", verified.stdout + verified.stderr)
        self.assertIn(f"{self.tip} refs/heads/{self.BRANCH}", self.git_out(self.main, "bundle", "list-heads", bundle))

    def test_a_failed_bundle_verify_removes_nothing(self):
        real = shutil.which("git")
        shim = os.path.join(self.bin, "git")
        with open(shim, "w") as f:
            f.write(f'#!/bin/sh\ncase " $* " in *" bundle verify "*) exit 1;; esac\nexec {real} "$@"\n')
        os.chmod(shim, 0o755)
        result = self.run_cleanup(FLAG, self.wt)
        self.assertEqual(result.returncode, 1)
        self.assertTrue(self.starts(result, "Abandon: no bundle backup, nothing removed: git bundle verify failed"))
        self.assertEqual(self.starts(result, "Bundle: "), [])
        self.assert_kept()

    def test_a_dirty_worktree_is_still_refused_and_no_bundle_is_written(self):
        with open(os.path.join(self.wt, "work.txt"), "w") as f:
            f.write("changed")
        result = self.run_cleanup(FLAG, self.wt)
        self.assertEqual(result.returncode, 1)
        self.assertTrue(self.starts(result, "Clean"))
        self.assert_kept()
        self.assertFalse(os.path.exists(self.backup))

    def test_a_combination_with_closed_unmerged_or_base_is_a_usage_error(self):
        for extra in (("--closed-unmerged",), ("--base", "main")):
            with self.subTest(extra=extra):
                result = self.run_cleanup(FLAG, *extra, self.wt)
                self.assertEqual(result.returncode, 1)
                self.assertTrue(result.stdout.startswith("Usage: cleanup"))
                self.assertIn("--abandon", result.stdout)
                self.assertEqual(self.calls(), [])
                self.assert_kept()

    def test_skip_ownership_keeps_its_meaning_with_the_flag(self):
        self.stub_show(parent="other-id")
        refused = self.run_cleanup(FLAG, self.wt)
        self.assertEqual(refused.returncode, 1)
        self.assert_kept()
        result = self.run_cleanup("--skip-ownership", FLAG, self.wt)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(os.path.exists(self.wt))


class PlainFormUnchangedTest(CleanupCase):
    def test_the_plain_form_still_refuses_a_never_pushed_branch_and_writes_no_bundle(self):
        git("push", "-q", "origin", "--delete", self.BRANCH, cwd=self.wt, env=self.env)
        self.stub("gh pr list", "[]")
        result = self.run_cleanup(self.wt)
        self.assertEqual(result.returncode, 1)
        self.assertTrue(self.starts(result, "Merged: no merged PR"))
        self.assertFalse(os.path.exists(f"{self.wt}-backup-{datetime.date.today().isoformat()}"))

    def test_the_usage_text_names_the_abandon_form(self):
        result = self.run_cleanup()
        self.assertEqual(result.returncode, 1)
        self.assertIn("[--closed-unmerged | --abandon]", result.stdout)


if __name__ == "__main__":
    unittest.main()
