"""Tests of the command `propose` (spec #1330, 5.2 to 5.9, 6.8, 7.11 to 7.13, 8, 9.1, 9.2, 10.1 to 10.5, and the rows F17, F22,
F30 and F31 of section 12)."""
import glob
import json
import os
import re
import resource
import stat
import subprocess
import sys
import unittest

from helper_postmortem import FIELDS, SCRIPT, PostmortemCase, ago, at, bash, denied, date_ago, result, say, typed, use

CONFIG_ORIGIN = "https://github.com/cfg-owner/cfg-tools.git"
CONFIG_ISSUE = "https://github.com/cfg-owner/cfg-tools/issues/5"
ISSUE = "https://github.com/acme-org/widget-app/issues/9"


class ProposeCase(PostmortemCase):
    def setUp(self):
        super().setUp()
        self.memory = os.path.join(os.path.dirname(self.state_folder), "memory")
        self.note = self.write(os.path.join(self.memory, "note.md"), "first line\n")
        self.guide = self.track("docs/guide.md", "# Guide\n\nThe build uses make.\nThe tests use tox.\nThe docs use sphinx.\n")
        self.track("src/app.py")

    def rows(self, *rows, session="s1"):
        return self.session(session, [typed(0, "start", origin="peer", cwd=self.main), *rows])

    def denial(self, command, start=10, end=20, call="c1"):
        """One `call-denied` event of `end` - `start` seconds."""
        return [bash(start, call, command), denied(start, call, "permission-mode"), say(end, "reply to " + command, id="m" + call)]

    def stops(self, count, command="orca orchestration worker-stop --dispatch d1"):
        """`count` events with no measured time, in one group."""
        rows = []
        for number in range(count):
            rows += [bash(100 + number * 2, f"w{number}", command), result(101 + number * 2, f"w{number}")]
        return rows

    def run_of(self, **options):
        out = self.out_folder()
        since = [] if self.marked() else ["--since", date_ago(30)]
        done = self.script("collect", "--repo", options.get("repo", self.main), "--out", out, *since)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.out = out
        with open(os.path.join(out, "run.json")) as handle:
            self.run_data = json.load(handle)
        return self.run_data

    def marked(self):
        path = os.path.join(self.state_folder, "state.json")
        return os.path.exists(path) and self.stored()["marker"] is not None

    def group(self, kind, part=""):
        found = [group["id"] for group in self.run_data["groups"] if group["event"] == kind and part in group["label"]]
        self.assertEqual(len(found), 1, self.run_data["groups"])
        return found[0]

    def problem(self, title="a problem", **keys):
        data = {"kind": "failure", "title": title, "cause": "the cause", "groups": [], "texts": [], "quotes": ["some quoted words"],
                "target": "Orca", "change": "change it", "contradicts": [], "earlier": [], "issue": None, "tracker": True,
                "text": "do this"}
        return {**data, **keys}

    def issue_text(self, body="The change."):
        return {"title": "fix the gate", "body": body}

    def file_of(self, problems):
        return self.write(os.path.join(self.root, "problems.json"), problems if isinstance(problems, str) else json.dumps(problems))

    def propose(self, *problems, repo=None):
        done = self.script("propose", "--repo", repo or self.main, "--out", self.out, "--problems", self.file_of(list(problems)))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.answered = json.loads(done.stdout)
        with open(self.answered["report"]) as handle:
            self.report = handle.read()
        return {item["id"]: item for item in self.stored(os.path.dirname(self.answered["report"]))["proposals"] if item.get("run") == self.answered["run"]}

    def one(self, *problems):
        made = self.propose(*problems)
        self.assertEqual(len(made), 1, self.report)
        return next(iter(made.values()))

    def refuses(self, reason, *problems, content=None):
        path = self.file_of(content if content is not None else list(problems))
        before = self.snapshot()
        done = self.script("propose", "--repo", self.main, "--out", self.out, "--problems", path)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertEqual(done.stdout, "")
        self.assertIn(reason, done.stderr)
        self.assertEqual(self.snapshot(), before)

    def stored(self, folder=None):
        with open(os.path.join(folder or self.state_folder, "state.json")) as handle:
            return json.load(handle)

    def section(self, heading):
        return self.report.split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0]

    def earlier(self, identifier="r0-p1", **keys):
        return {"id": identifier, "run": "r0", "kind": "failure", "title": "old", "cause": "old", "cases": [], "minutes": 0,
                "statements": [], "dead_targets": [], "target": "Orca", "action": "list", "issue": None, "text": "old text",
                "answer": "accept", "answered": "2026-01-02T03:04:05.000Z", "note": None, "result": "applied", "link": None, **keys}


class CaseTest(ProposeCase):
    """8.1."""

    def test_each_event_is_one_case(self):
        self.rows(*self.stops(3))
        self.run_of()
        proposal = self.one(self.problem(groups=[self.group("worker-stopped")]))
        self.assertEqual(len(proposal["cases"]), 3)
        self.assertEqual({case["event"] for case in proposal["cases"]}, {"worker-stopped"})
        self.assertIn("new cases: 3", self.section("Problems"))

    def test_a_dead_link_event_has_one_case_per_dead_target(self):
        path = self.track("notes.md", "[a](gone-a.md) and [b](gone-b.md)\n")
        self.run_of()
        proposal = self.one(self.problem(groups=[self.group("dead-link")], kind="stale"))
        self.assertEqual(proposal["dead_targets"], [{"text": path, "target": "gone-a.md"}, {"text": path, "target": "gone-b.md"}])
        self.assertEqual(len(proposal["cases"]), 2)

    def statement_problem(self, *quotes, **keys):
        return self.problem(kind="stale", texts=[self.guide], quotes=list(quotes), **keys)

    def test_each_wrong_statement_is_one_case_with_its_line(self):
        self.run_of()
        proposal = self.one(self.statement_problem("The build uses make.", "The tests use tox."))
        self.assertEqual([item["quote"] for item in proposal["statements"]], ["The build uses make.", "The tests use tox."])
        self.assertIn(f"The tests use tox. ({self.guide}, line 4)", self.report)  # F31

    def test_two_statements_are_the_same_when_one_quote_holds_the_other(self):
        self.run_of()
        made = self.propose(self.statement_problem("The build uses make.", "The   build uses\nmake.", "build uses make"))
        self.assertEqual(made, {})
        self.assertIn("new cases: 1", self.report)

    def test_a_problem_with_events_and_statements_has_both(self):
        self.rows(*self.stops(1))
        self.run_of()
        proposal = self.one(self.statement_problem("The build uses make.", "a quote of the batch",
                                                   groups=[self.group("worker-stopped")]))
        self.assertEqual(sorted(case["type"] for case in proposal["cases"]), ["event", "statement"])
        self.assertIn("Quote: a quote of the batch", self.report)
        self.assertEqual([case["quotes"] for case in proposal["cases"] if case["type"] == "event"], [["a quote of the batch"]])

    def test_only_new_cases_count_in_the_limit(self):
        self.state(proposals=[self.earlier(result="listed", statements=[{"text": self.guide, "quote": "The build uses make."}])])
        self.run_of()
        self.assertEqual(self.propose(self.statement_problem("The build uses make.", "The tests use tox.")), {})
        self.assertIn("new cases: 1", self.section("Problems"))
        self.assertNotIn("The build uses make.", self.section("Problems"))

    def test_an_event_is_new_also_when_an_earlier_proposal_is_rejected_or_listed(self):
        self.state(proposals=[self.earlier(result="listed")])
        self.rows(*self.stops(2))
        self.run_of()
        proposal = self.one(self.problem(groups=[self.group("worker-stopped")], earlier=["r0-p1"]))
        self.assertEqual(len(proposal["cases"]), 2)


class HeldTest(ProposeCase):
    """8.1: when a dead target or a statement of an earlier proposal is no new case. The earlier proposal is not named by the problem,
    so only rule 4 applies."""

    QUOTE = "The build uses make."
    STATES = (  # (keys of the earlier proposal, state of its issue, is it a new case)
        ({"answer": "reject", "result": None}, None, False),
        ({"answer": "accept", "result": None}, None, False),
        ({"answer": "accept", "result": "failed"}, None, False),
        ({"result": "listed"}, None, False),
        ({"result": "listed", "issue": ISSUE}, "closed", False),
        ({"result": "applied", "issue": ISSUE}, "open", False),
        ({"result": "applied", "issue": ISSUE}, "unknown", False),
        ({"result": "applied", "issue": ISSUE}, None, False),
        ({"result": "applied", "issue": ISSUE}, "closed", True),
        ({"result": "applied", "action": "edit-memory"}, None, True),
    )

    def run_states(self, held, problem):
        for keys, issue_state, new in self.STATES:
            with self.subTest(keys=keys, issue=issue_state):
                self.setUp()
                self.state(proposals=[self.earlier(**{**keys, **held()})])
                made = problem(issue_state)
                self.assertIn(f"new cases: {1 if new else 0}", self.report)
                self.assertEqual(len(made), 1 if new else 0)

    def states_of(self, issue_state):
        """A second problem names the earlier proposal, so the state of its issue is in the problems file."""
        if issue_state is None:
            return []
        return [self.problem("other", quotes=["q of the batch"], texts=[self.memory_text()], earlier=["r0-p1"],
                             issue_states={"r0-p1": issue_state})]

    def memory_text(self):
        return self.note

    def test_a_statement(self):
        def problem(issue_state):
            self.run_of()
            others = self.states_of(issue_state)
            made = self.propose(self.problem(kind="correction", texts=[self.guide], quotes=[self.QUOTE]), *others)
            return {key: value for key, value in made.items() if value["title"] == "a problem"}
        self.run_states(lambda: {"statements": [{"text": self.guide, "quote": "build uses make"}]}, problem)

    def test_a_dead_target(self):
        def problem(issue_state):
            path = self.track("notes.md", "[a](gone-a.md)\n")
            self.run_of()
            others = self.states_of(issue_state)
            made = self.propose(self.problem(kind="correction", groups=[self.group("dead-link")]), *others)
            self.assertIn(path, self.run_data["texts_in_scope"])
            return {key: value for key, value in made.items() if value["title"] == "a problem"}
        self.run_states(lambda: {"dead_targets": [{"text": os.path.join(self.main, "notes.md"), "target": "gone-a.md"}]}, problem)

    def test_another_dead_target_or_another_text_is_new(self):
        for name, target in (("notes.md", "gone-b.md"), ("other.md", "gone-a.md")):
            with self.subTest(text=name, target=target):
                self.setUp()
                held = [{"text": os.path.join(self.main, name), "target": target}]
                self.state(proposals=[self.earlier(answer="reject", result=None, dead_targets=held)])
                self.track("notes.md", "[a](gone-a.md)\n")
                self.run_of()
                made = self.propose(self.problem(kind="correction", groups=[self.group("dead-link")]))
                self.assertEqual(len(made), 1, self.report)

    def test_the_same_quote_of_another_text_is_new(self):
        self.state(proposals=[self.earlier(answer="reject", statements=[{"text": "/other.md", "quote": self.QUOTE}])])
        self.run_of()
        self.assertEqual(len(self.propose(self.problem(kind="correction", texts=[self.guide], quotes=[self.QUOTE]))), 1)


class LimitTest(ProposeCase):
    """8.2: the five rules in their order."""

    def stopped(self, count=2, **keys):
        self.rows(*self.stops(count))
        self.run_of()
        return self.propose(self.problem(groups=[self.group("worker-stopped")], **keys))

    def test_two_cases_give_a_proposal_and_one_does_not(self):
        self.assertEqual(len(self.stopped(2)), 1)
        self.setUp()
        self.assertEqual(self.stopped(1), {})
        self.assertIn("No proposal", self.section("Problems"))

    def test_fifteen_minutes_give_a_proposal_and_fourteen_do_not(self):
        for minutes, count in ((15, 1), (14, 0)):
            with self.subTest(minutes=minutes):
                self.setUp()
                self.rows(*self.denial("alpha", 10, 10 + minutes * 60))
                self.run_of()
                made = self.propose(self.problem(groups=[self.group("call-denied")]))
                self.assertEqual(len(made), count, self.report)
                self.assertIn(f"minutes: {minutes}\n", self.report)

    def test_a_correction_with_one_case_gives_a_proposal(self):
        self.assertEqual(len(self.stopped(1, kind="correction")), 1)

    def test_a_correction_with_no_new_case_gives_none(self):
        self.state(proposals=[self.earlier(result="listed", statements=[{"text": self.guide, "quote": "The build uses make."}])])
        self.run_of()
        self.assertEqual(self.propose(self.problem(kind="correction", texts=[self.guide], quotes=["The build uses make."])), {})

    def test_rule_1_a_rejected_proposal_gives_none_and_takes_the_new_cases(self):
        older = self.earlier("r0-p1", answer="reject", result=None, answered="2026-01-01T00:00:00.000Z")
        newer = self.earlier("r0-p2", answer="reject", result=None, answered="2026-02-02T00:00:00.000Z", cases=[{"type": "event"}],
                             text="keep me", issue=ISSUE)
        self.state(proposals=[older, newer, self.earlier("r0-p3", result=None, issue=ISSUE)])
        made = self.stopped(2, earlier=["r0-p2", "r0-p1", "r0-p3"], issue_states={"r0-p2": "open", "r0-p3": "open"})
        self.assertEqual(made, {})
        section = self.section("Rejected problems")
        self.assertIn("Rejected on 2026-02-02T00:00:00.000Z", section)
        self.assertIn("new cases: 2", section)
        self.assertIn(f"Open issue: {ISSUE}", section)
        self.assertIn("worker-stopped", section)
        first, second, third = self.stored()["proposals"]
        self.assertEqual((len(first["cases"]), len(second["cases"]), len(third["cases"]), second["text"]), (0, 3, 0, "keep me"))

    def test_rule_2_a_proposal_to_apply_gives_none_and_takes_the_new_cases(self):
        for outcome in (None, "failed"):
            with self.subTest(result=outcome):
                self.setUp()
                self.state(proposals=[self.earlier("r0-p1", result=outcome), self.earlier("r0-p2", result=outcome, text="as accepted")])
                self.assertEqual(self.stopped(2, earlier=["r0-p1", "r0-p2"], issue={"link": ISSUE, "state": "open"}), {})
                section = self.section("Problems with a proposal to apply")
                self.assertIn(f"Proposal r0-p2 is to apply, result: {outcome or 'none'}", section)
                self.assertIn("new cases: 2", section)
                self.assertIn(f"Open issue: {ISSUE}", section)  # F30
                self.assertIn("- worker-stopped, not measured: session s1, transcript ", section)
                first, second = self.stored()["proposals"]
                self.assertEqual((len(first["cases"]), len(second["cases"]), second["text"]), (0, 2, "as accepted"))

    def test_rule_1_stands_before_rule_2(self):
        self.state(proposals=[self.earlier("r0-p1", answer="reject", result=None), self.earlier("r0-p2", result=None)])
        self.assertEqual(self.stopped(2, earlier=["r0-p1", "r0-p2"]), {})
        self.assertIn("new cases: 2", self.section("Rejected problems"))
        self.assertEqual([len(item["cases"]) for item in self.stored()["proposals"]], [2, 0])

    def test_a_problem_with_a_proposal_to_apply_and_no_new_case_is_in_the_report_with_0(self):
        self.state(proposals=[self.earlier(result=None, statements=[{"text": self.guide, "quote": "The build uses make."}])])
        self.run_of()
        self.assertEqual(self.propose(self.problem(texts=[self.guide], quotes=["The build uses make."], earlier=["r0-p1"])), {})
        section = self.section("Problems with a proposal to apply")
        self.assertIn("new cases: 0", section)
        self.assertIn("Proposal r0-p1 is to apply", section)

    def test_rules_1_and_2_store_the_new_statements_and_dead_targets(self):
        for keys in ({"answer": "reject", "result": None}, {"result": None}):
            with self.subTest(keys=keys):
                self.setUp()
                self.state(proposals=[self.earlier(**keys)])
                path = self.track("notes.md", "[a](gone-a.md)\n")
                self.run_of()
                problem = self.problem(groups=[self.group("dead-link")], texts=[self.guide], quotes=["The build uses make."],
                                       earlier=["r0-p1"])
                self.assertEqual(self.propose(problem), {})
                stored = self.stored()["proposals"][0]
                self.assertEqual((stored["statements"], stored["dead_targets"]),
                                 ([{"text": self.guide, "quote": "The build uses make."}], [{"text": path, "target": "gone-a.md"}]))

    def test_a_rejected_problem_with_no_new_case_is_in_the_report_with_0(self):
        self.state(proposals=[self.earlier(answer="reject", statements=[{"text": self.guide, "quote": "The build uses make."}])])
        self.run_of()
        self.propose(self.problem(texts=[self.guide], quotes=["The build uses make."], earlier=["r0-p1"]))
        self.assertIn("new cases: 0", self.section("Rejected problems"))

    def test_rule_3_a_known_problem_gets_a_comment_with_one_case(self):
        proposal = self.stopped(1, issue={"link": ISSUE, "state": "open"}, text="one more case")
        proposal = next(iter(proposal.values()))
        self.assertEqual((proposal["action"], proposal["issue"], proposal["text"]), ("comment", ISSUE, "one more case"))
        self.assertIn(f"Open issue: {ISSUE}", self.section("Known problems"))
        self.assertIn("- worker-stopped, not measured: session s1, transcript ", self.section("Known problems"))

    def test_rule_3_a_known_problem_with_no_new_case_has_only_the_line(self):
        self.run_of()
        self.assertEqual(self.propose(self.statement_of_nothing(issue={"link": ISSUE, "state": "open"})), {})
        self.assertIn(f"Open issue: {ISSUE}", self.section("Known problems"))
        self.assertIn("new cases: 0", self.section("Known problems"))

    def statement_of_nothing(self, **keys):
        self.state(proposals=[self.earlier(result="listed", statements=[{"text": self.guide, "quote": "The build uses make."}])])
        return self.problem(texts=[self.guide], quotes=["The build uses make."], **keys)

    def test_rule_3_takes_the_open_issue_of_the_newest_earlier_proposal(self):
        others = [self.earlier("r0-p1", issue=ISSUE), self.earlier("r0-p2", issue=ISSUE + "1"), self.earlier("r0-p3", issue=ISSUE + "2"),
                  self.earlier("r0-p4")]
        for state, link in (("open", ISSUE + "1"), ("unknown", ISSUE + "1"), ("closed", ISSUE)):
            for match in (None, "unknown", {"link": CONFIG_ISSUE, "state": "closed"}):  # CM45
                with self.subTest(state=state, match=match):
                    self.setUp()
                    self.state(proposals=others)
                    states = {"r0-p1": "open", "r0-p2": state, "r0-p3": "closed"}
                    made = self.stopped(1, earlier=["r0-p1", "r0-p2", "r0-p3", "r0-p4"], issue_states=states, issue=match)
                    self.assertEqual([item["issue"] for item in made.values()], [link])

    def test_rule_3_prefers_the_open_match(self):
        self.state(proposals=[self.earlier(issue=ISSUE)])
        made = self.stopped(1, earlier=["r0-p1"], issue_states={"r0-p1": "open"}, issue={"link": ISSUE + "7", "state": "open"})
        self.assertEqual([item["issue"] for item in made.values()], [ISSUE + "7"])

    def test_an_unknown_issue_state_is_named_in_the_report(self):
        self.state(proposals=[self.earlier(issue=ISSUE)])
        self.stopped(1, earlier=["r0-p1"], issue_states={"r0-p1": "unknown"})
        self.assertIn(ISSUE, self.section("Issues with an unknown state"))

    def test_a_failed_search_leaves_the_limits_and_names_the_tracker(self):  # F17, F22
        self.assertEqual(self.stopped(1, issue="unknown"), {})
        self.assertIn("tracker: the search for an issue failed: a problem", self.section("Sources not available"))
        self.setUp()
        self.assertEqual(len(self.stopped(2, issue="unknown")), 1)

    def test_a_closed_issue_leaves_the_limits_and_the_new_issue_links_it(self):
        self.track("hooks/gate.py")
        closed = {"link": ISSUE, "state": "closed"}
        self.assertEqual(self.stopped(1, issue=closed, target="src/app.py"), {})
        for body in (f"Came back: {ISSUE}", "Came back, see #9.", "(#9)", f"{ISSUE}#issuecomment-1", "acme-org/widget-app#9"):
            with self.subTest(body=body):
                self.setUp()
                made = self.stopped(2, issue=closed, target="src/app.py", text=self.issue_text(body))
                self.assertEqual([(item["action"], item["issue"]) for item in made.values()], [("new-issue", None)])
        for body in ("See #91.", f"See {ISSUE}1", "See other/repo#9", "no link"):
            with self.subTest(refused=body):
                self.setUp()
                self.rows(*self.stops(2))
                self.run_of()
                self.refuses("does not link the closed issue", self.problem(
                    groups=[self.group("worker-stopped")], issue=closed, target="src/app.py", text=self.issue_text(body)))

    def test_the_closed_issue_of_an_earlier_proposal_is_linked_too(self):
        self.state(proposals=[self.earlier(issue=ISSUE)])
        self.rows(*self.stops(2))
        self.run_of()
        self.refuses("does not link the closed issue", self.problem(
            groups=[self.group("worker-stopped")], earlier=["r0-p1"], issue_states={"r0-p1": "closed"}, target="src/app.py",
            text=self.issue_text()))


class UnreadTextTest(ProposeCase):
    """9.2: a text that only `texts` could not read is a source that was not available."""

    def test_the_report_names_it(self):
        self.rows(use(10, "r1", "Read", {"file_path": self.guide}), result(10, "r1"))
        self.run_of()
        os.unlink(self.guide)
        done = self.script("texts", "--repo", self.main, "--out", self.out)
        self.assertEqual(json.loads(done.stdout)["unreadable"], [self.guide], done.stderr)
        self.propose()
        self.assertIn(f"texts: a text was not read: {self.guide}", self.section("Sources not available"))

    def test_a_texts_file_that_cannot_be_read_is_refused(self):
        for content in ("not json", "{}"):
            with self.subTest(content=content):
                self.setUp()
                self.run_of()
                self.write(os.path.join(self.out, "texts.json"), content)
                self.refuses("texts.json of the --out folder cannot be read")


class LineTest(ProposeCase):
    """F31: the line of a quote that only the masked text holds."""

    KEY = "-----BEGIN PRIVATE KEY-----\nAAAA\nBBBB\nCCCC\n-----END PRIVATE KEY-----\n"

    def line_of(self, content, quote):
        self.setUp()
        path = self.track("docs/secret.md", content)
        self.run_of()
        proposal = self.one(self.problem(kind="correction", texts=[path], quotes=[quote]))
        return proposal["cases"][0]["line"]

    def test_the_line_is_that_of_the_text(self):
        secret = "password=hunter2hunter2"
        for content, quote, line in ((self.KEY + "export " + secret + "\n", "export " + secret, 6),
                                     (self.KEY + "export " + secret + "\n", "export password=***", 6),
                                     ("first\nuse " + secret + " here\n" + self.KEY, "use password=*** here", 2),
                                     ("a " + secret + "\n" + self.KEY + "b " + secret + " end\n", "b password=*** end", 7)):
            with self.subTest(quote=quote, line=line):
                self.assertEqual(self.line_of(content, quote), line)


    def test_a_masked_quote_that_no_text_holds_is_no_statement(self):
        path = self.track("docs/u.md", "Use curl -u admin: with your own key.\n\n\nRun the tests now.\n")
        self.rows(*self.stops(1))
        for quote in ("curl -u admin:*** now", "curl -u admin:***", "***Run the tests now.", "with your *** tests now"):
            with self.subTest(quote=quote):
                self.setUp()
                path = self.track("docs/u.md", "Use curl -u admin: with your own key.\n\n\nRun the tests now.\n")
                self.rows(*self.stops(1))
                self.run_of()
                self.assertEqual(self.propose(self.problem(groups=[self.group("worker-stopped")], texts=[path], quotes=[quote])), {})
                self.assertIn("new cases: 1", self.section("Problems"))

    def test_a_text_that_cannot_be_read_is_named_as_a_source_that_was_not_available(self):
        self.run_of()
        os.unlink(self.guide)
        self.propose(self.problem(kind="correction", texts=[self.guide], quotes=["The build uses make."]))
        self.assertIn(f"texts: cannot read {self.guide}", self.section("Sources not available"))


class OrderTest(ProposeCase):
    """6.8 and 8.3."""

    def test_the_order_is_by_minutes_then_cases_then_title(self):
        self.rows(*self.denial("alpha", 10, 70, "c1"), *self.denial("beta", 100, 340, "c2"), *self.stops(2, "orca orchestration "
                  "worker-abandon --dispatch d1"), *self.denial("gamma", 400, 460, "c3"), *self.denial("delta", 500, 560, "c4"),
                  *self.denial("delta", 600, 660, "c5"))
        self.run_of()
        groups = {name: self.group("call-denied", name) for name in ("alpha", "beta", "gamma", "delta")}
        problems = [self.problem(title, groups=[groups[name]], kind="correction") for title, name in
                    (("z one minute", "alpha"), ("four minutes", "beta"), ("b one minute", "gamma"), ("two cases", "delta"))]
        made = self.propose(*problems)
        self.assertEqual([item["title"] for item in made.values()], ["four minutes", "two cases", "b one minute", "z one minute"])
        self.assertEqual(self.answered["proposals"], list(made))
        titles = [line[4:] for line in self.section("Problems").splitlines() if line.startswith("### ")]
        self.assertEqual(titles, ["four minutes", "two cases", "b one minute", "z one minute"])

    def test_at_equal_minutes_more_cases_come_first(self):
        self.rows(*self.denial("alpha", 10, 70, "c1"), *self.denial("beta", 100, 130, "c2"), *self.denial("beta", 200, 230, "c3"))
        self.run_of()
        made = self.propose(self.problem("a one case", groups=[self.group("call-denied", "alpha")], kind="correction"),
                            self.problem("b two cases", groups=[self.group("call-denied", "beta")], kind="correction"))
        self.assertEqual([(item["title"], item["minutes"]) for item in made.values()], [("b two cases", 1.0), ("a one case", 1.0)])

    def test_the_same_minute_of_two_transcripts_counts_twice(self):
        self.rows(*self.denial("alpha", 10, 70, "c1"))
        self.rows(*self.denial("alpha", 10, 70, "c2"), session="s2")
        self.run_of()
        proposal = self.one(self.problem(groups=[self.group("call-denied", "alpha")]))
        self.assertEqual((len(proposal["cases"]), proposal["minutes"]), (2, 2.0))

    def test_a_minute_that_two_cases_share_counts_once(self):
        self.rows(bash(10, "c1", "alpha"), bash(10, "c2", "beta"), denied(10, "c1", "permission-mode"),
                  denied(10, "c2", "permission-mode"), say(610, "reply", id="m9"))
        self.run_of()
        proposal = self.one(self.problem(groups=[self.group("call-denied", "alpha"), self.group("call-denied", "beta")]))
        self.assertEqual([case["minutes"] for case in proposal["cases"]], [10.0, 10.0])
        self.assertEqual(proposal["minutes"], 10.0)


class ActionTest(ProposeCase):
    """5.9 and 10.2 to 10.4."""

    def setUp(self):
        super().setUp()
        self.track(".claude/skills/own/SKILL.md", "own\n")

    def config_repo(self):
        self.init_repo(self.config, CONFIG_ORIGIN)
        self.track("hooks/gate.py", repo=self.config)
        self.track("CLAUDE.md", repo=self.config)

    def action(self, target, **keys):
        self.run_of()
        keys.setdefault("text", self.issue_text())
        proposal = self.one(self.problem(kind="correction", texts=[self.guide], quotes=["The build uses make."], target=target, **keys))
        self.assertEqual((proposal["target"], proposal["issue"]), (target, None))
        return proposal["action"]

    def listed(self, target, **keys):
        self.assertEqual(self.action(target, text="in plain words", **keys), "list")

    def edits(self, *files):
        return [{"file": path, "old": "first line", "new": "second line"} for path in files]

    def test_a_memory_file_is_edited(self):
        self.assertEqual(self.action(self.note, text=self.edits(self.note)), "edit-memory")

    def test_a_new_memory_file_is_edited(self):
        path = os.path.join(self.memory, "new.md")
        self.assertEqual(self.action(path, text=[{"file": path, "old": "", "new": "a fact"}]), "edit-memory")

    def test_a_tracked_file_of_the_product_repo_is_an_issue_when_it_has_a_tracker(self):
        self.assertEqual(self.action("src/app.py"), "new-issue")

    def test_a_product_file_with_no_tracker_is_listed(self):
        self.listed("src/app.py", tracker=False)

    def test_a_new_file_in_a_top_folder_with_tracked_files_is_an_issue(self):
        self.assertEqual(self.action("src/new/other.py"), "new-issue")

    def test_a_path_in_a_linked_worktree_stands_for_the_main_checkout(self):
        self.assertEqual(self.action(os.path.join(self.linked, "src", "app.py")), "new-issue")

    def test_a_path_in_a_removed_worktree_stands_for_the_main_checkout(self):
        self.assertEqual(self.action(os.path.join(self.trees, "removed", "src", "app.py")), "new-issue")

    def test_a_product_repo_whose_files_git_cannot_list_is_refused(self):
        self.run_of()
        self.write(os.path.join(self.main, ".git", "index"), "broken")
        self.refuses("git cannot list the files", self.problem(kind="correction", texts=[self.guide],
                     quotes=["The build uses make."], target="src/app.py", text=self.issue_text()))

    def test_every_other_target_is_listed(self):
        self.write(os.path.join(self.main, "local.txt"), "untracked\n")
        for target in ("Orca", "Claude Code", "local.txt", "new-at-the-root.md", "other/new.py", "/etc/hosts", "a\0b", "src"):
            with self.subTest(target=target):
                self.setUp()
                self.write(os.path.join(self.main, "local.txt"), "untracked\n")
                self.listed(target)

    def test_a_file_of_the_config_repo_is_an_issue(self):
        for name in ("hooks/gate.py", "CLAUDE.md", "hooks/new-hook.py"):
            with self.subTest(name=name):
                self.setUp()
                self.config_repo()
                self.assertEqual(self.action(os.path.join(self.config, name), tracker=False), "new-issue")

    def test_an_untracked_file_of_the_config_folder_is_listed(self):
        for name in ("settings.local.json", "plugins/p/SKILL.md"):
            with self.subTest(name=name):
                self.setUp()
                self.config_repo()
                self.write(os.path.join(self.config, name), "x")
                self.listed(os.path.join(self.config, name))

    def test_with_no_config_repo_a_config_file_is_listed(self):
        for origin in (None, "https://gitlab.example/o/r.git"):
            with self.subTest(origin=origin):
                self.setUp()
                self.init_repo(self.config, origin)
                self.track("CLAUDE.md", repo=self.config)
                self.listed(os.path.join(self.config, "CLAUDE.md"))
        self.setUp()
        self.write(os.path.join(self.config, "CLAUDE.md"), "x")
        self.listed(os.path.join(self.config, "CLAUDE.md"))

    def test_a_known_problem_is_a_comment_for_each_kind_of_target(self):  # CM42
        for target in (None, "src/app.py", "Orca"):
            with self.subTest(target=target):
                self.setUp()
                self.run_of()
                proposal = self.one(self.problem(texts=[self.guide], quotes=["The build uses make."], target=target or self.note,
                                                 issue={"link": ISSUE, "state": "open"}, text="one more"))
                self.assertEqual((proposal["action"], proposal["issue"]), ("comment", ISSUE))


class EditTest(ProposeCase):
    """10.1."""

    def edit_problem(self, file):
        return self.problem(kind="correction", texts=[self.guide], quotes=["The build uses make."], target=self.note,
                            text=[{"file": file, "old": "", "new": "x"}])

    def test_an_edit_outside_the_memory_folder_is_refused(self):
        outside = self.write(os.path.join(self.root, "outside.md"), "x\n")
        link = os.path.join(self.memory, "link.md")
        os.symlink(outside, link)
        folder = os.path.join(self.memory, "folder")
        os.symlink(self.folder("elsewhere"), folder)
        self.run_of()
        for file in (outside, link, os.path.join(folder, "new.md"), os.path.join(self.memory, "..", "x.md"), "note.md", self.memory,
                     "src/app.py"):
            with self.subTest(file=file):
                self.refuses("not inside the memory/ folder", self.edit_problem(file))

    def test_an_edit_path_with_the_home_sign_is_stored_as_a_full_path(self):
        self.run_of()
        self.env["HOME"] = self.root
        proposal = self.one(self.edit_problem("~/" + os.path.relpath(self.note, self.root)))
        self.assertEqual(proposal["text"][0]["file"], self.note)


class FormTest(ProposeCase):
    """7.11, 7.13 and the text forms of 5.8."""

    def setUp(self):
        super().setUp()
        self.rows(*self.stops(2))
        self.run_of()

    def stop(self, **keys):
        return self.problem(groups=[self.group("worker-stopped")], **keys)

    def test_a_blank_quote_is_refused(self):
        for quote in ("", "  \n "):
            with self.subTest(quote=quote):
                self.setUp()
                self.refuses("a quote is blank", self.stop(quotes=["some words", quote]))

    def test_one_group_in_two_problems_is_refused(self):
        self.refuses("one group is in two problems", self.stop(), self.stop(title="two"))

    def test_an_unknown_group_text_or_earlier_proposal_is_refused(self):
        self.refuses("unknown group id", self.problem(groups=["g99"]))
        self.refuses("not in the list of the texts in scope", self.problem(texts=["/nowhere.md"]))
        self.refuses("unknown earlier proposal", self.stop(earlier=["r9-p9"]))

    def test_an_earlier_proposal_with_an_issue_needs_its_state(self):
        self.state(proposals=[self.earlier(issue=ISSUE)])
        self.refuses("no state in issue_states", self.stop(earlier=["r0-p1"]))

    def test_a_problems_file_of_another_form_is_refused(self):
        self.refuses("is not valid JSON", content="{")
        self.refuses("no list of problems", content="{}")
        self.refuses("is no object with the keys", self.stop(more=1))
        for key in ("earlier", "issue", "text", "tracker"):
            with self.subTest(missing=key):
                problem = self.stop()
                del problem[key]
                self.refuses("lacks earlier, issue, text or tracker", problem)
        for keys, reason in (({"kind": "other"}, "unknown kind"), ({"earlier": "r0-p1"}, "no list of ids"), ({"tracker": 1}, "tracker"),
                             ({"issue": {"link": ISSUE}}, "issue is not"), ({"issue": "none"}, "issue is not"),
                             ({"issue": {"link": ISSUE, "state": "unknown"}}, "issue is not"),
                             ({"issue_states": {"r0-p1": "gone"}}, "issue_states"), ({"issue_states": []}, "issue_states"),
                             ({"quotes": []}, "no quote"), ({"groups": []}, "no group and no text")):
            with self.subTest(keys=keys):
                self.refuses(reason, self.problem(**{"groups": [self.group("worker-stopped")], **keys}))

    def test_a_text_of_another_form_than_its_action_is_refused(self):
        memory = {"target": self.note}
        edit = {"file": self.note, "old": "", "new": "x"}
        cases = (({"target": "src/app.py"}, ("plain", {"title": "t"}, {"title": "t", "body": " "}, {"title": "a\nb", "body": "b"})),
                 (memory, ("plain", [], [{**edit, "more": 1}], [{"file": self.note, "new": "x"}], [{**edit, "old": None}])),
                 ({"target": "Orca"}, ("", [edit])),
                 ({"issue": {"link": ISSUE, "state": "open"}}, ("", self.issue_text())))
        for keys, texts in cases:
            for text in texts:
                with self.subTest(keys=keys, text=text):
                    self.refuses("the text of", self.stop(text=text, **keys))

    def test_a_run_with_no_problem_and_the_groups_that_no_problem_names(self):
        self.assertEqual(self.propose(), {})
        section = self.section("Groups that no problem names")
        self.assertIn("worker-stopped", section)
        self.assertIn("count 2, not measured", section)
        self.assertNotIn("owner-input", section)


class PrivateNameTest(ProposeCase):
    """10.5."""

    def setUp(self):
        super().setUp()
        self.init_repo(self.config, CONFIG_ORIGIN)
        self.track("hooks/gate.py", repo=self.config)

    def config_problem(self, body, **keys):
        keys.setdefault("text", self.issue_text(body))
        return self.problem(kind="correction", texts=[self.guide], quotes=["The build uses make."],
                            target=os.path.join(self.config, "hooks", "gate.py"), **keys)

    def closed(self, link):
        return {"link": link, "state": "closed"}

    def refused_after_collect(self, reason, problem):
        self.setUp()
        self.run_of()
        self.refuses(reason, problem())

    def accepted_after_collect(self, problem):
        self.setUp()
        self.run_of()
        self.assertEqual(self.one(problem())["action"], "new-issue")

    def test_a_config_issue_cannot_link_a_closed_issue_with_a_private_name_and_needs_no_link(self):
        self.accepted_after_collect(lambda: self.config_problem("The change.", issue=self.closed(ISSUE)))
        self.refused_after_collect("names #9, which is another issue in the config repo",
                                   lambda: self.config_problem("See #9.", issue=self.closed(ISSUE)))
        self.refused_after_collect("holds a private name", lambda: self.config_problem(ISSUE, issue=self.closed(ISSUE)))

    def test_a_bare_number_links_only_a_closed_issue_of_the_repo_that_gets_the_new_issue(self):
        other = "https://github.com/other-org/lib/issues/9"
        self.accepted_after_collect(lambda: self.config_problem("See #5.", issue=self.closed(CONFIG_ISSUE)))
        self.refused_after_collect("does not link", lambda: self.config_problem("no link", issue=self.closed(CONFIG_ISSUE)))
        self.refused_after_collect("does not link", lambda: self.config_problem("See #9.", issue=self.closed(other)))
        self.accepted_after_collect(lambda: self.config_problem(other, issue=self.closed(other)))

        def product(body):
            return {**self.config_problem(body, issue=self.closed(CONFIG_ISSUE)), "target": "src/app.py"}

        self.refused_after_collect("does not link", lambda: product("See #5."))
        for body in ("cfg-owner/cfg-tools#5", CONFIG_ISSUE):
            with self.subTest(body=body):
                self.accepted_after_collect(lambda: product(body))

    def test_each_kind_of_private_name_is_refused_in_another_letter_case(self):
        pull = {"number": 3, "title": "t", "headRefName": "feat/closed-branch", "closedAt": ago(1), "mergedAt": None,
                "url": "https://github.com/acme-org/widget-app/pull/3", "isCrossRepository": False}
        self.write(os.path.join(self.root, "pulls.json"), json.dumps([pull]))
        self.write(os.path.join(self.root, "bin", "gh"), f"#!/bin/sh\ncat {self.root}/pulls.json\n")
        self.session("Secret-Session", [typed(0, "go", origin="peer", cwd=self.main, gitBranch="feat/used-branch")])
        self.run_of()
        names = {name: name for name in ("widget-app", "acme-org", "feat/used-branch", "feat/linked", "feat-linked", "widget-main",
                                         self.home, "fakeuser", "feat/closed-branch")}
        names.update({"secret-session": "Secret-Session", ORIGIN_URL: "acme-org"})  # the first private name that the text holds
        for name, printed in names.items():
            with self.subTest(name=name):
                self.refuses(f"holds a private name: {printed}\n", self.config_problem(f"see {name.upper()} here"))
        self.refuses("holds a private name", self.config_problem("fine", text={"title": "in Acme-Org", "body": "b"}))

    def test_a_name_inside_a_word_is_refused(self):  # CM38
        self.run_of()
        self.refuses("holds a private name", self.config_problem("the fakeusers file"))

    def test_the_allowed_names_pass(self):
        for number, branch in enumerate(("main", "master", "develop", "HEAD", "config")):
            self.session(f"s{number}-branch", [typed(0, "go", origin="peer", cwd=self.main, gitBranch=branch)])
        self.run_of()
        body = "main, master, develop, HEAD and config"
        self.assertEqual(self.one(self.config_problem(body))["action"], "new-issue")

    def test_a_private_name_inside_an_allowed_name_passes_only_there(self):
        self.session("ai", [typed(0, "go", origin="peer", cwd=self.main)])
        self.run_of()
        self.assertEqual(len(self.propose(self.config_problem("on main."))), 1)
        self.setUp()
        self.session("ai", [typed(0, "go", origin="peer", cwd=self.main)])
        self.run_of()
        self.refuses("holds a private name", self.config_problem("main-ai"))

    def test_a_repo_of_the_run_with_the_origin_of_the_config_repo_is_checked(self):
        self.git(self.main, "remote", "set-url", "origin", CONFIG_ORIGIN)
        self.run_of()
        self.refuses("holds a private name", {**self.config_problem("by fakeuser"), "target": "src/app.py"})

    def test_a_comment_on_an_issue_of_the_config_repo_is_checked(self):
        self.run_of()
        problem = self.config_problem("x", issue={"link": CONFIG_ISSUE, "state": "open"})
        self.refuses("holds a private name", {**problem, "text": "seen by fakeuser"})

    def test_every_spelling_of_a_config_issue_link_is_checked(self):
        self.run_of()
        for link in (CONFIG_ISSUE.replace("https:", "http:"), CONFIG_ISSUE.replace("github.com", "www.github.com"),
                     CONFIG_ISSUE.upper(), f"{CONFIG_ISSUE}#issuecomment-1"):
            with self.subTest(link=link):
                problem = self.config_problem("x", issue={"link": link, "state": "open"})
                self.refuses("holds a private name", {**problem, "text": "seen by fakeuser"})

    def test_a_name_that_only_an_exported_ledger_holds_is_refused(self):
        folder = os.path.join(self.tmp, "claude-workflow-audit")
        os.makedirs(folder, mode=0o700)
        record = {"remote_url": ORIGIN_URL, "branch": "feat/a", "base": "release/secret-base", "time": ago(1)}
        path = self.write(os.path.join(folder, "a" * 40 + ".json"), json.dumps(record))
        os.chmod(path, 0o600)
        self.session("one", [typed(0, "go", origin="peer", cwd=self.main, gitBranch="feat/a")])
        self.run_of()
        self.refuses("holds a private name: release/secret-base\n", self.config_problem("see RELEASE/SECRET-BASE here"))

    def test_a_comment_on_a_product_issue_and_a_product_issue_are_not_checked(self):
        self.run_of()
        problem = self.config_problem("x", issue={"link": ISSUE, "state": "open"})
        self.assertEqual(self.one({**problem, "text": "seen by fakeuser"})["action"], "comment")
        self.setUp()
        self.run_of()
        proposal = self.one({**self.config_problem("by fakeuser"), "target": "src/app.py"})
        self.assertEqual(proposal["action"], "new-issue")

    def test_a_run_on_the_config_repo_allows_its_name_owner_and_tracked_paths(self):
        self.track("docs/a.md", "The docs use sphinx.\n", repo=self.config)
        self.session("s9", [typed(0, "go", origin="peer", cwd=self.config, gitBranch="hooks/gate.py")])
        out = self.out_folder()
        self.assertEqual(self.script("collect", "--repo", self.config, "--out", out, "--since", date_ago(3)).returncode, 0)
        self.out = out
        problem = self.problem(kind="correction", texts=[os.path.join(self.config, "docs", "a.md")], quotes=["The docs use sphinx."],
                               target="hooks/gate.py", text=self.issue_text("cfg-owner/cfg-tools changes hooks/gate.py"))
        made = self.propose(problem, repo=self.config)
        self.assertEqual([item["action"] for item in made.values()], ["new-issue"])

    def test_a_config_run_allows_no_name_of_another_remote(self):  # 10.5: its own name and owner are the ones of `origin`
        self.track("docs/a.md", "The docs use sphinx.\n", repo=self.config)
        self.git(self.config, "remote", "add", "backup", "https://github.com/secret-org/secret-repo")
        self.git(self.config, "remote", "add", "fork", "https://github.com/cfg-owner/hidden-fork")
        self.session("s9", [typed(0, "go", origin="peer", cwd=self.config)])
        out = self.out_folder()
        self.assertEqual(self.script("collect", "--repo", self.config, "--out", out, "--since", date_ago(3)).returncode, 0)
        for body in ("https://github.com/secret-org/secret-repo", "secret-org/secret-repo", "secret-repo", "secret-org",
                     "https://github.com/cfg-owner/hidden-fork", "hidden-fork"):
            with self.subTest(body=body):
                problem = self.problem(kind="correction", texts=[os.path.join(self.config, "docs", "a.md")],
                                       quotes=["The docs use sphinx."], target="docs/a.md", text=self.issue_text(f"See {body} now."))
                done = self.script("propose", "--repo", self.config, "--out", out, "--problems", self.file_of([problem]))
                self.assertEqual(done.returncode, 2, done.stdout)
                self.assertIn("holds a private name", done.stderr)

    def test_a_config_run_allows_its_owner_inside_the_url_of_the_repo(self):  # 11.10: its public URL holds the owner
        self.track("docs/a.md", "The docs use sphinx.\n", repo=self.config)
        self.session("s9", [typed(0, "go", origin="peer", cwd=self.config, gitBranch="cfg")])  # a private name in the owner
        out = self.out_folder()
        self.assertEqual(self.script("collect", "--repo", self.config, "--out", out, "--since", date_ago(3)).returncode, 0)
        self.out = out

        def problem(body):
            return self.problem(kind="correction", texts=[os.path.join(self.config, "docs", "a.md")],
                                quotes=["The docs use sphinx."], target="docs/a.md", text=self.issue_text(body))

        for body in ("otherorg/cfg-owner", "cfg-owner/cfg-tools-private", "cfg-owner/other"):
            with self.subTest(body=body):
                done = self.script("propose", "--repo", self.config, "--out", out, "--problems", self.file_of([problem(body)]))
                self.assertEqual(done.returncode, 2, done.stdout)
                self.assertIn("holds a private name: cfg", done.stderr)
        made = self.propose(problem("See cfg-owner/cfg-tools#5, https://github.com/cfg-owner/cfg-tools/issues/5 and "
                                    "github.com/cfg-owner/cfg-tools/pull/6."), repo=self.config)
        self.assertEqual([item["action"] for item in made.values()], ["new-issue"])


ORIGIN_URL = "https://github.com/acme-org/widget-app.git"


class ReportTest(ProposeCase):
    """9.1, 9.2 and the counts and names of 3.6, 6.1, 6.3 and 7.11."""

    def test_the_parts_of_the_report(self):
        self.write(os.path.join(self.config, "settings.json"), json.dumps({"cleanupPeriodDays": 2}))
        self.running("live-session")
        self.session("live-session", [typed(0, "go", origin="peer", cwd=self.main)])
        gone = os.path.join(self.trees, "other-place", "gone")
        os.makedirs(os.path.dirname(gone))
        self.session("lost-session", [typed(0, "go", origin="peer", cwd=os.path.join(self.root, "elsewhere", "widget-main", "x"))])
        self.session("s0", [typed(0, "go", origin="peer", cwd=self.linked)])
        self.session("foreign-session", [typed(0, "go", origin="peer", cwd=os.path.join(self.trees, "gone")),
                                         {"type": "pr-link", "timestamp": at(1), "prRepository": "o/r"}])
        self.rows("{ not a row", typed(30, "no, do it the other way", cwd=self.main), *self.denial("alpha", 40, 100))
        self.run_of()
        self.propose(self.problem(groups=[self.group("call-denied")], quotes=["words of the batch"]))
        run = self.run_data
        self.group("owner-input")  # the run has such a group, and no problem names it
        self.assertNotIn("owner-input", self.section("Groups that no problem names"))
        for part in (f"range: {run['range']['from']} to {run['range']['to']}", f"lost period: {run['lost']['from']}",
                     "unreadable rows: 1", f"waiting time for the owner: {run['waiting_minutes']:g} minutes",
                     "calls with an unknown result, counted as not failed: 0",
                     "review rounds not used, their reviewer has no transcript: 0", "tests-failed not checked", "Read: 2",
                     "- s1: from", "- s0: from", "Skipped, they run: 1", "- live-session: read from",
                     f"{os.path.join(self.trees)}: 1 sessions", "words of the batch", "Cause: the cause", "transcript ", "row "):
            with self.subTest(part=part):
                self.assertIn(part, self.report)
        self.assertIn("call-denied, 1 minutes: session s1", self.section("Problems"))
        for item in run["unavailable"]:
            self.assertIn(item["reason"], self.section("Sources not available"))
        name = os.path.basename(self.answered["report"])
        self.assertRegex(name, rf"^\d{{4}}-\d{{2}}-\d{{2}}-{self.answered['run']}\.md$")
        self.assertEqual(os.path.dirname(self.answered["report"]), self.state_folder)

    def test_a_case_with_no_time_and_the_lost_ledgers_and_the_counts(self):
        self.rows(*self.stops(2))
        self.run_of()
        data = {**self.run_data, "rounds_without_transcript": 3, "unknown_results": 4, "lost_at_boot": ago(1), "lost": None}
        self.write(os.path.join(self.out, "run.json"), json.dumps(data))
        self.propose(self.problem(groups=[self.group("worker-stopped")]))
        for part in ("lost period: none", "are lost", "their reviewer has no transcript: 3", "counted as not failed: 4",
                     "worker-stopped, not measured"):
            self.assertIn(part, self.report)

    def test_the_evidence_lines_and_the_findings_of_an_event(self):
        self.rows(*self.stops(2))
        self.run_of()
        events = [{**event, "evidence": ["S2: the run is missing"], "findings": ["finding F1 a.py:3: wrong"]}
                  for event in self.run_data["events"]]
        self.write(os.path.join(self.out, "run.json"), json.dumps({**self.run_data, "events": events}))
        proposal = self.one(self.problem(groups=[self.group("worker-stopped")]))
        self.assertEqual(proposal["cases"][0]["details"], ["S2: the run is missing", "finding F1 a.py:3: wrong"])
        self.assertIn("  - S2: the run is missing", self.report)
        self.assertIn("  - finding F1 a.py:3: wrong", self.report)

    def test_an_event_with_no_row_says_so(self):
        self.rows(*self.stops(2))
        self.run_of()
        events = [{**event, "transcript": None, "row": None} for event in self.run_data["events"]]
        self.write(os.path.join(self.out, "run.json"), json.dumps({**self.run_data, "events": events}))
        self.propose(self.problem(groups=[self.group("worker-stopped")]))
        self.assertIn("- worker-stopped, not measured: session s1, no row", self.report)

    def test_the_evidence_of_a_dead_link_and_of_a_closed_pull_request(self):
        path = self.track("notes.md", "see [a](gone-a.md)\n")
        pull = {"number": 3, "title": "t", "headRefName": "feat/x", "closedAt": ago(1), "mergedAt": None,
                "url": "https://github.com/acme-org/widget-app/pull/3", "isCrossRepository": False}
        self.write(os.path.join(self.root, "pulls.json"), json.dumps([pull]))
        self.write(os.path.join(self.root, "bin", "gh"), f"#!/bin/sh\ncat {self.root}/pulls.json\n")
        self.run_of()
        self.propose(self.problem(groups=[self.group("dead-link"), self.group("work-discarded")]))
        self.assertIn(f"gone-a.md ({path}, line 1: see [a](gone-a.md))", self.report)
        self.assertIn(pull["url"], self.report)

    def test_a_secret_in_the_problems_file_is_masked_in_the_report(self):
        self.rows(*self.stops(2))
        self.run_of()
        secret = "password: hunter2hunter2"
        proposal = self.one(self.problem(secret, cause="c\n" + secret, groups=[self.group("worker-stopped")], quotes=[secret],
                                         target=secret, text=f"list\n{secret}"))
        self.assertNotIn("hunter2", self.report)
        self.assertIn("password", self.report)
        self.assertEqual(proposal["text"], f"list\n{secret}")  # CM39: the state keeps the text as given

    def test_a_secret_in_a_memory_edit_is_masked_in_the_report(self):
        self.run_of()
        secret = "password: hunter2hunter2"
        edits = [{"file": self.note, "old": secret, "new": secret}]
        proposal = self.one(self.problem(kind="correction", texts=[self.guide], quotes=["The build uses make."], target=self.note,
                                         text=edits))
        self.assertNotIn("hunter2", self.report)
        self.assertEqual(proposal["text"], edits)  # CM39: `apply` needs the old text as given

    def test_the_proposals_are_the_last_part_with_their_text(self):
        self.rows(*self.stops(2))
        self.run_of()
        proposal = self.one(self.problem(groups=[self.group("worker-stopped")], text="## Proposals\nin plain words"))
        part = self.report.split("\n## Proposals\n")
        self.assertEqual(len(part), 2)
        self.assertIn(f"### {proposal['id']}: a problem", part[1])
        self.assertIn("answer: none, result: none", part[1])
        self.assertIn("> in plain words", part[1])


EMPTY_REPORT = """# Postmortem r1

## Run

- range: {start} to 2026-03-01T12:00:00.000Z
- lost period: none
- waiting time for the owner: 0 minutes
- unreadable rows: 0
- calls with an unknown result, counted as not failed: 0
- review rounds not used, their reviewer has no transcript: 0

## Sessions

Read: 0
Skipped, they run: 0
Unattributed, not read:
- none

## Sources not available

- none

## Issues with an unknown state

- none

## Problems

None.

## Known problems

None.

## Rejected problems

None.

## Problems with a proposal to apply

None.

## Groups that no problem names

- none

## Proposals

No proposal.
"""

FULL_REPORT = """# Postmortem r1

## Run

- range: {start} to 2026-03-01T12:00:00.000Z
- lost period: L1 to L2
- the ledgers and the audit records from before B are lost
- waiting time for the owner: 1.5 minutes
- unreadable rows: 2
- calls with an unknown result, counted as not failed: 3
- review rounds not used, their reviewer has no transcript: 4

## Sessions

Read: 1
- s1: from A to 2026-02-01T00:00:00.000Z
Skipped, they run: 1
- s2: read from 2026-02-02T00:00:00.000Z in the next run
Unattributed, not read:
- /trees: 5 sessions

## Sources not available

- gh: not found
- tests-failed not checked: no command
- tracker: the search for an issue failed: a known one

## Issues with an unknown state

- {unknown}

## Problems

### events

failure, new cases: 3, minutes: 2.5
Cause: the cause
Proposal: r1-p1
Quote: said in the batch
- call-denied, 2.5 minutes: session s1, transcript t.jsonl, row 9
  - detail
- dead link, not measured: gone.md (c.md, line 7: see gone)
- statement, not measured: The build uses make. ({guide}, line 3)

### no line

correction, new cases: 1, minutes: 0
Cause: the cause
Proposal: r1-p2
- statement, not measured: words of no line ({guide})

## Known problems

### a known one

failure, new cases: 0, minutes: 0
Cause: the cause
Open issue: {unknown}
No proposal
Quote: no new case

## Rejected problems

### dated

failure, new cases: 0, minutes: 0
Cause: the cause
Rejected on 2026-01-02T03:04:05.000Z (r0-p1)
No proposal
Quote: xxxxxxxx

### undated

failure, new cases: 0, minutes: 0
Cause: the cause
Rejected on an unknown date (r0-p2)
No proposal
Quote: xxxxxxxx

## Problems with a proposal to apply

### never tried

failure, new cases: 0, minutes: 0
Cause: the cause
Proposal r0-p4 is to apply, result: none
No proposal
Quote: xxxxxxxx

### waiting

failure, new cases: 0, minutes: 0
Cause: the cause
Proposal r0-p3 is to apply, result: failed
No proposal
Quote: xxxxxxxx

## Groups that no problem names

- g3 worker-stopped: not named (count 2, 3 minutes)

## Proposals

### r1-p1: events

action: new-issue, target: src/app.py
answer: none, result: none
- title: fix the gate
  > The change.

### r1-p2: no line

action: edit-memory, target: {note}
answer: none, result: none
- file: {note}
  old:
  > before
  new:
  > after
"""


class ReportTextTest(ProposeCase):
    """9.2: each part and each line of a report with every kind of entry, and of a report with nothing."""

    END = "2026-03-01T12:00:00.000Z"

    def report_of(self, problems, **run):
        self.run_of()
        start = self.run_data["range"]["from"]
        data = {**self.run_data, "range": {"from": start, "to": self.END}, "lost": None, "lost_at_boot": None, "waiting_minutes": 0,
                "invalid_rows": 0, "unknown_results": 0, "rounds_without_transcript": 0, "unavailable": [], "not_checked": [],
                "sessions": {"read": [], "skipped": [], "unattributed": []}, "events": [], "groups": [], **run}
        self.write(os.path.join(self.out, "run.json"), json.dumps(data))
        self.propose(*problems)
        return start

    def test_a_report_with_nothing(self):
        start = self.report_of([])
        self.assertEqual(self.report, EMPTY_REPORT.format(start=start))

    def test_a_report_with_every_part(self):
        unknown = "https://github.com/acme-org/widget-app/issues/4"
        self.state(proposals=[
            self.earlier("r0-p1", answer="reject"), self.earlier("r0-p2", answer="reject", answered=None),
            self.earlier("r0-p3", result="failed"), self.earlier("r0-p4", result=None), self.earlier("r0-p5", issue=unknown)])
        groups = [{"id": "g1", "event": "call-denied", "label": "named", "count": 1, "minutes": 2.5},
                  {"id": "g2", "event": "dead-link", "label": "named too", "count": 1, "minutes": None},
                  {"id": "g3", "event": "worker-stopped", "label": "not named", "count": 2, "minutes": 3},
                  {"id": "g4", "event": "owner-input", "label": "an input", "count": 1, "minutes": 0}]
        events = [{"event": "call-denied", "group": "g1", "session": "s1", "transcript": "t.jsonl", "row": 9, "time": at(1),
                   "minutes": 2.5, "spans": {"t.jsonl": [["2026-02-01T00:00:00.000Z", "2026-02-01T00:02:30.000Z"]]},
                   "evidence": ["detail"]},
                  {"event": "dead-link", "group": "g2", "text": "c.md", "spans": None,
                   "targets": [{"target": "gone.md", "line": 7, "source": "see gone"}]}]
        problems = [
            self.problem("events", groups=["g1", "g2"], texts=[self.guide], quotes=["The build uses make.", "said in the batch"],
                         target="src/app.py", text=self.issue_text()),
            self.problem("no line", kind="correction", texts=[self.guide], quotes=["words of no line"], target=self.note,
                         text=[{"file": self.note, "old": "before", "new": "after"}]),
            self.problem("a known one", texts=[self.guide], earlier=["r0-p5"], issue="unknown", issue_states={"r0-p5": "unknown"},
                         quotes=["no new case"]),
            *(self.problem(title, texts=[self.guide], earlier=[identifier], quotes=["x" * 8])
              for title, identifier in (("dated", "r0-p1"), ("undated", "r0-p2"), ("waiting", "r0-p3"), ("never tried", "r0-p4")))]
        # the problems with an earlier proposal name a group only, so they have no new case
        for problem in problems[2:]:
            problem.update(texts=[], groups=[f"g{len(groups) + problems.index(problem)}"])
        groups += [{"id": problem["groups"][0], "event": "owner-input", "label": "of a known one", "count": 1, "minutes": 0}
                   for problem in problems[2:]]
        start = self.report_of(
            problems, lost={"from": "L1", "to": "L2"}, lost_at_boot="B", waiting_minutes=1.5, invalid_rows=2, unknown_results=3,
            rounds_without_transcript=4, unavailable=[{"source": "gh", "reason": "not found"}],
            not_checked=[{"event": "tests-failed", "reason": "no command"}], events=events, groups=groups,
            sessions={"read": [{"id": "s1", "from": "A", "last": "2026-02-01T00:00:00.000Z"}],
                      "skipped": [{"id": "s2", "from": "2026-02-02T00:00:00.000Z"}],
                      "unattributed": [{"parent": "/trees", "sessions": 5}]})
        self.assertEqual(self.report, FULL_REPORT.format(start=start, unknown=unknown, guide=self.guide, note=self.note))


class StateTest(ProposeCase):
    """5.1 to 5.6."""

    def test_the_pending_run_stands_beside_the_old_marker(self):
        marker = ago(20)
        self.state(marker=marker, sessions={"s1": {"from": marker}})
        self.running("live-session")
        self.session("live-session", [typed(0, "go", origin="peer", cwd=self.main)])
        self.rows(*self.stops(2))
        run = self.run_of()
        proposal = self.one(self.problem(groups=[self.group("worker-stopped")]))
        state = self.stored()
        self.assertEqual((state["marker"], state["sessions"]), (marker, {"s1": {"from": marker}}))
        self.assertEqual(state["pending"], {"run": proposal["run"], "marker": run["range"]["to"], "sessions": {
            "s1": {"from": at(103)}, "live-session": {"from": marker, "skipped": True}}})
        self.assertTrue(self.answered["pending"])
        self.assertEqual(state["private_names"][proposal["run"]], run["private_names"])
        self.assertIn(self.trees, state["worktree_parents"])
        for field in ("answer", "answered", "note", "result", "link"):
            self.assertIsNone(proposal[field])
        self.assertEqual(stat.S_IMODE(os.stat(self.state_folder).st_mode), 0o700)

    def test_status_shows_the_open_proposals_with_every_field(self):
        self.rows(*self.stops(2))
        self.run_of()
        proposal = self.one(self.problem(groups=[self.group("worker-stopped")]))
        self.assertEqual(sorted(proposal), sorted(FIELDS))
        self.assertEqual({key: proposal[key] for key in ("id", "run", "kind", "title", "cause", "minutes", "statements", "dead_targets",
                                                         "target", "action", "issue", "text")},
                         {"id": "r1-p1", "run": "r1", "kind": "failure", "title": "a problem", "cause": "the cause", "minutes": 0,
                          "statements": [], "dead_targets": [], "target": "Orca", "action": "list", "issue": None, "text": "do this"})
        self.assertEqual(proposal["cases"][0], {"type": "event", "event": "worker-stopped", "session": "s1", "time": at(100),
                                                "transcript": os.path.join(self.config, "projects", "p", "s1.jsonl"), "row": 2,
                                                "minutes": None, "quotes": ["some quoted words"]})
        done = self.script("status", "--repo", self.main)
        pending = json.loads(done.stdout)["pending"]
        self.assertEqual((pending["open"], pending["to-rewrite"], pending["answered"]), ([proposal], [], []))

    def test_an_entry_of_a_missing_transcript_stays_until_the_marker_moves(self):
        self.state(sessions={"removed-session": {"from": ago(40)}})
        self.rows(*self.stops(2))
        self.run_of()
        self.one(self.problem(groups=[self.group("worker-stopped")]))
        self.assertIn("removed-session", self.stored()["sessions"])

    def test_the_first_write_creates_the_folders(self):
        project = os.path.dirname(self.state_folder)
        os.rename(project, os.path.join(self.root, "moved-away"))
        self.run_of()
        self.assertFalse(os.path.exists(project))
        self.propose()
        self.assertEqual(stat.S_IMODE(os.stat(self.state_folder).st_mode), 0o700)

    def test_a_given_worktree_parent_is_stored(self):
        other = self.folder("more-trees")
        out = self.out_folder()
        self.script("collect", "--repo", self.main, "--out", out, "--since", date_ago(3), "--worktree-parent", other)
        self.out = out
        self.propose()
        self.assertIn(other, self.stored()["worktree_parents"])

    def test_with_no_proposal_the_marker_moves_at_once(self):
        self.state(worktree_parents=["/kept/parent"], sessions={"removed-session": {"from": ago(40)}})
        self.running("live-session")
        self.session("live-session", [typed(0, "go", origin="peer", cwd=self.main)])
        os.chmod(self.state_folder, 0o755)
        self.rows(say(50, "x", cwd=self.main))
        run = self.run_of()
        self.propose()
        state = self.stored()
        self.assertEqual((state["marker"], state["pending"], self.answered["pending"]), (run["range"]["to"], None, False))
        self.assertEqual(state["sessions"], {"s1": {"from": at(50)},
                                             "live-session": {"from": run["range"]["from"], "skipped": True}})
        self.assertIn("/kept/parent", state["worktree_parents"])
        self.assertEqual(state["private_names"][self.answered["run"]], run["private_names"])
        self.assertEqual(stat.S_IMODE(os.stat(self.state_folder).st_mode), 0o700)

        first = self.answered["run"]
        self.rows(say(50, "x", cwd=self.main), say(60, "new", cwd=self.main))
        again = self.run_of()
        self.assertEqual([(item["id"], item["from"], item["last"]) for item in again["sessions"]["read"]], [("s1", at(50), at(60))])
        self.propose()
        self.assertNotEqual(self.answered["run"], first)
        self.assertEqual(len(glob.glob(os.path.join(self.state_folder, "*.md"))), 2)

    def test_a_second_propose_of_one_run_is_refused(self):
        self.run_of()
        self.propose()
        self.refuses("stored already")

    def test_a_run_collected_before_the_last_finished_run_is_refused(self):
        self.run_of()
        first = self.out
        self.run_of()
        second, self.out = self.out, first
        self.propose()
        self.out = second  # its end is after the marker, its start is before it
        self.refuses("stored already")

    def test_a_pending_run_is_refused(self):
        self.run_of()
        self.state(pending={"run": "r1", "sessions": {}, "marker": ago(1)})
        self.refuses("a run is pending")

    def test_the_run_of_another_repo_is_refused(self):
        self.run_of()
        other = os.path.join(self.root, "repos", "other")
        self.init_repo(other)
        done = self.script("propose", "--repo", other, "--out", self.out, "--problems", self.file_of([]))
        self.assertEqual(done.returncode, 2)
        self.assertIn("another repo", done.stderr)

    def test_a_folder_with_no_run_and_a_bad_state_are_refused(self):
        self.out = self.folder("empty")
        self.refuses("run.json")
        self.run_of()
        self.state(private_names=[])
        self.refuses("the state file cannot be read")

    def test_a_failed_first_write_leaves_no_folder(self):
        os.rename(os.path.dirname(self.state_folder), os.path.join(self.root, "moved-away"))
        self.run_of()
        self.file_of([])
        before = self.snapshot()
        done = self.limited(10)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_a_failed_write_leaves_the_old_state_and_no_report(self):
        path = self.state(proposals=[self.earlier(text="x" * 200_000)])
        self.run_of()
        with open(path, "rb") as handle:
            before = handle.read()
        done = self.limited(100_000)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("cannot be written", done.stderr)
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), before)
        self.assertEqual(os.listdir(self.state_folder), ["state.json"])

    def limited(self, size):
        """`propose` that cannot write a file larger than `size` bytes."""
        def limit():
            resource.setrlimit(resource.RLIMIT_FSIZE, (size, size))
        return subprocess.run([sys.executable, "-I", SCRIPT, "propose", "--repo", self.main, "--out", self.out, "--problems",
                               self.file_of([])], env=self.env, capture_output=True, text=True, preexec_fn=limit, timeout=120)


class BoundaryTest(ProposeCase):
    """The limits of each rule: a case for each change that the other tests let pass."""

    def setUp(self):
        super().setUp()
        self.rows(*self.stops(2))

    def stop(self, **keys):
        return self.problem(groups=[self.group("worker-stopped")], **keys)

    def fresh(self):
        self.setUp()
        self.run_of()

    def with_run(self, **keys):
        self.run_of()
        self.write(os.path.join(self.out, "run.json"), json.dumps({**self.run_data, **keys}))

    def code(self, target, **keys):
        return self.stop(target=target, text=self.issue_text(), **keys)

    def statement(self, *quotes, texts=None, **keys):
        return self.problem(kind="correction", texts=texts or [self.guide], quotes=list(quotes), **keys)

    def test_a_session_entry_of_an_earlier_run_stays_when_the_marker_moves(self):  # 5.4
        self.run_of()
        self.session("later", [typed(0, "go", origin="peer", cwd=self.main)])
        self.state(sessions={"later": {"from": at(0)}})
        self.propose()
        self.assertEqual(self.stored()["sessions"]["later"], {"from": at(0)})

    def test_a_folder_of_a_file_remote_is_no_private_name(self):  # 10.5: a local path gives the repo name only
        self.git(self.main, "remote", "set-url", "origin", f"file://{self.root}/some-folder/the-repo.git")
        names = self.run_of()["private_names"]
        self.assertIn("the-repo", names)
        self.assertNotIn("some-folder", names)

    def test_a_run_file_that_lacks_a_key_is_refused(self):
        self.run_of()
        for key in ("range", "repo", "worktrees", "worktree_parents", "sessions", "events", "groups", "texts_in_scope",
                    "private_names", "invalid_rows", "unavailable", "lost", "lost_at_boot", "waiting_minutes", "unknown_results",
                    "not_checked", "rounds_without_transcript", "batches"):
            with self.subTest(key=key):
                data = {name: value for name, value in self.run_data.items() if name != key}
                self.write(os.path.join(self.out, "run.json"), json.dumps(data))
                self.refuses("a key is missing")

    def test_only_an_unknown_issue_is_listed_as_unknown(self):  # 9.2
        self.state(proposals=[self.earlier(issue=ISSUE), self.earlier("r0-p2")])
        self.run_of()
        self.propose(self.stop(earlier=["r0-p1", "r0-p2"], issue_states={"r0-p1": "open", "r0-p2": "unknown"}))
        self.assertEqual(self.section("Issues with an unknown state").strip(), "- none")

    def test_a_problem_or_a_part_of_it_of_a_wrong_type_is_refused(self):
        self.run_of()
        for problem in ("", ["target"]):
            with self.subTest(problem=problem):
                self.refuses("problem 2 is no object with the keys", content=json.dumps([self.stop(), problem]))
        self.refuses("earlier is no list of ids", self.stop(earlier=[{}]))
        for issue in (["link", "state"], {"link": 1, "state": "open"}, {"link": " ", "state": "open"}):
            with self.subTest(issue=issue):
                self.refuses("issue is not", self.stop(issue=issue))

    def test_a_text_of_a_wrong_type_is_refused(self):  # 5.8
        self.run_of()
        for text in ({"title": " ", "body": "b"}, ["title", "body"]):
            with self.subTest(text=text):
                self.refuses("the text of a new issue", self.stop(target="src/app.py", text=text))
        edit = {"file": self.note, "old": "", "new": "x"}
        for text in (5, [["file", "old", "new"]], [{**edit, "file": 5}], [{**edit, "file": " "}], [{**edit, "new": None}]):
            with self.subTest(text=text):
                self.refuses("the text of a memory change", self.stop(target=self.note, text=text))

    def test_a_refusal_names_the_number_of_its_problem(self):
        self.run_of()
        self.refuses("problem 2 names an unknown group id", self.stop(), self.problem(title="two", groups=["g99"]))
        self.refuses("problem 2: the text of a new issue", self.statement("some words", title="b"),
                     self.stop(target="src/app.py", text="plain"))

    def test_only_an_accepted_proposal_is_to_apply(self):  # 10.6
        self.state(proposals=[self.earlier(answer="change", result=None)])
        self.run_of()
        self.propose(self.stop(earlier=["r0-p1"]))
        self.assertIn("None.", self.section("Problems with a proposal to apply"))

    def test_a_quote_at_the_start_of_a_text_is_a_statement(self):
        self.run_of()
        proposal = self.one(self.statement("# Guide The build"))
        self.assertIn(f"({self.guide}, line 1)", self.report)
        self.assertEqual(len(proposal["statements"]), 1)

    def test_a_quote_that_copies_a_hidden_text_as_it_is_is_a_statement(self):  # a text of the repo is read as it is
        token = "ghp_" + "a1B2" * 9
        path = self.track("keys.md", f"{token} end of the line\n")
        self.run_of()
        proposal = self.one(self.stop(texts=[path], quotes=[f"{token} end of the line"]))
        self.assertEqual(len(proposal["statements"]), 1)

    def test_a_quote_that_starts_like_a_key_line_stays_as_the_text_holds_it(self):  # 8.1, F31
        sentences = ("token: read it from the vault", "token: put it in the env file")
        path = self.track("keys.md", "".join(f"The {sentence} of the repo.\n" for sentence in sentences))
        self.run_of()
        proposal = self.one(self.problem(kind="correction", texts=[path], quotes=list(sentences)))
        self.assertEqual([item["quote"] for item in proposal["statements"]], list(sentences))
        for number, sentence in enumerate(sentences, 1):
            self.assertIn(f"{sentence} ({path}, line {number})", self.report)

    def test_a_quote_of_a_row_that_starts_like_a_key_line_stays_as_the_reader_saw_it(self):  # 9.2: the quote is the evidence
        quote = "token: read it from the vault"
        self.rows(*self.stops(2, 'orca orchestration worker-stop --reason "The token: read it from the vault of the repo."'))
        self.run_of()
        proposal = self.one(self.problem(groups=[self.group("worker-stopped")], quotes=[quote]))
        self.assertEqual([case["quotes"] for case in proposal["cases"]], [[quote], [quote]])
        self.assertIn(f"Quote: {quote}", self.report)

    def test_a_run_folder_with_a_batch_that_cannot_be_read_is_refused(self):
        self.rows(*self.stops(2))
        self.run_of()
        os.remove(os.path.join(self.out, self.run_data["batches"][0]))
        self.refuses("a file of the --out folder cannot be read", self.stop())

    def test_a_quote_that_differs_by_white_space_takes_the_words_of_the_text(self):  # 7.9, 8.1, F31
        path = self.track("keys.md", "The token: see docs/\nvault.md now.\nThe token: see other/\nfile.md now.\n")
        self.run_of()
        proposal = self.one(self.problem(kind="correction", texts=[path],
                                         quotes=["token: see docs/vault.md", "token: see other/file.md"]))
        self.assertEqual([item["quote"] for item in proposal["statements"]],
                         ["token: see docs/\nvault.md", "token: see other/\nfile.md"])
        for quote, number in (("token: see docs/ vault.md", 1), ("token: see other/ file.md", 3)):
            self.assertIn(f"{quote} ({path}, line {number})", self.report)

    def test_a_quote_takes_the_white_space_of_the_text_inside_a_line(self):  # 7.9
        path = self.track("spaced.md", "The token:  read   it.\n")
        self.run_of()
        proposal = self.one(self.problem(kind="correction", texts=[path], quotes=["token: read it."]))
        self.assertEqual([item["quote"] for item in proposal["statements"]], ["token:  read   it."])
        self.assertIn(f"token: read it. ({path}, line 1)", self.report)

    def test_a_quote_takes_the_characters_of_a_text_before_those_of_a_batch(self):
        self.rows(*self.stops(2, 'orca orchestration worker-stop --reason "some   shared words"'))
        path = self.track("shared.md", "some  shared  words\n")
        self.run_of()
        proposal = self.one(self.problem(groups=[self.group("worker-stopped")], texts=[path], quotes=["some shared words"]))
        self.assertEqual([item["quote"] for item in proposal["statements"]], ["some  shared  words"])

    def test_a_quote_of_a_row_takes_the_white_space_of_the_batch(self):  # 7.9, 9.2
        self.rows(*self.stops(2, 'orca orchestration worker-stop --reason "The token: read it from the vault."'))
        self.run_of()
        proposal = self.one(self.problem(groups=[self.group("worker-stopped")], quotes=["token:   read it from the vault."]))
        self.assertEqual([case["quotes"] for case in proposal["cases"]], [["token: read it from the vault."]] * 2)
        self.assertIn("Quote: token: read it from the vault.", self.report)

    def test_the_same_statement_with_other_white_space_is_not_new_in_a_later_run(self):  # 8.1
        path = self.track("keys.md", "The token: see docs/\nvault.md now.\n")
        self.state(proposals=[self.earlier(answer="reject",
                                           statements=[{"text": path, "quote": "token: see docs/\nvault.md"}])])
        self.run_of()
        self.assertEqual(self.propose(self.problem(kind="correction", texts=[path], quotes=["token: see docs/vault.md"])), {})

    def test_a_secret_that_white_space_splits_in_a_text_stays_split(self):  # 7.3
        first, second = "AKIA" + "ABCDEFGH", "IJKL" + "MNOP"
        path = self.track("keys.md", f"key {first}\n{second} end\n")
        self.run_of()
        proposal = self.one(self.stop(texts=[path], quotes=[first + second]))
        self.assertEqual([item["quote"] for item in proposal["statements"]], [f"{first}\n{second}"])
        self.assertFalse(first + second in json.dumps(proposal))
        self.assertFalse(first + second in self.report)

    def test_a_quote_of_a_hidden_text_is_masked_in_the_state(self):
        token = "ghp_" + "a1B2" * 9
        path = self.track("keys.md", f"{token} end of the line\n")
        self.run_of()
        proposal = self.one(self.stop(texts=[path], quotes=[f"{token} end of the line"]))
        self.assertNotIn(token, json.dumps(proposal))
        self.assertNotIn(token, self.report)

    def test_a_mask_alone_quotes_nothing_and_a_mask_after_a_star_does_not_stop_the_command(self):
        token = "ghp_" + "a1B2" * 9
        path = self.track("keys.md", f"*{token} end of the line\n")
        self.run_of()
        for quote in ("***", "**** end of the line"):
            with self.subTest(quote=quote):
                self.fresh_state()
                self.assertEqual(self.one(self.stop(texts=[path], quotes=[quote]))["statements"], [])

    def fresh_state(self):
        path = os.path.join(self.state_folder, "state.json")
        if os.path.exists(path):
            os.remove(path)

    def test_the_shortest_place_of_a_masked_quote_gives_the_line(self):
        first, second = "ghp_" + "a1B2" * 9, "ghp_" + "c3D4" * 9
        path = self.track("keys.md", f"token {first} and more words end\ntoken {second} end\n")
        self.run_of()
        self.one(self.statement("token *** end", texts=[path]))
        self.assertIn(f"({path}, line 2)", self.report)

    def test_a_quote_that_no_text_holds_goes_to_the_unread_text_else_to_the_first_one(self):
        other = self.track("docs/other.md", "other words\n")
        gone = self.track("docs/gone.md", "gone words\n")
        self.run_of()
        os.remove(gone)
        for texts, expected in (([self.guide, gone], gone), ([self.guide, other], self.guide)):
            with self.subTest(texts=texts):
                self.fresh_state()
                statements = self.one(self.statement("words of no text", texts=texts))["statements"]
                self.assertEqual(statements, [{"text": expected, "quote": "words of no text"}])

    def test_a_quote_that_two_texts_hold_is_one_case(self):  # 7.8: one quote per wrong statement
        other = self.track("docs/other.md", "The build uses make.\n")
        self.run_of()
        proposal = self.one(self.statement("The build uses make.", texts=[self.guide, other]))
        self.assertEqual(len(proposal["cases"]), 1)

    def test_an_earlier_proposal_with_no_statements_or_dead_targets_holds_none(self):
        old = self.earlier(answer="reject")
        del old["statements"], old["dead_targets"]
        self.state(proposals=[old])
        self.track("notes.md", "[a](gone-a.md)\n")
        self.run_of()
        self.propose(self.problem(groups=[self.group("dead-link")], texts=[self.guide], quotes=["The build uses make."],
                                  earlier=["r0-p1"]))
        stored = self.stored()["proposals"][0]
        self.assertEqual((len(stored["cases"]), len(stored["statements"]), len(stored["dead_targets"])), (2, 1, 1))

    def test_an_event_is_new_beside_the_statements_of_an_earlier_proposal(self):
        self.state(proposals=[self.earlier(statements=[{"text": self.guide, "quote": "The build uses make."}])])
        self.run_of()
        self.propose(self.stop(earlier=["r0-p1"]))
        self.assertIn("new cases: 2", self.report)

    def test_a_new_file_needs_a_top_folder_that_holds_tracked_files_and_is_new(self):
        self.track("gone/a.md")
        self.write(os.path.join(self.main, "src", "untracked.py"), "x")
        os.rename(os.path.join(self.main, "gone"), os.path.join(self.root, "moved"))
        for target, action in (("src/new.py", "new-issue"), ("src/untracked.py", "list"), ("gone", "list")):
            with self.subTest(target=target):
                self.fresh_state()
                self.run_of()
                problem = self.code(target) if action == "new-issue" else self.stop(target=target)
                self.assertEqual(self.one(problem)["action"], action)

    def test_a_path_in_a_nested_or_removed_worktree_stands_for_the_main_checkout(self):  # 10.3
        nested = os.path.join(self.linked, "nested")
        self.git(self.main, "worktree", "add", "-q", "-b", "feat/nested", nested)
        sub, inside = os.path.join(self.trees, "sub"), os.path.join(self.main, "wt")
        parents = [self.trees, sub, inside, os.path.join(self.root, "no", "such")]
        for target in (os.path.join(nested, "src", "app.py"), os.path.join(sub, "old", "src", "app.py"),
                       os.path.join(inside, "old", "src", "app.py"), "src/app.py"):
            with self.subTest(target=target):
                self.fresh_state()
                self.with_run(worktree_parents=parents)
                self.assertEqual(self.one(self.code(target))["action"], "new-issue")

    def test_a_repo_inside_the_config_folder_is_a_product_repo(self):  # the deepest folder that holds the target
        repo = os.path.join(self.config, "work", "app")
        self.init_repo(repo, ORIGIN_URL)
        self.track("src/app.py", repo=repo)
        self.session("s2", [typed(0, "go", origin="peer", cwd=repo)] + self.stops(2))
        self.run_of(repo=repo)
        made = self.propose(self.code(os.path.join(repo, "src", "app.py")), repo=repo)
        self.assertEqual([item["action"] for item in made.values()], ["new-issue"])

    def test_a_tracked_file_in_a_run_on_the_config_repo_is_a_config_target(self):
        self.init_repo(self.config, CONFIG_ORIGIN)
        self.track("hooks/gate.py", repo=self.config)
        self.track("docs/a.md", "The docs use sphinx.\n", repo=self.config)
        self.session("s9", [typed(0, "go", origin="peer", cwd=self.config)])
        self.run_of(repo=self.config)
        note = os.path.join(self.config, "projects", re.sub("[^A-Za-z0-9]", "-", self.config), "memory", "n.md")
        docs = [os.path.join(self.config, "docs", "a.md")]
        problems = (self.statement("The docs use sphinx.", texts=docs, target="hooks/gate.py", tracker=False, text=self.issue_text()),
                    self.statement("use sphinx docs", texts=docs, title="b", target=note,
                                   text=[{"file": note, "old": "", "new": "by fakeuser"}]))
        made = self.propose(*problems, repo=self.config)
        self.assertEqual(sorted(item["action"] for item in made.values()), ["edit-memory", "new-issue"])

    def test_a_product_issue_with_no_config_repo_and_no_github_remote_is_not_checked(self):
        self.git(self.main, "remote", "set-url", "origin", os.path.join(self.root, "bare"))
        self.run_of()
        self.assertEqual(self.one(self.stop(target="src/app.py", text=self.issue_text("by fakeuser")))["action"], "new-issue")

    def closed_link(self, link, body, target="src/app.py"):
        return self.stop(target=target, text=self.issue_text(body), issue={"link": link, "state": "closed"})

    def test_a_closed_issue_that_is_not_on_github_is_linked_by_its_link(self):
        link = "https://tracker.example/T-1"
        self.run_of()
        self.refuses("does not link", self.closed_link(link, "no link"))
        self.assertEqual(self.one(self.closed_link(link, f"after {link}"))["action"], "new-issue")

    def test_only_a_comment_fragment_is_cut_from_a_closed_link(self):  # 8.2
        self.run_of()
        for link, body in (("#5", "no link"), ("o/r#5", "see o/r"), ("https://t.example/#/issues/5", "https://t.example/help")):
            with self.subTest(link=link):
                self.refuses("does not link", self.closed_link(link, body))
        for fragment in ("#issuecomment-1", "#note_2", "#comment-ab12"):
            with self.subTest(fragment=fragment):
                self.fresh()
                self.run_of()
                link = "https://tracker.example/T-1"
                self.assertEqual(self.one(self.closed_link(link + fragment, f"after {link}"))["action"], "new-issue")

    def test_a_repo_with_no_github_remote_links_a_closed_issue_by_its_link(self):
        self.git(self.main, "remote", "set-url", "origin", os.path.join(self.root, "bare"))
        self.run_of()
        self.refuses("does not link", self.closed_link(ISSUE, "#9"))
        self.assertEqual(self.one(self.closed_link(ISSUE, ISSUE))["action"], "new-issue")

    def test_only_a_config_issue_may_leave_out_a_closed_issue_with_a_private_name(self):  # 10.5
        self.run_of()
        self.refuses("does not link", self.closed_link("https://github.com/fakeuser/lib/issues/9", "no link"))
        self.fresh()
        self.init_repo(self.config, CONFIG_ORIGIN)
        self.track("hooks/gate.py", repo=self.config)
        gate = os.path.join(self.config, "hooks", "gate.py")
        self.run_of()
        proposal = self.one(self.closed_link("https://tracker.example/fakeuser-1", "no link", target=gate))
        self.assertEqual(proposal["action"], "new-issue")

    def test_a_closed_issue_of_the_config_repo_is_linked_also_when_its_link_holds_a_private_name(self):
        self.init_repo(self.config, CONFIG_ORIGIN)
        self.track("hooks/gate.py", repo=self.config)
        self.session("cfg-tools", [typed(0, "go", origin="peer", cwd=self.main)])
        self.run_of()
        gate = os.path.join(self.config, "hooks", "gate.py")
        self.assertEqual(self.one(self.closed_link(CONFIG_ISSUE, "See #5.", target=gate))["action"], "new-issue")

    def test_a_private_name_passes_only_inside_an_allowed_name(self):  # 10.5: at its start, at its end, not beside it
        self.init_repo(self.config, CONFIG_ORIGIN)
        self.track("hooks/gate.py", repo=self.config)
        for name in ("mai", "ain"):
            self.session(name, [typed(0, "go", origin="peer", cwd=self.main)])
        self.run_of()
        gate = os.path.join(self.config, "hooks", "gate.py")
        for body in ("ain before main", "main before mai"):
            with self.subTest(body=body):
                self.refuses("holds a private name", self.code(gate) | {"text": self.issue_text(body)})
        self.assertEqual(self.one(self.code(gate) | {"text": self.issue_text("on main")})["action"], "new-issue")


if __name__ == "__main__":
    unittest.main()
