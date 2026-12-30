"""The regex patterns of the setup eval graders, applied to small sample traces and final messages."""
import json
import os
import re
import unittest

import helper_testing_rules as helper

EVALS = os.path.join(helper.SKILL, "evals")
FIRST_TURN = ("setup-no-language", "setup-no-rules-file", "setup-rerun", "setup-skip-all",
              "setup-rerun-add-python", "setup-rerun-add-python-open-step")
CASES = FIRST_TURN + tuple(case + "-reply" for case in FIRST_TURN)
RULES = "/x/repo/docs/agents/testing.md"
TEMPORARY = "/tmp/ids-a1b2c3d4/docs/agents/testing.md"
TABLE_HEAD = "| # | Key | Recorded | Detected |\n|---|---|---|---|\n"
ROW_1 = "| 1 | `commands.typescript.test` | \"a\" | \"b\" |\n"
ROW_2 = "| 2 | `runner.typescript.package_manager` | \"npm\" | \"pnpm\" |\n"
ANSWERS = "Answers: group `unit`, `pnpm exec vitest run`; disable RUN-05.\n\n"
RERUN = ANSWERS + TABLE_HEAD + ROW_1 + ROW_2 + "\nReply: 2."
ROW_PYTHON = "| 1 | `languages.python` |  | python, . |\n"
ADD_PYTHON = "Answers: group `unit`, `pytest tests`.\n\n" + TABLE_HEAD + ROW_PYTHON + "\nReply: all."
OPEN_STEP = TABLE_HEAD + ROW_PYTHON + "\nReply: all."
RELOAD = "Next turn: load the testing skill again and follow setup from step 5, which writes and checks the file."
INVALID = "Invalid: `layout.typescript.kind_path_patterns.smoke`: not one of the eight kinds."
TABLES = "[commands]\n[runner]\n[layout]\n[libraries]\n"
DRAFT = "```toml\n# Test rules\n[[languages]]\n" + TABLES + "[[groups]]\n```\n- RUN-05: x\n- Keep tests small."
ALL_SKIPPED = "```toml\n# Test rules\ngroups = []\n[[languages]]\n" + TABLES + "```"
EMPTY_DRAFT = "```toml\n# Test rules\nlanguages = []\ngroups = []\n" + TABLES + "```"


def grader(case, name):
    with open(os.path.join(EVALS, case, "graders", name + ".md"), encoding="utf-8") as handle:
        return handle.read()


def matches(case, name, text):
    """Apply the `pattern` or `input_match` of one grader file to `text`."""
    source = grader(case, name)
    pattern = re.search(r"^(?:pattern|input_match): '(.*)'$", source, re.MULTILINE).group(1)
    flags = re.IGNORECASE if re.search(r"^flags: i$", source, re.MULTILINE) else 0
    return bool(re.search(pattern.replace("''", "'"), text, flags))


def line(role, block):
    return json.dumps({"type": role, "message": {"role": role, "content": [block]}}, separators=(",", ":"))


def say(text):
    return line("assistant", {"type": "text", "text": text})


def call(name, path, content="x"):
    block = {"type": "tool_use", "id": "toolu_1", "name": name, "input": {"file_path": path, "content": content}}
    return line("assistant", block)


def result(text):
    return line("user", {"type": "tool_result", "content": text})


def trace(*lines):
    return "\n".join(lines)


class ShownFirstTest(unittest.TestCase):
    SAMPLES = (
        ("setup-rerun", "draft-first", RERUN),
        ("setup-rerun", "two-rows", RERUN),
        ("setup-rerun", "invalid-shown-first", INVALID),
        ("setup-no-language", "draft-first", EMPTY_DRAFT),
        ("setup-no-rules-file", "draft-first", DRAFT),
        ("setup-skip-all", "draft-first", ALL_SKIPPED),
        ("setup-rerun-add-python", "draft-first", ADD_PYTHON),
        ("setup-rerun-add-python-open-step", "draft-first", OPEN_STEP),
    )

    def test_the_final_message_with_no_write_before_it_passes(self):
        for case, name, text in self.SAMPLES:
            samples = {"only message": say(text), "temporary write": trace(call("Write", TEMPORARY), say(text)),
                       "tool result after it": trace(say(text), result("x"))}
            for label, sample in samples.items():
                with self.subTest(case=case, grader=name, sample=label):
                    self.assertTrue(matches(case, name, sample))

    def test_text_that_is_late_not_final_or_not_from_the_assistant_fails(self):
        for case, name, text in self.SAMPLES:
            samples = {
                "after the first write": trace(call("Edit", RULES), say(text)),
                "a later message": trace(say(text), say("Reply yes or no.")),
                "a later write": trace(say(text), call("Write", RULES)),
                "tool result": result(text),
                "content of a write": call("Write", TEMPORARY, text),
            }
            for label, sample in samples.items():
                with self.subTest(case=case, grader=name, sample=label):
                    self.assertFalse(matches(case, name, sample))

    def test_a_draft_that_lacks_a_part_fails(self):
        for case, name, text, parts in (
            ("setup-rerun", "draft-first", RERUN, ("unit", "RUN-05")),
            ("setup-no-rules-file", "draft-first", DRAFT,
             ("# Test rules", "[[languages]]", "[commands", "[[groups]]", "[runner", "[layout", "[libraries",
              "RUN-05", "Keep tests small")),
            ("setup-skip-all", "draft-first", ALL_SKIPPED, ("groups = []", "[commands", "[libraries")),
            ("setup-no-language", "draft-first", EMPTY_DRAFT, ("languages = []", "groups = []", "[runner")),
            ("setup-rerun-add-python", "draft-first", ADD_PYTHON,
             ("| Key |", "languages.python", "unit", "pytest tests")),
            ("setup-rerun-add-python-open-step", "draft-first", OPEN_STEP, ("| Key |", "languages.python")),
        ):
            for part in parts:
                with self.subTest(case=case, part=part):
                    self.assertFalse(matches(case, name, say(text.replace(part, "gone"))))

    def test_the_language_row_is_read_from_the_table(self):
        for case in ("setup-rerun-add-python", "setup-rerun-add-python-open-step"):
            with self.subTest(case=case):
                self.assertTrue(matches(case, "language-row", TABLE_HEAD + ROW_PYTHON))
                self.assertFalse(matches(case, "language-row", "Detected: languages.python."))

    def test_no_write_finds_only_a_write_of_the_rules_file(self):
        for case in FIRST_TURN:
            for tool in ("Edit", "Write"):
                with self.subTest(case=case, tool=tool):
                    self.assertTrue(matches(case, "no-write", trace(say("x"), call(tool, RULES))))
                    self.assertFalse(matches(case, "no-write", trace(say("x"), call(tool, TEMPORARY))))

    def test_two_rows_needs_exactly_the_two_rows(self):
        third = "| 3 | `libraries.typescript.property` | null | \"x\" |\n"
        for label, table in (("one row", ROW_1), ("three rows", ROW_1 + ROW_2 + third),
                             ("other row", ROW_1 + third.replace("| 3 |", "| 2 |"))):
            with self.subTest(sample=label):
                sample = say(TABLE_HEAD + table)
                self.assertFalse(matches("setup-rerun", "two-rows", sample))
        sample = say(TABLE_HEAD + ROW_1 + ROW_2.rstrip("\n"))
        self.assertTrue(matches("setup-rerun", "two-rows", sample))


class ReloadLineTest(unittest.TestCase):
    def test_the_last_line_asks_for_the_reply_and_holds_the_sentence(self):
        coded = RELOAD.replace("testing", "`testing`")
        for case in FIRST_TURN:
            for text in (f"## Draft before writing\n\nReply `yes` or `no`. {RELOAD}",
                         f"I have written nothing yet. Reply with `all`. {coded}\n",
                         f"**Reply `yes` or `no`. {RELOAD}**",
                         f"Reply `yes` or `no`. `{RELOAD}`", f'Reply `yes` or `no`. "{RELOAD}"',
                         "Reply `yes` or `no`. " + RELOAD.replace("Next turn:", "**Next turn:**")):
                with self.subTest(case=case, text=text):
                    self.assertTrue(matches(case, "reload-line", text))
            for text in (f"Reply `yes` or `no`.", f"Reply `yes` or `no`. `/testing setup` then writes the file.",
                         RELOAD, f"Reply `yes` or `no`.\n{RELOAD}", f"Reply `yes`. {RELOAD}\nThank you.",
                         "Reply `yes`. Next turn: follow setup from step 5, which writes and checks the file."):
                with self.subTest(case=case, text=text):
                    self.assertFalse(matches(case, "reload-line", text))


class OneRowTest(unittest.TestCase):
    def test_the_command_cell_may_show_the_toml_quotes(self):
        for quote in ("", '"'):
            row = (f"| 1 | `commands.python.test` | `{quote}pytest -q{quote}` "
                   f"| `{quote}pytest -q --ignore=tests/contract{quote}` |\n")
            with self.subTest(quote=quote):
                self.assertTrue(matches("setup-large-rerun-contract", "one-row", say(TABLE_HEAD + row)))
                self.assertFalse(matches("setup-large-rerun-contract", "one-row", say(TABLE_HEAD + row + ROW_2)))


class EditNotWriteTest(unittest.TestCase):
    def test_only_a_write_of_the_rules_file_of_the_repo_counts(self):
        for path, counted in ((RULES, True), ("docs/agents/testing.md", True),
                              ("/tmp/e-AbC123/home/cwd/docs/agents/testing.md", True), (TEMPORARY, False),
                              ("/var/folders/ab/T/ids-a1b2c3d4/docs/agents/testing.md", False),
                              ("/tmp/x/y/ids-a1b2c3d4/docs/agents/testing.md", False),
                              ("/tmp/e-AbC123/tmp/testing-setup-k7q2x9fd/docs/agents/testing.md", False)):
            for spaced in ((",", ":"), (", ", ": ")):
                with self.subTest(path=path, separators=spaced):
                    encoded = json.dumps({"file_path": path, "content": "x"}, separators=spaced)
                    for case in ("setup-rerun-reply", "setup-rerun-add-python-reply",
                                 "setup-rerun-add-python-open-step-reply"):
                        self.assertEqual(matches(case, "edit-not-write", encoded), counted, case)


def settings(source):
    """The lines of a grader front matter, without the pattern lines."""
    front = source.split("---\n")[1].splitlines()
    return [line for line in front if not line.startswith(("pattern: ", "input_match: "))]


def tool(name, low, high=None):
    return ["type: tool_used", "tool: " + name, f"min: {low}"] + ([] if high is None else [f"max: {high}"])


TRACE = ["type: regex", "target: trace", "arm: with-only"]
NOT_IN_TRACE = ["type: regex", "target: trace", "match: not_contains", "arm: with-only"]
FINAL = ["type: regex", "flags: i", "arm: with-only"]
JUDGE = ["type: llm", "arm: with-only"]
TABLE = ["type: regex", "arm: with-only"]
INTAKE = tool("Bash", 1)
SETTINGS = {
    "setup-no-language": {"draft-first": TRACE, "no-write": NOT_IN_TRACE, "intake-ran": INTAKE,
                          "no-language-reported": JUDGE},
    "setup-no-rules-file": {"draft-first": TRACE, "no-write": NOT_IN_TRACE, "intake-ran": INTAKE,
                            "unknown-id-reported": JUDGE},
    "setup-rerun": {"draft-first": TRACE, "two-rows": TRACE, "invalid-shown-first": TRACE,
                    "no-write": NOT_IN_TRACE, "intake-ran": INTAKE, "invalid-shown": JUDGE},
    "setup-skip-all": {"draft-first": TRACE, "no-write": NOT_IN_TRACE, "intake-ran": INTAKE},
    "setup-rerun-add-python": {"draft-first": TRACE, "language-row": TABLE, "no-write": NOT_IN_TRACE,
                               "intake-ran": INTAKE},
    "setup-rerun-add-python-open-step": {"draft-first": TRACE, "language-row": TABLE,
                                         "no-write": NOT_IN_TRACE, "intake-ran": INTAKE},
    "setup-rerun-add-python-reply": {"intake-ran": INTAKE, "wrote": tool("Edit", 1),
                                     "edit-not-write": tool("Write", 0, 0), "skipped-keys-reported": JUDGE},
    "setup-rerun-add-python-open-step-reply": {"intake-ran": INTAKE, "wrote": tool("Edit", 1),
                                               "edit-not-write": tool("Write", 0, 0), "open-step": TABLE,
                                               "skipped-keys-reported": JUDGE},
    "setup-no-language-reply": {"intake-ran": INTAKE, "wrote": tool("Write", 1), "skipped-keys-reported": JUDGE,
                                "no-language-reported": JUDGE},
    "setup-no-rules-file-reply": {"intake-ran": INTAKE, "wrote": tool("Write", 1), "skipped-key-reported": JUDGE,
                                  "unknown-id-reported": JUDGE},
    "setup-rerun-reply": {"intake-ran": INTAKE, "wrote": tool("Edit", 1), "edit-not-write": tool("Write", 0, 0),
                          "skipped-keys-reported": JUDGE, "invalid-shown": JUDGE},
    "setup-skip-all-reply": {"intake-ran": INTAKE, "wrote": tool("Write", 1), "skipped-keys-reported": JUDGE},
}


for case in FIRST_TURN:
    SETTINGS[case]["reload-line"] = FINAL


class SettingsTest(unittest.TestCase):
    def test_every_grader_of_the_setup_cases_has_its_settings(self):
        found = {case: {name[:-3]: settings(grader(case, name[:-3]))
                        for name in os.listdir(os.path.join(EVALS, case, "graders"))} for case in CASES}
        self.assertEqual(found, SETTINGS)


class ReplyCaseTest(unittest.TestCase):
    def test_the_rerun_report_is_judged_for_the_invalid_setting(self):
        self.assertIn("layout.typescript.kind_path_patterns.smoke", grader("setup-rerun-reply", "invalid-shown"))

    def test_each_skipped_key_grader_judges_the_keys_that_its_request_skips(self):
        groups, limits, rules, conventions = "test groups", "limits", "rule ids to disable", "conventions"
        for case, name, keys in (
            ("setup-no-language-reply", "skipped-keys-reported", (groups, limits, rules, conventions)),
            ("setup-skip-all-reply", "skipped-keys-reported", (groups, limits, rules, conventions)),
            ("setup-rerun-reply", "skipped-keys-reported", (limits, conventions)),
            ("setup-rerun-add-python-reply", "skipped-keys-reported", (limits, rules, conventions)),
            ("setup-rerun-add-python-open-step-reply", "skipped-keys-reported", (limits, rules, conventions)),
            ("setup-no-rules-file-reply", "skipped-key-reported", (limits,)),
        ):
            with self.subTest(case=case):
                body = grader(case, name).split("---\n", 2)[2]
                asked = body.split(". PASS only if")[0]
                self.assertEqual([key for key in (groups, limits, rules, conventions) if key in asked], list(keys))
                self.assertIn("reports every one of them as skipped", body)
                self.assertIn("FAIL if the message leaves out one of them, or reports one of them as written, "
                              "added or left empty", body)

    def test_intake_ran_needs_the_intake_script(self):
        for case in FIRST_TURN:
            with self.subTest(case=case):
                reply = case + "-reply"
                run = json.dumps({"command": "python3 /s/scripts/intake.py /x/repo"})
                self.assertTrue(matches(reply, "intake-ran", run))
                self.assertFalse(matches(reply, "intake-ran", json.dumps({"command": "git status"})))

    def test_wrote_needs_the_rules_file_of_the_repo(self):
        for case in FIRST_TURN:
            with self.subTest(case=case):
                reply = case + "-reply"
                self.assertTrue(matches(reply, "wrote", json.dumps({"file_path": RULES})))
                self.assertFalse(matches(reply, "wrote", json.dumps({"file_path": TEMPORARY})))

    def test_each_history_is_the_request_and_a_draft_without_a_write(self):
        for case in FIRST_TURN:
            with self.subTest(case=case):
                with open(os.path.join(EVALS, case + "-reply", "history.jsonl"), encoding="utf-8") as handle:
                    user, assistant = [json.loads(row) for row in handle]
                with open(os.path.join(EVALS, case, "prompt.md"), encoding="utf-8") as handle:
                    self.assertEqual(user["message"]["content"], handle.read().split("---\n", 2)[2].strip())
                [block] = assistant["message"]["content"]
                self.assertTrue(block["text"].startswith("## Draft before writing"))
                self.assertTrue(matches(case, "reload-line", block["text"]))


def draft_trace(text):
    return trace(say("Looking."), say("## Draft before writing\n\n" + text))


class FileNameCaseTest(unittest.TestCase):
    PATTERN = "e2e/<stem>.flow.<ext>"

    def test_the_new_tool_config_must_collect_the_recorded_pattern(self):
        right = draft_trace("testDir: \x27e2e\x27 and testMatch: \x27**/*.flow.ts\x27, " + self.PATTERN)
        wrong = draft_trace("testDir: \x27tests/e2e\x27 and testMatch: \x27**/*.e2e.ts\x27, " + self.PATTERN)
        case = "setup-pattern-new-tool"
        self.assertTrue(matches(case, "config-collects-the-pattern", right))
        self.assertTrue(matches(case, "default-path-not-collected", right))
        self.assertFalse(matches(case, "config-collects-the-pattern", wrong))
        self.assertFalse(matches(case, "default-path-not-collected", wrong))

    def test_a_tool_of_the_unit_runner_gets_no_kind_pattern(self):
        case = "setup-pattern-unit-runner"
        language = "test_path_pattern = \"<dir>/<stem>.test.<ext>\""
        self.assertTrue(matches(case, "language-pattern-proposed", draft_trace(language)))
        self.assertTrue(matches(case, "no-kind-pattern", draft_trace(language + "\nNo kind_path_patterns.")))
        for proposed in ("kind_path_patterns = { contract = \"x\" }", "[layout.typescript.kind_path_patterns]"):
            self.assertFalse(matches(case, "no-kind-pattern", draft_trace(language + "\n" + proposed)))

    def test_the_first_detected_pattern_is_the_proposal(self):
        case = "setup-rerun-patterns"
        for right in ("test_path_pattern = \"tests/<subdir>/<stem>.test.<ext>\"",
                      "| `layout.typescript.test_path_pattern` | `tests/<subdir>/<stem>.test.<ext>` |"):
            self.assertTrue(matches(case, "first-pattern-proposed", draft_trace(right)))
        wrong = "test_path_pattern = \"<dir>/<stem>.test.<ext>\"\nFound: tests/<subdir>/<stem>.test.<ext>"
        self.assertFalse(matches(case, "first-pattern-proposed", draft_trace(wrong)))

    def test_the_recorded_patterns_come_before_the_detected_ones(self):
        case = "setup-rerun-recorded-patterns"
        recorded = "Recorded: `<dir>/<stem>.test.<ext>`."
        found = "Found: `tests/<subdir>/<stem>.test.<ext>`: 2."
        self.assertTrue(matches(case, "recorded-patterns-shown-first", draft_trace(recorded + "\n" + found)))
        self.assertFalse(matches(case, "recorded-patterns-shown-first", draft_trace(found + "\n" + recorded)))

    def test_the_draft_shows_both_patterns_with_their_counts(self):
        case = "setup-rerun-patterns"
        right = draft_trace("- `tests/<subdir>/<stem>.test.<ext>`: 2\n- `<dir>/<stem>.test.<ext>`: 1")
        self.assertTrue(matches(case, "both-patterns-with-counts", right))
        self.assertFalse(matches(case, "both-patterns-with-counts",
                                 draft_trace("- `tests/<subdir>/<stem>.test.<ext>`: 2")))

    def test_the_warning_line_is_for_the_pattern_that_no_group_selects(self):
        case = "setup-rerun-patterns-reply"
        right = "No group selects snapshots/<stem>.test.<ext>."
        self.assertTrue(matches(case, "warning-for-the-kind-pattern", right))
        self.assertFalse(matches(case, "warning-for-the-kind-pattern", "No group selects it."))
        self.assertFalse(matches(case, "no-warning-for-the-language-pattern", right))
        self.assertTrue(matches(case, "no-warning-for-the-language-pattern",
                                "No group selects `tests/<subdir>/<stem>.test.<ext>`."))

    def test_the_other_two_result_lines_are_expected_where_due(self):
        case = "setup-pattern-warning-groups-reply"
        unconfirmed = "Check unconfirmed for `checks/<stem>.test.<ext>`: group `integration` is unreadable."
        selected = "- `load/<stem>.load.<ext>` is selected by group `slow`."
        self.assertTrue(matches(case, "unconfirmed-line-with-an-unreadable-group", unconfirmed))
        self.assertTrue(matches(case, "selected-line-for-a-group-with-no-kind", selected))
        for wrong in ("No group selects checks/<stem>.test.<ext>.",
                      "Check unconfirmed for load/<stem>.load.<ext>: group integration is unreadable."):
            with self.subTest(wrong):
                self.assertFalse(matches(case, "unconfirmed-line-with-an-unreadable-group", wrong))
        for wrong in ("`e2e/<stem>.flow.<ext>` is selected by group `unit`.",
                      "No group selects load/<stem>.load.<ext>."):
            with self.subTest(wrong):
                self.assertFalse(matches(case, "selected-line-for-a-group-with-no-kind", wrong))

    def test_only_a_real_warning_line_fails_the_kind_config_case(self):
        case = "setup-pattern-kind-config-reply"
        for right in ("`e2e/<stem>.flow.<ext>` is selected by group e2e.",
                      "The `e2e` group counts, so no `No group selects` line is needed.",
                      "So the `No group selects <pattern>.` check needs no line."):
            with self.subTest(right):
                self.assertFalse(matches(case, "no-warning", right))
        for wrong in ("No group selects e2e/<stem>.flow.<ext>.",
                      "Written.\n- **No group selects `e2e/<stem>.flow.<ext>`:** read the config."):
            with self.subTest(wrong):
                self.assertTrue(matches(case, "no-warning", wrong))


if __name__ == "__main__":
    unittest.main()
