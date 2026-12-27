"""Tests of the dead-link scan of `collect` (spec #1330, the row `dead-link`, 6.6, 7.1, 7.2, B16)."""
import json
import os
import unittest

from helper_postmortem import PostmortemCase

PLACEHOLDERS = ("docs/<name>.md", "docs/>x", "docs/*.md", "docs/$NAME.md", "docs/{a,b}.md")


class TextCase(PostmortemCase):
    def setUp(self):
        super().setUp()
        self.memory = os.path.join(os.path.dirname(self.state_folder), "memory")
        self.write(os.path.join(self.main, "docs", "real.md"), "real\n")

    def track(self, relative, content, repo=None):
        repo = repo or self.main
        path = self.write(os.path.join(repo, relative), content)
        self.git(repo, "add", "-f", relative)
        return path

    def dead(self, data):
        """{path of the text: [its dead targets]}"""
        return {event["text"]: [item["target"] for item in event["targets"]] for event in data["events"] if event["event"] == "dead-link"}

    def scan(self, content, relative="notes.md"):
        """The dead targets of one tracked text."""
        path = self.track(relative, content)
        return self.dead(self.collect()).get(path, [])


class LinkTest(TextCase):
    def test_a_relative_link_that_does_not_exist(self):
        content = ("[a](docs/gone.md) ![b](img/gone.png) [c](docs/real.md#part) [d](docs/real.md \"title\")\n\n"
                   "[ref]: other/gone.md\n[web]: https://example.invalid/x\n")
        self.assertEqual(self.scan(content), ["docs/gone.md", "img/gone.png", "other/gone.md"])

    def test_a_link_resolves_from_the_folder_of_the_text(self):
        self.assertEqual(self.scan("[a](real.md) [b](../docs/real.md) [c](../gone.md)", "docs/index.md"), ["../gone.md"])

    def test_a_link_with_percent_signs_names_the_decoded_file(self):
        self.write(os.path.join(self.main, "docs", "two words.md"), "x\n")
        self.assertEqual(self.scan("[a](docs/two%20words.md)"), [])

    def test_near_misses_of_a_link(self):
        content = ("[u](https://example.invalid/gone.md) [m](mailto:a@b.invalid) [p](/gone/page) [h](#part) [[memory-link]]\n"
                   "`[code](gone-1.md)` <!-- [comment](gone-2.md) -->\n\n```text\n[fence](gone-3.md)\n```\n"
                   + "".join(f"[x]({target}) " for target in PLACEHOLDERS))
        self.assertEqual(self.scan(content), [])


class SpanTest(TextCase):
    def test_an_absolute_path_and_a_home_path(self):
        content = f"`{self.root}/gone.txt` `~/gone.txt` `{self.main}/docs/real.md` `~/here.txt`"
        self.write(os.path.join(self.home, "here.txt"), "x")
        self.assertEqual(self.scan(content), [f"{self.root}/gone.txt", "~/gone.txt"])

    def test_a_path_whose_first_part_exists_in_the_root_or_in_the_folder_of_the_text(self):
        self.write(os.path.join(self.main, "docs", "sub", "near.md"), "x")
        content = "`docs/gone.md` `sub/gone.md` `sub/near.md` `docs/real.md` `and/or` `origin/main`"
        self.assertEqual(self.scan(content, "docs/index.md"), ["docs/gone.md", "sub/gone.md"])

    def test_a_line_number_after_a_path(self):
        self.assertEqual(self.scan("`docs/real.md:12` `docs/real.md:3-9` `docs/real.md#part` `docs/gone.py:12`"), ["docs/gone.py:12"])

    def test_a_command_in_a_span_is_checked_only_when_it_has_the_form_of_a_path(self):
        self.assertEqual(self.scan("`nosuchprogram --all` `docs/gone.sh --all` `docs/real.md --all`"), ["docs/gone.sh"])

    def test_a_slash_command_or_a_url_path_is_no_dead_target(self):
        """B16."""
        content = f"`/nosuchsql setup` `/nosuchfeatures/queries` `/nosuchsql` `{self.root}/gone`"
        self.assertEqual(self.scan(content), [f"{self.root}/gone"])

    def test_near_misses_of_a_span(self):
        content = "`https://example.invalid/docs/gone` `[[docs/gone]]` " + " ".join(f"`{target}`" for target in PLACEHOLDERS)
        self.assertEqual(self.scan(content), [])

    def test_a_span_inside_the_text_of_a_link(self):
        self.assertEqual(self.scan("[see `docs/gone.md`](docs/real.md)"), ["docs/gone.md"])


class FenceTest(TextCase):
    def block(self, body, language="sh"):
        return self.scan(f"```{language}\n{body}\n```\n")

    def test_the_first_word_of_a_line_of_each_shell_language(self):
        for language in ("sh", "bash", "console"):
            with self.subTest(language=language):
                self.assertEqual(self.block("nosuchprogram --all", language), ["nosuchprogram"])

    def test_a_block_of_another_language_is_not_checked(self):
        self.assertEqual(self.block("nosuchprogram", "python"), [])

    def test_each_form_of_an_existing_command(self):
        self.write(os.path.join(self.main, "run.sh"), "x")
        body = ("if true; then\nfi\ncd docs\nexport A\n[[ -f x ]]\n[ -f x ]\n! true\ngit status\n./run.sh\ndocs/real.md\n"
                "~\n/bin/sh -c x\n'./run.sh' now\n(cd docs && ls)\n    echo;")
        self.assertEqual(self.block(body), [])

    def test_a_path_command_that_does_not_exist(self):
        self.assertEqual(self.block("./gone.sh\n~/gone.sh\n'/no/such tool' x"), ["./gone.sh", "~/gone.sh", "/no/such tool"])

    def test_comment_lines_and_continuation_lines(self):
        body = ("# nosuch1\n  # nosuch2 \\\ngit status \\\n  nosuch3\ngit commit -m 'first\nnosuch4 second'\n"
                "git commit -m \"first\nnosuch5\"\ngit log\n  | nosuch6")
        self.assertEqual(self.block(body), [])

    def test_the_line_after_a_comment_with_a_backslash_is_checked(self):
        self.assertEqual(self.block("# a \\\nnosuchprogram"), ["nosuchprogram"])

    def test_the_lines_of_a_heredoc(self):
        self.assertEqual(self.block("cat <<EOF\nnosuch1\nEOF\ncat <<-'END'\n\tnosuch2\n\tEND\nnosuch3"), ["nosuch3"])
        self.assertEqual(self.block("cat <<EOF\nnosuch4"), [])

    def test_a_heredoc_in_an_indented_block(self):
        self.assertEqual(self.scan("- step\n\n    ```sh\n    cat <<EOF\n    nosuch1\n    EOF\n    nosuch2\n    ```\n"), ["nosuch2"])

    def test_placeholders_urls_and_words_that_are_no_command(self):
        body = ("<command> --all\n$TOOL x\n{a,b}\n*.sh\nhttps://example.invalid/x\nNAME=value\nstart)\nnosuch_function() {\n}\n;;")
        self.assertEqual(self.block(body), [])

    def test_a_block_with_prompts_checks_only_the_prompt_lines(self):
        self.assertEqual(self.block("$ nosuchprogram\nsome output it's here\n$ git status", "console"), ["nosuchprogram"])


class ScriptTest(TextCase):
    def test_the_script_name_of_each_package_manager(self):
        self.track("web/package.json", json.dumps({"scripts": {"build": "x", "test": "y"}}))
        content = ("`npm run build` `npm run gone-1` `npm run <name>`\n\n```sh\npnpm run gone-2 -- --all\n"
                   "cd web && yarn run test\nnpm run --silent gone-3;\nnpm run -w web build\n# npm run gone-4\n```\n\nnpm run gone-5")
        self.assertEqual(self.scan(content), ["npm run gone-1", "pnpm run gone-2", "npm run gone-3"])

    def test_an_untracked_package_json_does_not_count(self):
        self.write(os.path.join(self.main, "package.json"), json.dumps({"scripts": {"build": "x"}}))
        self.assertEqual(self.scan("`npm run build`"), ["npm run build"])

    def test_a_package_json_that_cannot_be_read_gives_no_dead_script(self):
        self.track("package.json", "not json")
        self.assertEqual(self.scan("`npm run build`"), [])
        self.assertIn("package.json", json.dumps(self.output["unavailable"]))


class ScanScopeTest(TextCase):
    def test_the_texts_of_the_repo_that_are_scanned(self):
        memory = self.write(os.path.join(self.memory, "note.md"), "`docs/gone.md`")
        tracked = self.track("README.md", "[a](gone.md)")
        skill = self.write(os.path.join(self.main, ".claude", "skills", "x", "SKILL.md"), "`docs/gone.md`")
        self.write(os.path.join(self.main, "untracked.md"), "[a](gone.md)")
        self.write(os.path.join(self.config, "skills", "u", "SKILL.md"), "`docs/gone.md`")
        self.write(os.path.join(self.config, "CLAUDE.md"), "[a](gone.md)")
        self.assertEqual(sorted(self.dead(self.collect())), sorted([memory, tracked, skill]))

    def test_the_folders_tests_evals_and_fixtures_are_left_out(self):
        for folder in ("tests", "evals", "fixtures"):
            self.track(f"a/{folder}/x.md", "[a](gone.md)")
            self.write(os.path.join(self.main, ".claude", "skills", "x", folder, "y.md"), "[a](gone.md)")
            self.write(os.path.join(self.memory, folder, "z.md"), "[a](gone.md)")
        named = self.track("a/tests.md", "[a](gone.md)")
        self.assertEqual(list(self.dead(self.collect())), [named])

    def test_one_text_with_its_dead_targets_is_one_event(self):
        first = self.track("first.md", "[a](gone.md)\ntext\n`docs/gone.md` and [b](gone.md)\n")
        second = self.track("second.md", "[a](gone.md)")
        data = self.collect()
        events = {event["text"]: event for event in data["events"]}
        self.assertEqual(len(data["events"]), 2)
        self.assertEqual([(item["target"], item["line"]) for item in events[first]["targets"]], [("gone.md", 1), ("docs/gone.md", 3)])
        self.assertIsNone(events[first]["minutes"])
        self.assertEqual({group["label"] for group in data["groups"]}, {first, second})

    def test_a_label_is_the_whole_path_of_the_text(self):
        folder = "a-long-folder-name-for-the-label/" * 3
        first = self.track(folder + "first-7.md", "[a](gone.md)")
        second = self.track(folder + "second-7.md", "[a](gone.md)")
        self.assertEqual({group["label"] for group in self.collect()["groups"]}, {first, second})

    def test_the_sample_holds_the_path_and_the_line_of_each_dead_target_masked(self):
        secret = "ghp_" + "a1B2" * 9
        path = self.track("notes.md", f"one\nrun [a](gone.md) with token={secret}\n")
        data = self.collect()
        with open(os.path.join(os.path.dirname(self.output["run_data"]), data["groups"][0]["batch"])) as handle:
            batch = handle.read()
        for wanted in (path, "line 2", "gone.md"):
            self.assertIn(wanted, batch)
        self.assertNotIn(secret, batch)
        self.assertNotIn(secret, json.dumps(data))

    @unittest.skipIf(os.geteuid() == 0, "root reads every file")
    def test_a_text_that_cannot_be_read_is_named(self):
        path = self.track("locked.md", "[a](gone.md)")
        os.chmod(path, 0)
        self.addCleanup(os.chmod, path, 0o600)
        self.assertEqual(self.dead(self.collect()), {})
        self.assertIn("locked.md", json.dumps(self.output["unavailable"]))


class ConfigRepoTest(TextCase):
    def setUp(self):
        super().setUp()
        self.init_repo(self.config, "https://github.com/acme-org/agent-config.git")
        self.rules = self.track("CLAUDE.md", "[a](gone.md)", self.config)
        self.skill = self.write(os.path.join(self.config, "skills", "u", "SKILL.md"), "`~/gone.md`")

    def test_a_run_on_the_config_repo_scans_the_global_rules_and_the_skills(self):
        self.assertEqual(sorted(self.dead(self.collect(repo=self.config))), sorted([self.rules, self.skill]))

    def test_a_run_on_another_repo_scans_neither(self):
        self.assertEqual(self.dead(self.collect()), {})


if __name__ == "__main__":
    unittest.main()
