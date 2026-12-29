"""The events of `collect` (spec #1330, sections 6 and 7): it reads the transcripts of the read sessions, finds the events, gives each
one its minutes and writes the event batches. `postmortem.py` imports this module. The sources that are no transcript come in as
arguments: `postmortem_reviews.py` reads the review rounds, audit records and closed pull requests, and `postmortem_texts.py` scans
the texts for dead links.

An event is one case, but a `dead-link` event has one case per dead target. An event holds its kind (`call-denied`, ...), its place
(session, transcript, row), the text of its label, its minutes as `spans` ({transcript: intervals}, so that one minute of one
transcript can count once) and the rows of its sample. An event whose `spans` is None is not measured. A group is all events of one
kind and label. Each `owner-input` event is its own group.
"""
import collections
import copy
import datetime
import functools
import itertools
import json
import os
import re
import shlex
import sys

HOOKS = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..", "hooks")
AUDIT = os.path.join(HOOKS, "workflow-audit", "audit")
sys.path[:0] = [os.path.join(HOOKS, "redact-secrets"), os.path.join(HOOKS, "bash-reader")]
import bash_reader  # noqa: E402  (the one reader of Bash commands of this repo)
from redact_rules import redact  # noqa: E402  (spec 7.3: the one set of rules)

CLOSING_WORDS = frozenset(("}", "fi", "done", "esac"))
REDIRECTION_PAIRS = re.compile(r"&&|\|\||\|&|&>>?|[<>]&|>\|")  # the separators `&&`, `||` and `|&` are read, so that they stay
QUOTED_SIGNS = str.maketrans("<>", "\ue000\ue001")  # a quoted `<` or `>` is no redirection
PLAIN_SIGNS = str.maketrans("\ue000\ue001", "<>")
QUOTED_PARTS = re.compile(r"\\.|\$\(|`", re.DOTALL)  # an escape, or the start of a substitution
BACKTICK_END = re.compile(r"(?:\\.|[^`\\])*`", re.DOTALL)
FALLBACK_CUTS = re.compile(r"&&|\|\||\|&|[;()]|(?<!>)\||(?<![<>])&(?!>)")  # not the `&` or `|` of a redirection
FAILED_LINE = "command-failed"  # the last line that hooks/redact-secrets/redact_pre.py gives a failed Bash call
FAILED_SUFFIX = " || echo " + FAILED_LINE
NO_CALL_DENIED = ("user-rejected", "interrupted", "cancelled")  # spec 6, the row `call-denied`
OWNER_DENIALS = ("user-rejected", "interrupted")  # spec 6, the row `owner-input`
REPEATS = 3
HANDOVER = "Worker handover:"
MAIL_NOTICES = re.compile(r"(?:\s*You have \d+ orchestration messages?\. Run `?(?:orca|orca-ide|orca-dev) orchestration check"
                          r"(?: --(?:run|terminal) [\w-]+)*`?\.)+\s*")
RECOMMENDED = re.compile(r"\(recommended\)", re.IGNORECASE)
COMMAND_ROW_STARTS = ("<command-message>", "<command-name>", "<bash-input>")
INTERRUPTED_START = "[Request interrupted"
LABEL_CHARS = 80
LABEL_PARTS = ((re.compile(r"[^\s'\"=;|&()<>]*/[^\s'\"=;|&()<>]*"), "<path>"),
               (re.compile(r"(?<![0-9A-Za-z])(?=[a-f]*[0-9])[0-9a-f]{7,}(?:-[0-9a-f]+)*(?![0-9A-Za-z])"), "<hash>"),
               (re.compile(r"\d+"), "<n>"))
SAMPLES = 5
CONTEXT_ROWS = 3
ROW_CHARS = 600
BATCH_BYTES = 60 * 1024
TAIL_BYTES = 64 * 1024
TOLERANCE = datetime.timedelta(seconds=5)  # spec 3.6, between an audit record and its call
EARLIEST = datetime.datetime.min.replace(tzinfo=datetime.timezone.utc)  # a from time with which all rows count
PWD = re.compile(r"\$(?:PWD\b|\{PWD\})")
DESCRIPTOR = re.compile(r"(?<![^\s;&|()<>])[0-9]+(?=[<>])")  # in `2>x`, not in `2 >x` or `a2>x`
HOME = re.compile(r"\$(?:HOME\b|\{HOME\})")
ANY_WORKTREE = "*"  # an edit that names no file separates two test runs in every worktree (spec 6.4, B25)
GIT_MOVES = ("pull", "merge", "rebase", "reset", "checkout", "switch", "restore", "cherry-pick", "revert", "am", "apply", "stash")
GIT_SEPARATORS = GIT_MOVES + ("commit",)  # spec 6.4 and B24
# A program that runs the command after its own options, so a `git` step can stand behind it.
WRAPPERS = ("sudo", "timeout", "nice", "nohup", "stdbuf", "ionice", "setsid")
DURATION = re.compile(r"\d+(?:\.\d+)?[smhd]?")
AUDIT_ITEM = re.compile(r"(S\d+|L\d+|XC) (pass|fail)")  # an item line is not indented; an evidence line is
AUDIT_DIGEST = "--- digest ---"  # after it, `audit check` prints free text
DIFF_LISTS = ("changedFiles", "createdFiles", "deletedFiles")
DISCARD_FLAGS = ("--closed-unmerged", "--abandon")
CLEANUP = "worktree-cleanup/cleanup"
NOT_CHECKED = ("tests-failed", "tests-repeated")
SKILL_ROW = "Base directory for this skill:"  # spec 7.5: the row that a slash command adds
SKILL_SOURCES = ("userSettings", "projectSettings")
SHIFT = re.compile(r"\(\((?:(?!\)\)).)*$|^\s*let\s[^;&|]*$")  # an open `((`, or `let`
QUOTED = re.compile(r"""\\.|'[^']*'|"(?:\\.|[^"\\])*\"""")  # an escape, or a string that closes


class Refusal(Exception):
    """The command refuses: the message is the reason."""


def parse_time(value):
    """The aware time of an ISO text, else None."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else None


def iso(moment):
    return moment.astimezone(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


# ---- intervals ----

def merged(spans):
    """The union of (start, end) intervals, in order."""
    found = []
    for start, end in sorted(span for span in spans if span[0] < span[1]):
        if found and start <= found[-1][1]:
            found[-1] = (found[-1][0], max(found[-1][1], end))
        else:
            found.append((start, end))
    return found


def without(spans, cut):
    """The parts of `spans` outside every interval of `cut`."""
    cut, found = merged(cut), []
    for start, end in merged(spans):
        for low, high in cut:
            if high <= start or low >= end:
                continue
            if low > start:
                found.append((start, low))
            start = high
        if start < end:
            found.append((start, end))
    return found


def clipped(spans, start, end):
    return [(max(low, start), min(high, end)) for low, high in spans if max(low, start) < min(high, end)]


def minutes_of(spans):
    return round(sum((end - start).total_seconds() for start, end in spans) / 60, 4)


def minutes_in(spans):
    """The minutes of {transcript path: spans}: one minute of one transcript counts once (spec 6.8)."""
    return round(sum(minutes_of(merged(found)) for found in spans.values()), 4)


# ---- rows ----

class Row:
    def __init__(self, number, data, handover=None):
        self.number, self.data = number, data
        self.handover = handover  # the raw line of a row that holds the handover text (spec 6.11)
        self.time = parse_time(data.get("timestamp"))
        self.type = data.get("type")
        message = data.get("message")
        self.message_id = message.get("id") if isinstance(message, dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        self.blocks = [{"type": "text", "text": content}] if isinstance(content, str) else \
            [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []
        attachment = data.get("attachment")
        self.queued = isinstance(attachment, dict) and attachment.get("type") == "queued_command" and self.type == "attachment"
        self.origin = (attachment if self.queued else data).get("origin")
        self.kind = self.origin.get("kind") if isinstance(self.origin, dict) else None
        self.results = [block for block in self.blocks if block.get("type") == "tool_result"] if self.type == "user" else []
        self.answered = False  # a command row that the model replies to

    @property
    def text(self):
        """The text of an input or of a reply."""
        if self.queued:
            return block_text(self.data["attachment"].get("prompt"))
        return block_text(self.blocks)

    def is_input(self):
        """A user row that no tool wrote."""
        return self.type == "user" and not self.results and self.data.get("isCompactSummary") is not True

    def is_marked(self):
        """An input that says who or what sent it."""
        return self.is_input() and (self.origin is not None or self.data.get("promptSource") is not None)

    def is_command(self):
        """The row of a local command: a slash command or a `!` command."""
        return self.is_input() and self.text.startswith(COMMAND_ROW_STARTS)

    def starts_turn(self):
        return self.answered if self.is_command() else self.is_marked()


def block_text(content):
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "\n".join(block["text"] for block in content
                     if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str))


def load(path):
    """The valid rows of a transcript. An invalid line is counted by the session scan, not here."""
    rows = []
    try:
        with open(path, "rb") as handle:
            for number, line in enumerate(handle, 1):
                try:
                    data = json.loads(line.decode("utf-8"))
                except (ValueError, RecursionError):
                    continue
                if isinstance(data, dict):
                    rows.append(Row(number, data, line.decode("utf-8") if HANDOVER.encode() in line else None))
    except FileNotFoundError:
        return []  # removed since the listing
    except OSError as problem:
        raise Refusal(f"a transcript cannot be read: {path}: {problem}")
    return rows


def last_line(text):
    return text.rstrip().rsplit("\n", 1)[-1]


def file_last_line(path):
    """The last line of an output file, or None when the file is gone."""
    try:
        with open(path, "rb") as handle:
            handle.seek(max(0, handle.seek(0, os.SEEK_END) - TAIL_BYTES))
            return last_line(handle.read().decode("utf-8", "replace"))
    except (FileNotFoundError, NotADirectoryError):
        return None
    except (OSError, ValueError) as problem:
        raise Refusal(f"an output file cannot be read: {path}: {problem}")


# ---- commands ----

def normal_command(command):
    """Spec 6.2."""
    return " ".join(command.split()).removesuffix(FAILED_SUFFIX)


@functools.lru_cache(maxsize=None)
def shell_reader():
    """The audit script, whose Bash splitter the hooks share. Loaded at the first command that needs it."""
    try:
        return bash_reader.load_audit(AUDIT, "postmortem_audit")
    except Exception as problem:
        raise Refusal(f"the audit script cannot be loaded: {AUDIT}: {problem}")


def hidden(audit, prefix):
    """True when a text after `prefix` is inside a comment or a quoted text, so a `<<` there is no heredoc. A substitution inside quotes
    is code again."""
    for kind, start, end, closed in audit._units(prefix, tolerant=True):
        if kind == "comment" and end == len(prefix):
            return True
        if closed:
            continue
        if kind == "paren":
            return hidden(audit, prefix[start + 2:])
        if kind == "backtick":
            return hidden(audit, prefix[start + 1:])
        if kind == "double":
            position = start + 1
            while (position := prefix.find("$(", position)) >= 0:
                try:
                    position = audit._paren_end(prefix, position + 2)
                except ValueError:
                    return hidden(audit, prefix[position + 2:])
        return True
    return False


def without_heredoc_bodies(audit, command, quoting=True):
    """The command without the text of each heredoc: it is data, also when a shell runs it (spec section 12, "heredoc of #1339"). A
    heredoc with no end line stays. With `quoting` False the quotes of the text are not known, so each `<<` counts."""
    return "\n".join(line for _, line in lines_outside_heredocs(audit, command, quoting))


def lines_outside_heredocs(audit, command, quoting=True, open_is_data=False):
    """(index, line) of each line of `without_heredoc_bodies`. With `open_is_data`, a heredoc with no end line goes to the end."""
    lines = command.split("\n")
    kept, index = [], 0
    while index < len(lines):
        line = lines[index]
        kept.append((index, line))
        index += 1
        for operator in audit.HEREDOC_OPERATOR.finditer(line):
            if quoting and hidden(audit, "\n".join([text for _, text in kept[:-1]] + [line[:operator.start()]])):
                continue
            if open_is_data and SHIFT.search(QUOTED.sub("_", line[:operator.start()])):  # a shift inside arithmetic, in a text
                continue
            end_word = operator.group("word").strip("'\"\\")
            end = next((n for n in range(index, len(lines))
                        if (lines[n].lstrip("\t") if operator.group("dash") else lines[n]) == end_word), None)
            if end is None:
                index = len(lines) if open_is_data else index
                break
            index = end + 1
    return kept


class Substituted(list):
    """The words of a command that runs in a substitution of another command, so it is not the command that fails a call."""


def one_word_redirections(audit, text):
    """The text with no unquoted `&` or `|` of a redirection (`>&`, `<&`, `&>`, `&>>`, `>|`), which the splitter reads as a separator.
    Comment text stays. A quoted or escaped `<` or `>` becomes its mark of `QUOTED_SIGNS`, which `commands_in` turns back. Also each
    `$(` and backtick body outside double quotes is read so: the splitter gives those inside double quotes to `quoted_body`."""
    def plain(match):
        token = match.group()
        if token[0] in "<>":
            return token[0]
        return " " + token[1:] if token.startswith("&>") else token

    found, unquoted = [], []
    for kind, start, end, closed in audit._units(text, in_body=True, tolerant=True):
        piece = text[start:end]
        if kind == "char":
            unquoted.append(piece)
            continue
        found.append(REDIRECTION_PAIRS.sub(plain, "".join(unquoted)))
        unquoted = []
        if kind in ("paren", "backtick"):
            size = 2 if kind == "paren" else 1
            closer = piece[-1] if closed else ""
            piece = piece[:size] + one_word_redirections(audit, piece[size:len(piece) - len(closer)]) + closer
        elif kind == "double":
            piece = quoted_signs(audit, piece)
        elif kind in ("single", "escape"):
            piece = piece.translate(QUOTED_SIGNS)
        found.append(piece)
    found.append(REDIRECTION_PAIRS.sub(plain, "".join(unquoted)))
    return "".join(found)


def quoted_signs(audit, piece):
    """A double-quoted text with its signs marked as quoted. The substitutions stay: `quoted_body` reads them."""
    kept, done, position = [], 0, 0
    while found := QUOTED_PARTS.search(piece, position):
        position = found.end()
        try:
            if found.group() == "$(":
                position = audit._paren_end(piece, position)
            elif found.group() == "`":
                position = BACKTICK_END.match(piece, position).end()
            else:
                continue
        except (ValueError, AttributeError):  # not closed: the rest is quoted text
            break
        kept += [piece[done:found.start()].translate(QUOTED_SIGNS), piece[found.start():position]]
        done = position
    return "".join(kept) + piece[done:].translate(QUOTED_SIGNS)


def segments_in(audit, command, naming=False):
    """The words of each command of a text in the order in which they run, also of the script of a `bash -c`, with "(" and ")" around each
    subshell, substitution and script. With `naming`, also the commands that only name other commands (`echo`, `grep`). Raises
    ValueError for a text that cannot be split."""
    # `quoted_body` opens a substitution inside double quotes too. Single-quoted text stays text.
    read = functools.partial(one_word_redirections, audit)
    items = audit.split_command(read(audit._join_as_bash(without_heredoc_bodies(audit, command))), quoted_body=read)
    yield from commands_in(audit, items, naming)


def commands_in(audit, items, naming):
    """`segments_in` of the items of the splitter."""
    index = 0
    while index < len(items):
        segment = items[index]
        if not isinstance(segment, list):
            yield from (char for char in segment if char in "()")
            index += 1
            continue
        start, index = index + 1, audit._next_separator(items, index)
        words = audit._command_words(segment)
        operands = audit._command_words([word for _, word in audit._significant(segment)])  # without the redirections
        # a redirection or a closing word alone is no command
        real = bool(operands) and words[0] not in CLOSING_WORDS
        # a substitution of a command, of a closing word, or of the redirection after a subshell's ")" runs before the command that fails
        closing = bool(words) and words[0] in CLOSING_WORDS
        owned = real or closing or (
            start > 1 and str(items[start - 2]).endswith(")") and not operands)
        for item in commands_in(audit, items[start:index], naming):  # its substitutions run before it
            yield Substituted(item) if owned and isinstance(item, list) else item
        if not real:
            continue
        operands = [word.translate(PLAIN_SIGNS) for word in operands]
        if os.path.basename(operands[0]) in audit.NAMING_ONLY_COMMANDS:  # its words name a script, they run none
            if naming:
                yield operands
            continue
        for position, word in enumerate(operands):
            name, rest = os.path.basename(word), operands[position + 1:]
            script = bash_reader.command_script(audit, rest) if name in audit.SHELLS else None
            if script:
                yield "("
                yield from segments_in(audit, script, naming)
                yield ")"
                break
        else:
            yield operands


def command_segments(command, naming=False):
    """The words of each command of a Bash call, with the bounds of `segments_in`."""
    audit = shell_reader()
    try:
        return list(segments_in(audit, command, naming))
    except ValueError:  # the splitter cannot split the text: cut each line at its operators, so that no call is lost
        lines = (audit._command_words([word for _, word in audit._significant(part.split())])
                 for line in without_heredoc_bodies(audit, command, quoting=False).split("\n") for part in FALLBACK_CUTS.split(line))
        return [words for words in lines if words and (naming or os.path.basename(words[0]) not in audit.NAMING_ONLY_COMMANDS)]


def placed_segments(command, cwd, naming=False):
    """(the words of each command, the folder of the shell there). The folder follows each `cd`, and a `cd` of a subshell ends with it."""
    current, outer = cwd, []
    for words in command_segments(command, naming):
        if words == "(":
            outer.append(current)
        elif words == ")":
            current = outer.pop() if outer else current
        else:
            if words[0] == "cd":
                current = cd_target(current, words)
            yield words, current


def orca_call(audit, words):
    """(subcommand, the words after it) of the first `orca orchestration` call of one segment, if it has one."""
    for index, word in enumerate(words):
        if os.path.basename(word) in audit.ORCA_COMMANDS and words[index + 1:index + 2] == ["orchestration"] and len(words) > index + 2:
            yield words[index + 2], words[index + 3:]
            return


def orchestration_calls(command):
    """(subcommand, the words after it) of each `orca orchestration` call of a command."""
    if "orchestration" not in command:
        return []
    audit = shell_reader()
    return [call for words in command_segments(command) if isinstance(words, list) for call in orca_call(audit, words)]


def option(words, name):
    """The value of `name value` or `name=value`, else None."""
    for index, word in enumerate(words):
        if word == name:
            return words[index + 1] if index + 1 < len(words) else ""
        if word.startswith(name + "="):
            return word[len(name) + 1:]
    return None


def is_wait(command):
    """A call of a worker that waits for its coordinator (spec 6.7, B26, C45)."""
    return any(name == "ask" or (name == "check" and "--wait" in words) for name, words in orchestration_calls(command))


def stops(command):
    """The dispatch id (or None) of each call of the row `worker-stopped`."""
    for name, words in orchestration_calls(command):
        if name in ("worker-stop", "worker-abandon"):
            yield option(words, "--dispatch")
        elif name == "worker-start" and option(words, "--retry-of") is not None:
            yield option(words, "--retry-of")
        elif name == "send" and not (option(words, "--subject") or "").startswith(HANDOVER):  # spec 6.11
            kind = option(words, "--type")
            if kind == "escalation" or (kind == "worker_done" and option(words, "--outcome") == "failed"):
                yield None


def folder_after(current, word, shell=None):
    """The folder that `word` of a `cd` or `git -C` names, from `current`. `$PWD` is the folder of the shell, which is `shell` when
    `current` is another one, and `$HOME` is the home folder. None when the text alone does not say it."""
    shell = shell or current
    if shell is not None:
        word = PWD.sub(lambda _: shell, word)
    word = os.path.expanduser(HOME.sub(lambda _: os.path.expanduser("~"), word))
    if "$" in word or "`" in word or word == "-" or (current is None and not os.path.isabs(word)):
        return None
    return os.path.normpath(os.path.join(current or os.sep, word))


def unwrapped(words):
    """The words from the `git` word on, when only wrappers, their options and their values stand before it (spec 6.4)."""
    if os.path.basename(words[0]) not in WRAPPERS:
        return words
    for index in range(1, len(words)):
        word = words[index]
        if os.path.basename(word) == "git":
            return words[index:]
        if not (word.startswith("-") or word in WRAPPERS or DURATION.fullmatch(word) or words[index - 1].startswith("-")):
            break
    return words


def significant_words(words):
    """The words without the redirections."""
    return [word for _, word in shell_reader()._significant(words)]


def cd_target(current, words):
    """The folder after a `cd` of these words, which hold no redirection. A bare `cd` goes to the home folder."""
    operands = words[1:]
    return folder_after(current, next((word for word in operands if word == "-" or not word.startswith("-")), "~"))


def git_step(words, current):
    """(subcommand, its arguments, the folders that stand for it) when the command is a `git` step, else None (spec 6.4). The folders
    are the one of the shell and the one that the `git -C` options lead to, each from the one before it."""
    words = unwrapped(words)
    if os.path.basename(words[0]) != "git":
        return None
    index, target = 1, None
    while index < len(words) and words[index].startswith("-"):
        if words[index] == "-C" and index + 1 < len(words):
            target = folder_after(target or current, words[index + 1], current)
        index += 2 if words[index] in shell_reader().GIT_VALUE_OPTIONS else 1
    if index == len(words):
        return None
    return words[index], words[index + 1:], [folder for folder in (current, target) if folder]


def git_steps(command, cwd):
    """`git_step` of each `git` command of a Bash call. The shell folder follows each `cd` before the step. A step with no folder
    that the text gives has `cwd` (spec 6.4)."""
    if "git" not in command:
        return []
    steps = (git_step(words, current) for words, current in placed_segments(command, cwd))
    return [(name, arguments, folders or [cwd]) for name, arguments, folders in filter(None, steps)]


def discard_steps(command, cwd, failed):
    """The worktree path of each cleanup call that throws work away, ("reset" or "revert", the folders) of each such `git` step
    (spec 6, the row `work-discarded`) and ("commit", the folders) of each `git commit` step, in the order of the text. In a failed
    call, its last command is the one that failed or did not run, so it threw nothing away; a command that others follow can have run.
    A last `echo` or `printf` is not the command that failed."""
    if "cleanup" not in command and "git" not in command:
        return
    audit = shell_reader()
    segments = list(placed_segments(command, cwd, naming=True))
    if failed:
        last = next((index for index in reversed(range(len(segments))) if not isinstance(segments[index][0], Substituted)
                     and os.path.basename(segments[index][0][0]) not in ("echo", "printf")), None)
        if last is not None:
            del segments[last]
    for words, current in segments:
        if os.path.basename(words[0]) in audit.NAMING_ONLY_COMMANDS:
            continue
        for index, word in enumerate(words):
            rest = words[index + 1:]
            if word.endswith(CLEANUP) and any(flag in rest for flag in DISCARD_FLAGS):
                paths = [item for before, item in zip([""] + rest, rest) if before != "--base" and not item.startswith("-")]
                if paths:
                    yield "cleanup", folder_after(current, paths[0])
                break
        step = git_step(words, current)
        if step is None:
            continue
        name, arguments, folders = step
        if name == "revert" and not {"--abort", "--quit"} & set(arguments):
            yield "revert", folders
        elif name == "reset" and "--hard" in arguments:
            yield "reset", folders
        elif name == "commit":
            yield "commit", folders


def audit_calls(command, cwd):
    """(subcommand, the words after it, the folder of the shell) of each `audit check` and `audit record` call of a command."""
    if "audit" not in command:
        return
    for words, current in placed_segments(command, cwd):
        for index, word in enumerate(words):
            rest = words[index + 2:]
            if (os.path.basename(word) == "audit" and words[index + 1:index + 2] in (["check"], ["record"])
                    and any(item.split("=")[0] == "--worktree" for item in rest)):
                yield words[index + 1], rest, current
                break


def only_and_joins(command):
    """True when only `&&` joins the commands of a Bash call. A new line that follows `&&` joins nothing."""
    audit = shell_reader()
    tokens = shell_tokens(audit._join_as_bash(without_heredoc_bodies(audit, written_command(command))))
    if tokens is None:
        return False
    return all(token == "&&" or (before == "&&" and set(token) == {"\n"})
               for before, token in zip([""] + tokens, tokens) if is_operator(token))


def audit_results(text):
    """(the failed items, "result pass" or "result fail") of each audit call whose output `text` holds (spec 6)."""
    found, items, digest = [], [], False
    for line in text.splitlines():
        line = line.rstrip()
        item = AUDIT_ITEM.fullmatch(line)
        if line == AUDIT_DIGEST:
            digest = True
        elif item:
            digest = False
            if item.group(2) == "fail":
                items.append(item.group(1))
        elif not digest and line in ("result pass", "result fail"):
            found.append((items, line))
            items = []
    return found


def shell_tokens(text):
    """The words and operators of a command text, quotes kept, with each new line as an operator. A file descriptor that touches
    its redirection is left out. None when the text cannot be read."""
    audit = shell_reader()
    # shlex cuts a quote that starts inside a word, so each quoted or escaped text is one plain character while it splits
    marker = next(chr(code) for code in range(0xE000, 0xF900) if chr(code) not in text)
    quoted, parts = [], []
    try:
        for kind, start, end, _ in audit._units(text, in_body=True):
            if kind in ("single", "double", "escape"):
                parts.append(f"{marker}{len(quoted)}{marker}")
                quoted.append(text[start:end])
            else:
                parts.append(text[start:end])
    except (ValueError, RecursionError):  # a unit that is not closed for this scan: shlex gives its own result
        quoted, parts = [], [text]
    lexer = shlex.shlex(DESCRIPTOR.sub("", "".join(parts)), posix=False, punctuation_chars=";&|<>()\n")
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
    try:
        tokens = list(lexer)
    except ValueError:
        return None
    tokens = [re.sub(f"{marker}([0-9]+){marker}", lambda found: quoted[int(found.group(1))], token) for token in tokens]
    # shlex joins adjacent operators, so `&&` at the end of a line comes with its new line
    return [part for token in tokens for part in (re.findall(r"\n|[^\n]+", token) if set(token) <= set(";&|<>()\n") else [token])]


def unquoted(word):
    """The word as bash reads it, with no quotes and escapes."""
    try:
        return shell_reader()._tokens(word)[0]
    except ValueError:
        return word


def written_command(command):
    """The command as the model wrote it: with no suffix of the redaction hook."""
    return command.strip().removesuffix(FAILED_SUFFIX)


def is_operator(token):
    """A token that ends a command. A redirection belongs to its command."""
    return bool(token) and set(token) <= shell_reader().SEPARATOR_CHARS


def test_run(command, cwd, declared):
    """(the folder of the run, or None when the text does not say it; the git steps before the run) when the Bash call is a run of the
    declared test command, else None (spec 6.3)."""
    if "run-declared" not in command and not all(word in command for word in declared.split()):
        return None
    audit = shell_reader()
    tokens = shell_tokens(audit._join_as_bash(without_heredoc_bodies(audit, command)))
    wanted = [token for token in shell_tokens(declared) or () if set(token) != {"\n"}]
    if tokens is None or not wanted:
        return None
    while tokens and set(tokens[-1]) == {"\n"}:
        tokens.pop()
    if tokens[-3:] == ["||", "echo", FAILED_LINE]:
        del tokens[-3:]
    helper = None
    start = max((index + 1 for index, token in enumerate(tokens) if token == "&&"), default=0)
    last = [token for token in tokens[start:] if set(token) != {"\n"}]
    words = significant_words(last)
    if words[-3:-1] == ["run-declared", "--worktree"] and words[-1] == last[-1]:  # nothing may follow the folder
        helper, tokens = unquoted(words[-1]), tokens[:start]
        words = words[:-3]
        if not words or os.path.basename(unquoted(words[-1])) != "audit":
            return None
        if words[:-1] and not (os.path.basename(words[0]).startswith("python") and all(word.startswith("-") for word in words[1:-1])):
            return None
    else:
        index = len(tokens)
        for token in reversed(wanted):
            index -= 1
            while index >= 0 and set(tokens[index]) == {"\n"}:
                index -= 1
            if index < 0 or tokens[index] != token:
                return None
        tokens = tokens[:index]
    while tokens and set(tokens[-1]) == {"\n"}:
        tokens.pop()
    if tokens and tokens[-1] != "&&":
        return None
    current, step = cwd, []
    for token in tokens:
        if token == "&&":
            words = significant_words(step)
            if not words or words[0] not in ("cd", "git") or any(is_operator(word) for word in step):
                return None
            if words[0] == "cd":
                current = cd_target(current, [unquoted(word) for word in words])
            step = []
        elif step or set(token) != {"\n"}:
            step.append(token)
    if step:
        return None
    if helper is not None:
        current = folder_after(current, helper)
    found = git_steps(command, cwd)
    own = 0 if helper is not None else len(git_steps(declared, cwd))  # the git steps of the run itself
    return current, found[:len(found) - own]


def tag(text, name):
    found = re.search(rf"<{name}>\s*(.*?)\s*</{name}>", text)
    return found.group(1) if found else None


# ---- one transcript ----

Call = collections.namedtuple("Call", "row name input")


class Transcript:
    """The rows of one transcript, with its calls, their results and the times that count."""

    def __init__(self, path, from_time, until, main):
        self.path, self.from_time, self.until, self.main, self.worker = path, from_time, until, main, False
        self.rows = load(path)
        self.calls, self.results, self.notices = {}, {}, {}
        for index, row in enumerate(self.rows):
            if row.type == "assistant":
                for block in row.blocks:
                    if block.get("type") == "tool_use" and isinstance(block.get("id"), str) and isinstance(block.get("input"), dict):
                        self.calls[block["id"]] = Call(index, block.get("name"), block["input"])
            for block in row.results:
                if isinstance(block.get("tool_use_id"), str):
                    self.results.setdefault(block["tool_use_id"], (index, block))
            if row.kind == "task-notification" or (row.queued and row.data["attachment"].get("commandMode") == "task-notification"):
                for chunk in row.text.split("<task-notification>")[1:]:  # one row can hold several notices
                    call_id = tag(chunk, "tool-use-id")
                    if call_id:
                        self.notices.setdefault(call_id, (index, tag(chunk, "status"), tag(chunk, "output-file")))
        self.order = {call_id: place for place, call_id in enumerate(self.calls)}  # the calls run in this order
        for index, row in enumerate(self.rows):
            if row.is_command():
                row.answered = self.has_reply(index)

    def has_reply(self, index):
        """True when the model replies to the command row at `index` before the next input."""
        for row in self.rows[index + 1:]:
            if row.type == "assistant":
                message = row.data.get("message")
                if not isinstance(message, dict) or message.get("model") != "<synthetic>":
                    return True
            elif row.is_marked() or row.is_command():
                return False
        return False

    def used(self, index):
        time = self.rows[index].time
        return time is not None and self.from_time < time <= self.until

    def time(self, index):
        """The time of a row, never before the from time: only used rows count (spec 6.7)."""
        time = self.rows[index].time
        return self.from_time if time is None else max(time, self.from_time)

    def data(self, index):
        result = self.rows[index].data.get("toolUseResult")
        return result if isinstance(result, dict) else {}

    def background_end(self, call_id):
        """The row of the task notice of a call that runs in the background, else None."""
        found = self.results.get(call_id)
        if found is None or "backgroundTaskId" not in self.data(found[0]):
            return None
        notice = self.notices.get(call_id)
        return None if notice is None else notice[0]

    def failure(self, call_id):
        """(the row that shows the failure of a Bash call, or None) and (the row that shows that its result is unknown, or None)."""
        found = self.results.get(call_id)
        if found is None:
            return None, None
        index, block = found
        if "toolDenialKind" in self.rows[index].data:
            return None, None  # it did not run (spec 6.1)
        if block.get("is_error") is True:
            return index, None
        data = self.data(index)
        if "backgroundTaskId" in data:
            if call_id not in self.notices:
                return None, None
            end, status, path = self.notices[call_id]
            if status == "failed":
                return end, None
            if self.calls[call_id].input.get("run_in_background") is True:
                return None, None
            # A call that moved to the background keeps the suffix of the redaction hook, so its exit code is 0.
            output, index = data.get("backgroundOutputPath") or path, end
        else:
            output = data.get("persistedOutputPath")
        if isinstance(output, str) and output:
            line = file_last_line(output)
            if line is None:
                return None, index
        else:
            stdout = data.get("stdout")
            line = last_line(stdout if isinstance(stdout, str) else block_text(block.get("content")))
        return (index, None) if line == FAILED_LINE else (None, None)

    def output(self, call_id):
        """(the row that holds the result of a Bash call, its whole output). The output is None when its file is gone, and the row is
        None when the call did not run or has no result yet."""
        if not self.ran(call_id):
            return None, None
        index, block = self.results[call_id]
        data = self.data(index)
        if "backgroundTaskId" in data:
            if call_id not in self.notices:
                return None, None
            index, _, path = self.notices[call_id]
            path = data.get("backgroundOutputPath") or path
        else:
            path = data.get("persistedOutputPath")
        if isinstance(path, str) and path:
            try:
                with open(path, "rb") as handle:
                    return index, handle.read().decode("utf-8", "replace")
            except (FileNotFoundError, NotADirectoryError):
                return index, None
            except (OSError, ValueError) as problem:
                raise Refusal(f"an output file cannot be read: {path}: {problem}")
        stdout = data.get("stdout")
        return index, stdout if isinstance(stdout, str) and stdout else block_text(block.get("content"))

    def ran(self, call_id):
        """True when a Bash call has a result and was not denied."""
        found = self.results.get(call_id)
        return found is not None and "toolDenialKind" not in self.rows[found[0]].data

    def bash_calls(self):
        for call_id, call in self.calls.items():
            if call.name == "Bash" and isinstance(call.input.get("command"), str):
                yield call_id, call, call.input["command"]

    def cwd(self, index):
        value = self.rows[index].data.get("cwd")
        return value if isinstance(value, str) else None


def holds_worker_input(rows, markers):
    """A worker session has an input that holds all markers (spec 6.10). Only a real input counts: a report or a notice that quotes
    them has another origin."""
    return any(row.is_input() and row.data.get("isMeta") is not True and row.kind in (None, "human")
                                 and all(marker in row.text for marker in markers) for row in rows)


# locate(folder): the worktree of a run there, or None. holders(path): the worktrees that a change there is inside.
Facts = collections.namedtuple("Facts", "markers prompts declared records locate holders")
# `call` is (transcript path, call id) and `order` is the place of the call in its transcript.
# moves: the worktrees that the git steps of a run change. begin, end: the times of the call and of the result of a change.
Run = collections.namedtuple("Run", "time worktree call order moves event")
Change = collections.namedtuple("Change", "begin end worktree call order")


class Session:
    """What the transcripts of one session give: its events, the waiting time for the owner and the unknown results, and for the events
    that need all sessions: its test runs and the changes that separate them."""

    def __init__(self, session_id, files, until, facts):
        self.id, self.files, self.until, self.facts = session_id, files, until, facts
        self.events, self.unknown, self.handovers = [], set(), []
        self.waiting, self.runs, self.changes = [], [], []
        self.loads = set()  # the texts that a used row loaded: ("path", path) or (source of a skill, name)

    def transcripts(self, from_time):
        """The transcripts of the session, one at a time (a transcript can be large), each with its waits and counted time."""
        # A session can have a main transcript in more than one project folder. A subagent transcript has another name.
        mains = [path for path in self.files if os.path.basename(path) == f"{self.id}.jsonl"]
        worker = bool(self.facts.markers) and any(holds_worker_input(load(path), self.facts.markers) for path in mains)
        for path in self.files:
            transcript = Transcript(path, from_time, self.until, path in mains)
            transcript.worker = worker
            self.measure(transcript)
            yield transcript

    def measure(self, transcript):
        transcript.waiting = self.waits_for_owner(transcript)
        transcript.counted = self.counted(transcript)

    def scan(self, from_time, rounds):
        """Finds the events of the used rows. `rounds` are the review rounds with a cap event whose reviewers this session holds."""
        waiting, rounds = [], list(rounds)
        for transcript in self.transcripts(from_time):
            waiting += transcript.waiting
            self.handovers += [(row.time, row.handover) for row in transcript.rows if row.time and row.handover]
            self.denied_calls(transcript)
            self.repeated_commands(transcript)
            self.stopped_workers(transcript)
            self.owner_inputs(transcript)
            self.failed_audits(transcript)
            self.test_runs(transcript)
            self.separators(transcript)
            self.discards(transcript)
            self.loaded_texts(transcript)
            if transcript.main:
                rounds = [item for item in rounds
                          if not (item["main"] in (None, transcript.path) and self.cap(transcript, item))]
        for item in rounds:  # no main transcript has a row before the round: the sample holds only the findings
            self.events.append(cap_event(item, self.id, None, None, None, []))
        self.waiting = merged(waiting)
        for event in [*self.events, *(run.event for run in self.runs)]:  # the wait for the owner can be in another transcript
            own = event.pop("background", None)
            if own:
                for path, spans in event["spans"].items():
                    event["spans"][path] = merged(spans + without(own, self.waiting))

    # ---- time ----

    def is_owner_input(self, transcript, row):
        """Spec 6.10. Without the export, a dispatch prompt and a successor prompt cannot be told apart, so they stay candidates."""
        if not transcript.main or transcript.worker or row.kind != "human" or not (row.queued or row.is_input()):
            return False
        text = row.text
        return not (MAIL_NOTICES.fullmatch(text) or any(parts and all(part in text for part in parts) for parts in self.facts.prompts))

    def waits_for_owner(self, transcript):
        """The intervals of the used rows that end with an input or an answer of the owner."""
        spans, previous = [], None
        for index, row in enumerate(transcript.rows):
            if not transcript.used(index) or not self.in_timeline(row):
                continue
            if previous is not None and row.starts_turn() and self.is_owner_input(transcript, row):
                spans.append((previous, row.time))
            for block in row.results:
                call = transcript.calls.get(block.get("tool_use_id"))
                if call and (row.data.get("toolDenialKind") == "user-rejected"
                             or (call.name == "AskUserQuestion" and "answers" in transcript.data(index))):
                    spans.append((transcript.time(call.row), row.time))
            previous = row.time
        return merged(spans)

    @staticmethod
    def in_timeline(row):
        """A row that moves the time of its transcript. Other rows can be written long after a turn ended."""
        return row.type == "assistant" or bool(row.results) or row.queued or row.starts_turn() or row.text.startswith(INTERRUPTED_START)

    def counted(self, transcript):
        """The time between two used rows inside a turn, without the waits for the owner and, in a worker session, for the coordinator."""
        spans, previous = [], None
        for index, row in enumerate(transcript.rows):
            if not transcript.used(index) or not self.in_timeline(row):
                continue
            if previous is not None and not row.starts_turn():
                spans.append((previous, row.time))
            previous = row.time
        idle = []
        if transcript.worker:
            for call_id, call in transcript.calls.items():
                if call.name == "Bash" and is_wait(str(call.input.get("command"))):
                    end = transcript.background_end(call_id)
                    if end is None and call_id in transcript.results:
                        end = transcript.results[call_id][0]
                    if end is not None:
                        idle.append((transcript.time(call.row), transcript.time(end)))
        transcript.idle = merged(idle)
        return without(spans, transcript.waiting + transcript.idle)

    # ---- texts ----

    def loaded_texts(self, transcript):
        """Spec 7.5: each used row that loads a text."""
        for index, row in enumerate(transcript.rows):
            if not transcript.used(index):
                continue
            attachment = row.data.get("attachment")
            if row.type == "attachment" and isinstance(attachment, dict):
                self.loads.update(attached_texts(attachment))
            if row.is_input() and row.data.get("isMeta") is True and row.text.startswith(SKILL_ROW):
                folder = row.text[len(SKILL_ROW):].split("\n")[0].strip()
                self.loads.add(("path", os.path.join(folder, "SKILL.md")))
            for block in row.results:
                call = transcript.calls.get(block.get("tool_use_id"))
                if call is None or block.get("is_error") is True or "toolDenialKind" in row.data:
                    continue
                if call.name == "Read" and isinstance(call.input.get("file_path"), str):
                    self.loads.add(("path", call.input["file_path"]))
                elif call.name == "Skill" and isinstance(call.input.get("skill"), str):
                    self.loads.add(("Skill", call.input["skill"]))

    # ---- events ----

    def event(self, kind, transcript, index, label, spans, **more):
        rows = transcript.rows
        time = rows[index].time
        return {"event": kind, "session": self.id, "transcript": transcript.path, "row": rows[index].number,
                "time": None if time is None else iso(time), "label": label,
                "spans": None if spans is None else {transcript.path: spans}, "sample": sample_rows(rows, index), **more}

    def add(self, kind, transcript, index, label, spans, **more):
        event = self.event(kind, transcript, index, label, spans, **more)
        self.events.append(event)
        return event

    def denied_calls(self, transcript):
        for call_id, (index, block) in transcript.results.items():
            data = transcript.rows[index].data
            call = transcript.calls.get(call_id)
            if "toolDenialKind" not in data or data["toolDenialKind"] in NO_CALL_DENIED or not transcript.used(index):
                continue
            made = None if call is None else transcript.rows[call.row].message_id
            reply = next((row for row in transcript.rows[index + 1:] if row.type == "assistant" and row.time
                          and (made is None or row.message_id != made)), None)
            spans = None
            if reply is not None and reply.time <= transcript.until:
                spans = clipped(transcript.counted, transcript.time(index if call is None else call.row), reply.time)
            text = call.input.get("command") if call and call.name == "Bash" else block_text(block.get("content"))
            self.add("call-denied", transcript, index, str(text), spans)

    def repeated_commands(self, transcript):
        failures = collections.defaultdict(list)
        for call_id, call in transcript.calls.items():
            if call.name != "Bash" or not isinstance(call.input.get("command"), str):
                continue
            failed, unknown = transcript.failure(call_id)
            if unknown is not None and transcript.used(unknown):
                self.unknown.add((transcript.path, call_id))
            if failed is not None and transcript.used(failed):
                failures[normal_command(call.input["command"])].append((failed, call_id))
        for command, found in failures.items():
            if len(found) < REPEATS:
                continue
            last, last_call = max(found, key=lambda item: item[0])
            start = min(transcript.time(transcript.calls[call_id].row) for _, call_id in found)
            spans = clipped(transcript.counted, start, transcript.time(last))
            written = transcript.calls[last_call].input["command"]
            own = []  # a background command has its own duration (spec 6.7, B19)
            for _, call_id in found:
                end = transcript.background_end(call_id)
                if end is not None:
                    own.append((transcript.time(transcript.calls[call_id].row), transcript.time(end)))
            if is_wait(written):
                own = without(own, transcript.idle)
            label = written_command(written)
            self.add("command-repeated", transcript, last, label, spans)["background"] = own

    def stopped_workers(self, transcript):
        for call_id, call in transcript.calls.items():
            if call.name != "Bash" or not transcript.used(call.row):
                continue
            found = transcript.results.get(call_id)
            if found and "toolDenialKind" in transcript.rows[found[0]].data:
                continue
            command = str(call.input.get("command"))
            for dispatch in stops(command):
                self.add("worker-stopped", transcript, call.row, command, None)["dispatch"] = dispatch

    def owner_inputs(self, transcript):
        turn = None  # (start, end) of the current turn so far, in used rows
        first = True  # no turn of this transcript started yet
        for index, row in enumerate(transcript.rows):
            used = transcript.used(index)
            starts = row.starts_turn()
            if used and self.is_owner_input(transcript, row):
                if starts and first:
                    spans = []  # a first input of a session has 0 minutes (spec 6.10)
                elif turn is None:
                    spans = None
                else:
                    spans = clipped(transcript.counted, turn[0], turn[1] if starts else row.time)
                self.add("owner-input", transcript, index, row.text, spans)
            for block in row.results if used else ():
                self.owner_results(transcript, index, block, turn)
            first = first and not starts
            if used and self.in_timeline(row):
                turn = (row.time, row.time) if starts or turn is None else (turn[0], row.time)

    def cap(self, transcript, found):
        """The cap event of a round, at the last row of a main transcript before the round. False when it has no such row."""
        before = [index for index, row in enumerate(transcript.rows) if row.time and row.time < found["time"]]
        if not before:
            return False
        spans = {transcript.path: clipped(transcript.counted, found["time"], found["end"])}
        number = transcript.rows[before[-1]].number
        self.events.append(cap_event(found, self.id, transcript.path, number, spans, sample_rows(transcript.rows, before[-1])))
        return True

    def failed_audits(self, transcript):
        """The failed `audit check` and `audit record` calls, one event per `--worktree` path (spec 6 and B17)."""
        calls = []  # (row of the call, place in its command, call id, is a record, is a pre-dispatch record, worktree)
        for call_id, call, command in transcript.bash_calls():
            for place, (name, words, folder) in enumerate(audit_calls(command, transcript.cwd(call.row))):
                worktree = option(words, "--worktree") or ""
                # a path that the text does not give is equal to no other path
                calls.append((call.row, place, call_id, name == "record", "--pre-dispatch" in words,
                              folder_after(folder, worktree) or f"{call_id}#{place}"))
        calls.sort()
        chains = {call_id: command for call_id, _, command in transcript.bash_calls()}
        events = {}
        for number, (row, place, call_id, record, _, worktree) in enumerate(calls):
            index, text = transcript.output(call_id)
            if index is None or not transcript.used(index):
                continue
            if text is None:
                self.unknown.add((transcript.path, call_id))
                continue
            results = audit_results(text)
            count = sum(other[2] == call_id for other in calls)
            if count > 1:  # one output for several calls: each result ends the one of a call
                if len(results) == count or only_and_joins(chains[call_id]):  # `&&` stops at a call that prints no result
                    results = results[place:place + 1]
                else:  # a call printed no result and the output does not say which: no worktree can be named
                    results, worktree = results if place == 0 else [], call_id
            failed = [items for items, result in results if result == "result fail"]
            if not failed or (not record and any(later[4] and later[5] == worktree for later in calls[number + 1:])):
                continue
            end = next((later[0] for later in calls[number + 1:] if later[0] > index), None)
            if end is None:
                end = max(position for position, item in enumerate(transcript.rows) if item.time)
            event = events.get(worktree)
            if event is None:
                event = events[worktree] = self.add("audit-failed", transcript, index, "", [], fixed=True, items=[], evidence=[])
            event["spans"][transcript.path] += clipped(transcript.counted, transcript.time(index), transcript.time(end))
            event["items"] += [item for items in failed for item in items if item not in event["items"]]
            event["label"] = " ".join(event["items"]) or "result fail"
            if record and transcript.rows[row].time:
                for line in self.evidence(transcript.rows[row].time, transcript.rows[index].time):
                    if line not in event["evidence"]:
                        event["evidence"].append(line)
        for event in events.values():
            event["extra"] = [f"evidence {line}" for line in event["evidence"]]

    def evidence(self, start, end):
        """The evidence of the failed items of each audit record between a call and its result (spec 3.6)."""
        for record in self.facts.records:
            time = parse_time(record.get("time"))
            if time is None or not start - TOLERANCE <= time <= end + TOLERANCE:
                continue
            for item in record.get("items") or ():
                if isinstance(item, dict) and item.get("result") == "fail":
                    yield redact(f"{item.get('id')}: {redact(str(item.get('evidence', '')))}")  # alone, then with its id

    def test_runs(self, transcript):
        """The runs of the declared test command (spec 6.3): each failed one is an event, each one can be a repeated one."""
        if not self.facts.declared:
            return
        for call_id, call, command in transcript.bash_calls():
            found = test_run(command, transcript.cwd(call.row), self.facts.declared) if transcript.ran(call_id) else None
            if found is None:
                continue
            folder, before = found
            failed, unknown = transcript.failure(call_id)
            if unknown is not None and transcript.used(unknown):
                self.unknown.add((transcript.path, call_id))
            end = transcript.background_end(call_id)
            result = transcript.results[call_id][0]
            own = None if end is None else [(transcript.time(call.row), transcript.time(end))]
            if end is None and "backgroundTaskId" in transcript.data(result):
                spans = None  # a background run with no notice has no known duration
            else:
                spans = clipped(transcript.counted, transcript.time(call.row), transcript.time(result))
            worktree = None if folder is None else self.facts.locate(folder)
            label = written_command(command)
            if failed is not None and transcript.used(failed):
                self.add("tests-failed", transcript, call.row, label, spans, background=own)
            if worktree is not None and transcript.used(call.row):
                moved = [item for sub, _, folders in before if sub in GIT_SEPARATORS
                         for item in folders]
                moves = self.holding(moved)
                event = self.event("tests-repeated", transcript, call.row, label, spans, background=own)
                self.runs.append(Run(transcript.rows[call.row].time, worktree, (transcript.path, call_id), transcript.order[call_id],
                                     moves, event))

    def holding(self, paths):
        """The worktrees that a change at one of the paths is inside."""
        return {tree for path in paths if path for tree in self.facts.holders(path)}

    def commits(self, transcript):
        """(row of the result, call id, the worktrees) of each commit of a transcript (spec 6.4 and B24)."""
        for call_id, call, command in transcript.bash_calls():
            if not transcript.ran(call_id):
                continue
            index = transcript.results[call_id][0]
            steps = [folders for sub, _, folders in git_steps(command, transcript.cwd(call.row)) if sub == "commit"]
            operation = transcript.data(index).get("gitOperation")
            committed = isinstance(operation, dict) and "commit" in operation
            if not committed and not (steps and transcript.failure(call_id)[0] is None):
                continue
            # the folder of a commit step says where it ran; with no step (a script made the commit) only the row does
            folders = [folder for found in steps for folder in found] if steps else [transcript.cwd(index)]
            yield index, call_id, self.holding(folders)

    def separators(self, transcript):
        """Each edit and commit that separates two test runs (spec 6.4)."""
        def change(index, call_id, worktrees):
            begin, end = transcript.rows[transcript.calls[call_id].row].time, transcript.rows[index].time
            if begin is not None and end is not None:
                self.changes.extend(Change(begin, end, worktree, (transcript.path, call_id), transcript.order[call_id])
                                    for worktree in worktrees if worktree)

        for index, call_id, worktrees in self.commits(transcript):
            change(index, call_id, worktrees)
        for call_id, call in transcript.calls.items():
            if not transcript.ran(call_id):
                continue
            index, block = transcript.results[call_id]
            if call.name in shell_reader().EDIT_TOOLS and block.get("is_error") is not True:
                path = call.input.get("file_path") or call.input.get("notebook_path")
                if isinstance(path, str):
                    change(index, call_id, self.holding([path]))
            diff = transcript.data(index).get("bashEditDiff")
            if isinstance(diff, dict):
                named = [path for key in DIFF_LISTS for path in diff.get(key) or ()]
                named += [item.get("filePath") for item in diff.get("files") or () if isinstance(item, dict)]
                if diff.get("unavailable") or (diff.get("shared") and not named):
                    change(index, call_id, [ANY_WORKTREE])
                change(index, call_id, self.holding(path for path in named if isinstance(path, str)))
            if call.name == "Bash" and transcript.failure(call_id)[0] is None:
                for sub, _, folders in git_steps(str(call.input.get("command")), transcript.cwd(call.row)):
                    if sub in GIT_MOVES:
                        change(index, call_id, self.holding(folders))

    def discards(self, transcript):
        """The calls that throw work away: a cleanup, `git reset --hard` and `git revert` (spec 6)."""
        whole = commits = None
        for call_id, call, command in transcript.bash_calls():
            if not (transcript.used(call.row) and transcript.ran(call_id)):
                continue
            label = written_command(command)
            failed = transcript.failure(call_id)[0] is not None
            made = []  # the worktrees of each commit step before the discard, in this call
            for kind, place in discard_steps(label, transcript.cwd(call.row), failed):
                if kind == "commit":
                    made.append(self.holding(place))
                    continue
                if kind == "cleanup":
                    self.add("work-discarded", transcript, call.row, label, None, cleanup=place)
                    continue
                if kind == "revert":
                    self.add("work-discarded", transcript, call.row, label, None)
                    continue
                if whole is None:  # here all rows count: the lost work can be older than the range (spec 6.7)
                    whole = copy.copy(transcript)
                    whole.from_time = EARLIEST
                    self.measure(whole)
                    commits = list(self.commits(whole))
                time = transcript.rows[call.row].time
                trees = self.holding(place)
                last = max((transcript.rows[index].time for index, commit, found in commits
                            if transcript.rows[index].time and transcript.order[commit] < transcript.order[call_id]
                            and (not trees or trees & found)), default=None)
                if any(commit == call_id for _, commit, _ in commits) and any(not trees or trees & found for found in made):
                    last = time  # a commit step of this call, before the reset (B24 says whether it is a commit)
                spans = None if last is None else clipped(whole.counted, last, time)
                self.add("work-discarded", transcript, call.row, label, spans)

    def owner_results(self, transcript, index, block, turn):
        """A rejected or interrupted call, and each answer that is not the recommended option."""
        call = transcript.calls.get(block.get("tool_use_id"))
        kind = transcript.rows[index].data.get("toolDenialKind")
        if call is None and kind not in OWNER_DENIALS:
            return
        answers = transcript.data(index).get("answers")
        texts = []
        if kind in OWNER_DENIALS:
            texts = [str((call and call.input.get("command")) or block_text(block.get("content")))]
        elif call.name == "AskUserQuestion" and isinstance(answers, dict):
            texts = list(not_recommended(call.input.get("questions"), answers))
        end = transcript.time(index if call is None or kind == "interrupted" else call.row)
        for text in texts:
            spans = None if turn is None else clipped(transcript.counted, turn[0], end)
            self.add("owner-input", transcript, index, text, spans)


def attached_texts(attachment):
    """("path", path) or (source, skill name) of each text of an attachment."""
    kind = attachment.get("type")
    entries = attachment.get("files" if kind == "instructions" else "skills")
    entries = [entry for entry in entries if isinstance(entry, dict)] if isinstance(entries, list) else []
    if kind == "file" and isinstance(attachment.get("filename"), str):
        yield "path", attachment["filename"]
    elif kind == "instructions":
        yield from (("path", entry["path"]) for entry in entries if isinstance(entry.get("path"), str))
    elif kind == "invoked_skills":
        for entry in entries:  # `path` holds the source and the name, such as `userSettings:<name>`
            source, _, name = str(entry.get("path")).partition(":")
            if source in SKILL_SOURCES and name and ":" not in name:
                yield source, name


def sample_rows(rows, index):
    """The row of an event with the rows around it that hold something (spec 7.2)."""
    earlier = (rows[position] for position in range(index - 1, -1, -1) if holds_content(rows[position]))
    later = (rows[position] for position in range(index + 1, len(rows)) if holds_content(rows[position]))
    before = list(itertools.islice(earlier, CONTEXT_ROWS))[::-1]
    return before + [rows[index]] + list(itertools.islice(later, CONTEXT_ROWS))


def cap_event(found, session, transcript, number, spans, sample):
    """The event of a review round at or after its base cap. Its sample also has the Blocking findings of the round."""
    lines = [redact(line) for line in found["findings"]]
    return {"event": found["event"], "session": session, "transcript": transcript, "row": number, "time": iso(found["time"]),
            "label": f"{found['loop']} {found['phase']}", "fixed": True, "spans": spans, "sample": sample,
            "extra": lines, "findings": list(lines)}


def not_recommended(questions, answers):
    """The answers to a question with a recommended option that are not that option."""
    for question in questions if isinstance(questions, list) else []:
        if not isinstance(question, dict) or not isinstance(question.get("options"), list):
            continue
        labels = [item["label"] for item in question["options"] if isinstance(item, dict) and isinstance(item.get("label"), str)]
        recommended = [label for label in labels if RECOMMENDED.search(label)]
        text = question.get("question")
        answer = answers.get(text) if isinstance(text, str) else None
        if not recommended or answer is None:
            continue
        accepted = [", ".join(recommended)] if question.get("multiSelect") is True else recommended
        if answer not in accepted:
            yield str(answer)


# ---- samples and batches ----

def masked(value):
    """The value with each text in it masked alone."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list):
        return [masked(item) for item in value]
    if isinstance(value, dict):
        return {key: masked(item) for key, item in value.items()}
    return value


def field_text(key, value):
    """One field of a tool input. A text is masked alone, then with its key: a rule can need the start of the text or the key."""
    value = masked(value)
    return redact(f"{key}: {value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)}")


def row_parts(row):
    """The texts, calls and results of a row, each one redacted."""
    if row.queued:
        return [redact(row.text)] if row.text else []
    parts = []
    for block in row.blocks:
        if block.get("type") == "text" and block.get("text"):
            parts.append(redact(str(block["text"])))
        elif block.get("type") == "tool_use":
            tool_input = block.get("input")
            fields = tool_input.items() if isinstance(tool_input, dict) else []
            parts.append("\n".join([f"call {block.get('name')}"] + [field_text(key, value) for key, value in fields]))
        elif block.get("type") == "tool_result":
            parts.append("result " + redact(block_text(block.get("content"))))
    return parts


def holds_content(row):
    """A row that holds text, a call or a result (spec 7.2)."""
    if row.queued:
        return bool(row.text)
    return row.type in ("user", "assistant") and any(
        block.get("type") in ("tool_use", "tool_result") or (block.get("type") == "text" and block.get("text")) for block in row.blocks)


def row_line(row):
    text = "\n".join(row_parts(row))[:ROW_CHARS]  # redacted before the cut (spec 7.3)
    return f"row {row.number} {'user' if row.queued else row.type}: " + text.replace("\n", "\n    ")


def label_of(text):
    """Spec 7.1: the first 80 characters, with paths, numbers and hash values replaced."""
    text = " ".join(redact(text).split())
    for pattern, replacement in LABEL_PARTS:
        text = pattern.sub(replacement, text)
    return text[:LABEL_CHARS]


def sample_text(event, left_out=0):
    place = "no row" if event["session"] is None else f"session {event['session']}"
    if event["transcript"] is not None:
        place += f", transcript {os.path.basename(event['transcript'])}, row {event['row']}"
    extra = [line[:ROW_CHARS] for line in event.get("extra", ())]
    if left_out:
        extra = extra[:-left_out] + [f"{left_out} more lines are left out"]
    lines = [row_line(row) for row in event["sample"]] + extra
    return "\n".join([f"### sample: {place}"] + lines)


def byte_size(text):
    """The bytes of a text as a batch file holds it."""
    return len(text.encode("utf-8", "replace"))


def group_block(group, events, unverified):
    measured = "not measured" if group["minutes"] is None else group["minutes"]
    head = [f"## {group['id']} {group['event']}", f"label: {group['label']}", f"count: {group['count']}", f"minutes: {measured}"]
    if unverified and group["event"] == "owner-input":
        head.append("note: worker sessions and successor prompts were not told apart, so this can be a dispatch or successor prompt")
    samples = [sample_text(event) for event in events[:SAMPLES]]
    left_out = 0
    while True:
        block = "\n".join(head + samples) + "\n\n"
        if byte_size(block) <= BATCH_BYTES:
            return block
        # a batch holds whole groups, so a large group gives fewer samples, and then fewer lines of its one sample
        if len(samples) > 1:
            samples.pop()
        elif left_out < len(events[0].get("extra", ())):
            left_out += 1
            samples = [sample_text(events[0], left_out)]
        else:
            return block


def grouped(events, unverified):
    """(the groups, {batch name: text}). Sets the group of each event."""
    found = {}
    for number, event in enumerate(events):
        # a label that is no command and no message keeps its numbers (spec 7.1)
        if event["event"] == "dead-link":  # the label is the path of the text, and two paths can start alike
            event["label"] = redact(event["label"])
        else:
            event["label"] = redact(event["label"])[:LABEL_CHARS] if event.get("fixed") else label_of(event["label"])
        key = (event["event"], event["label"], number if event["event"] == "owner-input" else None)
        found.setdefault(key, []).append(event)
    groups, batches, size = [], [], 0
    for number, members in enumerate(found.values(), 1):
        spans = collections.defaultdict(list)  # one minute of one transcript counts once (spec 6.8)
        for event in members:
            for path, found in (event["spans"] or {}).items():
                spans[path] += found
        group = {"id": f"g{number}", "event": members[0]["event"], "label": members[0]["label"], "count": len(members),
                 "minutes": minutes_in(spans) if spans else None}
        for event in members:
            event["group"] = group["id"]
        block = group_block(group, members, unverified)
        length = byte_size(block)
        if not batches or size + length > BATCH_BYTES:
            batches.append([])
            size = 0
        batches[-1].append(block)
        size += length
        group["batch"] = f"events-{len(batches)}.md"
        groups.append(group)
    return groups, {f"events-{number}.md": "".join(blocks) for number, blocks in enumerate(batches, 1)}


def repeated_runs(runs, changes):
    """The events of the runs that follow another run in the same worktree with no change between the two (spec 6, 6.4)."""
    ordered = sorted(runs, key=lambda run: (run.worktree, run.time))
    for first, second in zip(ordered, ordered[1:]):
        if first.worktree != second.worktree or second.worktree in second.moves:
            continue
        if not any(item.worktree in (second.worktree, ANY_WORKTREE) and item.call not in (first.call, second.call)
                   and between(item, first, second) for item in changes):
            yield second.event


def between(change, first, second):
    """True when a change is between two runs. In the transcript of a run, the order of the calls says it, because the rows of one
    reply do not end in that order. In another transcript, the change can be at any time from its call to its result."""
    after = change.order > first.order if change.call[0] == first.call[0] else change.end > first.time
    before = change.order < second.order if change.call[0] == second.call[0] else change.begin <= second.time
    return after and before


def pull_event(pull):
    closed = parse_time(pull["closedAt"])
    title, branch = redact(pull["title"]), redact(pull["headRefName"])
    return {"event": "work-discarded", "session": None, "transcript": None, "row": None, "time": iso(closed),
            "label": "closed pull request", "fixed": True, "spans": None, "sample": [],
            "extra": [f"number: {pull['number']}", f"title: {title}", f"branch: {branch}", f"closed: {pull['closedAt']}",
                      f"link: {pull['url']}"],
            "pull_request": {"number": pull["number"], "title": title, "branch": branch, "closed": pull["closedAt"],
                             "url": pull["url"]},
            "branch": None if pull["isCrossRepository"] else pull["headRefName"]}  # the branch of a fork is no branch of the repo


def dead_link_event(path, targets):
    """The event of one text with its dead targets (spec 6.6 and 7.2). `targets` holds (target, line number, line)."""
    found = [{"target": redact(target), "line": number, "source": redact(line)[:ROW_CHARS]} for target, number, line in targets]
    return {"event": "dead-link", "session": None, "transcript": None, "row": None, "time": None, "label": path, "spans": None,
            "sample": [], "extra": [f"path: {redact(path)}"] + [f"line {item['line']}, dead: {item['target']}: {item['source']}"
                                                                for item in found],
            "text": redact(path), "targets": found}


def within(path, folder):
    path, folder = os.path.realpath(path), os.path.realpath(folder)
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def lost_time(events, others, until, facts):
    """Gives each cleanup and closed pull request its minutes: all turns of the sessions that started in that worktree or on that
    branch (spec 6.7). `others` are all sessions of the repo that do not run."""
    turns = {}

    def turns_of(entry):
        if entry["id"] not in turns:
            session = Session(entry["id"], entry["files"], until, facts)
            turns[entry["id"]] = {transcript.path: transcript.counted for transcript in session.transcripts(EARLIEST)}
        return turns[entry["id"]]

    for event in events:
        path, branch = event.pop("cleanup", None), event.pop("branch", None)
        if path is None and branch is None:
            continue
        spans = {}
        for entry in others:
            if (branch is not None and entry["branch"] == branch) or (path is not None and within(entry["start"], path)):
                spans.update(turns_of(entry))
        event["spans"] = spans or None


def find_events(read, until, exported, rounds, records, pulls, others, locate, holders, files, dead_links):
    """The events of the read sessions and of the other sources: the keys of the run data, and {batch name: text}. `exported` is None
    with no export. `rounds`, `records` and `pulls` come from `postmortem_reviews`, `others` are all sessions of the repo that do not
    run, `files` are the transcripts of all sessions, and `dead_links` come from the scan of the texts. The key `loads` is not a key of
    the run data: it holds the texts that the used rows loaded."""
    declared = None if exported is None else exported["declared_test_command"]
    markers, prompts = ((), ()) if exported is None else (exported["worker_markers"], exported["successor_prompts"])
    facts = Facts(markers, prompts, declared, records, locate, holders)
    reviewers, caps, without_transcript = {}, collections.defaultdict(list), 0
    for session_id, paths in files.items():
        for path in paths:
            name = os.path.basename(path)
            if name.startswith("agent-"):
                reviewers[name[len("agent-"):-len(".jsonl")]] = (session_id, path)
    entries = {entry["id"]: entry for entry in read}
    for found in rounds:  # spec 3.6: a round belongs to the run that holds the last row of its first reviewer
        session_id, path = reviewers.get(found["reviewers"][0], (None, None))
        if path is None:
            without_transcript += 1
        elif found["event"] and session_id in entries:
            last = next((row.time for row in reversed(load(path)) if row.time), None)
            if last and parse_time(entries[session_id]["from"]) < last <= until:
                main = path.split(os.sep + "subagents" + os.sep)[0] + ".jsonl"  # the main transcript that holds the reviewer
                caps[session_id].append({**found, "main": main if main in files[session_id] else None})
    sessions = []
    for entry in read:
        session = Session(entry["id"], entry["files"], until, facts)
        session.scan(parse_time(entry["from"]), caps[entry["id"]])
        sessions.append(session)
    handovers = [item for session in sessions for item in session.handovers]
    events = []
    for session in sessions:
        for event in session.events:
            dispatch = event.pop("dispatch", None)
            if dispatch and any(earlier < parse_time(event["time"]) and dispatch in text for earlier, text in handovers):
                continue  # a context handover (spec 6.11)
            events.append(event)
    events += repeated_runs([run for session in sessions for run in session.runs],
                            [change for session in sessions for change in session.changes])
    events += [pull_event(pull) for pull in pulls]
    lost_time(events, others, until, facts)
    events += [dead_link_event(path, targets) for path, targets in dead_links]
    groups, batches = grouped(events, exported is None)
    for event in events:
        for key in ("sample", "label", "fixed", "extra", "items"):
            event.pop(key, None)
        spans = None if event["spans"] is None else {path: merged(found) for path, found in event["spans"].items()}
        event["minutes"] = None if spans is None else round(sum(minutes_of(found) for found in spans.values()), 4)
        event["spans"] = None if spans is None else \
            {path: [[iso(start), iso(end)] for start, end in found] for path, found in spans.items()}
    why = "the declared test command is not available" if exported is None else \
        exported.get("declared_test_command_reason") or "no declared test command"
    data = {"events": events, "groups": groups, "batches": list(batches),
            "not_checked": [] if declared else [{"event": name, "reason": why} for name in NOT_CHECKED],
            "rounds_without_transcript": without_transcript,
            "waiting_minutes": round(sum(minutes_of(session.waiting) for session in sessions), 4),
            "unknown_results": sum(len(session.unknown) for session in sessions),
            "loads": set().union(*(session.loads for session in sessions))}
    return data, batches
