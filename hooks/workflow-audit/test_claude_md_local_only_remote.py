# Text test of issue #1251: CLAUDE.md section 10 tells the session to start a new session when a local-only repo gets a remote.
import unittest

from test_claude_md import ROOT_CLAUDE_MD, RuleTextCase, read, section

LOCAL_ONLY_LINE = ("- A local-only repo (a git repo with no remote) is worked in place, on a "
                   "`<type>/<description>` branch, with no Orca worktree and no cleanup command.\n")


class LocalOnlyGetsRemoteTest(RuleTextCase):
    def setUp(self):
        self.text = section(read(ROOT_CLAUDE_MD), 10)

    def test_new_session_rule_follows_the_local_only_line(self):
        rule = ("- When a local-only repo gets a remote, start the next task of that repo in a new session. "
                "Audit check S1 reads the whole session transcript and counts the earlier in-place edits "
                "as edits outside the worktree.\n")
        self.assertIn(LOCAL_ONLY_LINE + rule, self.text)


if __name__ == "__main__":
    unittest.main()
