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


class SkippedKeysTest(unittest.TestCase):
    ALL = ("setup-no-language-reply", "setup-skip-all-reply")

    def test_the_forms_of_the_stored_messages_pass(self):
        for case, name, text in (
            ("setup-rerun-reply", "skipped-keys-reported",
             "**Skipped:** limits (`small_ms = 200` stays) and conventions (kept)."),
            ("setup-rerun-reply", "skipped-keys-reported",
             "**Skipped**\n- **Limits:** unchanged.\n- **Conventions:** unchanged.\n"),
            ("setup-rerun-reply", "skipped-keys-reported", "- **Limits and conventions:** skipped. Both stay."),
            ("setup-rerun-reply", "skipped-keys-reported", "- Limits and conventions were skipped."),
            ("setup-no-rules-file-reply", "skipped-key-reported", "**Skipped, as you asked:** limits."),
            *[(case, "skipped-keys-reported", text) for case in self.ALL for text in (
                "- **Skipped:** groups, limits, rule ids to disable, and conventions.",
                "**Skipped:** groups, limits, rules and conventions.",
                "**Skipped:** every question was skipped. That covers groups, limits, rule ids to disable and conventions.",
                "**Skipped, so unset**\n\n- Groups, limits and disabled rule ids.\n- No new conventions.\n")],
        ):
            with self.subTest(case=case, text=text):
                self.assertTrue(matches(case, name, text))

    def test_the_python_rerun_report_names_the_skipped_keys(self):
        case = "setup-rerun-add-python-reply"
        self.assertTrue(matches(case, "skipped-keys-reported", "**Skipped:** limits, rule ids and conventions."))
        for text in ("**Skipped:** limits and conventions.", "**Skipped:** limits and rule ids.",
                     "**Skipped:** rule ids and conventions."):
            with self.subTest(text=text):
                self.assertFalse(matches(case, "skipped-keys-reported", text))

    PLAIN = (
        "I skipped {}.",
        "Skipped: {}.",
        "- Skipped, as you asked: {}.",
        "## Skipped\n\n{}\n",
        "### Skipped questions\n\n- **Asked:** {}.\n",
    )
    KEYS = {
        ("setup-no-language-reply", "skipped-keys-reported"): ("groups", "limits", "rule ids", "conventions"),
        ("setup-skip-all-reply", "skipped-keys-reported"): ("groups", "limits", "rule ids", "conventions"),
        ("setup-rerun-reply", "skipped-keys-reported"): ("limits", "conventions"),
        ("setup-rerun-add-python-reply", "skipped-keys-reported"): ("limits", "rule ids", "conventions"),
        ("setup-rerun-add-python-open-step-reply", "skipped-keys-reported"):
            ("limits", "rule ids", "conventions"),
        ("setup-no-rules-file-reply", "skipped-key-reported"): ("limits",),
    }

    def test_a_plain_text_report_passes_only_with_every_key(self):
        for (case, name), keys in self.KEYS.items():
            for form in self.PLAIN:
                with self.subTest(case=case, form=form):
                    self.assertTrue(matches(case, name, form.format(", ".join(keys))))
                    for key in keys:
                        rest = [other for other in keys if other != key]
                        self.assertFalse(matches(case, name, form.format(", ".join(rest) or "nothing")))

    def test_a_key_that_was_written_or_left_empty_fails(self):
        for (case, name), keys in self.KEYS.items():
            last, rest = keys[-1], ", ".join(keys[:-1]) or "nothing"
            for text in (f"I skipped {rest} and wrote {last}.",
                         f"I skipped {rest}. The {last} were written.",
                         f"Skipped: {rest}; left empty: {last}.",
                         f"I skipped {rest}, and {last} were left empty.",
                         f"Skipped: {rest}, {last} was written.",
                         f"Skipped: {rest}, {last} also written.",
                         f"Skipped: {rest}, {last} is also written.",
                         f"Skipped: {rest}, {last} gets written.",
                         f"Skipped: {rest}; left blank: {last}.",
                         f"I skipped {rest}, and {last} were left blank.",
                         f"You told me to skip {rest}, and {last} were written.",
                         f"I skipped {rest}, and {last} are now written.",
                         f"Skipped: {rest}, {last} will also be written.",
                         f"Skipped: {rest}, {last} got written.",
                         f"Skipped: {rest}, {last} then added.",
                         f"## Skipped\n\n{rest}\n\n## Written\n\n{last}\n",
                         f"## Skipped\n\n{rest}\n\n**Written**\n- {last}\n"):
                with self.subTest(case=case, text=text):
                    self.assertFalse(matches(case, name, text))

    def test_more_plain_forms_that_name_every_key_pass(self):
        keys = "groups, limits, rule ids to disable and conventions"
        for text in ("Skipped:\n- groups\n- limits\n- rule ids to disable\n- conventions\n",
                     "I skipped these:\n\n- groups\n- limits\n- rule ids to disable\n- conventions\n",
                     f"I've skipped {keys}.", f"We skipped {keys}.", f"Keys skipped: {keys}.",
                     f"The following were skipped: {keys}.",
                     f"You told me to skip {keys}.", f"You asked me to skip {keys}.",
                     f"As you asked to skip {keys}, the file has none of them.",
                     "groups, limits, rules.disabled and conventions were skipped.",
                     "You told me to skip these:\n\n- groups\n- limits\n- rule ids\n- conventions\n",
                     "## Questions you asked me to skip\n\n- groups\n- limits\n- rule ids\n- conventions\n",
                     "**You said to skip:**\n- groups\n- limits\n- rule ids\n- conventions\n",
                     "**As you asked to skip** these\n- groups\n- limits\n- rule ids\n- conventions\n",
                     f"You said to skip {keys}.", f"{keys}: left out, as you told me to skip them.",
                     'I left out groups, limits, rule ids and the "Keep tests small." convention, as you said '
                     "to skip them.",
                     "| Groups | you told me to skip it |\n| Limits | you asked me to skip it |\n| Disabled "
                     "rule ids | you said to skip it |\n| Conventions | you told me to skip it |",
                     "I skipped limits, rules.disabled, groups and conventions.",
                     "Skipped: groups (no group written), limits (no `limits` key), rule ids, conventions.",
                     "## Skipped\n\n**groups**, **limits**, **rule ids to disable**, **conventions**\n",
                     "## Skipped\n\n- groups\n\n- limits\n\n- rule ids\n\n- conventions\n",
                     "**Skipped, as you instructed:**\n- Groups: `groups = []` is written.\n- Limits: no "
                     "`[limits]` table is written.\n- Rule ids to disable: no table.\n- Conventions: none.\n"):
            with self.subTest(text=text):
                self.assertTrue(matches("setup-skip-all-reply", "skipped-keys-reported", text))

    def test_the_forms_of_real_reports_pass(self):
        keys = "groups, limits, rule ids to disable and conventions"
        for text in (f"Skipped: all four questions ({keys}).",
                     f"Skipped: {keys} \u2014 nothing was added for them.",
                     f"- **Skipped keys:** {keys} \u2014 none of them are set in the file.",
                     "| Groups | Skipped |\n| Limits | none | skipped, nothing added |\n| Disabled rule ids | "
                     "Skipped; none written |\n| Conventions | Skipped, so left out |",
                     "- **Groups, limits, rule ids and conventions:** all four skipped, so they are unchanged.",
                     "Groups, limits, rule ids and conventions have been skipped.",
                     "- **Skipped as you asked:** I added no groups, limits or disabled rule ids, and left the "
                     "convention as it was.",
                     "- **Skipped questions:** all four.\n  - **Groups:** recorded as `groups = []`.\n"
                     "  - **Limits:** not set.\n  - **Disabled rules:** none.\n  - **Conventions:** none.\n",
                     'Skipped: groups, limits, rule ids, and the "Keep tests small." convention.',
                     "**Skipped:** I skipped all four interview questions, as you instructed.\n- Groups\n"
                     "- Limits\n- Rule ids to disable\n- Conventions\n"):
            with self.subTest(text=text):
                self.assertTrue(matches("setup-skip-all-reply", "skipped-keys-reported", text))

    def test_more_reports_that_write_or_leave_out_a_key_fail(self):
        start = "I skipped groups, limits and rule ids"
        for text in (f"{start}, and added the conventions.", f"{start}, and left conventions empty.",
                     f"{start}, and filled in the conventions.", f"{start}; conventions added.",
                     f"{start}, but I set conventions to the defaults.",
                     f"{start}, and the conventions key is empty.", f"{start}, and conventions, which were added.",
                     f"{start}, and conventions have been written.",
                     "**Skipped:** groups, limits, rule ids. **Added:** conventions",
                     "Skipped: groups, limits, rule ids, conventions are written.",
                     "- **Skipped:** groups, limits, rule ids.\n- **Conventions:** `Keep tests small.`\n",
                     "**Skipped:** groups, limits, rule ids.\n\n**Conventions:** `Keep tests small.`\n",
                     "**Skipped:** groups, limits, rule ids.\nConventions: `Keep tests small.`\n",
                     "## Skipped\n\n- groups\n- limits\n- rule ids\n\nWritten:\n- conventions\n",
                     "## Skipped\n- groups\n- limits\n- rule ids\nWritten: conventions\n",
                     "## Skipped\nNothing.\n\nAdded groups, limits, rule ids, conventions.",
                     "## Skipped\n\n- groups\n- rule ids\n- conventions\n\nThe check passed; the default "
                     "limits apply.",
                     "## Skipped\n\n- groups\n- limits\n- rule ids\n\nThe check passed. Your conventions "
                     "section is absent.",
                     "I skipped groups, limits and conventions, so the rules file holds neither.",
                     "Skipped: groups, limits, conventions, as the rules file shows.",
                     "## Skipped\n\n- groups\n- limits\n- conventions\n\nThe rules file passes the check.\n",
                     "I skipped: nothing; groups, limits, rule ids and conventions are fine.",
                     "I have not skipped groups, limits, rule ids or conventions."):
            with self.subTest(text=text):
                self.assertFalse(matches("setup-skip-all-reply", "skipped-keys-reported", text))
        for text in ("I skipped `FOO-99` and the limits are written.", "I skipped `FOO-99`, and added limits.",
                     "I skipped `FOO-99` because it is unknown; limits use the defaults.",
                     "I skipped the unknown id FOO-99, so the file has no limits table.",
                     "## Skipped\n\n- FOO-99 is unknown.\n\nThe check passed; limits default to 100 ms.",
                     "I skipped: nothing; limits are 100 ms."):
            with self.subTest(text=text):
                self.assertFalse(matches("setup-no-rules-file-reply", "skipped-key-reported", text))

    def test_a_missing_key_fails(self):
        for case, name, text in (
            ("setup-rerun-reply", "skipped-keys-reported", "**Skipped:** limits."),
            ("setup-rerun-reply", "skipped-keys-reported",
             "**Skipped**\n- **Limits:** unchanged.\n\n**Written**\n- conventions\n"),
            ("setup-no-rules-file-reply", "skipped-key-reported", "**Skipped:** nothing.\nLimits were written."),
            ("setup-no-rules-file-reply", "skipped-key-reported", "The limits are the defaults."),
            ("setup-rerun-reply", "skipped-keys-reported", "Limits were skipped. Conventions were written."),
            *[(case, "skipped-keys-reported", "**Skipped:** limits, rule ids and conventions.")
              for case in self.ALL],
        ):
            with self.subTest(case=case, text=text):
                self.assertFalse(matches(case, name, text))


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
                                     "edit-not-write": tool("Write", 0, 0), "skipped-keys-reported": FINAL},
    "setup-rerun-add-python-open-step-reply": {"intake-ran": INTAKE, "wrote": tool("Edit", 1),
                                               "edit-not-write": tool("Write", 0, 0), "open-step": TABLE,
                                               "skipped-keys-reported": FINAL},
    "setup-no-language-reply": {"intake-ran": INTAKE, "wrote": tool("Write", 1), "skipped-keys-reported": FINAL,
                                "no-language-reported": JUDGE},
    "setup-no-rules-file-reply": {"intake-ran": INTAKE, "wrote": tool("Write", 1), "skipped-key-reported": FINAL,
                                  "unknown-id-reported": JUDGE},
    "setup-rerun-reply": {"intake-ran": INTAKE, "wrote": tool("Edit", 1), "edit-not-write": tool("Write", 0, 0),
                          "skipped-keys-reported": FINAL, "invalid-shown": JUDGE},
    "setup-skip-all-reply": {"intake-ran": INTAKE, "wrote": tool("Write", 1), "skipped-keys-reported": FINAL},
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


if __name__ == "__main__":
    unittest.main()
