import json
import sys
import unittest

import helper_testing_rules as helper

NEEDS_TOMLLIB = unittest.skipUnless(sys.version_info >= (3, 11), "the script needs tomllib (Python 3.11 or newer)")
KINDS = ("contract", "e2e-browser", "e2e-service", "load")


def package(**keys):
    return json.dumps(keys)


@NEEDS_TOMLLIB
class LargeToolsCase(unittest.TestCase):
    def setUp(self):
        self.repo = helper.Repo()
        self.addCleanup(self.repo.close)

    def detected(self):
        _, detected, code = helper.run_json(self.repo.root)
        self.assertEqual(code, 0)
        return detected

    def tools(self):
        return self.detected()["large_tools"]

    def found(self, **kinds):
        expected = {kind: [] for kind in KINDS}
        expected.update({kind.replace("_", "-"): names for kind, names in kinds.items()})
        self.assertEqual(self.tools(), expected)


class EachToolTest(LargeToolsCase):
    def test_a_repo_with_no_tool_gives_each_kind_an_empty_list(self):
        self.repo.put("package.json", package(devDependencies={"vitest": "1"}))
        self.found()

    def test_each_typescript_package_is_one_tool(self):
        cases = (
            ("@playwright/test", "e2e-browser", "playwright"), ("playwright", "e2e-browser", "playwright"),
            ("cypress", "e2e-browser", "cypress"), ("testcontainers", "e2e-service", "testcontainers"),
            ("@testcontainers/postgresql", "e2e-service", "testcontainers"),
            ("@pact-foundation/pact", "contract", "pact"), ("@types/k6", "load", "k6"),
            ("artillery", "load", "artillery"),
        )
        for name, kind, tool in cases:
            with self.subTest(name):
                self.repo.put("package.json", package(devDependencies={name: "1"}))
                self.assertEqual(self.tools()[kind], [tool])

    def test_each_python_package_is_one_tool(self):
        cases = (
            ("pytest-playwright", "e2e-browser", "playwright"), ("testcontainers", "e2e-service", "testcontainers"),
            ("pact-python", "contract", "pact"), ("schemathesis", "contract", "schemathesis"),
            ("locust", "load", "locust"),
        )
        for name, kind, tool in cases:
            with self.subTest(name):
                self.repo.put("pyproject.toml", f'[project]\nname = "app"\ndependencies = ["{name}>=1"]\n')
                self.assertEqual(self.tools()[kind], [tool])

    def test_each_rust_crate_is_one_tool(self):
        cases = (
            ("testcontainers", "e2e-service", "testcontainers"),
            ("testcontainers-modules", "e2e-service", "testcontainers"),
            ("pact_consumer", "contract", "pact"), ("pact_verifier", "contract", "pact"),
            ("thirtyfour", "e2e-browser", "thirtyfour"), ("fantoccini", "e2e-browser", "fantoccini"),
        )
        for name, kind, tool in cases:
            with self.subTest(name):
                self.repo.put("Cargo.toml", f'[package]\nname = "app"\n[dev-dependencies]\n{name} = "1"\n')
                self.assertEqual(self.tools()[kind], [tool])

    def test_each_config_file_is_one_tool(self):
        cases = (
            ("playwright.config.ts", "e2e-browser", "playwright"), ("cypress.config.js", "e2e-browser", "cypress"),
            ("locustfile.py", "load", "locust"), ("artillery.yml", "load", "artillery"),
            ("schemathesis.toml", "contract", "schemathesis"), (".oasdiff.yaml", "contract", "oasdiff"),
        )
        for name, kind, tool in cases:
            with self.subTest(name):
                repo = helper.Repo()
                self.addCleanup(repo.close)
                repo.put(name, "")
                _, detected, _ = helper.run_json(repo.root)
                self.assertEqual(detected["large_tools"][kind], [tool])

    def test_an_import_in_a_test_file_is_a_tool(self):
        cases = (
            ("tests/a.test.ts", "import { test } from '@playwright/test';\n", "e2e-browser", "playwright"),
            ("tests/load/a.js", "import http from 'k6/http';\n", "load", "k6"),
            ("tests/a.test.ts", "const { PactV3 } = require('@pact-foundation/pact');\n", "contract", "pact"),
            ("tests/test_a.py", "from testcontainers.postgres import PostgresContainer\n", "e2e-service",
             "testcontainers"),
            ("tests/test_a.py", "import schemathesis\n", "contract", "schemathesis"),
            ("tests/a.rs", "use testcontainers::runners::AsyncRunner;\n", "e2e-service", "testcontainers"),
            ("tests/a.rs", "use thirtyfour::prelude::*;\n", "e2e-browser", "thirtyfour"),
        )
        for path, text, kind, tool in cases:
            with self.subTest(path=path, tool=tool):
                repo = helper.Repo()
                self.addCleanup(repo.close)
                repo.put(path, text)
                _, detected, _ = helper.run_json(repo.root)
                self.assertEqual(detected["large_tools"][kind], [tool])

    def test_an_import_in_a_product_file_is_no_tool(self):
        self.repo.put("src/pdf.ts", "import { chromium } from 'playwright';\n")
        self.repo.put("src/notes.ts", "// import x from 'k6/http'\n")
        self.found()

    def test_a_tool_in_a_requirements_folder_is_found(self):
        self.repo.put("requirements/test.txt", "locust==2.0\n")
        self.found(load=["locust"])

    def test_an_import_in_a_block_comment_is_no_tool(self):
        self.repo.put("tests/a.rs", "/*\nuse pact_consumer::prelude::*;\n*/\n// use thirtyfour::x;\n")
        self.repo.put("tests/b.rs", 'const A: &str = "/*";\nuse fantoccini::Client;\n')
        self.found(e2e_browser=["fantoccini"])

    def test_an_import_in_a_raw_string_or_after_a_quote_character_is_read_right(self):
        self.repo.put("tests/a.rs", 'const P: &str = r"C:\\";\nconst S: &str = "use fantoccini::Client";\n'
                                    'const R: &str = r#"a " use pact_consumer::x; "#;\n')
        self.repo.put("tests/b.rs", "const Q: char = '\"';\nuse thirtyfour::prelude::*;\n"
                                    'const T: &str = "x";\n')
        self.found(e2e_browser=["thirtyfour"])

    def test_two_tools_for_one_kind_are_in_alphabetical_order(self):
        self.repo.put("package.json", package(devDependencies={"cypress": "1", "@playwright/test": "1"}))
        self.found(e2e_browser=["cypress", "playwright"])


class GroupCommandTest(LargeToolsCase):
    def rules(self, command):
        text = f'[[groups]]\nname = "g"\nlanguage = "typescript"\nsize = "large"\ncommand = {json.dumps(command)}\n'
        self.repo.write(helper.doc(text))

    def test_a_command_of_a_recorded_group_is_the_only_sign(self):
        cases = (
            ("k6 run", "load", "k6"), ("npx playwright test", "e2e-browser", "playwright"),
            ("uv run schemathesis run openapi.yaml", "contract", "schemathesis"),
            ("st run openapi.yaml", "contract", "schemathesis"),
            ("oasdiff breaking --fail-on ERR origin/main:openapi.yaml openapi.yaml", "contract", "oasdiff"),
            ("locust --headless", "load", "locust"), ("docker run grafana/k6 run script.js", "load", "k6"),
        )
        for command, kind, tool in cases:
            with self.subTest(command):
                self.rules(command)
                self.assertEqual(self.tools()[kind], [tool])

    def test_a_word_that_only_holds_a_tool_name_is_no_tool(self):
        self.rules("npx vitest run tests/k6-helpers")
        self.found()

    def test_only_the_program_of_a_command_is_a_tool(self):
        for command in ("npx vitest run tests/cypress", "npx vitest run cypress", "pytest tests/locust",
                        "cargo test --test playwright", "docker run -v ./k6:/scripts node:22 npm test"):
            with self.subTest(command):
                self.rules(command)
                self.found()

    def test_a_program_after_its_wrappers_is_a_tool(self):
        cases = (
            ("BASE_URL=http://localhost k6 run", "load", "k6"), ("./node_modules/.bin/playwright test", "e2e-browser",
                                                                  "playwright"),
            ("pnpm exec playwright test", "e2e-browser", "playwright"), ("yarn cypress run", "e2e-browser", "cypress"),
            ("poetry run locust", "load", "locust"), ("python -m schemathesis run a.yaml", "contract", "schemathesis"),
            ("docker compose up -d && k6 run", "load", "k6"),
            ("docker run --rm -v ./load:/s grafana/k6:1.0 run /s/a.js", "load", "k6"),
        )
        for command, kind, tool in cases:
            with self.subTest(command):
                self.rules(command)
                self.assertEqual(self.tools()[kind], [tool])


class BrowserFolderTest(LargeToolsCase):
    """A folder that holds only a browser tool is no TypeScript root."""

    def setUp(self):
        super().setUp()
        self.repo.put("Cargo.toml", '[package]\nname = "app"\n')

    def names(self):
        return [(item["name"], item["root"]) for item in self.detected()["languages"]]

    def browser(self, folder="e2e", **keys):
        keys.setdefault("devDependencies", {"@playwright/test": "1"})
        self.repo.put(f"{folder}/package.json", package(**keys))

    def test_a_browser_folder_is_no_typescript_root_and_its_tool_is_found(self):
        self.browser(scripts={"test": "playwright test"})
        self.assertEqual(self.names(), [("rust", ".")])
        self.found(e2e_browser=["playwright"])

    def test_a_cypress_folder_is_no_typescript_root(self):
        self.browser(devDependencies={"cypress": "1"}, dependencies={})
        self.assertEqual(self.names(), [("rust", ".")])

    def test_each_condition_alone_keeps_the_root(self):
        cases = {
            "no browser tool": {"devDependencies": {"vite": "1"}},
            "dependencies": {"dependencies": {"react": "1"}},
            "a dev script": {"scripts": {"dev": "vite"}},
            "a start script": {"scripts": {"start": "node ."}},
            "a build script": {"scripts": {"build": "tsc"}},
        }
        for label, keys in cases.items():
            with self.subTest(label):
                self.browser(**keys)
                self.assertIn(("typescript", "e2e"), self.names())

    def test_a_src_folder_keeps_the_root(self):
        self.browser()
        self.repo.put("e2e/src/a.ts", "")
        self.assertIn(("typescript", "e2e"), self.names())

    def test_a_folder_with_no_manifest_above_it_keeps_the_root(self):
        repo = helper.Repo()
        self.addCleanup(repo.close)
        repo.put("e2e/package.json", package(devDependencies={"@playwright/test": "1"}))
        _, detected, _ = helper.run_json(repo.root)
        self.assertEqual([item["root"] for item in detected["languages"]], ["e2e"])

    def test_a_frontend_package_with_only_development_dependencies_stays_a_root(self):
        self.browser("web", scripts={"build": "vite build"})
        self.repo.put("web/src/main.ts", "")
        self.assertIn(("typescript", "web"), self.names())

    def test_the_next_typescript_folder_is_the_root_when_a_browser_folder_is_skipped(self):
        self.browser()
        self.repo.put("web/package.json", package(dependencies={"react": "1"}))
        self.assertIn(("typescript", "web"), self.names())

    def test_the_root_of_a_recorded_group_of_an_added_kind_is_no_language(self):
        rules = ('[[languages]]\nname = "rust"\nroot = "."\n\n[[groups]]\nname = "e2e"\nlanguage = "rust"\n'
                 'size = "large"\ncommand = "npx playwright test"\nkind = "e2e-browser"\nroot = "e2e"\n')
        for label, keys in {"dependencies": {"dependencies": {"react": "1"}},
                            "a start script": {"scripts": {"start": "node ."}}}.items():
            with self.subTest(label):
                self.repo.write(helper.doc(rules))
                self.browser(**keys)
                self.assertEqual(self.names(), [("rust", ".")])

    def test_a_recorded_root_counts(self):
        self.browser()
        self.repo.write(helper.doc('[[languages]]\nname = "typescript"\nroot = "e2e"\n'))
        self.assertIn(("typescript", "e2e"), self.names())


if __name__ == "__main__":
    unittest.main()
