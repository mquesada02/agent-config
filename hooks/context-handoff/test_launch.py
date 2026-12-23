import fcntl
import importlib.util
import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from unittest import mock

import runtime_dir

HERE = os.path.dirname(os.path.abspath(__file__))
LAUNCH = os.path.join(HERE, "launch.py")
SESSION = "11111111-2222-3333-4444-555555555555"
OLD_HANDLE = "term_old"
NEW_HANDLE = "term_new"
TASK = "task_abc123"
DISPATCH = "ctx_abc123"
COORDINATOR = "term_coord"

# A stand-in for the Orca CLI. It logs each call (with a snapshot of the launch and manual files at that moment) and
# answers from a scenario file: {"<command words>": {"out": <json or raw text>, "sleep": s, "exit": n, "grandchild": bool, "dir_over": path,
# "done_file": path (created after the sleep, so a test can tell that the call ran to its end), "sequence": [entries] (the n-th call
# of the key gets the n-th entry; the last repeats)}}.
STUB = r'''#!/usr/bin/env python3
import json, os, subprocess, sys, time
argv = sys.argv[1:]
folder = os.environ["STUB_FOLDER"]
snapshot = {}
for name in os.listdir(folder):
    if name.endswith((".launch", ".manual")):
        path = os.path.join(folder, name)
        snapshot[name] = open(path).read() if os.path.isfile(path) else None
with open(os.environ["STUB_LOG"], "a") as handle:
    handle.write(json.dumps({"prog": os.path.basename(sys.argv[0]), "argv": argv, "files": snapshot}) + "\n")
scenario = json.load(open(os.environ["STUB_SCENARIO"]))
key = " ".join(argv[:2]) if argv[0] in ("terminal", "worktree", "orchestration") else argv[0]
entry = scenario.get(key, {"out": {"ok": False, "error": {"code": "unexpected", "message": "unexpected call " + key}}, "exit": 1})
if "sequence" in entry:  # one entry per call of this key; the last entry repeats
    counter = os.environ["STUB_LOG"] + "." + key.replace(" ", "_") + ".count"
    index = int(open(counter).read()) if os.path.exists(counter) else 0
    open(counter, "w").write(str(index + 1))
    entry = entry["sequence"][min(index, len(entry["sequence"]) - 1)]
if entry.get("dir_over"):
    if os.path.exists(entry["dir_over"]):
        os.remove(entry["dir_over"])
    os.mkdir(entry["dir_over"])
if entry.get("grandchild"):
    subprocess.Popen(["sleep", "120"])
time.sleep(entry.get("sleep", 0))
if entry.get("done_file"):
    open(entry["done_file"], "w").close()
out = entry.get("out", {})
if "bytes" in entry:
    sys.stdout.buffer.write(bytes.fromhex(entry["bytes"]))
else:
    sys.stdout.write(out if isinstance(out, str) else json.dumps(out))
sys.stdout.flush()
sys.exit(entry.get("exit", 0))
'''


def reply(result):
    return {"out": {"ok": True, "result": result}}


def failure(message="boom", code="failed"):
    return {"out": {"ok": False, "error": {"code": code, "message": message}}, "exit": 1}


class LaunchTestCase(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.tmp = os.path.join(self.root, "tmp")
        self.bin = os.path.join(self.root, "bin")
        self.worktree = os.path.join(self.root, "work tree")
        self.cwd = os.path.join(self.worktree, "src dir")
        for path in (self.tmp, self.bin, self.cwd):
            os.makedirs(path)
        self.folder = os.path.join(self.tmp, "claude-context-handoff")
        os.mkdir(self.folder, 0o700)
        self.handoff = os.path.join(self.folder, SESSION + ".handoff.md")
        with open(self.handoff, "w", encoding="utf-8") as handle:
            handle.write("State section\n")
        for name in ("orca", "orca-ide"):
            path = os.path.join(self.bin, name)
            with open(path, "w") as handle:
                handle.write(STUB)
            os.chmod(path, 0o755)
        self.log_path = os.path.join(self.root, "calls.log")
        self.scenario = self.default_scenario()

    def default_scenario(self):
        row = {"path": self.worktree, "isArchived": False, "isBare": False, "hostId": "local", "isMainWorktree": False}
        return {
            "status": reply({"app": {"running": True}, "runtime": {"reachable": True}}),
            "worktree list": reply({"worktrees": [row], "truncated": False}),
            "terminal show": reply({"terminal": {"handle": OLD_HANDLE, "title": "◐ Fix the thing"}}),
            "terminal create": reply({"terminal": {"handle": NEW_HANDLE}}),
            "terminal wait": reply({"wait": {"satisfied": True}}),
            "terminal send": reply({"send": {"prompt": {"stages": ["input_accepted", "turn_started"]}}}),
            "terminal close": reply({"close": {"handle": NEW_HANDLE}}),
            "orchestration worker-show": reply({"dispatch": {"id": DISPATCH, "taskId": TASK, "assigneeHandle": OLD_HANDLE, "status": "dispatched"}}),
            "orchestration send": reply({"message": {"id": "msg_1"}}),
        }

    def arguments(self, **override):
        values = {
            "session_id": SESSION,
            "runtime_dir": self.folder,
            "handoff": self.handoff,
            "model": "claude-sonnet-5-5[1m]",
            "permission_mode": "auto",
            "effort": "medium",
            "chrome": "",
            "cwd": self.cwd,
            "role": "plain",
        }
        values.update(override)
        return list(values.values())

    def env(self, handle=OLD_HANDLE, **extra):
        env = {"PATH": self.bin + ":/usr/bin:/bin", "TMPDIR": self.tmp, "STUB_FOLDER": self.folder, "STUB_LOG": self.log_path}
        if handle:
            env["ORCA_TERMINAL_HANDLE"] = handle
        env.update(extra)
        return {key: value for key, value in env.items() if value is not None}

    def clear_launch_file(self):
        """Remove the session's launch file of a former run in this test's folder (any kind of entry; absence is fine)."""
        path = self.launch_path()
        try:
            if stat.S_ISDIR(os.lstat(path).st_mode):
                os.rmdir(path)
            else:
                os.unlink(path)
        except FileNotFoundError:
            pass

    def run_launcher(self, command, args=None, handle=OLD_HANDLE, timeout=60, **extra_env):
        """Run the launcher through `command` (the interpreter, and a driver if any) and return its (status word, text)."""
        scenario_path = os.path.join(self.root, "scenario.json")
        with open(scenario_path, "w") as handle_file:
            json.dump(self.scenario, handle_file)
        env = self.env(handle=handle, STUB_SCENARIO=scenario_path, **extra_env)
        result = subprocess.run(command + (args if args is not None else self.arguments()), env=env, capture_output=True, timeout=timeout)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, b"")
        text = result.stdout.decode("utf-8")
        self.assertTrue(text.endswith("\n") and text.count("\n") == 1, repr(text))
        status, _, rest = text[:-1].partition(" ")
        return status, rest

    def launch(self, args=None, handle=OLD_HANDLE, timeout=60, keep_launch_file=False, **extra_env):
        if not keep_launch_file:
            self.clear_launch_file()
        return self.run_launcher([sys.executable, "-I", LAUNCH], args, handle, timeout, **extra_env)

    def calls(self):
        if not os.path.exists(self.log_path):
            return []
        with open(self.log_path) as handle:
            return [json.loads(line) for line in handle]

    def names(self):
        return [" ".join(call["argv"][:2]) if call["argv"][0] in ("terminal", "worktree", "orchestration") else call["argv"][0] for call in self.calls()]

    def call(self, name):
        return self.calls()[self.names().index(name)]

    def read(self, name):
        path = os.path.join(self.folder, SESSION + "." + name)
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def assert_nothing_called_or_written(self):
        self.assertEqual(self.calls(), [])
        self.assertIsNone(self.read("launch"))
        self.assertIsNone(self.read("manual"))

    def launch_with_failing_temp_files(self, allowed, args=None):
        self.clear_launch_file()
        return self.run_launcher([sys.executable, "-I", "-c", TEMP_FILE_DRIVER, LAUNCH, str(allowed)], args)

    def launch_path(self):
        return os.path.join(self.folder, SESSION + ".launch")

    def refusal(self):
        return (
            f"successor failed: a launch already ran for this session; read {shlex.quote(self.launch_path())};"
            " if no successor started, remove that file and run the launcher again"
        )

    def launch_with_driver(self, mode, args=None, keep_launch_file=False):
        """Run the launcher after the driver patched the runtime-folder module. The claim and the other checks stay in the script."""
        if not keep_launch_file:
            self.clear_launch_file()
        return self.run_launcher([sys.executable, "-I", "-c", CLAIM_DRIVER, HERE, LAUNCH, mode], args)

    @property
    def quoted_handoff(self):
        return shlex.quote(self.handoff)

    def assert_closed(self):
        self.assertEqual(self.names()[-1], "terminal close")
        self.assertEqual(self.option(self.calls()[-1], "--terminal"), NEW_HANDLE)

    def use_odd_handoff_folder(self):
        """Move the runtime folder under a parent with a space and a single quote. Returns the TMPDIR value for that parent."""
        parent = os.path.join(self.tmp, "o'wn dir")
        self.folder = os.path.join(parent, "claude-context-handoff")
        os.makedirs(self.folder, mode=0o700)
        self.handoff = os.path.join(self.folder, SESSION + ".handoff.md")
        with open(self.handoff, "w") as handle:
            handle.write("x")
        return parent

    def prompt_path(self, text):
        """The handoff path as a shell reads it from the second word of a prompt."""
        return shlex.split(text)[1]

    def option(self, call, flag):
        return call["argv"][call["argv"].index(flag) + 1]

    def assert_start_command(self, command, flags=" --model 'claude-sonnet-5-5[1m]' --permission-mode auto --effort medium"):
        """The start command is the plain one plus `--session-id <uuid> --name <title>`; the name is the `--title=` of the create call. Returns the session ID."""
        title = [part for part in self.call("terminal create")["argv"] if part.startswith("--title=")][0][len("--title="):]
        base = "env CONTEXT_HANDOFF_SUCCESSOR=" + shlex.quote(self.handoff) + " claude" + flags
        tail = " --name " + shlex.quote(title)
        self.assertTrue(command.startswith(base + " --session-id ") and command.endswith(tail), command)
        session_id = command[len(base + " --session-id "):-len(tail)]
        self.assertEqual(str(uuid.UUID(session_id)), session_id)
        return session_id

    def lineage(self):
        path = os.path.join(self.folder, "lineage.jsonl")
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as handle:
            return [json.loads(line) for line in handle.read().splitlines()]

    def prompt_with_handle(self):
        return f"Read {self.quoted_handoff} and follow it. You are the successor of Orca terminal {OLD_HANDLE}. Close that terminal only after your takeover is done."

    def prompt_without_handle(self):
        return f"Read {self.quoted_handoff} and follow it. The session you replace did not run in an Orca terminal. When your takeover is done, tell the user to close the old session."

    def manual_command(self, cwd=None, model="claude-sonnet-5-5[1m]", prompt=None):
        parts = ["claude", "--model", model, "--permission-mode", "auto", "--effort", "medium", prompt or self.prompt_without_handle()]
        return "cd " + shlex.quote(cwd or self.cwd) + " && " + " ".join(shlex.quote(part) for part in parts)

    def manual_text(self):
        return f"the handoff file is at {self.quoted_handoff}; start the successor with {self.manual_command()}"


class LineageTest(LaunchTestCase):
    def test_a_confirmed_start_writes_one_line(self):
        before = time.time()
        self.launch()
        session_id = self.assert_start_command(self.option(self.call("terminal create"), "--command"))
        (entry,) = self.lineage()
        self.assertEqual({key: entry[key] for key in entry if key != "time"},
                         {"successor": NEW_HANDLE, "predecessor": OLD_HANDLE, "predecessor_session": SESSION, "successor_session": session_id})
        self.assertGreaterEqual(entry["time"], before)

    def test_the_line_of_the_launcher_is_read_by_the_reader_of_the_cleanup(self):
        self.launch()
        dir_fd = runtime_dir.open_runtime_dir(self.folder)
        self.addCleanup(os.close, dir_fd)
        self.assertEqual(runtime_dir.read_lineage(dir_fd), {NEW_HANDLE: OLD_HANDLE})

    def test_every_role_writes_a_line(self):
        for role in ("plain", "coordinator"):
            with self.subTest(role=role):
                self.launch(self.arguments(role=role))
                self.assertEqual(self.lineage()[-1]["successor"], NEW_HANDLE)

    def test_a_worker_writes_a_line(self):
        worker = self.arguments(role="worker") + [OLD_HANDLE, TASK, DISPATCH, COORDINATOR]
        self.launch(worker)
        self.assertEqual(self.lineage()[0]["predecessor"], OLD_HANDLE)

    def test_the_manual_fallback_writes_no_line(self):
        self.scenario["status"] = reply({"app": {"running": False}, "runtime": {"reachable": False}})
        status, _text = self.launch()
        self.assertEqual(status, "manual")
        self.assertIsNone(self.lineage())

    def test_a_failed_start_writes_no_line(self):
        self.scenario["terminal wait"] = reply({"wait": {"satisfied": False}})
        status, _text = self.launch()
        self.assertEqual(status, "failed")
        self.assertIsNone(self.lineage())

    def test_no_predecessor_handle_writes_no_line(self):
        self.launch(handle=None)
        self.assertIsNone(self.lineage())

    def test_an_unusable_lineage_entry_does_not_fail_the_handoff(self):
        os.mkdir(os.path.join(self.folder, "lineage.jsonl"))
        status, text = self.launch()
        self.assertEqual((status, text), ("ok", f"context handoff done: successor {NEW_HANDLE}"))


class PlainSuccessTest(LaunchTestCase):
    def test_start_in_an_orca_terminal(self):
        status, text = self.launch()
        self.assertEqual((status, text), ("ok", f"context handoff done: successor {NEW_HANDLE}"))
        self.assertEqual(self.names(), ["status", "worktree list", "terminal show", "terminal create", "terminal wait", "terminal send"])
        self.assertEqual({call["prog"] for call in self.calls()}, {"orca"})
        self.assertTrue(all(call["argv"][-1] == "--json" for call in self.calls()))
        self.assertEqual(self.read("launch"), f"started\nok {text}\n")
        self.assertEqual(self.read("manual"), self.manual_text())

    def test_create_call(self):
        self.launch()
        create = self.call("terminal create")
        self.assertEqual(self.option(create, "--worktree"), "path:" + self.worktree)
        self.assertIn("--title=Fix the thing ↻1", create["argv"])
        command = self.option(create, "--command")
        self.assert_start_command(command)
        self.assertNotIn("Read ", command)  # the prompt is sent after the idle wait
        self.assertNotIn("CLAUDE_CODE_DISABLE_TERMINAL_TITLE", command)  # it breaks Orca's idle detection after the first turn (thirteenth amendment on #8)

    def test_the_manual_command_carries_no_marker_and_no_title_variable(self):
        self.launch()
        manual = self.read("manual")
        self.assertNotIn("CONTEXT_HANDOFF_SUCCESSOR", manual)
        self.assertNotIn("CLAUDE_CODE_DISABLE_TERMINAL_TITLE", manual)

    def test_files_exist_before_create(self):
        self.launch()
        files = self.call("terminal create")["files"]
        self.assertEqual(files[SESSION + ".launch"], "started\n")
        self.assertEqual(files[SESSION + ".manual"], self.manual_text())

    def test_wait_then_send_the_prompt(self):
        self.launch()
        wait, send = self.call("terminal wait"), self.call("terminal send")
        self.assertEqual(self.option(wait, "--terminal"), NEW_HANDLE)
        self.assertEqual(self.option(wait, "--for"), "tui-idle")
        self.assertEqual(self.option(wait, "--timeout-ms"), "59000")
        self.assertEqual(self.option(send, "--terminal"), NEW_HANDLE)
        self.assertEqual(self.option(send, "--text"), self.prompt_with_handle())
        self.assertIn("--enter", send["argv"])
        self.assertEqual(self.option(send, "--wait-submit"), "8")

    def test_empty_model_mode_and_effort_pass_no_flag(self):
        status, _ = self.launch(self.arguments(model="", permission_mode="", effort=""))
        self.assertEqual(status, "ok")
        self.assert_start_command(self.option(self.call("terminal create"), "--command"), flags="")
        self.assertIn(shlex.quote(self.prompt_without_handle()), self.read("manual"))
        self.assertNotIn("--model", self.read("manual"))

    def assert_chrome_argument(self, chrome):
        status, _ = self.launch(self.arguments(chrome=chrome))
        self.assertEqual(status, "ok")
        flags = " --model 'claude-sonnet-5-5[1m]' --permission-mode auto --effort medium " + chrome
        self.assert_start_command(self.option(self.call("terminal create"), "--command"), flags=flags)
        self.assertIn(" --effort medium " + chrome + " ", self.read("manual"))

    def test_the_chrome_flag_is_added_to_the_successor_command(self):
        self.assert_chrome_argument("--chrome")

    def test_the_no_chrome_flag_is_added_to_the_successor_command(self):
        self.assert_chrome_argument("--no-chrome")

    def test_an_empty_chrome_argument_gives_the_current_command(self):
        status, _ = self.launch(self.arguments(chrome=""))
        self.assertEqual(status, "ok")
        command = self.option(self.call("terminal create"), "--command")
        self.assertNotIn("chrome", command)
        self.assert_start_command(command)

    def test_paths_with_spaces_and_quotes(self):
        parent = self.use_odd_handoff_folder()
        cwd = os.path.join(self.worktree, "it's here")
        os.makedirs(cwd)
        status, _ = self.launch(self.arguments(cwd=cwd), TMPDIR=parent)
        self.assertEqual(status, "ok")
        create = self.call("terminal create")
        self.assertEqual(self.option(create, "--worktree"), "path:" + self.worktree)
        self.assertEqual(shlex.split(self.option(create, "--command"))[1:3], ["CONTEXT_HANDOFF_SUCCESSOR=" + self.handoff, "claude"])
        self.assertEqual(self.read("manual"), self.manual_text().replace(shlex.quote(self.cwd), shlex.quote(cwd)))

    def assert_manual_keeps_the_path_whole(self):
        manual = self.read("manual")
        lead, _, command = manual.partition("; start the successor with ")
        self.assertEqual(lead, "the handoff file is at " + self.quoted_handoff)
        self.assertEqual(shlex.split(lead)[-1], self.handoff)
        prompt = shlex.split(command)[-1]  # the quoted prompt is one word of the manual command
        self.assertEqual(self.prompt_path(prompt), self.handoff)

    def test_the_handoff_path_is_quoted_whole_in_the_prompt_with_a_handle(self):
        parent = self.use_odd_handoff_folder()
        self.assertEqual(self.launch(TMPDIR=parent)[0], "ok")
        text = self.option(self.call("terminal send"), "--text")
        self.assertEqual(text, self.prompt_with_handle())
        self.assertEqual(self.prompt_path(text), self.handoff)
        self.assert_manual_keeps_the_path_whole()

    def test_the_handoff_path_is_quoted_whole_in_the_prompt_without_a_handle(self):
        parent = self.use_odd_handoff_folder()
        self.assertEqual(self.launch(handle=None, TMPDIR=parent)[0], "ok")
        text = self.option(self.call("terminal send"), "--text")
        self.assertEqual(text, self.prompt_without_handle())
        self.assertEqual(self.prompt_path(text), self.handoff)
        self.assert_manual_keeps_the_path_whole()

    def test_the_start_command_marker_keeps_the_raw_handoff_path(self):
        parent = self.use_odd_handoff_folder()
        self.assertEqual(self.launch(TMPDIR=parent)[0], "ok")
        command = shlex.split(self.option(self.call("terminal create"), "--command"))
        self.assertEqual(command[1], "CONTEXT_HANDOFF_SUCCESSOR=" + self.handoff)

    def test_non_ascii_text_and_slash_models(self):
        cwd = os.path.join(self.worktree, "caf\u00e9 \u21bb")
        os.makedirs(cwd)
        status, text = self.launch(self.arguments(cwd=cwd, model="us.anthropic/claude x:0".replace(" ", "-")))
        self.assertEqual(status, "ok")
        self.assertIn(shlex.quote(cwd), self.read("manual"))
        self.assertIn("--model us.anthropic/claude-x:0", self.option(self.call("terminal create"), "--command"))
        self.assertIn("--model us.anthropic/claude-x:0", self.read("manual"))
        os.remove(self.log_path)
        self.scenario["terminal create"] = failure("bad \u21bb title")
        status, text = self.launch(self.arguments(cwd=cwd))
        self.assertEqual(status, "failed")
        self.assertIn("bad \u21bb title", text)  # non-ASCII text survives the UTF-8 result line

    def test_cwd_inside_a_worktree_uses_the_worktree_path(self):
        self.launch()
        self.assertEqual(self.option(self.call("terminal create"), "--worktree"), "path:" + self.worktree)

    def test_runtime_folder_comes_from_the_argument_not_from_tmpdir(self):
        other = os.path.join(self.root, "other-tmp")
        os.mkdir(other)
        status, _ = self.launch(TMPDIR=other)
        self.assertEqual(status, "ok")
        self.assertIsNotNone(self.read("launch"))
        self.assertIsNotNone(self.read("manual"))
        self.assertEqual(os.listdir(other), [])

    def test_no_orchestration_command(self):
        self.launch()
        self.assertFalse(any("orchestration" in call["argv"] for call in self.calls()))


class CliResolutionTest(LaunchTestCase):
    def test_orca_cli_command_comes_first(self):
        alias = os.path.join(self.bin, "my cli")
        shutil.copy(os.path.join(self.bin, "orca-ide"), alias)
        status, _ = self.launch(ORCA_CLI_COMMAND=shlex.quote(alias) + " extra-word")
        self.assertEqual(status, "manual")  # "extra-word" is the first argument, so the stub answers "unexpected call" to status
        self.assertEqual({call["prog"] for call in self.calls()}, {"my cli"})
        self.assertEqual(self.calls()[0]["argv"][0], "extra-word")

    def test_orca_with_a_handle_and_orca_ide_without(self):
        self.launch()
        self.assertEqual({call["prog"] for call in self.calls()}, {"orca"})
        os.remove(self.log_path)
        self.launch(handle=None)
        self.assertEqual({call["prog"] for call in self.calls()}, {"orca-ide"})

    def test_invalid_handle_in_the_environment_counts_as_no_handle(self):
        for handle in ("-term", "term\nx"):
            with self.subTest(handle=handle):
                if os.path.exists(self.log_path):
                    os.remove(self.log_path)
                status, _ = self.launch(handle=handle)
                self.assertEqual(status, "ok")
                self.assertEqual({call["prog"] for call in self.calls()}, {"orca-ide"})
                self.assertNotIn("terminal show", self.names())
                self.assertEqual(self.option(self.call("terminal send"), "--text"), self.prompt_without_handle())

    def test_invalid_orca_cli_command_fails_without_the_manual_case(self):
        for value in ("'unbalanced", "   "):
            with self.subTest(value=value):
                status, text = self.launch(ORCA_CLI_COMMAND=value)
                self.assertEqual(status, "failed")
                self.assertEqual(text, f"successor failed: ORCA_CLI_COMMAND is invalid; {self.manual_text()}")
                self.assertEqual(self.calls(), [])

    def test_empty_orca_cli_command_falls_back(self):
        status, _ = self.launch(handle=None, ORCA_CLI_COMMAND="")
        self.assertEqual(status, "ok")
        self.assertEqual({call["prog"] for call in self.calls()}, {"orca-ide"})


class TitleTest(LaunchTestCase):
    def title_of(self, shown):
        self.scenario["terminal show"] = reply({"terminal": {"title": shown}}) if not isinstance(shown, dict) else reply({"terminal": shown})
        if os.path.exists(self.log_path):
            os.remove(self.log_path)
        self.launch()
        argument = [part for part in self.call("terminal create")["argv"] if part.startswith("--title=")][0]
        return argument[len("--title="):]

    def test_numbering(self):
        self.assertEqual(self.title_of("Fix the thing"), "Fix the thing ↻1")
        self.assertEqual(self.title_of("◐ Fix the thing"), "Fix the thing ↻1")
        self.assertEqual(self.title_of("✳ Fix ↻1"), "Fix ↻2")
        self.assertEqual(self.title_of("Fix ↻9  "), "Fix ↻10")
        self.assertEqual(self.title_of("Fix ↻1234567"), "Fix ↻1234567 ↻1")  # more than 6 digits is not a number

    def test_titles_that_keep_their_start(self):
        for title in ("[x] build", "(draft)", "- build", "# fix", "+ x"):
            with self.subTest(title=title):
                self.assertEqual(self.title_of(title), title + " ↻1")

    def name_of(self, shown):
        """Returns (the --name value of the start command, the --title= value) for a predecessor title."""
        title = self.title_of(shown)
        words = shlex.split(self.option(self.call("terminal create"), "--command"))
        return words[words.index("--name") + 1], title

    def test_the_name_of_the_session_is_the_title(self):
        for shown, expected in (("Fix the thing", "Fix the thing ↻1"), ("◐ Fix the thing", "Fix the thing ↻1"), ("✳ Fix ↻1", "Fix ↻2"), ("Fix ↻1", "Fix ↻2")):
            with self.subTest(shown=shown):
                self.assertEqual(self.name_of(shown), (expected, expected))

    def test_dash_title_is_one_argument(self):
        self.assertEqual(self.title_of("-dash"), "-dash ↻1")

    def test_fallback_to_claude(self):
        self.assertEqual(self.title_of({"title": ""}), "claude ↻1")
        self.assertEqual(self.title_of({"title": "◐ "}), "claude ↻1")
        self.assertEqual(self.title_of({"title": 5}), "claude ↻1")
        self.assertEqual(self.title_of({}), "claude ↻1")
        self.scenario["terminal show"] = failure()
        os.remove(self.log_path)
        self.assertEqual(self.launch()[0], "ok")
        self.assertIn("--title=claude ↻1", self.call("terminal create")["argv"])

    def test_title_is_one_line_and_cut(self):
        self.assertEqual(self.title_of("a b\x1bc"), "a b c ↻1")
        self.assertEqual(self.title_of("a\u2028b"), "a b ↻1")
        self.assertEqual(self.title_of("x" * 500), "x" * 200 + " ↻1")


class OutsideOrcaTerminalTest(LaunchTestCase):
    def test_successor_starts_with_the_base_claude_and_the_without_handle_prompt(self):
        status, text = self.launch(handle=None)
        self.assertEqual((status, text), ("ok", f"context handoff done: successor {NEW_HANDLE}"))
        self.assertEqual(self.names(), ["status", "worktree list", "terminal create", "terminal wait", "terminal send"])
        self.assertIn("--title=claude ↻1", self.call("terminal create")["argv"])
        self.assertEqual(self.option(self.call("terminal send"), "--text"), self.prompt_without_handle())
        self.assertFalse(any("orchestration" in call["argv"] for call in self.calls()))


class SharedRolePathTest(LaunchTestCase):
    """The plain and coordinator roles share one launcher path: every case runs for both roles."""

    ROLES = ("plain", "coordinator")

    def run_roles(self, handle=OLD_HANDLE, cwd=None):
        """Launch once per role, each with a fresh call log. Yields (role, status, text)."""
        for role in self.ROLES:
            with self.subTest(role=role):
                if os.path.exists(self.log_path):
                    os.remove(self.log_path)
                overrides = {"role": role, "cwd": cwd} if cwd else {"role": role}
                status, text = self.launch(self.arguments(**overrides), handle=handle)
                self.assertFalse(any("orchestration" in call["argv"] for call in self.calls()))
                yield role, status, text

    def test_start_in_an_orca_terminal(self):
        for _role, status, text in self.run_roles():
            self.assertEqual((status, text), ("ok", f"context handoff done: successor {NEW_HANDLE}"))
            self.assertEqual(self.names(), ["status", "worktree list", "terminal show", "terminal create", "terminal wait", "terminal send"])
            self.assert_start_command(self.option(self.call("terminal create"), "--command"))
            self.assertEqual(self.option(self.call("terminal send"), "--text"), self.prompt_with_handle())
            self.assertEqual(self.read("manual"), self.manual_text())

    def test_start_outside_an_orca_terminal(self):
        for _role, status, text in self.run_roles(handle=None):
            self.assertEqual((status, text), ("ok", f"context handoff done: successor {NEW_HANDLE}"))
            self.assertEqual(self.option(self.call("terminal send"), "--text"), self.prompt_without_handle())

    def test_manual_case_for_stopped_orca(self):
        self.scenario["status"] = reply({"app": {"running": False}, "runtime": {"reachable": True}})
        for _role, status, text in self.run_roles():
            self.assertEqual((status, text), ("manual", "no Orca: " + self.manual_text()))
            self.assertEqual(self.read("manual"), self.manual_text())
            self.assertNotIn("terminal create", self.names())

    def test_manual_case_for_a_cwd_that_orca_does_not_manage(self):
        elsewhere = os.path.join(self.root, "elsewhere")
        os.mkdir(elsewhere)
        for _role, status, _text in self.run_roles(cwd=elsewhere):
            self.assertEqual(status, "manual")
            self.assertNotIn("terminal create", self.names())


class ManualCaseTest(LaunchTestCase):
    def assert_manual(self):
        status, text = self.launch()
        self.assertEqual((status, text), ("manual", "no Orca: " + self.manual_text()))
        self.assertEqual(self.read("launch"), f"started\n{status} {text}\n")
        self.assertEqual(self.read("manual"), self.manual_text())
        self.assertNotIn("terminal create", self.names())

    def test_orca_not_running(self):
        for result in ({"app": {"running": False}, "runtime": {"reachable": True}}, {"app": {"running": True}, "runtime": {"reachable": False}}):
            with self.subTest(result=result):
                self.scenario["status"] = reply(result)
                self.assert_manual()
                os.remove(self.log_path)

    def test_status_fails(self):
        self.scenario["status"] = failure()
        self.assert_manual()

    def test_cli_missing(self):
        status, text = self.launch(handle=None, PATH="/usr/bin:/bin")
        self.assertEqual((status, text), ("manual", "no Orca: " + self.manual_text()))

    def test_list_fails_or_is_not_json(self):
        for entry in (failure(), {"out": "not json"}, {"out": "[1]"}):
            with self.subTest(entry=entry):
                self.scenario["worktree list"] = entry
                self.assert_manual()
                os.remove(self.log_path)

    def test_cwd_not_managed(self):
        elsewhere = os.path.join(self.root, "elsewhere")
        os.mkdir(elsewhere)
        sibling = self.worktree + "-sibling"  # shares the string prefix with the worktree path
        os.mkdir(sibling)
        for cwd in (elsewhere, sibling):
            with self.subTest(cwd=cwd):
                status, _ = self.launch(self.arguments(cwd=cwd))
                self.assertEqual(status, "manual")
                os.remove(self.log_path)

    def test_rows_that_do_not_count(self):
        base = {"path": self.worktree, "isArchived": False, "isBare": False, "hostId": "local"}
        for change in ({"isArchived": True}, {"isBare": True}, {"hostId": "remote"}, {"path": "relative"}):
            with self.subTest(change=change):
                self.scenario["worktree list"] = reply({"worktrees": [{**base, **change}], "truncated": False})
                self.assertEqual(self.launch()[0], "manual")
                os.remove(self.log_path)

    def test_longest_match_wins(self):
        inner = {"path": self.cwd, "hostId": "local"}
        self.scenario["worktree list"] = reply({"worktrees": [{"path": self.worktree, "hostId": "local"}, inner], "truncated": False})
        self.launch()
        self.assertEqual(self.option(self.call("terminal create"), "--worktree"), "path:" + self.cwd)

    def test_a_row_with_a_nul_byte_is_skipped(self):
        bad = {"path": self.worktree + "/\u0000x", "hostId": "local"}
        good = {"path": self.worktree, "hostId": "local"}
        for rows in ([bad, good], [good, bad]):
            with self.subTest(first=rows[0] is bad):
                self.scenario["worktree list"] = reply({"worktrees": rows, "truncated": False})
                self.assertEqual(self.launch()[0], "ok")
                self.assertEqual(self.option(self.call("terminal create"), "--worktree"), "path:" + self.worktree)
                os.remove(self.log_path)

    def test_the_longest_valid_match_still_wins_next_to_a_bad_row(self):
        bad = {"path": self.worktree + "/\u0000x", "hostId": "local"}
        rows = [{"path": self.worktree, "hostId": "local"}, bad, {"path": self.cwd, "hostId": "local"}]
        self.scenario["worktree list"] = reply({"worktrees": rows, "truncated": False})
        self.assertEqual(self.launch()[0], "ok")
        self.assertEqual(self.option(self.call("terminal create"), "--worktree"), "path:" + self.cwd)

    def test_truncated_list_accepts_only_an_exact_match(self):
        for truncated in (True, None, "yes"):
            with self.subTest(truncated=truncated):
                result = {"worktrees": [{"path": self.worktree, "hostId": "local"}]}
                if truncated is not None:
                    result["truncated"] = truncated
                self.scenario["worktree list"] = reply(result)
                self.assertEqual(self.launch()[0], "manual")  # the cwd is below the worktree, not equal to it
                os.remove(self.log_path)
        self.scenario["worktree list"] = reply({"worktrees": [{"path": self.cwd, "hostId": "local"}], "truncated": True})
        self.assertEqual(self.launch()[0], "ok")

    def test_symlinked_cwd_matches_by_real_path(self):
        link = os.path.join(self.root, "link")
        os.symlink(self.cwd, link)
        self.assertEqual(self.launch(self.arguments(cwd=link))[0], "ok")


class FailureTest(LaunchTestCase):
    def test_idle_wait_failures_close_the_terminal(self):
        for entry in (failure("never idle", "timeout"), reply({"wait": {"satisfied": False}}), {"out": "garbage"}, reply("wrong shape")):
            with self.subTest(entry=entry):
                self.scenario["terminal wait"] = entry
                status, text = self.launch()
                self.assertEqual(status, "failed")
                self.assertTrue(text.startswith("successor failed: "), text)
                self.assertTrue(text.endswith("; " + self.manual_text()), text)
                self.assert_closed()
                self.assertNotIn("terminal send", self.names())
                self.assertEqual(self.read("launch"), f"started\n{status} {text}\n")
                os.remove(self.log_path)

    def test_send_failures_close_the_terminal(self):
        only_accepted = reply({"send": {"prompt": {"stages": ["input_accepted"]}}})
        for entry in (failure("no submit"), only_accepted, reply({"send": {"prompt": {"stages": "turn_started"}}}), reply({"send": "x"})):
            with self.subTest(entry=entry):
                self.scenario["terminal send"] = entry
                status, text = self.launch()
                self.assertEqual(status, "failed")
                self.assert_closed()
                os.remove(self.log_path)

    def test_failed_close_adds_a_note(self):
        self.scenario["terminal wait"] = failure("never idle")
        self.scenario["terminal close"] = failure("cannot close")
        status, text = self.launch()
        self.assertEqual(status, "failed")
        self.assertTrue(text.endswith(f"; {self.manual_text()}; terminal {NEW_HANDLE} may still run; close it before you start the manual command"), text)
        self.assertNotIn("check Orca for a stray terminal", text)

    def test_failed_create_adds_the_stray_note_and_closes_nothing(self):
        stray = "a terminal may have been created; check Orca for a stray terminal and close it"
        for entry in (
            failure("no", "timeout"),
            failure("no", "other"),
            {"out": "garbage"},
            reply({"terminal": {}}),
            reply({"terminal": {"handle": "-bad"}}),
            reply({"terminal": {"handle": "a\nb"}}),
        ):
            with self.subTest(entry=entry):
                self.scenario["terminal create"] = entry
                status, text = self.launch()
                self.assertEqual(status, "failed")
                self.assertTrue(text.endswith(f"; {self.manual_text()}; {stray}"), text)
                self.assertNotIn("terminal close", self.names())
                os.remove(self.log_path)

    def test_error_text_is_one_line_of_at_most_300_characters(self):
        self.scenario["terminal create"] = failure("first\nsecond\x1b[31m " + "y" * 600)
        status, text = self.launch()
        error = text[len("successor failed: "):].split("; the handoff file is at")[0]
        self.assertEqual(status, "failed")
        self.assertLessEqual(len(error), 300)
        self.assertTrue(error.startswith("first second [31m yyy"), error)

    def test_an_error_text_with_a_paragraph_separator_stays_one_line(self):
        self.scenario["terminal create"] = failure("first\u2029second")
        status, text = self.launch()  # run_launcher asserts exactly one result line
        self.assertEqual(status, "failed")
        self.assertIn("successor failed: first second", text)

    def test_wrong_shaped_json_is_a_failure_not_a_crash(self):
        for out in ('{"ok": true, "result": null}', '{"ok": true, "result": [1]}', "[]", "null", '{"ok": "true"}', ""):
            with self.subTest(out=out):
                self.scenario["terminal create"] = {"out": out}
                self.assertEqual(self.launch()[0], "failed")
                os.remove(self.log_path)
        self.scenario["terminal create"] = reply({"terminal": NEW_HANDLE})
        self.assertEqual(self.launch()[0], "failed")

    def test_wrong_shaped_json_after_create_closes_the_terminal(self):
        self.scenario["terminal send"] = {"out": '{"ok": true, "result": []}'}
        self.assertEqual(self.launch()[0], "failed")
        self.assert_closed()

    def test_invalid_utf8_output_is_a_failure(self):
        self.scenario["status"] = {"bytes": "7b226f6b223a20747275652c202278223a2022ff227d"}  # {"ok": true, "x": "\xff"}: valid JSON but invalid UTF-8
        self.assertEqual(self.launch()[0], "manual")

    def test_launch_file_that_cannot_be_replaced_at_the_end_still_prints_ok(self):
        self.scenario["terminal send"]["dir_over"] = self.launch_path()
        status, text = self.launch()
        self.assertEqual((status, text), ("ok", f"context handoff done: successor {NEW_HANDLE}"))
        self.assertNotIn("terminal close", self.names())

    def test_an_existing_launch_file_is_refused_and_a_manual_file_write_failure_fails(self):
        os.mkdir(self.launch_path())  # a launch file that exists: the claim is refused
        self.assertEqual(self.launch(keep_launch_file=True), ("failed", self.refusal()))
        self.assertEqual(self.calls(), [])
        os.rmdir(self.launch_path())
        path = os.path.join(self.folder, SESSION + ".manual")
        os.mkdir(path)
        status, text = self.launch()
        self.assertEqual(status, "failed")
        self.assertTrue(text.startswith("successor failed: cannot write the manual file"), text)
        self.assertEqual(self.calls(), [])

    def test_a_missing_shared_module_gives_one_failed_line(self):
        copy = os.path.join(self.root, "copy")
        os.mkdir(copy)
        shutil.copy(LAUNCH, copy)
        result = subprocess.run([sys.executable, "-I", os.path.join(copy, "launch.py")] + self.arguments(), env=self.env(), capture_output=True, timeout=120)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, b"")
        self.assertTrue(result.stdout.startswith(b"failed successor failed: "), result.stdout)
        self.assertEqual(result.stdout.count(b"\n"), 1)


class EarlyFailureTest(LaunchTestCase):
    def test_roles_that_are_not_supported(self):
        for role in ("bogus", "r" * 400):
            with self.subTest(role=role[:12]):
                status, text = self.launch(self.arguments(role=role))
                self.assertEqual((status, text), ("failed", f"successor failed: role {role[:300]} is not supported"))
                self.assertEqual(self.read("launch"), f"started\n{status} {text}\n")
                self.assertIsNone(self.read("manual"))
                self.assertEqual(self.calls(), [])
                os.remove(self.launch_path())

    def test_invalid_arguments_write_nothing_and_call_nothing(self):
        other = os.path.join(self.tmp, "not-the-folder")
        os.mkdir(other, 0o700)
        cases = {
            "count": self.arguments()[:-1],
            "session": self.arguments(session_id="a/b"),
            "relative runtime": self.arguments(runtime_dir="claude-context-handoff"),
            "relative cwd": self.arguments(cwd="work"),
            "newline": self.arguments(model="a\nb"),
            "role newline": self.arguments(role="plain\nx"),
            "u2028": self.arguments(effort="a b"),
            "u2029": self.arguments(effort="a\u2029b"),
            "relative handoff": self.arguments(handoff=SESSION + ".handoff.md"),
            "c1": self.arguments(permission_mode="a\x85b"),
            "space in model": self.arguments(model="a b"),
            "semicolon in model": self.arguments(model="a;b"),
            "other chrome value": self.arguments(chrome="--plugin-dir"),
            "chrome with a value": self.arguments(chrome="--chrome=1"),
            "leading dash": self.arguments(model="--dangerous"),
            "folder name": self.arguments(runtime_dir=other, handoff=os.path.join(other, SESSION + ".handoff.md")),
            "not normalized": self.arguments(runtime_dir=self.folder + "/../claude-context-handoff", handoff=self.folder + "/../claude-context-handoff/" + SESSION + ".handoff.md"),
            "handoff name": self.arguments(handoff=os.path.join(self.folder, "other.handoff.md")),
        }
        for name, args in cases.items():
            with self.subTest(name=name):
                status, text = self.launch(args)
                self.assertEqual(status, "failed")
                self.assertTrue(text.startswith("successor failed: invalid arguments: "), text)
                self.assert_nothing_called_or_written()
        self.assertEqual(os.listdir(other), [])

    def test_models_with_brackets_slashes_and_at_signs_are_valid(self):
        for model in ("claude-sonnet-5-5[1m]", "us.anthropic.claude/x:0", "claude-sonnet-4@20250514"):
            with self.subTest(model=model):
                self.assertEqual(self.launch(self.arguments(model=model))[0], "ok")
                os.remove(self.log_path)

    def test_missing_empty_or_symlinked_handoff_file(self):
        os.remove(self.handoff)
        self.assertEqual(self.launch()[1], "successor failed: the handoff file is missing or empty")
        self.assertEqual(self.calls(), [])
        self.assertIsNone(self.read("manual"))
        self.assertEqual(self.read("launch"), "started\nfailed successor failed: the handoff file is missing or empty\n")
        open(self.handoff, "w").close()
        self.assertEqual(self.launch()[1], "successor failed: the handoff file is missing or empty")
        os.remove(self.handoff)
        real = os.path.join(self.root, "real.md")
        with open(real, "w") as handle:
            handle.write("x")
        os.symlink(real, self.handoff)
        self.assertEqual(self.launch()[1], "successor failed: the handoff file is missing or empty")
        self.assertEqual(self.calls(), [])

    def test_unsafe_runtime_folder(self):
        for change in (lambda: os.chmod(self.folder, 0o755), lambda: self.swap_for_symlink()):
            with self.subTest(change=change):
                with open(self.launch_path(), "w") as handle:  # a launch file that exists must stay as it is
                    handle.write("earlier run\n")
                change()
                status, text = self.launch(keep_launch_file=True)
                self.assertEqual((status, text), ("failed", "successor failed: runtime folder is not safe"))
                self.assertEqual(self.calls(), [])
                self.assertEqual([name for name in os.listdir(self.folder) if name.endswith((".launch", ".manual"))] if os.path.isdir(self.folder) else [], [SESSION + ".launch"])
                self.assertEqual(self.read("launch"), "earlier run\n")
                self.setUp()

    def swap_for_symlink(self):
        real = os.path.join(self.tmp, "real-folder")
        os.rename(self.folder, real)
        os.symlink(real, self.folder)


# Runs launch.py unchanged, after making the Nth and later temporary files fail (a full disk or no free file descriptor).
TEMP_FILE_DRIVER = """
import runpy, sys, tempfile
launch, allowed = sys.argv[1], int(sys.argv[2])
real, count = tempfile.TemporaryFile, [0]
def limited(*args, **kwargs):
    count[0] += 1
    if count[0] > allowed:
        raise OSError(28, "No space left on device")
    return real(*args, **kwargs)
tempfile.TemporaryFile = limited
sys.argv = [launch] + sys.argv[3:]
runpy.run_path(launch, run_name="__main__")
"""


# Runs launch.py unchanged, after it patched the runtime-folder module in the test process. Mode "final-write": every atomic write for the
# launch file raises a ValueError (the claim does not use the atomic write, so this is the result write). Mode "claim": the exclusive create
# raises an out-of-space error. The patches are in this driver, not in the script.
CLAIM_DRIVER = """
import os, runpy, sys
here, launch, mode = sys.argv[1:4]
sys.path.insert(0, here)
import runtime_dir
if mode == "final-write":
    real = runtime_dir.write_atomic
    def write_atomic(dir_fd, name, text):
        if name.endswith(".launch"):
            raise ValueError("boom")
        return real(dir_fd, name, text)
    runtime_dir.write_atomic = write_atomic
elif mode == "claim":
    def create_exclusive(dir_fd, name, text):
        raise OSError(28, "No space left on device")
    runtime_dir.create_exclusive = create_exclusive
elif mode == "recreate":  # the create after the delete of a rerun fails with an out-of-space error
    real = runtime_dir.create_exclusive
    calls = []
    def create_exclusive(dir_fd, name, text):
        calls.append(name)
        if len(calls) > 1:
            raise OSError(28, "No space left on device")
        return real(dir_fd, name, text)  # the first call finds the failed record and raises FileExistsError
    runtime_dir.create_exclusive = create_exclusive
elif mode == "short-lock":  # the wait for the lock is short, so a lock that another descriptor holds times out fast
    runtime_dir.LOCK_WAIT_SECONDS = 0.3
elif mode == "swap":  # between the second read and the delete, a fresh claim replaces the failed record (a rename keeps the old inode in use)
    real = runtime_dir.read_file
    reads = []
    def read_file(dir_fd, name):
        text = real(dir_fd, name)
        reads.append(name)
        if len(reads) == 2:
            fd = os.open("fresh.tmp", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=dir_fd)
            os.write(fd, b"started\\n")
            os.close(fd)
            os.rename("fresh.tmp", name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        return text
    runtime_dir.read_file = read_file
else:
    raise SystemExit("unknown mode " + mode)
sys.argv = [launch] + sys.argv[4:]
runpy.run_path(launch, run_name="__main__")
"""


# Runs a script as __main__ with a folder holding a shadow `runtime_dir` module first on the search path. The driver never imports the module itself.
SHADOW_DRIVER = """
import runpy, sys
shadow, script = sys.argv[1], sys.argv[2]
sys.path.insert(0, shadow)
sys.argv = [script] + sys.argv[3:]
runpy.run_path(script, run_name="__main__")
"""


class ModuleSearchPathTest(LaunchTestCase):
    def test_the_real_runtime_dir_module_wins_over_a_shadow_module_earlier_on_the_search_path(self):
        shadow = os.path.join(self.root, "shadow")
        os.mkdir(shadow)
        with open(os.path.join(shadow, "runtime_dir.py"), "w") as handle:
            handle.write("FOLDER_NAME = 'shadow'\n")
        scenario_path = os.path.join(self.root, "scenario.json")
        with open(scenario_path, "w") as handle:
            json.dump(self.scenario, handle)
        result = subprocess.run(
            [sys.executable, "-I", "-c", SHADOW_DRIVER, shadow, LAUNCH] + self.arguments(), env=self.env(STUB_SCENARIO=scenario_path), capture_output=True, timeout=120
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, b"")
        self.assertEqual(result.stdout.decode().partition(" ")[0], "ok", result.stdout)


class TemporaryFileFailureTest(LaunchTestCase):
    def test_failure_before_any_call_gives_failed_not_manual(self):
        status, text = self.launch_with_failing_temp_files(0)
        self.assertEqual(status, "failed")
        self.assertTrue(text.startswith("successor failed: [Errno 28] No space left on device; "), text)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.read("launch"), f"started\n{status} {text}\n")

    def test_failure_while_closing_gives_the_may_still_run_note(self):
        self.scenario["terminal wait"] = failure("never idle")
        status, text = self.launch_with_failing_temp_files(5)  # status, list, show, create and wait work; the close does not
        self.assertEqual(status, "failed")
        self.assertTrue(text.endswith(f"; terminal {NEW_HANDLE} may still run; close it before you start the manual command"), text)
        self.assertEqual(self.names()[-1], "terminal wait")


def entry_state(path):
    """Everything about an entry that a refusal must leave unchanged, read without opening a FIFO or following a link."""
    info = os.lstat(path)
    extra = None
    if stat.S_ISLNK(info.st_mode):
        extra = os.readlink(path)
    elif stat.S_ISDIR(info.st_mode):
        extra = sorted(os.listdir(path))
    elif stat.S_ISREG(info.st_mode) and os.access(path, os.R_OK):
        with open(path, "rb") as handle:
            extra = handle.read()
    return (info.st_mode, info.st_size, info.st_mtime_ns, extra)


class SecondLaunchGuardTest(LaunchTestCase):
    def make_entry(self, kind):
        path = self.launch_path()
        if kind == "directory":
            os.mkdir(path)
        elif kind == "symlink to a file":
            os.symlink(self.handoff, path)
        elif kind == "dangling symlink":
            os.symlink(os.path.join(self.root, "nowhere"), path)
        elif kind == "FIFO":
            os.mkfifo(path)
        else:
            results = {"only started": "", "readable": "ok context handoff done: successor t1\n", "manual": "manual no Orca: start it by hand\n",
                       "failed": "failed successor failed: the Orca call timed out\n", "escalation-failed": "escalation-failed successor t1 waits\n"}
            with open(path, "w") as handle:
                handle.write("started\n" + results.get(kind, "failed earlier\n"))  # "unreadable" keeps a failed record: the unreadable mode must refuse it
            if kind == "unreadable":
                os.chmod(path, 0)

    def assert_refused(self, args=None, text=None, handle=OLD_HANDLE):
        before, listing = entry_state(self.launch_path()), sorted(os.listdir(self.folder))
        self.assertEqual(self.launch(args, handle=handle, keep_launch_file=True), ("failed", text or self.refusal()))
        self.assertEqual(entry_state(self.launch_path()), before)
        self.assertEqual(sorted(os.listdir(self.folder)), listing)  # no manual file, no temporary file
        self.assertEqual(self.calls(), [])

    def test_every_kind_of_existing_launch_file_is_refused(self):
        for kind in ("readable", "manual", "escalation-failed", "only started", "unreadable", "directory", "symlink to a file", "dangling symlink", "FIFO"):
            with self.subTest(kind=kind):
                self.make_entry(kind)
                self.assert_refused()
                self.clear_launch_file()

    def test_a_launch_file_of_a_failed_launch_lets_the_same_command_run_again(self):
        self.make_entry("failed")
        self.assertEqual(self.launch(keep_launch_file=True), ("ok", f"context handoff done: successor {NEW_HANDLE}"))
        self.assertEqual(self.read("launch"), f"started\nok context handoff done: successor {NEW_HANDLE}\n")
        self.assertEqual(self.launch(keep_launch_file=True), ("failed", self.refusal()))  # the rerun succeeded: the next run is refused as before

    def test_a_create_failure_after_the_delete_names_the_write_failure_not_a_finished_launch(self):
        self.make_entry("failed")
        status, text = self.launch_with_driver("recreate", keep_launch_file=True)
        self.assertEqual((status, text), ("failed", "successor failed: cannot write the launch file again"))
        self.assertNotIn("a launch already ran", text)
        self.assertEqual(self.calls(), [])

    def test_a_busy_lock_names_the_lock_and_leaves_the_launch_file(self):
        self.make_entry("failed")
        before = entry_state(self.launch_path())
        lock_fd = os.open(self.launch_path() + ".lock", os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, lock_fd)
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        status, text = self.launch_with_driver("short-lock", keep_launch_file=True)
        self.assertEqual((status, text), ("failed", "successor failed: another launcher run holds the lock for this session; run the same command again"))
        self.assertEqual(entry_state(self.launch_path()), before)
        self.assertEqual(self.calls(), [])

    def test_a_fresh_claim_that_replaces_the_failed_record_is_not_deleted(self):
        self.make_entry("failed")
        status, text = self.launch_with_driver("swap", keep_launch_file=True)
        self.assertEqual((status, text), ("failed", self.refusal()))
        self.assertEqual(self.read("launch"), "started\n")  # the fresh claim stays
        self.assertEqual(self.calls(), [])

    def test_the_retry_status_words_are_status_words_of_the_hook(self):
        specs = {name: importlib.util.spec_from_file_location(name, os.path.join(HERE, name + ".py")) for name in ("hook", "launch")}
        modules = {name: importlib.util.module_from_spec(spec) for name, spec in specs.items()}
        for name, spec in specs.items():
            spec.loader.exec_module(modules[name])
        self.assertLessEqual(set(modules["launch"].RETRY_STATUS_WORDS), set(modules["hook"].STATUS_WORDS))

    def test_a_manual_file_that_exists_stays_as_it_is(self):
        self.make_entry("only started")
        manual = os.path.join(self.folder, SESSION + ".manual")
        with open(manual, "w") as handle:
            handle.write("earlier manual text")
        before = entry_state(manual)
        self.assert_refused()
        self.assertEqual(entry_state(manual), before)

    def test_the_guard_comes_before_the_handoff_and_role_checks(self):
        self.make_entry("only started")
        os.remove(self.handoff)
        self.assert_refused()
        open(self.handoff, "w").close()
        self.assert_refused(self.arguments(role="bogus"))
        self.assert_refused(self.arguments(role="worker") + ["term_other", TASK, DISPATCH, COORDINATOR])  # not this terminal: an early failure without the guard

    def test_an_invalid_argument_and_an_unsafe_folder_keep_their_result(self):
        self.make_entry("only started")
        self.assert_refused(self.arguments(model="a;b"), "successor failed: invalid arguments: model has a character that is not allowed")
        os.chmod(self.folder, 0o755)
        self.assert_refused(text="successor failed: runtime folder is not safe")

    def test_a_non_operating_system_error_in_the_final_write_still_prints_ok(self):
        status, text = self.launch_with_driver("final-write")
        self.assertEqual((status, text), ("ok", f"context handoff done: successor {NEW_HANDLE}"))
        self.assertIn("terminal send", self.names())
        self.assertEqual(self.read("launch"), "started\n")  # the claim stays: only the result write failed

    def test_a_claim_failure_that_is_not_an_existing_file_gives_the_write_failure(self):
        status, text = self.launch_with_driver("claim")
        self.assertEqual((status, text), ("failed", "successor failed: cannot write the launch file"))
        self.assertEqual(self.calls(), [])
        self.assertIsNone(self.read("launch"))
        self.assertIsNone(self.read("manual"))

    def test_a_second_run_is_refused_while_the_first_holds_its_claim(self):
        for name in ("status", "worktree list", "terminal show"):
            self.scenario[name]["sleep"] = 8  # the first run holds its claim for about 24 s; the limit of a call is 10 s
        scenario_path = os.path.join(self.root, "scenario.json")
        with open(scenario_path, "w") as handle:
            json.dump(self.scenario, handle)  # written once: the second run must not rewrite it
        first = subprocess.Popen([sys.executable, "-I", LAUNCH] + self.arguments(), env=self.env(STUB_SCENARIO=scenario_path), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(first.communicate)  # runs after the kill below: reaps the process and closes its pipes
        self.addCleanup(first.kill)
        deadline = time.monotonic() + 120
        while True:  # the stub logs a call before it sleeps, so the entry shows that the first run is inside its call
            try:
                if "status" in self.names():
                    break
            except ValueError:  # a line that is still being written
                pass
            self.assertLess(time.monotonic(), deadline, "the first run made no Orca call")
            time.sleep(0.05)
        self.assertEqual(self.read("launch"), "started\n")
        other_log = os.path.join(self.root, "second.log")
        second = subprocess.run([sys.executable, "-I", LAUNCH] + self.arguments(), env=self.env(STUB_SCENARIO=scenario_path, STUB_LOG=other_log), capture_output=True, timeout=120)
        self.assertEqual((second.returncode, second.stderr, second.stdout), (0, b"", ("failed " + self.refusal() + "\n").encode()))
        self.assertFalse(os.path.exists(other_log))  # the second run made no Orca call
        self.assertEqual(self.read("launch"), "started\n")
        out, err = first.communicate(timeout=120)
        self.assertEqual((first.returncode, err), (0, b""))
        self.assertEqual(out.decode(), f"ok context handoff done: successor {NEW_HANDLE}\n")
        self.assertEqual(self.read("launch"), f"started\nok context handoff done: successor {NEW_HANDLE}\n")


class FakeClock:
    """Mixin: runs the launcher in this process with a clock that the test controls. A fake Orca call logs itself like the stub and moves the
    clock forward by its "sleep" (by the granted limit, when it sleeps longer and is killed), so a deadline case takes no real wait.
    It mirrors the STUB (same log line and call key) but supports only the scenario keys "out", "sleep" and "exit"."""

    def run_with_clock(self, args=None):
        spec = importlib.util.spec_from_file_location("launch_with_fake_clock", LAUNCH)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.runtime_dir = runtime_dir
        case = self
        case.now, case.completed = 1000.0, []

        def advance(seconds):
            case.now += seconds

        class FakeProcess:
            pid = 0  # never signalled: killpg is patched below

            def __init__(self, command, stdout, **_):
                argv = command[1:]
                with open(case.log_path, "a") as log:
                    log.write(json.dumps({"prog": "orca", "argv": argv, "files": {}}) + "\n")
                self.key = " ".join(argv[:2]) if argv[0] in ("terminal", "worktree", "orchestration") else argv[0]
                self.entry, self.running = case.scenario[self.key], True
                out = self.entry["out"]
                stdout.write((out if isinstance(out, str) else json.dumps(out)).encode())

            def wait(self, timeout=None):
                if not self.running:
                    return self.entry.get("exit", 0)
                self.running = False
                if self.entry.get("sleep", 0) > timeout:
                    advance(timeout)
                    raise subprocess.TimeoutExpired(self.key, timeout)
                advance(self.entry.get("sleep", 0))
                case.completed.append(self.key)
                return self.entry.get("exit", 0)

        dir_fd = runtime_dir.open_runtime_dir(self.folder)
        self.addCleanup(os.close, dir_fd)
        with mock.patch.dict(os.environ, {"ORCA_TERMINAL_HANDLE": OLD_HANDLE}, clear=True), mock.patch.object(
            module.subprocess, "Popen", FakeProcess
        ), mock.patch.object(module.os, "killpg"):
            begin = self.now
            result = module.Launch(args or self.arguments(), begin, dir_fd, lambda: case.now, advance).run()
        self.elapsed = self.now - begin
        return result


class DeadlineTest(FakeClock, LaunchTestCase):
    """The work deadline of the launcher, on a fake clock (the limits are constants; the clock is an argument of Launch)."""

    def slow_setup(self, seconds, wait):
        """Make status, list, show and create take `seconds` each and the idle wait take `wait`."""
        for name in ("status", "worktree list", "terminal show", "terminal create"):
            self.scenario[name]["sleep"] = seconds
        self.scenario["terminal wait"]["sleep"] = wait

    def test_every_call_slow_stays_under_100_seconds(self):
        # Four calls take 38 s; the idle wait is clamped to the 47 s left before the 85 s work deadline; then the close runs.
        self.slow_setup(9.5, 120)
        status, text = self.run_with_clock()
        self.assertEqual(status, "failed")
        self.assertEqual(self.elapsed, 85)
        self.assertEqual(self.names()[-1], "terminal close")
        self.assertNotIn("terminal send", self.names())
        self.assertTrue(text.endswith(self.manual_text()), text)

    def test_a_hung_close_ends_at_the_overall_deadline(self):
        self.slow_setup(9.5, 120)
        self.scenario["terminal close"]["sleep"] = 120
        status, text = self.run_with_clock()
        self.assertEqual(status, "failed")
        self.assertEqual(self.elapsed, 95)  # 85 s of work, then the close gets its own 10 s limit, which fits in the 100 s overall time
        self.assertTrue(text.endswith(f"terminal {NEW_HANDLE} may still run; close it before you start the manual command"), text)

    def test_a_late_send_gets_the_time_left_minus_2_seconds(self):
        # Four calls take 20 s and the idle wait 58 s, so 7 s are left before the work deadline: the send waits for 7 - 2 = 5 s.
        self.slow_setup(5, 58)
        status, _ = self.run_with_clock()
        self.assertEqual(status, "ok")
        self.assertEqual(self.option(self.call("terminal send"), "--wait-submit"), "5")

    def test_under_3_seconds_left_skips_the_send_and_closes_the_terminal(self):
        # Four calls take 26 s and the idle wait 56.8 s, so the wait ends with 2.2 s left before the work deadline.
        self.slow_setup(6.5, 56.8)
        status, text = self.run_with_clock()
        self.assertIn("terminal wait", self.completed)  # the wait ran to its end
        self.assertEqual(status, "failed")
        self.assertTrue(text.startswith("successor failed: the Orca call timed out"), text)
        self.assertNotIn("terminal send", self.names())
        self.assertEqual(self.names()[-1], "terminal close")


class TimingTest(LaunchTestCase):
    def test_a_grandchild_that_holds_the_output_does_not_hang_the_launcher(self):
        self.scenario["status"]["grandchild"] = True  # the grandchild sleeps 120 s: a launcher that waits for it takes far over the bound
        begin = time.monotonic()
        self.assertEqual(self.launch()[0], "ok")
        self.assertLess(time.monotonic() - begin, 60)

    def test_a_hung_call_is_killed_at_its_limit(self):
        self.scenario["status"]["sleep"] = 300
        begin = time.monotonic()
        self.assertEqual(self.launch(timeout=120)[0], "manual")
        self.assertGreaterEqual(time.monotonic() - begin, 9)
        self.assertLess(time.monotonic() - begin, 60)

    def test_a_hung_create_gives_failed_with_the_stray_note(self):
        self.scenario["terminal create"]["sleep"] = 300
        begin = time.monotonic()
        status, text = self.launch(timeout=120)
        self.assertEqual(status, "failed")
        self.assertTrue(text.endswith("; a terminal may have been created; check Orca for a stray terminal and close it"), text)
        self.assertNotIn("terminal close", self.names())
        self.assertLess(time.monotonic() - begin, 60)

    def test_a_hung_send_closes_the_terminal(self):
        self.scenario["terminal send"]["sleep"] = 300
        begin = time.monotonic()
        status, _ = self.launch(timeout=120)
        self.assertEqual(status, "failed")
        self.assertEqual(self.names()[-1], "terminal close")
        self.assertLess(time.monotonic() - begin, 60)

    def test_a_hung_close_gives_the_may_still_run_note(self):
        self.scenario["terminal wait"] = failure("never idle")
        self.scenario["terminal close"]["sleep"] = 300
        begin = time.monotonic()
        status, text = self.launch(timeout=120)
        self.assertEqual(status, "failed")
        self.assertTrue(text.endswith(f"terminal {NEW_HANDLE} may still run; close it before you start the manual command"), text)
        self.assertLess(time.monotonic() - begin, 60)


WORKER_NAMES = ("worker_handle", "task_id", "dispatch_id", "coordinator_handle")


class NoTestSwitchTest(unittest.TestCase):
    def test_the_launcher_reads_only_the_documented_environment(self):
        with open(LAUNCH) as handle:
            source = handle.read()
        self.assertEqual(source.count("os.environ"), 3)  # ORCA_TERMINAL_HANDLE, ORCA_PANE_KEY and ORCA_CLI_COMMAND; TMPDIR is read in runtime_dir
        self.assertIn('"ORCA_TERMINAL_HANDLE"', source)
        self.assertIn('"ORCA_PANE_KEY"', source)
        self.assertIn('"ORCA_CLI_COMMAND"', source)


class WorkerTestCase(LaunchTestCase):
    def worker_arguments(self, **override):
        values = dict(zip(WORKER_NAMES, (OLD_HANDLE, TASK, DISPATCH, COORDINATOR)))
        values.update({name: value for name, value in override.items() if name in WORKER_NAMES})
        base = {name: value for name, value in override.items() if name not in WORKER_NAMES}
        return self.arguments(role="worker", **base) + list(values.values())

    def worker_launch(self, **extra_env):
        return self.launch(self.worker_arguments(), **extra_env)

    def commands(self, successor, worktree=None, cli="orca"):
        worktree = worktree or self.worktree
        return (
            f"1) {cli} orchestration worker-stop --dispatch {DISPATCH};"
            " if step 1 returns alreadySettled=true (the Task is settled, normal for a worker after its worker_done; worker-start --retry-of then fails with task_not_startable),"
            f" skip steps 2 and 3: run {cli} terminal close --terminal {OLD_HANDLE}, then start a new Task with"
            f" {cli} orchestration worker-start --spec-file <brief file> --worktree {shlex.quote('path:' + worktree)} --terminal {successor}"
            f" (write the brief file first: it points to {self.quoted_handoff} and to the worker's own brief; this form needs a passing pre-dispatch record in the coordinator session,"
            " because the plain --retry-of exemption of the dispatch gate does not cover it);"
            " 2) if step 1 returns stop_unknown (normal after the first handover of a Task: every successor Dispatch is started with worker-start --terminal, and such a Dispatch returns stop_unknown): "
            f"{cli} orchestration worker-abandon --dispatch {DISPATCH}, then {cli} terminal close --terminal {OLD_HANDLE}; "
            f"3) {cli} orchestration worker-start --task {TASK} --retry-of {DISPATCH} --worktree {shlex.quote('path:' + worktree)} --terminal {successor};"
            f" if step 3 fails with agent_unconfigured, or the successor terminal has exited: run {cli} terminal close --terminal {successor},"
            f" then start the worker again with {cli} orchestration worker-start --task {TASK} --retry-of {DISPATCH} --worktree {shlex.quote('path:' + worktree)}"
            f" --agent claude --model {shlex.quote('claude-sonnet-5-5[1m]')},"
            f" then send the new worker a message with the handoff path {self.quoted_handoff} (--task and --spec-file cannot be used together)"
        )

    def worker_prompt(self):
        return f"You are a worker successor. Wait. An Orca dispatch arrives soon. When it does, read {self.quoted_handoff} before you act on it."

    def worker_manual_text(self, worktree=None):
        return (
            f"the handoff file is at {self.quoted_handoff}; start the successor with {self.manual_command(prompt=self.worker_prompt())} in an Orca terminal of the worktree"
            f" (its handle is the value of $ORCA_TERMINAL_HANDLE there); then tell coordinator {COORDINATOR}: {self.commands('<new handle>', worktree)}"
        )

    def escalation_failed_text(self):
        return (
            f"successor {NEW_HANDLE} waits; tell the coordinator: {self.commands(NEW_HANDLE)};"
            " the coordinator may already have the escalation, so check its inbox before you run them"
        )

    def early_failed_text(self, error):
        return f"successor failed: {error}; the handoff file is at {self.quoted_handoff}"

    def assert_early_failure(self, status, text, error=None):
        self.assertEqual(status, "failed")
        self.assertTrue(text.startswith("successor failed: "), text)
        self.assertTrue(text.endswith(f"; the handoff file is at {self.quoted_handoff}"), text)
        if error:
            self.assertEqual(text, self.early_failed_text(error))
        self.assertNotIn("worker-stop", text)
        self.assertIsNone(self.read("manual"))
        self.assertNotIn("terminal create", self.names())
        self.assertNotIn("orchestration send", self.names())


class WorkerSuccessTest(WorkerTestCase):
    def test_the_worker_form_refuses_a_bad_chrome_value(self):
        status, _ = self.launch(self.worker_arguments(chrome="--plugin-dir"))
        self.assertEqual(status, "failed")
        self.assertEqual(self.names(), [])

    def test_the_worker_form_carries_the_chrome_flag(self):
        status, _ = self.launch(self.worker_arguments(chrome="--chrome"))
        self.assertEqual(status, "ok")
        flags = " --model 'claude-sonnet-5-5[1m]' --permission-mode auto --effort medium --chrome"
        self.assert_start_command(self.option(self.call("terminal create"), "--command"), flags=flags)

    def test_call_order_start_command_and_prompt(self):
        status, text = self.worker_launch()
        self.assertEqual((status, text), ("ok", f"context handoff done: successor {NEW_HANDLE}"))
        self.assertEqual(
            self.names(),
            ["status", "worktree list", "orchestration worker-show", "terminal show", "terminal create", "terminal wait", "terminal send", "orchestration send"],
        )
        self.assert_start_command(self.option(self.call("terminal create"), "--command"))
        self.assertEqual(self.option(self.call("terminal send"), "--text"), self.worker_prompt())
        self.assertEqual(self.option(self.call("orchestration worker-show"), "--dispatch"), DISPATCH)
        self.assertEqual(self.read("launch"), f"started\n{status} {text}\n")

    def test_the_worker_successor_terminal_is_kept_open(self):
        # Orca closes the terminals that a worker created without --keep-open when the worker is released, about 2 minutes after its worker_done.
        self.worker_launch()
        self.assertIn("--keep-open", self.call("terminal create")["argv"])

    def test_worker_show_asks_for_the_full_record(self):
        self.worker_launch()
        self.assertIn("--full", self.call("orchestration worker-show")["argv"])

    def test_the_worker_prompt_does_not_depend_on_the_title_lookup(self):
        self.scenario["terminal show"] = failure("no title")
        self.assertEqual(self.worker_launch()[0], "ok")
        self.assertEqual(self.option(self.call("terminal send"), "--text"), self.worker_prompt())

    def test_escalation_call(self):
        self.worker_launch()
        call = self.call("orchestration send")
        self.assertEqual(self.option(call, "--from"), OLD_HANDLE)
        self.assertEqual(self.option(call, "--type"), "escalation")
        self.assertEqual(self.option(call, "--task-id"), TASK)
        self.assertEqual(self.option(call, "--dispatch-id"), DISPATCH)
        self.assertEqual(self.option(call, "--subject"), f"Worker handover: successor {NEW_HANDLE}")
        self.assertNotIn("--to", call["argv"])
        self.assertEqual(
            self.option(call, "--body"),
            f"Worker {OLD_HANDLE} (Task {TASK}, Dispatch {DISPATCH}) reached 40% of its context. Its successor {NEW_HANDLE} waits in terminal {NEW_HANDLE}"
            f" for a dispatch; the handoff file is at {self.quoted_handoff}. For coordinator {COORDINATOR}, run: {self.commands(NEW_HANDLE)}",
        )

    def test_an_empty_coordinator_handle_starts_the_successor_and_escalates(self):
        status, text = self.launch(self.worker_arguments(coordinator_handle=""))
        self.assertEqual((status, text), ("ok", f"context handoff done: successor {NEW_HANDLE}"))
        call = self.call("orchestration send")
        self.assertNotIn("--to", call["argv"])
        self.assertEqual(
            self.option(call, "--body"),
            f"Worker {OLD_HANDLE} (Task {TASK}, Dispatch {DISPATCH}) reached 40% of its context. Its successor {NEW_HANDLE} waits in terminal {NEW_HANDLE}"
            f" for a dispatch; the handoff file is at {self.quoted_handoff}. For the coordinator, run: {self.commands(NEW_HANDLE)}",
        )
        self.assertEqual(self.read("manual"), self.worker_manual_text().replace(f"tell coordinator {COORDINATOR}:", "tell the coordinator:"))

    def test_a_wrong_coordinator_handle_is_refused(self):
        for value in ("term coord", " ", "coord;x"):
            with self.subTest(value=value):
                status, text = self.launch(self.worker_arguments(coordinator_handle=value))
                self.assertEqual((status, text), ("failed", "successor failed: invalid arguments: coordinator_handle is not valid"))
                self.assertEqual(self.names(), [])

    def test_only_the_coordinator_handle_may_be_empty(self):
        for name in WORKER_NAMES[:3]:
            with self.subTest(name=name):
                status, text = self.launch(self.worker_arguments(**{name: ""}))
                self.assertEqual((status, text), ("failed", f"successor failed: invalid arguments: {name} is not valid"))

    def test_the_handoff_path_is_quoted_whole_in_the_worker_texts(self):
        parent = self.use_odd_handoff_folder()
        self.assertEqual(self.worker_launch(TMPDIR=parent)[0], "ok")
        self.assertEqual(self.option(self.call("terminal send"), "--text"), self.worker_prompt())
        words = shlex.split(self.worker_prompt())
        self.assertEqual(words[words.index("read") + 1], self.handoff)
        self.assertEqual(self.read("manual"), self.worker_manual_text())
        body = self.option(self.call("orchestration send"), "--body")
        self.assertIn(f"the handoff file is at {self.quoted_handoff}. For coordinator", body)
        command = shlex.split(self.option(self.call("terminal create"), "--command"))
        self.assertEqual(command[1], "CONTEXT_HANDOFF_SUCCESSOR=" + self.handoff)

    def test_the_commands_use_the_orca_worktree_not_the_cwd_below_it(self):
        self.worker_launch()
        body = self.option(self.call("orchestration send"), "--body")
        self.assertIn(shlex.quote("path:" + self.worktree), body)
        self.assertNotIn(self.cwd, body)

    def test_the_manual_file_holds_the_worker_text_with_the_worktree_before_create(self):
        self.worker_launch()
        expected = self.worker_manual_text(self.worktree).replace(shlex.quote("path:" + self.cwd), shlex.quote("path:" + self.worktree))
        self.assertEqual(self.call("terminal create")["files"][SESSION + ".manual"], expected)
        self.assertEqual(self.read("manual"), expected)

    def test_orca_cli_command_names_the_cli_in_the_commands(self):
        alias = os.path.join(self.bin, "my cli")
        shutil.copy(os.path.join(self.bin, "orca-ide"), alias)
        self.worker_launch(ORCA_CLI_COMMAND=shlex.quote(alias))
        self.assertTrue(self.option(self.call("orchestration send"), "--body").endswith(self.commands(NEW_HANDLE, cli=shlex.quote(alias))))

    def test_no_other_orchestration_command(self):
        self.worker_launch()
        self.assertEqual({name for name in self.names() if name.startswith("orchestration")}, {"orchestration worker-show", "orchestration send"})


class WorkerEscalationFailureTest(WorkerTestCase):
    def assert_waiting_successor(self, status, text):
        self.assertEqual((status, text), ("escalation-failed", self.escalation_failed_text()))
        self.assertNotIn("terminal close", self.names())
        self.assertEqual(self.read("launch"), f"started\n{status} {text}\n")

    def test_a_failed_escalation(self):
        for entry in (failure("no mailbox"), {"out": "garbage"}, {"out": []}):
            with self.subTest(entry=entry):
                self.scenario["orchestration send"] = entry
                self.assert_waiting_successor(*self.worker_launch())
                os.remove(self.log_path)

    def test_a_hung_escalation_is_killed_at_its_limit(self):
        self.scenario["orchestration send"]["sleep"] = 300
        begin = time.monotonic()
        self.assert_waiting_successor(*self.worker_launch(timeout=120))
        self.assertLess(time.monotonic() - begin, 60)

    def test_an_unexpected_exception_after_the_prompt(self):
        # 7 temporary files, one per Orca call before the escalation: status, worktree list, worker-show, terminal show, create, wait and send.
        # A new call earlier in the worker flow changes this number; the assertion on the last logged call below then fails.
        status, text = self.launch_with_failing_temp_files(7, self.worker_arguments())
        self.assertEqual((status, text), ("escalation-failed", self.escalation_failed_text()))
        self.assertEqual(self.names()[-1], "terminal send")  # the 8th temporary file failed before the escalation call ran
        self.assertNotIn("terminal close", self.names())


class WorkerPreCheckTest(WorkerTestCase):
    def test_worker_show_failures_create_nothing(self):
        # A record that does not match is read again for about 10 s, so each such case takes that long; the field cases are in the retry tests.
        cases = {
            "call failed": failure("no such thing"),
            "not found": failure("Worker Dispatch ctx_abc123 was not found.", "dispatch_not_found"),
            "wrong shape": reply("x"),
            "garbage": {"out": "garbage"},
        }
        for name, entry in cases.items():
            with self.subTest(name=name):
                self.scenario["orchestration worker-show"] = entry
                status, text = self.worker_launch()
                self.assert_early_failure(status, text)
                self.assertEqual(self.names()[:2], ["status", "worktree list"])
                self.assertEqual(set(self.names()[2:]), {"orchestration worker-show"})
                self.assertEqual(self.read("launch"), f"started\n{status} {text}\n")
                os.remove(self.log_path)

    def test_the_early_failure_text_quotes_the_handoff_path(self):
        parent = self.use_odd_handoff_folder()
        self.scenario["orchestration worker-show"] = failure("no such thing")
        status, text = self.worker_launch(TMPDIR=parent)
        self.assert_early_failure(status, text, "no such thing")
        self.assertEqual(shlex.split(text.rsplit("; the handoff file is at ", 1)[1]), [self.handoff])

    def test_the_terminal_handle_must_be_this_terminal(self):
        for handle in (None, "-bad", "bad\nhandle"):  # a variable that names no terminal: no Orca call
            with self.subTest(handle=handle):
                status, text = self.launch(self.worker_arguments(), handle=handle)
                self.assert_early_failure(status, text, "worker handle is not this terminal")
                self.assertEqual(self.calls(), [])

    def test_an_invalid_orca_cli_command_has_no_manual_part(self):
        status, text = self.worker_launch(ORCA_CLI_COMMAND="'unbalanced")
        self.assert_early_failure(status, text, "ORCA_CLI_COMMAND is invalid")
        self.assertEqual(self.calls(), [])

    def test_a_worktree_path_with_a_line_break_character(self):
        for name in ("wt\nx", "wt x"):
            with self.subTest(name=name):
                self.setUp()
                worktree = os.path.join(self.root, name)  # Orca lists a symlink with the odd name; the cwd is clean, below its target
                os.symlink(self.worktree, worktree)
                self.scenario["worktree list"] = reply({"worktrees": [{"path": worktree, "isArchived": False, "isBare": False, "hostId": "local"}], "truncated": False})
                status, text = self.launch(self.worker_arguments())
                self.assert_early_failure(status, text, "worktree path has a control character")

    def test_a_missing_handoff_file(self):
        os.remove(self.handoff)
        self.assertEqual(self.worker_launch()[1], "successor failed: the handoff file is missing or empty")
        self.assertEqual(self.calls(), [])


class WorkerRetryTest(WorkerTestCase):
    # These cases run the real launcher in real time: a lasting mismatch takes about 10 s of wall time and no CPU. The retry window is also
    # proved on a fake clock in WorkerTimingTest.
    def record(self, **change):
        return reply({"dispatch": {"id": DISPATCH, "taskId": TASK, "assigneeHandle": OLD_HANDLE, **change}})

    def test_a_record_that_matches_on_a_later_try_gives_a_normal_launch(self):
        self.scenario["orchestration worker-show"] = {"sequence": [self.record(assigneeHandle="term_other"), self.record(id="ctx_other"), self.record()]}
        self.assertEqual(self.worker_launch(), ("ok", f"context handoff done: successor {NEW_HANDLE}"))
        self.assertEqual(self.names().count("orchestration worker-show"), 3)

    def test_a_lasting_mismatch_fails_and_names_each_field_with_both_values(self):
        self.scenario["orchestration worker-show"] = reply({"dispatch": {"id": "ctx_other", "taskId": "task_other"}})
        status, text = self.worker_launch()
        self.assert_early_failure(
            status, text,
            "the Dispatch does not match the worker handle and Task: id passed ctx_abc123, Orca ctx_other; taskId passed task_abc123, Orca task_other;"
            " assigneeHandle passed term_old, Orca none",
        )
        self.assertGreater(self.names().count("orchestration worker-show"), 1)

    def test_a_lasting_mismatch_names_only_the_fields_that_differ_and_cleans_the_value(self):
        self.scenario["orchestration worker-show"] = self.record(assigneeHandle="term\nother")
        status, text = self.worker_launch()
        self.assert_early_failure(
            status, text, "the Dispatch does not match the worker handle and Task: assigneeHandle passed term_old, Orca term other"
        )


class WorkerStaleHandleTest(WorkerTestCase):
    STALE = "term_stale"
    PANE_KEY = "tab_1:leaf_1"

    def stale(self, passed=None):
        """The first `terminal show` (the variable) is stale; the next ones (the passed handle, then the title lookup) get `passed`."""
        passed = passed or self.confirmed()
        self.scenario["terminal show"] = {"sequence": [failure("terminal_handle_stale", "terminal_handle_stale"), passed]}

    def confirmed(self, **change):
        return reply({"terminal": {"handle": OLD_HANDLE, "worktreePath": self.worktree, "tabId": "tab_1", "leafId": "leaf_1", "title": "◐ Fix the thing", **change}})

    def reset_stub_logs(self):
        """Remove the call log and the sequence counter of the stub, so that the next launch in the same test starts clean."""
        os.remove(self.log_path)
        os.remove(self.log_path + ".terminal_show.count")

    def assert_both_handles_named(self, text, reason):
        self.assertEqual(text, self.early_failed_text(f"worker handle is not this terminal (passed {OLD_HANDLE}, $ORCA_TERMINAL_HANDLE {self.STALE}): {reason}"))
        self.assertNotIn("terminal create", self.names())

    def test_a_stale_variable_whose_passed_handle_orca_confirms_launches(self):
        self.stale()
        self.assertEqual(self.launch(self.worker_arguments(), handle=self.STALE, ORCA_PANE_KEY=self.PANE_KEY), ("ok", f"context handoff done: successor {NEW_HANDLE}"))
        shows = [self.option(call, "--terminal") for call in self.calls() if call["argv"][:2] == ["terminal", "show"]]
        self.assertEqual(shows[:2], [self.STALE, OLD_HANDLE])
        self.assertEqual(self.lineage()[0]["predecessor"], OLD_HANDLE)  # the confirmed terminal, not the stale variable

    def test_a_handle_that_orca_does_not_confirm_fails_and_names_both_handles(self):
        cases = {
            "passed handle is stale too": (failure("terminal_handle_stale", "terminal_handle_stale"), "terminal_handle_stale"),
            "other handle returned": (reply({"terminal": {"handle": "term_other", "worktreePath": self.worktree}}), "Orca does not place the passed handle in this worktree"),
            "other worktree": (reply({"terminal": {"handle": OLD_HANDLE, "worktreePath": self.root}}), "Orca does not place the passed handle in this worktree"),
            "no worktree path": (reply({"terminal": {"handle": OLD_HANDLE}}), "Orca does not place the passed handle in this worktree"),
        }
        for name, (entry, reason) in cases.items():
            with self.subTest(name=name):
                self.stale(entry)
                status, text = self.launch(self.worker_arguments(), handle=self.STALE)
                self.assertEqual(status, "failed")
                self.assert_both_handles_named(text, reason)
                self.assertNotIn("orchestration worker-show", self.names())
                self.reset_stub_logs()

    def test_the_handle_of_another_terminal_of_the_worktree_is_refused_and_this_terminal_is_accepted(self):
        other = self.confirmed(tabId="tab_2", leafId="leaf_2")  # Orca confirms the other terminal as a terminal of this worktree
        self.stale(other)
        status, text = self.launch(self.worker_arguments(), handle=self.STALE, ORCA_PANE_KEY=self.PANE_KEY)
        self.assertEqual(status, "failed")
        self.assert_both_handles_named(text, "the passed handle pane key tab_2:leaf_2 is not $ORCA_PANE_KEY tab_1:leaf_1")
        self.reset_stub_logs()
        self.stale()
        self.assertEqual(self.launch(self.worker_arguments(), handle=self.STALE, ORCA_PANE_KEY=self.PANE_KEY), ("ok", f"context handoff done: successor {NEW_HANDLE}"))

    def test_a_missing_pane_key_fails_and_names_both_handles(self):
        self.stale()
        status, text = self.launch(self.worker_arguments(), handle=self.STALE)
        self.assertEqual(status, "failed")
        self.assert_both_handles_named(text, "$ORCA_PANE_KEY is missing, so Orca cannot prove that the passed handle is this terminal (passed handle pane key tab_1:leaf_1)")

    def test_a_passed_handle_without_tab_and_leaf_ids_fails(self):
        for name, change in {"no tab": {"tabId": None}, "no leaf": {"leafId": ""}, "number": {"leafId": 5}}.items():
            with self.subTest(name=name):
                self.stale(self.confirmed(**change))
                status, text = self.launch(self.worker_arguments(), handle=self.STALE, ORCA_PANE_KEY=self.PANE_KEY)
                self.assertEqual(status, "failed")
                self.assert_both_handles_named(text, "the passed handle pane key <missing> is not $ORCA_PANE_KEY tab_1:leaf_1")
                self.reset_stub_logs()

    def test_a_passed_handle_without_ids_is_refused_even_when_the_pane_key_is_the_word_none(self):
        self.stale(self.confirmed(tabId=None))
        status, text = self.launch(self.worker_arguments(), handle=self.STALE, ORCA_PANE_KEY="none")
        self.assertEqual(status, "failed")
        self.assert_both_handles_named(text, "the passed handle pane key <missing> is not $ORCA_PANE_KEY none")

    def test_a_pane_key_that_is_not_the_tab_colon_leaf_format_is_refused(self):
        """Pins the format that the check builds: tabId, a colon, leafId."""
        for name, key in {"slash": "tab_1/leaf_1", "no separator": "tab_1leaf_1", "swapped": "leaf_1:tab_1", "tab only": "tab_1"}.items():
            with self.subTest(name=name):
                self.stale()
                status, text = self.launch(self.worker_arguments(), handle=self.STALE, ORCA_PANE_KEY=key)
                self.assertEqual(status, "failed")
                self.assert_both_handles_named(text, f"the passed handle pane key tab_1:leaf_1 is not $ORCA_PANE_KEY {key}")
                self.reset_stub_logs()

    def test_control_characters_in_the_ids_of_the_passed_handle_are_cleaned_in_the_reason(self):
        for name, change, shown in (
            ("tab", {"tabId": "tab\n1"}, "tab 1:leaf_1"),
            ("leaf", {"leafId": "leaf\t1"}, "tab_1:leaf 1"),
        ):
            with self.subTest(name=name):
                self.stale(self.confirmed(**change))
                status, text = self.launch(self.worker_arguments(), handle=self.STALE, ORCA_PANE_KEY=self.PANE_KEY)
                self.assertEqual(status, "failed")
                self.assert_both_handles_named(text, f"the passed handle pane key {shown} is not $ORCA_PANE_KEY tab_1:leaf_1")
                self.reset_stub_logs()

    def test_ids_whose_cleaned_text_equals_the_pane_key_are_still_refused(self):
        self.stale(self.confirmed(tabId="tab\n1"))
        status, text = self.launch(self.worker_arguments(), handle=self.STALE, ORCA_PANE_KEY="tab 1:leaf_1")
        self.assertEqual(status, "failed")
        self.assert_both_handles_named(text, "the passed handle pane key tab 1:leaf_1 is not $ORCA_PANE_KEY tab 1:leaf_1")

    def test_a_pane_key_with_control_characters_is_cleaned_in_the_reason(self):
        self.stale()
        status, text = self.launch(self.worker_arguments(), handle=self.STALE, ORCA_PANE_KEY="tab\nleaf")
        self.assertEqual(status, "failed")
        self.assert_both_handles_named(text, "the passed handle pane key tab_1:leaf_1 is not $ORCA_PANE_KEY tab leaf")

    def test_a_variable_that_orca_still_knows_fails(self):
        status, text = self.launch(self.worker_arguments(), handle=self.STALE)  # the default `terminal show` answers ok for any handle
        self.assertEqual(status, "failed")
        self.assert_both_handles_named(text, "Orca still knows $ORCA_TERMINAL_HANDLE as another terminal")

    def test_a_failed_check_of_the_variable_fails(self):
        self.scenario["terminal show"] = failure("boom")
        status, text = self.launch(self.worker_arguments(), handle=self.STALE)
        self.assertEqual(status, "failed")
        self.assert_both_handles_named(text, "boom")

    def test_orca_that_does_not_run_cannot_confirm_the_handle(self):
        self.scenario["status"] = reply({"app": {"running": False}, "runtime": {"reachable": True}})
        status, text = self.launch(self.worker_arguments(), handle=self.STALE)
        self.assertEqual(status, "failed")
        self.assert_both_handles_named(text, "Orca is not running or does not manage this worktree, so it cannot confirm the passed handle")
        self.assertIsNone(self.read("manual"))


class WorkerFailureTest(WorkerTestCase):
    def assert_closed_with_the_manual(self, status, text, note=None):
        self.assertEqual(status, "failed")
        self.assertTrue(text.startswith("successor failed: "), text)
        self.assertTrue(text.endswith("; " + self.worker_manual_text() + (f"; {note}" if note else "")), text)
        self.assertEqual(self.read("manual"), self.worker_manual_text())
        self.assert_closed()
        self.assertNotIn("orchestration send", self.names())

    def test_a_failed_idle_wait_closes_the_terminal(self):
        for entry in (failure("never idle", "timeout"), reply({"wait": {"satisfied": False}})):
            with self.subTest(entry=entry):
                self.scenario["terminal wait"] = entry
                self.assert_closed_with_the_manual(*self.worker_launch())
                self.assertNotIn("terminal send", self.names())
                os.remove(self.log_path)

    def test_a_failed_prompt_send_closes_the_terminal(self):
        for entry in (failure("no submit"), reply({"send": {"prompt": {"stages": ["input_accepted"]}}})):
            with self.subTest(entry=entry):
                self.scenario["terminal send"] = entry
                self.assert_closed_with_the_manual(*self.worker_launch())
                os.remove(self.log_path)

    def test_a_failed_close_adds_the_may_still_run_note(self):
        note = f"terminal {NEW_HANDLE} may still run; close it before you start the manual command"
        for name, entry in (("terminal wait", failure("never idle")), ("terminal send", failure("no submit"))):
            with self.subTest(name=name):
                self.scenario = self.default_scenario()
                self.scenario["terminal close"] = failure("cannot close")
                self.scenario[name] = entry
                self.assert_closed_with_the_manual(*self.worker_launch(), note=note)
                os.remove(self.log_path)


class WorkerManualCaseTest(WorkerTestCase):
    def test_orca_not_running(self):
        self.scenario["status"] = reply({"app": {"running": False}, "runtime": {"reachable": True}})
        status, text = self.worker_launch()
        self.assertEqual((status, text), ("manual", "no Orca: " + self.worker_manual_text(self.cwd)))
        self.assertEqual(self.read("manual"), self.worker_manual_text(self.cwd))
        self.assertEqual(self.names(), ["status"])
        self.assertIn("--terminal <new handle>", text)  # the placeholder is inserted unquoted
        self.assertIn("$ORCA_TERMINAL_HANDLE", text)

    def test_the_settled_task_branch(self):
        self.scenario["status"] = reply({"app": {"running": False}, "runtime": {"reachable": True}})
        _, text = self.worker_launch()
        retry = f"worker-start --task {TASK} --retry-of {DISPATCH} --worktree {shlex.quote('path:' + self.cwd)} --terminal <new handle>"
        settled = f"worker-start --spec-file <brief file> --worktree {shlex.quote('path:' + self.cwd)} --terminal <new handle>"
        self.assertIn("2) if step 1 returns stop_unknown", text)
        self.assertIn(f"skip steps 2 and 3: run orca terminal close --terminal {OLD_HANDLE}, then start a new Task with orca orchestration {settled}", text)
        self.assertLess(text.index("alreadySettled=true"), text.index("2) if step 1 returns stop_unknown"))  # the settled branch comes before step 3
        self.assertIn(f"3) orca orchestration {retry};", text)  # step 3 is unchanged; only the dead-successor branch follows it
        self.assertIn("needs a passing pre-dispatch record in the coordinator session", text)
        self.assertEqual(text.count("--terminal <new handle>"), 3)  # the placeholder is inserted unquoted

    def test_the_dead_successor_branch(self):
        self.scenario["status"] = reply({"app": {"running": False}, "runtime": {"reachable": True}})
        _, text = self.worker_launch()
        fresh = f"worker-start --task {TASK} --retry-of {DISPATCH} --worktree {shlex.quote('path:' + self.cwd)} --agent claude --model"
        self.assertIn("if step 3 fails with agent_unconfigured, or the successor terminal has exited: run orca terminal close --terminal <new handle>, then start the worker again with orca orchestration " + fresh, text)
        self.assertIn("then send the new worker a message with the handoff path", text)
        self.assertLess(text.index("3) orca orchestration worker-start"), text.index("if step 3 fails with agent_unconfigured"))

    def test_a_cwd_that_orca_does_not_manage(self):
        elsewhere = os.path.join(self.root, "elsewhere")
        os.mkdir(elsewhere)
        status, text = self.launch(self.worker_arguments(cwd=elsewhere))
        self.assertEqual(status, "manual")
        self.assertNotIn("orchestration worker-show", self.names())
        self.assertNotIn("terminal create", self.names())
        self.assertIn(shlex.quote("path:" + elsewhere), text)


class WorkerArgumentsTest(WorkerTestCase):
    def test_wrong_counts(self):
        full = self.worker_arguments()
        cases = {
            "worker with 8": self.arguments(role="worker"),
            "worker with 9": full[:9],
            "worker with 10": full[:10],
            "worker with 11": full[:11],
            "worker with 13": full + ["x"],
            "plain with 12": self.arguments(role="plain") + ["a", "b", "c", "d"],
            "coordinator with 12": self.arguments(role="coordinator") + ["a", "b", "c", "d"],
            "unknown role with 12": self.arguments(role="bogus") + ["a", "b", "c", "d"],
        }
        for name, args in cases.items():
            with self.subTest(name=name):
                status, text = self.launch(args)
                self.assertEqual(status, "failed")
                self.assertTrue(text.startswith("successor failed: invalid arguments: expected "), text)
                self.assert_nothing_called_or_written()

    def test_bad_values(self):
        for name in WORKER_NAMES:
            for bad in ("-lead", "a b", "a;b", "a\nb", "a\u2028b", "a\u2029b", "a\x85b", "", "x/y"):
                if bad == "" and name == "coordinator_handle":
                    continue  # allowed: a preamble may name no coordinator handle
                with self.subTest(name=name, bad=bad):
                    status, text = self.launch(self.worker_arguments(**{name: bad}))
                    self.assertEqual(status, "failed")
                    self.assertTrue(text.startswith("successor failed: invalid arguments: "), text)
                    if bad.strip():
                        self.assertNotIn(bad, text)
                    self.assert_nothing_called_or_written()


class WorkerTimingTest(FakeClock, WorkerTestCase):
    def test_a_work_deadline_after_the_prompt_gives_escalation_failed(self):
        # Five calls take 5 s each, the idle wait 55 s and the prompt send 3 s; 2 s are left of the 85 s, so no escalation call is made.
        for name in ("status", "worktree list", "orchestration worker-show", "terminal show", "terminal create"):
            self.scenario[name]["sleep"] = 5
        self.scenario["terminal wait"]["sleep"] = 55
        self.scenario["terminal send"]["sleep"] = 3
        status, text = self.run_with_clock(self.worker_arguments())
        self.assertEqual(self.elapsed, 83)
        self.assertEqual((status, text), ("escalation-failed", self.escalation_failed_text()))
        self.assertNotIn("orchestration send", self.names())
        self.assertNotIn("terminal close", self.names())

    def test_a_lasting_mismatch_is_read_again_for_the_retry_window(self):
        # The window is 10 s and the pause 1 s: the read repeats until under 4 s are left, so 8 reads in 7 s.
        self.scenario["orchestration worker-show"] = reply({"dispatch": {"id": DISPATCH, "taskId": "other", "assigneeHandle": OLD_HANDLE}})
        status, text = self.run_with_clock(self.worker_arguments())
        self.assertEqual(status, "failed")
        self.assertIn("taskId passed " + TASK, text)
        self.assertEqual(self.elapsed, 7)
        self.assertEqual(self.names().count("orchestration worker-show"), 8)


if __name__ == "__main__":
    unittest.main()
