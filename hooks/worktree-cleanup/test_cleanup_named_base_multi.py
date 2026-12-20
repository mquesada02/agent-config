# --base settles check 5 when several merged PRs have different base branches (#1207).
import json
import os
import unittest

from cleanup_support import CleanupCase, git


class NamedBaseMultiTest(CleanupCase):
    def setUp(self):
        super().setUp()
        git("push", "-q", "origin", "main:refs/heads/develop", cwd=self.main, env=self.env)

    def assert_refused(self, result, text):
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(text, self.starts(result, "Merged")[0])
        self.assertTrue(os.path.isdir(self.wt))
        self.assertTrue(self.local_has(self.BRANCH))

    def assert_removed(self):
        self.assertFalse(os.path.isdir(self.wt))
        self.assertFalse(self.local_has(self.BRANCH))
        self.assertEqual(self.git_out(self.main, "branch", "--show-current"), "develop")

    def stub_matching(self):
        self.stub_gh_merged(prs=[{"number": 7, "headRefOid": self.tip, "baseRefName": "main"},
                                 {"number": 8, "headRefOid": self.tip, "baseRefName": "develop"}])

    def stub_containing(self):
        self.stub_gh_merged(prs=[])
        git("checkout", "-q", "-b", "coord", self.tip, cwd=self.main, env=self.env)
        self.commit(self.main, "coord.txt")
        head = self.git_out(self.main, "rev-parse", "HEAD")
        for number in (9, 10):
            git("push", "-q", "origin", f"HEAD:refs/pull/{number}/head", cwd=self.main, env=self.env)
        git("checkout", "-q", "main", cwd=self.main, env=self.env)
        self.stub(f"gh pr list --state merged --search {self.tip} --json number,headRefOid,baseRefName",
                  json.dumps([{"number": 9, "headRefOid": head, "baseRefName": "stack-base"},
                              {"number": 10, "headRefOid": head, "baseRefName": "develop"}]))

    def test_matching_prs_with_different_bases_are_refused_without_a_named_base(self):
        self.stub_matching()
        self.assert_refused(self.run_cleanup(self.wt), "matching PRs have different base branches")

    def test_matching_prs_with_different_bases_pass_with_one_of_their_bases(self):
        self.stub_matching()
        result = self.run_cleanup("--base", "develop", self.wt)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_removed()

    def drop_remote_branch_and_push_pull_ref(self, number):
        git("push", "-q", "origin", "--delete", self.BRANCH, cwd=self.main, env=self.env)
        git("push", "-q", "origin", f"{self.tip}:refs/pull/{number}/head", cwd=self.main, env=self.env)

    def test_a_named_base_keeps_only_the_matching_prs_of_that_base(self):
        self.stub_matching()
        self.drop_remote_branch_and_push_pull_ref(7)
        result = self.run_cleanup("--base", "develop", self.wt)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("pull ref of PR 8", self.starts(result, "Pushed")[0])
        self.assertTrue(os.path.isdir(self.wt))

    def test_a_named_base_passes_the_pushed_check_with_the_pull_ref_of_its_pr(self):
        self.stub_matching()
        self.drop_remote_branch_and_push_pull_ref(8)
        result = self.run_cleanup("--base", "develop", self.wt)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_removed()

    def test_matching_prs_with_an_unreadable_base_are_refused_without_a_named_base(self):
        self.stub_gh_merged(prs=[{"number": 7, "headRefOid": self.tip, "baseRefName": None},
                                 {"number": 8, "headRefOid": self.tip, "baseRefName": "main"}])
        self.assert_refused(self.run_cleanup(self.wt), "matching PRs have different base branches")

    def test_a_named_base_ignores_a_matching_pr_with_an_unreadable_base(self):
        self.stub_gh_merged(prs=[{"number": 7, "headRefOid": self.tip, "baseRefName": None},
                                 {"number": 8, "headRefOid": self.tip, "baseRefName": "develop"}])
        result = self.run_cleanup("--base", "develop", self.wt)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_removed()

    def test_matching_prs_with_different_bases_are_refused_with_another_base(self):
        self.stub_matching()
        self.assert_refused(self.run_cleanup("--base", "missing", self.wt), "matching PRs have different base branches")

    def test_containing_prs_with_different_bases_are_refused_without_a_named_base(self):
        self.stub_containing()
        self.assert_refused(self.run_cleanup(self.wt), "contain the tip have different base branches")

    def test_containing_prs_with_different_bases_pass_with_one_of_their_bases(self):
        self.stub_containing()
        result = self.run_cleanup("--base", "develop", self.wt)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_removed()

    def test_containing_prs_with_different_bases_are_refused_with_another_base(self):
        self.stub_containing()
        self.assert_refused(self.run_cleanup("--base", "main", self.wt), "contain the tip have different base branches")


if __name__ == "__main__":
    unittest.main()
