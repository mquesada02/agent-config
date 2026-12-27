"""Tests of the texts in scope, the used texts and the command `texts` (spec #1330, 1.6, 7.3, 7.5, 11.8)."""
import json
import os
import unittest

from helper_postmortem import PostmortemCase, message, result, typed, use

LIMIT = 60 * 1024


class UsedCase(PostmortemCase):
    def setUp(self):
        super().setUp()
        self.memory = os.path.join(os.path.dirname(self.state_folder), "memory")
        self.user_skill = self.write(os.path.join(self.config, "skills", "u", "SKILL.md"), "user skill\n")
        self.repo_skill = self.write(os.path.join(self.main, ".claude", "skills", "r", "SKILL.md"), "repo skill\n")

    def rows(self, *rows, cwd=None):
        rows = [typed(0, "start", cwd=cwd or self.main), *rows]
        self.session("s1", rows)

    def used(self, *rows, cwd=None, **options):
        self.rows(*rows, cwd=cwd)
        return self.collect(**options)["used_texts"]

    def read(self, path, **options):
        return [use(10, "r1", "Read", {"file_path": path}), result(11, "r1", **options)]

    def attachment(self, **content):
        return {"type": "attachment", "timestamp": message(5, "user", "")["timestamp"], "attachment": content}


class LoadingRowTest(UsedCase):
    def test_a_successful_read_call(self):
        path = self.track("docs/a.md")
        self.assertEqual(self.used(*self.read(path)), [path])

    def test_a_read_call_that_failed_or_was_denied_loads_nothing(self):
        path = self.track("docs/a.md")
        self.assertEqual(self.used(*self.read(path, error=True)), [])
        self.assertEqual(self.used(use(10, "r1", "Read", {"file_path": path}), result(11, "r1", toolDenialKind="user-rejected")), [])

    def test_an_instructions_attachment(self):
        first, second = self.track("CLAUDE.md"), self.write(os.path.join(self.memory, "MEMORY.md"), "m\n")
        files = [{"path": path, "content": "x", "type": "Project"} for path in (first, second)]
        self.assertEqual(sorted(self.used(self.attachment(type="instructions", files=files))), sorted([first, second]))

    def test_a_file_attachment(self):
        path = self.track("docs/a.md")
        self.assertEqual(self.used(self.attachment(type="file", filename=path, content={}, displayPath="a.md")), [path])

    def test_an_invoked_skills_attachment(self):
        skills = [{"name": "u", "path": "userSettings:u", "content": "x"}, {"name": "r", "path": "projectSettings:r", "content": "x"},
                  {"name": "p:u", "path": "plugin:p:u", "content": "x"}, {"name": "u", "path": "bundled:u", "content": "x"}]
        self.assertEqual(sorted(self.used(self.attachment(type="invoked_skills", skills=skills))),
                         sorted([self.user_skill, self.repo_skill]))

    def test_the_source_of_an_invoked_skill_says_where_it_is(self):
        self.write(os.path.join(self.main, ".claude", "skills", "u", "SKILL.md"), "same name\n")
        skills = [{"name": "u", "path": "userSettings:u", "content": "x"}]
        self.assertEqual(self.used(self.attachment(type="invoked_skills", skills=skills)), [self.user_skill])

    def test_a_skill_call_is_looked_up_in_the_repo_first(self):
        self.write(os.path.join(self.config, "skills", "r", "SKILL.md"), "user r\n")
        calls = [use(10, "k1", "Skill", {"skill": "r"}), result(11, "k1"), use(12, "k2", "Skill", {"skill": "u"}), result(13, "k2")]
        self.assertEqual(sorted(self.used(*calls)), sorted([self.repo_skill, self.user_skill]))

    def test_a_plugin_skill_is_not_in_scope(self):
        self.write(os.path.join(self.config, "skills", "u", "SKILL.md"), "user skill\n")
        self.assertEqual(self.used(use(10, "k1", "Skill", {"skill": "plugin:u"}), result(11, "k1")), [])

    def test_the_row_of_a_slash_command(self):
        text = f"Base directory for this skill: {os.path.dirname(self.user_skill)}\n\nbody"
        row = message(10, "user", [{"type": "text", "text": text}], isMeta=True)
        self.assertEqual(self.used(row), [self.user_skill])

    def test_a_typed_text_that_looks_like_the_row_of_a_slash_command_loads_nothing(self):
        self.assertEqual(self.used(typed(10, f"Base directory for this skill: {os.path.dirname(self.user_skill)}")), [])

    def test_a_skill_stands_only_for_its_skill_file(self):
        other = self.write(os.path.join(self.config, "skills", "u", "more.md"), "more\n")
        skill = [use(10, "k1", "Skill", {"skill": "u"}), result(11, "k1")]
        self.assertEqual(self.used(*skill), [self.user_skill])
        self.assertEqual(sorted(self.used(*skill, use(12, "r1", "Read", {"file_path": other}), result(13, "r1"))),
                         sorted([self.user_skill, other]))

    def test_a_row_before_the_from_time_loads_nothing(self):
        path = self.track("docs/a.md")
        self.state(marker=message(100, "user", "")["timestamp"])
        self.rows(*self.read(path), typed(200, "later", cwd=self.main))
        self.assertEqual(self.collect(since=None)["used_texts"], [])

    def test_a_subagent_transcript_counts(self):
        path = self.track("docs/a.md")
        self.rows()
        self.subagent("s1", self.read(path))
        self.assertEqual(self.collect()["used_texts"], [path])

    def test_a_path_in_a_worktree_stands_for_the_file_of_the_main_checkout(self):
        path = self.track("docs/a.md")
        self.assertEqual(self.used(*self.read(os.path.join(self.linked, "docs", "a.md")), cwd=self.linked), [path])

    def test_a_path_in_a_removed_worktree(self):
        path = self.track("docs/a.md")
        removed = os.path.join(self.trees, "feat-removed")
        self.assertEqual(self.used(*self.read(os.path.join(removed, "docs", "a.md"))), [path])


    @unittest.skipIf(os.geteuid() == 0, "root reads every file")
    def test_a_folder_that_cannot_be_reached_is_no_removed_worktree(self):
        self.track("docs/a.md")
        parent = self.folder("locked")
        other = self.write(os.path.join(parent, "other", "docs", "a.md"), "x")
        self.rows(*self.read(other))
        os.chmod(parent, 0o600)
        self.addCleanup(os.chmod, parent, 0o700)
        self.assertEqual(self.collect("--worktree-parent", parent)["used_texts"], [])


class ScopeTest(UsedCase):
    def scope(self, repo=None):
        data = self.collect(repo=repo)
        with open(os.path.join(os.path.dirname(self.output["run_data"]), "texts-in-scope.txt")) as handle:
            self.assertEqual(handle.read().splitlines(), data["texts_in_scope"])
        return data["texts_in_scope"]

    def test_the_texts_in_scope(self):
        memory = self.write(os.path.join(self.memory, "MEMORY.md"), "m\n")
        tracked = self.track("README.md")
        rules = self.write(os.path.join(self.config, "CLAUDE.md"), "rules\n")
        linked_skill = self.folder("elsewhere", "linked")
        self.write(os.path.join(linked_skill, "SKILL.md"), "linked\n")
        os.symlink(linked_skill, os.path.join(self.config, "skills", "linked"))
        long_suffix = self.track("docs/long.MARKDOWN")
        self.write(os.path.join(self.main, "untracked.md"), "no\n")
        self.write(os.path.join(self.config, "other.md"), "no\n")
        self.write(os.path.join(self.config, "plugins", "cache", "p", "skills", "s", "SKILL.md"), "no\n")
        self.track("code.py")
        self.assertEqual(sorted(self.scope()), sorted([memory, tracked, long_suffix, rules, self.user_skill, self.repo_skill,
                                                      os.path.join(self.config, "skills", "linked", "SKILL.md")]))

    def test_a_text_that_two_paths_name_is_in_scope_once(self):
        tracked = self.track("docs/a.md")
        os.makedirs(self.memory, exist_ok=True)
        linked = os.path.join(self.memory, "linked.md")
        os.symlink(tracked, linked)
        found = self.scope()
        self.assertEqual([path for path in found if os.path.realpath(path) == os.path.realpath(tracked)], [linked])

    def test_a_tracked_markdown_file_of_the_config_repo_in_a_run_on_another_repo(self):
        self.init_repo(self.config, "https://github.com/acme-org/agent-config.git")
        path = self.track("docs/agents/rules.md", repo=self.config)
        self.assertIn(path, self.scope())
        self.assertEqual(self.used(*self.read(path)), [path])

    def test_a_text_whose_path_is_not_utf_8_is_left_out_and_named(self):
        """Spec section 12, "file names of #1341"."""
        name = os.fsdecode(b"caf\xe9.md")
        kept = self.track("kept.md", "[a](gone.md)\n")
        left_out = self.track(name, "[a](gone.md)\n")
        data = self.collect()
        self.assertNotIn(left_out, data["texts_in_scope"])
        self.assertIn(kept, data["texts_in_scope"])
        self.assertEqual([event["text"] for event in data["events"] if event["event"] == "dead-link"], [kept])
        reasons = [entry["reason"] for entry in data["unavailable"] if entry["source"] == "texts"]
        self.assertEqual(len(reasons), 1, reasons)
        self.assertIn("not valid UTF-8", reasons[0])
        self.assertIn("caf", reasons[0])

    def test_a_text_whose_path_holds_a_line_break_is_left_out_and_named(self):
        left_out = self.track("a\nb.md")
        data = self.collect()
        self.assertNotIn(left_out, data["texts_in_scope"])
        reasons = [entry["reason"] for entry in data["unavailable"] if entry["source"] == "texts"]
        self.assertEqual(len(reasons), 1, reasons)
        self.assertIn("a\\nb.md", reasons[0])

    def test_a_config_folder_that_is_no_config_repo_gives_no_tracked_files(self):
        """1.6: no git repo, or an origin that is not on GitHub."""
        path = self.write(os.path.join(self.config, "docs", "rules.md"), "x\n")
        self.assertNotIn(path, self.scope())
        self.init_repo(self.config, "https://gitlab.invalid/acme-org/agent-config.git")
        self.git(self.config, "add", "docs/rules.md")
        self.assertNotIn(path, self.scope())


    def test_a_config_folder_below_the_main_checkout_of_another_repo_is_no_config_repo(self):
        """1.6: the config folder is the main checkout."""
        self.init_repo(self.root, "https://github.com/acme-org/home.git")
        path = self.write(os.path.join(self.config, "docs", "rules.md"), "x\n")
        self.git(self.root, "add", "config/docs/rules.md")
        self.assertNotIn(path, self.scope())

    def test_an_untracked_instruction_file_of_the_repo_is_not_in_scope(self):
        """Open detail FM31: 7.5 names no untracked file of the repo but the skills."""
        path = self.write(os.path.join(self.main, "CLAUDE.local.md"), "x\n")
        files = [{"path": path, "content": "x", "type": "Local"}]
        self.assertEqual(self.used(self.attachment(type="instructions", files=files)), [])


class TextsTest(UsedCase):
    def texts(self, *answers, used=(), code=0, options=()):
        """Runs `collect` with a session that read `used`, then `texts`. Returns (the folder of the run, the output)."""
        rows = []
        for number, path in enumerate(used):
            rows += [use(10 + number, f"r{number}", "Read", {"file_path": path}), result(10 + number, f"r{number}")]
        self.rows(*rows)
        data = self.collect(*options)
        folder = os.path.dirname(self.output["run_data"])
        options = []
        for number, answer in enumerate(answers):
            content = answer if isinstance(answer, str) else json.dumps(answer)
            options += ["--answer", self.write(os.path.join(self.root, f"answer{number}.json"), content)]
        found = self.script("texts", "--repo", self.main, "--out", folder, *options)
        self.assertEqual(found.returncode, code, found.stdout + found.stderr)
        self.data = data
        return folder, json.loads(found.stdout) if code == 0 else found.stderr

    def content(self, folder, name):
        with open(os.path.join(folder, name)) as handle:
            return handle.read()

    def problem(self, **keys):
        return {"kind": "stale", "title": "t", "cause": "c", "texts": ["x"], "quotes": ["a quote here"], "target": "/nowhere",
                "change": "c", "contradicts": [], **keys}

    def listed(self, folder, output):
        """{original path: content of its copy} of the index."""
        found = {}
        for line in self.content(folder, output["index"]).splitlines():
            if line.startswith("- "):
                copy, original = line[2:].split(" : ", 1)
                found[original] = self.content(folder, copy)
        return found

    def test_the_used_texts_and_the_texts_that_a_first_reader_names(self):
        used, target, listed, unused = (self.track(f"docs/{name}.md", name + " text\n") for name in ("a", "b", "c", "d"))
        folder, output = self.texts([self.problem(target=target)], [self.problem(contradicts=[listed])], used=[used])
        self.assertEqual(sorted(self.listed(folder, output)), sorted([used, target, listed]))
        batches = "".join(self.content(folder, name) for name in output["batches"])
        for name in ("a text", "b text", "c text"):
            self.assertIn(name, batches)
        self.assertNotIn("d text", batches)

    def test_a_target_in_another_form_names_the_same_text(self):
        relative = self.track("docs/a.md")
        linked = self.track("docs/b.md")
        rules = self.write(os.path.join(self.home, ".claude-rules", "x.md"), "x\n")
        home = self.write(os.path.join(self.config, "CLAUDE.md"), "rules\n")
        os.symlink(home, os.path.join(self.home, "rules.md"))
        answer = [self.problem(target=target) for target in ("docs/a.md", os.path.join(self.linked, "docs", "b.md"), "~/rules.md",
                                                             rules)]
        folder, output = self.texts(answer)
        self.assertEqual(sorted(self.listed(folder, output)), sorted([relative, linked, home]))

    def test_a_target_that_is_no_path_names_no_text(self):
        used = self.track("docs/a.md")
        answer = json.dumps([self.problem(target="a\x00b"), self.problem(target="\ud800", contradicts=["c\x00"])])
        folder, output = self.texts(answer, used=[used])
        self.assertEqual(sorted(self.listed(folder, output)), [used])

    def test_a_text_with_a_long_name_of_many_bytes(self):
        path = self.track("docs/" + "\U0001F600" * 62 + ".md", "long name\n")
        folder, output = self.texts(used=[path])
        self.assertEqual(self.listed(folder, output), {path: "long name\n"})

    def test_a_target_in_a_removed_worktree_of_a_given_parent(self):
        path = self.track("docs/a.md")
        parent = self.folder("elsewhere")
        answer = [self.problem(target=os.path.join(parent, "removed", "docs", "a.md"))]
        folder, output = self.texts(answer, options=("--worktree-parent", parent))
        self.assertEqual(list(self.listed(folder, output)), [path])

    def test_a_user_form_with_a_nul_or_a_lone_surrogate_is_no_path(self):
        used = self.track("docs/a.md")
        answer = json.dumps([self.problem(target="~\x00"), self.problem(target="~\ud800")])
        folder, output = self.texts(answer, used=[used])
        self.assertEqual(list(self.listed(folder, output)), [used])

    def test_no_text_gives_an_empty_index_and_no_batch(self):
        folder, output = self.texts()
        self.assertEqual((output["batches"], self.listed(folder, output)), ([], {}))

    def test_a_batch_holds_whole_texts_up_to_60_kb(self):
        paths = [self.track(f"docs/{number}.md", f"text {number}\n" + "word word\n" * 2500) for number in range(3)]
        folder, output = self.texts(used=paths)
        self.assertEqual(len(output["batches"]), 2)
        batches = [self.content(folder, name) for name in output["batches"]]
        for batch in batches:
            self.assertLessEqual(len(batch.encode()), LIMIT)
        for number in range(3):
            self.assertEqual(sum(f"text {number}\n" + "word word\n" * 2500 in batch for batch in batches), 1)

    def test_a_longer_text_is_split_into_parts_each_in_its_own_batch(self):
        long_text = "".join(f"line {number} é\n" for number in range(12000)) + "x" * (LIMIT + 100) + "\n"
        path = self.track("docs/long.md", long_text)
        short = self.track("docs/short.md", "short text\n")
        folder, output = self.texts(used=[short, path])
        batches = [self.content(folder, name) for name in output["batches"]]
        parts = [batch for batch in batches if path in batch]
        self.assertGreater(len(parts), 2)
        for batch in batches:
            self.assertLessEqual(len(batch.encode()), LIMIT)
        self.assertEqual("".join(batch.split("\n\n", 1)[1].removesuffix("\n\n") for batch in parts), long_text)
        self.assertEqual([batch for batch in batches if "short text" in batch and path in batch], [])
        self.assertEqual(self.listed(folder, output)[path], long_text)

    def test_a_secret_in_a_text_is_masked(self):
        secret = "ghp_" + "a1B2" * 9
        path = self.track("docs/a.md", f"token={secret}\n")
        folder, output = self.texts(used=[path])
        for name in os.listdir(folder):
            self.assertNotIn(secret, self.content(folder, name), name)

    def test_a_secret_across_a_batch_cut_is_masked_before_the_cut(self):
        secret = "ghp_" + "a1B2c3D4e5F6" * 3
        path = os.path.join(self.main, "docs", "cut.md")
        room = LIMIT - len(f"## {path} (part 999999 of 999999)\n\n\n\n")
        self.track("docs/cut.md", "x" * (room - 21) + " " + secret + " " + "y" * 200 + "\n")
        folder, output = self.texts(used=[path])
        self.assertGreater(len(output["batches"]), 1)
        for name in os.listdir(folder):
            for half in (secret[:16], secret[-16:]):
                self.assertNotIn(half, self.content(folder, name), name)

    @unittest.skipIf(os.geteuid() == 0, "root writes every folder")
    def test_a_folder_that_cannot_be_written_is_refused(self):
        folder, _ = self.texts()
        os.unlink(os.path.join(folder, "texts.json"))
        os.unlink(os.path.join(folder, "texts-index.md"))
        os.chmod(folder, 0o500)
        self.addCleanup(os.chmod, folder, 0o700)
        self.refused("cannot be written", folder)

    def test_a_text_is_written_in_its_current_version(self):
        path = self.track("docs/a.md", "old words\n")
        self.rows(*self.read(path))
        self.collect()
        folder = os.path.dirname(self.output["run_data"])
        self.write(path, "new words\n")
        found = self.script("texts", "--repo", self.main, "--out", folder)
        self.assertEqual(self.listed(folder, json.loads(found.stdout)), {path: "new words\n"})

    def test_a_file_of_a_skill_that_is_no_markdown_file_is_no_text(self):
        """Spec section 12, "skill files of #1341"."""
        dead = "[a](gone.md)\n"
        skills = [self.user_skill, self.repo_skill]
        others = [self.write(os.path.join(os.path.dirname(skill), "notes.txt"), dead) for skill in skills]
        for skill in skills:
            self.write(skill, dead)
        folder, output = self.texts(used=[*skills, *others])
        self.assertEqual([path for path in others if path in self.data["texts_in_scope"]], [])
        self.assertEqual(sorted(self.listed(folder, output)), sorted(skills))
        batches = "".join(self.content(folder, name) for name in output["batches"])
        self.assertNotIn("notes.txt", batches)
        scanned = [event["text"] for event in self.data["events"] if event["event"] == "dead-link"]
        self.assertEqual(scanned, [self.repo_skill])
        # the skills of the config folder are scanned only in a run on the config repo (6.6)
        self.init_repo(self.config, "https://github.com/acme-org/agent-config.git")
        data = self.collect(repo=self.config)
        self.assertEqual([event["text"] for event in data["events"] if event["event"] == "dead-link"], [self.user_skill])

    def test_a_text_that_is_gone_is_named(self):
        path = self.track("docs/a.md")
        self.rows(*self.read(path))
        self.collect()
        folder = os.path.dirname(self.output["run_data"])
        os.unlink(path)
        found = self.script("texts", "--repo", self.main, "--out", folder)
        self.assertEqual(found.returncode, 0, found.stderr)
        self.assertEqual(json.loads(found.stdout)["unreadable"], [path])

    def refused(self, reason, folder, *options):
        before = self.snapshot()
        found = self.script("texts", "--repo", self.main, "--out", folder, *options)
        self.assertEqual((found.returncode, found.stdout), (2, ""), found.stderr)
        self.assertIn(reason, found.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_refusals(self):
        folder, _ = self.texts()
        self.refused("already", folder)
        self.refused("run.json", self.folder("empty"))
        self.collect()
        folder = os.path.dirname(self.output["run_data"])
        self.refused("answer", folder, "--answer", os.path.join(self.root, "none.json"))
        for content in ("not json", "{}", json.dumps([{"kind": "stale"}])):
            self.refused("answer", folder, "--answer", self.write(os.path.join(self.root, "bad.json"), content))
        self.state("broken")
        self.refused("state file", folder)


if __name__ == "__main__":
    unittest.main()
