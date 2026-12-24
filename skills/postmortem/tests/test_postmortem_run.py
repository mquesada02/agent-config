# Spec #1330 sections 2 to 5, 9.3, 10.5 and 10.6 (ticket #1338): the refusals of `collect`, the sources and lost periods of the run
# data, the private names, and `status`.
import hashlib
import json
import os
import re
import unittest
from datetime import datetime, timedelta, timezone

from helper_postmortem import CALLER, ORIGIN, PostmortemCase, ago, date_ago, pr_link, row

FIELDS = ("id", "run", "kind", "title", "cause", "cases", "minutes", "statements", "dead_targets", "target", "action", "issue", "text",
          "answer", "answered", "note", "result", "link")


def proposal(proposal_id, run="r1", **keys):
    return {"id": proposal_id, "run": run, "title": "synthetic title", "answer": None, "result": None, **keys}


class RefusalTest(PostmortemCase):
    def test_no_marker_and_no_since(self):
        self.refused("--since", "--out", self.out_folder())

    def test_a_marker_and_since(self):
        self.state(marker=ago(3))
        self.refused("--since", "--out", self.out_folder(), "--since", date_ago(2))

    def test_a_date_with_another_form(self):
        for value in ("2026-1-05", "05.01.2026", "2026-13-01", "2026-01-05T00:00", "20260105", ""):
            with self.subTest(value):
                self.refused("YYYY-MM-DD", "--out", self.out_folder(), "--since", value)

    def test_a_folder_that_is_not_empty(self):
        out = self.folder("full")
        self.write(os.path.join(out, "x"), "")
        self.refused("not empty", "--out", out, "--since", date_ago(2))

    def test_a_file_as_the_folder(self):
        path = self.write(os.path.join(self.root, "a-file"), "")
        self.refused("not a folder", "--out", path, "--since", date_ago(2))

    def test_an_empty_folder_is_used(self):
        out = self.folder("empty")
        result = self.script("collect", "--repo", self.main, "--out", out, "--since", date_ago(2))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(os.listdir(out), ["run.json"])

    def test_the_run_data_is_private(self):
        out = self.out_folder()
        self.assertEqual(self.script("collect", "--repo", self.main, "--out", out, "--since", date_ago(2)).returncode, 0)
        self.assertEqual(os.stat(out).st_mode & 0o777, 0o700)
        self.assertEqual(os.stat(os.path.join(out, "run.json")).st_mode & 0o777, 0o600)

    def test_a_second_collect_needs_a_new_folder(self):
        out = self.out_folder()
        self.assertEqual(self.script("collect", "--repo", self.main, "--out", out, "--since", date_ago(2)).returncode, 0)
        self.refused("not empty", "--out", out, "--since", date_ago(2))

    def test_a_pending_run(self):
        self.state(marker=ago(3), pending={"run": "r1", "sessions": {}, "marker": ago(1)})
        self.refused("pending", "--out", self.out_folder())

    def test_a_state_file_that_cannot_be_read(self):
        wrong = ("{broken", "[]", json.dumps({"marker": "yesterday"}), json.dumps({"worktree_parents": "x"}),
                 json.dumps({"sessions": {"a": {}}}), json.dumps({"proposals": [{"run": "r"}]}),
                 json.dumps({"proposals": [proposal("a", answer="maybe")]}), json.dumps({"pending": {}}),
                 json.dumps({"marker": "2026-01-01T00:00:00"}),  # no time zone
                 json.dumps({"pending": {"run": "r", "marker": ago(1), "sessions": {"a": {}}}}),
                 json.dumps({"proposals": [proposal("a", answer=[])]}), json.dumps({"proposals": [proposal("a", answer={})]}))
        for content in wrong:
            with self.subTest(content):
                self.state(content)
                self.refused("state file cannot be read", "--out", self.out_folder(), "--since", date_ago(2))
                result = self.script("status", "--repo", self.main)
                self.assertEqual((result.returncode, result.stdout), (2, ""))
                self.assertIn("state file cannot be read", result.stderr)

    def test_a_repo_with_no_main_checkout(self):
        bare = os.path.join(self.root, "bare.git")
        self.git(self.root, "init", "-q", "--bare", bare)
        result = self.script("status", "--repo", bare)
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("no main checkout", result.stderr)

    def test_a_missing_parent_of_the_folder(self):
        out = os.path.join(self.root, "missing", "out")
        self.refused("does not exist", "--out", out, "--since", date_ago(2))

    def test_a_sessions_folder_that_cannot_be_read(self):
        self.write(os.path.join(self.config, "sessions"), "a file, not a folder")
        self.refused("cannot read", "--out", self.out_folder(), "--since", date_ago(2))

    def test_a_session_file_with_no_whole_process_id(self):
        content = json.dumps({"pid": 1.5, "sessionId": "x", "procStart": "1"})
        self.write(os.path.join(self.config, "sessions", "1.json"), content)
        self.refused("1.json", "--out", self.out_folder(), "--since", date_ago(2))

    def test_a_file_inside_the_repo_as_the_repo_path(self):
        path = self.write(os.path.join(self.main, "a-file"), "")
        result = self.script("status", "--repo", path)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_folder_that_cannot_be_made(self):
        out = os.path.join(self.root, "x" * 300)
        self.refused("--out", "--out", out, "--since", date_ago(2))

    @unittest.skipIf(os.geteuid() == 0, "root reads every folder")
    def test_a_folder_that_cannot_be_listed(self):
        out = self.folder("closed")
        os.chmod(out, 0)
        self.addCleanup(os.chmod, out, 0o700)
        result = self.script("collect", "--repo", self.main, "--out", out, "--since", date_ago(2))
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("--out", result.stderr)

    def test_a_transcript_folder_that_cannot_be_listed(self):
        for parts in (("projects", "loop"), ("projects", "p", "one", "subagents")):
            with self.subTest(parts):
                self.session("one", [row(self.main)])
                path = os.path.join(self.config, *parts)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                os.symlink(os.path.basename(path), path)  # a link to itself: listing it fails
                self.addCleanup(lambda link=path: os.path.islink(link) and os.unlink(link))
                self.refused("cannot be read", "--out", self.out_folder(), "--since", date_ago(2))
                os.unlink(path)

    def test_the_state_folder_of_a_path_with_dots_spaces_and_underscores(self):
        main = os.path.join(self.root, "repos", ".dot widget_v1.2")
        self.init_repo(main)
        folder = re.sub(r"[/. _]", "-", main.replace(self.root, "ROOT")).replace("ROOT", re.sub(r"[^A-Za-z0-9]", "-", self.root))
        self.assertTrue(folder.endswith("-repos--dot-widget-v1-2"), folder)
        state = {"marker": ago(3), "worktree_parents": [], "sessions": {}, "proposals": [], "pending": None}
        self.write(os.path.join(self.config, "projects", folder, "postmortem", "state.json"), json.dumps(state))
        result = self.script("status", "--repo", main)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["marker"], ago(3))

    def test_a_path_outside_a_git_repo(self):
        for command in (("status",), ("collect", "--out", self.out_folder(), "--since", date_ago(2))):
            with self.subTest(command[0]):
                result = self.script(*command, "--repo", self.folder("plain"))
                self.assertEqual((result.returncode, result.stdout), (2, ""))
                self.assertIn("not inside a git repo", result.stderr)

    def test_a_settings_file_that_cannot_be_read(self):
        for content in ("{broken", "[]", json.dumps({"cleanupPeriodDays": "7"}), json.dumps({"cleanupPeriodDays": -1})):
            with self.subTest(content):
                self.write(os.path.join(self.config, "settings.json"), content)
                self.refused("settings.json", "--out", self.out_folder(), "--since", date_ago(2))


class LostTest(PostmortemCase):
    def test_a_settings_file_with_no_cleanup_period_keeps_30_days(self):
        self.write(os.path.join(self.config, "settings.json"), json.dumps({"other": 1}))
        data = self.collect(since=40)
        self.assertTrue(ago(31) < data["lost"]["to"] < ago(29), data["lost"])

    def test_the_default_keeps_30_days(self):
        before = datetime.now(timezone.utc)
        data = self.collect(since=40)
        after = datetime.now(timezone.utc)
        self.assertEqual(data["lost"]["from"], data["range"]["from"])
        lost_to = datetime.fromisoformat(data["lost"]["to"].replace("Z", "+00:00"))
        # One second of room below: the script may cut the fraction of the time.
        self.assertTrue(before - timedelta(days=30, seconds=1) <= lost_to <= after - timedelta(days=30), data["lost"])
        self.assertEqual(self.output["lost"], data["lost"])
        self.assertIsNone(self.collect(since=20)["lost"])

    def test_cleanup_period_days_of_the_settings(self):
        self.write(os.path.join(self.config, "settings.json"), json.dumps({"cleanupPeriodDays": 10}))
        data = self.collect(since=20)
        self.assertTrue(ago(11) < data["lost"]["to"] < ago(9))
        self.assertIsNone(self.collect(since=5)["lost"])

    def test_the_ledgers_and_records_older_than_a_boot_inside_the_range_are_lost(self):
        with open("/proc/stat") as handle:
            boot = next(int(line.split()[1]) for line in handle if line.startswith("btime "))
        lost = self.collect(since=20000)["lost_at_boot"]
        self.assertEqual(datetime.fromisoformat(lost.replace("Z", "+00:00")).timestamp(), boot)
        self.assertEqual(self.output["lost_at_boot"], lost)
        self.state(marker=ago(0))
        self.assertIsNone(self.collect(since=None)["lost_at_boot"])


class ExportTest(PostmortemCase):
    def sources(self, data):
        self.assertEqual(self.output["unavailable"], data["unavailable"])
        return sorted({entry["source"] for entry in data["unavailable"]})

    def ledger(self, branch, line=None):
        """Writes a ledger of one round for `branch`, as the audit keys it."""
        origin = self.git(self.main, "remote", "get-url", "origin").strip()
        name = hashlib.sha256(f"{origin}\n{branch}".encode()).hexdigest()
        folder = os.path.join(self.tmp, "claude-workflow-audit")
        os.makedirs(folder, mode=0o700, exist_ok=True)
        event = {"kind": "link", "time": ago(1), "source": "feat/linked-source", "ticket": "T-1"}
        path = self.write(os.path.join(folder, f"ledger-{name}.jsonl"), (line or json.dumps(event)) + "\n")
        os.chmod(path, 0o600)

    def test_the_export_runs_for_the_branches_of_the_used_rows(self):
        self.session("one", [row(self.main, branch="feat/a"), row(branch="HEAD"), row(branch="feat/old", days=90)])
        data = self.collect()
        self.assertEqual(sorted(data["export"]["branches"]), ["HEAD", "feat/a"])
        self.assertIn("base_caps", data["export"])
        self.assertIn("worker_markers", data["export"])
        self.assertEqual(self.sources(data), ["ledgers"])  # no branch has a ledger

    def test_a_skipped_or_unattributed_session_gives_no_branch(self):
        self.session("read", [row(self.main, branch="feat/read")])
        self.session("running", [row(self.main, branch="feat/running")])
        self.running("running")
        self.session("unknown", [row(os.path.join(self.root, "old", "widget-main", "x"), branch="feat/unknown")])
        data = self.collect()
        self.assertEqual(sorted(data["export"]["branches"]), ["feat/read"])
        for name in ("feat/running", "feat/unknown"):
            self.assertNotIn(name, data["private_names"])

    def test_a_branch_with_a_ledger_is_available(self):
        self.ledger("feat/a")
        self.session("one", [row(self.main, branch="feat/a")])
        data = self.collect()
        self.assertEqual(data["export"]["branches"]["feat/a"]["events"][0]["source"], "feat/linked-source")
        self.assertEqual(self.sources(data), [])
        self.assertIn("feat/linked-source", data["private_names"])

    def test_a_ledger_that_cannot_be_used_is_not_available(self):
        self.ledger("feat/a", "{broken")
        self.session("one", [row(self.main, branch="feat/a")])
        data = self.collect()
        self.assertEqual(self.sources(data), ["ledgers"])
        self.assertIn("branch feat/a", data["unavailable"][0]["reason"])

    def test_the_export_is_called_with_the_main_checkout(self):
        for folder, command in ((self.main, "run-main"), (self.linked, "run-linked")):
            self.write(os.path.join(folder, "CLAUDE.md"), f"### Test command\n\n```\n{command}\n```\n")
            self.git(folder, "add", "CLAUDE.md")
            self.git(folder, "commit", "-q", "-m", "declare")
        self.session("one", [row(self.main, branch="feat/a")])
        data = self.collect(repo=self.linked)
        self.assertEqual(data["export"]["declared_test_command"], "run-main")
        self.assertEqual(data["repo"], self.main)

    def test_one_branch_with_a_ledger_means_that_ledgers_are_available(self):
        self.ledger("feat/a")
        self.session("one", [row(self.main, branch="feat/a"), row(branch="feat/none")])
        self.assertEqual(self.sources(self.collect()), [])

    def test_a_repo_with_a_remote_outside_github_is_not_a_repo_with_no_remote(self):
        self.git(self.main, "remote", "set-url", "origin", "https://git.invalid/acme-org/widget-app.git")
        self.session("one", [row(self.main, branch="feat/a")])
        self.assertNotIn("pull requests", self.sources(self.collect()))

    def test_the_branches_are_private_when_the_export_fails(self):
        folder = os.path.join(self.tmp, "claude-workflow-audit")
        os.makedirs(folder)
        os.chmod(folder, 0o755)
        self.session("one", [row(self.main, branch="feat/not-exported")])
        self.assertIn("feat/not-exported", self.collect()["private_names"])

    def test_no_branch_means_no_export_call(self):
        self.session("one", [row(self.main)])
        data = self.collect()
        self.assertIsNone(data["export"])
        self.assertEqual(self.sources(data), ["audit records", "declared test command", "ledgers", "worker markers"])

    def test_a_failed_export_call_gives_the_four_sources_and_the_run_goes_on(self):
        folder = os.path.join(self.tmp, "claude-workflow-audit")
        os.makedirs(folder)
        os.chmod(folder, 0o755)  # the audit refuses a folder that others can read
        self.session("one", [row(self.main, branch="feat/a")])
        data = self.collect()
        self.assertIsNone(data["export"])
        self.assertEqual(self.sources(data), ["audit records", "declared test command", "ledgers", "worker markers"])
        self.assertIn("unsafe runtime folder", data["unavailable"][0]["reason"])
        self.assertEqual(self.ids(data["sessions"]["read"]), ["one"])

    def test_record_files_that_cannot_be_read_are_counted_and_not_named(self):
        folder = os.path.join(self.tmp, "claude-workflow-audit")
        os.makedirs(folder, mode=0o700)
        self.write(os.path.join(folder, "a" * 40 + ".json"), "{broken")
        self.session("one", [row(self.main, branch="feat/a")])
        data = self.collect()
        self.assertEqual(self.sources(data), ["audit records", "ledgers"])
        self.assertNotIn("a" * 40, json.dumps(data["unavailable"]))


class LocalOnlyTest(PostmortemCase):
    origin = None

    def test_the_pull_requests_and_the_audit_records_are_not_available(self):
        self.session("one", [row(self.main, branch="main")])
        data = self.collect()
        sources = {entry["source"] for entry in data["unavailable"]}
        self.assertEqual(sources, {"pull requests", "audit records", "ledgers"})
        self.assertIsNotNone(data["export"])

    def test_the_ledgers_are_still_read(self):
        origin = "local-only\0" + os.path.realpath(os.path.join(self.main, ".git"))
        folder = os.path.join(self.tmp, "claude-workflow-audit")
        os.makedirs(folder, mode=0o700)
        name = hashlib.sha256(f"{origin}\nfeat/a".encode()).hexdigest()
        event = {"kind": "link", "time": ago(1), "source": "feat/linked-source", "ticket": "T-1"}
        os.chmod(self.write(os.path.join(folder, f"ledger-{name}.jsonl"), json.dumps(event) + "\n"), 0o600)
        self.session("one", [row(self.main, branch="feat/a")])
        data = self.collect()
        self.assertEqual(data["export"]["branches"]["feat/a"]["events"][0]["source"], "feat/linked-source")
        self.assertEqual({entry["source"] for entry in data["unavailable"]}, {"pull requests", "audit records"})

    def test_a_pr_link_row_names_another_repo(self):
        self.session("one", [row(os.path.join(self.main, "gone")), pr_link()])
        self.assertEqual(self.collect()["sessions"]["read"], [])


class PrivateNamesTest(PostmortemCase):
    def names(self, repo=None):
        return self.collect(repo=repo)["private_names"]

    def test_each_kind_of_private_name_is_in_the_run_data(self):
        removed = os.path.join(self.trees, "removed-tree")
        self.session("session-read", [row(removed, branch="feat/used"), row(os.path.join(self.trees, "second-tree", "src"), branch="feat/used")])
        self.session("session-running", [row(self.main)])
        self.running("session-running")
        self.session("session-unknown", [row(os.path.join(self.root, "old", "widget-main", "x"))])
        self.session("session-far", [row(self.folder("elsewhere"), branch="feat/far")])
        names = self.names()
        for name in ("acme-org", "widget-app", "widget-main", ORIGIN, "feat/linked", "feat-linked", "feat/used", "removed-tree",
                     "second-tree", "src", "session-read", "session-running", "session-unknown", self.home, "fakeuser"):
            with self.subTest(name):
                self.assertIn(name, names)
        for name in ("main", "HEAD", "config", "feat/far", "session-far", CALLER):
            with self.subTest(name):
                self.assertNotIn(name, names)

    def test_the_owner_of_a_remote_in_the_scp_form(self):
        for url in ("alias:acme-org/widget-app.git", "git@github.com:acme-org/widget-app.git",
                    "ssh://git@host.invalid/acme-org/widget-app"):
            with self.subTest(url):
                self.git(self.main, "remote", "set-url", "origin", url)
                names = self.names()
                self.assertIn("acme-org", names)
                self.assertIn("widget-app", names)

    def test_a_remote_that_is_a_local_path_gives_no_owner(self):
        self.git(self.main, "remote", "set-url", "origin", os.path.join(self.root, "parent-folder", "widget-app.git"))
        names = self.names()
        self.assertIn("widget-app", names)
        self.assertNotIn("parent-folder", names)

    def test_each_group_of_a_nested_owner_is_private(self):
        for url in ("https://git.invalid/acme-group/team/widget-app.git", "ssh://git@git.invalid:2222/acme-group/team/widget-app.git",
                    "git@git.invalid:acme-group/team/widget-app.git"):
            with self.subTest(url):
                self.git(self.main, "remote", "set-url", "origin", url)
                names = self.names()
                for name in ("acme-group", "team", "widget-app"):
                    self.assertIn(name, names)
                for name in ("git.invalid", "2222", "https", "ssh"):
                    self.assertNotIn(name, names)

    def test_a_removed_worktree_nested_in_the_main_checkout(self):
        self.session("one", [row(os.path.join(self.main, ".worktrees", "client-tree"))])
        self.assertIn("client-tree", self.names())

    def test_a_removed_worktree_below_a_parent_that_is_not_its_direct_parent(self):
        # The sibling worktree makes the folder above the main checkout and above itself a known parent.
        sibling = os.path.join(os.path.dirname(self.main), "sibling-tree")
        self.git(self.main, "worktree", "add", "-q", "-b", "feat/sibling", sibling)
        self.session("one", [row(os.path.join(self.main, ".claude", "worktrees", "client-tree")),
                             row(os.path.join(self.linked, ".claude", "worktrees", "inner-tree")),
                             row(os.path.join(sibling, "nested", "deep-tree"))])
        names = self.names()
        for name in ("client-tree", "inner-tree", "deep-tree"):
            with self.subTest(name):
                self.assertIn(name, names)

    def test_the_folder_below_a_known_parent_is_private_when_it_still_exists(self):
        self.folder("trees", "kept-folder")
        self.session("one", [row(os.path.join(self.trees, "kept-folder", "gone-folder")), pr_link()])
        self.assertIn("kept-folder", self.names())

    def test_removed_folders_nested_below_a_known_parent(self):
        self.session("one", [row(os.path.join(self.trees, "group-folder", "nested-tree")), pr_link()])
        names = self.names()
        for name in ("group-folder", "nested-tree"):
            with self.subTest(name):
                self.assertIn(name, names)

    def test_the_allowed_names_are_not_private(self):
        for branch in ("master", "develop"):
            self.git(self.main, "branch", branch)
            self.git(self.main, "worktree", "add", "-q", os.path.join(self.trees, "on-" + branch), branch)
        self.git(self.main, "worktree", "add", "-q", "--detach", os.path.join(self.trees, "detached"))
        self.session("one", [row(self.main, branch=branch) for branch in ("main", "master", "develop", "HEAD")])
        data = self.collect()
        self.assertEqual(sorted(data["export"]["branches"]), ["HEAD", "develop", "main", "master"])
        for name in ("main", "master", "develop", "HEAD", "config"):
            with self.subTest(name):
                self.assertNotIn(name, data["private_names"])

    def test_a_removed_worktree_below_an_unknown_parent(self):
        self.session("one", [row("/nowhere-kept/old-trees/first-tree/src"), row("/nowhere-kept/more/second-tree"), pr_link()])
        names = self.names()
        for name in ("first-tree", "second-tree"):
            with self.subTest(name):
                self.assertIn(name, names)

    def test_the_name_of_the_config_folder_is_allowed(self):
        self.session("one", [row(self.main, branch="config")])
        self.assertNotIn("config", self.names())

    def test_a_folder_beside_a_known_parent_is_not_below_it(self):
        self.session("one", [row(self.trees + "-old/beside-tree"), pr_link()])
        names = self.names()
        self.assertIn("beside-tree", names)
        self.assertNotIn("..", names)

    def test_the_names_of_an_exported_ledger(self):
        folder = os.path.join(self.tmp, "claude-workflow-audit")
        os.makedirs(folder, mode=0o700)
        record = {"remote_url": ORIGIN, "branch": "feat/a", "base": "release/secret-base", "time": ago(1)}
        self.write(os.path.join(folder, "a" * 40 + ".json"), json.dumps(record))
        os.chmod(os.path.join(folder, "a" * 40 + ".json"), 0o600)
        self.session("one", [row(self.main, branch="feat/a")])
        self.assertIn("release/secret-base", self.names())

    def test_a_run_on_the_config_repo_allows_its_name_its_owner_and_its_tracked_paths(self):
        config = self.folder("dot-config")
        self.init_repo(config, "https://github.com/cfg-owner/cfg-name.git")
        self.write(os.path.join(config, "hooks", "a.py"), "")
        self.git(config, "add", "hooks/a.py")
        self.git(config, "commit", "-q", "-m", "a")
        self.git(config, "checkout", "-q", "-b", "hooks/a.py")
        # A branch and a folder of the used rows that hold the repo and its owner stay allowed.
        self.config = self.env["CLAUDE_CONFIG_DIR"] = config
        self.session("cfg", [row(config, branch="cfg-name"), row(config, branch="cfg-owner")])
        names = self.names(repo=config)
        for name in ("cfg-owner", "cfg-name", "dot-config", "hooks/a.py"):  # dot-config: the config folder
            with self.subTest(name):
                self.assertNotIn(name, names)
        self.assertIn(self.home, names)


class StatusTest(PostmortemCase):
    def status(self, repo=None):
        before = self.snapshot()
        result = self.script("status", "--repo", repo or self.main)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.snapshot(), before)
        return json.loads(result.stdout)

    def test_no_state_file(self):
        self.assertEqual(self.status(), {"marker": None, "pending": None, "to_apply": [], "proposals": []})

    def test_the_repo_may_be_any_path_inside_it(self):
        self.state(marker=ago(3))
        self.assertEqual(self.status(self.linked)["marker"], ago(3))

    def test_the_marker_and_the_proposals_by_state(self):
        proposals = [
            proposal("old-applied", "r0", answer="accept", result="applied", link="https://example.invalid/1"),
            proposal("old-waiting", "r0", answer="accept"),
            proposal("old-failed", "r0", answer="accept", result="failed"),
            proposal("old-listed", "r0", answer="accept", result="listed"),
            proposal("old-rejected", "r0", answer="reject"),
            proposal("new-open"), proposal("new-change", answer="change", note="synthetic note"),
            proposal("new-accept", answer="accept"), proposal("new-reject", answer="reject"),
        ]
        self.state(marker=ago(3), proposals=proposals, pending={"run": "r1", "sessions": {}, "marker": ago(1)})
        status = self.status()
        ids = lambda entries: [entry["id"] for entry in entries]
        self.assertEqual(status["marker"], ago(3))
        self.assertEqual(status["pending"]["run"], "r1")
        self.assertEqual(ids(status["pending"]["open"]), ["new-open"])
        self.assertEqual(ids(status["pending"]["to-rewrite"]), ["new-change"])
        self.assertEqual(ids(status["pending"]["answered"]), ["new-accept", "new-reject"])
        self.assertEqual(ids(status["to_apply"]), ["old-waiting", "old-failed", "new-accept"])
        self.assertEqual(ids(status["proposals"]), ids(proposals))

    def test_each_proposal_has_every_field(self):
        full = {name: f"value of {name}" for name in FIELDS}
        full.update(answer="accept", result="failed")
        self.state(proposals=[full, proposal("short", "r2")], pending={"run": "r2", "sessions": {}, "marker": ago(1)})
        status = self.status()
        self.assertEqual(status["proposals"][0], full)
        for entry in (status["proposals"][1], status["pending"]["open"][0]):
            self.assertEqual(set(entry), set(FIELDS))
        self.assertEqual(status["to_apply"], [full])

    def test_collect_changes_no_stored_state(self):
        self.session("one", [row(self.main)])
        path = self.state(marker=ago(3))
        with open(path, "rb") as handle:
            before = handle.read()
        self.collect(since=None)
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), before)
        self.assertEqual(os.listdir(self.state_folder), ["state.json"])


if __name__ == "__main__":
    unittest.main()
