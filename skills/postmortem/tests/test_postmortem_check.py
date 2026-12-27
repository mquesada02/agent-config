"""Tests of the command `check` (spec #1330, 7.8, 7.9, 11.9)."""
import json
import os
import unittest

from helper_postmortem import PostmortemCase, bash, denied, typed

ROW = "alpha beta gamma delta"


class CheckCase(PostmortemCase):
    def setUp(self):
        super().setUp()
        self.text = self.write(os.path.join(self.main, "notes.md"), "The notes say: omega sigma tau.\n")
        self.other = self.write(os.path.join(self.main, "other.md"), "unused: kappa lambda mu.\n")
        self.git(self.main, "add", "notes.md", "other.md")
        self.session("s1", [typed(0, "start", cwd=self.main), bash(1, "b1", "echo " + ROW), denied(2, "b1", "rule")])
        self.data = self.collect()
        self.out = os.path.dirname(self.output["run_data"])
        self.group = next(group for group in self.data["groups"] if group["event"] == "call-denied")

    def problem(self, **keys):
        found = {"kind": "failure", "title": "t", "cause": "c", "groups": [self.group["id"]], "quotes": [ROW],
                 "target": "/anywhere/outside.md", "change": "c", "contradicts": [], **keys}
        return {key: value for key, value in found.items() if value is not None}

    def check(self, answer, batch=None):
        content = answer if isinstance(answer, str) else json.dumps(answer)
        path = self.write(os.path.join(self.root, "answer.json"), content)
        before = self.snapshot()
        found = self.script("check", "--repo", self.main, "--out", self.out, "--batch", batch or self.group["batch"], "--answer", path)
        self.assertEqual(self.snapshot(), before)
        return found

    def accepted(self, answer, batch=None):
        found = self.check(answer, batch)
        self.assertEqual(found.returncode, 0, found.stderr)
        return json.loads(found.stdout)

    def refused(self, reason, answer, batch=None):
        found = self.check(answer, batch)
        self.assertEqual((found.returncode, found.stdout), (2, ""), found.stderr)
        self.assertIn(reason, found.stderr)


class CheckTest(CheckCase):
    def refused_with(self, reason):
        found = self.check("[]")
        self.assertEqual(found.returncode, 2, found.stdout + found.stderr)
        self.assertIn(reason, found.stderr)

    def test_a_texts_json_that_cannot_be_read_is_refused(self):
        self.write(os.path.join(self.out, "texts.json"), "not json")
        self.refused_with("texts.json of the --out folder cannot be read")

    def test_a_batch_file_that_cannot_be_read_is_refused(self):
        os.remove(os.path.join(self.out, self.group["batch"]))
        self.refused_with("a file of the --out folder cannot be read")

    def test_a_valid_answer_and_an_empty_list(self):
        self.assertEqual(self.accepted([self.problem()])["problems"], 1)
        self.assertEqual(self.accepted([])["problems"], 0)

    def test_an_answer_that_is_not_json_of_this_form(self):
        self.refused("not valid JSON", "[{")
        for answer in ({}, ["text"], [self.problem(kind="other")], [self.problem(title="")], [self.problem(cause=None)],
                       [self.problem(change=3)], [self.problem(quotes=[])], [self.problem(quotes="a text of it")],
                       [self.problem(groups="g1")], [self.problem(groups=None)], [self.problem(contradicts=None)],
                       [self.problem(extra=1)], [self.problem(texts="x")], [self.problem(groups=[1])],
                       [self.problem(quotes=[None])]):
            with self.subTest(answer=answer):
                self.refused("form", answer)

    def test_each_kind_is_accepted(self):
        for kind in ("failure", "correction", "waste", "stale"):
            with self.subTest(kind=kind):
                self.accepted([self.problem(kind=kind)])

    def test_a_folder_with_no_run_data_is_refused(self):
        os.remove(os.path.join(self.out, "run.json"))
        self.refused_with("run.json of the --out folder cannot be read")

    def test_an_unknown_group_id(self):
        self.refused("unknown group", [self.problem(groups=["g999"])])

    def test_a_path_that_is_not_in_the_list_of_the_texts(self):
        self.refused("not in the list", [self.problem(groups=None, texts=["/no/such.md"])])
        self.refused("not in the list", [self.problem(contradicts=["/no/such.md"])])
        self.accepted([self.problem(groups=None, texts=[self.text], contradicts=[self.other])])

    def test_no_target(self):
        self.refused("target", [self.problem(target=None)])
        self.refused("target", [self.problem(target=" ")])

    def test_the_length_of_a_quote(self):
        content = "z" * 600
        self.write(os.path.join(self.out, self.group["batch"]), content)
        self.refused("8 to 500", [self.problem(quotes=["z" * 7])])
        self.accepted([self.problem(quotes=["z" * 8])])
        self.accepted([self.problem(quotes=["z" * 500])])
        self.refused("8 to 500", [self.problem(quotes=["z" * 501])])
        self.refused("8 to 500", [self.problem(quotes=["zzzz" + " " * 20])])

    def test_white_space_does_not_count_in_the_comparison(self):
        self.accepted([self.problem(quotes=["alpha   beta\ngam ma delta"])])

    def test_a_quote_that_is_not_in_the_batch(self):
        self.refused("quote is not", [self.problem(quotes=["no such words"])])
        self.refused("quote is not", [self.problem(quotes=[ROW, "no such words"])])

    def test_the_quote_of_a_first_reader_comes_from_its_batch_only(self):
        self.assertEqual(self.script("texts", "--repo", self.main, "--out", self.out, "--answer",
                                     self.write(os.path.join(self.root, "a.json"), json.dumps([self.problem(target=self.text)]))
                                     ).returncode, 0)
        self.refused("quote is not", [self.problem(quotes=["omega sigma tau"])])

    def test_a_quote_in_a_text_of_the_index_is_valid_for_a_text_reader(self):
        first = self.write(os.path.join(self.root, "a.json"),
                           json.dumps([self.problem(target=self.text), self.problem(target=self.other)]))
        found = self.script("texts", "--repo", self.main, "--out", self.out, "--answer", first)
        self.assertEqual(found.returncode, 0, found.stderr)
        batch = json.loads(found.stdout)["batches"][0]
        self.accepted([self.problem(groups=None, texts=[self.text], quotes=["omega sigma tau", "kappa lambda mu"])], batch)
        self.refused("quote is not", [self.problem(quotes=[ROW])], batch)

    def test_a_batch_that_the_run_does_not_have(self):
        for name in ("events-9.md", "texts-1.md", "run.json"):
            self.refused("no batch", [], name)

    def test_an_answer_file_that_is_missing_and_a_state_that_cannot_be_read(self):
        found = self.script("check", "--repo", self.main, "--out", self.out, "--batch", self.group["batch"], "--answer", "/no/file")
        self.assertEqual(found.returncode, 2)
        self.assertIn("answer", found.stderr)
        self.state("broken")
        self.refused("state file", [])


if __name__ == "__main__":
    unittest.main()
