# Spec #1330, the parts that ticket #1338 names: the input variants of its rules (another form, a boundary, a second item).
import ast
import hashlib
import json
import os
import resource
import shutil
import subprocess
import sys
import unittest
from datetime import datetime, timezone

from helper_postmortem import FIELDS, ORIGIN, OTHER_PAIR, SCRIPT, SKILL, PostmortemCase, ago, date_ago, pr_link, row

ROOT = os.path.dirname(os.path.dirname(SKILL))


def moment(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


class VariantCase(PostmortemCase):
    def read_ids(self, *arguments):
        return self.ids(self.collect(*arguments)["sessions"]["read"])

    def boot(self):
        with open("/proc/stat") as handle:
            seconds = next(int(line.split()[1]) for line in handle if line.startswith("btime "))
        return datetime.fromtimestamp(seconds, timezone.utc)


class RepoFolderVariantTest(VariantCase):
    def test_a_folder_beside_the_main_checkout_with_its_name_as_a_prefix_does_not_belong(self):
        self.session("beside", [row(self.folder("repos", "widget-main-old"))])
        self.assertEqual(self.read_ids(), [])

    def test_a_start_folder_given_through_a_link_to_the_main_checkout_belongs(self):
        link = os.path.join(self.root, "link-to-main")
        os.symlink(self.main, link)
        self.session("linked", [row(link)])
        self.assertEqual(self.read_ids(), ["linked"])

    def test_a_row_with_an_empty_cwd_gives_no_start_folder(self):
        self.session("one", [row(""), row(self.main)])
        self.assertEqual(self.read_ids(), ["one"])

    def test_a_removed_worktree_that_git_still_lists_belongs(self):
        shutil.rmtree(self.linked)
        self.session("removed", [row(self.linked)])
        self.assertEqual(self.read_ids(), ["removed"])

    def test_a_removed_folder_in_the_repo_with_pr_links_of_two_repos_does_not_belong(self):
        self.session("two", [row(os.path.join(self.main, "gone")), pr_link(), pr_link(OTHER_PAIR)])
        self.assertEqual(self.read_ids(), [])

    def test_a_folder_two_levels_below_a_known_parent_does_not_belong_by_it(self):
        self.session("deep", [row(os.path.join(self.trees, "group", "gone"))])
        self.assertEqual(self.read_ids(), [])

    def test_a_pr_link_row_with_no_repo_is_a_pr_link_row(self):
        link = pr_link()
        del link["prRepository"]
        self.session("unnamed", [row(os.path.join(self.trees, "gone")), link])
        self.assertEqual(self.read_ids(), [])

    def test_a_pr_link_row_of_a_subagent_transcript_counts(self):
        self.session("one", [row(os.path.join(self.trees, "gone"))])
        self.subagent("one", [pr_link(OTHER_PAIR)])
        self.assertEqual(self.read_ids(), [])

    def test_more_forms_of_the_origin_url_match_the_pr_link_rows(self):
        self.session("linked", [row("/nowhere/x/y"), pr_link()])
        for url in ("https://github.com/acme-org/widget-app", "https://github.com/acme-org/widget-app/",
                    "https://someone@github.com/acme-org/widget-app.git"):
            with self.subTest(url):
                self.git(self.main, "remote", "set-url", "origin", url)
                self.assertEqual(self.read_ids(), ["linked"])

    def test_a_parent_that_cannot_be_listed_does_not_give_the_repo(self):
        if os.geteuid() == 0:
            self.skipTest("root reads every folder")
        parent = self.folder("closed-trees")
        os.chmod(parent, 0o100)
        self.addCleanup(os.chmod, parent, 0o700)
        self.session("gone", [row(os.path.join(parent, "gone"))])
        self.assertEqual(self.read_ids("--worktree-parent", parent), [])


class UnattributedVariantTest(VariantCase):
    def test_two_parents_with_one_name_are_counted_apart_and_sorted(self):
        second, first = (os.path.join(self.root, name, "widget-main") for name in ("b-old", "a-old"))
        self.session("one", [row(os.path.join(second, "x"))])
        self.session("two", [row(os.path.join(first, "x"))])
        self.assertEqual(self.collect()["sessions"]["unattributed"],
                         [{"parent": first, "sessions": 1, "question": True}, {"parent": second, "sessions": 1, "question": True}])

    def test_an_existing_folder_outside_the_repo_is_not_unattributed(self):
        self.session("linked", [row(self.folder("elsewhere", "x")), pr_link()])
        self.session("named", [row(self.folder("old", "widget-main", "x"))])
        self.assertEqual(self.collect()["sessions"]["unattributed"], [])


class SessionFileVariantTest(VariantCase):
    def test_one_live_file_is_enough_whatever_the_order_of_the_files(self):
        self.session("one", [row(self.main)])
        for live, dead in (("1.json", "2.json"), ("2.json", "1.json")):
            with self.subTest(live):
                self.running("one", name=live)
                self.running("one", pid=2 ** 30, start="1", name=dead)
                self.assertEqual(self.ids(self.collect()["sessions"]["skipped"]), ["one"])


class TranscriptVariantTest(VariantCase):
    def test_a_subagent_transcript_in_a_nested_folder_belongs_to_the_session(self):
        main = self.session("one", [row(self.main)])
        nested = self.session(os.path.join("one", "subagents", "workflows", "w1", "agent-b2"), [row(self.main, days=0.5)])
        self.session(os.path.join("one", "subagents", "journal"), ["not a transcript"])
        data = self.collect()
        self.assertEqual(data["sessions"]["read"][0]["files"], [main, nested])
        self.assertEqual(data["invalid_rows"], 0)

    def test_the_branch_of_a_subagent_row_is_exported_and_an_empty_branch_is_not(self):
        self.session("one", [row(self.main, branch="")])
        self.subagent("one", [row(self.main, branch="feat/sub")])
        self.assertEqual(sorted(self.collect()["export"]["branches"]), ["feat/sub"])

    def test_the_first_run_starts_its_range_at_the_start_of_the_start_date(self):
        data = self.collect(since=30)
        self.assertEqual(moment(data["range"]["from"]), datetime.strptime(date_ago(30), "%Y-%m-%d").astimezone())


class StateVariantTest(VariantCase):
    def test_a_state_path_that_is_no_readable_file_refuses(self):
        path = os.path.join(self.state_folder, "state.json")
        os.makedirs(self.state_folder)
        for kind in ("link with no target", "folder", "not text"):
            with self.subTest(kind):
                if kind == "link with no target":
                    os.symlink(os.path.join(self.root, "no-file"), path)
                elif kind == "folder":
                    os.mkdir(path)
                else:
                    with open(path, "wb") as handle:
                        handle.write(b"\xff\xfe")
                self.refused("state file cannot be read", "--out", self.out_folder(), "--since", date_ago(2))
                os.rmdir(path) if kind == "folder" else os.unlink(path)

    def test_a_character_that_is_no_ascii_letter_becomes_a_hyphen_in_the_project_name(self):
        main = os.path.join(self.root, "repos", "caf\u00e9")
        self.init_repo(main)
        prefix = "".join(c if c.isascii() and c.isalnum() else "-" for c in os.path.join(self.root, "repos"))
        self.write(os.path.join(self.config, "projects", prefix + "-caf-", "postmortem", "state.json"),
                   json.dumps({"marker": ago(3)}))
        result = self.script("status", "--repo", main)
        self.assertEqual(json.loads(result.stdout)["marker"], ago(3))


class CommandVariantTest(VariantCase):
    def test_a_path_that_does_not_exist_or_no_repo_argument_refuses(self):
        for arguments, reason in ((("status", "--repo", os.path.join(self.root, "no-folder")), "not inside a git repo"),
                                  (("status",), "--repo"), (("collect", "--out", self.out_folder()), "--repo")):
            with self.subTest(arguments[:2]):
                result = self.script(*arguments)
                self.assertEqual((result.returncode, result.stdout), (2, ""))
                self.assertIn(reason, result.stderr)

    def test_a_folder_with_only_a_hidden_file_is_not_empty(self):
        out = self.folder("hidden")
        self.write(os.path.join(out, ".x"), "")
        self.refused("not empty", "--out", out, "--since", date_ago(2))

    def test_the_output_names_the_run_data_and_repeats_its_counts(self):
        self.session("one", [row(self.main)])
        data = self.collect()
        self.assertEqual(self.output["run_data"], os.path.join(self.root, f"out{self.count}", "run.json"))
        self.assertEqual(self.output["range"], data["range"])
        self.assertEqual(self.output["read"], ["one"])
        self.assertEqual(data["worktrees"], [self.main, self.linked])

    def test_the_script_imports_one_package_besides_the_standard_library(self):
        # The other files of the script, the one set of masking rules (spec 7.3) and the one reader of Bash commands.
        modules = ("apply", "check", "events", "links", "propose", "report", "reviews", "texts")
        own = {f"postmortem_{name}" for name in modules} | {"redact_rules", "bash_reader"}
        names = []
        others = (os.path.join(os.path.dirname(SCRIPT), f"postmortem_{name}.py") for name in modules)
        for path in (SCRIPT, *others):
            with open(path) as handle:
                tree = ast.parse(handle.read())
            names += [alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names]
            names += [node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
        self.assertTrue(names)
        # spec 1.3: the one package is `markdown_it`, and only the dead-link scan uses it
        self.assertEqual(sorted({name.split(".")[0] for name in names} - sys.stdlib_module_names - own), ["markdown_it"])

    def test_the_test_runner_and_the_readme_name_the_new_folders(self):
        with open(os.path.join(ROOT, "scripts", "run-tests.py")) as handle:
            self.assertIn('"skills/postmortem/tests"', handle.read())
        with open(os.path.join(ROOT, "README.md")) as handle:
            readme = handle.read()
        for folder in ("skills/postmortem/scripts/*", "skills/postmortem/tests/*"):
            self.assertIn(f"| `{folder}` |", readme)


class LostVariantTest(VariantCase):
    def test_a_start_at_the_last_boot_loses_nothing(self):
        boot = self.boot()
        self.state(marker=boot.strftime("%Y-%m-%dT%H:%M:%S.000Z"))
        self.assertIsNone(self.collect(since=None)["lost_at_boot"])

    def test_a_cleanup_period_of_zero_days_keeps_nothing_before_the_run(self):
        self.write(os.path.join(self.config, "settings.json"), json.dumps({"cleanupPeriodDays": 0}))
        data = self.collect(since=5)
        self.assertEqual(data["lost"]["to"], data["range"]["to"])

    def test_the_lost_period_starts_at_the_marker(self):
        self.state(marker=ago(40))
        self.assertEqual(self.collect(since=None)["lost"]["from"], ago(40))


class PrivateNameVariantTest(VariantCase):
    def test_the_folder_of_an_unused_row_is_not_private(self):
        self.session("one", [row(os.path.join(self.trees, "unused-tree"), days=90), row(self.main)])
        self.assertNotIn("unused-tree", self.collect()["private_names"])

    def test_the_url_and_the_names_of_each_remote_are_private(self):
        url = "https://git.invalid/second-owner/second-name.git"
        self.git(self.main, "remote", "add", "upstream", url)
        names = self.collect()["private_names"]
        for name in (url, "second-owner", "second-name"):
            self.assertIn(name, names)

    def test_a_repo_with_only_a_remote_of_another_name_has_a_remote(self):
        self.git(self.main, "remote", "rename", "origin", "upstream")
        self.session("one", [row(self.main, branch="feat/a")])
        reasons = [entry["reason"] for entry in self.collect()["unavailable"] if entry["source"] == "pull requests"]
        self.assertNotIn("the repo has no remote", reasons)

    def test_a_file_url_gives_the_repo_name_and_no_folder_of_its_path(self):
        for url in ("file:///srv-hosted/group-folder/repo-name.git", "file://localhost/srv-hosted/group-folder/repo-name"):
            with self.subTest(url):
                self.git(self.main, "remote", "set-url", "origin", url)
                names = self.collect()["private_names"]
                self.assertIn(url, names)
                self.assertIn("repo-name", names)
                self.assertNotIn("srv-hosted", names)
                self.assertNotIn("group-folder", names)

    def test_an_allowed_name_is_allowed_in_any_letter_case(self):
        self.session("one", [row(self.main, branch="Develop"), row(branch="Master")])
        names = self.collect()["private_names"]
        self.assertNotIn("Develop", names)
        self.assertNotIn("Master", names)

    def test_a_config_folder_given_through_a_link_is_the_config_repo(self):
        config = self.folder("dot-config")
        self.init_repo(config, "https://github.com/cfg-owner/cfg-name.git")
        link = os.path.join(self.root, "link-to-config")
        os.symlink(config, link)
        self.config = self.env["CLAUDE_CONFIG_DIR"] = link
        names = self.collect(repo=config)["private_names"]
        self.assertNotIn("cfg-owner", names)
        self.assertNotIn("cfg-name", names)


class ExportAnswerVariantTest(VariantCase):
    """The export command is found beside the script, so a copy of the script takes a stub in its place."""

    def collect_with(self, answer, code=0, stub=None):
        script = os.path.join(self.root, "copy", "skills", "postmortem", "scripts", "postmortem.py")
        shutil.copytree(os.path.dirname(SCRIPT), os.path.dirname(script), dirs_exist_ok=True)
        for rules, content in (("redact-secrets/redact_rules.py", "def redact(text):\n    return text\n"),
                               ("bash-reader/bash_reader.py", "")):  # the sessions of these tests run no command
            self.write(os.path.join(self.root, "copy", "hooks", *rules.split("/")), content)
        self.write(os.path.join(self.root, "copy", "hooks", "workflow-audit", "audit"),
                   stub or f"import sys\nprint({answer!r})\nsys.exit({code})\n")
        out = self.out_folder()
        result = subprocess.run([sys.executable, "-I", script, "collect", "--repo", self.main, "--out", out, "--since", date_ago(30)],
                                env=self.env, capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        with open(os.path.join(out, "run.json")) as handle:
            return json.load(handle)

    def test_the_export_gets_no_git_variable_of_the_caller(self):
        self.session("one", [row(self.main, branch="feat/a")])
        names = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR")
        self.env.update({name: self.folder("other", name) for name in names})
        answer = ("{\"declared_test_command\": None, \"base_caps\": {}, \"successor_prompts\": [], \"branches\": {}, "
                  f"\"unreadable_records\": [], \"worker_markers\": [name for name in {names!r} if name in os.environ]}}")
        data = self.collect_with(None, stub=f"import json, os\nprint(json.dumps({answer}))\n")
        self.assertEqual(data["export"]["worker_markers"], [])

    def test_an_answer_that_is_nested_too_deeply_gives_the_four_sources(self):
        self.session("one", [row(self.main, branch="feat/a")])
        data = self.collect_with("[" * 100000)
        self.assertIsNone(data["export"])
        self.assertEqual(len(data["unavailable"]), 4)

    def test_an_answer_that_is_read_is_also_written_whole(self):
        self.session("one", [row(self.main, branch="feat/a")])
        for depth in (2000, 5000, 9999):  # collect_with reads run.json, so a part of it fails the test
            with self.subTest(depth):
                answer = json.dumps({"declared_test_command": None, "base_caps": None, "worker_markers": [], "successor_prompts": [],
                                     "branches": {}, "unreadable_records": []}).replace("null, \"worker", "[" * depth + "]" * depth + ", \"worker")
                self.assertEqual(self.ids(self.collect_with(answer)["sessions"]["read"]), ["one"])

    def test_an_answer_that_is_not_the_export_gives_the_four_sources(self):
        self.session("one", [row(self.main, branch="feat/a")])
        full = {"declared_test_command": None, "base_caps": {}, "worker_markers": [], "successor_prompts": [], "branches": {},
                "unreadable_records": []}
        lacking = [json.dumps({key: value for key, value in full.items() if key != absent}) for absent in full]
        cases = (("not json", 0), ("[]", 0), (json.dumps(full), 1), *((answer, 0) for answer in lacking))
        for answer, code in cases:
            with self.subTest(answer, code=code):
                data = self.collect_with(answer, code)
                self.assertIsNone(data["export"])
                self.assertEqual(sorted(entry["source"] for entry in data["unavailable"]),
                                 ["audit records", "declared test command", "ledgers", "worker markers"])
                self.assertEqual(self.ids(data["sessions"]["read"]), ["one"])


class DamagedInputVariantTest(VariantCase):
    def test_each_wrong_shape_of_the_state_refuses(self):
        entry, when = {"from": ago(2)}, ago(1)
        wrong = ({"sessions": []}, {"sessions": {"a": "x"}}, {"proposals": {}}, {"proposals": ["x"]}, {"worktree_parents": [1]},
                 {"pending": "x"}, {"pending": {"run": 1, "marker": when, "sessions": {}}},
                 {"pending": {"run": "r", "sessions": {}}}, {"pending": {"run": "r", "marker": "x", "sessions": {"a": entry}}},
                 {"pending": {"run": "r", "marker": when, "sessions": []}})
        for content in wrong:
            with self.subTest(content):
                self.state(json.dumps(content))
                result = self.script("status", "--repo", self.main)
                self.assertEqual((result.returncode, result.stdout), (2, ""))
                self.assertIn("state file cannot be read", result.stderr)

    def test_a_session_file_with_one_key_absent_refuses(self):
        for content in ({"pid": 1, "procStart": "1"}, {"pid": 1, "sessionId": "x"}):
            with self.subTest(content):
                self.write(os.path.join(self.config, "sessions", "1.json"), json.dumps(content))
                self.refused("1.json", "--out", self.out_folder(), "--since", date_ago(2))

    def test_a_settings_path_that_is_a_folder_refuses(self):
        os.makedirs(os.path.join(self.config, "settings.json"))
        self.refused("settings.json", "--out", self.out_folder(), "--since", date_ago(2))

    def test_a_session_with_no_cwd_in_any_row_is_not_read(self):
        self.session("no-folder", [row()])
        self.assertEqual(self.collect()["sessions"], {"read": [], "skipped": [], "unattributed": []})

    def test_a_row_with_no_time_is_not_used(self):
        timeless = row(self.main, branch="feat/timeless")
        del timeless["timestamp"]
        self.session("one", [timeless, {**row(self.main), "timestamp": "yesterday"}])
        self.assertEqual(self.read_ids(), [])

    def test_a_plain_file_beside_the_project_folders_is_no_refusal(self):
        self.write(os.path.join(self.config, "projects", "stray"), "x")
        self.session("one", [row(self.main)])
        self.assertEqual(self.read_ids(), ["one"])

    def test_the_meta_file_of_a_subagent_is_not_a_transcript(self):
        main = self.session("one", [row(self.main)])
        agent = self.subagent("one", [row(self.main)])
        self.write(agent[:-len(".jsonl")] + ".meta.json", "not a transcript")
        data = self.collect()
        self.assertEqual(data["sessions"]["read"][0]["files"], [main, agent])
        self.assertEqual(data["invalid_rows"], 0)

    def test_a_plain_folder_in_a_known_parent_is_no_worktree_of_another_repo(self):
        self.folder("trees", "plain")
        self.session("gone", [row(os.path.join(self.trees, "gone"))])
        self.assertEqual(self.read_ids(), ["gone"])


class CommandAndOutputVariantTest(VariantCase):
    def test_no_command_refuses(self):
        result = self.script()
        self.assertEqual((result.returncode, result.stdout), (2, ""))

    def test_a_git_variable_of_the_caller_does_not_change_the_repo(self):
        other = os.path.join(self.root, "repos", "other-app")
        self.init_repo(other)
        self.state(marker=ago(3))
        self.session("one", [row(self.main)])
        git_folder = os.path.join(other, ".git")
        for env in ({"GIT_DIR": git_folder}, {"GIT_WORK_TREE": other}, {"GIT_COMMON_DIR": git_folder}):
            with self.subTest(env):
                result = self.script("status", "--repo", self.main, env=env)
                self.assertEqual(json.loads(result.stdout)["marker"], ago(3), result.stderr)
                out = self.out_folder()
                result = self.script("collect", "--repo", self.main, "--out", out, env=env)
                self.assertEqual(json.loads(result.stdout)["read"], ["one"], result.stderr)

    def test_each_proposal_field_is_printed_for_a_proposal_that_holds_only_its_id(self):
        self.state(proposals=[{"id": "bare"}])
        entry = json.loads(self.script("status", "--repo", self.main).stdout)["proposals"][0]
        self.assertEqual(sorted(entry), sorted(FIELDS))

    def test_no_branch_gives_its_reason_and_no_export_call(self):
        self.session("one", [row(self.main)])
        self.assertEqual({entry["reason"] for entry in self.collect()["unavailable"]}, {"no used row names a branch"})

    def test_each_ledger_that_cannot_be_used_is_named(self):
        for branch in ("feat/a", "feat/b"):
            name = hashlib.sha256(f"{ORIGIN}\n{branch}".encode()).hexdigest()
            folder = os.path.join(self.tmp, "claude-workflow-audit")
            os.makedirs(folder, mode=0o700, exist_ok=True)
            os.chmod(self.write(os.path.join(folder, f"ledger-{name}.jsonl"), "{broken\n"), 0o600)
        self.session("one", [row(self.main, branch="feat/a"), row(branch="feat/b")])
        reasons = [entry["reason"] for entry in self.collect()["unavailable"] if entry["source"] == "ledgers"]
        self.assertEqual([reason.split(":")[0] for reason in reasons], ["branch feat/a", "branch feat/b"])

    def test_an_exported_record_with_no_base_or_an_empty_one_gives_no_name(self):
        folder = os.path.join(self.tmp, "claude-workflow-audit")
        os.makedirs(folder, mode=0o700)
        for name, extra in (("a" * 40, {}), ("b" * 40, {"base": ""})):
            record = {"remote_url": ORIGIN, "branch": "feat/a", "time": ago(1), **extra}
            os.chmod(self.write(os.path.join(folder, name + ".json"), json.dumps(record)), 0o600)
        self.session("one", [row(self.main, branch="feat/a")])
        data = self.collect()
        self.assertEqual(len(data["export"]["branches"]["feat/a"]["records"]), 2)
        self.assertNotIn("", data["private_names"])


class WorktreeNameVariantTest(VariantCase):
    def test_the_worktree_list_gives_folders_and_branches_only(self):
        self.git(self.main, "worktree", "add", "-q", "--detach", os.path.join(self.trees, "detached-tree"))
        names = self.collect()["private_names"]
        self.assertIn("detached-tree", names)
        head = self.git(self.main, "rev-parse", "HEAD").strip()
        self.assertEqual([name for name in names if name.startswith("HEAD ") or name in ("detached", "d", head[2:])], [])

    def test_the_nearest_known_parent_gives_the_folder_name(self):
        self.git(self.main, "worktree", "add", "-q", "-b", "feat/inner", os.path.join(self.trees, "group", "inner"))
        kept = self.folder("trees", "group", "kept-tree", "src")
        self.session("one", [row(self.main), row(kept), row(self.trees)])
        names = self.collect()["private_names"]
        self.assertIn("kept-tree", names)
        self.assertNotIn(".", names)

    def test_a_folder_of_a_checkout_is_no_worktree_folder_when_a_worktree_stands_beside_it(self):
        # A linked worktree directly inside a checkout makes that checkout a known parent.
        for place, branch in ((("wt",), "feat/inside"), (("sub", "deep-wt"), "feat/deeper")):
            self.git(self.main, "worktree", "add", "-q", "-b", branch, os.path.join(self.main, *place))
        folders = [self.folder("repos", "widget-main", *parts) for parts in (("src",), ("sub", "app"))]
        self.session("one", [row(folder) for folder in (*folders, os.path.join(self.main, "docs", "old"))])
        self.folder("repos", "widget-main", "docs")
        names = self.collect()["private_names"]
        for name in ("src", "app", "docs"):
            with self.subTest(name):
                self.assertNotIn(name, names)
        for name in ("wt", "deep-wt", "old"):
            with self.subTest(name):
                self.assertIn(name, names)

    def test_a_folder_of_a_linked_worktree_that_holds_a_worktree_is_no_worktree_folder(self):
        self.git(self.main, "worktree", "add", "-q", "-b", "feat/nested", os.path.join(self.linked, "wt2"))
        self.session("one", [row(self.folder("trees", "feat-linked", "srcdir"))])
        names = self.collect()["private_names"]
        self.assertIn("wt2", names)
        self.assertNotIn("srcdir", names)

    def test_a_remote_url_with_a_slash_at_its_end_gives_the_repo_name(self):
        self.git(self.main, "remote", "set-url", "origin", "https://git.invalid/acme-org/widget-app.git/")
        self.assertIn("widget-app", self.collect()["private_names"])


class ReadTest(VariantCase):
    def test_a_transcript_is_read_line_by_line(self):
        # The transcript is larger than the memory limit of the script, so only a read line by line can succeed.
        path = self.session("one", [row(self.main)])
        with open(path, "a") as handle:
            for _ in range(200):
                handle.write(" " * (1 << 20) + "\n")
        limit = 150 << 20
        out = self.out_folder()
        result = subprocess.run([sys.executable, "-I", SCRIPT, "collect", "--repo", self.main, "--out", out, "--since", date_ago(30)],
                                env=self.env, capture_output=True, text=True, timeout=120,
                                preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_AS, (limit, limit)))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["read"], ["one"])

    def test_a_running_session_with_no_used_row_is_not_named(self):
        self.session("idle", [row(self.main, days=90)])
        self.running("idle")
        self.assertEqual(self.collect()["sessions"]["skipped"], [])


class GitFolderApartTest(VariantCase):
    """A submodule and a repo with --separate-git-dir: `git worktree list` gives the git folder in place of the main checkout."""

    def read_from(self, repo, *folders):
        for index, folder in enumerate(folders):
            self.session(f"s{index}", [row(folder)])
        data = self.collect(repo=repo)
        return data["repo"], self.ids(data["sessions"]["read"])

    def submodule(self):
        source = os.path.join(self.root, "source")
        self.init_repo(source)
        self.git(self.main, "-c", "protocol.file.allow=always", "submodule", "add", "-q", source, "libs/sub")
        return os.path.join(self.main, "libs", "sub")

    def separate(self):
        checkout = os.path.join(self.root, "apart", "checkout")
        os.makedirs(os.path.dirname(checkout))
        self.git(self.root, "init", "-q", "-b", "main", "--separate-git-dir", os.path.join(self.root, "apart", "store.git"), checkout)
        self.git(checkout, "commit", "-q", "--allow-empty", "-m", "start")
        return checkout

    def test_the_checkout_of_a_submodule_is_its_main_checkout(self):
        sub = self.submodule()
        linked = os.path.join(self.root, "sub-trees", "linked")
        self.git(sub, "worktree", "add", "-q", "-b", "feat/sub", linked)
        for repo in (sub, linked):
            with self.subTest(repo):
                self.assertEqual(self.read_from(repo, sub, linked), (sub, ["s0", "s1"]))

    def test_the_checkout_of_a_separate_git_folder_is_the_main_checkout(self):
        checkout = self.separate()
        os.makedirs(os.path.join(checkout, "src"))
        self.assertEqual(self.read_from(os.path.join(checkout, "src"), checkout), (checkout, ["s0"]))

    def test_the_checkout_of_a_separate_git_folder_named_dot_git_is_the_main_checkout(self):
        checkout = os.path.join(self.root, "apart", "checkout")
        os.makedirs(checkout)
        os.makedirs(os.path.join(self.root, "apart", "store"))
        self.git(self.root, "init", "-q", "-b", "main", "--separate-git-dir", os.path.join(self.root, "apart", "store", ".git"),
                 checkout)
        self.git(checkout, "commit", "-q", "--allow-empty", "-m", "start")
        os.makedirs(os.path.join(checkout, "src"))
        for repo in (checkout, os.path.join(checkout, "src")):
            with self.subTest(repo):
                self.assertEqual(self.read_from(repo, checkout), (checkout, ["s0"]))

    def test_a_linked_worktree_of_a_separate_git_folder_named_dot_git_gives_the_listed_folder(self):
        """The limit of F18 of #1338: git holds nothing that names the checkout there."""
        checkout = os.path.join(self.root, "apart", "checkout")
        store = os.path.join(self.root, "apart", "store")
        linked = os.path.join(self.root, "apart", "linked")
        os.makedirs(checkout)
        os.makedirs(store)
        self.git(self.root, "init", "-q", "-b", "main", "--separate-git-dir", os.path.join(store, ".git"), checkout)
        self.git(checkout, "commit", "-q", "--allow-empty", "-m", "start")
        self.git(checkout, "worktree", "add", "-q", "-b", "feat/x", linked)
        self.assertEqual(self.collect(repo=linked)["repo"], store)
        self.assertEqual(self.collect(repo=checkout)["repo"], checkout)

    def test_a_linked_worktree_of_a_separate_git_folder_refuses(self):
        checkout = self.separate()
        linked = os.path.join(self.root, "apart", "linked")
        self.git(checkout, "worktree", "add", "-q", "-b", "feat/x", linked)
        result = self.script("status", "--repo", linked)
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("main checkout", result.stderr)


class NearMissTest(VariantCase):
    def test_a_session_file_that_cannot_be_opened_refuses(self):
        os.makedirs(os.path.join(self.config, "sessions", "1.json"))
        self.refused("1.json", "--out", self.out_folder(), "--since", date_ago(2))

    def test_a_pending_first_run_refuses(self):
        self.state(pending={"run": "r1", "sessions": {}, "marker": ago(1)})
        self.refused("pending", "--out", self.out_folder(), "--since", date_ago(2))

    def test_a_branch_named_like_a_tracked_path_is_private_outside_the_config_repo(self):
        self.write(os.path.join(self.main, "docs", "a.md"), "")
        self.git(self.main, "add", "docs/a.md")
        self.git(self.main, "commit", "-q", "-m", "a")
        self.session("one", [row(self.main, branch="docs/a.md")])
        self.assertIn("docs/a.md", self.collect()["private_names"])

    def test_another_repo_inside_the_config_folder_is_not_the_config_repo(self):
        inner = os.path.join(self.config, "inner-repo")
        self.init_repo(inner, "https://github.com/inner-owner/inner-name.git")
        names = self.collect(repo=inner)["private_names"]
        for name in ("inner-owner", "inner-name"):
            self.assertIn(name, names)


class CannotBeReadTest(VariantCase):
    """A folder with no search permission hides what is in it: that is not the same as absent."""

    def close(self, path, mode=0o600):
        if os.geteuid() == 0:
            self.skipTest("root reads every folder")
        os.chmod(path, mode)
        self.addCleanup(os.chmod, path, 0o700)

    def test_a_state_file_in_a_folder_that_cannot_be_searched_refuses(self):
        self.state(marker=ago(3))
        self.close(self.state_folder)
        self.refused("state file cannot be read", "--out", self.out_folder(), "--since", date_ago(2))
        result = self.script("status", "--repo", self.main)
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("state file cannot be read", result.stderr)

    def test_a_folder_of_a_known_parent_that_cannot_be_searched_can_hold_another_repo(self):
        other = os.path.join(self.trees, "other-app")
        self.init_repo(other)
        self.session("gone", [row(os.path.join(self.trees, "gone"))])
        self.close(other)
        self.assertEqual(self.read_ids(), [])

    def test_a_start_folder_that_cannot_be_reached_is_not_a_removed_folder(self):
        start = self.folder("closed", "inner")
        self.session("there", [row(start), pr_link()])
        self.close(os.path.dirname(start))
        self.assertEqual(self.read_ids(), [])


class FailedWriteTest(VariantCase):
    def test_a_write_of_the_run_data_that_fails_midway_leaves_nothing(self):
        def small_files():
            resource.setrlimit(resource.RLIMIT_FSIZE, (100, 100))

        self.session("one", [row(self.main)])
        for kind in ("absent folder", "empty folder"):
            with self.subTest(kind):
                out = self.out_folder()
                if kind == "empty folder":
                    os.mkdir(out)
                before = self.snapshot()
                result = subprocess.run([sys.executable, "-I", SCRIPT, "collect", "--repo", self.main, "--out", out, "--since",
                                         date_ago(30)], env=self.env, capture_output=True, text=True, timeout=120, preexec_fn=small_files)
                self.assertEqual((result.returncode, result.stdout), (2, ""), result.stderr)
                self.assertIn("cannot be written", result.stderr)
                self.assertEqual(self.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
