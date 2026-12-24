import os
import unittest

import helper_testing_rules as helper
from test_testing_detect import DetectCase, lang

PYPROJECT = '[project]\nname = "app"\ndependencies = []\n'
WITH_PYTEST = '[project]\nname = "app"\n[dependency-groups]\ndev = ["pytest>=8"]\n'
UNITTEST_FILE = "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertTrue(True)\n"


class PythonLanguageTest(DetectCase):
    def test_each_manifest_gives_the_language(self):
        for manifest in ("pyproject.toml", "setup.py", "setup.cfg"):
            with self.subTest(manifest):
                self.setUp()
                self.repo.put(manifest, "")
                detected = self.detect("a.py")
                self.assertEqual(detected["languages"], [lang("python", ".", manifest)])
                self.assertEqual(detected["entries"], {"a.py": "python"})

    def test_two_manifests_in_one_folder_give_one_root(self):
        self.repo.put("pyproject.toml", "")
        self.repo.put("setup.py", "")
        self.assertEqual(self.detect()["languages"], [lang("python", ".", "pyproject.toml")])

    def test_environment_folders_are_skipped(self):
        for folder in (".venv", "venv", ".tox", "__pycache__"):
            self.repo.put(f"{folder}/pkg/pyproject.toml", "")
            self.repo.put(f"{folder}/test_x.py", "import pytest\n")
        self.assertEqual(self.detect()["languages"], [])

    def test_the_extension_decides_in_a_folder_with_two_or_three_manifests(self):
        cases = (("Cargo.toml",), ("package.json",), ("Cargo.toml", "package.json"))
        for others in cases:
            with self.subTest(others):
                self.setUp()
                self.repo.put("pyproject.toml", "")
                for manifest in others:
                    self.repo.put(manifest, "" if manifest.endswith("toml") else "{}")
                self.assertEqual(self.detect("tools/x.py")["entries"], {"tools/x.py": "python"})

    def test_a_py_file_without_a_python_manifest_takes_the_language_of_the_only_manifest(self):
        self.repo.put("Cargo.toml", "")
        self.assertEqual(self.detect("x.py")["entries"], {"x.py": "rust"})

    def test_a_rules_file_with_no_languages_gets_the_python_missing_sections(self):
        self.repo.put("pyproject.toml", "")
        self.repo.write(helper.doc(helper.block(drop=("languages",))))
        rules, _, _ = helper.run_json(self.repo.root)
        for name in ("commands", "runner", "layout", "libraries"):
            self.assertIn(f"{name}.python", rules["missing_sections"])


class PythonFactsTest(DetectCase):
    def python(self, *files):
        for path, content in files:
            self.repo.put(path, content)
        return self.facts("python")

    def test_config_order(self):
        sources = (
            ("pytest.toml", '[pytest]\naddopts = ["-q"]\n'),
            (".pytest.toml", '[pytest]\naddopts = ["-q"]\n'),
            ("pytest.ini", "[pytest]\naddopts = -q\n"),
            (".pytest.ini", "[pytest]\naddopts = -q\n"),
            ("pyproject.toml", '[tool.pytest.ini_options]\naddopts = "-q"\n'),
            ("tox.ini", "[pytest]\naddopts = -q\n"),
            ("setup.cfg", "[tool:pytest]\naddopts = -q\n"),
        )
        for index, (name, _) in enumerate(sources):
            with self.subTest(name):
                self.setUp()
                self.repo.put("setup.py", "")
                for later, content in sources[index:]:
                    self.repo.put(later, content)
                fact = self.facts("python")["runner"]["addopts"]
                self.assertEqual((fact["value"], fact["source"]), ("-q", name))

    def test_a_file_without_a_pytest_table_does_not_apply(self):
        facts = self.python(("pyproject.toml", PYPROJECT), ("tox.ini", "[tox]\n"),
                            ("setup.cfg", "[tool:pytest]\ntestpaths = tests\n"))
        self.assertEqual(facts["runner"]["testpaths"]["source"], "setup.cfg")

    def test_config_facts(self):
        facts = self.python((
            "pyproject.toml",
            '[tool.pytest.ini_options]\ntestpaths = ["tests"]\npython_files = "check_*.py test_*.py"\n'
            'markers = ["slow: long"]\npythonpath = "src"\n'))
        runner = facts["runner"]
        self.assert_fact(runner["testpaths"], ["tests"], "detected")
        self.assert_fact(runner["python_files"], ["check_*.py", "test_*.py"], "detected")
        self.assert_fact(runner["markers"], ["slow: long"], "detected")
        self.assert_fact(runner["pythonpath"], ["src"], "detected")
        self.assert_fact(runner["addopts"], None, "default")
        self.assert_fact(facts["layout"]["file_pattern"], ["check_*.py", "test_*.py"], "detected")

    def test_a_broken_config_gives_unknown_facts(self):
        facts = self.python(("setup.py", ""), ("pytest.toml", "[pytest\n"))
        self.assert_fact(facts["runner"]["addopts"], None, "unknown")
        self.assert_fact(facts["runner"]["name"], "pytest", "detected")

    def test_a_broken_pyproject_is_a_pytest_config_only_when_it_names_pytest(self):
        files = (("tests/test_a.py", UNITTEST_FILE),)
        facts = self.python(("pyproject.toml", "[project\n"), *files)
        self.assert_fact(facts["runner"]["name"], None, "unknown")
        self.setUp()
        facts = self.python(("pyproject.toml", "[tool.pytest.ini_options\n"), *files)
        self.assert_fact(facts["runner"]["name"], "pytest", "detected")
        self.assert_fact(facts["runner"]["addopts"], None, "unknown")

    def test_a_broken_dependency_list_gives_unknown_library_facts(self):
        for name, content in (("pyproject.toml", '[project\ndependencies = ["hypothesis", "time-machine"]\n'),
                              ("setup.cfg", "hypothesis\n")):
            with self.subTest(name):
                self.setUp()
                self.repo.put("setup.py", "")
                self.repo.put(name, content)
                facts = self.facts("python")
                for key in ("property", "snapshot", "fakes", "async", "commit_snapshots"):
                    self.assert_fact(facts["libraries"][key], None, "unknown")

    def test_a_broken_manifest_is_the_reason_of_an_unknown_runner(self):
        facts = self.python(("pyproject.toml", '[project\ndependencies = ["pytest"]\n'))
        for fact_ in (facts["runner"]["name"], facts["commands"]["test"]):
            self.assertEqual(fact_["source"], "pyproject.toml is not valid TOML")

    def test_an_unreadable_requirements_file_gives_unknown_facts(self):
        self.repo.put("setup.py", "")
        self.repo.put("tests/test_a.py", "import pytest\n")
        with open(os.path.join(self.repo.root, "requirements.txt"), "wb") as handle:
            handle.write("pytest\nhypothesis\n".encode("utf-16"))
        facts = self.facts("python")
        for fact_ in (facts["libraries"]["property"], facts["commands"]["worker_flag"]):
            self.assert_fact(fact_, None, "unknown")
            self.assertEqual(fact_["source"], "requirements.txt is not a readable text file")

    def test_an_alias_of_unittest_gives_unittest(self):
        content = "import unittest as ut\n\n\nclass T(ut.TestCase):\n    pass\n"
        facts = self.python(("pyproject.toml", PYPROJECT), ("tests/test_a.py", content))
        self.assert_fact(facts["runner"]["name"], "unittest", "detected")

    def test_a_python_load_pattern_with_ext_is_valid(self):
        self.repo.put("setup.py", "")
        self.repo.write(helper.doc(helper.block(extra='\n[layout.python]\nkind_path_patterns = { load = "load/<stem>.<ext>" }\n')))
        rules, _, _ = helper.run_json(self.repo.root)
        self.assertEqual(rules["invalid_settings"], [])
        self.assertEqual(self.detect("load/price.js", "load/price.py")["roles"],
                         {"load/price.js": "test", "load/price.py": "product"})

    def test_the_test_paths_of_unittest_follow_its_pattern(self):
        facts = self.python(("pyproject.toml", PYPROJECT), ("src/testcart.py", UNITTEST_FILE))
        self.assert_fact(facts["layout"]["test_paths"], ["src"], "detected")

    def test_the_dependencies_of_setup_py_count(self):
        forms = (
            'from setuptools import setup\nsetup(tests_require=["pytest", "pytest-xdist"])\n',
            'import setuptools\nDEPS = ["pytest", "pytest-xdist"]\nsetuptools.setup(extras_require={"t": DEPS})\n',
        )
        for content in forms:
            with self.subTest(content):
                self.setUp()
                facts = self.python(("setup.py", content))
                self.assert_fact(facts["commands"]["test"], "pytest", "detected")
                self.assert_fact(facts["commands"]["worker_flag"], "-n", "default")

    def test_a_computed_dependency_of_setup_py_gives_unknown_facts(self):
        forms = (
            "from setuptools import setup\nsetup(install_requires=read())\n",
            'DEPS = []\nDEPS.append("pytest")\nsetup(install_requires=DEPS)\n',
            "setup(**kwargs)\n",
            "print 'python 2'\n",
        )
        for content in forms:
            with self.subTest(content):
                self.setUp()
                facts = self.python(("setup.py", content))
                why = "setup.py does not give its dependencies as literals"
                self.assertEqual(facts["runner"]["name"]["source"], why)
                self.assertEqual(facts["libraries"]["property"]["source"], why)

    def test_an_unreadable_dependency_list_never_gives_unittest(self):
        setup = 'DEV = ["pytest"]\nDEV.append("x")\nsetup(tests_require=DEV)\n'
        facts = self.python(("setup.py", setup), ("tests/test_a.py", UNITTEST_FILE))
        for fact_ in (facts["runner"]["name"], facts["commands"]["test"]):
            self.assert_fact(fact_, None, "unknown")

    def test_a_multi_line_import_of_test_case_gives_unittest(self):
        content = "from unittest import (\n    TestCase,\n)\n\n\nclass T(TestCase):\n    pass\n"
        facts = self.python(("pyproject.toml", PYPROJECT), ("tests/test_a.py", content))
        self.assert_fact(facts["runner"]["name"], "unittest", "detected")

    def test_package_manager_and_command(self):
        for lock, manager, command in (("uv.lock", "uv", "uv run pytest"),
                                       ("poetry.lock", "poetry", "poetry run pytest"), (None, None, "pytest")):
            with self.subTest(lock):
                self.setUp()
                self.repo.put("pyproject.toml", WITH_PYTEST)
                if lock:
                    self.repo.put(lock, "")
                facts = self.facts("python")
                self.assert_fact(facts["commands"]["test"], command, "detected")
                self.assert_fact(facts["runner"]["package_manager"], manager, "detected" if manager else "default")

    def test_xdist_gives_the_worker_flag(self):
        facts = self.python(("pyproject.toml", '[project]\ndependencies = ["pytest", "pytest_xdist[psutil]>=3"]\n'))
        self.assert_fact(facts["commands"]["worker_flag"], "-n", "default")
        self.setUp()
        facts = self.python(("pyproject.toml", WITH_PYTEST))
        self.assert_fact(facts["commands"]["worker_flag"], None, "default")

    def test_every_dependency_list_counts(self):
        lists = (
            ("pyproject.toml", '[project.optional-dependencies]\ntest = ["pytest"]\n'),
            ("pyproject.toml", '[tool.uv]\ndev-dependencies = ["pytest"]\n'),
            ("pyproject.toml", '[tool.poetry.group.dev.dependencies]\npytest = "^8"\n'),
            ("pyproject.toml", '[tool.poetry.dev-dependencies]\npytest = "^8"\n'),
            ("setup.cfg", "[options.extras_require]\ntest =\n    pytest\n"),
            ("requirements-dev.txt", "# tools\npytest==8.0\n"),
            ("test-requirements.txt", "pytest\n"),
            ("requirements/test.txt", "pytest\n"),
        )
        for name, content in lists:
            with self.subTest(content):
                self.setUp()
                self.repo.put("setup.py", "")
                self.repo.put(name, content)
                self.assert_fact(self.facts("python")["runner"]["name"], "pytest", "detected")

    def test_a_test_file_that_imports_pytest_gives_pytest(self):
        facts = self.python(("pyproject.toml", PYPROJECT), ("tests/test_a.py", "import pytest\n"))
        self.assert_fact(facts["runner"]["name"], "pytest", "detected")

    def test_unittest_only(self):
        facts = self.python(("pyproject.toml", PYPROJECT), ("tests/test_a.py", UNITTEST_FILE))
        self.assert_fact(facts["runner"]["name"], "unittest", "detected")
        self.assert_fact(facts["commands"]["test"], "python -m unittest", "detected")
        self.assert_fact(facts["commands"]["worker_flag"], None, "default")
        self.assert_fact(facts["layout"]["file_pattern"], ["test*.py"], "default")

    def test_the_runner_source_names_only_what_gave_the_runner(self):
        for files, source in (
            ((("tests/test_a.py", UNITTEST_FILE),), "unittest.TestCase in a test file"),
            ((("tests/test_a.py", "import pytest\n"),), "pytest import in a test file"),
            ((("pytest.ini", "[pytest]\n"), ("tests/test_a.py", UNITTEST_FILE)), "pytest config pytest.ini"),
            ((("pyproject.toml", WITH_PYTEST), ("tests/test_a.py", "import pytest\n")),
             "pytest dependency, pytest import in a test file"),
        ):
            with self.subTest(source):
                self.setUp()
                facts = self.python(("setup.py", ""), *files)
                self.assertEqual(facts["runner"]["name"]["source"], source)
                self.assertEqual(facts["commands"]["test"]["source"], source)

    def test_unittest_with_uv_has_the_prefix(self):
        facts = self.python(("pyproject.toml", PYPROJECT), ("uv.lock", ""), ("test_a.py", UNITTEST_FILE))
        self.assert_fact(facts["commands"]["test"], "uv run python -m unittest", "detected")

    def test_a_repo_with_both_is_a_pytest_repo(self):
        facts = self.python(("pyproject.toml", WITH_PYTEST), ("tests/test_a.py", UNITTEST_FILE))
        self.assert_fact(facts["runner"]["name"], "pytest", "detected")

    def test_neither_runner_is_unknown(self):
        facts = self.python(("pyproject.toml", PYPROJECT),
                            ("tests/test_a.py", "# import pytest\nX = 'unittest.TestCase'\n"))
        for name in ("test", "worker_flag", "changed"):
            self.assert_fact(facts["commands"][name], None, "unknown")
        self.assert_fact(facts["runner"]["name"], None, "unknown")

    def test_libraries_and_layout(self):
        facts = self.python(
            ("pyproject.toml", '[project]\ndependencies = ["pytest", "hypothesis", "syrupy", "pytest-asyncio", '
                               '"time-machine", "freezegun"]\n'),
            ("tests/test_a.py", ""), ("tests/conftest.py", ""), (".gitignore", "*.ambr\n"))
        library = facts["libraries"]
        self.assert_fact(library["property"], "hypothesis", "detected")
        self.assert_fact(library["snapshot"], "syrupy", "detected")
        self.assert_fact(library["async"], "pytest-asyncio", "detected")
        self.assert_fact(library["fakes"], ["freezegun", "time-machine"], "detected")
        self.assert_fact(library["commit_snapshots"], False, "detected")
        self.assert_fact(library["commit_regressions"], None, "default")
        self.assert_fact(facts["layout"]["test_paths"], ["tests"], "detected")
        self.assert_fact(facts["layout"]["setup_files"], ["tests/conftest.py"], "detected")


class PythonRolesTest(DetectCase):
    def roles(self, *paths):
        return self.detect(*paths)["roles"]

    def test_python_roles(self):
        self.repo.put("pyproject.toml", '[tool.pytest.ini_options]\npython_files = ["check_*.py", "spec/*_spec.py"]\n')
        self.repo.put("app/testing.py", "from unittest import TestCase\n")
        self.repo.put("app/testimony.py", "import os\n")
        self.repo.put("app/helpers.py", "import unittest\n")
        expected = {
            "conftest.py": "support", "setup.py": "support", "noxfile.py": "support",
            "app/testing.py": "test", "app/testimony.py": "product", "app/helpers.py": "product",
            "app/check_price.py": "test", "app/spec/price_spec.py": "test", "app/price.py": "product",
        }
        self.assertEqual(self.roles(*expected), expected)

    def test_python_files_counts_only_below_its_root(self):
        self.repo.put("svc/pytest.ini", "[pytest]\npython_files = check_*.py\n")
        self.repo.put("svc/setup.py", "")
        self.assertEqual(self.roles("svc/check_a.py", "other/check_a.py"),
                         {"svc/check_a.py": "test", "other/check_a.py": "product"})


if __name__ == "__main__":
    unittest.main()
