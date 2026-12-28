"""Tests of the commands `answer`, `replace`, `text`, `apply` and `result` (spec #1330, 2.4, 2.5, 5.4, 5.8, 9.1, 10.1, 10.5, 10.6, and
the row C34 of section 12)."""
import glob
import json
import os
import resource
import stat
import subprocess
import sys
import unittest

from helper_postmortem import SCRIPT, date_ago, typed
from test_postmortem_propose import CONFIG_ISSUE, CONFIG_ORIGIN, ISSUE, ProposeCase

SECRET = "ghp_" + "a1B2c3D4e5" * 4
LINK = "https://github.com/acme-org/widget-app/issues/44"


class AnswerCase(ProposeCase):
    """A state with one pending run of one or more proposals, made by the script itself."""

    def pending(self, *problems, rows=()):
        """Runs `collect` and `propose`, and returns the ids of the proposals in their order."""
        self.rows(*rows)
        self.run_of()
        self.propose(*problems)
        return self.answered["proposals"]

    def correction(self, title="a problem", **keys):
        """A problem that always gets a proposal."""
        return self.problem(title, kind="correction", texts=[self.guide], quotes=[f"The {title} uses make."], **keys)

    def memory_problem(self, edits, title="a problem", **keys):
        return self.correction(title, target=self.note, text=edits, **keys)

    def add(self, new, old="", file=None):
        return {"file": file or self.note, "old": old, "new": new}

    def command(self, name, *arguments, env=None):
        done = self.script(name, "--repo", self.main, *arguments, env=env)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def fails(self, reason, name, *arguments):
        """The command refuses: exit code 2, the reason on stderr, nothing written."""
        before = self.snapshot()
        done = self.script(name, "--repo", self.main, *arguments)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertEqual(done.stdout, "")
        self.assertIn(reason, done.stderr)
        self.assertEqual(self.snapshot(), before)

    def limited(self, size, name, *arguments):
        """The command, when it cannot write a file larger than `size` bytes."""
        def limit():
            resource.setrlimit(resource.RLIMIT_FSIZE, (size, size))
        return subprocess.run([sys.executable, "-I", SCRIPT, name, "--repo", self.main, *arguments], env=self.env,
                              capture_output=True, text=True, preexec_fn=limit, timeout=120)

    def large_state(self):
        """Makes the state much larger than the report and returns a size that the report fits and the state does not."""
        state = self.stored()
        state["private_names"]["r0"] = ["x" * 20000]
        self.state(json.dumps(state))
        return len(self.report_text().encode()) + 2000

    def command_on(self, repo, name, *arguments):
        done = self.script(name, "--repo", repo, *arguments)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def note_file(self, content):
        return self.write(os.path.join(self.root, "note.txt"), content)

    def answer(self, identifier, answer="accept", note=None):
        extra = [] if note is None else ["--note-file", self.note_file(note)]
        return self.command("answer", "--id", identifier, "--answer", answer, *extra)

    def text_file(self, content):
        if not isinstance(content, str):
            content = json.dumps(content)
        return self.write(os.path.join(self.root, "new-text.txt"), content)

    def replace(self, identifier, content, *options):
        return self.command("replace", "--id", identifier, "--text-file", self.text_file(content), *options)

    def proposal(self, identifier):
        return next(item for item in self.stored()["proposals"] if item["id"] == identifier)

    def report_text(self):
        paths = glob.glob(os.path.join(self.state_folder, "*-r1.md"))
        self.assertEqual(len(paths), 1)
        with open(paths[0]) as handle:
            return handle.read()

    def proposal_part(self):
        return self.report_text().split("\n## Proposals\n", 1)[1]

    def content(self, path):
        with open(path, newline="") as handle:
            return handle.read()


class AnswerTest(AnswerCase):
    """2.4, 5.4."""

    def two(self):
        return self.pending(self.correction("first"), self.correction("second"))

    def test_an_answer_is_stored_with_its_time(self):
        first, _ = self.two()
        output = self.answer(first, "accept")
        self.assertTrue(output["pending"])
        stored = self.proposal(first)
        self.assertEqual(stored["answer"], "accept")
        self.assertRegex(stored["answered"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d")
        self.assertIsNone(stored["note"])
        self.assertIn("answer: accept", self.proposal_part())
        self.assertIn(f"answered: {stored['answered']}", self.proposal_part())

    def test_the_marker_and_the_sessions_move_with_the_last_answer_and_not_before(self):
        first, second = self.two()
        pending = self.stored()["pending"]
        for identifier, answer, note in ((first, "accept", None), (second, "change", "shorter")):
            self.answer(identifier, answer, note)
            self.assertIsNone(self.stored()["marker"])
            self.assertEqual(self.stored()["sessions"], {})
            self.assertEqual(self.stored()["pending"], pending)
        self.replace(second, "shorter text")
        self.assertIsNone(self.stored()["marker"])
        output = self.answer(second, "reject")
        self.assertFalse(output["pending"])
        state = self.stored()
        self.assertEqual(state["marker"], pending["marker"])
        self.assertEqual(state["sessions"], pending["sessions"])
        self.assertIsNone(state["pending"])

    def test_the_states_of_a_proposal(self):
        first, second = self.two()
        states = lambda: {key: [item["id"] for item in value]
                          for key, value in self.command("status")["pending"].items() if key != "run"}
        self.assertEqual(states(), {"open": [first, second], "to-rewrite": [], "answered": []})
        self.answer(first, "change", "shorter")
        self.assertEqual(states(), {"open": [second], "to-rewrite": [first], "answered": []})
        self.replace(first, "shorter")
        self.assertEqual(states(), {"open": [first, second], "to-rewrite": [], "answered": []})
        self.answer(first, "reject")
        self.assertEqual(states(), {"open": [second], "to-rewrite": [], "answered": [first]})

    def test_an_entry_of_a_session_with_no_transcript_is_removed_at_the_move(self):
        identifier, = self.pending(self.correction())
        state = self.stored()
        state["sessions"] = {"gone": {"from": "2026-01-01T00:00:00Z"}}
        self.state(json.dumps(state))
        self.answer(identifier)
        self.assertNotIn("gone", self.stored()["sessions"])

    def test_it_refuses_an_unknown_id_and_a_proposal_that_is_not_open(self):
        first, second = self.two()
        self.fails("unknown proposal", "answer", "--id", "r9-p1", "--answer", "accept")
        self.answer(first, "accept")
        self.fails("not open", "answer", "--id", first, "--answer", "reject")
        self.answer(second, "change", "shorter")
        self.fails("not open", "answer", "--id", second, "--answer", "accept")

    def test_a_proposal_of_an_earlier_run_is_not_open(self):
        self.state(proposals=[self.earlier(answer=None, result=None)])
        self.fails("not open", "answer", "--id", "r0-p1", "--answer", "accept")

    def test_it_refuses_change_with_no_note_and_an_unknown_answer(self):
        first, _ = self.two()
        self.fails("needs the note", "answer", "--id", first, "--answer", "change")
        self.fails("needs the note", "answer", "--id", first, "--answer", "change", "--note-file", self.note_file(" \n"))
        missing = os.path.join(self.root, "missing.txt")
        self.fails("cannot be read", "answer", "--id", first, "--answer", "change", "--note-file", missing)
        self.fails("invalid choice", "answer", "--id", first, "--answer", "maybe")

    def test_a_secret_in_the_note_is_masked_in_the_report(self):
        first, _ = self.two()
        self.answer(first, "change", f"use the token\n{SECRET}")
        self.assertNotIn(SECRET, self.report_text())
        self.assertIn("note:", self.proposal_part())
        self.assertIn("  > use the token", self.proposal_part())

    def test_the_report_keeps_each_proposal_of_its_run_and_no_other(self):
        self.state(proposals=[self.earlier()])
        first, second = self.two()
        self.answer(first)
        self.assertIn(f"### {second}:", self.proposal_part())
        self.assertNotIn("r0-p1", self.proposal_part())

    def test_each_command_writes_the_report_of_the_run_of_the_proposal(self):
        earlier, = self.pending(self.correction("first"))
        self.answer(earlier)
        self.run_of()
        later, = self.propose(self.correction("second"))
        reports = [glob.glob(os.path.join(self.state_folder, f"*-r{number}.md"))[0] for number in (1, 2)]
        untouched = self.content(reports[1])
        self.command("result", "--id", earlier, "--result", "listed")
        self.assertIn("result: listed", self.content(reports[0]))
        self.assertEqual(self.content(reports[1]), untouched)
        self.answer(later)
        self.assertIn("answer: accept", self.content(reports[1]))
        self.assertNotIn(f"### {later}:", self.content(reports[0]))

    def test_a_state_with_a_wrong_form_of_the_checks_refuses(self):
        for value in ([], {"r1-p1": "x"}):
            with self.subTest(value=value):
                self.state(rewrite_checks=value)
                self.fails("rewrite_checks", "answer", "--id", "r1-p1", "--answer", "accept")

    def test_the_part_before_the_proposals_stays(self):
        first, _ = self.two()
        before = self.report_text().split("\n## Proposals\n")[0]
        self.answer(first)
        self.assertEqual(self.report_text().split("\n## Proposals\n")[0], before)

    def test_a_state_that_cannot_be_read_refuses_each_command(self):
        self.state("not json")
        for arguments in (("answer", "--id", "r1-p1", "--answer", "accept"), ("replace", "--id", "r1-p1", "--text-file", "x"),
                          ("text", "--id", "r1-p1", "--to", os.path.join(self.root, "x")), ("apply", "--id", "r1-p1"),
                          ("result", "--id", "r1-p1", "--result", "applied")):
            with self.subTest(command=arguments[0]):
                self.fails("the state file cannot be read", *arguments)

    def test_a_report_that_could_not_be_put_back_is_never_replaced(self):
        identifier, = self.pending(self.correction(text="long " * 6000))
        self.answer(identifier, "change", "shorter")
        report = len(self.report_text().encode())
        state = self.stored()
        state["private_names"]["r0"] = ["x" * report]  # the state is larger than the old report
        self.state(json.dumps(state))
        written = self.text_file("short")
        before = self.snapshot()
        done = self.limited(report - 10000, "replace", "--id", identifier, "--text-file", written)  # only the new report fits
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertEqual(self.snapshot(), before)

    def test_a_removed_report_stops_no_command(self):
        first, _ = self.two()
        os.unlink(glob.glob(os.path.join(self.state_folder, "*-r1.md"))[0])
        self.assertIsNone(self.answer(first)["report"])
        self.assertEqual(self.proposal(first)["answer"], "accept")

    def test_a_state_that_cannot_be_written_keeps_the_report(self):
        first, _ = self.two()
        size = self.large_state()
        before = self.snapshot()
        done = self.limited(size, "answer", "--id", first, "--answer", "accept")
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("cannot be written", done.stderr)
        self.assertEqual(self.snapshot(), before)


class TextTest(AnswerCase):
    """2.5: `text` writes each file form and `replace` reads it."""

    def round_trip(self, identifier, expected):
        target = os.path.join(self.root, "written.txt")
        self.command("text", "--id", identifier, "--to", target)
        written = self.content(target)
        self.assertEqual(written, expected)
        self.answer(identifier, "change", "again")
        before = self.proposal(identifier)["text"]
        self.command("replace", "--id", identifier, "--text-file", target)
        self.assertEqual(self.proposal(identifier)["text"], before)
        self.assertIsNone(self.proposal(identifier)["answer"])
        self.assertIsNone(self.proposal(identifier)["answered"])

    def test_edit_memory(self):
        edits = [self.add("second line", old="first line"), self.add("third")]
        identifier, = self.pending(self.memory_problem(edits))
        self.round_trip(identifier, json.dumps(self.proposal(identifier)["text"], indent=1) + "\n")

    def test_new_issue(self):
        text = self.issue_text("Line one.\n\nLine two.\n")
        identifier, = self.pending(self.correction(target="docs/guide.md", text=text))
        self.round_trip(identifier, "fix the gate\n\nLine one.\n\nLine two.\n")

    def test_comment(self):
        identifier, = self.pending(self.correction(issue={"link": ISSUE, "state": "open"}, text="one\r\ntwo"))
        self.assertEqual(self.proposal(identifier)["action"], "comment")
        self.round_trip(identifier, "one\r\ntwo")

    def test_list(self):
        identifier, = self.pending(self.correction(text="do this\n"))
        self.assertEqual(self.proposal(identifier)["action"], "list")
        self.round_trip(identifier, "do this\n")

    def test_it_refuses_an_unknown_id_and_a_file_that_cannot_be_written(self):
        identifier, = self.pending(self.correction())
        self.fails("unknown proposal", "text", "--id", "r9-p1", "--to", os.path.join(self.root, "x"))
        self.fails("cannot be written", "text", "--id", identifier, "--to", os.path.join(self.root, "no", "x"))
        self.fails("cannot be written", "text", "--id", identifier, "--to", self.root)


class ReplaceTest(AnswerCase):
    """2.4, 10.1, 10.5 and C34."""

    def changed(self, *problems):
        identifier = self.pending(*problems)[0]
        self.answer(identifier, "change", "other words")
        return identifier

    def refuses_text(self, reason, identifier, content, *options):
        written = self.text_file(content)
        self.fails(reason, "replace", "--id", identifier, "--text-file", written, *options)

    def test_it_refuses_a_proposal_that_is_not_to_rewrite(self):
        identifier, = self.pending(self.correction())
        self.fails("unknown proposal", "replace", "--id", "r9-p1", "--text-file", self.text_file("x"))
        self.refuses_text("is not to-rewrite", identifier, "x")
        self.answer(identifier)
        self.refuses_text("is not to-rewrite", identifier, "x")

    def test_an_unknown_action_is_refused(self):
        identifier = self.changed(self.correction())
        self.refuses_text("invalid choice", identifier, "x", "--action", "bogus")

    def test_a_proposal_of_an_earlier_run_is_not_to_rewrite(self):
        self.state(proposals=[self.earlier(answer="change", result=None)])
        self.refuses_text("is not to-rewrite", "r0-p1", "x")

    def test_the_new_target_and_issue_are_kept_for_the_next_replace(self):
        identifier = self.changed(self.correction(issue={"link": ISSUE, "state": "open"}, text="a comment"))
        self.replace(identifier, "words", "--action", "list", "--target", self.note, "--issue", LINK)
        self.assertEqual(self.proposal(identifier)["issue"], LINK)
        self.answer(identifier, "change", "as a memory edit")
        self.replace(identifier, [self.add("x")], "--action", "edit-memory")
        self.assertEqual(self.proposal(identifier)["action"], "edit-memory")

    def test_it_refuses_a_text_of_another_form(self):
        issue = self.changed(self.correction(target="docs/guide.md", text=self.issue_text()))
        for content in ("only a title", "title\nbody", "title\nbody\nmore", "title\n\n ", "\n\nbody"):
            with self.subTest(content=content):
                self.refuses_text("title of one line and a body", issue, content)
        self.fails("cannot be read", "replace", "--id", issue, "--text-file", os.path.join(self.root, "missing"))

    def test_it_refuses_memory_edits_of_another_form_and_outside_the_folder(self):
        identifier = self.changed(self.memory_problem([self.add("x")]))
        for content in ("not json", "{}", "[]", [{"file": self.note, "old": ""}]):
            with self.subTest(content=content):
                self.refuses_text("list of edits", identifier, content)
        self.refuses_text("not inside the memory/ folder", identifier, [self.add("x", file=self.guide)])

    def test_it_refuses_a_blank_text(self):
        identifier = self.changed(self.correction())
        self.refuses_text("is a text", identifier, " \n")

    def test_the_action_and_the_target_change(self):
        identifier = self.changed(self.correction())
        self.replace(identifier, "fix it\n\nThe body.", "--action", "new-issue", "--target", "docs/guide.md")
        stored = self.proposal(identifier)
        self.assertEqual((stored["action"], stored["target"], stored["text"]),
                         ("new-issue", "docs/guide.md", {"title": "fix it", "body": "The body."}))
        self.assertIn("action: new-issue, target: docs/guide.md", self.proposal_part())
        self.assertIn("The body.", self.proposal_part())

    def test_a_memory_target_takes_edit_memory(self):
        identifier = self.changed(self.correction())
        self.replace(identifier, [self.add("x")], "--action", "edit-memory", "--target", self.note)
        self.assertEqual(self.proposal(identifier)["action"], "edit-memory")

    def test_it_refuses_an_action_that_does_not_fit_the_target(self):
        identifier = self.changed(self.memory_problem([self.add("x")]))
        self.refuses_text("does not fit", identifier, "a\n\nb", "--action", "new-issue")
        self.refuses_text("does not fit", identifier, [self.add("x")], "--target", "docs/guide.md")
        self.refuses_text("does not fit", identifier, [self.add("x")], "--target", "Orca")
        self.replace(identifier, "plain words", "--action", "list", "--target", "Orca")

    def test_new_issue_does_not_fit_a_target_that_is_no_repo_file(self):
        identifier = self.changed(self.correction())
        self.refuses_text("does not fit", identifier, "a\n\nb", "--action", "new-issue")
        self.refuses_text("does not fit", identifier, [self.add("x")], "--action", "edit-memory")

    def test_it_refuses_comment_with_no_issue_link(self):
        identifier = self.changed(self.correction())
        self.refuses_text("has no issue link", identifier, "a comment", "--action", "comment")
        self.refuses_text("--issue is blank", identifier, "a comment", "--action", "comment", "--issue", " ")
        self.replace(identifier, "a comment", "--action", "comment", "--issue", ISSUE)
        stored = self.proposal(identifier)
        self.assertEqual((stored["action"], stored["issue"]), ("comment", ISSUE))
        self.assertIn(f"issue: {ISSUE}", self.proposal_part())

    def test_it_refuses_an_issue_that_is_no_url(self):
        identifier = self.changed(self.correction())
        for value in ("acme-org/widget-app#9", "#9", "9", "see https://github.com/a/b/issues/1", "https://[x", "file:///x",
                      "https://github.com/a/b/issues/1 too"):
            with self.subTest(value=value):
                self.refuses_text("--issue is not a URL", identifier, "a comment", "--action", "comment", "--issue", value)

    def test_the_note_stays_after_replace(self):
        identifier = self.changed(self.correction())
        self.replace(identifier, "new words")
        self.assertEqual(self.proposal(identifier)["note"], "other words")
        self.assertIn("  > other words", self.proposal_part())

    def test_the_link_of_an_applied_comment_links_its_closed_issue(self):
        earlier = self.earlier(issue=ISSUE + "#issuecomment-1", action="comment")
        for body in (f"See {ISSUE}.", "See #9.", "See acme-org/widget-app#9."):
            with self.subTest(body=body):
                self.setUp()
                self.state(proposals=[earlier])
                self.rows()
                self.run_of()
                made = self.one(self.correction(target="docs/guide.md", earlier=["r0-p1"], issue_states={"r0-p1": "closed"},
                                                text=self.issue_text(body)))
                self.answer(made["id"], "change", "other words")
                self.replace(made["id"], f"a title\n\n{body}")

    def test_it_refuses_a_blank_target(self):
        identifier = self.changed(self.correction())
        self.refuses_text("--target is blank", identifier, "a", "--target", " ")

    def test_a_secret_in_the_new_text_is_masked_in_the_report_and_kept_in_the_state(self):
        identifier = self.changed(self.correction())
        self.replace(identifier, f"token {SECRET}")
        self.assertNotIn(SECRET, self.report_text())
        self.assertIn("token ***", self.proposal_part())
        self.assertEqual(self.proposal(identifier)["text"], f"token {SECRET}")

    def test_the_new_text_of_a_new_issue_links_the_closed_issue(self):
        closed = {"link": ISSUE, "state": "closed"}
        identifier = self.changed(self.correction(target="docs/guide.md", issue=closed, text=self.issue_text("See #9.")))
        self.refuses_text("does not link the closed issue", identifier, "a\n\nno link")
        self.replace(identifier, f"a\n\nSee {ISSUE}.")


class PrivateNameTest(AnswerCase):
    """10.5: `replace` in a later session uses the names of the run."""

    def setUp(self):
        super().setUp()
        self.init_repo(self.config, CONFIG_ORIGIN)
        self.track("hooks/gate.py", repo=self.config)
        self.target = os.path.join(self.config, "hooks", "gate.py")

    def changed(self, **keys):
        identifier, = self.pending(self.correction(**keys))
        self.answer(identifier, "change", "other words")
        return identifier

    def refuses_name(self, identifier, content, name, *options):
        later = {"CLAUDE_CODE_SESSION_ID": "another-session"}
        written = self.text_file(content)
        before = self.snapshot()
        done = self.script("replace", "--repo", self.main, "--id", identifier, "--text-file", written, *options, env=later)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn(f"private name: {name}", done.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_a_private_name_in_a_new_issue(self):
        identifier = self.changed(target=self.target, text=self.issue_text())
        self.refuses_name(identifier, "a title\n\nThe Widget-App run.", "widget-app")
        self.refuses_name(identifier, "the acme-org gate\n\nbody", "acme-org")
        self.replace(identifier, "a title\n\nThe gate.")

    def test_the_names_of_the_run_are_used_also_when_the_repo_changed(self):
        identifier = self.changed(target=self.target, text=self.issue_text())
        self.git(self.main, "worktree", "remove", self.linked)
        self.git(self.main, "branch", "-D", "feat/linked")
        self.refuses_name(identifier, "a title\n\nSeen on feat/linked.", "feat/linked")

    def test_a_private_name_for_a_new_config_target(self):
        identifier = self.changed()
        self.refuses_name(identifier, "a title\n\nwidget-app", "widget-app", "--action", "new-issue", "--target", self.target)

    def test_a_private_name_in_a_comment_on_a_config_issue(self):
        identifier = self.changed()
        self.refuses_name(identifier, "widget-app", "widget-app", "--action", "comment", "--issue", CONFIG_ISSUE)

    def test_a_private_name_in_a_comment_on_each_form_of_a_config_issue_link(self):
        for link in (CONFIG_ISSUE, "https://github.com:443/cfg-owner/cfg-tools/issues/5",
                     "http://www.GitHub.com/Cfg-Owner/cfg-tools/issues/5"):
            with self.subTest(link=link):
                self.setUp()
                identifier = self.changed()
                self.refuses_name(identifier, "widget-app", "widget-app", "--action", "comment", "--issue", link)

    def test_a_link_with_no_scheme_keeps_the_check_of_propose(self):
        self.rows()
        self.run_of()
        link = {"link": CONFIG_ISSUE.removeprefix("https://"), "state": "open"}
        self.refuses("private name: widget-app", self.correction(issue=link, text="widget-app"))

    def test_a_private_name_in_a_run_on_a_clone_of_the_config_repo(self):
        self.git(self.main, "remote", "set-url", "origin", CONFIG_ORIGIN)
        identifier = self.changed(target="docs/guide.md", text=self.issue_text())
        self.refuses_name(identifier, "a title\n\nSeen on feat/linked.", "feat/linked")

    def test_a_run_on_the_config_repo_allows_its_own_names_in_replace(self):
        self.track("docs/a.md", "The docs use sphinx.\n", repo=self.config)
        self.session("s9", [typed(0, "go", origin="peer", cwd=self.config, gitBranch="topic/x")])
        out = self.out_folder()
        self.command_on(self.config, "collect", "--out", out, "--since", date_ago(3))
        problem = self.problem(kind="correction", texts=[os.path.join(self.config, "docs", "a.md")],
                               quotes=["The docs use sphinx."], target="hooks/gate.py", text=self.issue_text())
        identifier, = self.command_on(self.config, "propose", "--out", out, "--problems", self.file_of([problem]))["proposals"]
        self.command_on(self.config, "answer", "--id", identifier, "--answer", "change", "--note-file", self.note_file("x y"))
        refused = self.script("replace", "--repo", self.config, "--id", identifier, "--text-file",
                              self.text_file("a title\n\nSeen on topic/x."))
        self.assertIn("private name: topic/x", refused.stderr)
        self.command_on(self.config, "replace", "--id", identifier, "--text-file",
                        self.text_file("a title\n\ncfg-owner/cfg-tools changes hooks/gate.py"))

    def test_an_allowed_name_passes_in_replace(self):
        branch = typed(5, "go", origin="peer", cwd=self.main, gitBranch="dev")
        identifier, = self.pending(self.correction(target=self.target, text=self.issue_text()), rows=[branch])
        self.answer(identifier, "change", "other words")
        self.refuses_name(identifier, "a title\n\nMerge to dev.", "dev")
        self.replace(identifier, "a title\n\nMerge to develop.")

    def test_a_private_name_stays_allowed_for_a_text_that_is_not_sent_there(self):
        identifier = self.changed()
        self.replace(identifier, "widget-app")

    def test_a_new_untracked_config_file_keeps_the_check(self):
        target = os.path.join(self.config, "hooks", "new.py")
        identifier = self.changed(target=target, text=self.issue_text())
        self.write(target, "made later\n")
        self.refuses_name(identifier, "a title\n\nwidget-app", "widget-app")

    def test_it_refuses_when_the_state_has_no_names_of_the_run(self):
        identifier = self.changed(target=self.target, text=self.issue_text())
        state = self.stored()
        state["private_names"] = {}
        self.state(json.dumps(state))
        written = self.text_file("a\n\nb")
        self.fails("no private names", "replace", "--id", identifier, "--text-file", written)


class ApplyTest(AnswerCase):
    """10.6: the state table, and 10.1."""

    def accepted(self, edits, content="first line\n"):
        self.write(self.note, content) if content is not None else os.unlink(self.note)
        identifier, = self.pending(self.memory_problem(edits))
        self.answer(identifier)
        return identifier

    def apply(self, identifier):
        return self.command("apply", "--id", identifier)

    def one_edit(self, content, old, new):
        identifier = self.accepted([self.add(new, old=old)], content)
        return self.apply(identifier), self.content(self.note) if os.path.exists(self.note) else None

    def check(self, content, old, new, result, after):
        output, found = self.one_edit(content, old, new)
        self.assertEqual((output["result"], found), (result, after))

    # one test per row of the state table

    def test_an_addition_that_is_there_is_done(self):
        self.check("a\nb\n", "", "b", "applied", "a\nb\n")

    def test_an_old_text_that_is_part_of_the_new_text_that_is_there_is_done(self):
        self.check("a\nb\n", "a", "a\nb", "applied", "a\nb\n")

    def test_an_addition_that_is_absent_goes_to_the_end_on_a_new_line(self):
        self.check("a\n", "", "b", "applied", "a\nb\n")

    def test_an_addition_to_a_file_with_no_last_new_line(self):
        self.check("a", "", "b\n", "applied", "a\nb\n")

    def test_an_old_text_that_is_there_is_replaced(self):
        self.check("a\nb\n", "b", "c", "applied", "a\nc\n")

    def test_an_old_text_that_is_there_is_replaced_also_when_the_new_text_is_there(self):
        self.check("a\nb\nc\n", "b\n", "c\n", "applied", "a\nc\nc\n")

    def test_a_removal(self):
        self.check("a\nb\n", "b\n", "", "applied", "a\n")

    def test_a_removal_that_was_done(self):
        self.check("a\n", "b\n", "", "applied", "a\n")

    def test_a_change_that_was_done(self):
        self.check("a\nc\n", "b", "c", "applied", "a\nc\n")

    def test_an_old_and_a_new_text_that_are_absent_are_changed(self):
        self.check("a\n", "b", "c", "listed", "a\n")
        self.assertIn("changed edit 1", self.proposal_part())
        self.assertEqual(self.proposal("r1-p1")["result"], "listed")

    def test_an_old_text_that_is_there_twice_is_changed(self):
        self.check("b\nb\n", "b", "c", "listed", "b\nb\n")

    def test_an_old_text_that_overlaps_itself_is_changed(self):
        self.check("aaa\n", "aa", "c", "listed", "aaa\n")

    def test_a_repeated_old_text_of_an_edit_that_is_done_is_done(self):
        self.check("x\ny\nx\n", "x", "x\ny", "applied", "x\ny\nx\n")

    def test_line_ends_are_kept(self):
        self.check("a\r\nb\r\n", "b", "c", "applied", "a\r\nc\r\n")

    def test_an_addition_to_a_file_that_does_not_exist(self):
        path = os.path.join(self.memory, "sub", "new.md")
        identifier = self.accepted([self.add("a fact", file=path)])
        self.assertEqual(self.apply(identifier)["result"], "applied")
        self.assertEqual(self.content(path), "a fact\n")

    def test_a_new_file_has_the_mode_of_the_umask(self):
        path = os.path.join(self.memory, "new.md")
        identifier = self.accepted([self.add("a fact", file=path)])
        self.addCleanup(os.umask, os.umask(0o027))
        self.apply(identifier)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o640)

    def test_a_report_that_cannot_be_read_refuses_before_a_memory_file_is_written(self):
        identifier = self.accepted([self.add("b")])
        with open(glob.glob(os.path.join(self.state_folder, "*-r1.md"))[0], "wb") as handle:
            handle.write(b"\xff\n")
        self.fails("the report cannot be read", "apply", "--id", identifier)

    def test_the_mode_of_a_file_stays(self):
        identifier = self.accepted([self.add("b")])
        os.chmod(self.note, 0o640)
        self.apply(identifier)
        self.assertEqual(stat.S_IMODE(os.stat(self.note).st_mode), 0o640)

    def test_several_edits_in_one_proposal(self):
        other = os.path.join(self.memory, "MEMORY.md")
        self.write(other, "- old\n")
        identifier = self.accepted([self.add("second", old="first line"), self.add("- new", file=other), self.add("third")])
        self.assertEqual(self.apply(identifier)["result"], "applied")
        self.assertEqual(self.content(self.note), "second\nthird\n")
        self.assertEqual(self.content(other), "- old\n- new\n")

    def test_the_other_edits_are_written_when_one_is_changed(self):
        identifier = self.accepted([self.add("c", old="gone"), self.add("d")])
        output = self.apply(identifier)
        self.assertEqual((output["result"], output["changed"]), ("listed", [1]))
        self.assertEqual(self.content(self.note), "first line\nd\n")
        self.assertIn(f"changed edit 1: {self.note}", self.proposal_part())
        self.assertIn("result: listed", self.proposal_part())

    def test_two_edits_of_one_old_text_write_once(self):
        identifier = self.accepted([self.add("one", old="first line"), self.add("two", old="first line")])
        self.assertEqual(self.apply(identifier)["changed"], [2])
        self.assertEqual(self.content(self.note), "one\n")

    def test_the_same_addition_twice_is_written_once(self):
        identifier = self.accepted([self.add("b"), self.add("b")])
        self.apply(identifier)
        self.assertEqual(self.content(self.note), "first line\nb\n")

    def test_a_failed_write_is_tried_again(self):
        folder = os.path.join(self.memory, "locked")
        os.makedirs(folder)
        other = self.write(os.path.join(folder, "other.md"), "x\n")
        identifier = self.accepted([self.add("b"), self.add("y", file=other)])
        os.chmod(folder, 0o500)
        self.addCleanup(os.chmod, folder, 0o700)
        output = self.apply(identifier)
        self.assertEqual(output["result"], "failed")
        self.assertEqual(self.content(self.note), "first line\n")  # all files or none
        self.assertIn("reason:", self.proposal_part())
        self.assertEqual([item["id"] for item in self.command("status")["to_apply"]], [identifier])
        os.chmod(folder, 0o700)
        self.assertEqual(self.apply(identifier)["result"], "applied")
        self.assertEqual(self.content(self.note), "first line\nb\n")
        self.assertEqual(self.content(other), "x\ny\n")
        self.assertNotIn("reason:", self.proposal_part())

    def test_a_retry_of_edits_that_build_on_each_other(self):
        folder = os.path.join(self.memory, "locked")
        os.makedirs(folder)
        other = self.write(os.path.join(folder, "other.md"), "x\n")
        identifier = self.accepted([self.add("first line\nA", old="first line"), self.add("first line\nB", old="first line"),
                                    self.add("C", old="A"), self.add("y", file=other)])
        os.chmod(folder, 0o500)
        self.addCleanup(os.chmod, folder, 0o700)
        self.assertEqual(self.apply(identifier)["result"], "failed")
        os.chmod(folder, 0o700)
        output = self.apply(identifier)
        self.assertEqual((output["result"], output["changed"]), ("applied", []))
        self.assertEqual(self.content(self.note), "first line\nB\nC\n")

    def test_a_rename_that_fails_puts_back_the_files_before_it(self):
        first = os.path.join(self.memory, "made")
        identifier = self.accepted([self.add("b"), self.add("c", file=first),
                                    self.add("d", file=os.path.join(first, "below.md"))])
        before = self.snapshot()
        self.assertEqual(self.apply(identifier)["result"], "failed")
        after = self.snapshot()
        self.assertEqual({path: value for path, value in after.items() if path.startswith(self.memory)},
                         {path: value for path, value in before.items() if path.startswith(self.memory)})

    def test_a_state_that_cannot_be_written_keeps_the_memory_files(self):
        new = os.path.join(self.memory, "new", "fact.md")
        deeper = os.path.join(self.memory, "new", "sub", "other.md")
        identifier = self.accepted([self.add("b"), self.add("c", file=new), self.add("d", file=deeper)])
        size = self.large_state()
        os.chmod(self.note, 0o640)
        before = self.snapshot()
        done = self.limited(size, "apply", "--id", identifier)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("cannot be written", done.stderr)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(stat.S_IMODE(os.stat(self.note).st_mode), 0o640)

    def with_faults(self, faults, *arguments):
        """The command in a process where `os.<function>` fails at the call number of each (function, file name, call number)
        in `faults`. A disk cannot be made to fail a rename that just worked, so the fault is put in."""
        runner = self.write(os.path.join(self.root, "faults.py"), (
            "import os, runpy, sys\n"
            f"faults, calls = {faults!r}, {{}}\n"
            "def failing(name, real):\n"
            "    def call(*paths):\n"
            "        base = os.path.basename(paths[-1])\n"
            "        key = (name, '.new-' if base.startswith('.new-') else base)\n"
            "        calls[key] = calls.get(key, 0) + 1\n"
            "        if (*key, calls[key]) in faults:\n"
            "            raise OSError(5, 'injected fault')\n"
            "        return real(*paths)\n"
            "    return call\n"
            "os.replace, os.unlink = failing('replace', os.replace), failing('unlink', os.unlink)\n"
            f"sys.argv = [{SCRIPT!r}, *sys.argv[1:]]\n"
            f"runpy.run_path({SCRIPT!r}, run_name='__main__')\n"))
        return subprocess.run([sys.executable, "-I", runner, *arguments], env=self.env, capture_output=True, text=True, timeout=120)

    def test_a_restore_that_fails_stops_no_other_restore_and_is_named(self):
        other = self.write(os.path.join(self.memory, "other.md"), "x\n")
        made = os.path.join(self.memory, "made.md")
        last = self.write(os.path.join(self.memory, "last.md"), "z\n")
        identifier = self.accepted([self.add("b"), self.add("y", file=other), self.add("m", file=made), self.add("w", file=last)])
        state = self.proposal(identifier)
        # the state write fails, and then the restore of note.md (its second rename) and of made.md (its removal)
        faults = [("replace", "state.json", 1), ("replace", "note.md", 2), ("unlink", "made.md", 1)]
        done = self.with_faults(faults, "apply", "--repo", self.main, "--id", identifier)
        self.assertEqual((done.returncode, done.stdout), (2, ""), done.stderr)
        self.assertIn("cannot be written", done.stderr)
        self.assertIn(f"stay changed: {self.note}, {made}", done.stderr)
        self.assertNotIn(other, done.stderr)
        copy = done.stderr.split("the old content is in: ")[1].split("; ")[0]
        self.assertIn("put the old content back", done.stderr)
        self.assertEqual(self.content(copy), "first line\n")
        self.assertEqual((self.content(other), self.content(last)), ("x\n", "z\n"))
        self.assertEqual((self.content(self.note), self.content(made)), ("first line\nb\n", "m\n"))
        self.assertEqual(self.proposal(identifier), state)

    def test_a_restore_that_fails_after_a_failed_rename_stores_no_result(self):
        other = self.write(os.path.join(self.memory, "other.md"), "x\n")
        identifier = self.accepted([self.add("b"), self.add("y", file=other)])
        state = self.proposal(identifier)
        faults = [("replace", "other.md", 1), ("replace", "note.md", 2)]  # row "double fault of #1343"
        done = self.with_faults(faults, "apply", "--repo", self.main, "--id", identifier)
        self.assertEqual((done.returncode, done.stdout), (2, ""), done.stderr)
        self.assertIn("injected fault", done.stderr)
        self.assert_named_with_its_copy(done.stderr, self.note, "first line\n")
        self.assertEqual(self.proposal(identifier), state)
        self.assertEqual((self.content(self.note), self.content(other)), ("first line\nb\n", "x\n"))

    def test_a_report_that_cannot_be_put_back_after_a_failed_state_write_stores_no_result(self):
        identifier = self.accepted([self.add("b")])
        report, = glob.glob(os.path.join(self.state_folder, "*-r1.md"))
        state, text = self.proposal(identifier), self.content(report)
        faults = [("replace", "state.json", 1), ("replace", os.path.basename(report), 2)]  # row "double fault of #1343"
        done = self.with_faults(faults, "apply", "--repo", self.main, "--id", identifier)
        self.assertEqual((done.returncode, done.stdout), (2, ""), done.stderr)
        self.assert_named_with_its_copy(done.stderr, report, text)
        self.assertEqual(self.proposal(identifier), state)
        self.assertEqual(self.content(self.note), "first line\n")

    def test_a_new_file_that_cannot_be_removed_is_named(self):
        made = os.path.join(self.memory, "made.md")
        other = self.write(os.path.join(self.memory, "other.md"), "x\n")
        identifier = self.accepted([self.add("m", file=made), self.add("y", file=other)])
        faults = [("replace", "other.md", 1), ("unlink", "made.md", 1)]  # row "double fault of #1343"
        done = self.with_faults(faults, "apply", "--repo", self.main, "--id", identifier)
        self.assertEqual((done.returncode, done.stdout), (2, ""), done.stderr)
        self.assertIn(f"stay changed: {made}; put the old content back, and remove a new file", done.stderr)
        self.assertIsNone(self.proposal(identifier)["result"])

    def test_a_new_state_file_and_report_are_private(self):
        identifier = self.accepted([self.add("b")])
        state = os.path.join(self.state_folder, "state.json")
        report, = glob.glob(os.path.join(self.state_folder, "*-r1.md"))
        self.assertEqual([stat.S_IMODE(os.stat(path).st_mode) for path in (state, report)], [0o600, 0o600], identifier)

    def test_an_old_report_that_is_no_text_refuses_propose(self):
        self.pending(self.correction())
        report, = glob.glob(os.path.join(self.state_folder, "*-r1.md"))
        os.unlink(os.path.join(self.state_folder, "state.json"))  # the state is lost, so the next run is r1 again
        with open(report, "ab") as handle:
            handle.write(b"\xff\n")
        self.run_of()
        done = self.script("propose", "--repo", self.main, "--out", self.out, "--problems", self.file_of([self.correction()]))
        self.assertEqual((done.returncode, done.stdout), (2, ""), done.stderr)
        self.assertIn("cannot be written", done.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.state_folder, "state.json")))

    def assert_named_with_its_copy(self, reason, path, old):
        self.assertIn(f"stay changed: {path}; the old content is in: ", reason)
        copy, advice = reason.split("the old content is in: ")[1].split("; ", 1)
        self.assertEqual(self.content(copy), old)
        self.assertEqual(advice.strip(), "put the old content back, and remove a new file, before the next call")

    def test_a_temporary_file_that_cannot_be_removed_refuses_no_written_command(self):
        identifier = self.accepted([self.add("b")])
        faults = [("unlink", ".new-", number) for number in range(1, 20)]
        done = self.with_faults(faults, "apply", "--repo", self.main, "--id", identifier)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.proposal(identifier)["result"], "applied")
        self.assertEqual(self.content(self.note), "first line\nb\n")

    def test_a_report_that_cannot_be_written_keeps_the_memory_files(self):
        identifier = self.accepted([self.add("b")])
        report = glob.glob(os.path.join(self.state_folder, "*-r1.md"))[0]
        head, part = self.content(report).split("\n## Proposals\n")
        self.write(report, head + "x" * 60000 + "\n## Proposals\n" + part)
        size = os.path.getsize(os.path.join(self.state_folder, "state.json")) + 3000  # the state fits, the report does not
        before = self.snapshot()
        done = self.limited(size, "apply", "--id", identifier)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("cannot be written", done.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_a_file_that_cannot_be_read_fails(self):
        identifier = self.accepted([self.add("b")])
        with open(self.note, "wb") as handle:
            handle.write(b"\xff\n")
        self.assertEqual(self.apply(identifier)["result"], "failed")

    def test_a_second_apply_writes_nothing_twice(self):
        identifier = self.accepted([self.add("b")])
        self.apply(identifier)
        self.fails("is not to apply", "apply", "--id", identifier)
        state = self.stored()
        state["proposals"][0]["result"] = None  # as when the state could not be written after the edits
        self.state(json.dumps(state))
        self.apply(identifier)
        self.assertEqual(self.content(self.note), "first line\nb\n")

    def test_a_path_that_left_the_memory_folder_is_not_written(self):
        inside = os.path.join(self.memory, "later.md")
        identifier = self.accepted([self.add("b"), self.add("c", file=inside)])
        outside = self.write(os.path.join(self.root, "outside.md"), "keep\n")
        os.symlink(outside, inside)
        output = self.apply(identifier)
        self.assertEqual(output["result"], "listed")
        self.assertIn("not inside the memory/ folder", output["reason"])
        self.assertEqual(self.content(outside), "keep\n")
        self.assertEqual(self.content(self.note), "first line\n")
        self.assertIn("not inside the memory/ folder", self.proposal_part())

    def test_a_link_inside_the_folder_stays_a_link(self):
        link = os.path.join(self.memory, "link.md")
        identifier = self.accepted([self.add("b", file=link)])
        os.symlink(self.note, link)
        self.apply(identifier)
        self.assertTrue(os.path.islink(link))
        self.assertEqual(self.content(self.note), "first line\nb\n")

    def test_it_refuses_what_is_not_to_apply(self):
        identifier, = self.pending(self.memory_problem([self.add("b")]))
        self.fails("unknown proposal", "apply", "--id", "r9-p1")
        self.fails("is not to apply", "apply", "--id", identifier)
        self.answer(identifier, "reject")
        self.fails("is not to apply", "apply", "--id", identifier)

    def test_each_command_refuses_the_actions_of_the_other(self):
        memory, other = self.pending(self.memory_problem([self.add("b")], "first"), self.correction("second"))
        self.answer(memory)
        self.answer(other)
        self.fails("the command `result`", "apply", "--id", other)
        self.fails("the command `apply`", "result", "--id", memory, "--result", "applied")


class ResultTest(AnswerCase):
    """5.8, 10.6."""

    def accepted(self, **keys):
        identifier, = self.pending(self.correction(**keys))
        self.answer(identifier)
        return identifier

    def result(self, identifier, value, link=None):
        extra = [] if link is None else ["--link", link]
        return self.command("result", "--id", identifier, "--result", value, *extra)

    def test_each_result_is_stored_with_its_link(self):
        for value, link, waits in (("applied", LINK, False), ("failed", None, True), ("listed", LINK, False)):
            with self.subTest(result=value):
                self.setUp()
                identifier = self.accepted(target="docs/guide.md", text=self.issue_text())
                self.result(identifier, value, link)
                stored = self.proposal(identifier)
                self.assertEqual((stored["result"], stored["link"]), (value, link))
                self.assertEqual(stored["issue"], LINK if value == "applied" else None)
                self.assertIn(f"result: {value}", self.proposal_part())
                self.assertEqual(bool(self.command("status")["to_apply"]), waits)
                if link:
                    self.assertIn(f"link: {link}", self.proposal_part())

    def test_the_link_of_an_applied_issue_becomes_the_issue_link(self):
        identifier = self.accepted(target="docs/guide.md", text=self.issue_text())
        self.result(identifier, "applied", LINK)
        self.assertEqual(self.proposal(identifier)["issue"], LINK)
        self.assertIn(f"issue: {LINK}", self.proposal_part())

    def test_the_link_of_an_applied_comment_becomes_the_issue_link(self):
        identifier = self.accepted(issue={"link": ISSUE, "state": "open"}, text="a comment")
        comment = ISSUE + "#issuecomment-1"
        self.result(identifier, "applied", comment)
        self.assertEqual(self.proposal(identifier)["issue"], comment)

    def test_a_comment_with_no_new_link_keeps_its_issue(self):
        identifier = self.accepted(issue={"link": ISSUE, "state": "open"}, text="a comment")
        self.result(identifier, "applied")
        self.assertEqual(self.proposal(identifier)["issue"], ISSUE)

    def test_the_link_of_a_listed_proposal_of_the_action_list_is_no_issue_link(self):
        identifier = self.accepted()
        self.result(identifier, "applied", LINK)
        self.assertIsNone(self.proposal(identifier)["issue"])

    def test_a_failed_result_is_stored_again(self):
        identifier = self.accepted()
        self.result(identifier, "failed")
        self.result(identifier, "applied")
        self.assertEqual(self.proposal(identifier)["result"], "applied")

    def test_it_refuses(self):
        identifier, = self.pending(self.correction(target="docs/guide.md", text=self.issue_text()))
        self.fails("unknown proposal", "result", "--id", "r9-p1", "--result", "applied")
        self.fails("is not to apply", "result", "--id", identifier, "--result", "applied", "--link", LINK)
        self.answer(identifier)
        self.fails("needs --link", "result", "--id", identifier, "--result", "applied")
        self.fails("--link is blank", "result", "--id", identifier, "--result", "listed", "--link", " ")
        self.fails("--link is not a URL", "result", "--id", identifier, "--result", "applied", "--link", "o/r#5")
        self.fails("invalid choice", "result", "--id", identifier, "--result", "done")
        self.result(identifier, "listed")
        self.fails("is not to apply", "result", "--id", identifier, "--result", "applied", "--link", LINK)

    def test_a_proposal_of_an_earlier_run_that_is_to_apply(self):
        self.state(proposals=[self.earlier(result="failed")])
        self.result("r0-p1", "applied")
        self.assertEqual(self.proposal("r0-p1")["result"], "applied")


class FlowTest(AnswerCase):
    """All commands in their order, from `collect --since` to an applied memory edit, a stored result and a moved marker."""

    def test_the_commands_in_their_order(self):
        self.rows(*self.stops(2))
        self.assertIsNone(self.command("status")["marker"])
        out = self.out_folder()
        self.command("collect", "--out", out, "--since", date_ago(30))
        with open(os.path.join(out, "run.json")) as handle:
            self.run_data = json.load(handle)
        self.command("texts", "--out", out)
        group = self.group("worker-stopped")
        batch = next(name for name in self.run_data["batches"])
        answer = [{"kind": "failure", "title": "stops", "cause": "a stop", "groups": [group], "quotes": ["worker-stop --dispatch d1"],
                   "target": self.note, "change": "write it down", "contradicts": []}]
        answer_file = self.write(os.path.join(self.root, "answer.json"), json.dumps(answer))
        self.command("check", "--out", out, "--batch", batch, "--answer", answer_file)
        merged = [{**answer[0], "earlier": [], "issue": None, "tracker": True, "text": [self.add("Stop with care.")]}]
        identifier, other = self.command("propose", "--out", out, "--problems",
                                         self.file_of([*merged, self.correction("another problem")]))["proposals"]
        self.assertIsNone(self.command("status")["marker"])
        self.answer(identifier, "change", "other words")
        given = os.path.join(self.root, "given.json")
        self.command("text", "--id", identifier, "--to", given)
        self.replace(identifier, json.loads(self.content(given)))
        self.answer(identifier)
        self.answer(other)
        self.command("result", "--id", other, "--result", "listed")
        self.assertEqual(self.command("apply", "--id", identifier)["result"], "applied")
        status = self.command("status")
        self.assertIsNotNone(status["marker"])
        self.assertIsNone(status["pending"])
        self.assertEqual(status["to_apply"], [])
        self.assertIn("Stop with care.", self.content(self.note))


if __name__ == "__main__":
    unittest.main()
