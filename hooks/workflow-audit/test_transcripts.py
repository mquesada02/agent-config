# S1 and S2: the transcript reader, through `audit record` with synthetic transcripts.
import importlib.machinery
import importlib.util
import json
import os
import re
import sys
import unittest

from audit_support import (HERE, VERSION, AuditCase, bash_row, call_row, declaration, edit_row, notification_attachment_row,
                           notification_text, notification_user_row, result_row)

UNAVAILABLE = "evidence unavailable"


class TranscriptCase(AuditCase):
    default_session = False
    test_command = "make test"

    def setUp(self):
        super().setUp()
        self.wt = self.repo

    def branch(self, files=None, links=None, gitlinks=()):
        """Branch `feature` off main with a pushed commit; `files` maps a path to its text (None removes it),
        `links` maps a path to the target of a symlink (str or bytes) and `gitlinks` lists paths of submodule entries."""
        files = {"CLAUDE.md": declaration(self.test_command), **(files or {})}
        self.git("checkout", "-b", "feature")
        for path, text in files.items():
            full = os.path.join(self.repo, path)
            if text is None:
                self.git("rm", "-q", path)
                continue
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w") as handle:
                handle.write(text)
            self.git("add", path)
        for path, target in (links or {}).items():
            full = os.path.join(self.repo, path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            os.symlink(target, full)
            self.git("add", path)
        for path in gitlinks:
            self.git("update-index", "--add", "--cacheinfo", f"160000,{self.git('rev-parse', 'HEAD')},{path}")
        self.git("commit", "--allow-empty", "-m", "feat: declare tests")
        self.git("push", "-u", "origin", "feature")
        return self.git("rev-parse", "HEAD")

    def items(self, files=None, worktree=None):
        tip = self.branch(files) if worktree is None else worktree[1]
        result = self.record(worktree=worktree[0] if worktree else None)
        self.assertIn(result.returncode, (0, 1), result.stderr)
        return {item["id"]: item for item in self.read_record(tip)["items"]}

    def assert_item(self, items, item_id, result, text=None):
        self.assertEqual(items[item_id]["result"], result, items[item_id]["evidence"])
        if text is not None:
            self.assertIn(text, items[item_id]["evidence"])

    def unavailable(self, items):
        for name in ("S1", "S2"):
            self.assert_item(items, name, "fail", UNAVAILABLE)

    def own_edit(self, call_id="e1", seconds=10, **extra):
        return edit_row(os.path.join(self.wt, "a.txt"), call_id, seconds, **extra)

    def run_row(self, command, call_id, seconds, **extra):
        """A Bash row that ran in the audited worktree, as a run with no `cd` prefix must (S2 reads the row cwd)."""
        return bash_row(command, call_id, seconds, **{"cwd": self.wt, **extra})


class DiscoveryTest(TranscriptCase):
    def test_each_edit_tool_selects_a_session(self):
        for tool in ("Edit", "Write", "NotebookEdit"):
            with self.subTest(tool=tool):
                self.setUp()
                self.register_session("s1", [edit_row(os.path.join(self.wt, "a.txt"), "e1", 1, tool=tool)])
                self.assert_item(self.items(), "S1", "pass", "1 sessions audited")

    def test_a_bash_command_that_names_the_worktree_selects_a_session(self):
        self.register_session("s1", [bash_row(f"ls {self.wt}/src", "b1", 1)])
        self.assert_item(self.items(), "S1", "pass", "1 sessions audited")

    def test_a_cwd_inside_the_worktree_selects_a_session(self):
        self.register_session("s1", [bash_row("ls", "b1", 1, cwd=os.path.join(self.wt, "sub"))])
        self.assert_item(self.items(), "S1", "pass", "1 sessions audited")

    def test_a_session_that_touches_another_path_is_not_audited(self):
        self.register_session("s1", [self.own_edit()])
        self.register_session("s2", [edit_row("/somewhere/else/a.txt", "e2", 1, cwd="/somewhere/else")])
        self.assert_item(self.items(), "S1", "pass", "1 sessions audited")

    def test_a_longer_path_that_starts_like_the_worktree_is_another_directory(self):
        self.register_session("s1", [bash_row(f"ls {self.wt}-2/src", "b1", 1, cwd="/elsewhere")])
        self.unavailable(self.items())

    def test_a_subagent_transcript_selects_its_session_and_its_edits_count(self):
        main_file = os.path.join(self.main, "m.txt")
        self.register_session("s1", [bash_row("echo hi", "b1", 1, cwd="/elsewhere")],
                              subagents={"a1": [edit_row(main_file, "e1", 2, cwd="/elsewhere"), bash_row(f"ls {self.wt}", "b2", 3)]})
        items = self.items()
        self.assert_item(items, "S1", "fail", "agent-a1.jsonl")
        self.assert_item(items, "S1", "fail", main_file)

    def test_a_relative_path_resolves_against_the_row_cwd(self):
        self.register_session("s1", [edit_row("sub/a.txt", "e1", 1, cwd=self.wt)])
        self.assert_item(self.items(), "S1", "pass", "1 sessions audited")

    def test_a_handoff_predecessor_and_successor_are_both_audited(self):
        self.register_session("s1", [self.own_edit("e1", 1)])
        self.register_session("s2", [self.own_edit("e2", 2)])
        self.assert_item(self.items(), "S1", "pass", "2 sessions audited")

    def test_a_session_registered_twice_is_read_once(self):
        self.register_session("s1", [self.own_edit()])
        later = self.register_session("s1-later", [edit_row(os.path.join(self.main, "x.txt"), "e2", 2)])
        self.register_path("s1", later)  # the first line for an id counts, so this one is ignored
        self.assert_item(self.items(), "S1", "pass", "1 sessions audited")


class MissingEvidenceTest(TranscriptCase):
    def test_no_registry_file(self):
        self.unavailable(self.items())

    def test_an_empty_registry(self):
        self.register_path("x", "/nonexistent")
        open(os.path.join(self.runtime, "sessions.jsonl"), "w").close()
        self.unavailable(self.items())

    def test_a_bad_registry_line(self):
        lines = ("not json", "[]", json.dumps({"session_id": "a/b", "transcript_path": "/x", "started_at": "t"}),
                 json.dumps({"session_id": "ok", "transcript_path": "", "started_at": "t"}),
                 json.dumps({"session_id": "ok", "transcript_path": 5, "started_at": "t"}),
                 json.dumps({"session_id": "ok", "transcript_path": "/x"}))
        for line in lines:
            with self.subTest(line=line):
                self.setUp()  # a fresh registry for each case, so no earlier line decides
                self.register_session("s1", [self.own_edit()])
                with open(os.path.join(self.runtime, "sessions.jsonl"), "a") as handle:
                    handle.write(line + "\n")
                items = self.items()
                self.unavailable(items)
                self.assertIn("unreadable registry line 2", items["S1"]["evidence"])

    def test_a_registry_that_is_a_symlink(self):
        os.makedirs(self.runtime, exist_ok=True)
        os.chmod(self.runtime, 0o700)
        target = os.path.join(self.root, "elsewhere.jsonl")
        open(target, "w").close()
        os.symlink(target, os.path.join(self.runtime, "sessions.jsonl"))
        items = self.items()
        self.unavailable(items)
        self.assertIn("unreadable registry", items["S1"]["evidence"])

    def test_a_registered_session_with_no_transcript_file_is_skipped(self):
        path = self.register_session("s1", [self.own_edit()])
        self.register_path("s2", os.path.join(os.path.dirname(path), "gone.jsonl"))
        items = self.items()
        self.assert_item(items, "S1", "pass", "1 sessions audited")
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(path), "gone.jsonl")))
        with open(os.path.join(self.runtime, "sessions.jsonl")) as handle:
            self.assertEqual(len(handle.read().splitlines()), 2)  # the audit does not prune the registry

    def test_a_session_with_no_transcript_file_is_skipped_even_when_it_has_subagent_files(self):
        path = self.register_session("s1", [self.own_edit()])
        gone = os.path.join(os.path.dirname(path), "gone.jsonl")
        sub_folder = os.path.join(os.path.dirname(path), "gone", "subagents")
        os.makedirs(sub_folder)
        self.write_rows(os.path.join(sub_folder, "agent-x.jsonl"), [self.own_edit("e9")])
        self.register_path("gone", gone)
        self.assert_item(self.items(), "S1", "pass", "1 sessions audited")

    def test_every_registered_session_with_no_transcript_file_is_unavailable(self):
        self.register_path("s1", os.path.join(self.root, "projects", "gone.jsonl"))
        items = self.items()
        self.unavailable(items)
        self.assertIn("no registered session touches", items["S1"]["evidence"])

    def test_a_transcript_that_cannot_be_read_for_another_reason_is_unavailable(self):
        path = self.register_session("s1", [self.own_edit()])
        os.mkdir(os.path.join(os.path.dirname(path), "dir.jsonl"))
        self.register_path("s2", os.path.join(os.path.dirname(path), "dir.jsonl"))
        items = self.items()
        self.unavailable(items)
        self.assertIn("cannot read transcript dir.jsonl", items["S1"]["evidence"])

    def test_a_subagent_file_that_is_listed_and_then_missing_is_skipped(self):
        path = self.register_session("s1", [self.own_edit()], subagents={"rev1": []})
        sub_folder = os.path.join(os.path.dirname(path), "s1", "subagents")
        os.symlink(os.path.join(sub_folder, "nowhere"), os.path.join(sub_folder, "agent-gone.jsonl"))  # listed, ENOENT on open
        self.assert_item(self.items(), "S1", "pass", "1 sessions audited")

    def test_a_subagent_file_that_cannot_be_read_for_another_reason_is_unavailable(self):
        path = self.register_session("s1", [self.own_edit()], subagents={"rev1": []})
        os.mkdir(os.path.join(os.path.dirname(path), "s1", "subagents", "agent-dir.jsonl"))
        self.unavailable(self.items())

    def test_no_session_touches_the_worktree_even_when_none_is_declared(self):
        self.test_command = "none"
        self.register_session("s1", [edit_row("/else/a.txt", "e1", 1, cwd="/else")])
        items = self.items()
        self.unavailable(items)
        self.assertIn("no registered session touches", items["S1"]["evidence"])


class VersionTest(TranscriptCase):
    def with_row(self, **changes):
        row = self.own_edit()
        row.update(changes)
        return row

    def test_an_unlisted_major_minor_or_a_bad_version_is_unavailable(self):
        for version in ("2.2.0", "3.1.301", "1.1.301", "2.1", "latest", 2.1, None):
            with self.subTest(version=version):
                self.setUp()
                self.register_session("s1", [self.with_row(version=version)])
                self.unavailable(self.items())

    def test_a_bad_version_text_is_not_copied_into_the_evidence(self):
        for version in ("SECRET-VERSION-TEXT", {"k": "SECRET-VERSION-TEXT"}):
            with self.subTest(version=version):
                self.setUp()
                self.register_session("s1", [self.with_row(version=version)])
                items = self.items()
                self.unavailable(items)
                self.assertNotIn("SECRET", items["S1"]["evidence"])

    def test_a_missing_version_is_unavailable(self):
        row = self.own_edit()
        del row["version"]
        self.register_session("s1", [row])
        self.unavailable(self.items())

    def test_every_read_kind_needs_a_version(self):
        for kind in ("user", "system", "attachment"):
            with self.subTest(kind=kind):
                self.setUp()
                self.register_session("s1", [self.own_edit(), {"type": kind, "message": {"content": "x"}}])
                self.unavailable(self.items())

    WARNING = "warning: transcripts from untested Claude Code version 2.1.300"

    def test_an_untested_patch_passes_with_one_warning_line_and_no_version_in_the_items(self):
        run = self.run_row("make test", "b1", 20, version="2.1.300")
        self.register_session("s1", [self.with_row(version="2.1.300"), self.own_edit("e2", 11, version="2.1.300"), run, result_row("b1", 21)])
        tip = self.branch()
        result = self.record()
        record = self.read_record(tip)
        self.assertEqual(self.item(tip, "S1")["result"], "pass")
        self.assertEqual(self.item(tip, "S2")["result"], "pass")
        self.assertEqual(record["warning"], self.WARNING)
        for item in record["items"]:
            self.assertNotIn("untested", item["evidence"])
        self.assertEqual(result.stdout.decode().splitlines().count(self.WARNING), 1)

    def test_a_failed_s2_names_its_cause_and_the_untested_version_is_a_separate_warning(self):
        self.register_session("s1", [self.with_row(version="2.1.300"), self.own_edit("e2", 11, version="2.1.300"),
                                     self.run_row("make test | tail -5", "b1", 20, version="2.1.300"), result_row("b1", 21)])
        tip = self.branch()
        result = self.record()
        self.assertEqual(result.returncode, 1)
        record = self.read_record(tip)
        self.assertEqual(self.item(tip, "S2")["result"], "fail")
        self.assertNotIn("version", self.item(tip, "S2")["evidence"])
        self.assertEqual(record["warning"], self.WARNING)
        self.assertEqual(record["result"], "fail")
        self.assertIn(self.WARNING, result.stdout.decode().splitlines())

    def test_the_warning_lists_every_untested_version(self):
        run = self.run_row("make test", "b1", 20, version="2.1.300")
        self.register_session("s1", [self.with_row(version="2.1.300"), self.own_edit("e2", 11, version="2.1.302"), run, result_row("b1", 21)])
        tip = self.branch()
        self.record()
        self.assertEqual(self.read_record(tip)["warning"], "warning: transcripts from untested Claude Code versions 2.1.300, 2.1.302")

    def test_no_warning_when_every_version_is_tested(self):
        run = self.run_row("make test", "b1", 20)
        self.register_session("s1", [self.with_row(), self.own_edit("e2", 11), run, result_row("b1", 21)])
        tip = self.branch()
        result = self.record()
        self.assertNotIn("warning", self.read_record(tip))
        self.assertNotIn(b"warning", result.stdout)

    def test_check_prints_the_warning_once_before_the_result_line(self):
        run = self.run_row("make test", "b1", 20, version="2.1.300")
        self.register_session("s1", [self.with_row(version="2.1.300"), self.own_edit("e2", 11, version="2.1.300"), run, result_row("b1", 21)])
        self.branch()
        result = self.audit("check", "--worktree", self.repo, "--base", "main")
        lines = result.stdout.decode().splitlines()
        self.assertEqual(lines.count(self.WARNING), 1)
        self.assertEqual(lines[lines.index(self.WARNING) + 1][:6], "result")

    def test_other_row_kinds_are_skipped_even_with_a_bad_version(self):
        rows = [self.own_edit(), {"type": "queue-operation", "version": "9.9.9", "content": "x"},
                {"type": "progress", "data": {}}, {"type": "worktree-state", "version": "0.0"}]
        self.register_session("s1", rows)
        self.assert_item(self.items(), "S1", "pass")

    def test_the_check_applies_to_subagent_transcripts(self):
        bad = edit_row(os.path.join(self.wt, "b.txt"), "e2", 2, version="2.9.0")
        self.register_session("s1", [self.own_edit()], subagents={"a1": [bad]})
        self.unavailable(self.items())

    def test_a_session_that_never_names_the_worktree_is_not_version_checked(self):
        self.register_session("s1", [self.own_edit()])
        self.register_session("s2", [edit_row("/else/a.txt", "e2", 1, cwd="/else", version="9.9.9")])
        self.assert_item(self.items(), "S1", "pass", "1 sessions audited")


class FieldsTest(TranscriptCase):
    def test_a_row_without_a_needed_field_is_unavailable(self):
        def no_timestamp(row):
            del row["timestamp"]

        def drop_input_key(row):
            row["message"]["content"][0]["input"].pop("file_path")

        def string_command(row):
            row["message"]["content"][0] = {"type": "tool_use", "id": "b9", "name": "Bash", "input": {"command": 5}}

        def without_block_key(key):
            row = bash_row("ls", "b1", 3)
            del row["message"]["content"][0][key]
            return row

        def drop_timestamp(row):
            del row["timestamp"]
            return row

        cases = {
            "not json": "{broken",
            "not an object": "[1, 2]",
            "no type": json.dumps({"version": VERSION}),
            "no timestamp": no_timestamp,
            "no file_path": drop_input_key,
            "command is not a string": string_command,
            "no tool_use_id": result_row("e1", 3),
            "is_error is not a boolean": result_row("e1", 3, is_error="yes"),
            "content is a number": call_row("Bash", {"command": "x"}, "b1", 3, message={"content": 5}),
            "user row without message": {"type": "user", "version": VERSION},
            "assistant row with string content": call_row("Bash", {"command": "x"}, "b1", 3, message={"content": "text"}),
            "relative path without cwd": edit_row("rel.txt", "e3", 4),
            "tool_use without id": without_block_key("id"),
            "tool_use without name": without_block_key("name"),
            "tool_use without input": without_block_key("input"),
            "content block without type": call_row("Bash", {"command": "x"}, "b1", 3, message={"content": [{"text": "no type"}]}),
            "NotebookEdit without a path": call_row("NotebookEdit", {"new_source": "x"}, "n1", 3),
            "Bash row without timestamp": drop_timestamp(bash_row("ls", "b2", 3)),
            "timestamp that is not ISO 8601": bash_row("ls", "b3", 3, timestamp="yesterday"),
        }
        cases["no tool_use_id"]["message"]["content"][0].pop("tool_use_id")
        for name, case in cases.items():
            with self.subTest(case=name):
                self.setUp()
                bad = self.own_edit("e2", 5)
                if callable(case):
                    case(bad)
                else:
                    bad = case
                self.register_session("s1", [self.own_edit(), bad])
                self.unavailable(self.items())

    def test_a_line_separator_character_inside_a_row_does_not_split_it(self):
        text = {"type": "user", "version": VERSION, "message": {"role": "user", "content": "a\u2028b\u2029c\x85d\x0be"}}
        self.register_session("s1", [self.own_edit(), json.dumps(text, ensure_ascii=False)])
        self.assert_item(self.items(), "S1", "pass")

    def test_blank_lines_are_skipped(self):
        self.register_session("s1", [self.own_edit(), "", "   "])
        self.assert_item(self.items(), "S1", "pass")


class DeclarationTest(TranscriptCase):
    def setUp(self):
        super().setUp()
        self.register_session("s1", [self.own_edit("e1", 1), self.run_row("make test", "b1", 2), result_row("b1", 3)])

    def declared(self, files):
        return self.items(files)

    def test_a_missing_declaration_fails_s2(self):
        self.assert_item(self.declared({"CLAUDE.md": None}), "S2", "fail", "found 0")

    def test_two_sections_in_one_file_fail_s2(self):
        section = "### Test command\n\n```\nmake test\n```\n"
        self.assert_item(self.declared({"CLAUDE.md": section + "\n" + section}), "S2", "fail", "found 2")

    def test_two_sections_in_two_files_fail_s2(self):
        section = "### Test command\n\n```\nmake test\n```\n"
        items = self.declared({"CLAUDE.md": section, ".claude/CLAUDE.md": section})
        self.assert_item(items, "S2", "fail", "found 2")

    def test_the_section_in_dot_claude_is_read(self):
        items = self.declared({"CLAUDE.md": "# no section\n", ".claude/CLAUDE.md": declaration("make test")})
        self.assert_item(items, "S2", "pass")

    def test_the_section_in_agents_md_is_read(self):
        items = self.declared({"CLAUDE.md": None, "AGENTS.md": declaration("make test")})
        self.assert_item(items, "S2", "pass")

    def test_sections_in_agents_md_and_claude_md_fail_s2(self):
        items = self.declared({"CLAUDE.md": declaration("make test"), "AGENTS.md": declaration("make other")})
        self.assert_item(items, "S2", "fail", "found 2")

    def test_sections_in_agents_md_and_dot_claude_fail_s2(self):
        items = self.declared({"CLAUDE.md": None, ".claude/CLAUDE.md": declaration("make test"),
                               "AGENTS.md": declaration("make other")})
        self.assert_item(items, "S2", "fail", "found 2")

    def test_the_error_names_the_three_declaration_files(self):
        items = self.declared({"CLAUDE.md": None, "AGENTS.md": "# no section\n"})
        self.assert_item(items, "S2", "fail", ".claude/CLAUDE.md, CLAUDE.md, AGENTS.md, found 0")

    def test_two_blocks_and_an_empty_block_fail_s2(self):
        two = "### Test command\n\n```\nmake test\n```\n\n```\nmake other\n```\n"
        self.assert_item(self.declared({"CLAUDE.md": two}), "S2", "fail", "found 2")
        self.setUp()
        empty = "### Test command\n\n```\n\n```\n"
        self.assert_item(self.declared({"CLAUDE.md": empty}), "S2", "fail", "found 1")

    def test_a_heading_inside_a_fenced_block_is_not_a_section(self):
        text = "```\n### Test command\n```\n\n" + declaration("make test")
        self.assert_item(self.declared({"CLAUDE.md": text}), "S2", "pass")

    def test_a_later_heading_ends_the_section(self):
        text = "### Test command\n\n## Other\n\n```\nmake test\n```\n"
        self.assert_item(self.declared({"CLAUDE.md": text}), "S2", "fail", "found 0")

    def test_a_fence_that_is_never_closed_runs_to_the_end_of_the_file(self):
        self.assert_item(self.declared({"CLAUDE.md": "### Test command\n\n```\nmake test\n"}), "S2", "pass")

    def test_a_line_that_starts_with_the_fence_closes_it(self):
        self.assert_item(self.declared({"CLAUDE.md": "### Test command\n\n```\nmake test\n```bash\n"}), "S2", "pass")

    def test_none_passes_with_a_note(self):
        self.assert_item(self.declared({"CLAUDE.md": declaration("none")}), "S2", "pass", "none")

    def linked(self, links, files=None, gitlinks=()):
        """The items for a branch where a link may take the place of CLAUDE.md (a file in `files` brings it back)."""
        tip = self.branch({"CLAUDE.md": None, **(files or {})}, links, gitlinks)
        return self.items(worktree=(self.wt, tip))

    def assert_each_fails(self, cases, text):
        """Each case is (links, files, gitlinks) and must fail S2 with `text`, in a fresh repo."""
        for index, (links, files, gitlinks) in enumerate(cases):
            with self.subTest(case=index):
                if index:
                    self.setUp()
                self.assert_item(self.linked(links, files, gitlinks), "S2", "fail", text)

    def test_a_symlink_to_a_file_is_followed(self):
        self.assert_item(self.linked({"CLAUDE.md": "AGENTS.md"}, {"AGENTS.md": declaration("make test")}), "S2", "pass")

    def test_a_chain_of_links_and_a_relative_target_in_a_folder_are_followed(self):
        items = self.linked({"CLAUDE.md": "docs/b.md", "docs/b.md": "../a.md"}, {"a.md": declaration("make test")})
        self.assert_item(items, "S2", "pass")

    def test_a_target_through_a_symlinked_folder_resolves_as_the_filesystem_does(self):
        files = {"deep/er/x": "x", "deep/AGENTS.md": declaration("make test"), "AGENTS.md": "# no section\n"}
        self.assert_item(self.linked({"sub": "deep/er", "CLAUDE.md": "sub/../AGENTS.md"}, files), "S2", "pass")

    def test_the_committed_target_is_read_not_the_working_tree(self):
        tip = self.branch({"CLAUDE.md": None, "AGENTS.md": declaration("make test")}, {"CLAUDE.md": "AGENTS.md"})
        with open(os.path.join(self.repo, "AGENTS.md"), "w") as handle:
            handle.write("# no section\n")
        self.assert_item(self.items(worktree=(self.wt, tip)), "S2", "pass")

    def test_a_dot_claude_link_to_the_same_file_counts_it_once(self):
        items = self.linked({".claude/CLAUDE.md": "../CLAUDE.md"}, {"CLAUDE.md": declaration("make test")})
        self.assert_item(items, "S2", "pass")

    def test_two_links_to_the_same_file_count_it_once(self):
        links = {"CLAUDE.md": "AGENTS.md", ".claude/CLAUDE.md": "../AGENTS.md"}
        self.assert_item(self.linked(links, {"AGENTS.md": declaration("make test")}), "S2", "pass")

    def test_a_link_that_leaves_the_repository_fails_s2(self):
        self.assert_each_fails([({"CLAUDE.md": target}, {"docs/x.md": "text"}, ())
                                for target in ("../outside.md", "/etc/hostname", "docs/../../x")], "leaves the repository")

    def test_a_link_loop_fails_s2(self):
        self.assert_each_fails([({"CLAUDE.md": "a.md", "a.md": "CLAUDE.md"}, None, ())], "loops")

    def test_a_chain_of_40_links_is_followed_and_41_is_a_loop(self):
        def chain(length):
            names = ["CLAUDE.md"] + [f"l{i}" for i in range(1, length)]
            return dict(zip(names, names[1:] + ["AGENTS.md"]))

        files = {"AGENTS.md": declaration("make test")}
        self.assert_item(self.linked(chain(40), files), "S2", "pass")
        self.setUp()
        self.assert_item(self.linked(chain(41), files), "S2", "fail", "loops")

    def test_a_link_to_a_missing_path_fails_s2(self):
        self.assert_each_fails([({"CLAUDE.md": "gone.md"}, None, ())], "not in HEAD")

    def test_a_link_to_something_that_is_not_a_file_fails_s2(self):
        files = {"docs/x.md": "text"}
        self.assert_each_fails([({"CLAUDE.md": target}, files, ()) for target in ("docs", ".", "docs/..")], "not a regular file")

    def test_a_link_to_a_submodule_entry_fails_s2(self):
        self.assert_each_fails([({"CLAUDE.md": "mod"}, None, ["mod"])], "not a regular file")

    def test_a_regular_file_in_the_middle_of_a_path_fails_s2(self):
        self.assert_each_fails([({"CLAUDE.md": target}, {"AGENTS.md": declaration("make test")}, ())
                                for target in ("AGENTS.md/x", "AGENTS.md/", "AGENTS.md/.", "AGENTS.md/..")], "not a directory")

    def test_a_link_target_that_is_not_utf8_fails_s2(self):
        self.assert_each_fails([({"CLAUDE.md": b"\xff.md"}, None, ())], "not valid UTF-8")

    def test_a_symlinked_dot_claude_folder_is_followed(self):
        files = {"cfg/CLAUDE.md": declaration("make test")}
        self.assert_item(self.linked({".claude": "cfg"}, files), "S2", "pass")

    def test_a_symlinked_dot_claude_folder_without_the_file_fails_s2(self):
        files = {"CLAUDE.md": declaration("make test"), "cfg/x": "text"}
        self.assert_item(self.linked({".claude": "cfg"}, files), "S2", "fail", "not in HEAD")


class S2Test(TranscriptCase):
    def run_rows(self, *rows, subagents=None, extra=()):
        self.register_session("s1", [self.own_edit("e1", 10), *rows], subagents=subagents)
        for index, more in enumerate(extra):
            self.register_session(f"x{index}", more)
        return self.items()

    def test_the_declared_command_after_the_last_edit_passes(self):
        self.assert_item(self.run_rows(self.run_row("make test", "b1", 20), result_row("b1", 21)), "S2", "pass")

    def aliased_edit(self, tool):
        """An edit call whose input names `path`, and its result with the harness note."""
        call = call_row(tool, {"path": os.path.join(self.wt, "b.txt"), "content": "x"}, "e2", 30)
        result = result_row("e2", 31)
        result["message"]["content"][0]["content"] = f"Note: {tool}'s parameters are named `file_path`. `path` was read as `file_path`."
        return [call, result]

    def test_a_run_before_an_edit_whose_input_names_path_fails(self):
        for tool in ("Write", "Edit"):
            with self.subTest(tool=tool):
                self.setUp()
                rows = [self.run_row("make test", "b0", 20), result_row("b0", 21), *self.aliased_edit(tool)]
                self.assert_item(self.run_rows(*rows), "S2", "fail", "only before the last edit")

    def test_a_run_after_an_edit_whose_input_names_path_passes(self):
        for tool in ("Write", "Edit"):
            with self.subTest(tool=tool):
                self.setUp()
                rows = [*self.aliased_edit(tool), self.run_row("make test", "b1", 40), result_row("b1", 41)]
                self.assert_item(self.run_rows(*rows), "S2", "pass")

    def test_no_run_fails(self):
        self.assert_item(self.run_rows(), "S2", "fail", "did not run")

    def test_a_run_before_the_last_edit_in_the_same_file_fails(self):
        rows = [self.run_row("make test", "b0", 5), result_row("b0", 6), self.own_edit("e2", 30), bash_row("ls", "b1", 31)]
        self.register_session("s1", [self.own_edit("e1", 1), *rows])
        self.assert_item(self.items(), "S2", "fail", "only before the last edit")

    def test_equal_timestamps_in_one_file_follow_file_order(self):
        items = self.run_rows(self.run_row("make test", "b1", 10), result_row("b1", 11))
        self.assert_item(items, "S2", "pass")

    def test_equal_timestamps_across_files_are_not_after(self):
        self.register_session("s1", [self.run_row("make test", "b1", 10), result_row("b1", 11)],
                              subagents={"a1": [self.own_edit("e2", 10)]})
        self.assert_item(self.items(), "S2", "fail", "only before the last edit")

    def test_a_run_in_another_session_after_the_edit_passes_by_timestamp(self):
        self.register_session("s1", [self.own_edit("e1", 10)])
        self.register_session("s2", [self.run_row(f"cd {self.wt} && make test", "b1", 20), result_row("b1", 21)])
        self.assert_item(self.items(), "S2", "pass")

    def test_a_run_in_a_subagent_after_the_edit_passes(self):
        self.register_session("s1", [self.own_edit("e1", 10)],
                              subagents={"a1": [self.run_row("make test", "b1", 20), result_row("b1", 21)]})
        self.assert_item(self.items(), "S2", "pass")

    def test_a_run_with_is_error_fails(self):
        self.assert_item(self.run_rows(self.run_row("make test", "b1", 20), result_row("b1", 21, is_error=True)), "S2", "fail", "failed")

    def test_a_run_whose_stdout_ends_with_the_redact_pre_failure_line_fails(self):
        # the redact_pre suffix makes a failed call exit 0, so only the printed line shows the failure (#295)
        for command in ("make test", "make test || echo command-failed"):
            for stdout in ("FAILED (failures=1)\ncommand-failed", "x\ncommand-failed\n\n"):
                with self.subTest(command=command, stdout=stdout):
                    self.setUp()
                    rows = [self.run_row(command, "b1", 20), result_row("b1", 21, stdout=stdout)]
                    self.assert_item(self.run_rows(*rows), "S2", "fail", "failed")

    def test_the_command_resent_with_the_redact_pre_suffix_passes_when_its_stdout_is_clean(self):
        for template in ("make test || echo command-failed", "cd {wt} && make test || echo command-failed"):
            with self.subTest(command=template):
                self.setUp()
                rows = [self.run_row(template.format(wt=self.wt), "b1", 20), result_row("b1", 21, stdout="OK")]
                self.assert_item(self.run_rows(*rows), "S2", "pass")

    def test_a_run_resent_with_two_or_three_suffixes_is_the_declared_command(self):
        # auto mode refuses a rewritten call and the model resends it, so redact_pre stacks the suffix (#328)
        for count in (2, 3):
            for template in ("make test", "cd {wt} && make test"):
                with self.subTest(count=count, command=template):
                    self.setUp()
                    command = template.format(wt=self.wt) + " || echo command-failed" * count
                    self.assert_item(self.run_rows(self.run_row(command, "b1", 20), result_row("b1", 21, stdout="OK")), "S2", "pass")

    def test_a_run_with_no_cd_prefix_counts_only_when_its_cwd_is_the_worktree_root(self):
        for cwd, verdict in (("root", "pass"), ("/elsewhere", "fail"), (None, "fail")):
            with self.subTest(cwd=cwd):
                self.setUp()
                cwd = self.wt if cwd == "root" else cwd  # self.wt is new after each setUp
                rows = [bash_row("make test", "b1", 20, cwd=cwd), result_row("b1", 21)]
                items = self.run_rows(*rows)
                if verdict == "pass":
                    self.assert_item(items, "S2", "pass")
                else:
                    self.assert_item(items, "S2", "fail", "did not run")

    def test_a_run_from_a_subfolder_does_not_count(self):
        # a subfolder (for example a nested package) may run fewer tests than the root
        for template, cause in (("make test", "root folder of the audited worktree"), ("git status && make test", "root folder of the audited worktree"),
                                ("cd {wt}/sub && make test", "other than the audited worktree"), ("cd ./sub && make test", "other than the audited worktree")):
            with self.subTest(command=template):
                self.setUp()
                os.mkdir(os.path.join(self.wt, "sub"))
                rows = [bash_row(template.format(wt=self.wt), "b1", 20, cwd=os.path.join(self.wt, "sub")), result_row("b1", 21)]
                self.assert_item(self.run_rows(*rows), "S2", "fail", cause)

    def test_a_run_from_a_link_to_a_subfolder_does_not_count(self):
        os.mkdir(os.path.join(self.wt, "sub"))
        os.symlink(os.path.join(self.wt, "sub"), os.path.join(self.tmp, "l"))
        rows = [bash_row("make test", "b1", 20, cwd=os.path.join(self.tmp, "l")), result_row("b1", 21)]
        self.assert_item(self.run_rows(*rows), "S2", "fail", "root folder of the audited worktree")

    def test_a_run_from_the_root_through_a_link_counts(self):
        os.symlink(self.wt, os.path.join(self.tmp, "l"))
        rows = [bash_row("make test", "b1", 20, cwd=os.path.join(self.tmp, "l")), result_row("b1", 21)]
        self.assert_item(self.run_rows(*rows), "S2", "pass")

    def test_a_run_with_a_cd_prefix_keeps_its_rule_whatever_its_cwd(self):
        rows = [bash_row(f"cd {self.wt} && make test", "b1", 20, cwd="/elsewhere"), result_row("b1", 21)]
        self.assert_item(self.run_rows(*rows), "S2", "pass")

    def test_a_failure_line_before_the_last_line_is_not_a_failure(self):
        rows = [self.run_row("make test", "b1", 20), result_row("b1", 21, stdout="command-failed\nOK")]
        self.assert_item(self.run_rows(*rows), "S2", "pass")

    def test_a_foreground_result_without_stdout_fails(self):
        rows = [self.run_row("make test", "b1", 20), result_row("b1", 21, stdout=None)]
        self.assert_item(self.run_rows(*rows), "S2", "fail", "failed or did not finish")

    def test_a_result_row_with_two_results_has_no_stdout_for_either(self):
        row = result_row("b1", 21)
        row["message"]["content"].append({"type": "tool_result", "tool_use_id": "b2", "content": "x"})
        self.assert_item(self.run_rows(self.run_row("make test", "b1", 20), row), "S2", "fail", "failed or did not finish")

    def test_a_background_run_with_the_redact_pre_suffix_is_not_the_declared_command(self):
        # the suffix would make its notification report exit code 0 whatever the tests did
        rows = [self.run_row("make test || echo command-failed", "b1", 20, background=True), result_row("b1", 21), notification_user_row("b1")]
        self.assert_item(self.run_rows(*rows), "S2", "fail", "did not run")

    def test_the_failure_suffix_is_the_one_that_redact_pre_appends(self):
        # S2 reads the redact_pre contract; this pins the two copies together (#295)
        def load(name, path):
            loader = importlib.machinery.SourceFileLoader(name, path)
            module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
            loader.exec_module(module)
            return module
        previous, sys.dont_write_bytecode = sys.dont_write_bytecode, True
        try:
            audit = load("audit_for_s2_suffix", os.path.join(HERE, "audit"))
            redact_pre = load("redact_pre_for_s2_suffix", os.path.join(os.path.dirname(HERE), "redact-secrets", "redact_pre.py"))
        finally:
            sys.dont_write_bytecode = previous
        self.assertEqual(audit.FAILED_SUFFIX, redact_pre.SUFFIXES["Bash"])

    def test_a_call_with_no_result_did_not_finish(self):
        self.assert_item(self.run_rows(self.run_row("make test", "b1", 20)), "S2", "fail")

    def test_a_filtered_or_piped_run_is_not_the_declared_command(self):
        for command in ("make test | tail -4", "make test -k one", "make test 2>&1", "cd /other && make test", "echo make test"):
            with self.subTest(command=command):
                self.setUp()
                self.assert_item(self.run_rows(self.run_row(command, "b1", 20), result_row("b1", 21)), "S2", "fail", "did not run")

    def test_the_declared_command_after_allowed_steps_counts_in_the_foreground_and_the_background(self):
        for template in ("git log --oneline -1 && make test", "cd {wt} && git log --oneline -n 3 HEAD && make test",
                         "git -C {wt} commit -q -F msg.txt && cd {wt} && make test", "git commit -q -m 'fix: a b' && make test",
                         "git status -s && git log -3 && make test", "cd {wt}&&git status&&make test"):
            for background in (False, True):
                with self.subTest(command=template, background=background):
                    self.setUp()
                    rows = [self.run_row(template.format(wt=self.wt), "b1", 20, background=background), result_row("b1", 21)]
                    self.assert_item(self.run_rows(*rows, *([notification_user_row("b1")] if background else [])), "S2", "pass")

    def test_a_call_with_a_step_off_the_list_does_not_count_and_the_text_names_the_cause(self):
        for template, cause in (("FOO=1 make test", "NAME=value prefix"), ("cd {wt} && FOO=1 make test", "NAME=value prefix"),
                                ("git log; make test", "directly before"), ("git log & make test", "directly before"),
                                ("make test | tail -3", "a pipe follows"), ("make test; echo", "`;` follows"), ("make test || true", "`||` follows"),
                                ("make test &", "`&` follows"), ("make test && python3 extra.py", "`&&` follows"), ("make test 2>&1", "a redirection follows"),
                                ("git log || true && make test", "shell syntax"), ("git log $(id) && make test", "shell syntax"),
                                ("git log `id` && make test", "shell syntax"), ("cd ~ && make test", "shell syntax"),
                                ("git commit --template=x && make test", "shell syntax"), ("git commit -m \"$x\" && make test", "shell syntax"),
                                ("git commit -m 'a && b' && make test", "shell syntax"), ("git log\nmake test", "directly before"),
                                ("cd /other && make test", "other than the audited worktree"), ("cd {wt}/.. && make test", "other than the audited worktree"),
                                ("cd {wt} && git log && cd /tmp && make test", "other than the audited worktree"),
                                ("git -C /other commit -q && make test", "git -C"), ("echo hi && make test", "step 'echo'"),
                                ("git -c core.hooksPath=x commit && make test", "shell syntax"), ("git commit -c x && make test", "step 'git'"),
                                ("git log -p && make test", "step 'git'"), ("git commit -q path && make test", "step 'git'"),
                                ("git push && make test", "step 'git'"), ("git commit -F - && make test", "step 'git'"),
                                ("git log -n '2' && make test", "step 'git'"), ("git -C && make test", "git -C"),
                                ("cd '{wt}\x00' && make test", "other than the audited worktree"), ("make test\necho x", "a new line follows"),
                                ("make test x", "more text follows"),("cd {wt} && cd && make test", "step 'cd'")):
            with self.subTest(command=template):
                self.setUp()
                rows = [self.run_row(template.format(wt=self.wt), "b1", 20), result_row("b1", 21)]
                items = self.run_rows(*rows)
                self.assert_item(items, "S2", "fail", "did not run as declared: ")
                self.assert_item(items, "S2", "fail", cause)

    def test_a_dot_dot_after_a_symlink_into_the_worktree_does_not_count(self):
        # bash applies `..` before it follows the link, so `cd <tmp>/l/..` ends in <tmp>, not in the worktree
        for template in ("cd {tmp}/l/.. && make test", "cd '{tmp}/l/..' && make test", "git -C {tmp}/l/.. status && make test", "cd ./l/.. && make test"):
            with self.subTest(command=template):
                self.setUp()
                os.mkdir(os.path.join(self.wt, "sub"))
                os.symlink(os.path.join(self.wt, "sub"), os.path.join(self.tmp, "l"))
                rows = [self.run_row(template.format(tmp=self.tmp), "b1", 20, cwd=self.tmp), result_row("b1", 21)]
                self.assert_item(self.run_rows(*rows), "S2", "fail", "other than the audited worktree")

    def test_unicode_whitespace_around_the_declared_command_does_not_count(self):
        # bash trims only space, tab and newline: `make test\xa0` runs make with the word `test\xa0`
        for template in ("make test\xa0", "\x1fmake test", "cd {wt} && make test\x85", "make test\r"):
            with self.subTest(command=template):
                self.setUp()
                rows = [self.run_row(template.format(wt=self.wt), "b1", 20), result_row("b1", 21)]
                self.assert_item(self.run_rows(*rows), "S2", "fail", "did not run as declared")

    def test_a_git_step_outside_the_worktree_does_not_count(self):
        rows = [bash_row("git log && make test", "b1", 20, cwd="/elsewhere"), result_row("b1", 21)]
        self.assert_item(self.run_rows(*rows), "S2", "fail", "does not run in the audited worktree")

    def test_outer_spaces_and_a_leading_cd_to_the_worktree_match(self):
        for template in ("  make test  ", "cd {wt} && make test", "cd '{wt}'&&  make test ", 'cd "{wt}" && make test'):
            with self.subTest(command=template):
                self.setUp()
                command = template.format(wt=self.wt)
                self.assert_item(self.run_rows(self.run_row(command, "b1", 20), result_row("b1", 21)), "S2", "pass")

    def test_a_relative_cd_resolves_against_the_row_cwd_not_the_audit_cwd(self):
        for elsewhere, expected in ((True, "fail"), (False, "pass")):
            with self.subTest(elsewhere=elsewhere):
                self.setUp()
                row_cwd = "/elsewhere" if elsewhere else self.wt
                self.register_session("s1", [self.own_edit("e1", 10), self.run_row("cd . && make test", "b1", 20, cwd=row_cwd), result_row("b1", 21)])
                tip = self.branch()
                result = self.audit("record", "--worktree", self.wt, "--base", "main", "--llm", self.llm_path, cwd=self.wt)
                self.assertIn(result.returncode, (0, 1), result.stderr)
                self.assertEqual(self.item(tip, "S2")["result"], expected)

    def background(self, notice_rows, **kwargs):
        return self.run_rows(self.run_row("make test", "b1", 20, background=True), result_row("b1", 21), *notice_rows, **kwargs)

    def test_a_background_run_uses_the_exit_code_of_its_notification(self):
        for name, row in (("user row", notification_user_row("b1")), ("attachment row", notification_attachment_row("b1"))):
            with self.subTest(row=name):
                self.setUp()
                self.assert_item(self.background([row]), "S2", "pass")

    def test_a_background_run_that_failed_or_never_reported_fails(self):
        cases = {"exit 1": [notification_user_row("b1", status="failed", code=1)], "no notification": [],
                 "other id": [notification_user_row("b9")],
                 "queue-operation only": [{"type": "queue-operation", "operation": "enqueue", "content": notification_text("b1")}],
                 "one of two failed": [notification_user_row("b1"), notification_user_row("b1", status="failed", code=2)]}
        for name, rows in cases.items():
            with self.subTest(case=name):
                self.setUp()
                self.assert_item(self.background(rows), "S2", "fail")

    def moved_run(self, notice_rows, **kwargs):
        """A foreground run that the harness moved to the background after its timeout: the result is empty and names the task."""
        result = result_row("b1", 21, stdout="")
        result["toolUseResult"].update({"timedOutAfterMs": 600000, "backgroundTaskId": "t1"})
        return self.run_rows(self.run_row("make test", "b1", 20), result, *notice_rows, **kwargs)

    def test_a_moved_foreground_run_uses_the_exit_code_of_its_notification(self):
        for name, row in (("user row", notification_user_row("b1")), ("attachment row", notification_attachment_row("b1"))):
            with self.subTest(row=name):
                self.setUp()
                self.assert_item(self.moved_run([row]), "S2", "pass")

    def test_a_moved_foreground_run_that_failed_or_never_reported_fails(self):
        cases = {"exit 1": [notification_user_row("b1", status="failed", code=1)], "no notification": [],
                 "other id": [notification_user_row("b9")]}
        for name, rows in cases.items():
            with self.subTest(case=name):
                self.setUp()
                self.assert_item(self.moved_run(rows), "S2", "fail")

    def test_a_notification_quoted_in_an_assistant_row_is_not_a_notification(self):
        quote = call_row("Bash", {"command": "echo"}, "q1", 22, message={"content": [{"type": "text", "text": notification_text("b1")}]})
        self.assert_item(self.background([quote]), "S2", "fail")

    def test_the_call_id_is_not_copied_into_the_evidence(self):
        row = notification_user_row("SECRET-CALL-ID")
        row["message"]["content"] = row["message"]["content"].replace("<status>completed</status>", "")
        self.register_session("s1", [self.own_edit("e1", 10), self.run_row("make test", "SECRET-CALL-ID", 20, background=True),
                                     result_row("SECRET-CALL-ID", 21), row])
        items = self.items()
        self.assert_item(items, "S2", "fail", UNAVAILABLE)
        self.assertNotIn("SECRET", items["S2"]["evidence"])

    def test_a_notification_for_the_call_without_a_status_is_unavailable(self):
        row = notification_user_row("b1")
        row["message"]["content"] = row["message"]["content"].replace("<status>completed</status>", "")
        self.assert_item(self.background([row]), "S2", "fail", UNAVAILABLE)

    def test_a_subagent_background_run_is_reported_in_the_main_transcript(self):
        self.register_session("s1", [self.own_edit("e1", 10), notification_user_row("b1")],
                              subagents={"a1": [self.run_row("make test", "b1", 20, background=True), result_row("b1", 21)]})
        self.assert_item(self.items(), "S2", "pass")

    def test_without_any_edit_a_run_is_needed(self):
        self.register_session("s1", [bash_row("ls", "b0", 1, cwd=self.wt)])
        self.assert_item(self.items(), "S2", "fail", "did not run")
        self.setUp()
        self.register_session("s1", [bash_row("make test", "b1", 2, cwd=self.wt), result_row("b1", 3)])
        self.assert_item(self.items(), "S2", "pass")


class S1Test(TranscriptCase):
    def setUp(self):
        super().setUp()
        self.env["CLAUDE_CONFIG_DIR"] = self.main  # as in ~/.claude, the main checkout is the Claude config folder

    def s1_after_main_edit(self, *parts):
        path = os.path.join(self.main, *parts)
        self.register_session("s1", [self.own_edit(), edit_row(path, "e2", 11)])
        return self.items()["S1"]

    def test_a_memory_note_edit_in_the_main_checkout_passes(self):
        item = self.s1_after_main_edit("projects", "-home-x", "memory", "note.md")
        self.assertEqual(item["result"], "pass", item["evidence"])

    def test_a_memory_note_edit_passes_with_the_default_config_folder(self):
        for value in ("unset", ""):
            with self.subTest(value=value):
                self.setUp()
                os.symlink(self.main, os.path.join(self.home, ".claude"))
                if value == "unset":
                    del self.env["CLAUDE_CONFIG_DIR"]
                else:
                    self.env["CLAUDE_CONFIG_DIR"] = value
                item = self.s1_after_main_edit("projects", "-home-x", "memory", "note.md")
                self.assertEqual(item["result"], "pass", item["evidence"])

    def test_a_memory_path_under_another_config_folder_fails(self):
        self.env["CLAUDE_CONFIG_DIR"] = os.path.join(self.root, "elsewhere")
        item = self.s1_after_main_edit("projects", "-home-x", "memory", "note.md")
        self.assertEqual(item["result"], "fail", item["evidence"])

    def test_paths_that_only_look_like_a_memory_note_fail(self):
        for parts in (("projects", "x", "memory-old", "f"), ("projects", "memory", "f"), ("hooks", "projects", "x", "memory", "f"),
                      ("projects", "x", "memory"), ("x", "projects", "x", "memory", "f")):
            with self.subTest(parts=parts):
                self.setUp()
                item = self.s1_after_main_edit(*parts)
                self.assertEqual(item["result"], "fail", item["evidence"])

    def test_an_untracked_hook_or_settings_file_edit_in_the_main_checkout_fails(self):
        for parts in (("hooks", "biome-fix.sh"), (".claude", "settings.local.json"), (".mcp.json",)):
            with self.subTest(parts=parts):
                self.setUp()
                item = self.s1_after_main_edit(*parts)
                self.assertEqual(item["result"], "fail", item["evidence"])

    def test_a_dot_dot_out_of_the_memory_folder_fails(self):
        item = self.s1_after_main_edit("projects", "x", "memory", "..", "..", "..", "hooks", "f")
        self.assertEqual(item["result"], "fail", item["evidence"])

    def test_a_symlink_out_of_the_memory_folder_fails(self):
        os.makedirs(os.path.join(self.main, "projects", "x", "memory"))
        os.makedirs(os.path.join(self.main, "hooks"))
        os.symlink(os.path.join(self.main, "hooks"), os.path.join(self.main, "projects", "x", "memory", "link"))
        item = self.s1_after_main_edit("projects", "x", "memory", "link", "f")
        self.assertEqual(item["result"], "fail", item["evidence"])
        self.assertIn(os.path.join(self.main, "hooks", "f"), item["evidence"])

    def test_an_edit_in_the_main_checkout_fails(self):
        path = os.path.join(self.main, "x.txt")
        self.register_session("s1", [self.own_edit(), edit_row(path, "e2", 11)])
        items = self.items()
        self.assert_item(items, "S1", "fail", path)

    def test_an_edit_in_the_worktree_passes(self):
        self.register_session("s1", [self.own_edit()])
        self.assert_item(self.items(), "S1", "pass", "no edit in the main checkout")

    def test_an_edit_in_another_worktree_of_the_repo_passes(self):
        other = os.path.join(self.root, "other-worktree")
        self.git("worktree", "add", "-b", "other", other, cwd=self.main)
        self.register_session("s1", [self.own_edit(), edit_row(os.path.join(other, "x.txt"), "e2", 11)])
        self.assert_item(self.items(), "S1", "pass")

    def test_a_bash_edit_is_not_an_edit(self):
        self.register_session("s1", [self.own_edit(), bash_row(f"sed -i s/a/b/ {self.main}/x.txt", "b1", 11)])
        self.assert_item(self.items(), "S1", "pass")

    def test_more_than_ten_findings_are_counted(self):
        rows = [edit_row(os.path.join(self.main, f"x{n}.txt"), f"m{n}", 20 + n) for n in range(12)]
        self.register_session("s1", [self.own_edit(), *rows])
        evidence = self.items()["S1"]["evidence"].split("\n")
        self.assertEqual(len(evidence), 11)
        self.assertTrue(all(re.fullmatch(r"s1\.jsonl: .*x\d+\.txt", line) for line in evidence[:10]), evidence)
        self.assertEqual(evidence[10], "and 2 more")

    def test_the_audited_worktree_being_the_main_checkout_fails(self):
        self.git("checkout", "-b", "solo", cwd=self.main)
        self.commit("feat: solo", cwd=self.main)
        self.git("push", "-u", "origin", "solo", cwd=self.main)
        tip = self.git("rev-parse", "HEAD", cwd=self.main)
        self.register_session("s1", [edit_row(os.path.join(self.main, "x.txt"), "e1", 1)])
        items = self.items(worktree=(self.main, tip))
        self.assert_item(items, "S1", "fail", "is the main checkout")


class RecordTest(TranscriptCase):
    def test_a_failed_s1_gives_a_failed_record_with_items_in_order(self):
        self.register_session("s1", [self.own_edit(), edit_row(os.path.join(self.main, "x.txt"), "e2", 11)])
        tip = self.branch()
        result = self.record()
        self.assertEqual(result.returncode, 1)
        self.assertEqual([item["id"] for item in self.read_record(tip)["items"]], ["S1", "S2", "S3", "S4", "S5", "S6", "XC", "S7", "S8", "S9", "S10", "S11", "L1", "L2", "L3", "L4", "L5", "L6"])

    def test_a_failed_s2_gives_a_failed_record_and_exit_1(self):
        self.register_session("s1", [self.own_edit()])
        tip = self.branch()
        self.assertEqual(self.record().returncode, 1)
        self.assertEqual(self.item(tip, "S2")["result"], "fail")
        self.assertEqual(self.read_record(tip)["result"], "fail")

    def test_evidence_never_holds_a_raw_row(self):
        secret = "SECRET-PROMPT-TEXT"
        rows = [self.own_edit(), {"type": "user", "version": VERSION, "message": {"role": "user", "content": secret}},
                bash_row(f"echo {secret} {self.wt}", "b1", 20), result_row("b1", 21)]
        self.register_session("s1", rows)
        tip = self.branch()
        self.record()
        with open(os.path.join(self.runtime, f"{tip}.json")) as handle:
            self.assertNotIn(secret, handle.read())


class CutLineTest(TranscriptCase):
    """A full disk can cut a row in the middle; the next row is then written on the same line (masked fixtures)."""
    CUT = "not valid JSON (cut line)"
    ATTACHMENT = '{"parentUuid":"X","isSidechain":false,"attachment":{"type":"%s'

    def glued(self, cut, *rows):
        return cut + "".join(json.dumps(row) for row in rows)

    def test_a_cut_non_queued_command_attachment_row_is_skipped_with_a_warning_and_the_glued_row_is_read(self):
        # the glued row is the only own edit: S1 passes only when it is read
        self.register_session("s1", [self.glued(self.ATTACHMENT % "de", self.own_edit())])
        tip = self.branch()
        result = self.record()
        self.assertEqual(self.item(tip, "S1")["result"], "pass")
        self.assertEqual(self.read_record(tip)["warning"], "warning: cut attachment row skipped in s1.jsonl row 1")
        self.assertEqual(result.stdout.decode().splitlines().count("warning: cut attachment row skipped in s1.jsonl row 1"), 1)

    def test_a_cut_attachment_row_with_a_hook_content_string_is_skipped(self):
        cut = ('{"parentUuid":"X","isSidechain":false,"attachment":{"type":"X","hookName":"PreToolUse:Bash","hookEvent":"PreToolUse",'
               '"content":"')
        self.register_session("s1", [self.own_edit(), self.glued(cut, self.own_edit("e2", 11))])
        self.assert_item(self.items(), "S1", "pass")

    def test_a_cut_attachment_whose_type_is_a_prefix_of_queued_command_fails_closed(self):
        for cut_type in ("", "queued_c", "queued_command"):
            with self.subTest(cut_type=cut_type):
                self.setUp()
                self.register_session("s1", [self.glued(self.ATTACHMENT % cut_type, self.own_edit())])
                self.assert_item(self.items(), "S1", "fail", self.CUT)

    def test_a_cut_attachment_without_a_type_value_fails_closed(self):
        self.register_session("s1", [self.glued('{"attachment":{"hookName":"x","content":"', self.own_edit())])
        self.assert_item(self.items(), "S1", "fail", self.CUT)

    def test_a_cut_row_with_a_message_key_fails_closed(self):
        for kind in ("user", "assistant"):
            with self.subTest(kind=kind):
                self.setUp()
                cut = '{"type":"%s","message":{"role":"%s","content":[{"type":"text","text":"cut here' % (kind, kind)
                self.register_session("s1", [self.glued(cut, self.own_edit())])
                self.assert_item(self.items(), "S1", "fail", self.CUT)

    def test_a_cut_attachment_row_with_a_message_key_before_the_cut_fails_closed(self):
        cut = '{"message":{"content":"x"},"attachment":{"type":"de'
        self.register_session("s1", [self.glued(cut, self.own_edit())])
        self.assert_item(self.items(), "S1", "fail", self.CUT)

    def test_a_broken_line_with_no_full_row_after_the_cut_fails_closed(self):
        self.register_session("s1", [self.own_edit(), self.ATTACHMENT % "de"])
        self.assert_item(self.items(), "S1", "fail", self.CUT)

    def test_a_broken_line_whose_rest_is_not_made_of_full_rows_fails_closed(self):
        self.register_session("s1", [self.glued(self.ATTACHMENT % "de", self.own_edit()) + '{"type":"assistant","mess'])
        self.assert_item(self.items(), "S1", "fail", self.CUT)

    def test_a_full_row_followed_by_text_is_not_a_cut_line(self):
        self.register_session("s1", [json.dumps(self.own_edit()) + "garbage"])
        self.assert_item(self.items(), "S1", "fail", self.CUT)

    def test_a_valid_json_row_with_no_string_type_keeps_the_unknown_row_shape_message(self):
        self.register_session("s1", [self.own_edit(), json.dumps({"version": VERSION})])
        self.assert_item(self.items(), "S1", "fail", "unknown row shape")

    def test_sessions_show_reads_the_glued_row(self):
        self.register_session("s1", [self.glued(self.ATTACHMENT % "de", self.own_edit())])
        self.branch()
        result = self.audit("sessions", "show", "--worktree", self.repo)
        self.assertEqual(result.returncode, 0, result.stdout)


class FixtureTest(TranscriptCase):
    def tested_versions(self):
        with open(os.path.join(HERE, "audit")) as handle:
            match = re.search(r"^TESTED_VERSIONS = \((.*)\)$", handle.read(), re.MULTILINE)
        return re.findall(r'"([^"]+)"', match.group(1))

    def test_every_tested_version_has_a_fixture_that_passes_s1_and_s2(self):
        versions = self.tested_versions()
        self.assertTrue(versions)
        for version in versions:
            with self.subTest(version=version):
                self.setUp()
                with open(os.path.join(HERE, "fixtures", f"session-{version}.jsonl")) as handle:
                    text = handle.read().replace("{WORKTREE}", self.wt)
                path = os.path.join(self.root, "fixture.jsonl")
                with open(path, "w") as handle:
                    handle.write(text)
                self.register_path("fixture", path)
                items = self.items()
                self.assert_item(items, "S1", "pass", "1 sessions audited")
                self.assert_item(items, "S2", "pass")
                self.assertNotIn("untested patch", items["S1"]["evidence"])


if __name__ == "__main__":
    unittest.main()
