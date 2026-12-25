"""Fixtures of the postmortem tests (a helper module, not a test file): a temporary config folder, a temporary git repo with one
linked worktree, synthetic transcripts and a stub `gh` on the PATH. The tests run the script as a command and import no code of it."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
SCRIPT = os.path.join(SKILL, "scripts", "postmortem.py")
ORIGIN = "https://github.com/acme-org/widget-app.git"
REPO_PAIR = "acme-org/widget-app"
OTHER_PAIR = "other-org/other-app"
CALLER = "caller-session"
FIELDS = ("id", "run", "kind", "title", "cause", "cases", "minutes", "statements", "dead_targets", "target", "action", "issue", "text",
          "answer", "answered", "note", "result", "link")
NOW = datetime.now(timezone.utc)


def ago(days=0, seconds=0):
    """An ISO time before now, as Claude Code writes it."""
    return (NOW - timedelta(days=days, seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def date_ago(days):
    return (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")


def row(cwd=None, days=1, branch=None, kind="user", **extra):
    data = {"type": kind, "timestamp": ago(days), "message": {"role": kind, "content": "synthetic text"}}
    if cwd is not None:
        data["cwd"] = cwd
    if branch is not None:
        data["gitBranch"] = branch
    data.update(extra)
    return data


def pr_link(pair=REPO_PAIR, days=1):
    return {"type": "pr-link", "timestamp": ago(days), "prNumber": 7, "prRepository": pair, "prUrl": f"https://github.com/{pair}/pull/7"}


def process_start(pid):
    with open(f"/proc/{pid}/stat") as handle:
        return handle.read().rsplit(")", 1)[1].split()[19]


class PostmortemCase(unittest.TestCase):
    origin = ORIGIN  # None: the repo has no remote

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.home = self.folder("home")
        self.tmp = self.folder("tmp")
        self.config = self.folder("config")
        self.main = self.folder("repos", "widget-main")
        self.trees = self.folder("trees")
        self.linked = os.path.join(self.trees, "feat-linked")
        bin_folder = self.folder("bin")
        with open(os.path.join(bin_folder, "gh"), "w") as handle:
            handle.write("#!/bin/sh\nexit 1\n")
        os.chmod(os.path.join(bin_folder, "gh"), 0o755)
        self.env = {"PATH": bin_folder + os.pathsep + os.environ["PATH"], "HOME": self.home, "TMPDIR": self.tmp, "USER": "fakeuser",
                    "LOGNAME": "fakeuser", "CLAUDE_CONFIG_DIR": self.config, "CLAUDE_CODE_SESSION_ID": CALLER,
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@b.invalid",
                    "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@b.invalid"}
        self.init_repo(self.main, self.origin)
        self.git(self.main, "worktree", "add", "-q", "-b", "feat/linked", self.linked)
        self.count = 0

    def folder(self, *parts):
        path = os.path.join(self.root, *parts)
        os.makedirs(path, exist_ok=True)
        return path

    def git(self, folder, *args):
        return subprocess.run(["git", "-C", folder, *args], env=self.env, check=True, capture_output=True, text=True).stdout

    def init_repo(self, path, origin=None):
        os.makedirs(path, exist_ok=True)
        self.git(path, "init", "-q", "-b", "main")
        self.git(path, "commit", "-q", "--allow-empty", "-m", "start")
        if origin:
            self.git(path, "remote", "add", "origin", origin)

    def write(self, path, content):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as handle:
            handle.write(content)
        return path

    def session(self, session_id, rows, project="p"):
        """A main transcript. A row that is a text is written as it is."""
        path = os.path.join(self.config, "projects", project, session_id + ".jsonl")
        return self.write(path, "".join((item if isinstance(item, str) else json.dumps(item)) + "\n" for item in rows))

    def subagent(self, session_id, rows, agent="agent-a1", project="p"):
        return self.session(os.path.join(session_id, "subagents", agent), rows, project)

    def running(self, session_id, pid=None, start=None, name="1.json"):
        pid = pid or os.getpid()
        content = json.dumps({"pid": pid, "sessionId": session_id, "procStart": start or process_start(pid)})
        return self.write(os.path.join(self.config, "sessions", name), content)

    @property
    def state_folder(self):
        return os.path.join(self.config, "projects", re.sub(r"[^A-Za-z0-9]", "-", self.main), "postmortem")

    def state(self, content=None, **keys):
        data = {"marker": None, "worktree_parents": [], "sessions": {}, "proposals": [], "pending": None, **keys}
        return self.write(os.path.join(self.state_folder, "state.json"), content if content is not None else json.dumps(data))

    def script(self, *arguments, env=None):
        return subprocess.run([sys.executable, "-I", SCRIPT, *arguments], env={**self.env, **(env or {})}, capture_output=True,
                              text=True, timeout=120, cwd=self.root)

    def out_folder(self):
        self.count += 1
        return os.path.join(self.root, f"out{self.count}")

    def collect(self, *arguments, since=30, repo=None):
        """Runs `collect` and returns the run data. `since` is a number of days, or None for no --since."""
        out = self.out_folder()
        options = [] if since is None else ["--since", date_ago(since)]
        result = self.script("collect", "--repo", repo or self.main, "--out", out, *options, *arguments)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.output = json.loads(result.stdout)
        with open(os.path.join(out, "run.json")) as handle:
            return json.load(handle)

    def refused(self, reason, *arguments, env=None):
        """`collect` refuses: exit code 2, the reason on stderr, no output and nothing written."""
        before = self.snapshot()
        result = self.script("collect", "--repo", self.main, *arguments, env=env)
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertEqual(result.stdout, "")
        self.assertIn(reason, result.stderr)
        self.assertEqual(self.snapshot(), before)

    def snapshot(self):
        """Every file and folder below the temporary root, with the content of the files."""
        found = {}
        for folder, folders, files in os.walk(self.root):
            for name in folders:
                found[os.path.join(folder, name)] = None
            for name in files:
                path = os.path.join(folder, name)
                try:
                    with open(path, "rb") as handle:
                        found[path] = handle.read()
                except OSError:
                    found[path] = "unreadable"
        return found

    @staticmethod
    def ids(entries):
        return sorted(entry["id"] for entry in entries)
