import importlib.util
import json
import os
import stat
import sys

from audit_support import AuditCase
from test_api_options import audit
from test_claude_md import REPO, ROOT_CLAUDE_MD, RuleTextCase, read, section
from test_gate import GateTestCase

SID = "s1"  # the session id of `AuditCase.gate`
WORK = "/work/example-task"
CREATE = "orca worktree create --branch fix/example-task --issue 7"
AGENT_CREATE = CREATE + " --agent claude --model sonnet --prompt hello"
LAUNCH = f"orca agent launch --agent claude --model sonnet --worktree path:{WORK} --prompt hello"
NO_RECORD = "no small-dispatch record"
LAUNCH_FORM_TEXT = "the form of this `orca agent launch` is not accepted"
CREATE_FORM_TEXT = "the form of this `orca worktree create` that starts an agent is not accepted"
UNCHECKED = "unchecked command form: run %s as a plain command"  # then the pointer of the small-dispatch forms


class SmallGateCase(GateTestCase):
    def small_record(self, issue=7, worktree=WORK, sid=SID):
        record = {"session_id": sid, "issue": issue, "worktree": worktree, "remote_url": "x", "time": "t", "result": "pass"}
        self.write_text(f"small-dispatch-{sid}-{issue}.json", json.dumps(record))

    def write_text(self, name, text):
        os.makedirs(self.runtime, 0o700, exist_ok=True)
        with open(os.path.join(self.runtime, name), "w") as handle:
            handle.write(text)

    def pre_dispatch(self, result="pass"):
        self.write_text(f"pre-dispatch-{SID}.json", json.dumps({"session_id": SID, "result": result}))

    def assert_all(self, commands, denied=None):
        for command in commands:
            with self.subTest(command=command):
                result = self.gate(command)
                if denied is None:
                    self.assert_allowed(result)
                else:
                    self.assert_denied(result, denied)

    def assert_form_denied(self, commands, text):
        """Each command is denied for its form: the text names the form and does not send the session to the record step."""
        for command in commands:
            with self.subTest(command=command):
                result = self.gate(command)
                self.assert_denied(result, text)
                self.assertNotIn(NO_RECORD, self.denial(result))


class AgentCreateTest(SmallGateCase):
    def test_a_record_for_the_issue_allows_it_in_every_option_spelling(self):
        self.small_record()
        self.assert_all((AGENT_CREATE, f"cd {self.repo} && {AGENT_CREATE}", CREATE + " --agent=claude", CREATE + " --prompt hi",
                         AGENT_CREATE.replace("--issue 7", "--issue=7")))

    def test_no_record_a_record_for_another_issue_or_another_session_is_denied(self):
        self.assert_all((AGENT_CREATE,), NO_RECORD)
        self.small_record(issue=8)
        self.small_record(sid="other")
        self.assert_all((AGENT_CREATE,), NO_RECORD)

    def test_no_issue_or_an_issue_that_cannot_be_read_is_denied(self):
        self.small_record()
        self.assert_form_denied(("orca worktree create --branch fix/example-task --agent claude", AGENT_CREATE + " --issue 7", AGENT_CREATE + " --issue=7",
                                 "orca worktree create --branch fix/example-task --issue abc --agent claude", AGENT_CREATE + " -- --issue 7",
                                 "orca worktree create --branch fix/example-task --comment --issue --prompt x --agent claude"), CREATE_FORM_TEXT)

    def test_a_create_whose_command_cannot_be_parsed_names_the_form(self):
        self.small_record()
        self.assert_form_denied((AGENT_CREATE + ' "unbalanced',), CREATE_FORM_TEXT)

    def test_a_passing_pre_dispatch_record_allows_it_and_a_failed_one_does_not(self):
        self.pre_dispatch("fail")
        self.assert_all((AGENT_CREATE,), NO_RECORD)
        self.pre_dispatch()
        self.assert_all((AGENT_CREATE, "orca worktree create --branch fix/example-task --agent claude"))

    def test_a_create_with_no_agent_and_a_help_command_are_not_affected(self):
        self.assert_all((CREATE, CREATE + " --no-parent", "orca worktree create --help", "orca worktree create -h", "orca worktree list",
                         "bash -c 'orca worktree create --branch fix/example-task'"))

    def test_a_wrapped_create_with_an_agent_is_denied(self):
        self.small_record()
        self.assert_all((f"bash -c '{AGENT_CREATE}'", f"eval \"{AGENT_CREATE}\""), UNCHECKED % "orca worktree create --agent")

    def test_a_record_that_is_not_valid_is_a_hook_error(self):
        for text in ("{broken", json.dumps({"session_id": SID, "issue": 7, "worktree": WORK, "result": "fail"}),
                     json.dumps({"session_id": "other", "issue": 7, "worktree": WORK, "result": "pass"}),
                     json.dumps({"session_id": SID, "issue": 8, "worktree": WORK, "result": "pass"}),
                     json.dumps({"session_id": SID, "issue": True, "worktree": WORK, "result": "pass"})):
            self.write_text(f"small-dispatch-{SID}-7.json", text)
            self.assert_all((AGENT_CREATE,), "hook error")


LINEAR_CREATE = "orca worktree create --branch fix/example-task --linear-issue ENG-42 --agent claude --model sonnet --prompt hello"


class LinearCreateTest(SmallGateCase):
    def test_a_record_for_the_key_allows_it_by_key_or_by_url(self):
        self.small_record(issue="ENG-42")
        self.assert_all((LINEAR_CREATE, LINEAR_CREATE.replace("--linear-issue ENG-42", "--linear-issue=ENG-42"),
                         LINEAR_CREATE.replace("ENG-42", "https://linear.app/example-team/issue/ENG-42"),
                         LINEAR_CREATE.replace("ENG-42", "https://linear.app/example-team/issue/ENG-42/a-title-slug")))

    def test_no_record_or_a_record_for_another_key_or_session_is_denied(self):
        self.assert_all((LINEAR_CREATE,), NO_RECORD)
        self.small_record(issue="ENG-43")
        self.small_record(issue="ENG-42", sid="other")
        self.small_record(issue=42)
        self.assert_all((LINEAR_CREATE,), NO_RECORD)

    def test_a_url_whose_key_has_no_record_or_that_is_not_a_linear_issue_url_is_denied(self):
        self.small_record(issue="ENG-42")
        self.assert_all((LINEAR_CREATE.replace("ENG-42", "https://linear.app/example-team/issue/ENG-43"),), NO_RECORD)
        for value in ("https://example.com/team/issue/ENG-42", "http://linear.app/team/issue/ENG-42",
                      "https://linear.app/team/issue/ENG-42/../../x?y", "https://linear.app/team/project/ENG-42", "eng-42", "ENG-042", "ENG-"):
            self.assert_form_denied((LINEAR_CREATE.replace("ENG-42", value),), CREATE_FORM_TEXT)

    def test_a_repeated_or_mixed_issue_option_is_denied(self):
        self.small_record(issue="ENG-42")
        self.small_record()
        self.assert_form_denied((LINEAR_CREATE + " --linear-issue ENG-42", LINEAR_CREATE + " --issue 7", AGENT_CREATE + " --linear-issue ENG-42"),
                                CREATE_FORM_TEXT)

    def test_a_key_record_that_is_not_valid_is_a_hook_error(self):
        for text in (json.dumps({"session_id": SID, "issue": 42, "worktree": WORK, "result": "pass"}),
                     json.dumps({"session_id": SID, "issue": "ENG-43", "worktree": WORK, "result": "pass"}),
                     json.dumps({"session_id": SID, "issue": "ENG-42", "worktree": WORK, "result": "fail"})):
            self.write_text(f"small-dispatch-{SID}-ENG-42.json", text)
            self.assert_all((LINEAR_CREATE,), "hook error")

    def test_a_launch_is_allowed_by_the_path_of_a_key_record(self):
        self.small_record(issue="ENG-42")
        self.assert_all((LAUNCH,))


class AgentLaunchTest(SmallGateCase):
    def test_a_record_for_the_path_allows_it(self):
        self.small_record()
        self.small_record(issue=9, worktree="/work/other-task")
        self.assert_all((LAUNCH, LAUNCH.replace("--worktree path", "--worktree=path"), "orca agent launch --worktree path:/work/other-task --agent claude",
                         f"cd {self.repo} && {LAUNCH} --focus --json"))

    def test_a_record_for_another_path_no_record_or_a_record_of_another_session_is_denied(self):
        self.assert_all((LAUNCH,), NO_RECORD)
        self.small_record(worktree="/work/other-task")
        self.small_record(issue=9, sid="other")
        self.assert_all((LAUNCH, LAUNCH + "/", LAUNCH.replace("example-task", "example-tas")), NO_RECORD)

    def test_a_selector_that_is_not_an_absolute_path_is_denied(self):
        self.small_record()
        for selector in ("name:example-task", "branch:fix/example-task", "issue:7", "active", "current", "path:work/example-task",
                         "id:r::/work/example-task", "/work/example-task"):
            self.assert_form_denied((f"orca agent launch --agent claude --worktree {selector}",), LAUNCH_FORM_TEXT)
        self.assert_all(("orca agent launch --agent claude --worktree path:/work/../work/example-task",), NO_RECORD)  # a readable path: no record holds it
        self.assert_form_denied(("orca agent launch --agent claude --prompt hello",
                                 f"{LAUNCH} --worktree path:/work/other-task", f"{LAUNCH} --environment srv", f"{LAUNCH} --repo x",
                                 f"{LAUNCH} --environment local", f"{LAUNCH} --environment=local"), LAUNCH_FORM_TEXT)

    def test_a_shell_expansion_a_redirect_a_substitution_or_a_prefix_is_denied_for_its_form(self):
        self.small_record()
        self.assert_form_denied((LAUNCH.replace("hello", "$HOME"), LAUNCH.replace("hello", "`id`"), f"X=1 {LAUNCH}", f"env {LAUNCH}",
                                 LAUNCH.replace(WORK, "$W"), f"{LAUNCH} 2>&1 | tail -8", f"{LAUNCH} > out.txt", f"{LAUNCH} 2>&1",
                                 LAUNCH.replace("hello", '"$(cat prompt.md)"') + " 2>&1 | tail -8", LAUNCH.replace("hello", '"$(cat prompt.md)"'),
                                 LAUNCH.replace("--prompt hello", '--prompt "plain text"') + " 2>&1 | tail -8"), LAUNCH_FORM_TEXT)

    def test_a_launch_whose_command_cannot_be_parsed_names_the_form(self):
        self.small_record()
        self.assert_form_denied((LAUNCH + ' "unbalanced',), LAUNCH_FORM_TEXT)

    def test_a_plain_launch_with_a_record_is_allowed_and_one_without_a_record_names_the_record(self):
        self.assert_all((LAUNCH,), NO_RECORD)
        self.small_record()
        self.assert_all((LAUNCH,))

    def test_a_passing_pre_dispatch_record_allows_it(self):
        self.pre_dispatch()
        self.assert_all((LAUNCH, "orca agent launch --agent claude"))

    def test_help_and_other_agent_commands_are_not_gated(self):
        self.assert_all(("orca agent launch --help", "orca agent launch -h", "orca agent list", "orca agent --help", "git commit -m subagent"))

    def test_a_wrapped_launch_is_denied(self):
        self.small_record()
        self.assert_all((f"bash -c '{LAUNCH}'", f"eval \"{LAUNCH}\""), UNCHECKED % "orca agent launch")

    def test_the_hook_input_that_is_not_json_is_denied_for_a_launch(self):
        result = self.audit("hook", "pre-tool-use", stdin=f"{{not json {LAUNCH}")
        self.assertIn("hook input unreadable", self.denial(result))


class SmallRecordTest(AuditCase):
    URL = "https://github.com/example-org/example-repo"
    ISSUE = {"number": 7, "state": "open", "labels": [{"name": "bug"}, {"name": "ready-for-agent"}]}
    BRIEF = {"body": "> *This was generated by AI during triage.*\n\n## Agent Brief\n\nDo it."}

    def setUp(self):
        super().setUp()
        self.git("remote", "set-url", "origin", self.URL)
        self.answers = {"repos/example-org/example-repo/issues/7": self.ISSUE,
                        "repos/example-org/example-repo/issues/7/comments?per_page=100": [{"body": "hi"}, self.BRIEF]}
        folder = os.path.join(self.root, "stub-gh")
        os.makedirs(folder)
        self.answers_path = os.path.join(folder, "answers.json")
        with open(os.path.join(folder, "gh"), "w") as handle:
            handle.write(f"#!{sys.executable}\nimport json, os, sys\nhere = os.path.dirname(os.path.abspath(__file__))\n"
                         "open(os.path.join(here, 'argv.jsonl'), 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
                         "answer = json.load(open(os.path.join(here, 'answers.json'))).get(sys.argv[2])\n"
                         "sys.exit(1) if answer is None else print(answer if isinstance(answer, str) else json.dumps(answer))\n")
        os.chmod(os.path.join(folder, "gh"), stat.S_IRWXU)
        self.env["PATH"] = folder + os.pathsep + os.environ["PATH"]
        self.write_answers()

    def write_answers(self):
        with open(self.answers_path, "w") as handle:
            json.dump(self.answers, handle)

    def small(self, *flags, sid=SID):
        flags = flags or ("--issue", "7", "--worktree", self.repo)
        return self.audit("record", "--small-dispatch", *flags, env={"CLAUDE_CODE_SESSION_ID": sid})

    def assert_refused(self, result, phrase):
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn(phrase, result.stderr.decode())
        self.assertEqual(self.record_files(), [])

    def test_an_open_ready_issue_with_a_brief_writes_the_record_that_the_gate_reads(self):
        result = self.small()
        self.assertEqual(result.returncode, 0, result.stderr)
        with open(os.path.join(self.runtime, f"small-dispatch-{SID}-7.json")) as handle:
            record = json.load(handle)
        self.assertEqual((record["session_id"], record["issue"], record["worktree"], record["result"]), (SID, 7, self.repo, "pass"))
        self.assert_allowed_launch(f"orca agent launch --agent claude --worktree path:{self.repo}")

    def assert_allowed_launch(self, command):
        self.assertEqual(self.audit("hook", "pre-tool-use", stdin=json.dumps({"session_id": SID, "tool_name": "Bash", "tool_input": {"command": command}, "cwd": self.repo})).stdout, b"")

    def test_gh_runs_reads_only(self):
        self.assertEqual(self.small().returncode, 0)
        with open(os.path.join(os.path.dirname(self.answers_path), "argv.jsonl")) as handle:
            calls = [json.loads(line) for line in handle]
        self.assertEqual([call[0] for call in calls], ["api", "api"])
        self.assertTrue(all(len(call) == 2 for call in calls), calls)

    def test_an_issue_that_is_not_ready_is_refused(self):
        key = "repos/example-org/example-repo/issues/7"
        for issue, phrase in (({**self.ISSUE, "state": "closed"}, "not an open issue"), ({**self.ISSUE, "pull_request": {}}, "not an open issue"),
                              ({**self.ISSUE, "labels": [{"name": "bug"}]}, "no label ready-for-agent"), ({**self.ISSUE, "labels": None}, "not the expected"),
                              ({**self.ISSUE, "number": 8}, "not the expected"), ([], "not the expected"), ("not json", "not JSON")):
            self.answers[key] = issue
            self.write_answers()
            with self.subTest(phrase=phrase, issue=issue):
                self.assert_refused(self.small(), phrase)

    def test_comments_without_a_triage_brief_are_refused(self):
        key = "repos/example-org/example-repo/issues/7/comments?per_page=100"
        for comments in ([], [{"body": "## Agent Brief"}], [{"body": "> *This was generated by AI during triage.*\nno heading"}], [{"body": None}, 5], {}):
            self.answers[key] = comments
            self.write_answers()
            with self.subTest(comments=comments):
                self.assert_refused(self.small(), "no triage brief comment")

    def test_a_gh_failure_a_missing_session_and_a_non_github_origin_are_refused(self):
        del self.answers["repos/example-org/example-repo/issues/7"]
        self.write_answers()
        self.assert_refused(self.small(), "gh exited with status 1")
        self.assert_refused(self.small(sid="not a valid id!"), "no session id")
        self.git("remote", "set-url", "origin", self.origin)
        self.assert_refused(self.small(), "no GitHub origin URL")

    def test_bad_arguments_are_refused(self):
        for flags in (("--issue", "7"), ("--issue", "7", "--worktree", "work"), ("--issue", "7", "--worktree", self.repo + "/"), ("--issue", "07", "--worktree", self.repo),
                      ("--issue", "7", "--worktree", self.repo, "--issue", "8"), ("--issue", "7", "--worktree", "/a/../b"), ("--issue", "7", "--worktree", "/a/$X"),
                      ("--issue", "x", "--worktree", self.repo), ("--worktree", self.repo, "--issue")):
            with self.subTest(flags=flags):
                self.assertEqual(self.small(*flags).returncode, 2)
        self.assertEqual(self.record_files(), [])


class LinearRecordTest(AuditCase):
    KEY = "ENG-42"
    TICKET = {"ok": True, "result": {
        "issue": {"identifier": "ENG-42", "state": {"name": "Todo", "type": "unstarted"}, "labels": [{"name": "bug"}, {"name": "ready-for-agent"}]},
        "comments": [{"body": "hi"}, {"body": "> *This was generated by AI during triage.*\n\n## Agent Brief\n\nDo it."}]}}

    def setUp(self):
        super().setUp()
        folder = os.path.join(self.root, "stub-orca")
        os.makedirs(folder)
        self.answers_path = os.path.join(folder, "answers.json")
        with open(os.path.join(folder, "orca"), "w") as handle:
            handle.write(f"#!{sys.executable}\nimport json, os, sys\nhere = os.path.dirname(os.path.abspath(__file__))\n"
                         "open(os.path.join(here, 'argv.jsonl'), 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
                         "answer = json.load(open(os.path.join(here, 'answers.json'))).get(sys.argv[3])\n"
                         "sys.exit(1) if answer is None else print(answer if isinstance(answer, str) else json.dumps(answer))\n")
        os.chmod(os.path.join(folder, "orca"), stat.S_IRWXU)
        self.env["PATH"] = folder + os.pathsep + os.environ["PATH"]
        self.answer(self.TICKET)

    def answer(self, value):
        with open(self.answers_path, "w") as handle:
            json.dump({self.KEY: value}, handle)

    def ticket(self, **changes):
        result = {**self.TICKET["result"], **changes}
        return {**self.TICKET, "result": result}

    def small(self, *flags, sid=SID):
        flags = flags or ("--issue", self.KEY, "--worktree", self.repo)
        return self.audit("record", "--small-dispatch", *flags, env={"CLAUDE_CODE_SESSION_ID": sid})

    def assert_refused(self, result, phrase):
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn(phrase, result.stderr.decode())
        self.assertEqual(self.record_files(), [])

    def test_an_open_ready_ticket_with_a_brief_writes_the_record_that_the_gate_reads(self):
        result = self.small()
        self.assertEqual(result.returncode, 0, result.stderr)
        with open(os.path.join(self.runtime, f"small-dispatch-{SID}-{self.KEY}.json")) as handle:
            record = json.load(handle)
        self.assertEqual((record["session_id"], record["issue"], record["worktree"], record["result"]), (SID, self.KEY, self.repo, "pass"))
        command = f"orca worktree create --branch fix/example-task --linear-issue {self.KEY} --agent claude"
        stdin = json.dumps({"session_id": SID, "tool_name": "Bash", "tool_input": {"command": command}, "cwd": self.repo})
        self.assertEqual(self.audit("hook", "pre-tool-use", stdin=stdin).stdout, b"")

    def test_it_needs_no_github_origin_and_runs_one_orca_read(self):
        self.git("remote", "set-url", "origin", self.origin)
        self.assertEqual(self.small().returncode, 0)
        with open(os.path.join(os.path.dirname(self.answers_path), "argv.jsonl")) as handle:
            calls = [json.loads(line) for line in handle]
        self.assertEqual(calls, [["linear", "issue", self.KEY, "--comments", "--json"]])

    def test_a_ticket_that_is_not_open_is_refused(self):
        for state in ("completed", "canceled"):
            self.answer(self.ticket(issue={**self.TICKET["result"]["issue"], "state": {"type": state}}))
            with self.subTest(state=state):
                self.assert_refused(self.small(), "not an open ticket")
        for state in (None, {}, {"type": 5}, "started"):
            self.answer(self.ticket(issue={**self.TICKET["result"]["issue"], "state": state}))
            with self.subTest(state=state):
                self.assert_refused(self.small(), "not an open ticket")

    def test_a_ticket_without_the_label_is_refused(self):
        for labels in ([], [{"name": "bug"}], [5, None]):
            self.answer(self.ticket(issue={**self.TICKET["result"]["issue"], "labels": labels}))
            with self.subTest(labels=labels):
                self.assert_refused(self.small(), "no label ready-for-agent")

    def test_comments_without_a_triage_brief_are_refused(self):
        for comments in ([], [{"body": "## Agent Brief"}], [{"body": "> *This was generated by AI during triage.*\nno heading"}], [{"body": None}, 5], {}, None):
            self.answer(self.ticket(comments=comments))
            with self.subTest(comments=comments):
                self.assert_refused(self.small(), "no triage brief comment")

    def test_output_that_is_not_the_expected_ticket_is_refused(self):
        issue = self.TICKET["result"]["issue"]
        for value in ("not json", [], {"ok": False, "error": {"code": "linear_not_connected"}}, {"ok": True}, {"ok": True, "result": []},
                      {"ok": True, "result": {"issue": []}}, self.ticket(issue={**issue, "identifier": "ENG-43"}), self.ticket(issue={**issue, "labels": None}),
                      self.ticket(issue={k: v for k, v in issue.items() if k != "identifier"})):
            self.answer(value)
            with self.subTest(value=value):
                result = self.small()
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertEqual(self.record_files(), [])

    def test_an_orca_failure_and_a_missing_session_are_refused(self):
        with open(self.answers_path, "w") as handle:
            json.dump({}, handle)
        self.assert_refused(self.small(), "orca exited with status 1")
        self.answer(self.TICKET)
        self.assert_refused(self.small(sid="not a valid id!"), "no session id")

    def test_a_github_number_still_reads_with_gh_not_orca(self):
        result = self.small("--issue", "7", "--worktree", self.repo)
        self.assertEqual(result.returncode, 2)
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(self.answers_path), "argv.jsonl")))

    def test_a_value_that_is_neither_a_number_nor_a_key_is_refused_naming_both_forms(self):
        for value in ("eng-42", "ENG-042", "ENG-", "ENG42", "ENG-42 ", "ENG-1/../x", "https://linear.app/t/issue/ENG-42", "07", "x"):
            with self.subTest(value=value):
                result = self.small("--issue", value, "--worktree", self.repo)
                self.assertEqual(result.returncode, 2)
                self.assertIn("a GitHub issue number", result.stderr.decode())
                self.assertIn("a Linear key", result.stderr.decode())
        self.assertEqual(self.record_files(), [])


class PinnedTextTest(RuleTextCase):
    def test_the_create_options_of_the_gate_and_of_the_branch_hook_are_the_same(self):
        spec = importlib.util.spec_from_file_location("branch_hook", os.path.join(REPO, "hooks", "worktree-branch", "check_branch_name.py"))
        hook = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hook)
        self.assertEqual(audit.ORCA_CREATE_VALUE_OPTIONS, hook.CREATE_VALUE_OPTIONS)

    def test_section_seven_names_the_small_task_dispatch_path(self):
        text = section(read(ROOT_CLAUDE_MD), 7)
        self.assert_in(text, "**Small-task dispatch**:", "`orca worktree create --branch <type>/<description> --issue <n> --no-parent`",
                       "`orca agent launch --agent claude --model sonnet --worktree path:<absolute path> --prompt <text>`",
                       "audit record --small-dispatch --issue <n> --worktree <absolute path>`",
                       "with the record step between the two commands", "a comment that starts with the triage header and holds \"## Agent Brief\"",
                       "runs the section 6 review loop and its own audit (section 6 step 5), opens the PR",
                       "The coordinator checks the PR and gives the owner the merge command")
        self.assertNotRegex(text[text.index("**Small-task dispatch**"):].split("\n\n")[0], r"(?m)^\d+\. ")

    def test_the_one_command_form_names_the_main_checkout_as_the_record_path(self):
        self.assert_in(section(read(ROOT_CLAUDE_MD), 7),
                       "The new worktree does not exist yet, so give the main checkout of the repository as `--worktree` in the record step: "
                       "it reads only the origin URL (a GitHub issue only), and the create gate checks only `--issue` or `--linear-issue`.")

    def test_section_eleven_points_to_the_small_task_dispatch_path(self):
        self.assert_in(section(read(ROOT_CLAUDE_MD), 11), "the small-task dispatch path of section 7")
