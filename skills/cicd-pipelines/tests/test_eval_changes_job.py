"""The workflow fixtures of the eval cases that forbid COST-03 hold the `changes` job of the current templates."""
import glob
import os
import subprocess
import sys
import unittest

from skill_files import EVALS, SKILL
from test_eval_cases import case_dir, case_names, expect_lists

SCRIPT = os.path.join(SKILL, "scripts", "check_workflow.py")


def forbidding_cost_03():
    """The paths of the `ci.yml` fixtures of each case whose `forbid` list holds COST-03."""
    return [path for name in case_names() if "COST-03" in expect_lists(name)[1]
            for path in glob.glob(os.path.join(case_dir(name), "repo", ".github", "workflows", "ci.yml"))]


class EvalChangesJob(unittest.TestCase):
    def test_there_are_fixtures_to_check(self):
        self.assertTrue(forbidding_cost_03())

    def test_each_fixture_passes_the_changes_assertion(self):
        for path in forbidding_cost_03():
            with self.subTest(fixture=os.path.relpath(path, EVALS)):
                done = subprocess.run([sys.executable, "-I", SCRIPT, path, "--assert", "changes"],
                                      capture_output=True, text=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
