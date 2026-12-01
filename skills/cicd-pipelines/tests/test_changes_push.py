"""Dry-run tests of the push step of the `changes` job in the CI templates, run with a fake `gh` on PATH.

No test reaches a network or GitHub. The step lists the files of a push through `gh api` on the compare endpoint.
"""
import json
import os
import re
import subprocess
import tempfile
import unittest

from fake_cli import trash
from skill_files import SKILL, read

TEMPLATES = ("single-package.yml", "monorepo.yml")
BEFORE, SHA = "1" * 40, "2" * 40
FAKE_GH = """#!/usr/bin/env bash
echo "gh $*" >> "$FAKE_LOG"
if [ -n "${FAKE_FAIL:-}" ]; then exit 1; fi
while [ $# -gt 0 ]; do if [ "$1" = --jq ]; then expr="$2"; fi; shift; done
jq -r "$expr" <<< "$FAKE_JSON"
"""


def entry(file):
    """A compare API file entry: a name, or a (name, previous name) pair for a rename."""
    name, previous = file if isinstance(file, tuple) else (file, None)
    return {"filename": name, **({"previous_filename": previous} if previous else {})}


def push_step(name):
    """The `run:` body of the step `List changed files of a push`, as a dedented script."""
    text = read(os.path.join(SKILL, "templates", name))
    match = re.search(r"id: push\n(?:.*\n)*?        run: \|\n((?:          .*\n)+)", text)
    return "".join(line[10:] for line in match.group(1).splitlines(keepends=True))


class ChangesPush(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="changes-push-")
        self.addCleanup(trash, self.dir)
        self.log, self.output = os.path.join(self.dir, "calls.log"), os.path.join(self.dir, "output")
        gh = os.path.join(self.dir, "gh")
        with open(gh, "w", encoding="utf-8") as handle:
            handle.write(FAKE_GH)
        os.chmod(gh, 0o755)

    def code_of(self, name, files=(), before=BEFORE, **env):
        environment = {"PATH": self.dir + os.pathsep + os.environ["PATH"], "FAKE_LOG": self.log,
                       "GITHUB_OUTPUT": self.output, "REPO": "example/repo", "BEFORE": before, "SHA": SHA,
                       "FAKE_JSON": json.dumps({"files": [entry(file) for file in files]}), "GH_TOKEN": "token"}
        environment.update(env)
        for path in (self.log, self.output):
            open(path, "w", encoding="utf-8").close()
        done = subprocess.run(["bash", "-eo", "pipefail", "-c", push_step(name)], env=environment, cwd=self.dir,
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return read(self.output).strip()

    def each_template(self, check):
        for name in TEMPLATES:
            with self.subTest(template=name):
                check(name)

    def test_a_docs_only_push_gives_code_false(self):
        self.each_template(lambda n: self.assertEqual(
            self.code_of(n, ["README.md", "docs/guide.txt", "sub/NOTES.md"]), "code=false"))

    def test_a_push_with_a_code_file_gives_code_true(self):
        self.each_template(lambda n: self.assertEqual(self.code_of(n, ["README.md", "src/index.ts"]), "code=true"))

    def test_a_rename_from_code_to_docs_gives_code_true(self):
        self.each_template(lambda n: self.assertEqual(self.code_of(n, [("docs/a.md", "src/a.ts")]), "code=true"))

    def test_an_empty_file_list_gives_code_true(self):
        self.each_template(lambda n: self.assertEqual(self.code_of(n, []), "code=true"))

    def test_an_all_zero_before_gives_code_true_with_no_api_call(self):
        def check(name):
            self.assertEqual(self.code_of(name, ["README.md"], before="0" * 40), "code=true")
            self.assertEqual(read(self.log), "")
        self.each_template(check)

    def test_a_failed_api_call_gives_code_true_and_does_not_fail_the_step(self):
        self.each_template(lambda n: self.assertEqual(self.code_of(n, ["README.md"], FAKE_FAIL="1"), "code=true"))

    def test_a_list_that_may_be_cut_off_gives_code_true(self):
        files = [f"docs/{number}.md" for number in range(3000)]
        self.each_template(lambda n: self.assertEqual(self.code_of(n, files), "code=true"))

    def test_the_call_uses_the_compare_endpoint_with_pagination(self):
        def check(name):
            self.code_of(name, ["README.md"])
            self.assertIn(f"gh api --paginate repos/example/repo/compare/{BEFORE}...{SHA}", read(self.log))
        self.each_template(check)

    def test_the_templates_have_no_checkout_in_the_changes_job(self):
        for name in TEMPLATES:
            text = read(os.path.join(SKILL, "templates", name))
            changes = text.split("\n  lint:")[0]
            self.assertNotIn("actions/checkout@", changes, name)


if __name__ == "__main__":
    unittest.main()
