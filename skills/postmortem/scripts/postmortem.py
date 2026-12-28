#!/usr/bin/env python3
"""The script of the postmortem skill (spec #1330). Run it with `python3 -I`.

    status  --repo <path>
    collect --repo <path> --out <folder> [--since <YYYY-MM-DD>] [--worktree-parent <folder>]...
    texts   --repo <path> --out <folder> [--answer <file>]...
    check   --repo <path> --out <folder> --batch <name> --answer <file>
    propose --repo <path> --out <folder> --problems <file>
    answer  --repo <path> --id <id> --answer accept|change|reject [--note-file <file>]
    replace --repo <path> --id <id> --text-file <file> [--action <action>] [--target <path>] [--issue <url>]
    text    --repo <path> --id <id> --to <file>
    apply   --repo <path> --id <id>
    result  --repo <path> --id <id> --result applied|failed|listed [--link <url>]

Each command prints one JSON object. Exit code 0: it ran. Exit code 2: it refused, with the reason on stderr and nothing written. One exception: when a write fails and a written file
cannot be put back, that file stays changed and the reason names it.

The stored state is `<config>/projects/<main checkout>/postmortem/state.json` (spec 5.1, 5.2):

    marker            an ISO time, or null before the first finished run
    worktree_parents  folders
    sessions          {session id: {"from": ISO time, "skipped": true for a skipped session}}
    proposals         the proposals of all runs, each with the keys of PROPOSAL_FIELDS (a missing key is null)
    pending           null, or {"run": id, "sessions": {...}, "marker": ISO time}
    private_names     {run id: the private names of the run}
    rewrite_checks    {proposal id: the kind of its target and the closed issue of `propose`, which `replace` checks again}

The reports are beside the state file, as `<date>-<run id>.md`.
"""
import argparse
import contextlib
import datetime
import functools
import getpass
import json
import os
import re
import stat
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True  # an import must not write a cache file into the config repo
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from postmortem_apply import file_form, fits, from_file_form, planned  # noqa: E402
from postmortem_check import check_answer, read_answer, read_problems  # noqa: E402
from postmortem_events import AUDIT, Refusal, find_events, iso, parse_time, within  # noqa: E402
from postmortem_propose import (Targets, add_cases, check_sent, checked_text, finished_before, judge, marker_of,  # noqa: E402
                                report_date, run_id, stored_sessions, to_apply, web_parts)
from postmortem_report import report, with_proposals  # noqa: E402
from postmortem_reviews import closed_pulls, records_of, rounds_of  # noqa: E402
from postmortem_texts import Texts, text_files, used_texts  # noqa: E402

PROPOSAL_FIELDS = ("id", "run", "kind", "title", "cause", "cases", "minutes", "statements", "dead_targets", "target", "action", "issue",
                   "text", "answer", "answered", "note", "result", "link")
PENDING_STATES = {None: "open", "change": "to-rewrite", "accept": "answered", "reject": "answered"}
ALLOWED_NAMES = ("main", "master", "develop", "HEAD")
DEFAULT_CLEANUP_DAYS = 30
EXPORT_KEYS = ("declared_test_command", "base_caps", "worker_markers", "successor_prompts", "branches", "unreadable_records")
GITHUB_REMOTE = re.compile(r"(?:https://(?:[^@/]+@)?github\.com/|ssh://git@github\.com/|git@github\.com:)([\w.-]+/[\w.-]+?)(?:\.git)?/?")
# What stands before the path of a remote: a scheme and a host, or the host of the scp form (a colon before the first slash).
REMOTE_HOST = re.compile(r"\w+://[^/]*/|[^/]+:")
TIMEOUT_SECONDS = 120


def config_folder():
    return os.path.realpath(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"))


# ---- the repo ----

def absent(path):
    """True when nothing is at `path`. A folder above it that cannot be searched raises OSError: that is not the same as absent."""
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return True
    return False


def repo_env():
    """The environment with no variable that would point git at another repo."""
    return {key: value for key, value in os.environ.items() if key not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR")}


def git(folder, *args):
    """The output of a git command in `folder`, or None when it fails."""
    try:
        result = subprocess.run(["git", "-C", folder, *args], env=repo_env(), stdin=subprocess.DEVNULL, capture_output=True,
                                timeout=TIMEOUT_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.decode("utf-8", "surrogateescape").rstrip("\n") if result.returncode == 0 else None


@functools.lru_cache(maxsize=None)  # many sessions start in the same few folders
def common_dir(folder):
    """The git folder that all worktrees of the repo of `folder` share, or None outside a git repo."""
    found = git(folder, "rev-parse", "--git-common-dir")
    return None if found is None else os.path.realpath(os.path.join(folder, found))


class Repo:
    def __init__(self, path):
        folder = os.path.dirname(os.path.abspath(path)) if os.path.isfile(path) else path
        listing = git(folder, "worktree", "list", "--porcelain") if os.path.isdir(folder) else None
        self.common = common_dir(folder) if listing is not None else None
        if self.common is None:
            raise Refusal(f"not inside a git repo: {path}")
        self.worktrees, self.branches = [], []
        for line in listing.splitlines():
            if line == "bare":
                raise Refusal(f"the repo has no main checkout: {path}")
            if line.startswith("worktree "):
                self.worktrees.append(line[len("worktree "):])
            elif line.startswith("branch "):
                self.branches.append(line[len("branch "):].removeprefix("refs/heads/"))
        if os.path.realpath(self.worktrees[0]) == self.common:
            self.worktrees[0] = self.checkout_of_the_git_folder(folder, path)
        else:  # a separate git folder named .git: git lists the folder that holds it, not the checkout
            # Limit (F18 of #1338, spec section 12): from a linked worktree of that layout git names no checkout, so the listed folder stays.
            self.worktrees[0] = self.own_checkout(folder) or self.worktrees[0]
        self.main = self.worktrees[0]
        remotes = (git(self.main, "remote") or "").split()
        self.has_remote = bool(remotes)
        self.remote_urls = [url for url in (git(self.main, "remote", "get-url", name) for name in remotes) if url]
        origin = git(self.main, "remote", "get-url", "origin") or ""
        match = GITHUB_REMOTE.fullmatch(origin)
        self.pair = match.group(1).lower() if match else None

    def checkout_of_the_git_folder(self, folder, path):
        """The main checkout of a submodule or a --separate-git-dir repo: `git worktree list` gives its git folder instead."""
        found = git(self.common, "rev-parse", "--show-toplevel")  # a submodule: the git folder names its checkout
        if found is None:  # a separate git folder names no checkout, so only a path inside the main checkout can give it
            found = self.own_checkout(folder)
        if found is None:
            raise Refusal(f"git gives no main checkout for this path: give a path inside the main checkout: {path}")
        return found

    def own_checkout(self, folder):
        """The checkout that holds `folder`, when it is the main checkout, else None."""
        own = git(folder, "rev-parse", "--git-dir")
        if own is None or os.path.realpath(os.path.join(folder, own)) != self.common:
            return None
        return git(folder, "rev-parse", "--show-toplevel")

    def project_folder(self):
        return os.path.join(config_folder(), "projects", re.sub(r"[^A-Za-z0-9]", "-", self.main))

    def state_path(self):
        return os.path.join(self.project_folder(), "postmortem", "state.json")


def config_repo():
    """The config folder when it is the main checkout of a git repo with an origin on GitHub, else None (spec 1.6)."""
    folder = config_folder()
    if common_dir(folder) is None:
        return None
    try:
        repo = Repo(folder)
    except Refusal:  # a repo with no main checkout is none
        return None
    return folder if repo.pair and os.path.realpath(repo.main) == folder else None


def tracked_files(repo):
    """The files that git tracks in the checkout `repo`, or None when git fails."""
    listing = git(repo, "ls-files", "-z")
    return None if listing is None else [name for name in listing.split("\0") if name]


# ---- the stored state ----

def _need(condition, what):
    if not condition:
        raise ValueError(what)


def _check_sessions(sessions):
    _need(isinstance(sessions, dict), "sessions is not an object")
    for entry in sessions.values():
        _need(isinstance(entry, dict) and parse_time(entry.get("from")), "a session entry has no from time")


def read_state(path):
    state = {"marker": None, "worktree_parents": [], "sessions": {}, "proposals": [], "pending": None, "private_names": {}, "rewrite_checks": {}}
    try:
        if absent(path):
            return state
        with open(path, encoding="utf-8") as handle:
            stored = json.load(handle)
        _need(isinstance(stored, dict), "it is not a JSON object")
        state.update(stored)
        _need(state["marker"] is None or parse_time(state["marker"]), "the marker is no time")
        parents = state["worktree_parents"]
        _need(isinstance(parents, list) and all(isinstance(item, str) for item in parents), "worktree_parents is not a list of folders")
        _check_sessions(state["sessions"])
        _need(isinstance(state["private_names"], dict), "private_names is not an object")
        checks = state["rewrite_checks"]
        _need(isinstance(checks, dict) and all(isinstance(item, dict) for item in checks.values()), "rewrite_checks is not an object")
        _need(isinstance(state["proposals"], list), "proposals is not a list")
        for proposal in state["proposals"]:
            _need(isinstance(proposal, dict) and isinstance(proposal.get("id"), str), "a proposal has no id")
            _need(proposal.get("answer") in list(PENDING_STATES), "a proposal has an unknown answer")  # a list compares, a dict hashes
        pending = state["pending"]
        if pending is not None:
            _need(isinstance(pending, dict) and isinstance(pending.get("run"), str) and parse_time(pending.get("marker")),
                  "the pending run has no run or no marker")
            _check_sessions(pending.get("sessions"))
    except (OSError, ValueError, RecursionError) as problem:
        raise Refusal(f"the state file cannot be read: {path}: {problem}")
    return state


def temporary_file(path, content, mode=None):
    """A new file in the folder of `path` that holds `content`. It is private, else it has the permissions `mode`."""
    descriptor, temporary = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".new-")
    try:
        with open(descriptor, "w", encoding="utf-8", errors="replace", newline="") as handle:
            handle.write(content)
        if mode is not None:
            os.chmod(temporary, mode)
    except BaseException:
        os.unlink(temporary)
        raise
    return temporary


def write_file(path, content):
    """Writes a temporary file in the folder of `path` and then replaces `path` with it (spec 5.5)."""
    temporary = temporary_file(path, content)
    try:
        os.replace(temporary, path)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temporary)


def missing_folders(folder):
    """The folders that do not exist on the way to `folder`, the deepest first."""
    found = []
    while absent(folder):
        found.append(folder)
        folder = os.path.dirname(folder)
    return found


class Unrestored(Refusal):
    """A write failed and a file cannot be put back. `problem` is what failed first."""

    def __init__(self, problem, message):
        super().__init__(message)
        self.problem = problem


@contextlib.contextmanager
def all_or_none(writes, private=False):
    """Writes the files of `writes` ({path: (content, old content, None for a new file)}). A new file is private when `private`,
    else it has the mode of a new file. When a write or the block raises, each
    file is put back. A file that cannot be put back stays changed and stops no other one: the Refusal names it and the copy
    of its old content. Each new and each old content is written first, so a file is put back with a rename, which needs no
    space on the disk. So a retry finds a part of the edits only in a file that the Refusal names."""
    made, temporaries, staged, replaced = [], [], [], []
    try:
        try:
            for path, (content, old) in writes.items():
                folder = os.path.dirname(path)
                made[:0] = missing_folders(folder)
                os.makedirs(folder, exist_ok=True)
                if old is not None:
                    mode = stat.S_IMODE(os.stat(path).st_mode)
                else:
                    mode = None if private else new_file_mode()
                temporaries.append(temporary_file(path, content, mode))
                back = None
                if old is not None:
                    back = temporary_file(path, old, mode)
                    temporaries.append(back)
                staged.append((path, temporaries[-1 if back is None else -2], back))
            for path, new, back in staged:
                os.replace(new, path)
                replaced.append((path, back))
            yield
        except BaseException as problem:
            changed, copies = [], []
            for path, back in replaced:
                try:
                    if back is None:
                        os.unlink(path)
                    else:
                        os.replace(back, path)
                except OSError:
                    changed.append(path)
                    if back is not None:
                        temporaries.remove(back)  # the only copy of the old content stays
                        copies.append(back)
            if changed:
                kept = f"; the old content is in: {', '.join(copies)}" if copies else ""
                raise Unrestored(problem, f"{problem}; these files stay changed: {', '.join(changed)}{kept}")
            raise
        finally:
            for temporary in temporaries:
                with contextlib.suppress(OSError):  # the writes stand: a temporary file that stays refuses nothing (spec 2)
                    os.unlink(temporary)
    except BaseException:
        for folder in made:
            with contextlib.suppress(OSError):
                os.rmdir(folder)
        raise


def move_marker(state):
    """The session entries and the marker of the pending run come into force (spec 5.4). An entry of a session whose transcript no
    longer exists is removed (5.6)."""
    present = transcripts()
    sessions = {**state["sessions"], **state["pending"]["sessions"]}
    state["sessions"] = {key: value for key, value in sessions.items() if key in present}
    state["marker"], state["pending"] = state["pending"]["marker"], None


def command_status(args):
    state = read_state(Repo(args.repo).state_path())
    proposals = [{**{name: None for name in PROPOSAL_FIELDS}, **proposal} for proposal in state["proposals"]]
    pending = None
    if state["pending"] is not None:
        pending = {"run": state["pending"]["run"], "open": [], "to-rewrite": [], "answered": []}
        for proposal in proposals:
            if proposal["run"] == pending["run"]:
                pending[PENDING_STATES[proposal["answer"]]].append(proposal)
    return {"marker": state["marker"], "pending": pending, "to_apply": list(filter(to_apply, proposals)), "proposals": proposals}


# ---- the sessions ----

def is_alive(pid, start):
    """True when the process `pid` runs and started at `start`, the start time of /proc/<pid>/stat."""
    try:
        with open(f"/proc/{pid}/stat", "rb") as handle:
            stat = handle.read()
    except (FileNotFoundError, ProcessLookupError):
        return False
    return stat.rsplit(b")", 1)[1].split()[19].decode() == start


def running_sessions():
    """The ids of the sessions that run (spec 4.5)."""
    calling = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not calling:
        raise Refusal("CLAUDE_CODE_SESSION_ID is not set, so the calling session cannot be named")
    running = {calling}
    folder = os.path.join(config_folder(), "sessions")
    try:
        names = os.listdir(folder)
    except FileNotFoundError:
        return running
    except OSError as problem:
        raise Refusal(f"cannot read {folder}: {problem}")
    for name in sorted(names):
        if not name.endswith(".json"):
            continue
        path = os.path.join(folder, name)
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
            _need(isinstance(data, dict) and type(data.get("pid")) is int and isinstance(data.get("sessionId"), str)
                  and isinstance(data.get("procStart"), str), "no pid, sessionId or procStart")
            alive = is_alive(data["pid"], data["procStart"])
        except FileNotFoundError:
            continue  # the session ended
        except (OSError, ValueError, RecursionError) as problem:
            raise Refusal(f"a session file cannot be read: {path}: {problem}")
        if alive:
            running.add(data["sessionId"])
    return running


def cannot_list(problem):
    """Raises the refusal for a transcript folder that is there and cannot be listed."""
    if not isinstance(problem, (FileNotFoundError, NotADirectoryError)):
        raise Refusal(f"a transcript folder cannot be read: {problem.filename}: {problem}")


def listed(folder):
    try:
        return sorted(os.listdir(folder))
    except OSError as problem:
        cannot_list(problem)
        return []


def transcripts():
    """{session id: [the main transcripts, then the subagent transcripts]}."""
    sessions = {}
    projects = os.path.join(config_folder(), "projects")
    for project in listed(projects):
        for name in listed(os.path.join(projects, project)):
            if name.endswith(".jsonl"):
                sessions.setdefault(name[:-len(".jsonl")], []).append(os.path.join(projects, project, name))
    for files in sessions.values():
        for main in list(files):
            subagents = os.path.join(main[:-len(".jsonl")], "subagents")
            files.extend(sorted(os.path.join(folder, name) for folder, _, names in os.walk(subagents, onerror=cannot_list)
                                for name in names if name.startswith("agent-") and name.endswith(".jsonl")))
    return sessions


class Scan:
    """What one session says, read line by line: its start folder, its pull request links and its used rows."""

    def __init__(self, files, from_time, until):
        self.start = None
        self.pr_repos = set()
        self.last = None
        self.branch = None  # the branch of the session: the one of its first row that has one (spec 6.7)
        self.branches, self.cwds = set(), set()
        self.invalid = 0
        for path in files:  # the main transcripts first, so their first cwd is the start folder
            try:
                with open(path, "rb") as handle:
                    for line in handle:
                        self.read(line, from_time, until)
            except FileNotFoundError:
                continue  # removed since the listing
            except OSError as problem:
                raise Refusal(f"a transcript cannot be read: {path}: {problem}")

    def read(self, line, from_time, until):
        if not line.strip():
            return
        try:
            row = json.loads(line.decode("utf-8"))
            _need(isinstance(row, dict), "no object")
        except (ValueError, RecursionError):
            self.invalid += 1
            return
        cwd = row.get("cwd") if isinstance(row.get("cwd"), str) and row.get("cwd") else None
        if self.start is None:
            self.start = cwd
        branch = row.get("gitBranch") if isinstance(row.get("gitBranch"), str) else None
        self.branch = self.branch or branch or None
        if row.get("type") == "pr-link":
            self.pr_repos.add(str(row.get("prRepository") or "").lower())
        moment = parse_time(row.get("timestamp"))
        if moment is None or not from_time < moment <= until:
            return
        self.last = moment if self.last is None else max(self.last, moment)
        if branch:
            self.branches.add(branch)
        if cwd:
            self.cwds.add(cwd)


def nearest_folder(path):
    """The path, or its nearest parent that is a folder."""
    while not os.path.isdir(path) and os.path.dirname(path) != path:
        path = os.path.dirname(path)
    return path


def holds_other_repo(parent, repo):
    """True when a folder of `parent` is a checkout of another repo."""
    try:
        return any(entry.is_dir() and not absent(os.path.join(entry.path, ".git")) and common_dir(entry.path) != repo.common
                   for entry in os.scandir(parent))
    except FileNotFoundError:
        return False
    except OSError:  # what cannot be read can be a checkout of another repo
        return True


def folder_exists(path):
    """False only when there is surely no folder at `path`: one that cannot be reached may be there."""
    try:
        return stat.S_ISDIR(os.stat(path).st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True


def attribute(scan, repo, parents):
    """"ours", "unattributed" or None (spec 4.2 and 4.4)."""
    start = scan.start
    if start is None:
        return None
    exists = folder_exists(start)
    if any(within(start, worktree) for worktree in repo.worktrees):
        nearest = nearest_folder(start)
        # A removed repo that was nested here leaves no trace: only a pr-link row can tell it apart (spec review CM48).
        if common_dir(nearest) == repo.common and (exists or scan.pr_repos <= {repo.pair}):
            return "ours"
    if exists:
        return None
    if scan.pr_repos and scan.pr_repos == {repo.pair}:
        return "ours"
    parent = os.path.realpath(os.path.dirname(start))
    if not scan.pr_repos and parent in parents and not holds_other_repo(parent, repo):
        return "ours"
    if repo.pair in scan.pr_repos or parent in parents or os.path.basename(parent) == os.path.basename(repo.main):
        return "unattributed"
    return None


def find_sessions(repo, state, parents, range_from, until, files_of):
    """(read, skipped, unattributed by parent, the scans of the read sessions, all sessions of the repo that do not run)."""
    running = running_sessions()
    read, skipped, unattributed, scans, others = [], [], {}, [], []
    for session_id, files in files_of.items():
        stored = state["sessions"].get(session_id)
        from_time = parse_time(stored["from"]) if stored else range_from
        scan = Scan(files, from_time, until)
        kind = attribute(scan, repo, parents)
        if kind == "ours" and session_id not in running:  # also one with no used row: discarded work can be older than the range
            others.append({"id": session_id, "files": files, "start": scan.start, "branch": scan.branch})
        if scan.last is None:
            continue
        if kind == "unattributed":
            parent = os.path.realpath(os.path.dirname(scan.start))
            entry = unattributed.setdefault(parent, {"parent": parent, "sessions": 0, "question": False, "ids": []})
            entry["sessions"] += 1
            entry["ids"].append(session_id)
            entry["question"] = entry["question"] or (parent not in parents and not scan.pr_repos)
        elif kind == "ours" and session_id in running:
            skipped.append({"id": session_id, "from": iso(from_time)})
        elif kind == "ours":
            read.append({"id": session_id, "from": iso(from_time), "last": iso(scan.last), "files": files})
            scans.append(scan)
    return read, skipped, [unattributed[parent] for parent in sorted(unattributed)], scans, others


def worktree_locator(listed, starts):
    """Two functions of a path, over the listed worktrees and the start folders of the sessions. `locate` gives the worktree of a run:
    the longest folder that holds the path, else None (spec 6.3). `holders` gives each worktree that a change of the path is inside
    (spec 6.4): each folder that holds it, but none outside the longest listed worktree that holds it. A start folder can be a plain
    subfolder of a worktree, so it hides no change from that worktree."""
    inner = sorted({os.path.realpath(folder) for folder in listed}, key=len, reverse=True)
    trees = sorted({os.path.realpath(folder) for folder in [*listed, *starts]}, key=len, reverse=True)

    @functools.lru_cache(maxsize=None)
    def locate(path):
        return next((tree for tree in trees if within(path, tree)), None)

    @functools.lru_cache(maxsize=None)
    def holders(path):
        own = next((tree for tree in inner if within(path, tree)), None)
        return frozenset(tree for tree in trees if within(path, tree) and (own is None or within(tree, own)))

    return locate, holders


# ---- the ledgers and the lost periods ----

def export(repo, branches, unavailable):
    """The output of `audit export` for `branches`, or None. Adds the sources that are not available."""
    def missing(source, reason):
        unavailable.append({"source": source, "reason": reason})

    def none_of_the_export(reason):
        for source in ("ledgers", "audit records", "declared test command", "worker markers"):
            missing(source, reason)

    if not repo.has_remote:
        missing("pull requests", "the repo has no remote")
        missing("audit records", "the repo has no remote")
    if not branches:  # the command refuses a call with no branch
        none_of_the_export("no used row names a branch")
        return None
    command = [sys.executable, "-I", AUDIT, "export", "--worktree", repo.main, "--branch", *branches]
    try:
        result = subprocess.run(command, env=repo_env(), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                errors="replace", timeout=TIMEOUT_SECONDS)
        _need(result.returncode == 0, f"exit code {result.returncode}: {result.stderr.strip()[:300]}")
        data = json.loads(result.stdout)
        _need(isinstance(data, dict) and all(key in data for key in EXPORT_KEYS), "the output lacks a key")
        json.dumps({"export": data})  # it must also be writable at the depth that run.json holds it
    except (OSError, ValueError, RecursionError, subprocess.TimeoutExpired) as problem:
        none_of_the_export(f"the export failed: {problem}")
        return None
    events = {branch: entry["events"] for branch, entry in data["branches"].items()}
    if all(value == [] for value in events.values()):
        missing("ledgers", "no branch has a ledger")
    for branch, value in events.items():
        if isinstance(value, str):
            missing("ledgers", f"branch {branch}: {value}")
    if data["unreadable_records"]:  # the files can belong to other repos, so they are counted and not named
        missing("audit records", f"{len(data['unreadable_records'])} record files cannot be read")
    return data


def cleanup_days():
    path = os.path.join(config_folder(), "settings.json")
    if not os.path.lexists(path):
        return DEFAULT_CLEANUP_DAYS
    try:
        with open(path, encoding="utf-8") as handle:
            settings = json.load(handle)
        _need(isinstance(settings, dict), "it is not a JSON object")
        days = settings.get("cleanupPeriodDays", DEFAULT_CLEANUP_DAYS)
        _need(type(days) is int and 0 <= days <= 36500, "cleanupPeriodDays is not a number of days")
    except (OSError, ValueError, RecursionError) as problem:
        raise Refusal(f"settings.json cannot be read: {path}: {problem}")
    return days


def boot_time():
    with open("/proc/stat", "rb") as handle:
        seconds = next(int(line.split()[1]) for line in handle if line.startswith(b"btime "))
    return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc)


# ---- the private names ----

def worktree_folders(path, parents, checkouts):
    """The names of the worktree folders that `path` can be in, for the folders that `git worktree list` may not give."""
    real = os.path.realpath(path)
    names = []
    for parent in sorted(parents, key=len, reverse=True):
        if within(real, parent) and real != parent:
            first = os.path.relpath(real, parent).split(os.sep)[0]
            # A worktree inside a checkout makes that checkout a known parent: its own folders are no worktree folders.
            top = git(os.path.join(parent, first), "rev-parse", "--show-toplevel")  # None for a removed folder
            names = [] if top is not None and os.path.realpath(top) in checkouts else [first]
            break
    # A removed folder can be a removed worktree at any depth, and nothing says which part was the worktree: each removed part counts.
    if not os.path.isdir(path):
        names += os.path.relpath(real, nearest_folder(real)).split(os.sep)
    return names


def owners_and_repos(repo):
    """The owner, with each group of a nested one, and the repo name of each remote."""
    found = set()
    for url in repo.remote_urls:
        trimmed = url.rstrip("/").removesuffix(".git")
        host = None if trimmed.startswith("file://") else REMOTE_HOST.match(trimmed)  # a file URL is a local path
        # A hosted path is the owner and the repo. A local path gives only the repo name.
        found.update(trimmed[host.end():].split("/") if host else [os.path.basename(trimmed)])
    return found


def allowed_names(repo):
    """The names that a text for the config repo can hold (spec 10.5, 11.10)."""
    allowed = {*ALLOWED_NAMES, os.path.basename(config_folder())}
    if os.path.realpath(repo.main) == config_folder() and repo.pair:  # a run on the config repo
        # Its own name and owner are the ones of `origin` (spec 1.6); its public URL holds the owner (spec 11.10).
        allowed.update((*repo.pair.split("/"), repo.pair, f"github.com/{repo.pair}", f"https://github.com/{repo.pair}"))
        allowed.update(tracked_files(repo.main) or ())
    return allowed


def private_names(repo, parents, scans, session_ids, exported, pulls):
    """The names that no text for the config repo may hold (spec 10.5)."""
    names = set(session_ids)
    names.update(pull["headRefName"] for pull in pulls)
    names.update(repo.branches)
    names.update(os.path.basename(worktree) for worktree in repo.worktrees)
    names.update(repo.remote_urls)
    names.update(owners_and_repos(repo))
    for scan in scans:
        names.update(scan.branches)
    checkouts = {os.path.realpath(worktree) for worktree in repo.worktrees}  # their base names are private above
    for folder in set().union(*(scan.cwds for scan in scans)):
        names.update(worktree_folders(folder, parents, checkouts))
    for branch, entry in (exported or {}).get("branches", {}).items():
        names.add(branch)
        for record in entry["records"]:
            names.add(record.get("base"))
        if isinstance(entry["events"], list):
            names.update(event.get("source") for event in entry["events"])
    names.add(os.path.expanduser("~"))
    names.add(getpass.getuser())
    allowed = {name.lower() for name in allowed_names(repo)}
    return sorted(name for name in names if isinstance(name, str) and name and name.lower() not in allowed)


# ---- collect ----

def check_out(folder):
    if not os.path.lexists(folder):
        if not os.path.isdir(os.path.dirname(os.path.abspath(folder))):
            raise Refusal(f"the parent of the --out folder does not exist: {folder}")
    elif not os.path.isdir(folder):
        raise Refusal(f"--out is not a folder: {folder}")
    else:
        try:
            found = os.listdir(folder)
        except OSError as problem:
            raise Refusal(f"the --out folder cannot be read: {folder}: {problem}")
        if found:
            raise Refusal(f"the --out folder is not empty: {folder}")


def start_of_date(text):
    try:
        _need(re.fullmatch(r"\d{4}-\d{2}-\d{2}", text), "form")
        return datetime.datetime.strptime(text, "%Y-%m-%d").astimezone()
    except (ValueError, OverflowError):
        raise Refusal(f"--since needs a date of the form YYYY-MM-DD: {text!r}")


def write_out(folder, files):
    """Writes all files to the --out folder, or none."""
    made, written = not os.path.isdir(folder), []
    try:
        os.makedirs(folder, mode=0o700, exist_ok=True)
        for name, content in files.items():
            path = os.path.join(folder, name)
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            written.append(path)
            with open(descriptor, "w", encoding="utf-8", errors="replace") as handle:
                handle.write(content)
    except OSError as problem:
        for path in written:
            os.unlink(path)  # a refusal leaves nothing written
        if made:
            with contextlib.suppress(OSError):
                os.rmdir(folder)
        raise Refusal(f"the --out folder cannot be written: {folder}: {problem}")


def command_collect(args):
    started = datetime.datetime.now(datetime.timezone.utc)
    repo = Repo(args.repo)
    state = read_state(repo.state_path())
    if state["pending"] is not None:
        raise Refusal("a run is pending: answer its proposals first")
    if state["marker"] is None and args.since is None:
        raise Refusal("there is no marker yet: give the start date with --since")
    if state["marker"] is not None and args.since is not None:
        raise Refusal("there is a marker, so --since is not allowed")
    since = None if args.since is None else start_of_date(args.since)
    check_out(args.out)
    days = cleanup_days()
    parents = {os.path.realpath(os.path.dirname(worktree)) for worktree in repo.worktrees[1:]}
    parents.update(os.path.realpath(folder) for folder in (*state["worktree_parents"], *args.worktree_parent))
    range_from = parse_time(state["marker"]) if state["marker"] else since
    files = transcripts()
    read, skipped, unattributed, scans, others = find_sessions(repo, state, parents, range_from, started, files)

    unavailable = []
    exported = export(repo, sorted({branch for scan in scans for branch in scan.branches}), unavailable)
    session_ids = [entry["id"] for entry in (*read, *skipped)] + [session for entry in unattributed for session in entry.pop("ids")]
    kept_from = started - datetime.timedelta(days=days)
    boot = boot_time()
    pulls = []
    if repo.has_remote:  # with no remote, `export` already names the source
        pulls, why = (None, "the repo is not on GitHub") if repo.pair is None else \
            closed_pulls(repo.pair, range_from, started, repo.main, repo_env())
        if pulls is None:
            unavailable.append({"source": "pull requests", "reason": why})
            pulls = []
    locate, holders = worktree_locator(repo.worktrees, [scan.start for scan in scans])
    texts = Texts(repo.main, os.path.join(repo.project_folder(), "memory"), config_folder(), config_repo(), tracked_files)
    scope = texts.in_scope()
    events, batches = find_events(read, started, exported, rounds_of(exported), records_of(exported), pulls, others, locate, holders, files,
                                  texts.dead_links())
    used = used_texts(events.pop("loads"), scope, repo.main, repo.worktrees, parents, config_folder())
    unavailable.extend({"source": "texts", "reason": reason} for reason in dict.fromkeys(texts.problems))
    if texts.scan_problem:
        unavailable.append({"source": "dead-link scan", "reason": texts.scan_problem})
    run = {
        "range": {"from": iso(range_from), "to": iso(started)},
        "repo": repo.main,
        "worktrees": repo.worktrees,
        "worktree_parents": sorted(parents),
        "sessions": {"read": read, "skipped": skipped, "unattributed": unattributed},
        "invalid_rows": sum(scan.invalid for scan in scans),
        "unavailable": unavailable,
        "lost": {"from": iso(range_from), "to": iso(kept_from)} if range_from < kept_from else None,
        "lost_at_boot": iso(boot) if boot > range_from else None,  # the ledgers and the audit records before this time are lost
        "export": exported,
        "texts_in_scope": scope,
        "used_texts": used,
        "private_names": private_names(repo, parents, scans, session_ids, exported, pulls),
        **events,
    }
    run_data = os.path.join(os.path.abspath(args.out), "run.json")
    text = json.dumps(run)  # in one piece and before any write: json.dump recurses in Python and stops much sooner than the reader
    write_out(args.out, {**batches, "texts-in-scope.txt": "".join(path + "\n" for path in scope), "run.json": text})
    return {"run_data": run_data, "range": run["range"], "read": [entry["id"] for entry in read],
            "skipped": [entry["id"] for entry in skipped], "unattributed": unattributed, "invalid_rows": run["invalid_rows"],
            "unavailable": unavailable, "lost": run["lost"], "lost_at_boot": run["lost_at_boot"], "batches": run["batches"],
            "waiting_minutes": run["waiting_minutes"], "unknown_results": run["unknown_results"], "not_checked": run["not_checked"],
            "rounds_without_transcript": run["rounds_without_transcript"]}


# ---- texts and check ----

def read_out(folder, name, keys):
    """The JSON object of a file of the --out folder."""
    path = os.path.join(folder, name)
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        _need(isinstance(data, dict) and all(key in data for key in keys), "a key is missing")
    except (OSError, ValueError, RecursionError) as problem:
        raise Refusal(f"{name} of the --out folder cannot be read: {path}: {problem}")
    return data


def read_run(args):
    repo = Repo(args.repo)
    read_state(repo.state_path())  # a state that cannot be read makes every command refuse (spec 5.5)
    return read_out(args.out, "run.json", ("groups", "batches", "texts_in_scope", "used_texts", "repo", "worktrees", "worktree_parents"))


def command_texts(args):
    run = read_run(args)
    out = os.path.abspath(args.out)
    if os.path.lexists(os.path.join(out, "texts.json")):
        raise Refusal(f"the texts of this run are already written: {out}")
    named = set()
    for path in args.answer:
        for problem in read_answer(path):
            for target in (problem["target"], *problem["contradicts"]):  # a target can have any form: `~`, or from the repo root
                try:
                    named.add(("path", os.path.join(run["repo"], os.path.expanduser(target))))
                except ValueError:  # `~user` with a NUL or a lone surrogate is no path, so it names no text
                    continue
    parents = set(run["worktree_parents"])
    wanted = {*run["used_texts"], *used_texts(named, run["texts_in_scope"], run["repo"], run["worktrees"], parents, config_folder())}
    files, data = text_files([path for path in run["texts_in_scope"] if path in wanted], out)
    write_out(out, {**files, "texts.json": json.dumps(data)})
    return {"index": os.path.join(out, "texts-index.md"), "batches": data["batches"], "texts": len(data["files"]),
            "unreadable": data["unreadable"]}


def read_files(folder, names):
    """The contents of the files of the --out folder that `names` names."""
    contents = []
    for name in names:
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as handle:
                contents.append(handle.read())
        except (OSError, ValueError) as problem:
            raise Refusal(f"a file of the --out folder cannot be read: {name}: {problem}")
    return contents


def read_texts(folder):
    """texts.json of the --out folder, with no content when the command `texts` did not run."""
    empty = {"batches": [], "files": [], "unreadable": []}
    return read_out(folder, "texts.json", empty) if os.path.lexists(os.path.join(folder, "texts.json")) else empty


def command_check(args):
    run = read_run(args)
    texts = read_texts(args.out)
    if args.batch not in (*run["batches"], *texts["batches"]):
        raise Refusal(f"the run has no batch with this name: {args.batch}")
    problems = read_answer(args.answer)
    # a first reader has no index: its quotes come from its batch only
    names = [args.batch] + (texts["files"] if args.batch in texts["batches"] else [])
    corpus = read_files(args.out, names)
    check_answer(problems, {group["id"] for group in run["groups"]}, set(run["texts_in_scope"]), corpus)
    return {"batch": args.batch, "problems": len(problems)}


# ---- propose ----

def command_propose(args):
    repo = Repo(args.repo)
    path = repo.state_path()
    state = read_state(path)
    if state["pending"] is not None:
        raise Refusal("a run is pending: answer its proposals first")
    run = read_out(args.out, "run.json", ("range", "repo", "worktrees", "worktree_parents", "sessions", "events", "groups",
                                          "texts_in_scope", "private_names", "invalid_rows", "unavailable", "lost", "lost_at_boot",
                                          "waiting_minutes", "unknown_results", "not_checked", "rounds_without_transcript", "batches"))
    if run["repo"] != repo.main:
        raise Refusal(f"the --out folder holds the run of another repo: {args.out}")
    if finished_before(state, run):
        raise Refusal("this run is stored already, or a later one is: run collect again")
    problems = read_problems(args.problems)
    texts = read_texts(args.out)
    shown = read_files(args.out, [*run["batches"], *texts["files"]])
    config = config_repo()
    targets = Targets(repo.main, repo.worktrees, run["worktree_parents"], os.path.join(repo.project_folder(), "memory"), config_folder(), config, tracked_files)
    identifier = run_id(state)
    entries, proposals, added, unreadable = judge(problems, run, shown, state["proposals"], targets,
                                      (Repo(config).pair if config else None, repo.pair), allowed_names(repo), identifier)
    unknown = list(dict.fromkeys(
        item["issue"] for problem in problems for item in state["proposals"]
        if item.get("issue") and problem["issue_states"].get(item["id"]) == "unknown"))
    unreadable += [f"a text was not read: {name}" for name in texts["unreadable"]]  # by the command `texts` only (spec 9.2)
    run["unavailable"] += [{"source": "texts", "reason": reason} for reason in unreadable]
    text = report(identifier, run, problems, entries, proposals, unknown)

    add_cases(state["proposals"], added)
    state["proposals"] += proposals
    state["private_names"][identifier] = run["private_names"]
    state["rewrite_checks"].update({entry["proposal"]["id"]: entry["checks"] for entry in entries if "proposal" in entry})
    state["worktree_parents"] = run["worktree_parents"]  # collect put the stored ones in
    state["pending"] = {"run": identifier, "sessions": stored_sessions(run), "marker": marker_of(run)}
    if not proposals:
        move_marker(state)
    written = os.path.join(os.path.dirname(path), f"{report_date(run)}-{identifier}.md")
    store(path, state, written, text)
    return {"run": identifier, "report": written, "proposals": [item["id"] for item in proposals], "pending": bool(proposals)}


def old_content(path):
    """The content of the file that a write replaces, or None when there is none."""
    try:
        with open(path, encoding="utf-8", newline="") as handle:
            return handle.read()
    except FileNotFoundError:
        return None


def store(path, state, report_path, text):
    """Writes the report, when there is one, and the state file, or neither (spec 2), except a file that cannot be put back
    (see `all_or_none`). All reports stay (spec 9.1)."""
    folder = os.path.dirname(path)
    content = json.dumps(state)
    made = []
    try:
        made = missing_folders(folder)
        os.makedirs(folder, exist_ok=True)
        os.chmod(folder, 0o700)  # spec 5.1: also a folder that is there already
        files = {} if report_path is None else {report_path: text}
        files[path] = content
        with all_or_none({name: (new, old_content(name)) for name, new in files.items()}, private=True):
            pass
    except (OSError, ValueError) as problem:
        for empty in made:  # a refusal leaves nothing written (spec 2)
            with contextlib.suppress(OSError):
                os.rmdir(empty)
        raise Refusal(f"the state cannot be written: {path}: {problem}")


# ---- answer, replace, text, apply and result ----

def find_proposal(args):
    """(the repo, the path of the state file, the state, the proposal of `--id`)."""
    repo = Repo(args.repo)
    path = repo.state_path()
    state = read_state(path)
    for proposal in state["proposals"]:
        if proposal["id"] == args.id:
            return repo, path, state, proposal
    raise Refusal(f"unknown proposal: {args.id}")


def in_pending_run(state, proposal):
    return state["pending"] is not None and proposal.get("run") == state["pending"]["run"]


def check_link(value, option):
    """Refuses a given link of an issue or a comment that is blank or no web URL. A missing option passes."""
    if value is None:
        return
    if not value.strip():
        raise Refusal(f"{option} is blank")
    if value.split() != [value] or not value.startswith(("https://", "http://")) or not web_parts(value)[0]:
        raise Refusal(f"{option} is not a URL: {value}")


def read_given(path, what):
    """The content of a file that the caller wrote, with its line ends."""
    try:
        with open(path, encoding="utf-8", newline="") as handle:
            return handle.read()
    except (OSError, ValueError) as problem:
        raise Refusal(f"{what} cannot be read: {path}: {problem}")


def report_of(path, state, run):
    """(the path, the text) of the report of `run` with its proposal part written from `state` (spec 9.1), or (None, None) when
    the report is gone."""
    folder = os.path.dirname(path)
    try:
        names = [name for name in os.listdir(folder) if re.fullmatch(rf"\d{{4}}-\d\d-\d\d-{re.escape(str(run))}\.md", name)]
        if not names:
            return None, None
        written = os.path.join(folder, sorted(names)[-1])
        with open(written, encoding="utf-8", newline="") as handle:
            text = handle.read()
    except (OSError, ValueError) as problem:
        raise Refusal(f"the report cannot be read: {folder}: {problem}")
    return written, with_proposals(text, [item for item in state["proposals"] if item.get("run") == run])


def save(path, state, proposal):
    """Stores the state and the report of the proposal. Returns the path of the report, or None."""
    written, text = report_of(path, state, proposal.get("run"))
    store(path, state, written, text)
    return written


def command_answer(args):
    _, path, state, proposal = find_proposal(args)
    if not in_pending_run(state, proposal) or proposal.get("answer") is not None:
        raise Refusal(f"the proposal is not open: {args.id}")
    note = None if args.note_file is None else read_given(args.note_file, "the note")
    if args.answer == "change" and not (note or "").strip():
        raise Refusal("the answer change needs the note with the words of the owner: give it with --note-file")
    now = iso(datetime.datetime.now(datetime.timezone.utc))
    proposal.update(answer=args.answer, answered=now, note=note)
    if all(PENDING_STATES[item.get("answer")] == "answered" for item in state["proposals"] if in_pending_run(state, item)):
        move_marker(state)
    written = save(path, state, proposal)
    return {"id": args.id, "answer": args.answer, "pending": state["pending"] is not None, "report": written}


def command_replace(args):
    repo, path, state, proposal = find_proposal(args)
    place = f"proposal {args.id}"
    if not in_pending_run(state, proposal) or proposal.get("answer") != "change":
        raise Refusal(f"{place} is not to-rewrite")
    if args.target is not None and not args.target.strip():
        raise Refusal("--target is blank")
    check_link(args.issue, "--issue")
    action = args.action or proposal.get("action")
    target = args.target or proposal.get("target")
    issue = args.issue or proposal.get("issue")
    if action == "comment" and not issue:
        raise Refusal(f"{place} has no issue link, so the action comment needs --issue")
    config = config_repo()
    targets = Targets(repo.main, repo.worktrees, state["worktree_parents"], os.path.join(repo.project_folder(), "memory"),
                      config_folder(), config, tracked_files)
    # The stored kind of a target that stays: a new file that was made since would now be of no repo.
    checks = state["rewrite_checks"].get(args.id, {})
    kind = None if args.target else checks.get("target_kind")
    kind = kind or targets.kind(target or "")
    if not fits(action, kind):
        raise Refusal(f"{place}: the action {action} does not fit the target: {target}")
    content = read_given(args.text_file, "the text file")
    text = checked_text(action, from_file_form(action, content, place), targets, place)
    pairs = (Repo(config).pair if config else None, repo.pair)
    names = state["private_names"].get(proposal.get("run"))
    if not (isinstance(names, list) and all(isinstance(name, str) for name in names)):
        raise Refusal(f"{place}: the state has no private names of the run {proposal.get('run')}")
    check_sent(action, kind, issue, checks.get("closed_issue"), text, pairs, names, allowed_names(repo), place)
    proposal.update(action=action, target=target, issue=issue, text=text, answer=None, answered=None)
    state["rewrite_checks"][args.id] = {**checks, "target_kind": kind}
    written = save(path, state, proposal)
    return {"id": args.id, "action": action, "target": target, "report": written}


def command_text(args):
    proposal = find_proposal(args)[3]
    content = file_form(proposal.get("action"), proposal.get("text"))
    try:
        write_file(os.path.abspath(args.to), content)
    except OSError as problem:
        raise Refusal(f"the file cannot be written: {args.to}: {problem}")
    return {"id": args.id, "file": os.path.abspath(args.to)}


def proposal_to_apply(args, memory_edit):
    """(repo, state path, state, proposal) of a proposal that is to apply, for `apply` (`memory_edit`) or `result`."""
    found = find_proposal(args)
    proposal = found[3]
    if not to_apply(proposal):
        raise Refusal(f"the proposal is not to apply: {args.id}")
    if (proposal.get("action") == "edit-memory") != memory_edit:
        other = "result" if memory_edit else "apply"
        raise Refusal(f"the action of {args.id} is {proposal.get('action')}: use the command `{other}`")
    return found


def new_file_mode():
    mask = os.umask(0)
    os.umask(mask)
    return 0o666 & ~mask


def command_apply(args):
    repo, path, state, proposal = proposal_to_apply(args, True)
    targets = Targets(repo.main, repo.worktrees, state["worktree_parents"], os.path.join(repo.project_folder(), "memory"),
                      config_folder(), None, tracked_files)

    def stored(outcome, changed, reason):
        proposal.update(result=outcome, changed=changed, reason=reason)
        return {"id": args.id, "result": outcome, "changed": changed, "reason": reason, "report": save(path, state, proposal)}

    outside = [edit["file"] for edit in proposal["text"] if not targets.in_memory(edit["file"])]
    if outside:
        return stored("listed", [], f"the edit is not inside the memory/ folder: {', '.join(outside)}")
    try:
        changed, writes = planned(proposal["text"])
        with all_or_none(writes):  # a state or a report that cannot be written puts the memory files back (spec 2)
            return stored("listed" if changed else "applied", changed, None)
    except (OSError, ValueError) as problem:  # `save` raises a Refusal, so this is a file of the memory folder
        return stored("failed", [], str(problem))  # a later call tries each edit again
    except Unrestored as kept:
        if not isinstance(kept.problem, (OSError, ValueError)):  # the state or the report: the command refuses
            raise
        try:
            return stored("failed", [], str(kept))  # spec 10.6: a memory write failed
        except Refusal as refusal:
            raise Refusal(f"{kept}; {refusal}")


def command_result(args):
    _, path, state, proposal = proposal_to_apply(args, False)
    check_link(args.link, "--link")
    if args.result == "applied":
        if proposal.get("action") == "new-issue" and args.link is None:
            raise Refusal("an applied new issue needs --link with the link of the issue")
        if proposal.get("action") in ("new-issue", "comment") and args.link is not None:
            proposal["issue"] = args.link
    proposal.update(result=args.result, link=args.link)
    written = save(path, state, proposal)
    return {"id": args.id, "result": args.result, "link": args.link, "report": written}


def main(argv):
    parser = argparse.ArgumentParser(prog="postmortem.py", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, function in (("status", command_status), ("collect", command_collect), ("texts", command_texts),
                           ("check", command_check), ("propose", command_propose), ("answer", command_answer),
                           ("replace", command_replace), ("text", command_text), ("apply", command_apply),
                           ("result", command_result)):
        command = commands.add_parser(name, allow_abbrev=False)
        command.add_argument("--repo", required=True, help="a path inside the repo")
        command.set_defaults(function=function)
    collect = commands.choices["collect"]
    collect.add_argument("--out", required=True, help="a new, empty folder")
    collect.add_argument("--since", help="the start date of a first run, YYYY-MM-DD")
    collect.add_argument("--worktree-parent", action="append", default=[], help="a folder that holds worktrees of this repo")
    for name in ("texts", "check", "propose"):
        commands.choices[name].add_argument("--out", required=True, help="the folder of `collect`")
    commands.choices["texts"].add_argument("--answer", action="append", default=[], help="an answer of a first reader")
    commands.choices["check"].add_argument("--batch", required=True, help="the name of the batch of the reader")
    commands.choices["check"].add_argument("--answer", required=True, help="the answer of the reader")
    commands.choices["propose"].add_argument("--problems", required=True, help="the merged problems file")
    for name in ("answer", "replace", "text", "apply", "result"):
        commands.choices[name].add_argument("--id", required=True, help="the id of the proposal")
    answer, replace = commands.choices["answer"], commands.choices["replace"]
    answer.add_argument("--answer", required=True, choices=("accept", "change", "reject"))
    answer.add_argument("--note-file", help="the words of the owner; needed for change")
    replace.add_argument("--text-file", required=True, help="the new text, in the form of its action")
    replace.add_argument("--action", choices=("edit-memory", "new-issue", "comment", "list"))
    replace.add_argument("--target", help="the new target file")
    replace.add_argument("--issue", help="the new issue link")
    commands.choices["text"].add_argument("--to", required=True, help="the file to write")
    result = commands.choices["result"]
    result.add_argument("--result", required=True, choices=("applied", "failed", "listed"))
    result.add_argument("--link", help="the link of the issue or the comment")
    args = parser.parse_args(argv)
    try:
        output = args.function(args)
    except Refusal as refusal:
        print(refusal, file=sys.stderr)
        return 2
    print(json.dumps(output))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
