# S2 docs-only path: a diff of only `docs/**/*.md` files passes without a run, unless the repo declares `Doc tests: yes`.
import os
import unittest

from audit_support import declaration
from test_transcripts import TranscriptCase

PASS_EVIDENCE = "docs-only diff"


class S2DocsOnlyTest(TranscriptCase):
    def setUp(self):
        super().setUp()
        self.register_session("s1", [self.own_edit("e1", 10)])

    def put(self, files):
        """Write `files` (a path to its text, None removes it) into the worktree and stage them."""
        for path, text in files.items():
            full = os.path.join(self.repo, path)
            if text is None:
                self.git("rm", "-q", path)
                continue
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w") as handle:
                handle.write(text)
            self.git("add", path)

    def s2(self, branch_files, lines=(), command="make test", main_files=None, uncommitted=None, base="main", move=None, text=None):
        """The S2 item of a branch whose base declares `command` and the extra declaration `lines`. `main_files` are committed on main,
        `branch_files` on the branch, `move` is a (from, to) rename on the branch and `uncommitted` files are written after the commit.
        `text` replaces the whole CLAUDE.md text of the base."""
        if text is None:
            text = declaration(command) + "".join("\n" + line + "\n" for line in lines)
        self.put({"CLAUDE.md": text, **(main_files or {})})
        self.git("commit", "-q", "--allow-empty", "-m", "docs: declare the tests")
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "-b", "feature")
        self.put(branch_files)
        if move:
            os.makedirs(os.path.dirname(os.path.join(self.repo, move[1])), exist_ok=True)
            self.git("mv", *move)
        self.git("commit", "-q", "--allow-empty", "-m", "docs: change docs")
        self.git("push", "-q", "-u", "origin", "feature")
        tip = self.git("rev-parse", "HEAD")
        for path, content in (uncommitted or {}).items():
            os.makedirs(os.path.dirname(os.path.join(self.repo, path)) or self.repo, exist_ok=True)
            with open(os.path.join(self.repo, path), "w") as handle:
                handle.write(content)
        result = self.audit("record", "--worktree", self.repo, "--base", base, "--llm", self.llm_path)
        self.assertIn(result.returncode, (0, 1), result.stderr)
        return {item["id"]: item for item in self.read_record(tip)["items"]}["S2"]

    def assert_needs_run(self, item):
        self.assertEqual(item["result"], "fail", item["evidence"])
        self.assertIn("did not run", item["evidence"])

    def test_a_docs_only_diff_with_no_declaration_passes_with_no_run(self):
        item = self.s2({"docs/research/topic.md": "a\n", "docs/adr/0002-x.md": "b\n"})
        self.assertEqual(item["result"], "pass", item["evidence"])
        self.assertEqual(item["evidence"], "docs-only diff (2 files), no doc tests declared: no test run needed")

    def test_the_same_diff_with_doc_tests_declared_needs_a_run(self):
        self.assert_needs_run(self.s2({"docs/a.md": "a\n"}, lines=("Doc tests: yes",)))

    def test_a_markdown_file_outside_docs_needs_a_run(self):
        self.assert_needs_run(self.s2({"docs/a.md": "a\n", "README.md": "r\n"}))

    def test_a_docs_file_that_is_not_markdown_needs_a_run(self):
        self.assert_needs_run(self.s2({"docs/img.png": "p\n"}))

    def test_a_rename_out_of_docs_needs_a_run(self):
        self.assert_needs_run(self.s2({}, main_files={"docs/a.md": "a\n"}, move=("docs/a.md", "src/a.md")))

    def test_an_untracked_file_outside_docs_turns_the_path_off(self):
        self.assert_needs_run(self.s2({"docs/a.md": "a\n"}, uncommitted={"notes.txt": "n\n"}))

    def test_a_modified_tracked_file_outside_docs_turns_the_path_off(self):
        self.assert_needs_run(self.s2({"docs/a.md": "a\n"}, uncommitted={"CLAUDE.md": declaration("make test") + "\nx\n"}))

    def test_an_uncommitted_docs_file_keeps_the_path_on(self):
        item = self.s2({"docs/a.md": "a\n"}, uncommitted={"docs/b.md": "b\n"})
        self.assertEqual(item["result"], "pass", item["evidence"])
        self.assertIn(PASS_EVIDENCE, item["evidence"])

    def test_an_empty_diff_needs_a_run(self):
        self.assert_needs_run(self.s2({}))

    def test_a_missing_base_ref_needs_a_run(self):
        self.assert_needs_run(self.s2({"docs/a.md": "a\n"}, base="no-such-branch"))

    def test_a_doc_tests_value_other_than_yes_is_a_declaration_problem(self):
        item = self.s2({"docs/a.md": "a\n"}, lines=("Doc tests: no",))
        self.assertEqual(item["result"], "fail", item["evidence"])
        self.assertIn("Doc tests:", item["evidence"])
        self.assertNotIn(PASS_EVIDENCE, item["evidence"])

    def test_two_doc_tests_lines_are_a_declaration_problem(self):
        item = self.s2({"docs/a.md": "a\n"}, lines=("Doc tests: yes", "Doc tests: yes"))
        self.assertEqual(item["result"], "fail", item["evidence"])
        self.assertIn("Doc tests:", item["evidence"])

    def test_a_docs_only_diff_passes_before_a_declared_ci_check_is_asked(self):
        item = self.s2({"docs/a.md": "a\n"}, lines=("CI check: test",))
        self.assertEqual(item["result"], "pass", item["evidence"])
        self.assertTrue(item["evidence"].startswith(PASS_EVIDENCE), item["evidence"])

    def test_a_docs_only_diff_with_no_test_command_section_passes(self):
        item = self.s2({"docs/research/topic.md": "a\n"}, text="# no section\n")
        self.assertEqual(item["result"], "pass", item["evidence"])
        self.assertEqual(item["evidence"], "docs-only diff (1 files), no doc tests declared: no test run needed")

    def test_a_diff_outside_docs_with_no_test_command_section_fails_with_found_0(self):
        item = self.s2({"docs/a.md": "a\n", "README.md": "r\n"}, text="# no section\n")
        self.assertEqual(item["result"], "fail", item["evidence"])
        self.assertIn("found 0", item["evidence"])

    def test_a_docs_only_diff_with_two_test_command_sections_still_fails(self):
        item = self.s2({"docs/a.md": "a\n"}, text=declaration("make test") + "\n" + declaration("make other"))
        self.assertEqual(item["result"], "fail", item["evidence"])
        self.assertIn("found 2", item["evidence"])

    def test_the_none_value_keeps_its_result(self):
        item = self.s2({"docs/a.md": "a\n"}, command="none")
        self.assertEqual(item["result"], "pass", item["evidence"])
        self.assertIn("no tests declared", item["evidence"])


if __name__ == "__main__":
    unittest.main()
