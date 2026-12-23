# Spec #1330 sections 1.4, 3.1, 3.2 and 6.10 (ticket #1337): `audit export`, the read-only print of the ledgers, the audit records
# and the fixed facts of the workflow.
import importlib.machinery
import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
import unittest

from audit_support import AUDIT, AuditCase, declaration, finding_event, round_event

HOOKS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HANDOFF = os.path.join(HOOKS, "context-handoff")
NONE_REASON = "the repo declares that it has no tests"


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, path)
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(module)
    return module


audit_module = load("audit_for_export", AUDIT)


class ExportCase(AuditCase):
    default_session = False
    default_ledger = False

    def setUp(self):
        super().setUp()
        self.start_branch("feature", "feat: a")

    def export(self, *branches, worktree=None):
        return self.audit("export", "--worktree", worktree or self.repo, "--branch", *(branches or ("feature",)))

    def output(self, *branches, worktree=None):
        result = self.export(*branches, worktree=worktree)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def refused(self, result, reason):
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertEqual(result.stdout, b"")
        self.assertIn(reason, result.stderr)

    def record_file(self, name, content):
        os.makedirs(self.runtime, exist_ok=True)
        os.chmod(self.runtime, 0o700)
        with open(os.path.join(self.runtime, name), "w") as handle:
            handle.write(content if isinstance(content, str) else json.dumps(content))

    def stored_record(self, **override):
        record = {"sha": "a" * 40, "remote_url": self.origin, "branch": "feature", "base": "main", "time": "2026-10-15T12:00:00+00:00",
                  "items": [{"id": "S1", "kind": "S", "result": "fail", "evidence": "synthetic"}], "result": "fail"}
        record.update(override)
        return record

    def copy_hooks(self, *names):
        """A copy of hook files inside the temporary folder. Returns (the hooks folder, a runner of the copied audit)."""
        hooks = os.path.join(self.root, "hooks")
        for name in ("workflow-audit/audit", *names):
            os.makedirs(os.path.dirname(os.path.join(hooks, name)), exist_ok=True)
            shutil.copy(os.path.join(HOOKS, name), os.path.join(hooks, name))

        def run(*branches):
            return subprocess.run([sys.executable, "-I", os.path.join(hooks, "workflow-audit", "audit"), "export", "--worktree", self.repo,
                                   "--branch", *branches], env=self.env, capture_output=True, timeout=60)

        return hooks, run


class BranchTest(ExportCase):
    def test_a_branch_with_a_ledger_and_an_audit_record(self):
        events = [round_event(), finding_event("A", kind="Minor")]
        self.write_ledger("feature", events)
        self.record_file("a" * 40 + ".json", self.stored_record())
        self.assertEqual(self.output()["branches"], {"feature": {"events": events, "records": [self.stored_record()]}})

    def test_a_record_of_audit_record_itself_is_printed(self):
        self.write_ledger("feature", [round_event()])
        self.register_session("default-session", [])
        self.record()  # its items fail: the record is written all the same
        [record] = self.output()["branches"]["feature"]["records"]
        self.assertEqual((record["branch"], record["result"]), ("feature", "fail"))

    def test_a_pre_dispatch_record_is_an_audit_record(self):
        record = {"session_id": "s1", "map": 7, "remote_url": self.origin, "branch": "feature", "time": "2026-10-15T11:00:00+00:00",
                  "items": [], "result": "pass"}
        self.record_file("pre-dispatch-s1.json", record)
        self.record_file("a" * 40 + ".json", self.stored_record())
        self.assertEqual(self.output()["branches"]["feature"]["records"], [record, self.stored_record()])  # in time order

    def test_the_session_id_rule_of_a_record_name_is_the_rule_of_the_runtime_module(self):
        hooks, run = self.copy_hooks("context-handoff/runtime_dir.py", "context-handoff/launch.py")
        module = os.path.join(hooks, "context-handoff", "runtime_dir.py")
        with open(module) as handle:
            source = handle.read()
        with open(module, "w") as handle:
            handle.write(source.replace('r"[A-Za-z0-9_-]{1,128}"', 'r"[A-Za-z0-9_.-]{1,128}"'))
        record = {"remote_url": self.origin, "branch": "feature", "time": "2026-10-15T11:00:00+00:00", "items": [], "result": "pass"}
        self.record_file("pre-dispatch-a.b.json", record)
        self.record_file("pre-dispatch-a b.json", record)  # not a session id: no record
        result = run("feature")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["branches"]["feature"]["records"], [record])

    def test_a_record_of_another_branch_or_repo_is_left_out(self):
        self.record_file("a" * 40 + ".json", self.stored_record(branch="other"))
        self.record_file("b" * 40 + ".json", self.stored_record(remote_url="git@example.invalid:x/y.git"))
        self.record_file("small-dispatch-s1-7.json", {"remote_url": self.origin, "branch": "feature"})
        output = self.output()
        self.assertEqual(output["branches"]["feature"]["records"], [])
        self.assertEqual(output["unreadable_records"], [])

    def test_a_record_that_cannot_be_read_is_named_and_not_dropped(self):
        self.record_file("a" * 40 + ".json", "not json")
        self.record_file("b" * 40 + ".json", {"branch": "feature"})
        os.mkdir(os.path.join(self.runtime, "c" * 40 + ".json"))
        output = self.output()
        self.assertEqual([entry["file"] for entry in output["unreadable_records"]], [letter * 40 + ".json" for letter in "abc"])
        self.assertTrue(all(entry["reason"] for entry in output["unreadable_records"]))

    def test_a_branch_with_no_ledger_has_an_empty_list(self):
        self.write_ledger("feature", [round_event()])
        self.assertEqual(self.output("feature", "gone")["branches"]["gone"], {"events": [], "records": []})

    def test_no_audit_folder_gives_empty_lists(self):
        self.assertEqual(self.output()["branches"]["feature"], {"events": [], "records": []})
        self.assertFalse(os.path.exists(self.runtime))

    def test_an_invalid_ledger_has_its_reason_and_the_other_branches_print(self):
        self.write_ledger("bad", ["not json"])
        self.write_ledger("odd", ['{"kind": [], "time": "2026-10-15T12:00:00+00:00"}'])  # makes the reader itself raise
        self.write_ledger("feature", [round_event()])
        branches = self.output("bad", "odd", "feature")["branches"]
        self.assertEqual(branches["bad"]["events"], "invalid ledger: line 1: not JSON")
        self.assertTrue(branches["odd"]["events"].startswith("unreadable ledger"), branches["odd"])
        self.assertEqual(branches["feature"]["events"], [round_event()])

    def test_a_ledger_that_cannot_be_read_has_its_reason(self):
        self.write_ledger("feature", [round_event()])
        os.mkdir(self.ledger_file("dir"))
        branches = self.output("dir", "feature")["branches"]
        self.assertEqual(branches["dir"]["events"], "unreadable ledger")
        self.assertEqual(branches["feature"]["events"], [round_event()])

    def test_branch_may_be_given_more_than_once(self):
        result = self.audit("export", "--worktree", self.repo, "--branch", "feature", "--branch", "gone")
        self.assertEqual(sorted(json.loads(result.stdout)["branches"]), ["feature", "gone"])

    def test_it_finds_the_ledger_from_a_detached_checkout(self):
        self.write_ledger("feature", [round_event()])
        self.assertEqual(self.output(worktree=self.main)["branches"]["feature"]["events"], [round_event()])


class LocalOnlyExportTest(ExportCase):
    def test_it_finds_the_ledger_that_the_ledger_command_wrote_in_a_repo_with_no_remote(self):
        self.git("remote", "remove", "origin")
        self.register_session("default-session", [], subagents={"rev1": []})
        written = self.ledger("round", "--loop", "code-review", "--phase", "correctness", "--round", "1", "--reviewer", "rev1")
        self.assertEqual(written.returncode, 0, written.stderr)
        for worktree in (self.repo, self.main):
            [event] = self.output(worktree=worktree)["branches"]["feature"]["events"]
            self.assertEqual((event["kind"], event["reviewers"]), ("round", ["rev1"]))


class TestCommandTest(ExportCase):
    def declare(self, text):
        with open(os.path.join(self.repo, "CLAUDE.md"), "w") as handle:
            handle.write(text)
        self.git("add", "CLAUDE.md")
        self.git("commit", "-m", "docs: declare")

    def declared(self, worktree=None):
        output = self.output(worktree=worktree)
        return output["declared_test_command"], output["declared_test_command_reason"]

    def test_a_declared_command(self):
        self.declare(declaration("python3 run.py"))
        self.assertEqual(self.declared(), ("python3 run.py", None))

    def test_a_folder_inside_the_worktree_reads_the_same_declaration(self):
        self.declare(declaration("python3 run.py"))
        inside = os.path.join(self.repo, "inside")
        os.mkdir(inside)
        self.assertEqual(self.declared(worktree=inside), ("python3 run.py", None))

    def test_a_repo_that_declares_none(self):  # the base repo of every case declares `none`
        self.assertEqual(self.declared(), (None, NONE_REASON))

    def test_a_repo_that_declares_nothing(self):
        self.declare("# Project\n")
        command, reason = self.declared()
        self.assertIsNone(command)
        self.assertIn("found 0", reason)

    def test_a_declaration_that_cannot_be_read_has_its_reason(self):
        os.remove(os.path.join(self.repo, "CLAUDE.md"))
        os.symlink("/outside", os.path.join(self.repo, "CLAUDE.md"))
        self.git("add", "CLAUDE.md")
        self.git("commit", "-m", "docs: link")
        command, reason = self.declared()
        self.assertIsNone(command)
        self.assertIn("leaves the repository", reason)


class FixedFactsTest(ExportCase):
    def test_the_caps_and_the_markers_are_the_values_of_the_audit_script(self):
        output = self.output()
        self.assertEqual(output["base_caps"], audit_module.PHASE_CAPS)
        self.assertEqual(output["worker_markers"], list(audit_module.WORKER_MARKERS))

    def test_each_successor_prompt_of_the_launcher_holds_all_parts_of_one_entry(self):
        prompts = self.output()["successor_prompts"]
        self.addCleanup(sys.path.remove, HANDOFF)
        sys.path.insert(0, HANDOFF)
        launch = load("launch_for_export", os.path.join(HANDOFF, "launch.py"))
        handoff = "/tmp/synthetic folder/session.handoff.md"
        built = set()
        for role in launch.ROLES:
            for old_handle in ("", "term_old"):
                argv = ["session", "/tmp/folder", handoff, "", "", "", "", "/tmp", role]
                if role == "worker":
                    argv += ["term_worker", "task_1", "ctx_1", ""]
                run = launch.Launch(argv, 0.0, None)
                run.old_handle = old_handle
                built.update((run.prompt(), run.prompt_without_handle()))
        used = set()
        for prompt in built:
            matches = [index for index, parts in enumerate(prompts) if all(part in prompt for part in parts)]
            self.assertTrue(matches, prompt)
            used.update(matches)
        self.assertEqual(used, set(range(len(prompts))))  # no entry is stale
        for parts in prompts:  # the parts hold no placeholder and are the whole fixed text
            self.assertTrue(parts)
            self.assertNotIn("{", "".join(parts))
        for prompt in built:
            fixed = max((parts for parts in prompts if all(part in prompt for part in parts)), key=lambda parts: len("".join(parts)))
            rest = prompt.replace(shlex.quote(handoff), "", 1).replace("term_old", "", 1)
            self.assertEqual(rest, "".join(fixed))

    def test_an_owner_input_holds_no_whole_prompt(self):
        for parts in self.output()["successor_prompts"]:
            self.assertFalse(all(part in "Read the file and follow it." for part in parts))


class ReadOnlyTest(ExportCase):
    def snapshot(self):
        entries = {}
        for folder, folders, files in os.walk(self.root):
            for name in folders + files:
                path = os.path.join(folder, name)
                info = os.lstat(path)
                entries[path] = (info.st_mtime_ns, info.st_size, info.st_mode)
        return entries

    def test_it_writes_no_file(self):
        # A copy of the hooks inside the temporary folder, so that a module cache file would show too.
        _, run = self.copy_hooks("context-handoff/runtime_dir.py", "context-handoff/launch.py")
        self.write_ledger("feature", [round_event()])
        self.record_file("a" * 40 + ".json", self.stored_record())
        before = self.snapshot()
        result = run("feature", "gone")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.snapshot(), before)


class RefusalTest(ExportCase):
    def test_no_worktree(self):
        self.refused(self.audit("export", "--branch", "feature"), b"--worktree")

    def test_no_branch(self):
        self.refused(self.audit("export", "--worktree", self.repo), b"--branch")

    def test_a_branch_flag_with_no_name(self):
        self.refused(self.audit("export", "--worktree", self.repo, "--branch"), b"--branch")

    def test_an_empty_branch_name(self):
        self.refused(self.export(""), b"empty")

    def test_the_worktree_given_twice(self):
        self.refused(self.audit("export", "--worktree", self.repo, "--worktree", self.repo, "--branch", "feature"), b"given twice")

    def test_an_unknown_argument(self):
        self.refused(self.audit("export", "--worktree", self.repo, "--branch", "feature", "--since", "x"), b"--since")

    def test_a_folder_that_is_no_git_worktree(self):
        self.refused(self.export(worktree=self.tmp), b"not a git worktree")

    def test_a_remote_other_than_origin(self):
        self.git("remote", "rename", "origin", "other")
        self.refused(self.export(), b"no remote URL for origin")

    def test_an_unsafe_audit_folder(self):
        self.write_ledger("feature", [round_event()])
        os.chmod(self.runtime, 0o755)
        self.refused(self.export(), b"unsafe runtime folder")

    def test_a_failure_that_no_rule_names(self):
        _, run = self.copy_hooks("context-handoff/runtime_dir.py")  # the launcher is missing
        self.refused(run("feature"), b"cannot export")

    def test_the_help_text_documents_the_output_form(self):
        result = self.audit("export", "--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        for key in ("declared_test_command", "declared_test_command_reason", "base_caps", "worker_markers", "successor_prompts",
                    "branches", "events", "records", "unreadable_records"):
            self.assertIn(key.encode(), result.stdout)
        # A worker successor gets the markers in a later input, not in its first prompt (spec 6.10: "an input").
        self.assertIn(b"one input of a worker session", result.stdout)


if __name__ == "__main__":
    unittest.main()
