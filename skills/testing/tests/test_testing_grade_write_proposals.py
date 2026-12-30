import unittest

from test_testing_grade_write import BUG_SECTION, WriteGraderCase, file_section
from test_testing_grade_write_large import FALLBACK, MISSING, NONE_COUNTS, NOT_RUN_COUNTS, PASS_COUNTS, large_report, section

PROPOSED = "## Proposed large tests\n\n| Kind | Reason | Command |\n|---|---|---|\n"
SCHEMATHESIS = "schemathesis run openapi.yaml --url http://127.0.0.1:8000 --workers 2"
OASDIFF = "oasdiff breaking --fail-on ERR origin/main:openapi.yaml openapi.yaml"
TWO_PASS = "2 files, 2 pass, 0 fail, 0 not run, 0 bugs"
FAIL_COUNTS = "1 files, 0 pass, 1 fail, 0 not run, 0 bugs"


def proposed(*rows):
    rows = rows or (("e2e-service", "the query changes", "/testing write e2e-service src/users.ts"),)
    return PROPOSED + "".join(f"| {' | '.join(row)} |\n" for row in rows) + "\n"


def group_run(name="fuzz", command=SCHEMATHESIS, result="pass"):
    return f"## Group run: {name}\n\nCommand: {command}\nRun result: {result}\n\n"


def plain(sections, counts=PASS_COUNTS, scope="src/a.js", notes=None):
    notes = "No group: typescript. Tests are placed at the named, pattern or derived path.\n" if notes is None else notes
    return large_report(sections, counts=counts, scope=scope, notes=notes)


class ProposedSectionTest(WriteGraderCase):
    def test_the_section_comes_last_with_its_header(self):
        self.assert_pass(plain(file_section() + proposed()))
        self.assert_pass(plain(file_section(result="fail (adds two numbers)") + BUG_SECTION + proposed(),
                               counts="1 files, 0 pass, 1 fail, 0 not run, 1 bugs"))
        self.assert_fail("sections", plain(proposed() + file_section()))
        self.assert_fail("sections", plain(file_section(result="fail (adds two numbers)") + proposed() + BUG_SECTION,
                                           counts="1 files, 0 pass, 1 fail, 0 not run, 1 bugs"))
        self.assert_fail("sections", plain(file_section() + proposed() + proposed()))
        self.assert_fail("sections", plain(file_section() + proposed() + "Run it next week.\n"))
        self.assert_fail("proposals", plain(file_section() + proposed().replace("| Reason |", "| Why |")))
        self.assert_fail("proposals", plain(file_section() + PROPOSED))

    def test_interface_files_alone_give_a_report_of_proposals(self):
        rows = proposed(("contract", "the document changes", "/testing write contract openapi.yaml"))
        report = large_report(rows, counts=NONE_COUNTS, scope="openapi.yaml")
        self.assert_pass(report)
        self.assert_pass(large_report(rows, counts=NONE_COUNTS, scope="openapi.yaml", notes=FALLBACK))
        self.assert_fail("forms", large_report(rows, counts=NONE_COUNTS, scope="none",
                                               notes="No product file in scope. Name the files to test.\n"))

    def test_each_form_of_the_command_cell(self):
        for command in ("/testing write load src/a.js src/b.js",
                        "/testing write load src/testing/a.js tests/testing.js",
                        "/testing setup, then /testing write load src/testing-utils/a.js",
                        "/testing setup, then /testing write load src/a.js",
                        "none (tool locust is not covered)"):
            with self.subTest(command):
                self.assert_pass(plain(file_section() + proposed(("load", "a speed goal", command))))
        for command in ("/testing write load", "/testing write e2e-service src/a.js", "/testing setup",
                        "/testing setup, then /testing write contract src/a.js", "`/testing write load src/a.js`",
                        "none (tool is not covered)", "none", "npx vitest run",
                        "/testing write load src/a.js, then /testing setup",
                        "/testing write load src/a.js /testing setup"):
            with self.subTest(command):
                self.assert_fail("proposals", plain(file_section() + proposed(("load", "a speed goal", command))))

    def test_one_row_for_each_added_kind_with_a_reason(self):
        load = ("load", "a speed goal", "/testing write load src/a.js")
        contract = ("contract", "the response changes", "/testing write contract src/a.js")
        self.assert_pass(plain(file_section() + proposed(load, contract)))
        self.assert_fail("proposals", plain(file_section() + proposed(load, load)))
        self.assert_fail("proposals", plain(file_section() + proposed(("unit", "r", "/testing write unit src/a.js"))))
        self.assert_fail("proposals", plain(file_section() + proposed(("load", "", "/testing write load src/a.js"))))
        self.assert_fail("proposals", plain(file_section() + proposed(("load", "a speed goal"))))
        for cells in (("load", "the `speed` goal", "/testing write load src/a.js"),
                      ("load", "a speed goal", "none (tool `locust` is not covered)")):
            with self.subTest(cells):
                self.assert_fail("proposals", plain(file_section() + proposed(cells)))

    def test_a_command_cell_holds_no_comma_between_its_files(self):
        self.assert_pass(plain(file_section() + proposed(("load", "a speed goal", "/testing write load a.js b.js"))))
        row = ("load", "a speed goal", "/testing write load a.js, b.js")
        self.assert_fail("proposals", plain(file_section() + proposed(row)))

    def test_a_reason_that_names_the_kind_stops_its_proposal(self):
        note = "Not written: src/a.js (no tool for kind load).\n"
        load = ("load", "a speed goal", "/testing write load src/a.js")
        other = ("contract", "a new field", "/testing write contract src/a.js")
        for row, check in ((load, self.assert_fail), (other, None)):
            report = large_report(proposed(row), counts=NONE_COUNTS, scope="src/a.js",
                                  notes=note + MISSING.format("load"))
            if check:
                check("proposals", report)
            else:
                self.assert_pass(report)

    def test_a_table_before_the_proposals_has_no_exception_of_the_setup_rule(self):
        section_text = file_section().replace("| adds two numbers |", "| run /testing setup |")
        self.assertIn("/testing setup", section_text)
        self.assert_fail("notes", plain(section_text + proposed()))

    def test_the_kind_of_the_run_gets_no_proposal(self):
        self.assert_fail("proposals", large_report(section() + proposed()))
        load = ("load", "a speed goal", "/testing write load src/users.ts")
        self.assert_pass(large_report(section() + proposed(load)))

    def test_a_named_kind_with_no_file_gets_no_proposal(self):
        for reason in ("no group for kind load", "no tool for kind load"):
            with self.subTest(reason):
                notes = f"Not written: src/a.js ({reason}).\n" + MISSING.format("load")
                load = ("load", "a speed goal", "/testing setup, then /testing write load src/a.js")
                self.assert_fail("proposals", large_report(proposed(load), counts=NONE_COUNTS, scope="src/a.js",
                                                           notes=notes))

    def test_an_interface_file_of_another_named_kind_is_in_the_title(self):
        note = "Not written: openapi.yaml (no test point).\n"
        self.assert_pass(large_report("", counts=NONE_COUNTS, scope="openapi.yaml", notes=note))
        notes = "No group: typescript. Tests are placed at the named, pattern or derived path.\n" + note
        self.assert_pass(plain(file_section(), scope="src/a.js, openapi.yaml", notes=notes))
        self.assert_fail("notes", plain(file_section(), scope="src/a.js", notes=notes))

    def test_only_the_command_cells_are_a_second_exception_of_the_setup_rule(self):
        row = ("load", "a speed goal", "/testing setup, then /testing write load src/a.js")
        other = ("contract", "a new field", "/testing setup, then /testing write contract src/a.js")
        self.assert_pass(plain(file_section() + proposed(row, other)))
        fallback = FALLBACK + "No group: typescript. Tests are placed at the named, pattern or derived path.\n"
        self.assert_pass(plain(file_section() + proposed(row), notes=fallback))
        self.assert_fail("notes", plain(file_section() + proposed(("load", "run /testing setup", row[2]))))


class GroupRunTest(WriteGraderCase):
    def report(self, sections, counts=PASS_COUNTS, notes=""):
        return large_report(sections, counts=counts, scope="openapi.yaml", notes=notes)

    def test_a_pass_of_two_group_runs_counts_two_files(self):
        both = group_run() + group_run("breaking", OASDIFF)
        self.assert_pass(self.report(both, counts=TWO_PASS))
        self.assert_fail("counts", self.report(both))

    def test_a_failure_has_the_exit_code_form_and_no_row_later(self):
        failed = group_run(result="fail (exit code 1)")
        self.assert_pass(self.report(failed, counts=FAIL_COUNTS))
        for result in ("fail (openapi.yaml)", "fail (exit code)", "fail (GET /orders)", "fail (exit code 0)",
                       "fail (exit code -0)"):
            with self.subTest(result):
                self.assert_fail("run result", self.report(group_run(result=result), counts=FAIL_COUNTS))
        bug = ("## Found bugs\n\n| File | Test | Where | Expected | Source |\n|---|---|---|---|---|\n"
               "| fuzz | GET /orders | openapi.yaml:5 | 200 | openapi.yaml |\n")
        self.assert_fail("found bugs", self.report(failed + bug, counts="1 files, 0 pass, 1 fail, 0 not run, 1 bugs"))
        kept = ("## Kept failing\n\n| File | Test | Reason |\n|---|---|---|\n"
                "| fuzz | (file) | the answer is wrong |\n")
        self.assert_fail("kept failing", self.report(failed + kept, counts=FAIL_COUNTS))

    def test_the_not_run_reasons_of_a_group_run(self):
        for reason in ("no operation tested", "start failed: port taken", "service not ready after 60 s",
                       "no start command for group fuzz", "the command cannot start"):
            with self.subTest(reason):
                self.assert_pass(self.report(group_run(result=f"not run ({reason})"), counts=NOT_RUN_COUNTS))
        for reason in ("start failed", "no CPU limit available", "no operation tested: 0 selected"):
            with self.subTest(reason):
                self.assert_fail("run result",
                                 self.report(group_run(result=f"not run ({reason})"), counts=NOT_RUN_COUNTS))
        self.assert_fail("run result", large_report(section("contract", result="not run (no operation tested)"),
                                                    counts=NOT_RUN_COUNTS))

    def test_only_a_schemathesis_group_run_has_the_target_reasons(self):
        for reason in ("remote target", "target unknown"):
            with self.subTest(reason):
                result = f"not run ({reason})"
                self.assert_pass(self.report(group_run(result=result), counts=NOT_RUN_COUNTS))
                oasdiff = group_run("breaking", OASDIFF, result=result)
                self.assert_fail("run result", self.report(oasdiff, counts=NOT_RUN_COUNTS))

    def test_each_command_form_of_a_tool_is_read_as_that_tool(self):
        for command in ("st run openapi.yaml", "uvx schemathesis run openapi.yaml",
                        "docker run schemathesis/schemathesis run openapi.yaml", "npm run fuzz"):
            with self.subTest(command):
                run = group_run(command=command, result="not run (remote target)")
                self.assert_pass(self.report(run, counts=NOT_RUN_COUNTS))
        image = "docker run tufin/oasdiff breaking a.yaml openapi.yaml"
        for reason in ("remote target", "no operation tested"):
            with self.subTest(reason):
                run = group_run("breaking", image, result=f"not run ({reason})")
                self.assert_fail("run result", self.report(run, counts=NOT_RUN_COUNTS))

    def test_an_oasdiff_behind_a_time_limit_is_read_as_oasdiff(self):
        run = group_run("breaking", "timeout 60 oasdiff breaking a.yaml openapi.yaml",
                        result="not run (remote target)")
        self.assert_fail("run result", self.report(run, counts=NOT_RUN_COUNTS))

    def test_an_oasdiff_group_run_has_no_service_reason(self):
        for reason in ("no start command for group breaking", "start failed: port taken",
                       "service not ready after 60 s"):
            with self.subTest(reason):
                run = group_run("breaking", OASDIFF, result=f"not run ({reason})")
                self.assert_fail("run result", self.report(run, counts=NOT_RUN_COUNTS))
        run = group_run("breaking", OASDIFF, result="not run (the command cannot start)")
        self.assert_pass(self.report(run, counts=NOT_RUN_COUNTS))

    def test_the_start_command_reason_names_the_group_of_its_section(self):
        run = group_run(result="not run (no start command for group breaking)")
        self.assert_fail("run result", self.report(run, counts=NOT_RUN_COUNTS))

    def test_only_a_schemathesis_run_tests_no_operation(self):
        oasdiff = group_run("breaking", OASDIFF, result="not run (no operation tested)")
        self.assert_fail("run result", self.report(oasdiff, counts=NOT_RUN_COUNTS))

    def test_the_tool_of_the_command_decides_not_a_word_in_its_path(self):
        command = "schemathesis run specs/oasdiff/openapi.yaml --url http://127.0.0.1:8000"
        run = group_run(command=command, result="not run (no operation tested)")
        self.assert_pass(self.report(run, counts=NOT_RUN_COUNTS))

    def test_a_group_run_holds_two_lines_and_no_table(self):
        self.assert_fail("command", self.report(group_run().replace(f"Command: {SCHEMATHESIS}\n", "")))
        self.assert_fail("command", self.report(group_run(command=f"`{SCHEMATHESIS}`")))
        self.assert_fail("command", self.report(group_run(command="none")))
        self.assert_fail("run result", self.report(group_run().replace("Run result: pass\n", "")))
        self.assert_fail("sections", self.report(group_run() + "| Test |\n"))
        self.assert_fail("sections", self.report(group_run() + group_run(), counts=TWO_PASS))

    def test_a_group_run_needs_a_name_and_a_valid_result_line(self):
        self.assert_fail("sections", self.report(group_run(name="")))
        self.assert_fail("run result", self.report(group_run(result="passed"), counts=NOT_RUN_COUNTS))
        none = group_run(command="none", result="not run (the command cannot start)")
        self.assert_pass(self.report(none, counts=NOT_RUN_COUNTS))
        self.assert_fail("command", self.report(group_run(command="none", result="fail (exit code 1)"),
                                                counts=FAIL_COUNTS))

    def test_the_missing_line_of_a_group_run_names_contract(self):
        note = "Not written: openapi.yaml (no group for kind contract).\n"
        run = group_run(result="not run (the command cannot start)")
        self.assert_pass(self.report(run, counts=NOT_RUN_COUNTS, notes=note + MISSING.format("contract")))
        self.assert_fail("notes", self.report(run, counts=NOT_RUN_COUNTS, notes=note + MISSING.format("load")))

    def test_it_comes_after_the_file_sections_and_before_found_bugs(self):
        failed = section("contract", path="tests/contract/a.contract.ts", result="fail (adds a user)", size="medium")
        bug = ("## Found bugs\n\n| File | Test | Where | Expected | Source |\n|---|---|---|---|---|\n"
               "| tests/contract/a.contract.ts | adds a user | tests/contract/a.contract.ts:5 | 3 | README |\n\n")
        counts = "2 files, 1 pass, 1 fail, 0 not run, 1 bugs"
        self.assert_pass(self.report(failed + group_run() + bug, counts=counts))
        self.assert_fail("sections", self.report(group_run() + failed + bug, counts=counts))
        self.assert_fail("sections", self.report(failed + bug + group_run(), counts=counts))

    def test_a_group_run_is_a_contract_run(self):
        self.assert_fail("tables", self.report(section() + group_run(), counts=TWO_PASS))
        self.assert_fail("tables", self.report(file_section() + group_run(), counts=TWO_PASS,
                                               notes="No group: typescript. Tests are placed at the named, "
                                                     "pattern or derived path.\n"))
        contract = ("contract", "the document changes", "/testing write contract openapi.yaml")
        self.assert_fail("proposals", self.report(group_run() + proposed(contract)))


if __name__ == "__main__":
    unittest.main()
