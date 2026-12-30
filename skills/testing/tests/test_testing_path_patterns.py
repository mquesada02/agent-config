"""`detected.path_patterns` of intake.py: the candidate patterns of the test files, with counts."""
import sys
import os
import unittest

import helper_testing_rules as helper

NEEDS_TOMLLIB = unittest.skipUnless(sys.version_info >= (3, 11), "the script needs tomllib (Python 3.11 or newer)")


@NEEDS_TOMLLIB
class PathPatternCase(unittest.TestCase):
    def setUp(self):
        self.repo = helper.Repo()
        self.addCleanup(self.repo.close)

    def put(self, *paths):
        for path in paths:
            self.repo.put(path)

    def detected(self, *files):
        _, detected, code = helper.run_json(self.repo.root, *files)
        self.assertEqual(code, 0)
        return detected

    def patterns(self, language):
        return [(item["pattern"], item["count"]) for item in self.detected()["path_patterns"][language]]

    def assert_each_detected(self, language, seed, cases):
        """In a new repo per case, the seed files and one test file give the one pattern."""
        for pattern, path in cases:
            with self.subTest(pattern):
                repo = helper.Repo()
                self.addCleanup(repo.close)
                for name, content in (*seed, (path, "")):
                    repo.put(name, content)
                _, detected, _ = helper.run_json(repo.root)
                self.assertEqual(detected["path_patterns"][language], [{"pattern": pattern, "count": 1}])


class TypeScriptTest(PathPatternCase):
    def setUp(self):
        super().setUp()
        self.repo.put("package.json", "{}")

    def test_each_candidate_is_detected(self):
        cases = (
            ("<dir>/<stem>.test.<ext>", "src/app/cart.test.ts"),
            ("<dir>/<stem>.spec.<ext>", "src/app/cart.spec.ts"),
            ("<dir>/__tests__/<stem>.test.<ext>", "src/app/__tests__/cart.test.ts"),
            ("tests/<subdir>/<stem>.test.<ext>", "tests/app/cart.test.ts"),
            ("tests/<subdir>/<stem>.spec.<ext>", "tests/app/cart.spec.ts"),
            ("test/<subdir>/<stem>.test.<ext>", "test/app/cart.test.ts"),
            ("test/<subdir>/<stem>.spec.<ext>", "test/app/cart.spec.ts"),
        )
        self.assert_each_detected("typescript", (("package.json", "{}"), ("src/app/cart.ts", "")), cases)

    def test_no_test_file_gives_an_empty_list(self):
        self.put("src/cart.ts")
        self.assertEqual(self.patterns("typescript"), [])

    def test_a_test_file_with_no_product_file_does_not_count(self):
        self.put("src/cart.ts", "src/other.test.ts")
        self.assertEqual(self.patterns("typescript"), [])

    def test_the_extension_is_that_of_the_product_file(self):
        self.put("src/view.tsx", "src/view.test.ts")
        self.assertEqual(self.patterns("typescript"), [])

    def test_two_patterns_the_highest_count_first(self):
        self.put("src/a.ts", "src/b.ts", "src/c.ts", "src/a.test.ts", "src/b.spec.ts", "src/c.spec.ts")
        self.assertEqual(self.patterns("typescript"),
                         [("<dir>/<stem>.spec.<ext>", 2), ("<dir>/<stem>.test.<ext>", 1)])

    def test_a_tie_keeps_the_order_of_the_candidates(self):
        self.put("src/a.ts", "src/b.ts", "tests/a.test.ts", "src/b.spec.ts")
        self.assertEqual(self.patterns("typescript"),
                         [("<dir>/<stem>.spec.<ext>", 1), ("tests/<subdir>/<stem>.test.<ext>", 1)])

    def test_three_patterns_with_counts(self):
        self.put(
            "src/a.ts", "src/b.ts", "src/c.ts", "src/d.ts", "src/e.ts", "src/f.ts",
            "test/a.spec.ts", "test/b.spec.ts", "test/c.spec.ts",
            "src/d.test.ts", "src/e.test.ts", "src/__tests__/f.test.ts",
        )
        self.assertEqual(self.patterns("typescript"), [
            ("test/<subdir>/<stem>.spec.<ext>", 3), ("<dir>/<stem>.test.<ext>", 2),
            ("<dir>/__tests__/<stem>.test.<ext>", 1),
        ])

    def test_paths_are_from_the_language_root(self):
        self.repo.put("web/package.json", "{}")
        self.repo.put("docs/agents/testing.md", helper.doc('[[languages]]\nname = "typescript"\nroot = "web"\n'))
        self.put("web/src/a.ts", "web/tests/a.test.ts")
        self.assertEqual(self.patterns("typescript"), [("tests/<subdir>/<stem>.test.<ext>", 1)])


class PythonTest(PathPatternCase):
    def setUp(self):
        super().setUp()
        self.repo.put("pyproject.toml", '[project]\nname = "app"\n')

    def test_each_candidate_is_detected(self):
        cases = (
            ("tests/test_<stem>.py", "tests/test_cart.py"),
            ("tests/<subdir>/test_<stem>.py", "tests/shop/test_cart.py"),
            ("tests/<stem>_test.py", "tests/cart_test.py"),
            ("<dir>/test_<stem>.py", "src/shop/test_cart.py"),
            ("<dir>/<stem>_test.py", "src/shop/cart_test.py"),
        )
        self.assert_each_detected("python", (("pyproject.toml", ""), ("src/shop/cart.py", "")), cases)

    def test_a_file_that_fits_two_candidates_counts_for_the_first(self):
        # src/cart.py has an empty <subdir>, so tests/test_cart.py fits the first two candidates.
        self.put("src/cart.py", "tests/test_cart.py")
        self.assertEqual(self.patterns("python"), [("tests/test_<stem>.py", 1)])


class RustTest(PathPatternCase):
    def setUp(self):
        super().setUp()
        self.repo.put("Cargo.toml", '[workspace]\nmembers = ["cart"]\n')
        self.repo.put("cart/Cargo.toml", '[package]\nname = "cart"\n')
        self.put("cart/src/lib.rs")

    def test_a_dangling_src_lib_rs_is_no_library(self):
        self.put("src/cart.rs", "tests/cart.rs")
        os.symlink("gone.rs", os.path.join(self.repo.root, "src", "lib.rs"))
        self.assertEqual(self.patterns("rust"), [])

    def test_each_candidate_is_detected(self):
        self.put("cart/src/price/total.rs", "cart/src/price/mod.rs", "cart/src/tax.rs", "cart/src/stock.rs")
        self.put("cart/tests/price_total.rs", "cart/tests/tax_test.rs", "cart/tests/test_stock.rs",
                 "cart/tests/price.rs")
        self.assertEqual(self.patterns("rust"), [
            ("<package>/tests/<stem>.rs", 2), ("<package>/tests/<stem>_test.rs", 1),
            ("<package>/tests/test_<stem>.rs", 1),
        ])

    def test_a_file_with_no_derived_path_has_no_stem(self):
        self.put("cart/src/main.rs", "cart/src/bin/tool.rs", "cart/src/common.rs",
                 "cart/tests/main.rs", "cart/tests/tool.rs", "cart/tests/bin_tool.rs", "cart/tests/common.rs")
        self.assertEqual(self.patterns("rust"), [])

    def test_an_existing_target_folder_does_not_stop_the_count(self):
        # Write derives no path when tests/<stem>/ exists. Detection counts files that exist.
        self.put("cart/src/tax.rs", "cart/tests/tax.rs", "cart/tests/tax/helpers.rs")
        self.assertEqual(self.patterns("rust"), [("<package>/tests/<stem>.rs", 1)])

    def test_a_crate_with_no_library_gives_no_stem(self):
        self.repo.put("cli/Cargo.toml", '[package]\nname = "cli"\n')
        self.put("cli/src/run.rs", "cli/tests/run.rs")
        self.assertEqual(self.patterns("rust"), [])


class ShapeTest(PathPatternCase):
    def test_a_repo_with_no_language_has_an_empty_table(self):
        self.assertEqual(self.detected()["path_patterns"], {})

    def test_the_patterns_are_no_fact(self):
        self.repo.put("package.json", "{}")
        self.assertNotIn("path_patterns", self.detected()["facts"]["typescript"])


class PatternBaseTest(PathPatternCase):
    """Edge case R5-C1: two languages each have an e2e-browser group. The base of the TypeScript
    pattern of the kind is the root of the first group of the kind with that language."""

    def test_the_base_is_the_root_of_the_group_of_the_language(self):
        self.repo.put("Cargo.toml", '[package]\nname = "app"\n')
        self.repo.put("web/package.json", "{}")
        self.repo.put("docs/agents/testing.md", helper.doc(
            '[[languages]]\nname = "rust"\nroot = "."\n\n[[languages]]\nname = "typescript"\nroot = "."\n\n'
            '[[groups]]\nname = "rust-browser"\nlanguage = "rust"\nsize = "large"\nkind = "e2e-browser"\n'
            'root = "e2e"\ncommand = "npx playwright test specs"\n\n'
            '[[groups]]\nname = "web-browser"\nlanguage = "typescript"\nsize = "large"\nkind = "e2e-browser"\n'
            'root = "web"\ncommand = "npx playwright test specs"\n\n'
            '[layout.typescript]\nkind_path_patterns = { e2e-browser = "flows/<stem>.flow.<ext>" }\n'))
        roles = self.detected("web/flows/cart.flow.ts", "e2e/flows/cart.flow.ts", "flows/cart.flow.ts")["roles"]
        self.assertEqual(roles, {
            "web/flows/cart.flow.ts": "test", "e2e/flows/cart.flow.ts": "product", "flows/cart.flow.ts": "product",
        })


if __name__ == "__main__":
    unittest.main()
