import json
import unittest

from test_testing_grade_write import NEEDS_TOMLLIB, WriteGraderCase, file_section, report

KINDS = ("e2e-browser", "e2e-service", "contract", "load")
PASS_COUNTS = "1 files, 1 pass, 0 fail, 0 not run, 0 bugs"
NOT_RUN_COUNTS = "1 files, 0 pass, 0 fail, 1 not run, 0 bugs"
NONE_COUNTS = "0 files, 0 pass, 0 fail, 0 not run, 0 bugs"
MISSING = "Missing for large tests: {}. Run /testing setup.\n"
STOP = "Stop failed for group service: npm run stop (exit code 1).\n"
FALLBACK = "Detected for this run: groups. Run /testing setup to record them.\n"
INVALID = "Invalid settings, ignored: groups.a.kind (not one of the eight kinds).\n"


def row(kind, name="adds a user", group="service", size="large"):
    return (name, "POST /users", kind, size, group, "needs the database")


def section(kind="e2e-service", path="tests/service/users.e2e.ts", result="pass",
            command="node --test --test-concurrency=2 tests/service/users.e2e.ts", **cells):
    if kind == "load":
        cells.setdefault("name", path.rsplit("/", 1)[-1])
    return file_section(path=path, rows=[row(kind, **cells)], command=command, result=result)


def large_report(sections, counts=PASS_COUNTS, notes="", scope="src/users.ts"):
    return report(sections, scope=scope, counts=counts, notes=notes)


def load(path="tests/load/cart.js", **keys):
    keys.setdefault("command", f"taskset -c 0,1 k6 run --vus 2 --duration 10s {path}")
    keys.setdefault("group", "load")
    return section("load", path=path, **keys)


class AddedKindReportTest(WriteGraderCase):
    def test_each_added_kind_passes(self):
        for kind in KINDS:
            with self.subTest(kind):
                sections = load() if kind == "load" else section(kind)
                self.assert_pass(large_report(sections))

    def test_a_contract_test_can_be_medium_and_the_other_kinds_are_large(self):
        self.assert_pass(large_report(section("contract", size="medium")))
        self.assert_fail("tables", large_report(section("contract", size="small")))
        for kind in ("e2e-browser", "e2e-service"):
            with self.subTest(kind):
                self.assert_fail("tables", large_report(section(kind, size="medium")))

    def test_a_test_of_an_added_kind_has_a_group(self):
        notes = "No group: typescript. Tests are placed at the named, pattern or derived path.\n"
        self.assert_fail("tables", large_report(section(group="none"), notes=notes))

    def test_a_report_of_an_added_kind_holds_that_kind_only(self):
        counts = "2 files, 2 pass, 0 fail, 0 not run, 0 bugs"
        for other in (section("contract", path="tests/contract/a.contract.ts"),
                      file_section(path="tests/b.test.ts", group="unit")):
            with self.subTest(other):
                self.assert_fail("tables", large_report(section() + other, counts=counts))
        mixed = file_section(path="tests/b.test.ts", rows=[row("e2e-service"), row("unit", size="small")])
        self.assert_fail("tables", large_report(mixed))

    def test_a_k6_script_is_one_test_case_named_by_its_file(self):
        self.assert_fail("tables", large_report(load(name="the cart stays fast")))
        two = file_section(path="tests/load/cart.js", rows=[row("load", "cart.js"), row("load", "cart.js")],
                           command="k6 run tests/load/cart.js")
        self.assert_fail("tables", large_report(two))

    def test_a_k6_script_that_did_not_run_names_its_own_script_or_none(self):
        result = "not run (remote target)"
        for command in ("k6 run tests/load/cart.js", "k6 run", "none"):
            with self.subTest(command):
                self.assert_pass(large_report(load(command=command, result=result), counts=NOT_RUN_COUNTS))
        for command in ("k6 run tests/load/search.js", "k6 run tests/load/cart.js tests/load/search.js"):
            with self.subTest(command):
                self.assert_fail("command",
                                 large_report(load(command=command, result=result), counts=NOT_RUN_COUNTS))

    def test_the_command_of_a_present_kind_has_no_backticks(self):
        unit = file_section(command="`npm test`")
        self.assert_fail("command", report(unit))

    def test_the_command_of_an_added_kind_has_no_backticks(self):
        quoted = load(command="`k6 run tests/load/cart.js`", result="not run (remote target)")
        self.assert_fail("command", large_report(quoted, counts=NOT_RUN_COUNTS))

    def test_two_k6_scripts_have_one_command_line_each(self):
        counts = "2 files, 2 pass, 0 fail, 0 not run, 0 bugs"
        both = load() + load("tests/load/search.js")
        self.assert_pass(large_report(both, counts=counts, scope="src/cart.js, src/search.js"))
        swapped = load() + load("tests/load/search.js", command="k6 run tests/load/cart.js")
        self.assert_fail("command", large_report(swapped, counts=counts))
        joined = load(command="k6 run tests/load/cart.js tests/load/search.js")
        self.assert_fail("command", large_report(joined))

    def test_the_not_run_reasons_of_a_service(self):
        reasons = ("start failed: address already in use", "service not ready after 60 s",
                   "no start command for group service")
        for reason in reasons:
            with self.subTest(reason):
                self.assert_pass(large_report(section(result=f"not run ({reason})"), counts=NOT_RUN_COUNTS))
        for reason in ("start failed", "service not ready after 1 minute", "no start command", "remote target",
                       "no CPU limit available", "target unknown"):
            with self.subTest(reason):
                self.assert_fail("run result",
                                 large_report(section(result=f"not run ({reason})"), counts=NOT_RUN_COUNTS))

    def test_the_not_run_reasons_of_a_load_run(self):
        for reason in ("no CPU limit available", "remote target", "target unknown",
                       "no start command for group load"):
            with self.subTest(reason):
                self.assert_pass(large_report(load(result=f"not run ({reason})"), counts=NOT_RUN_COUNTS))
        self.assert_fail("run result",
                         large_report(load(result="not run (remote target: example.com)"), counts=NOT_RUN_COUNTS))

    def test_a_service_reason_on_a_test_of_a_present_kind_fails(self):
        unit = file_section(result="not run (start failed: port taken)")
        self.assert_fail("run result", report(unit, counts=NOT_RUN_COUNTS))

    def test_a_playwright_run_holds_the_list_reporter(self):
        command = "npx playwright test --workers=2 --reporter=list tests/e2e/users.e2e.ts"
        refused = "not run (start failed: port 3000 is already used)"
        for result, counts in (("pass", PASS_COUNTS), (refused, NOT_RUN_COUNTS)):
            with self.subTest(result):
                good = section("e2e-browser", path="tests/e2e/users.e2e.ts", command=command, result=result)
                self.assert_pass(large_report(good, counts=counts))
                bare = good.replace(" --reporter=list", "")
                self.assert_fail("command", large_report(bare, counts=counts))

    def test_a_refused_port_has_no_kept_failing_row(self):
        sections = section(result="not run (start failed: port taken)")
        kept = ("## Kept failing\n\n| File | Test | Reason |\n|---|---|---|\n"
                "| tests/service/users.e2e.ts | adds a user | the port is taken |\n")
        self.assert_fail("kept failing", large_report(sections + kept, counts=NOT_RUN_COUNTS))

    def test_each_not_written_reason_of_an_added_kind(self):
        reasons = (
            ("no tool for kind e2e-service", "e2e-service"),
            ("tool locust is not covered", None),
            ("no group for kind contract", "contract"),
            ("no group of kind load selects tests/load/users.js", "load"),
            ("the tool does not collect tests/e2e/users.e2e.ts", None),
            ("the default command would also run it", "e2e-service"),
            ("group my unit would also run it", "e2e-service"),
        )
        for reason, kind in reasons:
            with self.subTest(reason):
                notes = f"Not written: src/users.ts ({reason}).\n" + (MISSING.format(kind) if kind else "")
                self.assert_pass(large_report("", counts=NONE_COUNTS, notes=notes))
                other = notes.replace(MISSING.format(kind), "") if kind else notes + MISSING.format("load")
                self.assert_fail("notes", large_report("", counts=NONE_COUNTS, notes=other))

    def test_a_reason_with_a_wrong_form_fails(self):
        for reason in ("no tool for kind unit", "tool is not covered", "no group for load",
                       "it would also run it"):
            with self.subTest(reason):
                notes = f"Not written: src/users.ts ({reason}).\n"
                self.assert_fail("notes", large_report("", counts=NONE_COUNTS, notes=notes))

    def test_a_medium_contract_test_that_the_default_command_also_runs_is_not_written(self):
        notes = "Not written: src/users.ts (the default command would also run it).\n" + MISSING.format("contract")
        self.assert_pass(large_report("", counts=NONE_COUNTS, notes=notes))

    def test_the_missing_line_names_the_kind_of_the_reason_once(self):
        written = "Not written: src/users.ts (no group for kind load).\n"
        self.assert_fail("notes", large_report("", counts=NONE_COUNTS, notes=written + MISSING.format("contract")))
        self.assert_fail("notes", large_report("", counts=NONE_COUNTS, notes=written + MISSING.format("load") * 2))

    def test_the_missing_line_names_the_kind_of_the_file_sections(self):
        notes = "Not written: src/b.ts (the default command would also run it).\n"
        scope = "src/users.ts, src/b.ts"
        self.assert_pass(large_report(section(), notes=notes + MISSING.format("e2e-service"), scope=scope))
        self.assert_fail("notes", large_report(section(), notes=notes + MISSING.format("load"), scope=scope))

    def test_the_note_lines_are_in_their_order(self):
        written = "Not written: src/b.ts (no group for kind e2e-service).\n"
        ordered = [FALLBACK, INVALID, written, MISSING.format("e2e-service"), STOP]
        scope = "src/users.ts, src/b.ts"
        self.assert_pass(large_report(section(), notes="".join(ordered), scope=scope))
        for first in range(len(ordered) - 1):
            with self.subTest(first=first):
                swapped = list(ordered)
                swapped[first], swapped[first + 1] = swapped[first + 1], swapped[first]
                self.assert_fail("notes", large_report(section(), notes="".join(swapped), scope=scope))

    def test_stop_failed_is_once_for_each_group_and_needs_its_form(self):
        other = STOP.replace("group service", "group load")
        self.assert_pass(large_report(section(), notes=STOP + other))
        self.assert_fail("notes", large_report(section(), notes=STOP + STOP))
        self.assert_fail("notes", large_report(section(), notes="Stop failed for group service.\n"))
        self.assert_fail("sections", large_report(section() + STOP))

    def test_only_the_fallback_and_missing_lines_name_setup(self):
        written = "Not written: src/users.ts (no group for kind load).\n"
        both = FALLBACK + written + MISSING.format("load")
        self.assert_pass(large_report("", counts=NONE_COUNTS, notes=both))


RULES = "# Testing rules\n\n```toml\n{}\n```\n"


def group(name, command, kind="e2e-service", size="large", language="typescript", extra=""):
    kind_line = f'kind = "{kind}"\n' if kind else ""
    return (f'[[groups]]\nname = "{name}"\nlanguage = "{language}"\nsize = "{size}"\n'
            f"command = '{command}'\n{kind_line}{extra}\n")


@NEEDS_TOMLLIB
class AddedKindGroupTest(WriteGraderCase):
    PATH = "tests/service/users.e2e.ts"

    def check(self, groups, cell, passes, path=PATH, kind="e2e-service", size="large", content="expect(1)",
              layout="", product=(), test_size=None):
        repo, before = f"repo{self.counter}", f"before{self.counter}"
        rules = self.scratch_file(RULES.format(layout + "".join(groups)), f"{repo}/docs/agents/testing.md")
        folder = rules[: -len("/docs/agents/testing.md")]
        self.scratch_file(content, f"{repo}/{path}")
        keys = {"tests": [path], "grouped": {path: True}}
        if product:
            keys["product"] = list(product)
            for source in product:
                self.scratch_file("x", f"{repo}/{source}")
                self.scratch_file("x", f"{before}/{source}")
        if test_size:
            keys["test_size"] = {path: test_size}
        expect = self.scratch_file(json.dumps(keys))
        sections = section(kind, path=path, group=cell, size=size, command="x")
        extra = ["--repo", folder, "--expect", expect]
        if product:
            extra += ["--before", folder[: -len(repo)] + before]
        if passes:
            self.assert_pass(large_report(sections), extra)
        else:
            self.assert_fail("grouped", large_report(sections), extra)

    def test_a_group_with_no_root_runs_in_the_root_of_its_language(self):
        path = "backend/tests/service/test_a__service.py"
        groups = [group("service", "pytest tests/service", language="python")]
        self.scratch_file('[project]\nname = "x"\n', f"repo{self.counter + 1}/backend/pyproject.toml")
        self.check(groups, "service", True, path=path, content="assert True")

    def test_a_group_of_the_kind_selects_and_another_kind_does_not_count(self):
        groups = [group("unit", "node --test", kind="unit", size="small"),
                  group("service", "node --test tests/service")]
        self.check(groups, "service", True)
        self.check(groups, "unit", False)

    def test_the_group_is_read_from_its_root(self):
        groups = [group("web", "npx playwright test", kind="e2e-browser", language="rust", extra='root = "web"\n'),
                  group("browser", "npx playwright test tests/x", kind="e2e-browser", language="rust",
                        extra='root = "e2e"\n')]
        path = "e2e/tests/x.e2e.ts"
        self.check(groups, "browser", True, path=path, kind="e2e-browser")
        self.check(groups, "web", False, path=path, kind="e2e-browser")

    def test_two_readable_groups_give_the_smallest_size_then_the_first(self):
        groups = [group("large", "node --test tests/service", kind="contract"),
                  group("first", "node --test tests/service", kind="contract", size="medium"),
                  group("second", "node --test tests/service", kind="contract", size="medium")]
        self.check(groups, "first", True, kind="contract", size="medium")
        for other in ("large", "second"):
            with self.subTest(other):
                self.check(groups, other, False, kind="contract", size="medium")
        self.check(groups, "first", False, kind="contract", size="large")

    def test_with_no_readable_group_the_first_unreadable_one_runs(self):
        groups = [group("other", "node --test tests/other"), group("script", "npm run service"),
                  group("tagged", 'npx playwright test --grep "@db"')]
        self.check(groups, "script", True)
        for other in ("other", "tagged"):
            with self.subTest(other):
                self.check(groups, other, False)

    def test_a_readable_group_wins_over_an_unreadable_one(self):
        groups = [group("script", "npm run service"),
                  group("config", "npx vitest run --config vitest.service.config.ts"),
                  group("service", "node --test tests/service")]
        self.check(groups, "service", True)
        self.check(groups[:2], "script", True)
        self.check(groups[1:2], "config", True)

    def test_a_large_group_with_no_kind_counts_when_it_selects_the_file(self):
        path = "tests/e2e/users.e2e.ts"
        groups = [group("end to end", "npx playwright test", kind=None)]
        self.check(groups, "end to end", True, path=path, kind="e2e-browser")
        elsewhere = [group("end to end", "npx playwright test tests/other", kind=None)]
        self.check(elsewhere, "end to end", False, path=path, kind="e2e-browser")

    def test_a_tool_group_runs_no_test_file(self):
        groups = [group("fuzz", "schemathesis run openapi.yaml", kind="contract", size="medium")]
        self.check(groups, "fuzz", False, path="tests/contract/a.contract.ts", kind="contract", size="medium")

    def test_a_tool_group_is_known_by_the_program_that_it_starts(self):
        path = "tests/contract/a.contract.ts"
        for command in ("st run openapi.yaml", "docker run schemathesis/schemathesis run openapi.yaml",
                        "uvx schemathesis run openapi.yaml", "cd api && schemathesis run openapi.yaml",
                        "timeout 600 schemathesis run openapi.yaml", "timeout -k 5 10m st run openapi.yaml"):
            with self.subTest(command):
                groups = [group("fuzz", command, kind="contract", size="medium")]
                self.check(groups, "fuzz", False, path=path, kind="contract", size="medium")
        folder = [group("pact", "npx vitest run tests/schemathesis", kind="contract", size="medium")]
        self.check(folder, "pact", True, path="tests/schemathesis/a.contract.ts", kind="contract", size="medium")

    def test_a_k6_group_selects_the_load_pattern_or_the_default_path(self):
        groups = [group("load", "k6 run", kind="load")]
        self.check(groups, "load", True, path="tests/load/cart.js", kind="load", content="import http from 'k6/http';\ncheck(res)")
        self.check(groups, "load", False, path="perf/cart.js", kind="load")
        layout = '[layout.typescript]\nkind_path_patterns = { load = "perf/<stem>.js" }\n'
        self.check(groups, "load", True, path="perf/cart.js", kind="load", layout=layout)
        folder = [group("load", "k6 run perf/all.js", kind="load")]
        self.check(folder, "load", True, path="perf/cart.js", kind="load")

    def test_an_ignored_rust_test_needs_an_ignored_flag(self):
        path = "tests/users__service.rs"
        groups = [group("plain", "cargo test --test users__service", language="rust"),
                  group("service", "cargo test -- --ignored", language="rust")]
        content = '#[test]\n#[ignore = "needs a database"]\nfn t() { assert!(true); }\n'
        self.check(groups, "service", True, path=path, content=content)
        self.check(groups, "plain", False, path=path, content=content)


    def test_a_contract_group_smaller_than_the_test_does_not_count(self):
        groups = [group(size, "node --test tests/service", kind="contract", size=size)
                  for size in ("small", "medium", "large")]
        self.check(groups, "medium", True, kind="contract", size="medium")
        self.check(groups, "large", True, kind="contract", size="large", test_size="large")
        self.check(groups, "large", False, kind="contract", size="large")
        self.check(groups[:2], "medium", False, kind="contract", size="large", test_size="large")

    def test_a_cypress_worker_flag_takes_its_value(self):
        path = "tests/e2e/users.e2e.ts"
        self.check([group("e2e", "npx cypress run --workers 2 --spec tests/e2e/**", kind="e2e-browser")], "e2e",
                   True, path=path, kind="e2e-browser")
        self.check([group("other", "npx cypress run --workers=2 --spec tests/other/**", kind="e2e-browser")], "other",
                   False, path=path, kind="e2e-browser")

    def test_a_readable_js_command_that_selects_elsewhere_does_not_count(self):
        for command in ("npx jest --coverage tests/other", "npx jest --verbose tests/other", "npx jest -i tests/other",
                        "npx jest -u tests/other", "npx jest -t smoke tests/service",
                        "npx jest --selectProjects e2e tests/service", "npx vitest run --coverage tests/other",
                        "npx vitest run --no-color tests/other", "npx vitest run --retry=2 tests/other",
                        "npx vitest run -t smoke", "npx vitest run -u", "node --import tsx --test tests/other",
                        "node --test --test-timeout=5000 tests/other", "node --test --test-update-snapshots",
                        "node --test --test-name-pattern smoke tests/service"):
            with self.subTest(command):
                self.check([group("other", command)], "other", False)

    def test_an_unreadable_js_command_can_run(self):
        for command in ("npx jest --config e2e.config.js", "npx jest --bail tests/other", "npx jest /tests/other",
                        "npx jest ^tests", "npx jest --project x tests/other", "npx jest -t smoke --bail",
                        "npx vitest run --config x.ts", "npx vitest run -t smoke --shard=1/2",
                        "npx vitest related tests/other/a.ts", "npx vitest run tests/other.ts:12",
                        "npx --yes vitest run", "node --test --test-only tests/other", "node run-service-tests.js",
                        "npx jest -u --config x.js tests/other", "npx jest --updateSnapshot --config x.js",
                        "npx vitest watch --config x.ts tests/other", "npx vitest dev --config x.ts",
                        "npx vitest list --config x.ts", "npx vitest bench --config x.ts",
                        "npx vitest --config x.ts tests/other", "npx vitest --changed"):
            with self.subTest(command):
                self.check([group("run", command)], "run", True)

    def test_a_group_of_an_added_kind_does_not_count_for_a_present_kind(self):
        path = "src/users.test.ts"
        groups = [group("unit", "node --test", kind=None, size="small"), group("load", "k6 run", kind="load"),
                  group("browser", "npx playwright test", kind="e2e-browser")]
        self.check(groups, "unit", True, path=path, kind="unit", size="small")
        for cell in ("load", "browser"):
            with self.subTest(cell):
                self.check(groups, cell, False, path=path, kind="unit", size="small")

    def test_a_boolean_flag_does_not_take_the_next_word(self):
        path = "tests/e2e/users.e2e.ts"
        for command in ("npx playwright test -q tests/other", "npx playwright test --passWithNoTests tests/other",
                        "npx cypress run -q --spec tests/other/a.cy.ts",
                        "npx cypress run -s tests/other/a.cy.ts"):
            with self.subTest(command):
                self.check([group("other", command, kind="e2e-browser")], "other", False,
                           path=path, kind="e2e-browser")
        for command in ("npx playwright test -j 2 tests/e2e", "npx playwright test --workers=2 -x tests/e2e",
                        "npx cypress run -s tests/e2e/users.e2e.ts"):
            with self.subTest(command):
                self.check([group("e2e", command, kind="e2e-browser")], "e2e", True, path=path, kind="e2e-browser")

    def test_an_output_option_selects_no_file(self):
        path = "tests/e2e/users.e2e.ts"
        for command in ("npx playwright test --output out tests/other",
                        "npx cypress run --reporter-options out=x --spec tests/other/a.cy.ts",
                        "npx cypress run -o out=x --spec tests/other/a.cy.ts"):
            with self.subTest(command):
                self.check([group("other", command, kind="e2e-browser")], "other", False,
                           path=path, kind="e2e-browser")

    def test_a_cargo_group_with_an_unreadable_selector_can_run(self):
        path = "tests/users__service.rs"
        content = "#[test]\nfn t() { assert!(true); }\n"
        filtered = [group("filtered", "cargo nextest run -E test(users)", language="rust")]
        self.check(filtered, "filtered", True, path=path, content=content)
        ignored = [group("ignored", "cargo test -- --ignored", language="rust")]
        self.check(ignored, "ignored", False, path=path, content=content)

    def test_an_unreadable_group_of_another_language_does_not_count(self):
        groups = [group("pytest", "npm run service", language="python"), group("script", "npm run service")]
        self.check(groups, "script", True, product=("src/users.ts",))
        self.check(groups[:1], "pytest", False, product=("src/users.ts",))
        rust = [group("browser", "npm run e2e", kind="e2e-browser", language="rust")]
        self.check(rust, "browser", True, path="tests/e2e/users.e2e.ts", kind="e2e-browser",
                   product=("src/users.rs",))


    def test_a_group_command_that_does_not_parse_is_unreadable(self):
        groups = [group("script", 'npm run e2e -- "users')]
        self.check(groups, "script", True)

    def test_the_size_cell_is_the_size_of_the_group(self):
        groups = [group("service", "node --test tests/service", kind="contract")]
        self.check(groups, "service", True, kind="contract", size="large")
        self.check(groups, "service", False, kind="contract", size="medium")
        unreadable = [group("script", "npm run service", kind="contract")]
        self.check(unreadable, "script", False, kind="contract", size="medium")

    def test_a_readable_python_command_that_selects_elsewhere_does_not_count(self):
        path = "tests/service/test_a__service.py"
        for command in ("pytest -x tests/other", "pytest --maxfail=1 tests/other", "pytest -p no:x tests/other",
                        "pytest -k smoke tests/service", "pytest -m smoke tests/other",
                        "pytest tests/service/test_b.py::test_b", "python -m unittest -f tests/other.py",
                        "python -m unittest -k smoke"):
            with self.subTest(command):
                self.check([group("other", command, language="python")], "other", False, path=path,
                           content="assert True")

    def test_an_unreadable_python_command_can_run(self):
        path = "tests/service/test_a__service.py"
        for command in ('pytest -m "not slow"', "pytest -m \"a or b\" tests/service", "pytest -s tests/other",
                        "pytest --ignore=tests/other", "pytest -k \"a and b\"",
                        "python -m unittest discover -s tests -p x_*.py"):
            with self.subTest(command):
                self.check([group("run", command, language="python")], "run", True, path=path, content="assert True")


class AssertionTest(WriteGraderCase):
    def check(self, path, content, passes):
        repo = self.scratch_file(content, f"repo{self.counter}/{path}")[: -len(path) - 1]
        expect = self.scratch_file(json.dumps({"tests": [path]}))
        extra = ["--repo", repo, "--expect", expect]
        sections = file_section(path=path, group="unit")
        if passes:
            self.assert_pass(report(sections, notes=""), extra)
        else:
            self.assert_fail("tests", report(sections, notes=""), extra)

    def test_a_k6_check_or_threshold_is_an_assertion(self):
        head = "import http from 'k6/http';\n"
        self.check("tests/load/a.js", head + "export const options = { thresholds: { x: ['rate<1'] } };\n", True)
        self.check("tests/load/b.js", head + "check(res, { ok: (r) => r.status === 200 });\n", True)
        self.check("tests/load/c.js", head + "export default () => http.get('http://127.0.0.1');\n", False)
        self.check("tests/load/d.js", "check(res);\n", False)

    def test_a_playwright_expect_of_python_is_an_assertion(self):
        self.check("tests/e2e/test_a__e2e.py", "expect(page.locator('h1')).to_have_text('x')\n", True)


if __name__ == "__main__":
    unittest.main()
