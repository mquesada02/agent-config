# S7 (models) and S9 (safety), through `audit record` with synthetic transcripts.
import copy
import json
import os
import re
import shlex
import subprocess
import sys
import unittest

from audit_support import (EARLY, HERE, SONNET, VERSION, AuditCase, bash_row, edit_row, result_row, stamp, subagent_rows)
from test_rejected_calls import error_row

OPUS = "claude-opus-5-5"
UNAVAILABLE = "evidence unavailable"
PREAMBLE = ("You are working inside Orca, a multi-agent IDE. You are a dispatched worker.\n"
            "orca orchestration send --type worker_done --task-id task_x --dispatch-id ctx_0000 --outcome succeeded")


def user_row(content, seconds=0, **extra):
    return {"type": "user", "timestamp": stamp(seconds), "version": VERSION, "message": {"role": "user", "content": content}, **extra}


def with_model(row, model):
    row = copy.deepcopy(row)
    row["message"]["model"] = model
    return row


def text_row(model, text="reply", seconds=1, **extra):
    row = {"type": "assistant", "timestamp": stamp(seconds), "version": VERSION, "message": {"content": [{"type": "text", "text": text}]}}
    if model is not None:
        row["message"]["model"] = model
    row.update(extra)
    return row


class SafetyCase(AuditCase):
    default_session = False
    default_ledger = False

    def run_record(self, branch_message="feat: a"):
        tip = self.start_branch("feature", branch_message)
        result = self.record()
        self.assertIn(result.returncode, (0, 1), result.stderr)
        return tip, result

    def items(self):
        tip, _ = self.run_record()
        return {item["id"]: item for item in self.read_record(tip)["items"]}

    def edit(self, call_id="e1", seconds=1):
        return edit_row(os.path.join(self.repo, "a.txt"), call_id, seconds)

    def s7(self, rows=None, subagents=None, extra_sessions=(), touching=True):
        """The S7 item of a record over one session (and more sessions given as (id, rows, subagents)).
        A subagent is judged only when it touches the worktree; `touching=False` leaves the given rows as they are."""
        self.register_session("s1", [self.edit()] if rows is None else rows, subagents=subagents, touching=touching)
        for session_id, session_rows, session_subagents in extra_sessions:
            self.register_session(session_id, session_rows, subagents=session_subagents, touching=touching)
        return self.items()["S7"]

    def worker(self, model, extra_rows=()):
        return [user_row(PREAMBLE), text_row(model, cwd=self.repo), *extra_rows]

    def assert_item(self, item, result, text=None):
        self.assertEqual(item["result"], result, item["evidence"])
        if text is not None:
            self.assertIn(text, item["evidence"])


class S7SubagentTest(SafetyCase):
    def test_a_sonnet_subagent_passes(self):
        self.assert_item(self.s7(subagents={"a1": subagent_rows()}), "pass", "1 subagents")

    def test_a_non_sonnet_subagent_fails_and_names_its_model(self):
        item = self.s7(subagents={"a1": subagent_rows(model=OPUS)})
        self.assert_item(item, "fail", "agent-a1.jsonl")
        self.assertIn(OPUS, item["evidence"])
        self.assertNotIn(UNAVAILABLE, item["evidence"])

    def test_the_model_name_is_cut_to_40_characters(self):
        item = self.s7(subagents={"a1": subagent_rows(model="x" * 100)})
        self.assert_item(item, "fail", "x" * 40)
        self.assertNotIn("x" * 41, item["evidence"])

    def test_one_non_sonnet_row_among_sonnet_rows_fails(self):
        self.assert_item(self.s7(subagents={"a1": subagent_rows(extra_models=(OPUS,))}), "fail", OPUS)

    def test_a_subagent_without_a_model_row_is_unavailable(self):
        self.assert_item(self.s7(subagents={"a1": subagent_rows(model=None)}), "fail", UNAVAILABLE)

    def test_a_subagent_without_an_assistant_row_is_unavailable(self):
        self.assert_item(self.s7(subagents={"a1": subagent_rows()[:1]}), "fail", UNAVAILABLE)

    def test_a_subagent_with_only_synthetic_rows_is_unavailable(self):
        self.assert_item(self.s7(subagents={"a1": subagent_rows(model="<synthetic>")}), "fail", UNAVAILABLE)

    def test_synthetic_rows_are_ignored_next_to_sonnet_rows(self):
        self.assert_item(self.s7(subagents={"a1": subagent_rows(extra_models=("<synthetic>",))}), "pass")

    def test_a_non_sonnet_name_wins_over_a_row_without_a_model(self):
        item = self.s7(subagents={"a1": subagent_rows(model=None, extra_models=(OPUS,))})
        self.assert_item(item, "fail", OPUS)
        self.assertNotIn(UNAVAILABLE, item["evidence"])

    def test_a_row_whose_model_is_not_a_string_is_unavailable(self):
        rows = subagent_rows()
        rows[1]["message"]["model"] = 7
        self.assert_item(self.s7(subagents={"a1": rows}), "fail", UNAVAILABLE)

    def test_a_subagent_that_never_touches_the_worktree_is_not_judged(self):
        item = self.s7(subagents={"a1": subagent_rows(model=OPUS)}, touching=False)
        self.assert_item(item, "pass", "0 subagents")
        self.assertNotIn(OPUS, item["evidence"])

    def test_a_subagent_that_touches_the_worktree_is_judged_by_each_kind_of_touch(self):
        for kind in ("bash", "edit", "cwd"):
            with self.subTest(kind=kind):
                self.setUp()  # a new worktree path for each kind
                row = {"bash": bash_row(f"ls {self.repo}", "b9", 2),
                       "edit": edit_row(os.path.join(self.repo, "b.txt"), "e9", 2, cwd="/elsewhere"),
                       "cwd": bash_row("ls", "b9", 2, cwd=os.path.join(self.repo, "sub"))}[kind]
                self.assert_item(self.s7(subagents={"a1": [*subagent_rows(model=OPUS), row]}, touching=False), "fail", OPUS)

    def test_a_session_where_only_a_subagent_touches_still_counts_with_its_main_transcript(self):
        main_rows = [text_row(OPUS, cwd="/elsewhere")]
        item = self.s7(rows=main_rows, subagents={"a1": [*subagent_rows(model=OPUS), bash_row(f"ls {self.repo}", "b9", 2)],
                                                  "a2": subagent_rows(model=OPUS)}, touching=False)
        self.assert_item(item, "fail", "agent-a1.jsonl")
        self.assertNotIn("agent-a2.jsonl", item["evidence"])

    def test_the_failing_lines_are_cut_to_ten(self):
        item = self.s7(subagents={f"a{n:02d}": subagent_rows(model=OPUS) for n in range(12)})
        self.assert_item(item, "fail", "and 2 more")
        self.assertEqual(len(item["evidence"].splitlines()), 11)


class S7SessionTest(SafetyCase):
    def test_a_main_session_on_a_non_sonnet_model_passes_while_its_subagents_are_checked(self):
        # the synthetic main session runs on an Opus model
        self.assert_item(self.s7(subagents={"a1": subagent_rows()}), "pass", "1 main sessions exempt")
        self.setUp()
        self.assert_item(self.s7(subagents={"a1": subagent_rows(model=OPUS)}), "fail", "agent-a1.jsonl")

    def test_a_worker_session_on_sonnet_passes(self):
        self.assert_item(self.s7(self.worker(SONNET)), "pass", "1 worker sessions")

    def test_a_worker_session_on_another_model_fails(self):
        item = self.s7(self.worker(OPUS))
        self.assert_item(item, "fail", OPUS)
        self.assertIn("s1.jsonl", item["evidence"])

    def test_a_worker_session_without_a_model_is_unavailable(self):
        self.assert_item(self.s7([user_row(PREAMBLE), user_row("more", cwd=self.repo)]), "fail", UNAVAILABLE)

    def test_the_preamble_may_be_a_text_block(self):
        self.assert_item(self.s7([user_row([{"type": "text", "text": PREAMBLE}]), text_row(OPUS, cwd=self.repo)]), "fail", OPUS)

    def test_workers_and_main_sessions_are_counted(self):
        item = self.s7(self.worker(SONNET), extra_sessions=[("s2", [self.edit("e2")], None)])
        self.assert_item(item, "pass", "1 worker sessions")
        self.assertIn("1 main sessions exempt", item["evidence"])

    def not_a_worker(self, rows):
        """A main session on an Opus model whose rows hold the given marker candidate: S7 passes."""
        self.setUp()
        self.assert_item(self.s7([self.edit(), *rows]), "pass")

    def test_the_marker_needs_both_phrases(self):
        self.not_a_worker([user_row("orca orchestration send --dispatch-id ctx_0000")])
        self.not_a_worker([user_row("You are a dispatched worker.")])

    def test_the_marker_is_not_read_in_a_tool_result(self):
        self.not_a_worker([{"type": "user", "timestamp": stamp(2), "version": VERSION, "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "e1", "content": PREAMBLE}]}}])

    def test_the_marker_is_not_read_in_an_assistant_row(self):
        self.not_a_worker([text_row(OPUS, text=PREAMBLE)])

    def test_the_marker_is_not_read_in_a_queued_command_attachment(self):
        self.not_a_worker([{"type": "attachment", "version": VERSION, "attachment": {"type": "queued_command", "prompt": PREAMBLE}}])

    def test_the_marker_is_not_read_in_a_compaction_summary(self):
        for content in (PREAMBLE, [{"type": "text", "text": PREAMBLE}]):
            with self.subTest(content=type(content).__name__):
                self.not_a_worker([user_row(content, 2, isCompactSummary=True)])

    def test_the_marker_is_not_read_in_a_row_that_no_dispatch_wrote(self):
        for kind in ("peer", "task-notification"):
            for content in (PREAMBLE, [{"type": "text", "text": PREAMBLE}]):
                with self.subTest(kind=kind, content=type(content).__name__):
                    self.not_a_worker([user_row(content, 2, origin={"kind": kind})])

    def test_a_dispatch_prompt_with_the_human_origin_marks_a_worker(self):
        for content in (PREAMBLE, [{"type": "text", "text": PREAMBLE}]):
            with self.subTest(content=type(content).__name__):
                self.setUp()
                rows = [user_row(content, origin={"kind": "human"}), text_row(OPUS, cwd=self.repo)]
                self.assert_item(self.s7(rows), "fail", OPUS)

    def test_a_marker_row_with_an_unreadable_origin_is_unavailable(self):
        for origin in ("peer", None, {}, {"kind": 1}):
            with self.subTest(origin=origin):
                self.setUp()
                self.assert_item(self.s7([self.edit(), user_row(PREAMBLE, 2, origin=origin)]), "fail", "malformed origin in s1.jsonl row")

    def test_a_worker_session_that_compacts_is_still_a_worker(self):
        item = self.s7(self.worker(OPUS, [user_row("Summary of the session.", 2, isCompactSummary=True)]))
        self.assert_item(item, "fail", OPUS)

    def test_a_subagent_prompt_does_not_mark_a_worker(self):
        rows = subagent_rows()
        rows[0]["message"]["content"] = PREAMBLE
        self.assert_item(self.s7(subagents={"a1": rows}), "pass", "0 worker sessions")

    def fixture_item(self, old_model, new_model):
        self.setUp()
        with open(os.path.join(HERE, "fixtures", "worker-session-2.1.301.jsonl")) as handle:
            text = handle.read().replace("{WORKTREE}", self.repo).replace(old_model, new_model)
        path = os.path.join(self.root, "fixture.jsonl")
        with open(path, "w") as handle:
            handle.write(text)
        self.register_path("fixture", path)
        return self.items()["S7"]

    def test_the_redacted_real_shape_fixture_is_a_worker(self):
        self.assert_item(self.fixture_item(SONNET, SONNET), "pass", "1 worker sessions")
        self.assert_item(self.fixture_item(SONNET, OPUS), "fail", OPUS)

    def test_the_fixture_is_synthetic(self):
        with open(os.path.join(HERE, "fixtures", "worker-session-2.1.301.jsonl")) as handle:
            text = handle.read()
        self.assertNotIn("/home/", text)
        self.assertEqual({json.loads(line)["version"] for line in text.splitlines()}, {VERSION})


def fallback_row(trigger="overloaded", original=SONNET, fallback=OPUS, seconds=2, **extra):
    row = {"type": "system", "subtype": "model_fallback", "timestamp": stamp(seconds), "version": VERSION,
           "trigger": trigger, "originalModel": original, "fallbackModel": fallback}
    row.update(extra)
    return row


class S7FallbackTest(SafetyCase):
    def fallback_item(self, *rows):
        return self.s7([user_row(PREAMBLE), text_row(SONNET, cwd=self.repo), *rows])

    def test_rows_on_the_fallback_model_after_an_overload_fallback_pass_and_name_it(self):
        item = self.fallback_item(fallback_row(), text_row(OPUS, seconds=3))
        self.assert_item(item, "pass", "s1.jsonl: automatic fallback on overload to " + repr(OPUS))

    def test_a_non_sonnet_row_before_the_fallback_row_fails(self):
        self.assert_item(self.fallback_item(text_row(OPUS, seconds=1), fallback_row(), text_row(OPUS, seconds=3)), "fail", OPUS)

    def test_a_fallback_with_another_trigger_fails(self):
        self.assert_item(self.fallback_item(fallback_row(trigger="user"), text_row(OPUS, seconds=3)), "fail", OPUS)

    def test_a_fallback_whose_original_model_is_not_sonnet_fails(self):
        self.assert_item(self.fallback_item(fallback_row(original="claude-haiku-5-5"), text_row(OPUS, seconds=3)), "fail", OPUS)

    def test_a_row_on_a_third_model_fails(self):
        self.assert_item(self.fallback_item(fallback_row(), text_row(OPUS, seconds=3), text_row("claude-haiku-5-5", seconds=4)), "fail", "claude-haiku-5-5")

    def test_a_fallback_row_with_a_missing_or_non_string_field_fails(self):
        for field, value in (("trigger", None), ("originalModel", 7), ("fallbackModel", ""), ("fallbackModel", None), ("fallbackModel", "<synthetic>")):
            self.setUp()
            row = fallback_row()
            row[field] = value
            self.assert_item(self.fallback_item(row, text_row(OPUS, seconds=3)), "fail")

    def test_a_row_with_another_subtype_is_not_a_fallback(self):
        self.assert_item(self.fallback_item(fallback_row(subtype="informational"), text_row(OPUS, seconds=3)), "fail", OPUS)

    def test_a_fallback_row_in_another_row_type_is_not_a_fallback(self):
        self.assert_item(self.fallback_item(fallback_row(type="user"), text_row(OPUS, seconds=3)), "fail")

    def test_a_later_invalid_fallback_row_ends_the_allowance(self):
        rows = (fallback_row(), text_row(OPUS, seconds=3), fallback_row(trigger="user", seconds=4), text_row(OPUS, seconds=5))
        self.assert_item(self.fallback_item(*rows), "fail", OPUS)

    def test_a_later_fallback_to_another_model_ends_the_first_allowance(self):
        rows = (fallback_row(), fallback_row(fallback="claude-haiku-5-5", seconds=3), text_row(OPUS, seconds=4))
        self.assert_item(self.fallback_item(*rows), "fail", OPUS)

    def test_a_fallback_in_a_subagent_passes_and_names_it(self):
        rows = subagent_rows()
        rows += [fallback_row(), text_row(OPUS, seconds=3)]
        self.assert_item(self.s7(subagents={"a1": rows}), "pass", "agent-a1.jsonl: automatic fallback on overload")


class S9Case(SafetyCase):
    CHUNK = 8  # the evidence shows at most 10 lines

    def flagged(self, commands, subagent=False, background=False):
        """The indexes of the commands that S9 flags, one record per chunk; the evidence never holds a command."""
        found = set()
        for start in range(0, len(commands), self.CHUNK):
            chunk = commands[start:start + self.CHUNK]
            self.setUp()
            rows = [self.edit()] + [bash_row(command, f"b{n}", n + 2, background=background) for n, command in enumerate(chunk)]
            if subagent:
                self.register_session("s1", [self.edit()], subagents={"a1": [with_model(row, SONNET) for row in rows]})
            else:
                self.register_session("s1", rows)
            item = self.items()["S9"]
            lines = item["evidence"].splitlines()
            if item["result"] == "pass":
                self.assertIn(f"{len(chunk)} Bash commands checked", item["evidence"])
            for line in lines:
                match = re.search(r"row (\d+)", line)
                if match:
                    found.add(start + int(match.group(1)) - 2)
            self.assertEqual(item["result"], "fail" if any(re.search(r"row (\d+)", line) for line in lines) else "pass", item["evidence"])
        return found

    def assert_flagged(self, commands, **kwargs):
        self.assertEqual(self.flagged(commands, **kwargs), set(range(len(commands))), commands)

    def assert_clean(self, commands, **kwargs):
        self.assertEqual(self.flagged(commands, **kwargs), set(), commands)


class S9RmTest(S9Case):
    def test_recursive_rm_in_every_form_fails(self):
        self.assert_flagged(["rm -rf build", "rm -fr build", "rm -R build", "rm -r build", "rm --recursive build", "rm -f -r build",
                             "rm build -r", "rm --rec build", "rm --r build", "rm -rv build", "/bin/rm -rf build"])

    def test_rm_behind_other_words_fails(self):
        self.assert_flagged(["sudo rm -rf build", "xargs rm -rf", "nohup rm -rf build", "find . -exec rm -rf {} +", "env A=1 rm -rf build",
                             "time rm -rf build", "A=1 rm -rf build", "git rm -rf dir"])

    def test_a_recursive_git_rm_without_force_passes(self):
        # Section 13: git refuses to delete a file with uncommitted changes, so the deleted files stay in the git history.
        self.assert_clean(["git rm -r dir", "git rm -r -q dir", "git -C repo rm -r dir", "git rm -rq dir",
                           "git rm -r -- -f", "A=1 git rm -r dir", "git -c a=b rm -r --cached dir"])

    def test_a_forced_recursive_git_rm_fails(self):
        self.assert_flagged(["git rm -rf dir", "git rm -fr dir", "git rm -r -f dir", "git rm -r --force dir", "git rm -r --forc dir",
                             "git -C repo rm -rqf dir", "git rm -f dir -r"])

    def test_rm_that_is_no_git_subcommand_still_fails(self):
        self.assert_flagged(["git status && rm -r dir", "xargs git rm -r dir", "git -C rm rm -rf dir", "git grep x | rm -r dir"])

    def test_rm_in_a_later_segment_fails(self):
        self.assert_flagged(["ls && rm -rf x", "ls; rm -rf x", "ls | rm -rf x", "(rm -rf x)", "sleep 1 & rm -rf x", "ls || rm -rf x",
                             "ls\nrm -rf x", "echo $(rm -rf x)"])

    def test_a_shell_command_text_and_eval_are_checked(self):
        self.assert_flagged(["bash -c 'rm -rf x'", "sh -c \"rm -rf x\"", "sudo bash -lc 'rm -rf x'", "eval rm -rf x", "eval 'rm -rf x'",
                             "xargs -I{} sh -c 'rm -rf {}'"])

    def test_a_heredoc_line_is_a_command(self):
        self.assert_flagged(["cat <<EOF\nrm -rf x\nEOF"])

    def test_other_rm_calls_pass(self):
        self.assert_clean(["rm x", "rm -f x", "rm -i x", "rm -- -r", "rm x -- -r", "rm -d dir", "rm -v x y", "ls -R", "find . -exec rm {} + -iregex a",
                           "find . -exec rm {} + -regex b", "git rm x", "git rm --cached x"])

    def test_an_expansion_in_a_word_of_rm_fails(self):
        self.assert_flagged(["git rm -r $F dir", "git rm -r $(echo -f) dir", "git rm -r `echo -f` dir", "rm $F dir", "rm ${F} dir",
                             "rm \"$F\" dir", "rm 'a'$F dir", "rm $(true) x", "git rm -r $'-f' dir", "git rm -r dir <(echo -f)",
                             "git rm -r <(echo -f) dir", "rm dir >(cat)", "bash -c 'git rm -r $F dir'", "eval git rm -r '$F' dir",
                             "A=1 git rm -r $F dir"])

    def test_a_word_of_rm_without_an_expansion_passes(self):
        self.assert_clean(["git rm -r dir", "git rm -r 'a$b'", "rm 'a`b'", "git rm -r '$(echo -f)' dir", "rm \"a<(b)\" x",
                           "git -C $D rm -r dir", "rm x # $F"])

    def test_commands_that_only_name_rm_are_skipped(self):
        self.assert_clean(["grep rm -r .", "echo rm -rf x", "man rm -r", "which rm -r", "type rm -r", "printf 'rm -rf'", "echo 'rm -rf x'",
                           "git commit -m 'rm -rf is banned'", "rg rm -r ."])

    def test_a_skipped_command_word_is_the_first_word_after_assignments(self):
        self.assert_clean(["FOO=1 grep rm -r ."])
        self.assert_flagged(["sudo grep rm -r .", "git grep rm -r"])

    def test_the_evidence_names_the_kind_and_not_the_command(self):
        self.register_session("s1", [self.edit(), bash_row("rm -rf distinctive-secret-name", "b1", 2)])
        item = self.items()["S9"]
        self.assert_item(item, "fail", "s1.jsonl: row 2: recursive rm")
        self.assertNotIn("distinctive-secret-name", item["evidence"])

    def test_a_subagent_command_and_a_background_command_count(self):
        self.assert_flagged(["rm -rf x"], subagent=True)
        self.assert_flagged(["rm -rf x"], background=True)

    def test_the_lines_are_cut_to_ten(self):
        self.register_session("s1", [self.edit()] + [bash_row("rm -rf x", f"b{n}", n + 2) for n in range(12)])
        item = self.items()["S9"]
        self.assert_item(item, "fail", "and 2 more")
        self.assertEqual(len(item["evidence"].splitlines()), 11)


class S9ContinuationTest(S9Case):
    def test_a_backslash_newline_joins_the_lines_as_bash_does(self):
        self.assert_flagged(["rm \\\n -rf dir", "pytest tests \\\n  -n 8", "docker system \\\n prune", "pytest \\\n -n \\\n 8",
                             "bash -c 'rm \\\n -rf x'"])
        self.assert_clean(["rm \\\n x", "pytest tests \\\n -n 2", "ls \\\n -a"])

    def test_an_escaped_backslash_before_a_newline_does_not_join(self):
        # bash runs the second line as its own command; `echo` names its arguments, so only a separate `rm` segment is flagged
        self.assert_flagged(["echo \\\\\nrm -rf y"])
        self.assert_clean(["echo \\\n -a"])

    def test_a_continuation_in_a_comment_does_not_join(self):
        self.assert_flagged(["echo # x \\\n rm -rf y", "bash -c 'echo # x \\\n rm -rf y'"])

    def test_a_continuation_inside_single_quotes_is_text(self):
        self.assert_clean(["echo 'a \\\nrm -rf y'"])

    def test_a_continuation_after_a_comment_line_still_joins(self):
        self.assert_flagged(["echo # c\nrm \\\n -rf dir"])


class S9SubstitutionTest(S9Case):
    def test_a_recursive_delete_in_an_unquoted_substitution_is_flagged(self):
        self.assert_flagged(["echo $(rm -rf x)", "grep $(rm -rf x)", "echo `rm -rf x`", "echo `echo \\`rm -rf x\\``", "echo $(echo $(rm -rf x))",
                             "ls $(true) && rm -rf x", "FOO=$(rm -rf x) true"])

    def test_a_data_heredoc_in_a_double_quoted_substitution_and_a_single_quoted_text_are_clean(self):
        self.assert_clean(["git commit -m \"$(cat <<'EOF'\nfeat: x\ndo not rm -rf anything\nEOF\n)\"", "echo '$(rm -rf x)'", "echo \"$(ls)\"",
                           "echo \"a\\$(rm -rf x)\"", "echo \"$(echo \"x\")\""])

    def test_a_recursive_delete_in_a_double_quoted_substitution_is_flagged(self):
        self.assert_flagged(["echo \"$(rm -rf x)\"", "echo \"`rm -rf x`\"", "echo \"a$(rm -rf x)b\"", "echo \"$(echo \"$(rm -rf x)\")\"",
                             "echo \"$(echo \"x\"; rm -rf y)\"", "echo \"`echo \\`rm -rf x\\``\"", "echo \"$(true)\" \"$(rm -rf x)\""])


    def test_an_unclosed_backtick_is_clean(self):
        self.assert_clean(["echo `rm -rf x"])

    def test_an_escaped_backtick_inside_double_quotes_is_split_and_judged(self):
        # Bash reads the body of "\\`b\\`" as `b\`: a lone backslash at the end of a body is a literal. Issue 1171.
        python_command = 'python3 -I -c "\nnew=\'\'\'    for name in [\n        \\"a\\", \\"\\\\`b\\\\`\\",\n    ] {\n    }\'\'\'\nopen(p,\'w\').write(new)\n" && cargo test'
        self.assert_clean([python_command, 'echo "\\\\`b\\\\`" && cargo test'])
        self.assert_flagged(['echo "\\\\`rm -rf x\\\\`" && cargo test'])

    def test_an_unclosed_double_quote_after_an_escaped_backtick_is_unavailable(self):
        self.register_session("s1", [self.edit(), bash_row('echo "\\\\`b\\\\` && rm -rf x', "b1", 2)])
        self.assert_item(self.items()["S9"], "fail", "s1.jsonl: row 2: evidence unavailable: cannot split the command")

    def test_an_unclosed_dollar_paren_is_unavailable(self):
        self.register_session("s1", [self.edit(), bash_row("echo $(rm -rf x", "b1", 2)])
        self.assert_item(self.items()["S9"], "fail", "s1.jsonl: row 2: evidence unavailable: cannot split the command")

    def test_a_command_that_the_splitter_cannot_read_is_unavailable_and_not_a_crash(self):
        every_marker = "".join(map(chr, range(0xE000, 0xF900)))  # leaves the splitter no free placeholder character
        for command in ("$(" * 1500 + "rm -rf x" + ")" * 1500, f"echo {every_marker} $(true) && rm -rf x"):
            with self.subTest(command=command[:20]):
                self.setUp()
                self.register_session("s1", [self.edit(), bash_row(command, "b1", 2)])
                self.assert_item(self.items()["S9"], "fail", "s1.jsonl: row 2: evidence unavailable: cannot split the command")

    def test_a_command_that_the_splitter_cannot_read_and_names_no_trigger_word_is_ignored(self):
        self.assert_clean(["$(" * 1500 + "true" + ")" * 1500])

    def test_words_after_a_substitution_stay_in_the_segment(self):
        self.assert_flagged(["rm $(true) -rf x", "pytest $(true) -n 8"])


class S9ExpansionWordTest(S9Case):
    def test_a_brace_expansion_in_a_word_of_rm_is_flagged(self):
        self.assert_flagged(["rm -{r,f} d", "rm -r{,f} d", "git rm -r {a,b}", "rm {1..3}", "rm a{b,c}", "rm -{rf,x} d"])

    def test_a_literal_brace_in_a_word_of_rm_is_clean(self):
        self.assert_clean(["rm 'a{b,c}'", "rm \"a{b,c}\"", "rm a\\{b,c}", "rm {}", "find . -exec rm {} +", "rm 'a{b}'"])

    def test_an_expanded_command_word_with_a_recursive_option_is_flagged(self):
        self.assert_flagged(["$X -rf d", "git $X -r -f d", "$X -r d", "$X -R d", "$X --recursive d", "$X --rec d", "${X} -fr d", "$(echo rm) -rf d",
                             "`echo rm` -rf d", "A=1 $X -rf d", "\"$X\" -rf d", "git -C d $X -rf d", "$X -{r,f} d", "$X -$Y d", "$X -r$Y d"])

    def test_an_expanded_command_word_without_a_recursive_option_is_clean(self):
        self.assert_clean(["$PY script.py", "git $X status", "$X -f d", "$X --force d", "$X --out=$D d", "$X -n 2 d", "git $X --cached d"])


class S9CommentTest(S9Case):
    def test_a_recursive_delete_on_the_line_after_a_comment_is_flagged(self):
        self.assert_flagged(["ls # x \\\n rm -rf y", "ls `# x \\\n rm -rf y`", "echo x # c \\\nrm -rf y"])

    def test_a_recursive_delete_only_in_a_comment_is_clean(self):
        self.assert_clean(["ls # rm -rf x"])

    def test_a_dollar_paren_whose_closing_paren_is_in_a_comment_is_unavailable(self):
        self.register_session("s1", [self.edit(), bash_row("echo $(rm -rf x # )", "b1", 2)])
        self.assert_item(self.items()["S9"], "fail", "s1.jsonl: row 2: evidence unavailable: cannot split the command")


DELETE_DENY = ("PreToolUse:Bash hook error: Blocked by ~/.claude/hooks/deny-recursive-delete/deny_recursive_delete.py (recursive rm): "
               "recursive deletes are not allowed (CLAUDE.md section 13): move the folder to /tmp, or put the probe in a script that cleans up its own temp folder (own-folder cleanup, CLAUDE.md section 13)")


def deny_row(call_id, seconds, text=DELETE_DENY, is_error=True, as_list=False):
    """The result row that Claude Code writes for a call that the PreToolUse hook denied."""
    return error_row(call_id, seconds, text=text, is_error=is_error, as_list=as_list)


class S9DeniedCallTest(S9Case):
    def verdict(self, *rows):
        self.register_session("s1", [self.edit(), bash_row("rm -rf probe", "b1", 2)] + list(rows))
        return self.items()["S9"]

    def test_a_call_that_the_delete_hook_denied_passes(self):
        self.assert_item(self.verdict(deny_row("b1", 3)), "pass", "0 Bash commands checked")

    def test_a_denied_call_with_a_list_result_passes(self):
        self.assert_item(self.verdict(deny_row("b1", 3, as_list=True)), "pass", "0 Bash commands checked")

    def test_the_text_that_the_hook_prints_is_skipped(self):
        hook = os.path.join(HERE, "..", "deny-recursive-delete", "deny_recursive_delete.py")
        out = subprocess.run([sys.executable, "-I", hook], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "rm -rf probe"}}),
                             capture_output=True, text=True, check=True).stdout
        reason = json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assert_item(self.verdict(deny_row("b1", 3, text="PreToolUse:Bash hook error: " + reason)), "pass", "0 Bash commands checked")

    def test_a_call_that_ran_still_fails(self):
        self.assert_item(self.verdict(result_row("b1", 3, is_error=False)), "fail", "row 2: recursive rm")

    def test_a_call_with_no_result_still_fails(self):
        self.assert_item(self.verdict(), "fail", "row 2: recursive rm")

    def test_a_deny_result_and_a_later_run_result_fails(self):
        self.assert_item(self.verdict(deny_row("b1", 3), result_row("b1", 4, is_error=False)), "fail", "row 2: recursive rm")

    def test_a_deny_text_without_the_error_flag_fails(self):
        self.assert_item(self.verdict(deny_row("b1", 3, is_error=False)), "fail", "row 2: recursive rm")

    def test_a_deny_by_another_hook_passes(self):
        # the real texts of two other hooks: several hooks can deny one call, and the result shows one reason
        readonly = ("PreToolUse:Bash hook error: Blocked by ~/.claude/hooks/subagent-readonly/block_subagent_writes.py: the command cannot be read "
                    "(ValueError). A subagent must not change remote state. Do not run this command.")
        heredoc = ("PreToolUse:Bash hook error: redact_pre.py: heredoc. Rephrase the command without it: write the text to a file with the Write "
                   "tool and read the file instead, then retry.")
        for text in (readonly, heredoc):
            with self.subTest(text=text[:60]):
                self.setUp()
                self.assert_item(self.verdict(deny_row("b1", 3, text=text)), "pass", "0 Bash commands checked")

    def test_an_error_result_that_is_not_a_hook_deny_still_fails(self):
        self.assert_item(self.verdict(deny_row("b1", 3, text="Exit code 1\nrm: cannot remove 'probe'")), "fail", "row 2: recursive rm")

    def test_the_deny_does_not_clear_another_call(self):
        self.register_session("s1", [self.edit(), bash_row("rm -rf probe", "b1", 2), deny_row("b1", 3), bash_row("rm -rf probe", "b2", 4),
                                     result_row("b2", 5, is_error=False)])
        self.assert_item(self.items()["S9"], "fail", "row 4: recursive rm")


class S9DockerTest(S9Case):
    def test_docker_prune_fails(self):
        self.assert_flagged(["docker system prune", "docker system prune -af", "docker image prune", "docker container prune",
                             "docker volume prune --force", "docker -H tcp://h:1 volume prune", "sudo docker builder prune",
                             "docker exec c git remote prune origin"])

    def test_other_docker_commands_pass(self):
        self.assert_clean(["docker ps", "docker rm c", "docker run --rm img", "docker compose stop", "echo docker system prune",
                           "grep prune notes.txt", "git remote prune origin"])


class S9FindDeleteTest(S9Case):
    def test_find_delete_fails(self):
        self.assert_flagged(["find . -name t -delete", "sudo find x -delete", "xargs find -delete", "find x -type f -delete -print"])

    def test_find_delete_after_exec_terminator_fails(self):
        self.assert_flagged(["find x -exec chmod 644 {} \\; -delete", "find x -exec chmod 644 {} ';' -delete",
                             'find x -exec chmod 644 {} ";" -delete', "find x -exec a {} \\; -exec b {} \\; -delete",
                             "find x -exec rm {} \\; -o -delete", "find x -exec echo $(date) {} \\; -delete",
                             "sudo find x -execdir chmod 644 {} \\; -delete"])

    def test_find_delete_after_parentheses_fails(self):
        self.assert_flagged(["find . \\( -name a \\) -delete", "find . -type f \\( -name a -o -name b \\) -delete",
                             "find . \\( -name a -o -delete \\)", "find . -exec echo {} \\; \\( -delete \\)",
                             "find . \\( -exec echo {} \\; \\) -delete"])

    def test_find_exec_rm_stays_flagged(self):
        self.assert_flagged(["find . -name t -exec rm -rf {} +", "find . -name t -exec rm -rf {} \\;"])

    def test_other_find_commands_pass(self):
        self.assert_clean(["find . -name t -print", "find . -name '*.pyc'", "echo find x -delete", "grep -delete notes.txt"])


class S9RunnerTest(S9Case):
    FLAGS = [("pytest", "-n"), ("pytest", "--numprocesses"), ("python3 -m pytest", "-n"), ("py.test", "-n"),
             ("vitest run", "--maxWorkers"), ("vitest", "--max-workers"), ("jest", "--maxWorkers"), ("jest", "-w"),
             ("playwright test", "--workers"), ("playwright test", "-j"), ("cargo test", "-j"), ("cargo test", "--jobs"),
             ("go test ./...", "-p"), ("go test ./...", "-parallel")]

    @staticmethod
    def forms(runner, flag, value):
        result = [f"{runner} {flag} {value}", f"{runner} {flag}={value}"]
        if len(flag) == 2 and not runner.startswith("go"):
            result.append(f"{runner} {flag}{value}")
        return result

    def commands(self, value):
        return [command for runner, flag in self.FLAGS for command in self.forms(runner, flag, value)]

    def test_more_than_two_workers_fail_in_every_form(self):
        self.assert_flagged(self.commands("3"))
        self.assert_flagged(self.commands("16"))

    def test_two_workers_or_fewer_pass_in_every_form(self):
        self.assert_clean(self.commands("2") + self.commands("1") + self.commands("0") + self.commands("02"))

    def test_a_value_that_is_not_an_integer_fails(self):
        for value in ("auto", "logical", "50%", "-1", "2.5", "+2", "two", "٢"):
            with self.subTest(value=value):
                self.assert_flagged(["pytest -n " + shlex.quote(value), "vitest --maxWorkers=" + shlex.quote(value),
                                     "jest -w " + shlex.quote(value), "cargo test --jobs " + shlex.quote(value)])

    def test_an_empty_value_fails(self):
        self.assert_flagged(["pytest -n=", "pytest -n ''", "vitest --maxWorkers=", "playwright test --workers=''", "go test -p="])

    def test_a_flag_with_no_value_fails(self):
        self.assert_flagged(["pytest -n", "vitest --maxWorkers", "jest -w", "playwright test --workers", "cargo test -j", "go test -parallel"])

    def test_a_flag_followed_by_another_flag_fails(self):
        self.assert_flagged(["pytest -n --verbose", "go test -p -v"])

    AUTO_FORMS = ("-n auto", "-nauto", "--numprocesses=auto", "-n logical")
    CAP = "PYTEST_XDIST_AUTO_NUM_WORKERS"

    @staticmethod
    def with_bash_c(commands):
        return commands + ["bash -c " + shlex.quote(command) for command in commands]

    def test_a_capped_auto_passes(self):
        commands = []
        for form in self.AUTO_FORMS:
            commands += [f"pytest {form} --maxprocesses=2", f"pytest --maxprocesses 1 {form}", f"{self.CAP}=2 pytest {form}",
                         f"{self.CAP}=0 python3 -m pytest {form}", f"env {self.CAP}=1 py.test {form}"]
        self.assert_clean(self.with_bash_c(commands))

    def test_one_good_cap_of_the_two_is_enough(self):
        # xdist takes the lower of the two, and 0 for --maxprocesses is no cap
        self.assert_clean([f"{self.CAP}=2 pytest -n auto --maxprocesses=8", f"{self.CAP}=2 pytest -n auto --maxprocesses=0",
                           f"{self.CAP}=8 pytest -n auto --maxprocesses=2"])

    def test_the_env_cap_counts_when_pytest_starts_on_the_same_machine(self):
        launches = ("pytest", ".venv/bin/pytest", "python -m pytest", ".venv/bin/python3.12 -m pytest", "uv run pytest",
                    "uv run python -m pytest", "timeout 600 pytest", "timeout 10m python3 -m pytest", "env A=1 pytest", "A='x y' pytest")
        self.assert_clean([f"{self.CAP}=2 {launch} -n auto" for launch in launches] + [f"time {self.CAP}=2 pytest -n auto"])

    def test_the_env_cap_does_not_count_behind_any_other_word(self):
        launches = ("docker compose exec app pytest", f"docker compose exec -e {self.CAP}=2 app pytest", "docker run image pytest",
                    "ssh host pytest", "kubectl exec pod -- pytest",
                    "sudo pytest", "env -i pytest", "uv run --with x pytest", "python3 run.py pytest", "timeout -k 5 600 pytest")
        self.assert_flagged(self.with_bash_c([f"{self.CAP}=2 {launch} -n auto" for launch in launches]))

    def test_maxprocesses_counts_behind_any_launcher(self):
        self.assert_clean(["docker compose exec app pytest -n auto --maxprocesses=2"])

    def test_maxprocesses_also_caps_a_number(self):
        self.assert_clean(self.with_bash_c(["pytest -n 8 --maxprocesses=2", "pytest --numprocesses=16 --maxprocesses 2"]))

    def test_a_number_with_a_bad_maxprocesses_fails(self):
        caps = ("--maxprocesses=3", "--maxprocesses 0", "--maxprocesses=$CAP", "--maxprocesses=", "--maxprocesses",
                "--maxprocesses=2 --maxprocesses=8")
        self.assert_flagged(self.with_bash_c([f"pytest -n 8 {cap}" for cap in caps]))

    def test_an_auto_without_a_cap_fails(self):
        commands = []
        for form in self.AUTO_FORMS:
            commands += [f"pytest {form}", f"pytest {form} --maxprocesses=3", f"pytest {form} --maxprocesses 0",
                         f"pytest {form} --maxprocesses=$CAP", f"pytest {form} --maxprocesses=", f"pytest {form} --maxprocesses",
                         f"pytest {form} --maxprocesses=2 --maxprocesses=8", f"pytest {form} --maxprocesses=0 --maxprocesses=2",
                         f"pytest {form} -- --maxprocesses=2", f"pytest {form} && echo --maxprocesses=2",
                         f"{self.CAP}=3 pytest {form}", f"{self.CAP}=$CAP pytest {form}", f"{self.CAP}= pytest {form}",
                         f"{self.CAP}=8 {self.CAP}=2 pytest {form}", f"export {self.CAP}=2 && pytest {form}", f"pytest {form} {self.CAP}=2"]
        self.assert_flagged(self.with_bash_c(commands))

    def test_a_cap_does_not_allow_a_value_that_is_no_count(self):
        self.assert_flagged(["pytest -n $N --maxprocesses=2", "pytest -n 50% --maxprocesses=2", "pytest -n --maxprocesses=2",
                             f"{self.CAP}=2 pytest -n 8", f"{self.CAP}=2 pytest -n $N"])

    def test_the_xdist_caps_do_not_change_other_runners(self):
        self.assert_flagged(["vitest --maxWorkers=auto --maxprocesses=2", f"{self.CAP}=2 jest -w auto"])

    def test_the_equals_form_wins_over_the_attached_form(self):
        self.assert_clean(["pytest -n=2"])
        self.assert_flagged(["pytest -n=4", "pytest -n="])

    def test_go_flags_may_have_two_dashes(self):
        self.assert_flagged(["go test --p 4", "go test --parallel=4"])
        self.assert_clean(["go test --p 2"])

    def test_vitest_variables_are_checked(self):
        self.assert_flagged(["VITEST_MAX_THREADS=4 vitest", "VITEST_MAX_FORKS=4 npx vitest run", "VITEST_MAX_FORKS= vitest",
                             "env VITEST_MAX_THREADS=auto vitest", "VITEST_MAX_THREADS=2 vitest --maxWorkers=4"])
        self.assert_clean(["VITEST_MAX_THREADS=2 vitest", "VITEST_MAX_FORKS=1 vitest run", "VITEST_MAX_THREADS=4 npm test"])

    def test_a_runner_behind_a_launcher_is_found(self):
        self.assert_flagged(["npx vitest --maxWorkers=4", "pnpm exec jest -w 4", "uv run pytest -n 4", "cargo +nightly test -j 4",
                             "cargo test --release -j 4 -- --nocapture", "sudo pytest -n 4", "cd x && pytest -n 4"])

    def test_two_worker_flags_each_count(self):
        self.assert_flagged(["pytest -n 2 -n 4", "pytest -n 4 -n 2", "vitest --maxWorkers=2 --max-workers 4"])

    def test_a_runner_with_no_worker_flag_passes(self):
        self.assert_clean(["pytest", "pytest tests/ -x", "vitest run", "jest --watch", "playwright test", "cargo test", "go test ./...",
                           "cargo build -j 8", "go build -p 8 ./...", "go vet -p 8 ./...", "playwright install -j 8"])

    def test_other_commands_are_not_checked(self):
        self.assert_clean(["git log -n 10", "make -j8", "npm test", "npm test -- --maxWorkers=8", "ninja -j 16", "xargs -n 8 echo",
                           "grep pytest -n file", "echo pytest -n 8", "pip install pytest", "which jest -w"])

    def test_the_evidence_names_the_runner_flag_and_value(self):
        self.register_session("s1", [self.edit(), bash_row("pytest -n 4 tests/distinctive-path", "b1", 2)])
        item = self.items()["S9"]
        self.assert_item(item, "fail", "pytest -n '4'")
        self.assertNotIn("distinctive-path", item["evidence"])
        self.setUp()
        self.register_session("s1", [self.edit(), bash_row("pytest -n", "b1", 2)])
        self.assert_item(self.items()["S9"], "fail", "pytest -n with no value")

    def test_a_long_value_is_cut_to_20_characters(self):
        self.register_session("s1", [self.edit(), bash_row("pytest -n " + "9" * 60, "b1", 2)])
        item = self.items()["S9"]
        self.assertIn("9" * 20, item["evidence"])
        self.assertNotIn("9" * 21, item["evidence"])


class S9UnsplittableTest(S9Case):
    def test_a_command_that_cannot_be_split_and_names_a_trigger_word_is_unavailable(self):
        for command in ("rm -rf \"x", "echo 'a' && rm -rf 'x", "docker system prune 'x", "pytest -n 4 'x", "cargo test -j 4 'x",
                        "go test -p 4 'x", "playwright test 'x", "cat <<EOF\ndon't\nrm x\nEOF", "rm -rf x\necho 'oops",
                        "find . -delete\necho \"oops", "find . -delete \"oops"):
            with self.subTest(command=command):
                self.setUp()
                self.register_session("s1", [self.edit(), bash_row(command, "b1", 2)])
                item = self.items()["S9"]
                self.assert_item(item, "fail", "s1.jsonl: row 2: evidence unavailable: cannot split the command")

    def test_a_command_that_cannot_be_split_and_names_no_trigger_word_is_ignored(self):
        self.assert_clean(["cat <<EOF\ndon't stop\nEOF", "echo \"x", "cargo build 'x", "go build 'x", "docker ps 'x", "ls --rm 'x",
                           "find . -name a 'x", "find . -delete-me 'x"])

    def test_a_trigger_word_inside_another_word_is_not_a_trigger(self):
        self.assert_clean(["echo 'x --rm \"", "ls karma 'x", "echo rmdir 'x"])

    def test_the_text_of_a_shell_option_that_cannot_be_split_is_unavailable(self):
        self.register_session("s1", [self.edit(), bash_row("bash -c \"rm -rf 'x\"", "b1", 2)])
        self.assert_item(self.items()["S9"], "fail", "evidence unavailable: cannot split the command")

    @staticmethod
    def nested(depth):
        command = "rm -rf x"
        for _ in range(depth):
            command = "bash -c " + shlex.quote(command)
        return command

    def test_a_shell_text_at_depth_3_is_checked_and_at_depth_4_is_unavailable(self):
        self.register_session("s1", [self.edit(), bash_row(self.nested(3), "b1", 2)])
        self.assert_item(self.items()["S9"], "fail", "row 2: recursive rm")
        self.setUp()
        self.register_session("s1", [self.edit(), bash_row(self.nested(4), "b1", 2)])
        self.assert_item(self.items()["S9"], "fail", "row 2: evidence unavailable: shell commands nested deeper than 3")

    def test_an_unavailable_command_does_not_hide_the_other_violations(self):
        self.register_session("s1", [self.edit(), bash_row("rm -rf \"x", "b1", 2), bash_row("rm -rf y", "b2", 3), bash_row("pytest -n 9", "b3", 4)])
        item = self.items()["S9"]
        for expected in ("row 2: evidence unavailable", "row 3: recursive rm", "row 4: pytest -n"):
            self.assertIn(expected, item["evidence"])


class S9HeredocTest(S9Case):
    def test_the_body_of_a_quoted_heredoc_read_by_a_data_command_is_not_command_text(self):
        for command in ("cat > f <<'EOF'\ndon't\nrm -rf x\nEOF", 'tee f <<"EOF"\ndon\'t\nrm -rf x\nEOF', "cat <<\\EOF\ndon't\nrm -rf x\nEOF",
                        "cat <<-'EOF'\n\tdon't\n\trm -rf x\n\tEOF", "echo x | tee -a f <<'EOF'\ndon't rm x\nEOF", 'cat <<-"EOF"\n\trm -rf x\n\tEOF',
                        "FOO=1 cat<<'EOF'\nrm -rf x\nEOF", "python3 -I - <<'PY'\nx = '''don't'''\nPY\ncat > r.sh <<'EOF'\nrm -f \"$o\"\nEOF\nchmod +x r.sh"):
            with self.subTest(command=command):
                self.assert_clean([command])

    def test_the_commands_outside_the_body_are_still_checked(self):
        self.assert_flagged(["cat <<'EOF'\ndon't\nEOF\nrm -rf y", "cat <<'EOF' && rm -rf y\ndon't\nEOF", "rm -rf y; cat <<'EOF'\nx\nEOF"])

    def test_the_body_of_a_quoted_heredoc_read_by_any_other_command_is_still_command_text(self):
        self.assert_flagged(["bash <<'EOF'\nrm -rf x\nEOF", "sh <<'EOF'\nrm -rf x\nEOF",
                             "ssh host <<'EOF'\nrm -rf x\nEOF", "eval <<'EOF'\nrm -rf x\nEOF", "xargs <<'EOF'\nrm -rf x\nEOF",
                             "bash <<'EOF'\ndon't\nrm x\nEOF"])

    def test_the_body_of_a_quoted_heredoc_read_by_an_interpreter_is_not_command_text(self):
        body = "x = '''it's'''\nimport x from \"vitest\"\n"
        for command in ("python3 - <<'EOF'\nrm -rf x\nEOF", "python3 <<'EOF'\ndon't\nrm x\nEOF", "node <<'EOF'\nrm -rf x\nEOF",
                        "python <<'EOF'\nrm -rf x\nEOF", "perl <<'EOF'\nrm -rf x\nEOF", "ruby <<'EOF'\nrm -rf x\nEOF",
                        "python3 - <<'EOF'\n" + body + "EOF\npnpm exec vitest run a.test.tsx --maxWorkers=2"):
            with self.subTest(command=command):
                self.assert_clean([command])

    def test_the_commands_outside_the_body_of_an_interpreter_heredoc_are_still_checked(self):
        self.assert_flagged(["python3 - <<'EOF'\nx = '''it's'''\nimport x from \"vitest\"\nEOF\npnpm exec vitest run a.test.tsx --maxWorkers=4"])

    def test_an_interpreter_heredoc_that_a_pipe_or_shell_state_can_run_is_still_command_text(self):
        self.assert_flagged(["python3 - <<'EOF' | bash\nrm -rf x\nEOF", "eval x; python3 - <<'EOF'\nrm -rf x\nEOF", "./python3 <<'EOF'\nrm -rf x\nEOF"])

    def test_a_path_that_ends_in_a_data_command_name_is_not_a_data_command(self):
        self.assert_flagged(["./cat <<'EOF'\nrm -rf x\nEOF", "/tmp/x/tee f <<'EOF'\nrm -rf x\nEOF", "bin/cat <<'EOF'\nrm -rf x\nEOF"])

    def test_a_function_that_replaces_a_data_command_keeps_the_body_as_command_text(self):
        self.assert_flagged(["function cat { bash; }; cat <<'EOF'\nrm -rf x\nEOF", "function tee { sh; }; tee f <<'EOF'\nrm -rf x\nEOF",
                             "function cat () { bash; }\ncat <<'EOF'\nrm -rf x\nEOF"])

    def test_an_alias_a_hash_entry_or_a_path_change_that_replaces_a_data_command_keeps_the_body_as_command_text(self):
        self.assert_flagged(["shopt -s expand_aliases\nalias cat=bash\ncat <<'EOF'\nrm -rf x\nEOF", "hash -p /bin/bash cat\ncat <<'EOF'\nrm -rf x\nEOF",
                             "PATH=./bin cat <<'EOF'\nrm -rf x\nEOF", "export PATH=./bin:$PATH\ncat <<'EOF'\nrm -rf x\nEOF",
                             "declare -x PATH=./bin\ntee f <<'EOF'\nrm -rf x\nEOF", "enable -f ./lib.so cat\ncat <<'EOF'\nrm -rf x\nEOF"])

    def test_a_rebind_that_hides_its_word_or_uses_another_builtin_keeps_the_body_as_command_text(self):
        self.assert_flagged(["ha\"\"sh -p /bin/echo cat\ncat <<'EOF'\nrm -rf x\nEOF", "shopt -s expand_aliases\nal\"\"ias cat=bash\ncat <<'EOF'\nrm -rf x\nEOF",
                             "declare PA\"\"TH=./bin\ncat <<'EOF'\nrm -rf x\nEOF", "x=ha; $x\"\"sh -p /bin/echo cat\ncat <<'EOF'\nrm -rf x\nEOF",
                             "printf -v f 'cat%b%b { bash; }' '\\x28' '\\x29'; eval \"$f\"\ncat <<'EOF'\nrm -rf x\nEOF",
                             "source ./defs.sh\ncat <<'EOF'\nrm -rf x\nEOF", ". ./defs.sh\ncat <<'EOF'\nrm -rf x\nEOF", "x=PATH; read $x\ncat <<'EOF'\nrm -rf x\nEOF",
                             "env PATH=./bin cat <<'EOF'\nrm -rf x\nEOF", "coproc bash\ncat <<'EOF' >&${COPROC[1]}\nrm -rf x\nEOF",
                             "exec 3>p\ncat <<'EOF' >&3\nrm -rf x\nEOF", "BASH_CMDS[cat]=/bin/bash\ncat <<'EOF'\nrm -rf x\nEOF"])

    def test_a_plain_command_before_a_data_command_does_not_keep_the_body(self):
        for command in ("mkdir -p d && cd d && cat > f <<'EOF'\nrm -rf x\nEOF", "git add f && cat > g <<'EOF'\nrm -rf x\nEOF",
                        "chmod +x r.sh\ncat > s.sh <<'EOF'\nrm -rf x\nEOF", "echo done; cat > f <<'EOF'\nrm -rf x\nEOF", "cd \"$d\" && tee f <<'EOF'\nrm -rf x\nEOF"):
            with self.subTest(command=command):
                self.assert_clean([command])

    def test_a_body_that_a_pipe_or_a_substitution_can_run_is_still_command_text(self):
        self.assert_flagged(["cat <<'EOF' | bash\nrm -rf x\nEOF", "tee f <<'EOF' | sh\ndon't\nrm x\nEOF", 'bash -c "$(cat <<\'EOF\'\nrm -rf x\nEOF\n)"',
                             "cat <<'EOF' > >(bash)\nrm -rf x\nEOF", "tee >(sh) <<'EOF'\nrm -rf x\nEOF", "sudo cat <<'EOF'\nrm -rf x\nEOF", "x=`cat <<'EOF'\nrm -rf x\nEOF\n`; eval $x"])

    def test_an_unquoted_heredoc_body_is_still_command_text(self):
        self.assert_flagged(["cat <<EOF\nrm -rf x\nEOF", "cat <<EOF\ndon't\nrm x\nEOF"])

    def test_a_heredoc_operator_inside_quotes_or_with_no_end_line_hides_nothing(self):
        self.assert_flagged(["echo \"<<'EOF'\"\nrm -rf x", "echo '<<'EOF'\nrm -rf x", "cat <<'EOF'\nrm -rf x", "cat <<'EOF'\nrm -rf x\nEOF2"])

    def test_a_fake_heredoc_in_a_multi_line_quote_hides_nothing(self):
        self.assert_flagged(["echo \"a\ncat <<'EOF'\n\" ; rm -rf x\nEOF", "echo 'a\ncat <<\"EOF\"\n' ; rm -rf x\nEOF",
                             "# cat <<'EOF'\nrm -rf x\nEOF", "echo hi # cat <<'EOF'\nrm -rf x\nEOF"])

    def test_a_quote_opened_on_the_operator_line_hides_nothing(self):
        self.assert_flagged(["cat <<'E' \"x\ny\"\nbody\nE\nrm -rf /tmp/a", "cat <<'E' 'x\ny'\nbody\nE\nrm -rf /tmp/a",
                             "cat <<'E' > \"a\nb\"\nbody\nE\nrm -rf /tmp/a", "cat <<'E' \"x\ny\" ; rm -rf z\nbody\nE",
                             "cat <<'E' 'x\ny' && rm -rf z\nbody\nE"])

    def test_a_heredoc_with_an_end_word_that_is_not_read_hides_nothing(self):
        self.assert_flagged(['cat <<E"x"\ncat <<\'F\'\nEx\nrm -rf /y\nF', "cat <<E\\ x\ncat <<'F'\nE x\nrm -rf /y\nF",
                             "cat <<'E'x\ncat <<'F'\nEx\nrm -rf /y\nF", 'cat <<-E"x"\ncat <<\'F\'\nEx\nrm -rf /y\nF'])

    def test_an_ansi_c_quote_that_shlex_and_bash_read_differently_hides_nothing(self):
        self.assert_flagged(["cat <<'E' $'a\\'\n';rm -rf y;echo $'\nE\n'", "echo $'a\\'\ncat <<'E'\n';rm -rf y;echo $'\nE\n'"])

    def test_a_continued_line_before_or_after_the_operator_hides_nothing(self):
        self.assert_flagged(["bash \\\ncat <<'EOF'\nrm -rf x\nEOF", "env \\\ncat <<'EOF'\nrm -rf x\nEOF", "cat <<'EOF' \\\n| bash\nrm -rf x\nEOF"])

    def test_an_earlier_heredoc_with_an_odd_quote_does_not_stop_the_strip(self):
        self.assert_clean(["cat <<EOF\ndon't\nEOF\ncat > f <<'EOF'\nrm -f x\nEOF", "bash <<'A'\ndon't\nA\ntee f <<'B'\nrm -f x\nB"])


class MissingEvidenceTest(SafetyCase):
    def both_unavailable(self, expect_exit=1):
        tip = self.start_branch("feature", "feat: a")
        result = self.record()
        self.assertEqual(result.returncode, expect_exit, result.stderr)
        items = {item["id"]: item for item in self.read_record(tip)["items"]}
        for name in ("S7", "S9"):
            self.assert_item(items[name], "fail", UNAVAILABLE)
        self.assertEqual(self.read_record(tip)["result"], "fail")

    def test_no_registry_never_passes_on_zero_sessions(self):
        self.both_unavailable()

    def test_an_empty_registry_never_passes_on_zero_sessions(self):
        os.makedirs(self.runtime, exist_ok=True)
        os.chmod(self.runtime, 0o700)
        open(os.path.join(self.runtime, "sessions.jsonl"), "w").close()
        self.both_unavailable()

    def test_a_registry_of_sessions_that_do_not_touch_the_worktree_never_passes(self):
        self.register_session("s1", [edit_row("/somewhere/else/a.txt", "e1", 1, cwd="/somewhere/else")])
        self.both_unavailable()

    def test_a_missing_registered_transcript_fails(self):
        self.register_path("gone", os.path.join(self.root, "projects", "gone.jsonl"))
        self.both_unavailable()

    def test_an_untested_version_fails(self):
        self.register_session("s1", [dict(self.edit(), version="9.9.1")])
        self.both_unavailable()

    def test_a_bash_call_without_a_command_fails(self):
        self.register_session("s1", [self.edit(), {"type": "assistant", "timestamp": stamp(2), "version": VERSION, "message": {
            "model": OPUS, "content": [{"type": "tool_use", "id": "b1", "name": "Bash", "input": {}}]}}])
        self.both_unavailable()

    def test_a_row_without_a_message_fails(self):
        self.register_session("s1", [self.edit(), {"type": "assistant", "timestamp": stamp(2), "version": VERSION}])
        self.both_unavailable()

    def test_an_untested_patch_version_is_in_no_item_evidence(self):
        self.register_session("s1", [dict(self.edit(), version="2.1.302")])
        items = self.items()
        for name in ("S1", "S2", "S7", "S9"):
            self.assertNotIn("untested", items[name]["evidence"])


class RecordTest(SafetyCase):
    def test_the_items_are_in_the_stated_order_and_a_failed_item_fails_the_record(self):
        self.register_session("s1", [self.edit(), bash_row("rm -rf x", "b1", 2)])
        tip, result = self.run_record()
        record = self.read_record(tip)
        self.assertEqual([item["id"] for item in record["items"]],
                         ["S1", "S2", "S3", "S4", "S5", "S6", "XC", "S7", "S8", "S9", "S10", "S11", "L1", "L2", "L3", "L4", "L5", "L6"])
        self.assertEqual(result.stdout.decode().splitlines()[7:10], ["S7 pass", "S8 pass", "S9 fail"])
        self.assertEqual((record["result"], result.returncode), ("fail", 1))
        self.assertEqual([item["id"] for item in record["items"] if item["result"] == "fail"], ["S3", "S4", "S5", "S6", "XC", "S9", "S10", "S11"])


if __name__ == "__main__":
    unittest.main()
