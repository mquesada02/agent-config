import json
import os
import unittest

from cleanup_support import CleanupCase, git

FLAG = "--closed-unmerged"


class ClosedUnmergedTest(CleanupCase):
    def merged_key(self):
        return f"gh pr list --head {self.BRANCH} --state merged --json number,headRefOid,baseRefName"

    def closed_key(self):
        return f"gh pr list --head {self.BRANCH} --state closed --json number,headRefOid,baseRefName,mergedAt"

    def stub_prs(self, merged=(), closed=()):
        self.stub(self.merged_key(), json.dumps(list(merged)))
        self.stub(self.closed_key(), json.dumps(list(closed)))

    def closed_pr(self, number=9, tip=None, base="main", merged_at=None):
        return {"number": number, "headRefOid": tip or self.tip, "baseRefName": base, "mergedAt": merged_at}

    def test_the_flag_removes_everything_for_a_pr_closed_without_a_merge(self):
        self.stub_prs(closed=[self.closed_pr()])
        result = self.run_cleanup(FLAG, self.wt)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        names = [line.split(":")[0] for line in self.lines(result)]
        for name in ("Remote branch", "Switch and pull", "Worktree", "Local branch"):
            self.assertIn(name, names)
        self.assertIn("pull/9/head", self.starts(result, "Closed unmerged")[0])
        self.assertFalse(self.remote_has(self.BRANCH))
        self.assertFalse(self.local_has(self.BRANCH))
        self.assertFalse(os.path.exists(self.wt))

    def test_the_flag_passes_when_the_branch_is_absent_on_origin_and_the_pull_ref_holds_the_tip(self):
        self.stub_prs(closed=[self.closed_pr()])
        git("push", "-q", "origin", f"{self.tip}:refs/pull/9/head", cwd=self.wt, env=self.env)
        git("push", "-q", "origin", "--delete", self.BRANCH, cwd=self.wt, env=self.env)
        result = self.run_cleanup(FLAG, self.wt)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(os.path.exists(self.wt))

    def test_without_the_flag_the_closed_pr_is_refused_and_nothing_changes(self):
        self.stub_prs(closed=[self.closed_pr()])
        result = self.run_cleanup(self.wt)
        self.assertEqual(result.returncode, 1)
        self.assertTrue(self.starts(result, "Merged: no merged PR"))
        self.assert_unchanged()

    def test_an_open_pr_at_the_tip_is_refused(self):
        self.stub_prs()
        result = self.run_cleanup(FLAG, self.wt)
        self.assertEqual(result.returncode, 1)
        self.assertTrue(self.starts(result, "Closed unmerged: no PR closed without a merge"))
        self.assert_unchanged()

    def test_no_pr_at_the_tip_is_refused(self):
        self.stub_prs(closed=[self.closed_pr(tip="0" * 40)])
        result = self.run_cleanup(FLAG, self.wt)
        self.assertEqual(result.returncode, 1)
        self.assertTrue(self.starts(result, "Closed unmerged: no PR closed without a merge"))
        self.assert_unchanged()

    def test_a_closed_pr_that_has_a_merge_date_is_refused(self):
        self.stub_prs(closed=[self.closed_pr(merged_at="2026-12-01T00:00:00Z")])
        result = self.run_cleanup(FLAG, self.wt)
        self.assertEqual(result.returncode, 1)
        self.assert_unchanged()

    def test_closed_prs_with_different_bases_are_refused(self):
        self.stub_prs(closed=[self.closed_pr(9, base="main"), self.closed_pr(10, base="develop")])
        result = self.run_cleanup(FLAG, self.wt)
        self.assertEqual(result.returncode, 1)
        self.assertTrue(self.starts(result, "Closed unmerged: matching PRs have different base branches"))
        self.assert_unchanged()

    def test_an_unreadable_closed_list_is_refused(self):
        self.stub_prs()
        self.stub(self.closed_key(), "not json")
        result = self.run_cleanup(FLAG, self.wt)
        self.assertEqual(result.returncode, 1)
        self.assertTrue(self.starts(result, "Closed unmerged: could not read"))
        self.assert_unchanged()

    def test_a_dirty_worktree_is_still_refused_with_the_flag(self):
        self.stub_prs(closed=[self.closed_pr()])
        with open(os.path.join(self.wt, "work.txt"), "w") as f:
            f.write("changed")
        result = self.run_cleanup(FLAG, self.wt)
        self.assertEqual(result.returncode, 1)
        self.assertTrue(self.starts(result, "Clean"))
        self.assertEqual(self.rm_calls(), [])

    def test_a_merged_pr_at_the_tip_keeps_the_normal_path_with_the_flag(self):
        self.stub_prs(merged=[{"number": 7, "headRefOid": self.tip, "baseRefName": "main"}])
        result = self.run_cleanup(FLAG, self.wt)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.starts(result, "Closed unmerged"), [])
        self.assertNotIn(self.closed_key(), self.calls())
        self.assertFalse(os.path.exists(self.wt))


if __name__ == "__main__":
    unittest.main()
