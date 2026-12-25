# Spec #1330 sections 4.1 to 4.9 (ticket #1338): which sessions `collect` reads, skips or counts as unattributed.
import json
import os
import unittest
from datetime import datetime, timedelta, timezone

from helper_postmortem import CALLER, OTHER_PAIR, PostmortemCase, ago, date_ago, pr_link, process_start, row


class MembershipCase(PostmortemCase):
    def read_ids(self, *arguments):
        return self.ids(self.collect(*arguments)["sessions"]["read"])


class StartFolderTest(MembershipCase):
    def test_a_session_in_the_main_checkout_or_in_a_worktree_belongs(self):
        inside = os.path.join(self.main, "src")
        os.makedirs(inside)
        self.session("in-main", [row(self.main)])
        self.session("in-folder", [row(inside)])
        self.session("in-linked", [row(self.linked)])
        self.assertEqual(self.read_ids(), ["in-folder", "in-linked", "in-main"])

    def test_the_first_row_with_a_cwd_gives_the_start_folder(self):
        elsewhere = self.folder("elsewhere")
        self.session("moved-out", [row(), row(self.main), row(elsewhere)])
        self.session("moved-in", [row(elsewhere), row(self.main)])
        self.assertEqual(self.read_ids(), ["moved-out"])

    def test_another_repo_nested_in_the_main_checkout_does_not_belong(self):
        nested = os.path.join(self.main, "vendor", "nested")
        self.init_repo(nested)
        self.session("nested", [row(nested)])
        data = self.collect()
        self.assertEqual(data["sessions"], {"read": [], "skipped": [], "unattributed": []})

    def test_a_removed_folder_in_the_repo_belongs(self):
        self.session("removed", [row(os.path.join(self.main, "gone"))])
        self.assertEqual(self.read_ids(), ["removed"])

    def test_a_removed_folder_whose_nearest_existing_parent_is_another_repo_does_not_belong(self):
        nested = os.path.join(self.main, "vendor", "nested")
        self.init_repo(nested)
        self.session("under-nested", [row(os.path.join(nested, "gone", "deeper"))])
        self.assertEqual(self.read_ids(), [])

    def test_a_removed_nested_repo_with_no_pr_link_row_belongs(self):
        # CM48, a recorded limit: nothing on the disk shows that the removed folder was another repo.
        self.session("was-nested", [row(os.path.join(self.main, "vendor", "removed-repo"))])
        self.assertEqual(self.read_ids(), ["was-nested"])

    def test_a_removed_folder_in_the_repo_with_a_pr_link_of_another_repo_does_not_belong(self):
        self.session("removed", [row(os.path.join(self.main, "gone")), pr_link(OTHER_PAIR)])
        self.assertEqual(self.read_ids(), [])


class ConfigFolderTest(MembershipCase):
    def test_the_config_folder_is_dot_claude_in_the_home_folder_by_default(self):
        self.config = os.path.join(self.home, ".claude")
        self.session("one", [row(self.main)])
        for value in (None, ""):
            with self.subTest(value):
                if value is None:
                    del self.env["CLAUDE_CONFIG_DIR"]
                else:
                    self.env["CLAUDE_CONFIG_DIR"] = value
                self.assertEqual(self.read_ids(), ["one"])


    def test_an_existing_folder_of_the_repo_belongs_with_a_pr_link_of_another_repo(self):
        self.session("opened-elsewhere", [row(self.main), pr_link(OTHER_PAIR)])
        self.assertEqual(self.read_ids(), ["opened-elsewhere"])

    def test_a_subagent_transcript_gives_the_start_folder_when_the_main_one_has_none(self):
        self.session("one", [row()])
        self.subagent("one", [row(self.main)])
        self.assertEqual(self.read_ids(), ["one"])

    def test_the_cwd_of_the_main_transcript_goes_before_the_cwd_of_a_subagent(self):
        self.session("one", [row(self.main)])
        self.subagent("one", [row(self.folder("elsewhere"))])
        self.assertEqual(self.read_ids(), ["one"])


class PrLinkTest(MembershipCase):
    def test_a_removed_folder_with_pr_links_of_this_repo_only_belongs(self):
        self.session("linked", [row("/nowhere/x/y"), pr_link(), pr_link("Acme-Org/Widget-App")])
        self.assertEqual(self.read_ids(), ["linked"])

    def test_pr_links_that_name_two_repos_do_not_belong(self):
        self.session("two", [row("/nowhere/x/y"), pr_link(), pr_link(OTHER_PAIR)])
        data = self.collect()
        self.assertEqual(data["sessions"]["read"], [])
        self.assertEqual(data["sessions"]["unattributed"], [{"parent": "/nowhere/x", "sessions": 1, "question": False}])

    def test_each_form_of_the_origin_url_matches_the_pr_link_rows(self):
        self.session("linked", [row("/nowhere/x/y"), pr_link()])
        for url in ("git@github.com:acme-org/widget-app.git", "ssh://git@github.com/acme-org/widget-app.git",
                    "https://github.com/Acme-Org/Widget-App.git"):
            with self.subTest(url):
                self.git(self.main, "remote", "set-url", "origin", url)
                self.assertEqual(self.read_ids(), ["linked"])

    def test_a_pr_link_row_before_the_from_time_counts(self):
        self.session("old-link", [pr_link(OTHER_PAIR, days=90), row(os.path.join(self.trees, "gone"))])
        self.assertEqual(self.read_ids(), [])

    def test_an_existing_folder_outside_the_repo_does_not_belong_by_its_pr_link(self):
        self.session("outside", [row(self.folder("elsewhere")), pr_link()])
        self.assertEqual(self.read_ids(), [])


class WorktreeParentTest(MembershipCase):
    def test_a_removed_folder_below_a_known_worktree_parent_belongs(self):
        self.session("gone", [row(os.path.join(self.trees, "gone"))])
        self.assertEqual(self.read_ids(), ["gone"])

    def test_a_parent_that_holds_a_worktree_of_another_repo_does_not_give_the_repo(self):
        self.init_repo(os.path.join(self.trees, "foreign"))
        self.session("gone", [row(os.path.join(self.trees, "gone"))])
        data = self.collect()
        self.assertEqual(data["sessions"]["read"], [])
        self.assertEqual(data["sessions"]["unattributed"], [{"parent": self.trees, "sessions": 1, "question": False}])

    def test_a_parent_that_holds_a_linked_worktree_of_another_repo_does_not_give_the_repo(self):
        other = os.path.join(self.root, "repos", "other-app")
        self.init_repo(other)
        self.git(other, "worktree", "add", "-q", "-b", "feat/foreign", os.path.join(self.trees, "foreign"))
        self.session("gone", [row(os.path.join(self.trees, "gone"))])
        self.assertEqual(self.read_ids(), [])

    def test_the_parent_of_the_main_checkout_is_no_known_worktree_parent(self):
        self.session("sibling", [row(os.path.join(os.path.dirname(self.main), "gone"))])
        data = self.collect()
        self.assertEqual(data["sessions"], {"read": [], "skipped": [], "unattributed": []})

    def test_a_pr_link_of_another_repo_below_a_known_parent_does_not_belong(self):
        self.session("other", [row(os.path.join(self.trees, "gone")), pr_link(OTHER_PAIR)])
        self.session("two", [row(os.path.join(self.trees, "also-gone")), pr_link(OTHER_PAIR), pr_link()])
        data = self.collect()
        self.assertEqual(data["sessions"]["read"], [])
        self.assertEqual(data["sessions"]["unattributed"], [{"parent": self.trees, "sessions": 2, "question": False}])

    def test_a_parent_given_through_a_link_is_the_folder_itself(self):
        parent = self.folder("kept")
        link = os.path.join(self.root, "link-to-kept")
        os.symlink(parent, link)
        self.session("gone", [row(os.path.join(parent, "gone"))])
        self.assertEqual(self.read_ids("--worktree-parent", link), ["gone"])

    def test_the_parents_in_the_state_are_known(self):
        stored = os.path.join(self.root, "old-trees")
        self.session("gone", [row(os.path.join(stored, "gone"))])
        self.state(worktree_parents=[stored])
        self.assertEqual(self.read_ids(), ["gone"])


class UnattributedTest(MembershipCase):
    def unattributed(self, *arguments):
        return self.collect(*arguments)["sessions"]["unattributed"]

    def test_a_parent_named_as_the_main_checkout_is_a_question_and_counts_each_session(self):
        parent = os.path.join(self.root, "old", "widget-main")
        self.session("one", [row(os.path.join(parent, "a"))])
        self.session("two", [row(os.path.join(parent, "b"))])
        self.assertEqual(self.unattributed(), [{"parent": parent, "sessions": 2, "question": True}])
        self.assertEqual(self.output["unattributed"], [{"parent": parent, "sessions": 2, "question": True}])
        self.assertNotIn(os.path.join(parent, "a"), json.dumps(self.output))

    def test_one_session_with_no_pr_link_makes_the_parent_a_question(self):
        parent = os.path.join(self.root, "old", "widget-main")
        self.session("a-unlinked", [row(os.path.join(parent, "a"))])
        self.session("b-linked", [row(os.path.join(parent, "b")), pr_link(OTHER_PAIR)])
        self.assertEqual(self.unattributed(), [{"parent": parent, "sessions": 2, "question": True}])

    def test_a_parent_with_only_pr_linked_sessions_is_no_question(self):
        parent = os.path.join(self.root, "old", "widget-main")
        self.session("one", [row(os.path.join(parent, "a")), pr_link(OTHER_PAIR)])
        self.assertEqual(self.unattributed(), [{"parent": parent, "sessions": 1, "question": False}])

    def test_another_removed_folder_is_not_named(self):
        self.session("elsewhere", [row("/nowhere/x/y")])
        self.session("foreign-pr", [row("/nowhere/x/z"), pr_link(OTHER_PAIR)])
        self.assertEqual(self.unattributed(), [])

    def test_only_sessions_with_used_rows_count(self):
        parent = os.path.join(self.root, "old", "widget-main")
        self.session("old", [row(os.path.join(parent, "a"), days=90)])
        self.assertEqual(self.unattributed(), [])

    def test_worktree_parent_makes_the_sessions_of_the_parent_belong(self):
        parent = os.path.join(self.root, "old", "widget-main")
        self.session("one", [row(os.path.join(parent, "a"))])
        data = self.collect("--worktree-parent", parent)
        self.assertEqual(self.ids(data["sessions"]["read"]), ["one"])
        self.assertEqual(data["sessions"]["unattributed"], [])
        self.assertFalse(os.path.exists(self.state_folder))

    def test_worktree_parent_may_be_given_twice(self):
        for name in ("a", "b"):
            self.session(name, [row(os.path.join(self.root, name, "tree"))])
        arguments = ("--worktree-parent", os.path.join(self.root, "a"), "--worktree-parent", os.path.join(self.root, "b"))
        self.assertEqual(self.read_ids(*arguments), ["a", "b"])


class RunningTest(MembershipCase):
    def setUp(self):
        super().setUp()
        self.session("one", [row(self.main)])

    def skipped(self):
        data = self.collect()
        return self.ids(data["sessions"]["skipped"]), self.ids(data["sessions"]["read"])

    def test_a_live_process_means_that_the_session_runs(self):
        self.running("one")
        self.assertEqual(self.skipped(), (["one"], []))
        self.assertEqual(self.output["skipped"], ["one"])

    def test_a_process_id_with_another_start_time_is_not_the_session(self):
        self.running("one", start=str(int(process_start(os.getpid())) + 1))
        self.assertEqual(self.skipped(), ([], ["one"]))

    def test_a_dead_process_is_not_the_session(self):
        self.running("one", pid=2 ** 30, start="1")
        self.assertEqual(self.skipped(), ([], ["one"]))

    def test_the_calling_session_always_runs(self):
        self.session(CALLER, [row(self.main)])
        self.assertEqual(self.skipped(), ([CALLER], ["one"]))

    def test_a_running_session_of_another_repo_is_not_named(self):
        self.session("far", [row(self.folder("elsewhere"))])
        self.running("far")
        self.assertEqual(self.skipped(), ([], ["one"]))
        self.assertNotIn("far", json.dumps(self.output["skipped"]))

    def test_a_missing_session_id_variable_refuses(self):
        for value in ("", None):
            with self.subTest(value):
                if value is None:
                    del self.env["CLAUDE_CODE_SESSION_ID"]
                else:
                    self.env["CLAUDE_CODE_SESSION_ID"] = value
                self.refused("CLAUDE_CODE_SESSION_ID", "--out", self.out_folder(), "--since", date_ago(30))

    def test_a_file_that_disappears_during_the_read_means_that_the_session_ended(self):
        # A link with no target is listed and is gone at the read.
        os.makedirs(os.path.join(self.config, "sessions"))
        os.symlink(os.path.join(self.root, "no-file"), os.path.join(self.config, "sessions", "2.json"))
        self.assertEqual(self.skipped(), ([], ["one"]))

    def test_a_file_that_cannot_be_read_refuses_and_is_named(self):
        cases = ("{not json", "[]", json.dumps({"sessionId": "one"}))
        for content in cases:
            with self.subTest(content):
                path = self.write(os.path.join(self.config, "sessions", "3.json"), content)
                self.refused(path, "--out", self.out_folder(), "--since", date_ago(30))

    def test_another_file_of_the_folder_is_not_read(self):
        self.write(os.path.join(self.config, "sessions", "3.key"), "{not json")
        self.assertEqual(self.skipped(), ([], ["one"]))


class UsedRowsTest(MembershipCase):
    def entries(self, data):
        return {entry["id"]: entry for entry in data["sessions"]["read"]}

    def test_the_from_time_of_the_state_is_the_first_rule(self):
        self.session("one", [row(self.main, days=5), row(days=2)])
        self.state(marker=ago(10), sessions={"one": {"from": ago(3)}})
        entry = self.entries(self.collect(since=None))["one"]
        self.assertEqual(entry["from"], ago(3))
        self.assertEqual(entry["last"], ago(2))

    def test_the_marker_is_the_second_rule(self):
        self.session("one", [row(self.main, days=12), row(days=2)])
        self.session("old", [row(self.main, days=12)])
        self.state(marker=ago(10))
        entries = self.entries(self.collect(since=None))
        self.assertEqual(list(entries), ["one"])
        self.assertEqual(entries["one"]["from"], ago(10))

    def test_the_start_of_the_start_date_is_the_third_rule(self):
        self.session("one", [row(self.main, days=40), row(days=2)])
        self.session("old", [row(self.main, days=40)])
        entries = self.entries(self.collect(since=30))
        self.assertEqual(list(entries), ["one"])
        midnight = datetime.strptime(date_ago(30), "%Y-%m-%d").astimezone()
        self.assertEqual(datetime.fromisoformat(entries["one"]["from"].replace("Z", "+00:00")), midnight)

    def test_a_row_at_the_from_time_is_not_used(self):
        # The from time of a read session is the time of its last read row, so that row must not count again.
        stored, marker = ago(3), ago(10)
        self.session("by-state", [row(self.main, days=5), {**row(), "timestamp": stored}])
        self.session("by-marker", [{**row(self.main), "timestamp": marker}])
        self.state(marker=marker, sessions={"by-state": {"from": stored}})
        self.assertEqual(self.collect(since=None)["sessions"]["read"], [])

    def test_the_range_ends_when_collect_started(self):
        self.session("one", [row(self.main, days=2), row(days=-1)])
        self.session("later", [row(self.main, days=-1)])
        self.state(marker=ago(10))
        before = datetime.now(timezone.utc) - timedelta(seconds=1)
        data = self.collect(since=None)
        self.assertEqual(data["range"]["from"], ago(10))
        ended = datetime.fromisoformat(data["range"]["to"].replace("Z", "+00:00"))
        self.assertTrue(before <= ended <= datetime.now(timezone.utc))
        self.assertEqual(self.entries(data)["one"]["last"], ago(2))
        self.assertEqual(list(self.entries(data)), ["one"])

    def test_a_parent_added_in_a_later_run_leaves_the_rows_before_the_marker_unread(self):
        parent = os.path.join(self.root, "old", "widget-main")
        self.session("before", [row(os.path.join(parent, "a"), days=12)])
        self.session("across", [row(os.path.join(parent, "b"), days=12), row(days=2)])
        self.state(marker=ago(10))
        entries = self.entries(self.collect("--worktree-parent", parent, since=None))
        self.assertEqual(list(entries), ["across"])
        self.assertEqual(entries["across"]["from"], ago(10))

    def test_a_skipped_session_keeps_the_from_time_of_this_run(self):
        self.session("one", [row(self.main, days=2)])
        self.running("one")
        self.state(marker=ago(10), sessions={"one": {"from": ago(5), "skipped": True}})
        self.assertEqual(self.collect(since=None)["sessions"]["skipped"], [{"id": "one", "from": ago(5)}])

    def test_the_used_rows_of_a_subagent_transcript_make_the_session_part_of_the_run(self):
        main = self.session("one", [row(self.main, days=40)])
        sub = self.subagent("one", [row(self.main, days=2, branch="feat/sub")])
        data = self.collect()
        entry = self.entries(data)["one"]
        self.assertEqual(entry["files"], [main, sub])
        self.assertEqual(entry["last"], ago(2))
        self.assertIn("feat/sub", data["private_names"])

    def test_the_last_time_is_the_latest_one_in_any_order(self):
        self.session("one", [row(self.main, days=2), row(days=5)])
        self.assertEqual(self.entries(self.collect())["one"]["last"], ago(2))

    def test_the_invalid_rows_of_all_sessions_are_added(self):
        self.session("one", [row(self.main), "{broken"])
        self.session("two", [row(self.main), "{broken", "{broken"])
        self.assertEqual(self.collect()["invalid_rows"], 3)

    def test_invalid_rows_of_the_read_sessions_are_counted(self):
        self.session("one", [row(self.main), "{broken", "[1, 2]", ""])
        self.subagent("one", ["also broken"])
        self.session("far", [row(self.folder("elsewhere")), "{broken"])
        data = self.collect()
        self.assertEqual(data["invalid_rows"], 3)
        self.assertEqual(self.output["invalid_rows"], 3)
        self.assertEqual(self.ids(data["sessions"]["read"]), ["one"])

    def test_bytes_that_are_not_text_are_one_invalid_row(self):
        path = self.session("one", [row(self.main)])
        with open(path, "ab") as handle:
            handle.write(b"\xff\xfe\n")
        self.assertEqual(self.collect()["invalid_rows"], 1)

    def test_a_transcript_that_cannot_be_read_refuses(self):
        self.session("one", [row(self.main)])
        os.makedirs(os.path.join(self.config, "projects", "p", "two.jsonl"))
        self.refused("two.jsonl", "--out", self.out_folder(), "--since", date_ago(30))

    def test_a_session_of_an_earlier_postmortem_is_read_like_all_others(self):
        self.session("earlier", [row(self.main, content="/postmortem"), row()])
        self.assertEqual(self.read_ids(), ["earlier"])


if __name__ == "__main__":
    unittest.main()
