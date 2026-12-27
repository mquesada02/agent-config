"""Tests of the dead-link scan of `collect` (spec #1330, the row `dead-link`, 6.6, 7.1, 7.2, B16)."""
import json
import os
import subprocess
import sys
import unittest

from helper_postmortem import SCRIPT, PostmortemCase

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


    def test_a_link_in_angle_brackets(self):
        content = "[a](<docs/gone.md>) [b](<docs/gone file.md>) [c](<docs/real.md>)\n\n[ref]: <docs/gone two.md>\n"
        self.assertEqual(self.scan(content), ["docs/gone.md", "docs/gone file.md", "docs/gone two.md"])

    def test_a_link_with_a_line_number(self):
        content = "[a](gone.md:12) [b](docs/real.md:12) [c](docs/real.md:3-9) [t](tel:5551234)"
        self.assertEqual(self.scan(content), ["gone.md:12"])

    def test_an_indented_code_block_holds_no_link_and_no_span(self):
        content = ("text\n\n    [x](gone-1.md)\n    `docs/gone-2.md`\n\n    [y](gone-3.md)\n# head\n    [z](gone-4.md)\n\n"
                   "- item\n\n    [in a list](gone-5.md)\n\nparagraph\n    [continued](gone-6.md)\n")
        self.assertEqual(self.scan(content), ["gone-5.md", "gone-6.md"])


    def test_a_link_with_a_markdown_escape(self):
        self.write(os.path.join(self.main, "docs", "a_b.md"), "x")
        self.assertEqual(self.scan("[a](docs/a\\_b.md) [b](docs/no\\_b.md)"), ["docs/no_b.md"])

    def test_a_reference_definition_in_a_quote_or_a_list(self):
        content = "> [a]: gone-quoted.md\n\n- item\n\n    [b]: gone-listed.md\n\n- [c]: gone-item.md\n"
        self.assertEqual(self.scan(content), ["gone-quoted.md", "gone-listed.md", "gone-item.md"])


    def test_prose_after_a_label_is_no_reference_definition(self):
        content = ("[Note]: Always run tests first.\n\n- [TODO]: fix the thing\n\n- [ ]: nothing\n\n"
                   '[a]: gone-a.md "a title"\n[b]: gone-b.md\n')
        self.assertEqual(self.scan(content), ["gone-a.md", "gone-b.md"])

    def test_a_stray_backtick_stays_in_its_block(self):
        content = ("- use the ` key\n- see [a](gone-list.md)\n- and `x`\n\n"
                   "## The ` mark\nsee [b](gone-head.md) and `z`\n\n> the ` sign\n\n[c](gone-quote.md) `w`\n")
        self.assertEqual(self.scan(content), ["gone-list.md", "gone-head.md", "gone-quote.md"])

    def test_a_span_over_two_lines_of_one_paragraph(self):
        self.assertEqual(self.scan("see `docs/gone.sh\n--all` here"), ["docs/gone.sh"])

    def test_a_text_with_a_byte_order_mark(self):
        self.assertEqual(self.scan("\ufeff```bash\nls\n```\n[a](gone.md)\n"), ["gone.md"])

    def test_brackets_in_the_text_of_a_link(self):
        self.assertEqual(self.scan("[a [b [c]] d](gone-nested.md) and \\](no-link.md) and text](no-link-2.md"), ["gone-nested.md"])

    def test_a_raw_html_block_holds_no_link(self):
        content = "<pre>\n[a](gone-pre.md)\n</pre>\n<pre>[b](gone-one.md)</pre>\n\n[c](gone.md)\n"
        self.assertEqual(self.scan(content), ["gone.md"])


    def test_a_stray_backtick_does_not_keep_a_comment(self):
        self.assertEqual(self.scan("- use the ` key\n- <!-- [a](gone-comment.md) --> and `x`\n"), [])

    def test_a_raw_html_block_on_a_list_item_or_in_a_quote(self):
        content = "- <pre>\n  [a](gone-item.md)\n  </pre>\n\n> <pre>\n> [b](gone-quoted.md)\n\n[c](gone.md)\n"
        self.assertEqual(self.scan(content), ["gone.md"])

    def test_an_indented_code_line_opens_no_raw_html_block(self):
        self.assertEqual(self.scan("text\n\n    <pre>\n\n[c](gone.md)\n"), ["gone.md"])


    def test_a_fence_in_an_html_comment_is_no_fence(self):
        content = "<!--\n```bash\nnosuch1\n-->\n\nsee `./nope/x.py`\n<!--\n```bash\nnosuch2\n```\n-->\n\n[a](gone.md)\n"
        self.assertEqual(self.scan(content), ["./nope/x.py", "gone.md"])

    def test_a_comment_inside_a_paragraph(self):
        content = "text <!-- [a](gone-1.md)\n[b](gone-2.md) --> then [c](gone.md)\n\n`<!--` [d](gone-d.md) `-->`\n"
        self.assertEqual(self.scan(content), ["gone.md", "gone-d.md"])

    def test_a_stray_backtick_in_a_quoted_block(self):
        content = "> - a ` tick\n> - see `./nope/a.py`\n\n> # the ` char\n> see `./nope/b.py`\n"
        self.assertEqual(self.scan(content), ["./nope/a.py", "./nope/b.py"])

    def test_an_issue_number_is_no_heading(self):
        self.assertEqual(self.scan("#12 adds [the\nguide](gone-hash.md)\n"), ["gone-hash.md"])

    def test_indented_code_right_after_a_fence(self):
        content = "```\nx\n```\n    [x](nope-1.md)\n\n> ```\n> x\n> ```\n>     [x](nope-2.md)\n\n<pre>\n</pre>\n    [x](nope-3.md)\n"
        self.assertEqual(self.scan(content), [])


    def test_indented_code_after_a_list_has_ended(self):
        content = ("- item\n\n```sh\nls\n```\n\n    [x](gone-1.md)\n\n- item\n\n<!--\nc\n-->\n\n    [x](gone-2.md)\n\n"
                   "* * *\n\n    [x](gone-3.md)\n")
        self.assertEqual(self.scan(content), [])

    def test_indented_code_inside_a_list_item(self):
        self.assertEqual(self.scan("- item\n\n        [x](gone-1.md)\n\n-     [x](gone-2.md)\n"), [])

    def test_an_indented_fence_line_closes_no_fence(self):
        self.assertEqual(self.scan("```text\n    ```\n[x](gone.md)\n```\n"), [])

    def test_an_indented_line_of_a_paragraph_opens_no_fence(self):
        self.assertEqual(self.scan("text\n    ```\nmore [x](gone.md)\n"), ["gone.md"])

    def test_a_quoted_shell_block_in_a_list(self):
        content = "- > ```sh\n  > nosuch1\n  > ```\n\n- a\n  - b\n\n    > ```sh\n    > nosuch2\n    > ```\n"
        self.assertEqual(self.scan(content), ["nosuch1", "nosuch2"])

    def test_the_line_that_closes_a_comment_is_html(self):
        self.assertEqual(self.scan("<!--\n--> ```\n[x](gone.md)\n```\n"), ["gone.md"])

    def test_an_open_fence_of_a_list_item_ends_with_the_item(self):
        self.assertEqual(self.scan("- ```text\n  x\n\npara [x](gone.md)\n"), ["gone.md"])

    def test_a_file_name_that_the_parser_would_encode(self):
        for name in ("with space.md", "\u00e1\u00f1.md", "per%cent.md", "br[ack]et.md", "amp&.md"):
            self.track("docs/" + name, "x\n")
        content = ("[a](<docs/with space.md>) [b](docs/\u00e1\u00f1.md) [c](docs/per%25cent.md) [d](docs/br[ack]et.md) "
                   "[e](docs/amp&amp;.md) [f](docs/with%20space.md) [g](<docs/gone file.md>) [h](docs/g\u00f3ne.md)\n")
        self.assertEqual(self.scan(content), ["docs/gone file.md", "docs/g\u00f3ne.md"])

    def lines_of(self, content):
        self.track("notes.md", content)
        return {item["target"]: item["line"] for event in self.collect()["events"] if event["event"] == "dead-link"
                for item in event["targets"]}

    def test_the_line_of_a_plain_form_is_exact(self):
        """Spec section 12, "line of #1341". An earlier line of the block holds the same words."""
        self.track("package.json", json.dumps({"scripts": {}}))
        content = ("about gone-1.md and docs/gone.sh\n[a](gone-1.md) then npm run zz of prose\n`docs/gone.sh` and\n`npm run zz`\n\n"
                   "> quoted gone-2.md\n> [b](gone-2.md)\n\n- item gone-3.md\n  ![i](gone-3.md)\n\n"
                   "[a\\\\]: gone-4.md\n[c]: gone-5.md\n\n```sh\n# ./gone-6\n./gone-6\n```\n")
        self.assertEqual(self.lines_of(content), {"gone-1.md": 2, "docs/gone.sh": 3, "npm run zz": 4, "gone-2.md": 7, "gone-3.md": 10,
                                                  "gone-4.md": 12, "gone-5.md": 13, "./gone-6": 17})

    def test_the_line_of_a_form_over_two_lines_is_a_line_of_its_block(self):
        self.track("package.json", json.dumps({"scripts": {}}))
        content = ("one\n[x](\ngone-1.md) two `echo a\nnpm  run zz` and `docs/My\nGone.md`\nthree [y](docs/no&amp;2.md)\n\n"
                   "[a]:\n  gone-3.md\n\n[b\\\\]:\n  gone-4.md\n")
        blocks = {"gone-1.md": (1, 6), "npm run zz": (1, 6), "docs/My Gone.md": (1, 6), "docs/no&2.md": (1, 6), "gone-3.md": (8, 9),
                  "gone-4.md": (11, 12)}
        lines = self.lines_of(content)
        self.assertEqual(sorted(lines), sorted(blocks))
        for target, (first, last) in blocks.items():
            self.assertTrue(first <= lines[target] <= last, (target, lines[target]))

    def test_the_line_of_a_target_after_a_line_that_the_parser_strips(self):
        content = "\u00a0\n[l](gone-1.md)\n\n> \u3000\n> [l](gone-2.md)\n"
        self.assertEqual(self.lines_of(content), {"gone-1.md": 2, "gone-2.md": 5})

    def test_a_footnote_use_is_no_link(self):
        content = ("see this[^1] and [that][^2] and [^3][] ![i][^1]\n\n[^1]: Source.\n[^2]: Other.\n[^3]: More.\n\n"
                   "[x](gone.md) [^4](inline.md)\n")
        self.assertEqual(self.scan(content), ["gone.md", "inline.md"])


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


    def test_a_path_with_a_space_is_one_target(self):
        self.write(os.path.join(self.main, "docs", "My Real.md"), "x")
        content = "`docs/My Gone.md` `docs/My Other.md` `docs/My Dir/gone.md` `docs/My Real.md` `docs/My Real.md:4`"
        self.assertEqual(self.scan(content), ["docs/My Gone.md", "docs/My Other.md", "docs/My Dir/gone.md"])

    def test_a_path_whose_text_up_to_a_space_names_a_folder_or_has_no_slash(self):
        for name in ("My Dir/real.md", "docs/My Old/real.md", "docs/My/x.md", "docs/run", "tool"):
            self.write(os.path.join(self.main, name), "x")
        content = ("`My Dir/gone.md` `My Dir/real.md` `My Dir/gone-2.md:4` `docs/My Old/gone.md` `docs/My Old/real.md` "
                   "`docs/run out.json` `tool docs/real.md`")
        self.assertEqual(self.scan(content), ["My Dir/gone.md", "My Dir/gone-2.md:4", "docs/My Old/gone.md"])

    def test_a_path_with_a_place_in_the_file_is_no_dead_target(self):
        places = (":3,5", ":12,30", ":L12", ":L3-L9", ":12:4", ":redact")
        content = " ".join(f"`docs/real.md{place}` [x](docs/real.md{place})" for place in places)
        self.assertEqual(self.scan(content + " `docs/gone.py:redact` [y](docs/gone.py:L12)"),
                         ["docs/gone.py:redact", "docs/gone.py:L12"])

    def test_an_option_at_any_place_makes_a_span_a_command(self):
        os.makedirs(os.path.join(self.main, "tools"))
        content = "`tools/run sub --x out.md` `tools/run2 sub --out=dist/`"
        self.assertEqual(self.scan(content), ["tools/run", "tools/run2"])

    def test_a_command_with_arguments_names_only_its_path(self):
        content = "`docs/gone.sh notes.md` `docs/gone-tool --out notes.md` `docs/gone-run <file.md>` `docs/gone-cmd now`"
        self.assertEqual(self.scan(content), ["docs/gone.sh", "docs/gone-tool", "docs/gone-run", "docs/gone-cmd"])


class LongNameTest(TextCase):
    def test_a_name_over_the_limit_of_the_file_system_is_missing(self):
        name = "docs/" + "y" * 300
        content = f"`{name}.md` [a]({name}-2.md)\n\n```sh\n./{name}.sh\n```\n"
        self.assertEqual(self.scan(content), [f"{name}.md", f"{name}-2.md", f"./{name}.sh"])

    def test_a_whole_path_over_the_limit_with_short_names_is_not_known_to_be_missing(self):
        self.assertEqual(self.scan("`docs/" + "abcdefghi/" * 500 + "x.md`\n"), [])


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

    def test_a_dollar_quote_in_a_heredoc_hides_no_later_line(self):
        for body in ("the price in $'", "it's here\ngrep 'x$'"):
            with self.subTest(body=body):
                self.assertEqual(self.block(f"cat <<EOF\n{body}\nEOF\nnosuch1 'x'\nnosuch2"), ["nosuch1", "nosuch2"])

    def test_forms_outside_the_list_end_no_run_and_hide_no_plain_block(self):
        """Spec section 12, "text forms of #1341"."""
        odd = ("echo \"a\nb\"\necho $'a\nb'\ncat <<<\"x\ncoproc { x; }\necho $(\n`\n((\ncase x in\n"
               "function f() { echo '\n<<\n")
        content = f"```sh\nnosuch1\n```\n\n```sh\n{odd}```\n\n`a 'b` `$(` `<<x`\n\n```sh\nnosuch2\n```\n"
        found = self.scan(content)
        for target in ("nosuch1", "nosuch2"):
            self.assertIn(target, found)

    def test_a_hash_inside_a_word_starts_no_comment(self):
        self.track("package.json", json.dumps({"scripts": {"test#unit": "x", "gone": "x"}}))
        self.write(os.path.join(self.main, "run#2.sh"), "x")
        body = ("npm run test#unit\n./run#2.sh a\nnpm run gone#1 # npm run no-1\nnosuch1;# npm run no-2\n"
                "echo '# x' && npm run no-3")
        self.assertEqual(self.block(body), ["npm run gone#1", "nosuch1", "npm run no-3"])

    def test_a_line_before_a_continuation_keeps_its_quotes(self):
        self.track("package.json", json.dumps({"scripts": {"build": "x"}}))
        self.write(os.path.join(self.main, "My Tool.sh"), "x")
        body = ('npm run "build" \\\n  --x\ngit commit -m "then npm run build" \\\n  --x\n./My\\ Tool.sh --x \\\n  y\n'
                'npm run "no-1" \\\n  --x')
        self.assertEqual(self.block(body), ["npm run no-1"])

    def test_a_quoted_arithmetic_opening_hides_no_heredoc(self):
        for head in ("grep '((' <<EOF", 'grep -F "((" <<EOF', "ls 'let' '((' <<EOF"):
            with self.subTest(head=head):
                self.assertEqual(self.block(f"{head}\nbody_a\nEOF\nnosuch1"), ["nosuch1"])
        self.assertEqual(self.block('echo "$((1<<n))"\nnosuch2\n(( "1" << 2 ))\nnosuch3'), ["nosuch2", "nosuch3"])

    def test_a_heredoc_in_an_indented_block(self):
        self.assertEqual(self.scan("- step\n\n    ```sh\n    cat <<EOF\n    nosuch1\n    EOF\n    nosuch2\n    ```\n"), ["nosuch2"])

    def test_placeholders_urls_and_words_that_are_no_command(self):
        body = ("<command> --all\n$TOOL x\n{a,b}\n*.sh\nhttps://example.invalid/x\nNAME=value\nstart)\nnosuch_function() {\n}\n;;")
        self.assertEqual(self.block(body), [])

    def test_a_block_with_prompts_checks_only_the_prompt_lines(self):
        self.assertEqual(self.block("$ nosuchprogram\nsome output it's here\n$ git status", "console"), ["nosuchprogram"])


    def test_a_block_inside_a_quote(self):
        content = "> ```sh\n> nosuch1\n> cat <<EOF\n> nosuch2\n> EOF\n> ```\n> > ~~~bash\n> > nosuch3\n\n```sh\nnosuch4\n```\n"
        self.assertEqual(self.scan(content), ["nosuch1", "nosuch3", "nosuch4"])

    def test_a_block_with_no_end(self):
        self.assertEqual(self.scan("```sh\nnosuch1\nnosuch2"), ["nosuch1", "nosuch2"])

    def test_a_prompt_line_of_a_heredoc_is_no_command(self):
        self.assertEqual(self.block("cat > x <<EOF\n$ gone-in-heredoc\nEOF\ngone-real-command"), ["gone-real-command"])

    def test_prompts_with_a_heredoc(self):
        body = "$ cat <<EOF\n> nosuch1\n> EOF\n$ nosuch2\n$ cat <<END\nnosuch3\nEND\n$ nosuch4"
        self.assertEqual(self.block(body, "console"), ["nosuch2", "nosuch4"])


    def test_a_block_that_opens_on_the_line_of_a_list_item(self):
        content = "- ```sh\n  nosuch-in-list\n  ```\n\n1. ```python\n   [x](gone-code.md)\n   ```\n\nsee [y](gone-after.md)\n"
        self.assertEqual(self.scan(content), ["nosuch-in-list", "gone-after.md"])

    def test_a_case_pattern_is_no_command(self):
        body = ('case $1 in\nstart|stop) echo x ;;\n-h | --help) echo ;;\n(one|two) echo ;;\n"a b"|c) echo ;;\nesac\n'
                "nosuch-after")
        self.assertEqual(self.block(body), ["nosuch-after"])

    def test_a_function_definition_with_a_space(self):
        self.assertEqual(self.block("nosuch_function () {\n}\nother_function ( )\n{\n}"), [])

    def test_the_lines_of_an_array(self):
        body = "items=(\n  one\n  'two)'  # )\n  three\n)\nexport A=(\n  x-elem )\n(\n  nosuch-in-subshell\n)\nnosuch-after"
        self.assertEqual(self.block(body), ["nosuch-in-subshell", "nosuch-after"])

    def test_a_quoted_command_before_an_operator(self):
        self.write(os.path.join(self.main, "docs", "a_b.md"), "x")
        body = "'./docs/a_b.md'; true\n\"./docs/a_b.md\"|true\n\"/bin/sh\"; echo\n'./gone.sh'; true\n\"./gone two.sh\">log"
        self.assertEqual(self.block(body), ["./gone.sh", "./gone two.sh"])

    def test_a_line_after_a_trailing_operator(self):
        body = "[[ -f x &&\n -d y ]]\ntrue ||\n  nosuch1\ntrue |  # why\n  nosuch2\n# a &&\nnosuch3"
        self.assertEqual(self.block(body), ["nosuch3"])


    def test_an_operator_in_a_comment_continues_no_line(self):
        self.assertEqual(self.block("ls # a ||\nnosuch1\nls # table |\nnosuch2\nls # a \\\nnosuch3"),
                         ["nosuch1", "nosuch2", "nosuch3"])

    def test_an_arithmetic_shift_is_no_heredoc(self):
        body = "echo $((1<<2))\nnosuch1\n((x = 1<<n))\nnosuch2\nlet x=1<<n\nnosuch3"
        self.assertEqual(self.block(body), ["nosuch1", "nosuch2", "nosuch3"])

    def test_a_line_that_starts_with_a_redirection_or_a_substitution(self):
        self.assertEqual(self.block("2>/dev/null ls\n&>log ls\n`which ls` -l\n$(which ls) -l"), [])

    def test_a_subshell_of_one_word(self):
        self.assertEqual(self.block("(nosuch1)\n(nosuch2 --x)\ncase $1 in\n(one) echo ;;\nesac\n(nosuch3)"),
                         ["nosuch1", "nosuch2", "nosuch3"])

    def test_a_placeholder_inside_a_word(self):
        self.track("package.json", json.dumps({"scripts": {}}))
        self.assertEqual(self.block("scripts/run-<name>.sh\nnpm run build:<env>\nnpm run gone-<x>"), [])


    def test_a_heredoc_after_a_let_command_is_still_a_heredoc(self):
        self.assertEqual(self.block("let x=1; cat <<EOF\nnosuch1\nEOF\nnosuch2"), ["nosuch2"])

    def test_the_word_case_as_an_argument_opens_no_case(self):
        self.assertEqual(self.block("echo case\n(nosuch1)\nif true; then case $1 in\n(one) echo ;;\nesac; fi\n(nosuch2)"),
                         ["nosuch1", "nosuch2"])


    def test_an_ansi_c_string_with_an_escaped_quote_is_closed(self):
        self.assertEqual(self.block("echo $'it\\'s'\nnosuch1\necho \"a $' b\"\nnosuch2\n# don't $'\nnosuch3"),
                         ["nosuch1", "nosuch2", "nosuch3"])


    def test_a_command_word_with_a_nul_ends_no_run(self):
        self.assertEqual(len(self.block("~a\x00 x\nnosuch1")), 2)


class ScriptTest(TextCase):
    def test_the_script_name_of_each_package_manager(self):
        self.track("web/package.json", json.dumps({"scripts": {"build": "x", "test": "y"}}))
        content = ("`npm run build` `npm run gone-1` `npm run <name>`\n\n```sh\ncd . && pnpm run gone-2 -- --all\n"
                   "cd web && yarn run test\nnpm run --silent gone-3;\nnpm run -w web build\ncd . && yarn run gone-6\nnpm run --workspace web build\n"
                   "npm run --prefix web build\n# npm run gone-4\n```\n\nnpm run gone-5")
        self.assertEqual(self.scan(content), ["npm run gone-1", "pnpm run gone-2", "npm run gone-3", "yarn run gone-6"])

    def test_an_untracked_package_json_does_not_count(self):
        self.write(os.path.join(self.main, "package.json"), json.dumps({"scripts": {"build": "x"}}))
        self.assertEqual(self.scan("`npm run build`"), ["npm run build"])

    def test_a_package_json_that_cannot_be_read_gives_no_dead_script(self):
        self.track("package.json", "not json")
        self.assertEqual(self.scan("`npm run build`"), [])
        self.assertIn("package.json", json.dumps(self.output["unavailable"]))


    def test_no_script_is_missing_when_git_cannot_list_the_files(self):
        self.track("package.json", json.dumps({"scripts": {"build": "x"}}))
        self.write(os.path.join(self.memory, "note.md"), "`npm run build`")
        self.write(os.path.join(self.main, ".git", "index"), "broken")
        self.assertEqual(self.dead(self.collect()), {})
        self.assertIn("git cannot list", json.dumps(self.output["unavailable"]))


    def test_a_script_name_before_a_redirection(self):
        self.track("package.json", json.dumps({"scripts": {"build": "x"}}))
        self.assertEqual(self.scan("```sh\nnpm run gone>log\nnpm run build>log\nnpm run gone2 2>&1\n```\n"),
                         ["npm run gone", "npm run gone2"])


    def test_a_package_json_with_a_byte_order_mark(self):
        self.track("package.json", "\ufeff" + json.dumps({"scripts": {"build": "x"}}))
        self.assertEqual(self.scan("```sh\nnpm run build\nnpm run gone\n```\n"), ["npm run gone"])


    def test_a_long_run_of_line_numbers_ends_in_time(self):
        target = "/tmp/nosuch-b" + ":1" * 40 + "x"
        self.assertEqual(self.scan(f"`{target}`\n"), [target])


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
        for folder in ("tests", "evals", "fixtures"):
            self.track(f"b/{folder}/sub/deep.md", "[a](gone.md)")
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

    def test_the_sample_holds_the_text_of_each_dead_line(self):
        self.track("notes.md", "one\n  run [a](gone.md) now  \n")
        data = self.collect()
        self.assertEqual(data["events"][0]["targets"], [{"target": "gone.md", "line": 2, "source": "run [a](gone.md) now"}])
        with open(os.path.join(os.path.dirname(self.output["run_data"]), data["groups"][0]["batch"])) as handle:
            self.assertIn("line 2, dead: gone.md: run [a](gone.md) now", handle.read())

    def test_no_line_of_a_private_key_reaches_a_file(self):
        body = ["MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSj", "Xy7secretBODYtwoQ9"]
        block = "\n".join(["-----BEGIN PRIVATE KEY-----", *body, "-----END PRIVATE KEY-----"])
        self.track("notes.md", f"```sh\n{block}\ngone-cmd\n```\n")
        data = self.collect()
        folder = os.path.dirname(self.output["run_data"])
        for name in os.listdir(folder):
            with open(os.path.join(folder, name)) as handle:
                content = handle.read()
            for line in body:
                self.assertNotIn(line, content, name)
        self.assertIn("gone-cmd", json.dumps(data["events"]))

    def test_no_line_of_a_secret_block_value_reaches_a_file(self):
        self.track("notes.md", "```sh\npassword: |\n  Xy7secretBODYtwoQ9\n```\n")
        self.assertNotIn("Xy7secretBODY", json.dumps(self.collect()))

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


class NoParserTest(TextCase):
    """Spec section 12, "parser of #1341": the package `markdown_it` cannot be loaded."""

    def script(self, *arguments, env=None):
        wrapper = self.write(os.path.join(self.root, "no_parser.py"),
                             "import os, runpy, sys\nsys.modules['markdown_it'] = None\nscript = sys.argv.pop(1)\n"
                             "sys.path.insert(0, os.path.dirname(script))\nsys.argv[0] = script\nrunpy.run_path(script, run_name='__main__')\n")
        return subprocess.run([sys.executable, "-I", wrapper, SCRIPT, *arguments], env={**self.env, **(env or {})}, capture_output=True,
                              text=True, timeout=120, cwd=self.root)

    def test_collect_goes_on_without_dead_links_and_the_other_commands_work(self):
        self.track("notes.md", "[x](gone.md)\n")
        data = self.collect()
        self.assertEqual(self.dead(data), {})
        reasons = [entry["reason"] for entry in data["unavailable"] if entry["source"] == "dead-link scan"]
        self.assertEqual(len(reasons), 1)
        self.assertIn("markdown_it", reasons[0])
        folder = os.path.dirname(self.output["run_data"])
        texts = self.script("texts", "--repo", self.main, "--out", folder)
        self.assertEqual(texts.returncode, 0, texts.stderr)
        answer = self.write(os.path.join(self.root, "answer.json"), "[]")
        batch = self.write(os.path.join(folder, "run.json"), json.dumps({**data, "batches": ["b"]}))
        self.write(os.path.join(os.path.dirname(batch), "b"), "batch\n")
        check = self.script("check", "--repo", self.main, "--out", folder, "--batch", "b", "--answer", answer)
        self.assertEqual(check.returncode, 0, check.stderr)
        status = self.script("status", "--repo", self.main)
        self.assertEqual(status.returncode, 0, status.stderr)
