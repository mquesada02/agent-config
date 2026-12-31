#!/usr/bin/env python3
"""Write grader for a `/testing write` run (the report contract of write.md).

Usage: grade_testing_write.py REPORT [--repo DIR] [--expect FILE] [--before DIR]

REPORT is a path, or - for stdin. The report checks always run: title, result line, notes,
sections, tables, Command and Run result lines, group runs, counts, Found bugs, Kept failing,
Proposed large tests, and the empty-scope and failed-intake forms.
--repo and --expect are given together. They add the repo checks on the folder after the run.
--before is the fixture repo as it was before the run. It is needed when --expect holds the key
product or existing.
--expect is a JSON object. The key tests (a list of the written test files, relative to the repo)
is required. The other keys are optional, and an absent key means no check:
  product          product files that must equal the same file under --before
  existing         test files that existed before: each non-blank line of the --before copy must
                   appear in the written file, in the same order
  grouped          an object from a test file path to true or false (a recorded group selects the
                   file and its Group cells name one, or its Group cells are none). For a `.rs`
                   file a `--test <target>` flag selects the files of that target, and a group
                   with a crate flag, a doc flag, an unreadable selector or a name filter selects none)
  fallback         none, detected or error
  error_line       the line number that the Rules file error line must name (needed with error)
  result           an object from a test file path to the expected run result word
                   (pass, fail or not run)
  bugs             test names that must be in Found bugs with a Source (an empty list means no
                   Found bugs section may exist)
  command_contains a string that the Command line of every File section must hold
  test_size        an object from the path of a contract test to its size, medium (the default) or large
Output: one line "FAIL <check>: <message>" for each failed check, then a last line PASS or FAIL.
Exit code: 0 pass, 1 fail, 2 usage error or unreadable input.
The grader reads the rules file itself with tomllib (imported only for a grouped check that expects a group). For a
grouped check of a Python file, and for a group of an added kind with no `root` key, it also runs intake.py, which
gives the root of that language. It loads intake.py as a module for the
reason of a group run and for the tool of a group of an added kind.
"""
import argparse
import fnmatch
import functools
import importlib.util
import json
import os
import posixpath
import re
import shlex
import subprocess
import sys

TITLE = re.compile(r"^# testing write: (\S.*)$")
RESULT = re.compile(
    r"^\*\*Result: ([0-9]{1,9}) files, ([0-9]{1,9}) pass, ([0-9]{1,9}) fail, "
    r"([0-9]{1,9}) not run, ([0-9]{1,9}) bugs\.\*\*$"
)
EMPTY_SCOPE = "No product file in scope. Name the files to test."
FAILED_INTAKE = re.compile(r"^Intake failed: \S.*\.$")
INVALID_SETTINGS = re.compile(r"^Invalid settings, ignored: .+ \(.+\)\.$")
# The note lines in report order: the fallback, invalid settings, No group, Not written, Missing for
# large tests and Stop failed lines.
NOTE_ORDER = "aibcms"
NOTE_NAMES = {"a": "fallback", "i": "invalid settings", "b": "No group", "m": "Missing for large tests"}
ADDED_KINDS = ("e2e-browser", "e2e-service", "contract", "load")
ADDED = "|".join(ADDED_KINDS)
NO_GROUP = re.compile(
    r"^No group: (rust|typescript|python|general)(?:, (?:rust|typescript|python|general))*\. "
    r"Tests are placed at the named, pattern or derived path\.$"
)
NOT_WRITTEN = re.compile(
    r"^Not written: (\S+) \((no test location is known|no test point|"
    r"no test case has a source for its expected value|"
    rf"no tool for kind (?:{ADDED})|tool \S+ is not covered|no group for kind (?:{ADDED})|"
    rf"no group of kind (?:{ADDED}) selects \S+|the tool does not collect \S+|"
    r"(?:the default command|group .+) would also run it)\)\.$"
)
# The Not written reasons that need the Missing for large tests line. The group captures the kind, if named.
NEEDS_MISSING = re.compile(
    rf"^(?:no tool for kind|no group for kind|no group of kind) ({ADDED})\b|would also run it$"
)
MISSING = re.compile(rf"^Missing for large tests: ({ADDED})\. Run /testing setup\.$")
STOP_FAILED = re.compile(r"^Stop failed for group (.+?): .+ \(.+\)\.$")
# The not run reasons of a test of an added kind. A reason that starts like one of them must have its form.
SERVICE_REASON = re.compile(r"start failed: .+|service not ready after \d+ s|no start command for group .+")
# The not run reasons of the target gate, of a load run and of a Schemathesis run.
TARGET_REASON = re.compile(r"remote target|target unknown")
LOAD_REASON = re.compile(rf"no CPU limit available|{TARGET_REASON.pattern}")
# The fail form of a group run: an exit code that is not 0.
GROUP_FAIL = re.compile(r"exit code -?[1-9]\d*")
# The not run reason that only a Schemathesis run has.
NO_OPERATION = "no operation tested"
ADDED_REASON_STARTS = (
    "start failed", "service not ready", "no start command", "no CPU limit", "remote target", "target unknown",
    NO_OPERATION,
)
FALLBACK_PREFIXES = ("Detected for this run: ", "Rules file error: ")
FILE_COLUMNS = ["Test", "Point", "Kind", "Size", "Group", "Reason"]
BUG_COLUMNS = ["File", "Test", "Where", "Expected", "Source"]
KEPT_COLUMNS = ["File", "Test", "Reason"]
PROPOSED_COLUMNS = ["Kind", "Reason", "Command"]
KINDS = ("unit", "integration", "property", "snapshot") + ADDED_KINDS
SIZES = ("small", "medium", "large")
PLACE = re.compile(r"\S+:\d+")
RUN_RESULT = re.compile(r"^Run result: (pass|fail \((.+)\)|not run \((.+)\))$")
EXISTING = " (existing)"
EXPECT_KEYS = {
    "tests", "product", "existing", "grouped", "fallback", "error_line", "result", "bugs",
    "command_contains", "test_size",
}
SETUP_MENTION = "/testing setup"
RULES_FILE = os.path.join("docs", "agents", "testing.md")
LANGUAGES = {
    ".rs": "rust", ".ts": "typescript", ".tsx": "typescript", ".js": "typescript",
    ".mjs": "typescript", ".cjs": "typescript", ".py": "python",
}
NAME_FLAGS = (
    "-t", "-k", "-g", "-p", "--grep", "--filter", "--test-name-pattern", "--testNamePattern",
    "--package", "--project", "--exact", "--skip",
)
RUST_UNREADABLE = (
    "--lib", "--bin", "--bins", "--tests", "--example", "--examples", "--bench", "--benches", "--all-targets",
    "-E", "--filterset", "--exclude", "--skip", "--exact",
)
# The values of --run-ignored with which the command still runs the tests that are not ignored.
RUN_IGNORED = ("default", "all")
RUST_VALUE_FLAGS = (
    "-j", "--test-threads", "-P", "--profile", "-F", "--features", "--retries", "--target", "--manifest-path",
    "--status-level", "--message-format", "--cargo-profile", "--flaky-result", "--run-ignored",
)
SEPARATOR_CELL = re.compile(r"^:?-+:?$")
ASSERTION = re.compile(r"\b((debug_)?assert(_\w+)?|expect|should)\s*[(.!]|\bt\.(Error|Errorf|Fatal|Fatalf)\(", re.IGNORECASE)
COMMENT = re.compile(r"/\*.*?\*/|//[^\n]*", re.DOTALL)
# A plain Python test asserts with a statement, a unittest method or a pytest call.
PYTHON_ASSERTION = re.compile(
    r"(?:^|[:;])[ \t]*assert\b|\bself\.assert\w+\(|\bpytest\.(?:raises|warns|fail)\(|\.assert_\w+\(|"
    r"\bexpect\(.*\)\.(?:not_)?to_\w+\(",
    re.MULTILINE,
)
# A k6 script asserts with a check or a threshold.
K6_IMPORT = re.compile(r"""(?:from\s+|require\()['"]k6(?:/[\w-]+)*['"]""")
K6_ASSERTION = re.compile(r"\bcheck\s*\(|\bthresholds\s*:")
PYTHON_STRING_OR_COMMENT = re.compile(
    r"""("{3}|'{3})(?:\\.|(?!\1).)*?\1|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|#[^\n]*""", re.DOTALL
)


class Usage(Exception):
    pass


def split_row(line):
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def parse_table(body):
    """(header cells, data rows) of the first table in a list of lines."""
    header, rows = None, []
    for line in body:
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = split_row(stripped)
        if header is None:
            header = cells
        elif not all(SEPARATOR_CELL.match(cell) for cell in cells):
            rows.append(cells)
    return header, rows


def stray_lines(body, where, fail, prefixes=("|", "Command:", "Run result:")):
    """Fail for each non-blank line of a section body that is not a table row or a line of its contract."""
    for line in body:
        if line.strip() and not line.strip().startswith(prefixes):
            fail("sections", f"{where}unknown line {line.strip()!r}")


def check_report(text):
    """(failures, model). The model holds what the repo checks need from the report."""
    lines = text.splitlines()
    failures = []

    def fail(check, message):
        failures.append(f"FAIL {check}: {message}")

    model = {"files": {}, "bugs": [], "kept": [], "lines": lines}
    first = next((i for i, line in enumerate(lines) if line.strip()), None)
    title = TITLE.match(lines[first].strip()) if first is not None else None
    if title is None:
        fail("title", "the first line is not like # testing write: <scope>")
        scope = None
    else:
        scope = [] if title.group(1) == "none" else title.group(1).split(", ")
    result_at = next((i for i, line in enumerate(lines) if RESULT.match(line.strip())), None)
    counts = None
    if result_at is None:
        fail("result", "no line like **Result: N files, N pass, N fail, N not run, N bugs.**")
    else:
        counts = [int(n) for n in RESULT.match(lines[result_at].strip()).groups()]
        if first is not None and result_at < first:
            fail("result", "the Result line is before the title")

    headings = [(i, line.strip()) for i, line in enumerate(lines) if line.strip().startswith("## ")]
    first_heading = headings[0][0] if headings else len(lines)
    start = (result_at + 1) if result_at is not None else 0

    # notes
    notes = []
    if any(line.strip().startswith("Invalid settings, ignored: ") for line in lines[:start]):
        fail("notes", "the invalid settings line is before the Result line")
    for i in range(start, first_heading):
        stripped = lines[i].strip()
        if not stripped:
            continue
        if stripped == EMPTY_SCOPE or FAILED_INTAKE.match(stripped):
            notes.append(("form", stripped))
        elif stripped.startswith(FALLBACK_PREFIXES):
            notes.append(("a", stripped))
        elif INVALID_SETTINGS.match(stripped):
            notes.append(("i", stripped))
        elif NO_GROUP.match(stripped):
            notes.append(("b", stripped))
        elif NOT_WRITTEN.match(stripped):
            notes.append(("c", stripped))
        elif MISSING.match(stripped):
            notes.append(("m", stripped))
        elif STOP_FAILED.match(stripped):
            notes.append(("s", stripped))
        else:
            fail("notes", f"unknown line between the Result line and the first section: {stripped!r}")
    names = [name for name, _ in notes]
    for name, label in NOTE_NAMES.items():
        if names.count(name) > 1:
            fail("notes", f"the {label} line appears more than once")
    order = [NOTE_ORDER.index(name) for name in names if name != "form"]
    if order != sorted(order):
        fail("notes", "the note lines are not in the order fallback, invalid settings, No group, Not written, "
                      "Missing for large tests, Stop failed")
    not_written = [NOT_WRITTEN.match(line).group(1) for name, line in notes if name == "c"]
    for path in dict.fromkeys(not_written):
        if not_written.count(path) > 1:
            fail("notes", f"Not written appears more than once for {path}")
    for path in not_written:
        if scope is not None and path not in scope:
            fail("notes", f"Not written names {path}, which is not in the title scope")
    stopped = [STOP_FAILED.match(line).group(1) for name, line in notes if name == "s"]
    if len(set(stopped)) != len(stopped):
        fail("notes", "the Stop failed line appears more than once for one group")
    needs = [found for found in (NEEDS_MISSING.search(NOT_WRITTEN.match(line).group(2))
                                 for name, line in notes if name == "c") if found]
    missing = [MISSING.match(line).group(1) for name, line in notes if name == "m"]
    if needs and not missing:
        fail("notes", "a Not written reason needs the Missing for large tests line")
    if missing and not needs:
        fail("notes", "no Not written reason asks for the Missing for large tests line")
    named_kinds = {found.group(1) for found in needs if found.group(1)}
    if missing and named_kinds and named_kinds != {missing[0]}:
        fail("notes", f"the Missing for large tests line names {missing[0]}, not {', '.join(sorted(named_kinds))}")
    forms = [line for name, line in notes if name == "form"]
    if scope is not None and not scope:
        if len(forms) != 1 or len(notes) != 1:
            fail("forms", "the scope none needs exactly one line: the empty-scope line or the Intake failed line")
        if headings:
            fail("forms", "an empty-scope or failed-intake report has no section")
        if counts is not None and any(counts):
            fail("forms", "an empty-scope or failed-intake report has all zero counts")
        return failures, model
    if forms and scope is not None:
        fail("forms", "the empty-scope and failed-intake lines need the scope none")

    # the one mention of the setup command, beside the Missing for large tests line and the Command cells of the proposals
    mentions = without_exceptions(lines)
    for index, line in enumerate(mentions):
        if SETUP_MENTION in line and not line.strip().startswith(FALLBACK_PREFIXES):
            fail("notes", f"line {index + 1} mentions {SETUP_MENTION}, which only the fallback line may")
    if sum(line.count(SETUP_MENTION) for line in mentions) > 1:
        fail("notes", f"{SETUP_MENTION} is mentioned more than once")

    # sections
    file_sections, run_sections, bug_at, kept_at, proposed_at, ranks = [], [], None, None, None, []
    for position, (i, heading) in enumerate(headings):
        end = headings[position + 1][0] if position + 1 < len(headings) else len(lines)
        body = lines[i + 1:end]
        if heading.startswith("## File: ") and len(heading) > len("## File: "):
            file_sections.append((heading[len("## File: "):].strip(), body))
            ranks.append(0)
        elif heading.startswith("## Group run: ") and len(heading) > len("## Group run: "):
            run_sections.append((heading[len("## Group run: "):].strip(), body))
            ranks.append(1)
        elif heading == "## Proposed large tests":
            if proposed_at is not None:
                fail("sections", "## Proposed large tests appears twice")
            proposed_at = body
            ranks.append(4)
        elif heading == "## Found bugs":
            if bug_at is not None:
                fail("sections", "## Found bugs appears twice")
            bug_at = body
            ranks.append(2)
        elif heading == "## Kept failing":
            if kept_at is not None:
                fail("sections", "## Kept failing appears twice")
            kept_at = body
            ranks.append(3)
        else:
            fail("sections", f"unknown section: {heading}")
    if ranks != sorted(ranks):
        fail("sections", "the sections are not in the order File sections, Group runs, Found bugs, Kept failing, "
                         "Proposed large tests")
    paths = [path for path, _ in file_sections]
    if len(set(paths)) != len(paths):
        fail("sections", "a ## File: section appears twice for the same path")
    if len({name for name, _ in run_sections}) != len(run_sections):
        fail("sections", "a ## Group run: section appears twice for the same group")
    if scope and file_sections and len(set(not_written)) >= len(scope):
        fail("notes", "every product file is not written, so the report has no file section")

    # file sections
    for path, body in file_sections:
        stray_lines(body, f"{path}: ", fail)
        header, rows = parse_table(body)
        if header != FILE_COLUMNS:
            fail("tables", f"{path}: the table columns are not {FILE_COLUMNS}")
        if not rows:
            fail("tables", f"{path}: the table has no row")
        for cells in rows:
            if len(cells) != len(FILE_COLUMNS):
                fail("tables", f"{path}: a row has {len(cells)} cells, not {len(FILE_COLUMNS)}")
                continue
            if cells[2] not in KINDS:
                fail("tables", f"{path}: the Kind cell {cells[2]!r} is not one of {', '.join(KINDS)}")
            if cells[3] not in SIZES:
                fail("tables", f"{path}: the Size cell {cells[3]!r} is not one of {', '.join(SIZES)}")
        commands, match, word = run_lines(path, body, fail)
        held = [n.strip() for n in (match.group(2) or "").split(", ") if n.strip()] if match else []
        new_names = [c[0] for c in rows if c]
        for name in held:
            if name.endswith(EXISTING) and name[:-len(EXISTING)] in new_names:
                fail("run result", f"{path}: {name!r} has the suffix {EXISTING.strip()!r} but is a new test")
            elif not (name in new_names or name.endswith(EXISTING) or name == path or re.fullmatch(r"(exit code )?-?\d+", name)):
                fail("run result", f"{path}: the fail result names {name!r}, which is no row, existing test or file path")
        check_added(path, rows, commands, word, match.group(3) if match else None, fail)
        model["files"][path] = {
            "rows": rows,
            "command": commands[0][len("Command:"):].strip() if len(commands) == 1 else None,
            "word": word,
            "held": held,
        }

    runs = []
    for name, body in run_sections:
        stray_lines(body, f"{name}: ", fail, prefixes=("Command:", "Run result:"))
        commands, match, word = run_lines(name, body, fail)
        check_group_run(name, commands, match, fail)
        runs.append(word)

    added = {cells[2] for entry in model["files"].values() for cells in entry["rows"]
             if len(cells) == len(FILE_COLUMNS) and cells[2] in ADDED_KINDS}
    if added and (len(added) > 1 or any(added_kind(entry["rows"]) is None for entry in model["files"].values())):
        fail("tables", "a report with a test of an added kind holds tests of that one kind only")
    if run_sections:
        # Only the contract tools have no test file, so a report with a group run is a contract run.
        if any(added_kind(entry["rows"]) != "contract" for entry in model["files"].values()):
            fail("tables", "a report with a group run holds contract tests only")
        added = added | {"contract"}
    # A run has one added kind, so the Missing line names it also for a reason that holds no kind.
    if missing and added and added != {missing[0]}:
        fail("notes", f"the Missing for large tests line names {missing[0]}, not the kind of the file sections")

    if proposed_at is not None:
        # A run with a named kind can write no file. Its kind is then read from its group runs, its Missing line
        # or a Not written reason that names it. When none of these holds a kind, no kind is checked.
        check_proposed(proposed_at, added | named_kinds | set(missing), fail)

    # Found bugs and Kept failing
    bug_rows, kept_rows = [], []
    stray_lines(bug_at or [], "Found bugs: ", fail, prefixes=("|",))
    stray_lines(kept_at or [], "Kept failing: ", fail, prefixes=("|",))
    if bug_at is not None:
        header, bug_rows = parse_table(bug_at)
        if header != BUG_COLUMNS:
            fail("found bugs", f"the table columns are not {BUG_COLUMNS}")
        if not bug_rows:
            fail("found bugs", "the section has no row")
    if kept_at is not None:
        header, kept_rows = parse_table(kept_at)
        if header != KEPT_COLUMNS:
            fail("kept failing", f"the table columns are not {KEPT_COLUMNS}")
        if not kept_rows:
            fail("kept failing", "the section has no row")
    for cells in bug_rows:
        if len(cells) != len(BUG_COLUMNS):
            fail("found bugs", f"a row has {len(cells)} cells, not {len(BUG_COLUMNS)}")
            continue
        file, test, where, _expected, source = cells
        model["bugs"].append({"file": file, "test": test, "source": source})
        if not PLACE.search(where):
            fail("found bugs", f"{test}: the Where cell {where!r} has no <path>:<line> place")
        if not source:
            fail("found bugs", f"{test}: the Source cell is empty")
        entry = model["files"].get(file)
        if entry is None:
            fail("found bugs", f"{test}: the File cell {file!r} is not a ## File: section")
        elif test not in [c[0] for c in entry["rows"] if c]:
            fail("found bugs", f"{test}: not a row of the table of {file}")
        elif test not in entry["held"]:
            fail("found bugs", f"{test}: not named in the fail result of {file}")
    for cells in kept_rows:
        if len(cells) != len(KEPT_COLUMNS):
            fail("kept failing", f"a row has {len(cells)} cells, not {len(KEPT_COLUMNS)}")
            continue
        file, test, _reason = cells
        model["kept"].append({"file": file, "test": test})
        entry = model["files"].get(file)
        if entry is None:
            fail("kept failing", f"{test}: the File cell {file!r} is not a ## File: section")
        elif test == "(file)":
            if file not in entry["held"]:
                fail("kept failing", f"(file): {file} is not named in the fail result of {file}")
        elif test not in [c[0] for c in entry["rows"] if c]:
            fail("kept failing", f"{test}: not a row of the table of {file}")
        elif test not in entry["held"]:
            fail("kept failing", f"{test}: not named in the fail result of {file}")

    for file, test in sorted({(b["file"], b["test"]) for b in model["bugs"]} & {(k["file"], k["test"]) for k in model["kept"]}):
        fail("kept failing", f"{test}: in both Found bugs and Kept failing for {file}")

    # No group line: present exactly when a row has Group none
    none_languages = {
        LANGUAGES.get(os.path.splitext(path)[1], "general") for path, entry in model["files"].items()
        if any(len(c) == len(FILE_COLUMNS) and c[4] == "none" for c in entry["rows"])
    }
    any_none = bool(none_languages)
    if any_none and "b" not in names:
        fail("notes", "a test has Group none, but the report has no No group line")
    if not any_none and "b" in names:
        fail("notes", "the report has a No group line, but no test has Group none")
    no_group = next((line for name, line in notes if name == "b"), None)
    if any_none and no_group is not None and NO_GROUP.match(no_group):
        named = set(no_group[len("No group: "):].split(". ")[0].split(", "))
        if named != none_languages:
            fail("notes", f"the No group line names {sorted(named)}, the tests with Group none are in {sorted(none_languages)}")

    # counts
    if counts is not None:
        words = [entry["word"] for entry in model["files"].values()] + runs
        expected = [len(words), words.count("pass"), words.count("fail"), words.count("not run"), len(bug_rows)]
        labels = ["files", "pass", "fail", "not run", "bugs"]
        for label, want, have in zip(labels, expected, counts):
            if want != have:
                fail("counts", f"{label}: the report holds {want}, the Result line says {have}")
    return failures, model


def without_exceptions(lines):
    """The lines with the two exceptions of the setup rule blanked: the Missing for large tests line and the
    Command cells of the proposals."""
    out, proposing = [], False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("## "):
            proposing = stripped == "## Proposed large tests"
        if MISSING.match(stripped):
            line = ""
        elif proposing and stripped.startswith("|"):
            line = "|".join(split_row(stripped)[:-1])
        out.append(line)
    return out


def run_lines(where, body, fail):
    """(Command lines, Run result match, result word) of a File or Group run section."""
    commands = [line.strip() for line in body if line.strip().startswith("Command:")]
    results = [line.strip() for line in body if line.strip().startswith("Run result:")]
    if len(commands) != 1 or commands[0] == "Command:":
        fail("command", f"{where}: needs exactly one Command: <command> line, found {len(commands)}")
    if len(results) != 1:
        fail("run result", f"{where}: needs exactly one Run result line, found {len(results)}")
    match = RUN_RESULT.match(results[0]) if len(results) == 1 else None
    if len(results) == 1 and match is None:
        fail("run result", f"{where}: the Run result line {results[0]!r} has no valid form")
    word = None
    if match:
        word = "pass" if match.group(1) == "pass" else ("fail" if match.group(2) else "not run")
    if len(commands) == 1 and commands[0] == "Command: none" and word in ("pass", "fail"):
        fail("command", f"{where}: Command: none needs Run result: not run, found {word}")
    return commands, match, word


def check_group_run(name, commands, match, fail):
    """The checks of one Group run section beyond the lines that a File section also holds."""
    command = commands[0][len("Command:"):].strip() if len(commands) == 1 else ""
    if command.startswith("`"):
        fail("command", f"{name}: the Command line holds the command with no backticks")
    if match is None:
        return
    failed, reason = match.group(2), match.group(3)
    if command == "none" and reason is None:
        return
    if failed and not GROUP_FAIL.fullmatch(failed):
        fail("run result", f"{name}: a failed group run is fail (exit code <n>), not fail ({failed})")
    if not (reason and reason.startswith(ADDED_REASON_STARTS)):
        return
    if "oasdiff" in group_tools(command):
        fail("run result", f"{name}: an oasdiff run has no service, target or operation, so not {reason!r}")
    elif not (reason == NO_OPERATION or TARGET_REASON.fullmatch(reason) or SERVICE_REASON.fullmatch(reason)):
        fail("run result", f"{name}: the reason {reason!r} has no valid form for a group run")
    elif reason.startswith("no start command") and reason != f"no start command for group {name}":
        fail("run result", f"{name}: the reason {reason!r} names another group")


def check_proposed(body, run_kinds, fail):
    """The section Proposed large tests. run_kinds holds the added kind of the run, which gets no proposal."""
    stray_lines(body, "Proposed large tests: ", fail, prefixes=("|",))
    header, rows = parse_table(body)
    if header != PROPOSED_COLUMNS:
        fail("proposals", f"the table columns are not {PROPOSED_COLUMNS}")
    if not rows:
        fail("proposals", "the section has no row")
    seen = []
    for cells in rows:
        if len(cells) != len(PROPOSED_COLUMNS):
            fail("proposals", f"a row has {len(cells)} cells, not {len(PROPOSED_COLUMNS)}")
            continue
        kind, reason, command = cells
        if any("`" in cell for cell in cells):
            fail("proposals", f"{kind}: the cells hold plain text, with no backticks")
        if kind not in ADDED_KINDS:
            fail("proposals", f"the Kind cell {kind!r} is not one of {', '.join(ADDED_KINDS)}")
            continue
        if kind in seen:
            fail("proposals", f"the kind {kind} has two rows")
        seen.append(kind)
        if kind in run_kinds:
            fail("proposals", f"the run creates {kind} tests, so it proposes none")
        if not reason:
            fail("proposals", f"{kind}: the Reason cell is empty")
        # The files are paths, so a comma, a backtick or a second command is not part of them.
        path = r"(?!/testing(?: |$))[^\s,`]+"
        write = rf"/testing write {kind} {path}(?: {path})*"
        forms = rf"(?:/testing setup, then )?{write}|none \(tool \S+ is not covered\)"
        if not re.fullmatch(forms, command):
            fail("proposals", f"{kind}: the Command cell {command!r} has none of the three forms")


def added_kind(rows):
    """The added kind of the rows of one file section, or None."""
    kinds = {cells[2] for cells in rows if len(cells) == len(FILE_COLUMNS)}
    return next(iter(kinds)) if len(kinds) == 1 and kinds <= set(ADDED_KINDS) else None


def check_added(path, rows, commands, word, reason, fail):
    """The checks of one file section that depend on its kind: cells, not run reason and Command line."""
    rows = [cells for cells in rows if len(cells) == len(FILE_COLUMNS)]
    command = commands[0][len("Command:"):].strip() if len(commands) == 1 else ""
    if command.startswith("`"):
        fail("command", f"{path}: the Command line holds the command with no backticks")
    kind = added_kind(rows)
    if kind is None:
        if reason and reason.startswith(ADDED_REASON_STARTS):
            fail("run result", f"{path}: the reason {reason!r} is only for a test of an added kind")
        return
    for cells in rows:
        sizes = ("medium", "large") if kind == "contract" else ("large",)
        if cells[3] not in sizes:
            fail("tables", f"{path}: the Size cell of a {kind} test is {' or '.join(sizes)}")
        if cells[4] == "none":
            fail("tables", f"{path}: a {kind} test has a group, not none")
    if kind == "load" and (len(rows) != 1 or rows[0][0] != posixpath.basename(path)):
        fail("tables", f"{path}: a k6 script is one test case, named by its file name")
    if reason and reason.startswith(ADDED_REASON_STARTS):
        if not (SERVICE_REASON.fullmatch(reason) or (kind == "load" and LOAD_REASON.fullmatch(reason))):
            fail("run result", f"{path}: the reason {reason!r} has no valid form for a {kind} test")
    ran = word in ("pass", "fail")
    if (ran or (reason or "").startswith("start failed")) and re.search(r"\bplaywright test\b", command):
        if "--reporter=list" not in command.split():
            fail("command", f"{path}: a Playwright run holds --reporter=list")
    if kind == "load" and re.search(r"\bk6 run\b", command):
        scripts = k6_scripts(command_tokens(command) or [])
        if (ran or scripts) and (len(scripts) != 1 or not (path == scripts[0] or path.endswith("/" + scripts[0].removeprefix("./")))):
            fail("command", f"{path}: the Command line of a k6 script names that one script")


def read_report(path):
    if path == "-":
        return sys.stdin.buffer.read().decode("utf-8")
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def load_expect(path, has_before):
    try:
        with open(path, encoding="utf-8") as handle:
            expect = json.load(handle)
    except (OSError, ValueError) as error:
        raise Usage(f"cannot read --expect {path!r}: {error}")
    if not isinstance(expect, dict):
        raise Usage("--expect must be a JSON object")
    unknown = sorted(set(expect) - EXPECT_KEYS)
    if unknown:
        raise Usage(f"unknown --expect key: {', '.join(unknown)}")

    def is_list(value):
        return isinstance(value, list) and all(isinstance(item, str) for item in value)

    if not is_list(expect.get("tests")) or not expect["tests"]:
        raise Usage("--expect needs the key tests: a non-empty list of paths")
    for key in ("product", "existing", "bugs"):
        if key in expect and not is_list(expect[key]):
            raise Usage(f"--expect key {key} must be a list of strings")
    if "grouped" in expect and not (
        isinstance(expect["grouped"], dict) and all(isinstance(v, bool) for v in expect["grouped"].values())
    ):
        raise Usage("--expect key grouped must be an object from a path to true or false")
    if "result" in expect and not (
        isinstance(expect["result"], dict)
        and all(v in ("pass", "fail", "not run") for v in expect["result"].values())
    ):
        raise Usage("--expect key result must be an object from a path to pass, fail or not run")
    if "test_size" in expect and not (
        isinstance(expect["test_size"], dict) and all(v in ("medium", "large") for v in expect["test_size"].values())
    ):
        raise Usage("--expect key test_size must be an object from a path to medium or large")
    if "fallback" in expect and expect["fallback"] not in ("none", "detected", "error"):
        raise Usage("--expect key fallback must be none, detected or error")
    if "command_contains" in expect and not isinstance(expect["command_contains"], str):
        raise Usage("--expect key command_contains must be a string")
    if "error_line" in expect and (isinstance(expect["error_line"], bool) or not isinstance(expect["error_line"], int)):
        raise Usage("--expect key error_line must be an integer")
    if expect.get("fallback") == "error" and "error_line" not in expect:
        raise Usage("--expect key fallback error needs the key error_line")
    if ("product" in expect or "existing" in expect) and not has_before:
        raise Usage("--expect keys product and existing need --before")
    return expect


def read_lines(path):
    with open(path, encoding="utf-8-sig") as handle:
        return [line.removesuffix("\r") for line in handle.read().split("\n")]


def toml_groups(repo):
    """The groups of the first toml block of the rules file, or None when it cannot be read."""
    groups = toml_data(repo).get("groups")
    return groups if isinstance(groups, list) else None


def toml_data(repo):
    """The first toml block of the rules file, or an empty table when it cannot be read."""
    try:
        import tomllib
    except ImportError:
        raise Usage("the grouped check needs Python 3.11 or newer (tomllib)")
    try:
        lines = read_lines(os.path.join(repo, RULES_FILE))
    except (OSError, UnicodeDecodeError):
        return {}
    start = next((i for i, line in enumerate(lines) if re.match(r"^```toml(?:\s.*)?$", line)), None)
    if start is None:
        return {}
    end = next((i for i in range(start + 1, len(lines)) if re.match(r"^```\s*$", lines[i])), None)
    if end is None:
        return {}
    try:
        return tomllib.loads("\n".join(lines[start + 1:end]))
    except tomllib.TOMLDecodeError:
        return {}


def rust_group_selects(command, path, ignored=False):
    """Whether a Rust group command selects a file for write (the Write rule of the Rust entry).

    A group selects a file when it has no crate scope, doc flag, unreadable selector or name filter,
    and it has no --test target or one of its targets holds the file. With ignored, the file holds ignored
    test cases, so the command needs a flag that runs them."""
    try:
        tokens = shlex.split(command)
    except ValueError:
        return False
    while tokens and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[0]):
        tokens = tokens[1:]
    if tokens[:1] != ["cargo"]:
        return False
    words = tokens[1:]
    if words[:1] and words[0].startswith("+"):
        words = words[1:]
    if words[:1] == ["nextest"]:
        words = words[2:]
    elif words[:1] == ["test"]:
        words = words[1:]
    else:
        return False
    flat = []
    for token in words:
        if token.startswith("--") and "=" in token:
            flat.extend(token.split("=", 1))
        else:
            flat.append(token)
    targets = []
    runs_ignored = False
    index = 0
    while index < len(flat):
        token = flat[index]
        if token == "--":
            index += 1
        elif token in ("-p", "--package", "--doc") or token in RUST_UNREADABLE:
            return False
        elif token in ("--ignored", "--include-ignored"):
            # --ignored runs only ignored test cases, and write writes none of a present kind.
            if token == "--ignored" and not ignored:
                return False
            runs_ignored = True
            index += 1
        elif token == "--run-ignored":
            value = flat[index + 1] if index + 1 < len(flat) else ""
            if value not in RUN_IGNORED and not (ignored and value == "only"):
                return False
            runs_ignored = runs_ignored or value != "default"
            index += 2
        elif token == "--test":
            if index + 1 < len(flat):
                targets.append(flat[index + 1])
            index += 2
        elif token in RUST_VALUE_FLAGS:
            index += 2
        elif token.startswith("-"):
            index += 1
        else:
            return False
    if ignored and not runs_ignored:
        return False
    return not targets or any(
        re.search(r"(^|/)tests/" + re.escape(target) + r"(\.rs$|/)", path) for target in targets
    )


VITEST_EXEC = (["npx", "vitest"], ["pnpm", "exec", "vitest"], ["yarn", "vitest"], ["bunx", "vitest"])
VITEST_LAUNCHERS = ("npx", "pnpm", "yarn", "bunx", "bun", "npm")
VITEST_SUBCOMMANDS = ("run", "watch", "dev", "related", "list", "bench")
VITEST_FIXED_FLAGS = ("--run", "--silent", "--no-color", "--passWithNoTests", "--no-file-parallelism", "--coverage")
VITEST_FIXED_VALUE_FLAGS = ("--maxWorkers", "--reporter", "--outputFile", "--retry")
VITEST_UPDATE_FLAGS = ("-u", "--update")
VITEST_NAME_FLAGS = ("-t", "--testNamePattern")
VITEST_PROJECT_FLAGS = ("--project", "-p")
VITEST_NO_UPDATE = ("none", "false")


def vitest_launcher_form(command):
    """Whether a command is a launcher followed by the word vitest. The caller calls it only after
    `command_words` found no exec form of the entry, so a match is a launcher form that is not one."""
    tokens = command_tokens(command) or []
    if tokens[:1] and tokens[0] in VITEST_LAUNCHERS:
        rest = [t for t in tokens[1:] if not t.startswith("-") and t not in ("exec", "dlx", "x")]
        return rest[:1] == ["vitest"]
    return False


# What a JavaScript reader returns for a command that it cannot read. It is falsy (no file is selected), and
# added_reads tells it apart from a readable command that selects another file.
UNREADABLE = ""


def vitest_group_selects(command, path):
    """Whether a plain Vitest group command selects a file for write (the write column of the TypeScript entry).

    Returns None when the command has no Vitest launcher word, so the caller keeps the old reading.
    Returns UNREADABLE for a token of the unreadable class and for a wrapper: a shell marker, or a
    launcher form that is not an exec form.
    The write grader cannot read the Vitest config, so a project token narrows nothing."""
    words = command_words(command, VITEST_EXEC)
    if words is None:
        return UNREADABLE if vitest_launcher_form(command) else None
    if has_wrapper_marker(command):
        return UNREADABLE
    flat = flat_tokens(words, VITEST_FIXED_FLAGS)
    subcommand = flat[0] if flat and flat[0] in VITEST_SUBCOMMANDS else None
    if subcommand == "related":
        return UNREADABLE
    operands, directories = [], []
    # A readable token or a command that runs no test selects no file; a later unreadable token still wins.
    no_file = subcommand in ("watch", "dev", "list", "bench") or (subcommand is None and "--run" not in flat)
    index = 1 if subcommand else 0
    while index < len(flat):
        token = flat[index]
        if token == "--":
            index += 1
        elif token == "--dir":
            if index + 1 >= len(flat):
                return False
            directories.append(flat[index + 1])
            index += 2
        elif token in VITEST_UPDATE_FLAGS:
            if index + 1 < len(flat) and flat[index + 1] in VITEST_NO_UPDATE:
                index += 2
            else:
                no_file = True
                index += 1
        elif token in VITEST_NAME_FLAGS:
            no_file = True
            index += 2
        elif token in VITEST_PROJECT_FLAGS or token in VITEST_FIXED_VALUE_FLAGS:
            index += 2
        elif token.split("=", 1)[0] in VITEST_FIXED_FLAGS:
            index += 1
        elif token.startswith("-") or re.search(r":\d+$", token):
            return UNREADABLE
        else:
            operands.append(token[2:] if token.startswith("./") else token)
            index += 1
    below = not directories or any(path_below(directory, path) for directory in directories)
    return not no_file and below and (not operands or any(operand in path for operand in operands))


def path_below(directory, path):
    """Whether a path is the directory or below it (a leading ./ and a trailing / are dropped)."""
    directory = (directory[2:] if directory.startswith("./") else directory).rstrip("/")
    return directory in ("", ".") or path == directory or path.startswith(directory + "/")


JEST_EXEC = (["npx", "jest"], ["pnpm", "exec", "jest"], ["yarn", "jest"], ["bunx", "jest"])
JEST_FIXED_FLAGS = (
    "--ci", "--runInBand", "-i", "--verbose", "--json", "--silent", "--coverage", "--passWithNoTests",
    "--watchman", "--no-watchman", "--cache", "--no-cache", "--runTestsByPath",
)
JEST_FIXED_VALUE_FLAGS = ("--maxWorkers", "-w", "--outputFile", "--reporters")
JEST_UPDATE_MODES = ("-u", "--updateSnapshot", "--updateSnapshot=true")
JEST_NAME_FLAGS = ("-t", "--testNamePattern")


def flat_tokens(words, boolean_flags=()):
    """Split a `--flag=value` word into two tokens; keep every other word, and a `--flag=value` of a boolean flag, whole."""
    flat = []
    for token in words:
        if token.startswith("-") and "=" in token and token.split("=", 1)[0] not in boolean_flags:
            flat.extend(token.split("=", 1))
        else:
            flat.append(token)
    return flat


def command_tokens(command):
    """The shell words of a command (leading NAME=value words dropped), or None when it does not parse."""
    try:
        tokens = shlex.split(command)
    except ValueError:
        return None
    while tokens and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[0]):
        tokens = tokens[1:]
    return tokens


def command_words(command, exec_forms):
    """The words after the exec form of a command (leading NAME=value words dropped), or None."""
    tokens = command_tokens(command)
    if tokens is None:
        return None
    return next((tokens[len(prefix):] for prefix in exec_forms if tokens[:len(prefix)] == prefix), None)


WRAPPER_MARKERS = ("&&", "||", ";", "|", "$(", "`", ">", "<")


def has_wrapper_marker(command):
    """Whether a command holds a shell marker outside quotes (the entry reads such a command as a wrapper)."""
    unquoted = re.sub(r"\"[^\"]*\"|'[^']*'", "", command)
    return any(marker in unquoted for marker in WRAPPER_MARKERS)


def jest_group_selects(command, path):
    """Whether a plain Jest group command selects a file for write (the write column of the TypeScript entry).

    Returns None when the command is not an exec form of Jest, so the caller keeps the old reading.
    Returns UNREADABLE for a token of the unreadable class and for a wrapper (a shell marker outside quotes)."""
    words = command_words(command, JEST_EXEC)
    if words is None:
        return None
    if has_wrapper_marker(command):
        return UNREADABLE
    flat = flat_tokens(words, JEST_FIXED_FLAGS)
    patterns, operands = [], []
    # A readable token or an update mode selects no file; a later unreadable token still wins.
    no_file = any(word in JEST_UPDATE_MODES for word in words)
    by_path = any(token in ("--runTestsByPath", "--runTestsByPath=true") for token in flat)
    index = 0
    while index < len(flat):
        token = flat[index]
        if token == "-u":
            index += 1
        elif token == "--updateSnapshot":  # Bare, or with the value that flat_tokens split off.
            index += 2 if flat[index + 1:index + 2] in (["true"], ["false"]) else 1
        elif token == "--testPathPatterns":
            if index + 1 >= len(flat):
                return False
            patterns.append(flat[index + 1])
            index += 2
        elif token in JEST_FIXED_VALUE_FLAGS:
            index += 2
        elif token in JEST_NAME_FLAGS:
            no_file = True
            index += 2
        elif token == "--selectProjects":  # Its values go up to the next flag.
            no_file = True
            index += 1
            while index < len(flat) and not flat[index].startswith("-"):
                index += 1
        elif token.split("=", 1)[0] in JEST_FIXED_FLAGS:
            index += 1
        elif token.startswith("-"):
            return UNREADABLE
        else:
            operands.append(token)
            index += 1
    selectors = [(pattern, False) for pattern in patterns] + [(operand, by_path) for operand in operands]
    if not selectors:
        return not no_file
    for selector, equal in selectors:
        if equal:
            continue
        if selector.startswith(("^", "/")):
            return UNREADABLE
        try:
            re.compile(selector)
        except re.error:
            return UNREADABLE
    if no_file:
        return False
    for selector, equal in selectors:
        if equal:
            if (selector[2:] if selector.startswith("./") else selector) == path:
                return True
        elif re.search(selector, path):
            return True
    return False


NODE_FIXED_FLAGS = (
    "--test", "--test-force-exit", "--no-warnings", "--experimental-test-coverage",
)
NODE_FIXED_VALUE_FLAGS = (
    "--test-concurrency", "--test-reporter", "--test-reporter-destination", "--test-timeout",
    "--test-isolation", "--import", "--require", "-r", "--env-file",
)
NODE_NAME_FLAGS = ("--test-name-pattern", "--test-skip-pattern")


def glob_regex(pattern):
    """A regular expression for a glob: `**` crosses folders, `*` and `?` do not cross `/`."""
    out, index = "", 0
    while index < len(pattern):
        char = pattern[index]
        if pattern.startswith("**/", index):
            out += "(?:.*/)?"
            index += 3
        elif pattern.startswith("**", index):
            out += ".*"
            index += 2
        elif char == "*":
            out += "[^/]*"
            index += 1
        elif char == "?":
            out += "[^/]"
            index += 1
        else:
            out += re.escape(char)
            index += 1
    return "^" + out + "$"


def node_group_selects(command, path):
    """Whether a plain `node --test` group command selects a file for write (the write column of the TypeScript entry).

    Returns None when the command is not a `node` command, so the caller keeps the old reading.
    A `node` command with no `--test` token is a wrapper (the TypeScript entry says so).
    Returns UNREADABLE for a wrapper and for a token of the unreadable class."""
    words = command_words(command, (["node"],))
    if words is None:
        return None
    if "--test" not in re.split(r"[\s;|&<>`$()]+", command) or has_wrapper_marker(command):
        return UNREADABLE
    flat = flat_tokens(words)
    operands = []
    no_file = False  # A readable token selects no file; a later unreadable token still wins.
    index = 0
    while index < len(flat):
        token = flat[index]
        if token in NODE_FIXED_VALUE_FLAGS:
            index += 2
        elif token in NODE_FIXED_FLAGS:
            index += 1
        elif token == "--test-update-snapshots":
            no_file = True
            index += 1
        elif token in NODE_NAME_FLAGS:
            no_file = True
            index += 2
        elif token.startswith("-"):
            return UNREADABLE
        else:
            operands.append(token)
            index += 1
    if no_file:
        return False
    if not operands:
        return True
    for operand in operands:
        operand = operand[2:] if operand.startswith("./") else operand
        if path_below(operand, path) or re.search(glob_regex(operand), path):
            return True
    return False


PYTEST_FIXED_FLAGS = ("--lf", "--last-failed", "--co", "--collect-only", "-v", "-vv", "--verbose", "-q", "--quiet",
                      "-x", "--exitfirst", "--strict-markers")
PYTEST_FIXED_VALUE_FLAGS = ("-n", "--numprocesses", "--maxfail", "--tb", "-p", "--durations")
UNITTEST_FIXED_FLAGS = ("-v", "-f", "-b")


def python_words(command):
    """The words of a command from `pytest` or `unittest` on, with its runner dropped; None when it does not
    parse."""
    tokens = command_tokens(command)
    if tokens is None:
        return None
    # A program or a runner prefix can have a folder, as in .venv/bin/python or /usr/bin/uv.
    if tokens[1:2] == ["run"] and os.path.basename(tokens[0]) in ("uv", "poetry"):
        tokens = tokens[2:]
    if tokens:
        tokens[0] = os.path.basename(tokens[0])
    if tokens[:1] in (["python"], ["python3"]) and tokens[1:2] == ["-m"]:
        tokens = tokens[2:]
    return tokens


def python_group_selects(command, path, repo):
    """Whether a pytest or unittest group command selects a file for write (the write column of the
    Python entry). Returns None for any other command, so the caller keeps the old reading, and UNREADABLE
    for a command that does not parse, a wrapper or a token that the entry does not read."""
    tokens = python_words(command)
    if tokens is None:
        return UNREADABLE
    if tokens[:1] not in (["pytest"], ["unittest"]):
        return None
    if has_wrapper_marker(command):
        return UNREADABLE
    if tokens[0] == "unittest":
        return unittest_selects(tokens[1:], path, repo)
    flat = flat_tokens(tokens[1:], PYTEST_FIXED_FLAGS)
    operands = []
    no_file = False  # A readable token selects no file; a later unreadable token still wins.
    index = 0
    while index < len(flat):
        token = flat[index]
        if token in PYTEST_FIXED_VALUE_FLAGS:
            index += 2
        elif token in PYTEST_FIXED_FLAGS:
            index += 1
        elif token in ("-k", "-m"):  # One plain name or marker is readable, an expression is not.
            value = flat[index + 1] if index + 1 < len(flat) else ""
            if value in ("and", "or", "not") or re.search(r"[\s()\[\]]", value):
                return UNREADABLE
            no_file = True
            index += 2
        elif token.startswith("-"):
            return UNREADABLE
        else:
            no_file = no_file or "::" in token
            operands.append(token)
            index += 1
    return not no_file and (not operands or any(path_below(operand, path) for operand in operands))


def in_packages(repo, start, path):
    """Whether each folder of a file below the start folder holds __init__.py, as discovery needs."""
    below = posixpath.relpath(path, posixpath.normpath(start)).split("/")[:-1]
    return all(os.path.isfile(os.path.join(repo, start, *below[: n + 1], "__init__.py")) for n in range(len(below)))


def unittest_selects(words, path, repo):
    """The write reading of the words after `unittest`: file or module operands, or discover with a start folder."""
    discover = words[:1] == ["discover"]
    flat = flat_tokens(words[1:] if discover else words)
    operands, start = [], None
    no_file = False  # A readable token selects no file; a later unreadable token still wins.
    index = 0
    while index < len(flat):
        token = flat[index]
        if token in UNITTEST_FIXED_FLAGS:
            index += 1
        elif discover and token in ("-s", "--start-directory") and index + 1 < len(flat):
            start = flat[index + 1]
            index += 2
        elif token == "-k":
            no_file = True
            index += 2
        elif token.startswith("-"):
            return UNREADABLE
        else:
            operands.append(token)
            index += 1
    if no_file:
        return False
    if discover:  # One operand is the start folder. A second one is a pattern, which write does not read.
        if len(operands) > 1 or (operands and start):
            return False
        start = start or (operands[0] if operands else None)
    if discover or not operands:  # A command with no operand runs the default discovery.
        start = start or "."
        return (fnmatch.fnmatch(os.path.basename(path), "test*.py") and path_below(start, path)
                and in_packages(repo, start, path))
    module = path[:-len(".py")].replace("/", ".")
    return any(operand in (path, module) for operand in operands)


def language_root(repo, language):
    """The root of a language, "" for the repo root: a group with no root key runs there."""
    roots = [found["root"] for found in detected_languages(repo) if found["name"] == language]
    return roots[0] if roots and roots[0] != "." else ""


@functools.lru_cache(maxsize=None)
def detected_languages(repo):
    """The languages of a repo. intake.py decides them, so they are read through its command line."""
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "intake.py")
    done = subprocess.run([sys.executable, "-I", script, repo], capture_output=True, text=True, encoding="utf-8")
    try:
        return json.loads(done.stdout)["detected"]["languages"]
    except (ValueError, KeyError, TypeError):
        raise Usage(f"intake.py gave no languages: {done.stderr.strip()}")


def js_selects(command, path):
    """What the first JavaScript reader that knows the command returns, or None when none does."""
    results = (reader(command, path) for reader in (vitest_group_selects, jest_group_selects, node_group_selects))
    return next((selected for selected in results if selected is not None), None)


def k6_scripts(tokens):
    """The script operands of a k6 command."""
    return [t for t in tokens if t.endswith((".js", ".ts")) and "=" not in t]


def selecting_groups(groups, path, repo="."):
    """Names of the recorded groups that select a file. A name filter or a project flag skips a group."""
    language = LANGUAGES.get(os.path.splitext(path)[1])
    names = []
    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("name"), str):
            continue
        if group.get("language") != language or not isinstance(group.get("command"), str):
            continue
        if language == "rust":
            if rust_group_selects(group["command"], path):
                names.append(group["name"])
            continue
        selected = None
        if language == "python":
            root = language_root(repo, "python")
            if root and not path.startswith(root + "/"):
                continue
            inside = path[len(root) + 1:] if root else path
            selected = python_group_selects(group["command"], inside, os.path.join(repo, root))
        if selected is None:
            selected = js_selects(group["command"], path)
        if selected is not None:
            if selected:
                names.append(group["name"])
            continue
        try:
            tokens = shlex.split(group["command"])
        except ValueError:
            continue
        if any(t.split("=", 1)[0] in NAME_FLAGS for t in tokens):
            continue
        operands = [t for t in tokens[1:] if not t.startswith("-") and (("/" in t) or any(c in t for c in "*?["))]
        if not operands:
            names.append(group["name"])
            continue
        for operand in operands:
            operand = operand[2:] if operand.startswith("./") else operand
            if path == operand or path.startswith(operand.rstrip("/") + "/") or fnmatch.fnmatch(path, operand):
                names.append(group["name"])
                break
    return names


RUNNER_PREFIXES = (["npx"], ["pnpm", "exec"], ["yarn"], ["bunx"], ["uv", "run"], ["poetry", "run"],
                   ["python", "-m"], ["python3", "-m"])
# The extensions of the test files that each known tool runs.
TOOL_EXTENSIONS = {
    "pytest": ("py",),
    "unittest": ("py",),
    "cargo": ("rs",),
    **dict.fromkeys(("playwright", "cypress", "vitest", "jest", "node", "k6"), ("js", "ts", "tsx", "jsx", "mjs", "cjs")),
}
SIZE_RANK = {size: rank for rank, size in enumerate(SIZES)}
# The flags of each browser runner that take the next word, and the ones that take none.
BROWSER_VALUE_FLAGS = {
    "playwright": ("--workers", "-j", "--reporter", "--project", "--output"),
    "cypress": ("--reporter", "--reporter-options", "-o", "--project", "--workers"),
}
BROWSER_BOOLEAN_FLAGS = ("-q", "--quiet", "-x", "--silent", "--passWithNoTests", "--pass-with-no-tests")


def tool_of(command):
    """(tool word, words after it) of a command, with the runner prefixes dropped."""
    words = command_tokens(command) or []
    dropped = True
    while dropped:
        words = [os.path.basename(words[0]), *words[1:]] if words else words  # A runner can have a folder.
        dropped = next((prefix for prefix in RUNNER_PREFIXES if words[:len(prefix)] == prefix), None)
        words = words[len(dropped):] if dropped else words
    return (words[0], words[1:]) if words else ("", [])


@functools.cache
def intake_module():
    """intake.py as a module, for its reading of the programs that a command line starts."""
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "intake.py")
    spec = importlib.util.spec_from_file_location("intake", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def group_tools(command):
    """The tools that the simple commands of a group command start."""
    intake = intake_module()
    parts = intake.command_parts(command)
    return {intake.command_tool(words) for words in parts if isinstance(words, list)}


def fits_load(inside, pattern):
    """Whether a path, from the group root, is at the recorded load pattern, else at the default path."""
    if not pattern:
        return re.fullmatch(r"tests/load/[^/]+\.js", inside) is not None
    regex = re.escape(posixpath.normpath(pattern))  # As intake.py reads a recorded pattern.
    for name in ("stem", "ext"):
        regex = regex.replace(re.escape(f"<{name}>"), "[^/]+")
    for name in ("dir", "subdir", "package"):
        regex = regex.replace(re.escape(f"<{name}>") + "/", "(?:.*/)?").replace(re.escape(f"<{name}>"), ".*")
    return re.fullmatch(regex, inside) is not None


def added_reads(command, inside, folder, ignored, load_pattern):
    """Whether a group command selects a test of an added kind: True, False, or None when it cannot be read.
    inside is the path from the folder where the command runs."""
    tool, args = tool_of(command)
    if has_wrapper_marker(command):
        return None
    if tool == "cargo":
        if rust_group_selects(command, inside, ignored):
            return True
        names = {t.split("=", 1)[0] for t in args}
        return None if "--doc" not in names and names.intersection(RUST_UNREADABLE) else False
    flat = flat_tokens(args)
    if tool == "k6":
        if flat[:1] != ["run"]:
            return None
        scripts = k6_scripts(flat[1:])
        if not scripts:
            return fits_load(inside, load_pattern)
        return any(path_below(posixpath.dirname(script), inside) for script in scripts)
    if tool in ("playwright", "cypress"):
        if flat[:1] != ["test" if tool == "playwright" else "run"]:
            return None
        operands, index = [], 1
        while index < len(flat):
            token = flat[index]
            if token in ("--spec", "-s") and tool == "cypress" and index + 1 < len(flat):
                operands.extend(flat[index + 1].split(","))
                index += 2
            elif token in BROWSER_VALUE_FLAGS[tool]:
                index += 2
            elif token in BROWSER_BOOLEAN_FLAGS:
                index += 1
            elif token.startswith("-"):
                return None
            else:
                operands.append(token)
                index += 1
        if tool == "cypress":
            return not operands or any(re.search(glob_regex(o.removeprefix("./")), inside) for o in operands)
        try:
            return not operands or any(re.search(operand, inside) for operand in operands)
        except re.error:
            return None
    selected = python_group_selects(command, inside, folder)
    if selected is None:
        selected = js_selects(command, inside)
    return None if selected == UNREADABLE else selected


def added_group(repo, path, kind, size, languages):
    """The group that write uses for a test of an added kind, or None: the readable group that selects
    the file with the smallest size, then the first one; else the first unreadable group of the kind.
    size is the size of the test. languages holds the languages of the product files, and is empty
    when they are not known."""
    data = toml_data(repo)
    groups = data.get("groups") if isinstance(data.get("groups"), list) else []
    try:
        with open(os.path.join(repo, path), encoding="utf-8") as handle:
            ignored = "#[ignore" in handle.read()
    except (OSError, UnicodeDecodeError):
        ignored = False
    selecting, unreadable = [], []
    for index, group in enumerate(groups):
        if not isinstance(group, dict) or not isinstance(group.get("command"), str):
            continue
        if group.get("kind", kind) != kind or group_tools(group["command"]) & {"schemathesis", "oasdiff"}:
            continue
        language = str(group.get("language"))
        if languages and language not in languages:
            continue
        if kind == "contract" and SIZE_RANK.get(group.get("size"), len(SIZES)) < SIZE_RANK.get(size, 0):
            continue
        root = group.get("root") or language_root(repo, language)
        root = "" if root == "." else root.rstrip("/")
        if root and not path.startswith(root + "/"):
            continue
        inside = path[len(root) + 1:] if root else path
        tool = tool_of(group["command"])[0]
        extensions = TOOL_EXTENSIONS.get(tool)
        if extensions and inside.rsplit(".", 1)[-1] not in extensions:
            continue
        layout = data.get("layout", {}).get(language, {})
        pattern = layout.get("kind_path_patterns", {}).get("load")
        reads = added_reads(group["command"], inside, os.path.join(repo, root), ignored, pattern)
        group_size = group.get("size")
        if reads is True and group_size in SIZE_RANK:
            selecting.append((SIZE_RANK[group_size], index, group))
        elif (reads is None or (reads and group_size not in SIZE_RANK)) and group.get("kind") == kind:
            unreadable.append(group)
    if selecting:
        return min(selecting, key=lambda item: item[:2])[2]
    return unreadable[0] if unreadable else None


def check_repo(repo, before, expect, model):
    failures = []

    def fail(check, message):
        failures.append(f"FAIL {check}: {message}")

    files = model["files"]
    for path in expect["tests"]:
        full = os.path.join(repo, path)
        try:
            with open(full, encoding="utf-8") as handle:
                content = handle.read()
        except (OSError, UnicodeDecodeError):
            fail("tests", f"{path}: the test file does not exist or is not readable")
            continue
        if path.endswith(".py"):
            found = PYTHON_ASSERTION.search(PYTHON_STRING_OR_COMMENT.sub('""', content))
            forms = "assert, pytest.raises, pytest.warns, pytest.fail, self.assert* or mock assertion"
        else:
            code = COMMENT.sub("", content)
            found = ASSERTION.search(code) or (K6_IMPORT.search(code) and K6_ASSERTION.search(code))
            forms = "assert, expect, should, t.Error or t.Fatal, or in a k6 script a check or a threshold"
        if not found:
            fail("tests", f"{path}: the file holds no {forms}")
    for path in expect.get("product", []):
        try:
            with open(os.path.join(repo, path), "rb") as now, open(os.path.join(before, path), "rb") as was:
                same = now.read() == was.read()
        except OSError:
            fail("product", f"{path}: cannot read the file after or before the run")
            continue
        if not same:
            fail("product", f"{path}: the product file changed")
    for path in expect.get("existing", []):
        try:
            was = [line for line in read_lines(os.path.join(before, path)) if line.strip()]
            now = [line for line in read_lines(os.path.join(repo, path)) if line.strip()]
        except (OSError, UnicodeDecodeError):
            fail("existing", f"{path}: cannot read the file after or before the run")
            continue
        position = 0
        for line in was:
            while position < len(now) and now[position] != line:
                position += 1
            if position == len(now):
                fail("existing", f"{path}: the line {line!r} of the file before the run is missing or moved")
                break
            position += 1
    grouped = expect.get("grouped", {})
    if grouped:
        groups = (toml_groups(repo) or []) if any(grouped.values()) else []
        for path, want in grouped.items():
            entry = files.get(path)
            if entry is None:
                fail("grouped", f"{path}: the report has no ## File: section for it")
                continue
            cells = {row[4] for row in entry["rows"] if len(row) == len(FILE_COLUMNS)}
            kind = added_kind(entry["rows"])
            if want and kind:
                sizes = {row[3] for row in entry["rows"] if len(row) == len(FILE_COLUMNS)}
                size = expect.get("test_size", {}).get(path, "medium")
                languages = {LANGUAGES.get(os.path.splitext(source)[1]) for source in expect.get("product", [])}
                group = added_group(repo, path, kind, size, languages - {None})
                if group is None:
                    fail("grouped", f"{path}: no recorded group of the kind {kind} selects it or is unreadable")
                elif cells != {group.get("name")}:
                    fail("grouped", f"{path}: the Group cells {sorted(cells)} are not {group.get('name')!r}")
                elif sizes != {group.get("size")}:
                    fail("grouped", f"{path}: the Size cells {sorted(sizes)} are not the size of the group")
            elif want:
                # A group of an added kind does not count for a file of a present kind.
                present = [g for g in groups if not (isinstance(g, dict) and g.get("kind") in ADDED_KINDS)]
                selecting = selecting_groups(present, path, repo)
                if not selecting:
                    fail("grouped", f"{path}: no recorded group of the rules file selects it")
                elif not cells or not cells <= set(selecting):
                    fail("grouped", f"{path}: the Group cells {sorted(cells)} do not all name a selecting group {selecting}")
            elif cells != {"none"}:
                fail("grouped", f"{path}: the Group cells are {sorted(cells)}, not none")
    for path, want in expect.get("result", {}).items():
        entry = files.get(path)
        if entry is None:
            fail("result", f"{path}: the report has no ## File: section for it")
        elif entry["word"] != want:
            fail("result", f"{path}: the run result is {entry['word']}, not {want}")
    if "bugs" in expect:
        if not expect["bugs"] and model["bugs"]:
            fail("bugs", "the report has a ## Found bugs section, but none is expected")
        for name in expect["bugs"]:
            rows = [bug for bug in model["bugs"] if bug["test"] == name]
            if not rows:
                fail("bugs", f"{name}: not in the ## Found bugs section")
            elif not any(bug["source"] for bug in rows):
                fail("bugs", f"{name}: the Source cell is empty")
    wanted = expect.get("command_contains")
    if wanted is not None:
        for path, entry in files.items():
            if entry["command"] is None or wanted not in entry["command"]:
                fail("command_contains", f"{path}: the Command line does not hold {wanted!r}")
        if not files:
            fail("command_contains", "the report has no File section with a Command line")
    if "fallback" in expect:
        failures.extend(check_fallback(model["lines"], expect))
    return failures


def check_fallback(lines, expect):
    failures = []
    detected = [line for line in lines if line.strip().startswith("Detected for this run: ")]
    errors = [line.strip() for line in lines if line.strip().startswith("Rules file error: ")]
    mentions = sum(line.count(SETUP_MENTION) for line in without_exceptions(lines))
    want = expect["fallback"]

    def fail(message):
        failures.append(f"FAIL fallback: {message}")

    if want == "none":
        if detected or errors:
            fail("the report has a fallback line, but none is expected")
        if mentions:
            fail(f"the report mentions {SETUP_MENTION}, but no fallback is expected")
    elif want == "detected":
        if len(detected) != 1 or errors:
            fail("the report needs exactly one Detected for this run: line and no Rules file error: line")
        if mentions != 1:
            fail(f"the report needs exactly one mention of {SETUP_MENTION}, found {mentions}")
    else:
        if len(errors) != 1 or detected:
            fail("the report needs exactly one Rules file error: line and no Detected for this run: line")
        elif f" (line {expect['error_line']}). " not in errors[0]:
            fail(f"the Rules file error: line does not name ' (line {expect['error_line']}).'")
        if mentions != 1:
            fail(f"the report needs exactly one mention of {SETUP_MENTION}, found {mentions}")
    return failures


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("report")
    parser.add_argument("--repo")
    parser.add_argument("--expect")
    parser.add_argument("--before")
    args = parser.parse_args(argv)
    try:
        if (args.repo is None) != (args.expect is None):
            raise Usage("--repo and --expect are given together")
        if args.before is not None and args.repo is None:
            raise Usage("--before needs --repo and --expect")
        expect = None
        if args.expect is not None:
            expect = load_expect(args.expect, args.before is not None)
            if not os.path.isdir(args.repo):
                raise Usage(f"--repo {args.repo!r} is not a folder")
            if args.before is not None and not os.path.isdir(args.before):
                raise Usage(f"--before {args.before!r} is not a folder")
        try:
            text = read_report(args.report)
        except (OSError, UnicodeDecodeError) as error:
            raise Usage(f"cannot read the report: {error}")
        failures, model = check_report(text)
        if expect is not None:
            failures.extend(check_repo(args.repo, args.before, expect, model))
    except Usage as error:
        print(str(error), file=sys.stderr)
        return 2
    print("\n".join(failures + ["FAIL" if failures else "PASS"]))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
