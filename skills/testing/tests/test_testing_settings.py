"""The new optional keys of the rules file, `rules.invalid_settings` and `detected.roles`."""
import json
import os
import sys
import time
import unittest

import helper_testing_rules as helper
from helper_testing_rules import block, doc

sys.path.insert(0, os.path.join(helper.SKILL, "scripts"))
import intake  # noqa: E402

SERVICE = {"start": "npm run serve", "stop": "npm run halt", "ready_url": "http://127.0.0.1:3000/health"}
ALWAYS_LARGE = ("e2e-browser", "e2e-service", "load")
ADDED = ALWAYS_LARGE + ("contract",)
PRESENT = ("unit", "integration", "property", "snapshot")


def toml_value(value):
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{json.dumps(k)} = {toml_value(v)}" for k, v in value.items()) + " }"
    return json.dumps(value)


def group(name="g", language="typescript", size="large", command="npx playwright test", **keys):
    pairs = {"name": name, "language": language, "size": size, "command": command, **keys}
    return "[[groups]]\n" + "".join(f"{key} = {toml_value(value)}\n" for key, value in pairs.items())


@unittest.skipUnless(sys.version_info >= (3, 11), "the script needs tomllib (Python 3.11 or newer)")
class Base(unittest.TestCase):
    def setUp(self):
        self.repo = helper.Repo()
        self.addCleanup(self.repo.close)

    def run_block(self, *files, **kwargs):
        self.repo.write(doc(block(**kwargs)))
        rules, detected, code = helper.run_json(self.repo.root, *files)
        self.assertEqual(code, 0)
        self.assertIsNone(rules["error"])
        return rules, detected

    def run_group(self, text):
        rules, _ = self.run_block(replace={"groups": text})
        return rules["settings"]["groups"][0], rules["invalid_settings"]

    def paths(self, entries):
        for entry in entries:
            self.assertEqual(sorted(entry), ["message", "path"])
            self.assertTrue(entry["message"])
            self.assertNotIn("\n", entry["message"] + entry["path"])
        return [entry["path"] for entry in entries]


class ValidSettingsTest(Base):
    def test_each_group_key_with_a_valid_value_is_in_settings(self):
        for kind in ADDED:
            for check in ({"ready_url": "http://127.0.0.1:1/"}, {"ready_port": 3000}, {"ready_command": "true"}):
                with self.subTest(kind=kind, check=list(check)):
                    keys = {"kind": kind, "root": "e2e", "start": "s", "stop": "t", "ready_timeout_s": 5, **check}
                    held, invalid = self.run_group(group(**keys))
                    self.assertEqual(invalid, [])
                    self.assertEqual({key: held.get(key) for key in keys}, keys)

    def test_a_present_kind_in_any_size_is_valid(self):
        for kind in PRESENT:
            with self.subTest(kind):
                held, invalid = self.run_group(group(size="small", kind=kind))
                self.assertEqual((held["kind"], invalid), (kind, []))

    def test_a_contract_group_may_have_any_size(self):
        for size in ("small", "medium", "large"):
            with self.subTest(size):
                self.assertEqual(self.run_group(group(size=size, kind="contract"))[1], [])

    def test_each_pattern_placeholder_is_in_settings(self):
        patterns = (
            "tests/<stem>.test.<ext>", "<dir>/__tests__/<stem>.<ext>", "tests/<subdir>/<stem>.spec.ts",
            "<package>/test/<stem>.<ext>", "<dir>/<stem>.test.<ext>",
        )
        for pattern in patterns:
            with self.subTest(pattern):
                layout = (f'[layout.typescript]\ntest_path_pattern = "{pattern}"\n'
                          f'kind_path_patterns = {{ load = "tests/load/<stem>.<ext>", unit = "{pattern}" }}\n')
                rules, _ = self.run_block(replace={"layout.typescript": layout})
                self.assertEqual(rules["invalid_settings"], [])
                held = rules["settings"]["layout"]["typescript"]
                self.assertEqual(held["test_path_pattern"], pattern)
                self.assertEqual(held["kind_path_patterns"], {"load": "tests/load/<stem>.<ext>", "unit": pattern})

    def test_rust_patterns_with_a_tests_folder_or_another_extension_are_valid(self):
        layout = ('[layout.rust]\ntest_path_pattern = "<package>/tests/<stem>.<ext>"\n'
                  'kind_path_patterns = { e2e-browser = "tests/<stem>.e2e.<ext>", load = "tests/load/<stem>.<ext>", '
                  'contract = "<package>/tests/<stem>__c.rs" }\n')
        rules, _ = self.run_block(replace={"layout.rust": layout})
        self.assertEqual(rules["invalid_settings"], [])

    def test_a_file_with_no_new_key_keeps_its_rules_object(self):
        rules, _ = self.run_block()
        self.assertEqual(rules, {
            "found": True,
            "settings": {
                "languages": [{"name": "rust", "root": "."}, {"name": "typescript", "root": "web"}],
                "commands": {"rust": {"test": "cargo nextest run"}, "typescript": {"test": "npx vitest run"}},
                "groups": [
                    {"name": "unit", "language": "rust", "size": "small", "command": "cargo nextest run --lib"},
                    {"name": "web", "language": "typescript", "size": "small", "command": "npx vitest run"},
                ],
                "runner": {"rust": {"name": "nextest"}, "typescript": {"name": "vitest"}},
                "layout": {"rust": {"test_paths": ["tests"]}, "typescript": {"test_paths": ["web/test"]}},
                "libraries": {"rust": {"property": "proptest"}, "typescript": {"fakes": "vitest"}},
                "limits": {"small_ms": 100},
                "rules": {"disabled": []},
            },
            "missing_sections": [],
            "disabled_without_reason": [],
            "unknown_ids": [],
            "invalid_settings": [],
            "error": None,
        })


class InvalidGroupTest(Base):
    def assert_dropped(self, keys, path, dropped, size="large"):
        held, invalid = self.run_group(group(size=size, **keys))
        self.assertEqual(self.paths(invalid), [path])
        self.assertEqual(sorted(set(keys) - set(held)), sorted(dropped))
        self.assertEqual(held["command"], "npx playwright test")

    def test_a_kind_that_is_not_one_of_the_eight(self):
        for kind in ("e2e", "", 3, ["load"]):
            with self.subTest(kind=kind):
                self.assert_dropped({"kind": kind}, "groups.g.kind", ["kind"])

    def test_a_wrong_size_for_an_always_large_kind_drops_kind_root_and_service_keys_at_once(self):
        keys = {"kind": "load", "root": "../x", "ready_timeout_s": 5, **SERVICE}
        for kind in ALWAYS_LARGE:
            for size in ("small", "medium"):
                with self.subTest(kind=kind, size=size):
                    self.assert_dropped({**keys, "kind": kind}, "groups.g.kind", list(keys), size=size)

    def test_an_invalid_kind_drops_root_and_service_keys_in_the_same_entry(self):
        keys = {"kind": "smoke", "root": "e2e", "start": "s"}
        self.assert_dropped(keys, "groups.g.kind", list(keys))

    def test_a_root_outside_the_repo(self):
        for root in ("..", "../x", "/srv", "a/../..", 3):
            with self.subTest(root=root):
                self.assert_dropped({"kind": "load", "root": root}, "groups.g.root", ["root"])

    def test_a_root_on_a_group_with_no_added_kind(self):
        self.assert_dropped({"root": "e2e"}, "groups.g.root", ["root"])
        self.assert_dropped({"kind": "unit", "root": "e2e"}, "groups.g.root", ["root"])

    def test_broken_service_keys(self):
        cases = {
            "no start": {"stop": "t", "ready_port": 1},
            "no stop": {"start": "s", "ready_port": 1},
            "no check": {"start": "s", "stop": "t"},
            "only a check": {"ready_command": "true"},
            "two checks": {"start": "s", "stop": "t", "ready_port": 1, "ready_command": "true"},
            "start is no text": {"start": 1, "stop": "t", "ready_port": 1},
            "stop is empty": {"start": "s", "stop": " ", "ready_port": 1},
            "url is no text": {"start": "s", "stop": "t", "ready_url": 1},
            "port is no integer": {"start": "s", "stop": "t", "ready_port": "80"},
            "port is a boolean": {"start": "s", "stop": "t", "ready_port": True},
            "port is zero": {"start": "s", "stop": "t", "ready_port": 0},
            "port is too high": {"start": "s", "stop": "t", "ready_port": 65536},
        }
        for name, service in cases.items():
            with self.subTest(name):
                keys = {"kind": "e2e-service", "ready_timeout_s": 5, **service}
                self.assert_dropped(keys, "groups.g", list(service) + ["ready_timeout_s"])

    def test_service_keys_on_a_group_with_no_added_kind(self):
        for keys in (dict(SERVICE), {"kind": "integration", **SERVICE}, {"ready_timeout_s": 5}):
            with self.subTest(keys=list(keys)):
                self.assert_dropped(keys, "groups.g", [key for key in keys if key != "kind"])

    def test_a_timeout_of_the_wrong_type(self):
        for value in (0, -1, 1.5, "60", True):
            with self.subTest(value=value):
                keys = {"kind": "e2e-service", "ready_timeout_s": value, **SERVICE}
                self.assert_dropped(keys, "groups.g.ready_timeout_s", ["ready_timeout_s"])

    def test_each_broken_row_gives_its_own_entry(self):
        held, invalid = self.run_group(group(root="e2e", ready_timeout_s=0))
        self.assertEqual(self.paths(invalid), ["groups.g.root", "groups.g", "groups.g.ready_timeout_s"])
        self.assertEqual(sorted(held), ["command", "language", "name", "size"])

    def test_a_group_with_no_usable_name_is_named_by_its_position(self):
        text = group(name="a", kind="x") + "\n" + group(name="b\nc", kind="x") + "\n[[groups]]\nkind = 1\n"
        rules, _ = self.run_block(replace={"groups": text})
        self.assertEqual(self.paths(rules["invalid_settings"]), ["groups.a.kind", "groups.2.kind", "groups.3.kind"])


class InvalidPatternTest(Base):
    def assert_pattern_dropped(self, language, pattern):
        layout = f"[layout.{language}]\ntest_path_pattern = {toml_value(pattern)}\n"
        rules, _ = self.run_block(replace={f"layout.{language}": layout})
        self.assertEqual(self.paths(rules["invalid_settings"]), [f"layout.{language}.test_path_pattern"])
        self.assertEqual(rules["settings"]["layout"][language], {})
        return rules["invalid_settings"][0]["message"]

    def test_patterns_that_break_a_rule(self):
        cases = (
            3, "", "tests/name.test.ts", "tests/<stem>/<stem>.ts", "tests/<stem>/a.test.ts",
            "tests/<stem>.<stem>.ts", "tests/<name>/<stem>.ts", "tests/<stem>.test.<ex>", "/tests/<stem>.ts",
            "../tests/<stem>.ts", "<dir>/<stem>.<ext>", "<stem>.<ext>", "<dir>/<stem>.ts",
            "src/<subdir>/<stem>.<ext>", "<package>/src/<stem>.<ext>", "src/<stem>.<ext>", "./<dir>/<stem>.<ext>",
            "lib/<stem>.<ext>", "app/<stem>.ts", "src/api/<stem>.<ext>", "spec/<stem>.<ext>",
            "<dir><stem>.<ext>", "<subdir><stem>.<ext>", "<package><stem>.ts", "<stem>.<ext><dir>", "<stem><ext>",
        )
        for pattern in cases:
            with self.subTest(pattern=pattern):
                self.assert_pattern_dropped("typescript", pattern)

    def test_a_rust_pattern_needs_a_tests_folder_and_the_message_says_why(self):
        for pattern in ("<dir>/<stem>_test.rs", "<package>/tests/x/<stem>.<ext>", "<stem>_test.<ext>"):
            with self.subTest(pattern=pattern):
                self.assertIn("`mod` line", self.assert_pattern_dropped("rust", pattern))

    def test_each_bad_kind_pattern_is_dropped_alone(self):
        layout = ('[layout.typescript]\nkind_path_patterns = { load = "tests/load/<stem>.<ext>", smoke = "a/<stem>.ts", '
                  'contract = 1, unit = "<dir>/<stem>.<ext>" }\n')
        rules, _ = self.run_block(replace={"layout.typescript": layout})
        base = "layout.typescript.kind_path_patterns"
        self.assertEqual(self.paths(rules["invalid_settings"]), [f"{base}.smoke", f"{base}.contract", f"{base}.unit"])
        self.assertEqual(rules["settings"]["layout"]["typescript"]["kind_path_patterns"], {"load": "tests/load/<stem>.<ext>"})

    def test_kind_path_patterns_that_is_no_table(self):
        layout = '[layout.typescript]\nkind_path_patterns = "x"\n'
        rules, _ = self.run_block(replace={"layout.typescript": layout})
        self.assertEqual(self.paths(rules["invalid_settings"]), ["layout.typescript.kind_path_patterns"])
        self.assertEqual(rules["settings"]["layout"]["typescript"], {})


class RoleTest(Base):
    def roles(self, files, **kwargs):
        for path, content in files.items():
            if content is not None:
                self.repo.put(path, content)
        rules, detected = self.run_block(*files, **kwargs)
        return detected["roles"]

    def assert_roles(self, expected, **kwargs):
        files = {path: content for path, (content, _) in expected.items()}
        self.assertEqual(self.roles(files, **kwargs), {path: role for path, (_, role) in expected.items()})

    def test_support_names_in_any_folder(self):
        names = ("tests/conftest.py", "setup.py", "a/noxfile.py", "vitest.config.ts", "web/tests/jest.config.js")
        self.assert_roles({name: ("", "support") for name in names})

    def test_the_name_only_rule_and_the_special_names(self):
        names = (
            "src/a.test.ts", "src/a.spec.js", "test_a.py", "pkg/a_test.py", "a_test.go", "tests/helper.ts",
            "test/x.rs", "src/__tests__/b.js", "tests/load/a.js", "src/login.e2e.ts", "src/login.cy.js",
            "tests/data.json",
        )
        self.assert_roles({name: ("", "test") for name in names})

    def test_product_interface_and_other(self):
        self.assert_roles({
            "src/a.ts": ("export const a = 1\n", "product"),
            "src/a.tsx": ("", "product"),
            "src/b.mjs": ("", "product"),
            "src/lib.rs": ("", "product"),
            "app/main.py": ("", "product"),
            "src/missing.ts": (None, "product"),
            "api/openapi.yaml": ("openapi: 3.1.0\n", "interface"),
            "api/old.yml": ("# c\nswagger: '2.0'\n", "interface"),
            "api/openapi.json": ('{"openapi": "3.0.0"}', "interface"),
            "db/001.sql": ("select 1;", "interface"),
            "ci.yml": ("jobs:\n  openapi: true\n", "other"),
            "data.json": ('{"a": {"openapi": "3"}}', "other"),
            "broken.json": ("{", "other"),
            "README.md": ("openapi: x\n", "other"),
        })

    def test_an_openapi_document_that_a_group_command_names_stays_interface(self):
        text = group(kind="contract", size="medium", command="schemathesis run openapi.yaml")
        self.assert_roles({"web/openapi.yaml": ("openapi: 3.1.0\n", "interface")}, replace={"groups": text})

    def test_an_import_of_a_module_that_only_tests_use(self):
        self.assert_roles({
            "e2e/a.ts": ("import { test } from '@playwright/test'\n", "test"),
            "e2e/b.ts": ('import {\n  expect,\n} from "@playwright/test";\n', "test"),
            "e2e/c.js": ("const cypress = require('cypress')\n", "test"),
            "perf/d.js": ("import http from 'k6/http'\n", "test"),
            "perf/e.js": ('import { check } from "k6"\n', "test"),
            "perf/f.py": ("from locust import HttpUser\n", "test"),
            "perf/g.py": ("import os, locust\n", "test"),
            "perf/h.js": ("await import('k6/ws')\n", "test"),
        })

    def test_a_product_file_that_imports_a_browser_tool_stays_product(self):
        self.assert_roles({
            "src/pdf.ts": ("import { chromium } from 'playwright'\n", "product"),
            "src/shot.ts": ("import puppeteer from 'puppeteer'\n", "product"),
            "src/note.ts": ("// import { test } from '@playwright/test'\n/* from 'k6' */\n", "product"),
            "src/url.ts": ("const u = 'http://x'; const v = 'k6'\n", "product"),
            "src/k.ts": ("import a from 'k6-utils'\n", "product"),
            "src/locusts.py": ("import locusts\n", "product"),
        })

    def test_a_recorded_pattern_is_from_the_language_root_or_the_root_of_the_group_of_the_kind(self):
        layout = ('[layout.typescript]\ntest_path_pattern = "checks/<subdir>/<stem>.check.<ext>"\n'
                  'kind_path_patterns = { e2e-browser = "flows/<stem>.flow.<ext>" }\n')
        text = group(kind="e2e-browser", root="e2e", command="npx playwright test")
        self.assert_roles({
            "web/checks/a/b.check.ts": ("", "test"),
            "web/checks/b.check.ts": ("", "test"),
            "checks/b.check.ts": ("", "product"),
            "e2e/flows/login.flow.ts": ("", "test"),
            "web/flows/login.flow.ts": ("", "product"),
            "e2e/flows/a/login.flow.ts": ("", "product"),
        }, replace={"groups": text, "layout.typescript": layout})

    def test_the_base_of_a_kind_pattern_is_the_group_root_of_the_language_of_the_table(self):
        # Edge case R5-C1: the rust group comes first and must not give the base.
        layout = '[layout.typescript]\nkind_path_patterns = { e2e-browser = "flows/<stem>.flow.<ext>" }\n'
        text = (group(name="r", language="rust", kind="e2e-browser", root="e2e") + "\n"
                + group(name="t", kind="e2e-browser", root="web"))
        self.assert_roles({
            "web/flows/x.flow.ts": ("", "test"),
            "e2e/flows/x.flow.ts": ("", "product"),
        }, replace={"groups": text, "layout.typescript": layout})

    def test_the_words_of_a_command_that_are_path_operands(self):
        operands = {
            "npx playwright test --project web": [],
            "npx playwright test -c web --workers 2 flows": ["2", "flows"],
            "pytest -s flows": ["flows"],
            "pytest --cov src flows": ["flows"],
            "vitest --dir src": [],
            "node src/server.js": [],
            "node --require ./src/register.js --test flows": ["flows"],
            "node node_modules/.bin/jest flows": ["flows"],
            "./node_modules/.bin/playwright test flows": ["flows"],
            "npx playwright@1.50 test flows": ["flows"],
            "npx cypress run --spec=flows/a.cy.ts,flows/b.cy.ts": ["flows/a.cy.ts", "flows/b.cy.ts"],
            "pytest flows/a.py::TestLogin::test_ok": ["flows/a.py"],
            "npx playwright test flows/login.ts:12:3": ["flows/login.ts"],
            "npx jest --testPathPattern=flows": ["flows"],
            "npx jest --testPathPatterns=flows": ["flows"],
            "locust --locustfile=perf/load.py": ["perf/load.py"],
            "k6 run --address :6566 load/main.js": [":6566", "load/main.js"],
            "k6 run --address localhost:6566 load/main.js": ["localhost:6566", "load/main.js"],
            "cypress run --spec a.cy.ts,": ["a.cy.ts"],
            "cypress run --spec=a.cy.ts,": ["a.cy.ts"],
            "npx jest --selectProjects web": [],
            "npx jest --selectProjects api web --ci flows": ["flows"],
            "npx jest --ignoreProjects api web": [],
            "npx playwright test flows\nnode src/report.js": ["flows"],
            "cd web\nnpx playwright test flows": ["web/flows"],
            "npx playwright test \\\n  flows": ["flows"],
            "npx playwright test flows # node src/x.js\n# more\nk6 run perf/a.js": ["flows", "perf/a.js"],
            "npx playwright test --grep '#a\nb' flows": ["flows"],
            "npx cypress run --spec flows/a.js,flows/b.js": ["flows/a.js", "flows/b.js"],
            "npx cypress run -s \"flows/a.js,flows/b.js\"": ["flows/a.js", "flows/b.js"],
            "cargo nextest run -p web": [],
            "cargo test web": [],
            "npx playwright test --headed flows": ["flows"],
            "node --test flows": ["flows"],
            "yarn playwright test flows": ["flows"],
            "pnpm playwright test flows": ["flows"],
            "bun test ./flows": ["flows"],
            "timeout 60 python -m pytest flows": ["flows"],
            "docker compose up -d && k6 run perf/a.js": ["perf/a.js"],
            "cd web && npx playwright test": [],
            "cd web && npx playwright test flows; echo done > out.log": ["web/flows"],
            "npm run e2e": [],
            "yarn e2e": [],
            "./run-tests.sh web": [],
            "npm run service -- src/service": ["src/service"],
        }
        self.assert_operands(operands)

    def test_a_string_that_holds_an_import_is_no_import(self):
        self.assert_roles({
            "src/gen.ts": ("export const a = \"import { test } from '@playwright/test'\"\n", "product"),
            "src/tpl.ts": ("export const b = `\nimport http from 'k6/http'\n`\n", "product"),
            "src/doc.py": ('TEXT = """\nimport locust\n"""\n', "product"),
            "e2e/after.ts": ("const u = '//x'\nimport { test } from '@playwright/test'\n", "test"),
            "e2e/a.mts": ("import { test } from '@playwright/test'\n", "test"),
            "e2e/b.cts": ("const c = require('cypress')\n", "test"),
            "e2e/c.jsx": ("import http from 'k6/http'\n", "test"),
        })

    # An import and a template string after the line under test.
    IMPORT_AFTER = "\nimport { test } from '@playwright/test'\nconst s = `x`\n"

    def assert_operands(self, expected):
        for command, operands in expected.items():
            with self.subTest(command=command):
                self.assertEqual(intake.path_operands(command), operands)

    def test_a_regex_literal_with_a_backtick_hides_no_import(self):
        self.assert_roles({
            "src/a.ts": ("const re = /`/" + self.IMPORT_AFTER, "test"),
            "src/b.ts": ("f(/[/`]/g)" + self.IMPORT_AFTER, "test"),
            "src/c.ts": ("const g = () => /\\/`/" + self.IMPORT_AFTER, "test"),
            "src/d.ts": ("function f() { return /`/ }" + self.IMPORT_AFTER, "test"),
            "src/e.ts": ("const q = a / b / c" + self.IMPORT_AFTER, "test"),
            "src/f.ts": ("// a /` b\n/* /` */" + self.IMPORT_AFTER, "test"),
            "src/g.ts": ("const q = a / b\nconst t = `\nimport http from 'k6/http'\n`\n", "product"),
        })

    def test_a_cd_in_a_subshell_ends_at_its_closing_parenthesis(self):
        self.assert_operands({
            "(cd web && npx vitest run src) && npx vitest run tests": ["web/src", "tests"],
            "((cd web) && npx vitest run a)&&npx vitest run b": ["a", "b"],
            "cd web && (npx vitest run a) && npx vitest run b": ["web/a", "web/b"],
            "(cd web && case $1 in e2e) npx playwright test e2e;; esac)": ["web/e2e"],
            "case $1 in a) (cd web && npx vitest run a) && npx vitest run b;; esac": ["web/a", "b"],
            "(cd web && pytest -k \")\" tests)": ["web/tests"],
            "(cd web && if true; then case $1 in a) npx vitest run a;; esac; fi) && npx vitest run b": ["web/a", "b"],
            "(cd web && for s in x; do case $s in a) npx vitest run a;; esac; done)": ["web/a"],
            "(cd web && { case $1 in a) npx vitest run a;; esac; })": ["web/a"],
            "(cd web && ! case $1 in a) npx vitest run a;; esac)": ["web/a"],
        })

    def test_the_words_of_an_install_command_are_no_operands(self):
        self.assert_operands({
            "npm install vitest lodash && npx vitest run tests": ["tests"],
            "pip install pytest requests && pytest tests": ["tests"],
            "npm --prefix web isntall vitest lodash": [],
            "pnpm add -D vitest lodash && pnpm i jest lodash": [],
            "yarn add vitest lodash && yarn workspace web add jest lodash": [],
            "bun a vitest lodash && bun i jest lodash": [],
            "uv add pytest requests && uv pip install pytest requests": [],
            "python -m pip install pytest requests && poetry add pytest requests": [],
            "npm run i -- tests": ["tests"],
        })

    def test_an_empty_quoted_word_ends_no_command(self):
        self.assert_operands({"pytest '' tests": ["tests"], "pytest -k '' tests/unit": ["tests/unit"]})

    def test_the_source_files_of_a_related_run_are_no_operands(self):
        self.assert_operands({
            "npx vitest related src/a.ts --run": [],
            "npx jest --findRelatedTests src/a.ts": [],
            "pytest related": ["related"],
        })
        text = group(kind="e2e-browser", command="npx jest --findRelatedTests src/a.ts")
        self.assert_roles({"src/a.ts": ("", "product")}, replace={"groups": text})

    def test_pushd_and_a_folder_flag_move_the_operands(self):
        self.assert_operands({
            "pushd web && npx vitest run src && popd": ["web/src"],
            "npm --prefix web test -- src": ["web/src"],
            "npm test --prefix=web -- src": ["web/src"],
            "pnpm -C web exec vitest run src": ["web/src"],
            "pnpm --dir=web exec vitest run src": ["web/src"],
            "yarn --cwd web vitest run src": ["web/src"],
            "pushd web && popd && npx vitest run src": ["src"],
            "npm --prefix web test -- a && npx vitest run b": ["web/a", "b"],
            "npx vitest run --dir web src": ["src"],
            "pushd web 2>/dev/null && npx vitest run src; popd 2>&1; npx vitest run t": ["web/src", "t"],
        })

    def test_a_type_only_import_gives_no_role(self):
        module = "'@playwright/test'\n"
        self.assert_roles({
            "src/a.ts": ("import type { Page } from " + module, "product"),
            "src/b.ts": ("import type {\n  Page,\n} from " + module, "product"),
            "src/c.ts": ("import type * as pw from " + module, "product"),
            "src/d.ts": ("import type Page from " + module, "product"),
            "src/e.ts": ("export type { Page } from " + module, "product"),
            "src/f.ts": ("import { type Page, test } from " + module, "test"),
            "src/g.ts": ("import type { Page } from " + module + "import { test } from " + module, "test"),
            "src/h.ts": ("import type from 'k6'\n", "test"),
            "src/i.ts": ("import type /* c */ { Page } from " + module, "product"),
            "src/j.ts": ("import type {\n  Page, // {page}\n} // from\nfrom " + module, "product"),
        })

    def test_a_comment_after_a_division_stays_a_comment(self):
        self.assert_roles({
            "src/a.tsx": ("const half = (a + b) / 2 // moved from 'k6'\n", "product"),
            "src/b.ts": ("const half = f() / 2 /* not from 'cypress' */\n", "product"),
            "src/c.ts": ("const half = o[1] / 2 // see require('cypress')\n", "product"),
        })

    def test_a_regex_literal_after_any_word_or_sign(self):
        lines = (
            "else /`/.test(s)", "throw /`/", "yield /`/", "await /`/", "const r = x > /`/",
            "const r = x < /`/", "const r = /* c */ /`/", "const r = /\\'`/",
        )
        self.assert_roles({f"src/r{index}.ts": (line + self.IMPORT_AFTER, "test") for index, line in enumerate(lines)})

    def test_a_division_turns_no_string_into_an_import(self):
        lines = (
            "const n = total / 2 + label(\"ms/req from 'k6'\")",
            "const n = a / 2; const msg = \"results/summary imported from 'k6'\"",
            "<div><b>Run</b> {\"see docs/load from 'k6'\"}</div>",
            "<p><br/> <Code text=\"a/b copied from 'cypress'\" /></p>",
            "<a b={c} /> <d e=\"a/ from 'k6'\" />",
            "const n = (a) / 2 + i++ / 2 + 'x' / 1 + f(\"a/ from 'k6'\")",
        )
        self.assert_roles({f"src/n{index}.tsx": (line + "\n", "product") for index, line in enumerate(lines)})

    def test_a_division_next_to_a_comment_or_a_brace_keeps_the_comment(self):
        lines = (
            "const n = a /* px */ / 2 // from 'k6'", "const n = obj.in / 2 // from 'k6'",
            "x = {a:1} / 2 // moved from 'k6'", "<input value={v} /* c */ /> // from 'k6'",
            "<Foo {...p} /* x */\n/> // from 'k6'", "const x = a /* n */ / 2; const u = \"/ from 'k6'\"",
            "if (s === \")\") log(\"moved from 'k6'\")",
            "x = {a:1} / 2 //* from 'k6'", "if (/'/.test(s) && t === \")\") log(\"moved from 'k6'\")",
            "if (x /* don't */ && t === \")\") log(\"moved from 'k6'\")",
            "x = {a:1} / 2 //**/ from 'k6'", "if (a  / 2 && t === \"/)\") log(\"moved from 'k6'\")",
            "if (a! / 2 && t === \"/)\") log(\"moved from 'k6'\")",
        )
        self.assert_roles({f"src/m{index}.tsx": (line + "\n", "product") for index, line in enumerate(lines)})

    def test_a_quote_comment_or_spread_next_to_a_regex_hides_no_import(self):
        lines = (
            "if (/\"/.test(x)) /`/.test(s)", "if (x /* don't */) /`/.test(s)", "while (/'/.test(s)) /`/.test(s)",
            "const re = /`//* why */", "const re = /`/// why", "const a = [...await /`/.exec(s)]",
            "if (n! / 2 > 1) /`/.test(t)", "if (i++ / 2 > 1) /`/.test(t)", "if (\"9\" / 2 > 1) /`/.test(t)",
            "if (a /* c */ / 2 > 1) /`/.test(t)", "if (a  / 2 > 1) /`/.test(t)", "if (f(a) / 2) /`/.test(t)",
            "if (await /'/.test(s)) /`/.test(t)", "if (typeof /'/ === 'object') /`/.test(t)",
            "if (k in /'/) /`/.test(t)",
        )
        self.assert_roles({f"src/q{index}.ts": (line + self.IMPORT_AFTER, "test") for index, line in enumerate(lines)})

    def test_a_long_run_of_one_form_stalls_no_import_search(self):
        # A pattern that reads one text in two ways takes seconds here, and twice that for each repeat more.
        start = time.monotonic()
        self.assert_roles({
            "src/a.ts": ("export " + "/* c */ " * 24 + "const a = 1\n", "product"),
            "src/b.ts": ("if (" + ".a" * 24 + "\n", "product"),
        })
        self.assertLess(time.monotonic() - start, 2)

    def test_a_slash_earlier_on_the_line_hides_no_regex_literal(self):
        lines = (
            "const e = (s) => s.replace(/&/g, '&amp;').replace(/`/g, '&#96;')",
            "s.replace(/x/g, '').replace(/`/g, '')", "/a/.test('b') || /`/.test(c)",
            "w / 2 + 'x'.length; const re = /`/", "if (x) /`/.test(s)", "const re = /[/*]/\n/* x */",
        )
        self.assert_roles({f"src/s{index}.ts": (line + self.IMPORT_AFTER, "test") for index, line in enumerate(lines)})

    def test_a_folder_named_like_an_install_word(self):
        self.assert_operands({
            "pnpm -C packages/add exec vitest run src": ["packages/add/src"],
            "npm --prefix packages/install test -- src": ["packages/install/src"],
            "yarn --cwd=apps/add vitest run src": ["apps/add/src"],
            "pnpm --filter ./packages/add exec vitest run src": ["src"],
            "pnpm --filter add exec vitest run src": ["src"],
            "npm --workspace=packages/install test -- src": ["src"],
            "npm -w packages/add test -- src": ["src"],
            "yarn workspace @acme/add vitest run src": ["src"],
            "pnpm --filter @acme/i test -- src": ["src"],
            "bun --cwd packages/add vitest run src": ["src"],
            "pnpm -w add vitest lodash": [],
        })

    def test_related_counts_only_as_the_vitest_subcommand(self):
        self.assert_operands({
            "npx vitest run -t related tests/unit": ["tests/unit"],
            "npx vitest run --project related tests": ["tests"],
            "npx vitest run related": ["related"],
            "npx vitest --root web related src/a.ts": [],
        })

    def test_a_locust_import_after_another_statement(self):
        self.assert_roles({
            "perf/a.py": ("import os as o, locust\n", "test"),
            "perf/b.py": ("x = 1; import locust\n", "test"),
            "perf/c.py": ("if True: from locust import HttpUser\n", "test"),
            "perf/d.py": ("import locust_plugins\n", "product"),
        })

    def test_the_extension_of_a_rust_browser_or_load_pattern(self):
        layout = ('[layout.rust]\nkind_path_patterns = { load = "<dir>/<stem>.<ext>", '
                  'e2e-browser = "flows/<stem>.<ext>" }\n')
        self.assert_roles({
            "scripts/a.js": ("", "test"),
            "flows/a.ts": ("", "test"),
            "src/lib.rs": ("", "product"),
            "flows/a.rs": ("", "product"),
        }, replace={"layout.rust": layout})

    def test_the_base_of_a_kind_pattern_with_no_group_is_the_language_root(self):
        layout = '[layout.typescript]\nkind_path_patterns = { e2e-browser = "flows/<stem>.flow.<ext>" }\n'
        self.assert_roles({
            "web/flows/x.flow.ts": ("", "test"),
            "flows/x.flow.ts": ("", "product"),
        }, replace={"layout.typescript": layout})

    def test_a_recorded_rust_pattern_with_a_package(self):
        layout = ('[layout.rust]\ntest_path_pattern = "<package>/tests/<stem>.rs"\n'
                  'kind_path_patterns = { e2e-browser = "<package>/flows/<stem>.flow.<ext>" }\n')
        self.assert_roles({
            "crates/a/flows/x.flow.ts": ("", "test"),
            "flows/x.flow.ts": ("", "test"),
            "crates/a/src/x.rs": ("", "product"),
        }, replace={"layout.rust": layout})

    def test_a_path_operand_of_a_group_of_an_added_kind(self):
        text = (group(kind="e2e-browser", command="CI=1 npx playwright test browser ./flows/one.ts --project=a") + "\n"
                + group(name="s", kind="e2e-service", command="npm run service -- src/service") + "\n"
                + group(name="r", kind="e2e-browser", root="e2e", command="pnpm exec playwright test specs") + "\n"
                + group(name="u", size="small", command="npx vitest run web/src"))
        self.assert_roles({
            "web/browser/x.ts": ("", "test"),
            "web/flows/one.ts": ("", "test"),
            "web/flows/two.ts": ("", "product"),
            "web/src/service/y.ts": ("", "test"),
            "web/service/y.ts": ("", "product"),
            "e2e/specs/z.ts": ("", "test"),
            "web/specs/z.ts": ("", "product"),
            "web/src/a.ts": ("", "product"),
            "web/browser/notes.md": ("", "other"),
        }, replace={"groups": text})

    def test_a_glob_operand_gives_the_role_test(self):
        text = (group(kind="contract", size="medium", command='node --test "contract/**/*.js"') + "\n"
                + group(name="s", kind="e2e-service", command="npx vitest run 'api/*.{mjs,ts}'") + "\n"
                + group(name="d", kind="e2e-browser", command="npx playwright test 'flow?'"))
        self.assert_roles({
            "web/contract/orders.js": ("", "test"),
            "web/contract/v1/a.js": ("", "test"),
            "web/contracts/a.js": ("", "product"),
            "web/api/a.ts": ("", "test"),
            "web/api/a.mjs": ("", "test"),
            "web/api/a.js": ("", "product"),
            "web/api/sub/a.ts": ("", "product"),
            "web/flows/deep/a.ts": ("", "test"),
        }, replace={"groups": text})

    def test_no_file_argument_gives_no_role(self):
        _, detected = self.run_block()
        self.assertEqual(detected["roles"], {})

    def test_an_invalid_pattern_and_kind_give_no_role(self):
        layout = '[layout.typescript]\ntest_path_pattern = "src/<stem>.<ext>"\n'
        text = group(kind="load", size="small", command="k6 run perf")
        self.assert_roles({"web/src/a.ts": ("", "product"), "web/perf/a.ts": ("", "product")},
                          replace={"groups": text, "layout.typescript": layout})


if __name__ == "__main__":
    unittest.main()
