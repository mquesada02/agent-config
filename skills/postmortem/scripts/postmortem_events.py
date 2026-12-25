"""The events of `collect` (spec #1330, sections 6 and 7): it reads the transcripts of the read sessions, finds the events, gives each
one its minutes and writes the event batches. `postmortem.py` imports this module.

An event is one case. It holds its kind (`call-denied`, ...), its place (session, transcript, row), the text of its label, its
minutes as `spans` (the intervals of its transcript, so that one minute can count once) and the rows of its sample. An event whose
`spans` is None is not measured. A group is all events of one kind and label. Each `owner-input` event is its own group.
"""
import collections
import datetime
import functools
import json
import os
import re
import sys

HOOKS = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..", "hooks")
AUDIT = os.path.join(HOOKS, "workflow-audit", "audit")
sys.path[:0] = [os.path.join(HOOKS, "redact-secrets"), os.path.join(HOOKS, "bash-reader")]
import bash_reader  # noqa: E402  (the one reader of Bash commands of this repo)
from redact_rules import redact  # noqa: E402  (spec 7.3: the one set of rules)

FAILED_LINE = "command-failed"  # the last line that hooks/redact-secrets/redact_pre.py gives a failed Bash call
FAILED_SUFFIX = " || echo " + FAILED_LINE
NO_CALL_DENIED = ("user-rejected", "interrupted", "cancelled")  # spec 6, the row `call-denied`
OWNER_DENIALS = ("user-rejected", "interrupted")  # spec 6, the row `owner-input`
REPEATS = 3
HANDOVER = "Worker handover:"
MAIL_NOTICES = re.compile(r"(?:\s*You have \d+ orchestration messages?\. Run `?(?:orca|orca-ide|orca-dev) orchestration check"
                          r"(?: --(?:run|terminal) [\w-]+)*`?\.)+\s*")
QUOTED_TEXT = re.compile(r"'[^']*'|\"[^\"]*\"")
COMMAND_END = re.compile(r"&&|\|\||;|(?<![<>|])&(?![>&])")  # not the `&` of a redirection or of `|&`
SHELL_WORD = re.compile(r"[^\s;&|()<>'\"]+")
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
            prompt = self.data["attachment"].get("prompt")
            if isinstance(prompt, str):
                return prompt
            return block_text(prompt)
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


def without_heredoc_bodies(audit, command):
    """The command without the body of each heredoc that no shell reads: such a body is data, so bash runs none of its lines. A heredoc
    with no end line stays."""
    lines = command.split("\n")
    kept, index = [], 0
    while index < len(lines):
        line = lines[index]
        kept.append(line)
        index += 1
        logical, previous = line, len(kept) - 2
        while previous >= 0 and kept[previous].endswith("\\"):
            logical, previous = kept[previous][:-1] + logical, previous - 1
        words = []  # of the command that reads the heredoc, and of the commands that its pipe feeds
        for pipeline in COMMAND_END.split(QUOTED_TEXT.sub(" ", logical)):
            parts = pipeline.split("|")
            reader = next((position for position, part in enumerate(parts) if "<<" in part), len(parts))
            words += [word for part in parts[reader:] for word in SHELL_WORD.findall(part)]
        by_shell = any(os.path.basename(word) in audit.SHELLS for word in words)
        for operator in audit.HEREDOC_OPERATOR.finditer(line):
            end_word = operator.group("word").strip("'\"\\")
            if hidden(audit, "\n".join(kept[:-1] + [line[:operator.start()]])):
                continue
            end = next((n for n in range(index, len(lines))
                        if (lines[n].lstrip("\t") if operator.group("dash") else lines[n]) == end_word), None)
            if end is None:
                break
            if by_shell:
                kept.extend(lines[index:end + 1])
            index = end + 1
    return "\n".join(kept)


def calls_in(audit, command, depth):
    """Each `orca orchestration` call of a command text, in order. Raises ValueError for a text that the splitter cannot split."""
    if depth > audit.MAX_SHELL_DEPTH:
        return
    # `quoted_body` opens a substitution inside double quotes too. Single-quoted text stays text.
    for segment in audit.split_command(audit._join_as_bash(without_heredoc_bodies(audit, command)), quoted_body=str):
        if not isinstance(segment, list):
            continue
        words = audit._command_words(segment)
        if not words or os.path.basename(words[0]) in audit.NAMING_ONLY_COMMANDS:
            continue
        for index, word in enumerate(words):
            name, rest = os.path.basename(word), words[index + 1:]
            script = " ".join(rest) if name == "eval" else \
                bash_reader.command_script(audit, rest) if name in audit.SHELLS else None
            if script:
                yield from calls_in(audit, script, depth + 1)
                break
        else:
            yield from orca_call(audit, words)


def orca_call(audit, words):
    """(subcommand, the words after it) of the first `orca orchestration` call of one segment, if it has one."""
    for index, word in enumerate(words):
        if os.path.basename(word) in audit.ORCA_COMMANDS and words[index + 1:index + 2] == ["orchestration"] and len(words) > index + 2:
            yield words[index + 2], [str(item) for item in words[index + 3:]]
            return


def orchestration_calls(command):
    """(subcommand, the words after it) of each `orca orchestration` call of a command."""
    if "orchestration" not in command:
        return []
    audit = shell_reader()
    try:
        return list(calls_in(audit, command, 0))
    except ValueError:  # the splitter cannot split the text: read each line at white space, so that no call is lost
        found = []
        for line in command.split("\n"):
            words = line.split()
            if words and os.path.basename(words[0]) not in audit.NAMING_ONLY_COMMANDS:
                found += orca_call(audit, words)
        return found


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


def holds_worker_input(rows, markers):
    """A worker session has an input that holds all markers (spec 6.10). Only a real input counts: a report or a notice that quotes
    them has another origin."""
    return bool(markers) and any(row.is_input() and row.data.get("isMeta") is not True and row.kind in (None, "human")
                                 and all(marker in row.text for marker in markers) for row in rows)


class Session:
    """What the transcripts of one session give: its events, the waiting time for the owner and the unknown results."""

    def __init__(self, entry, until, facts):
        self.id, self.facts = entry["id"], facts
        from_time = parse_time(entry["from"])
        self.events, self.unknown, self.handovers = [], 0, []
        waiting = []
        # A session can have a main transcript in more than one project folder. A subagent transcript has another name.
        mains = [path for path in entry["files"] if os.path.basename(path) == f"{self.id}.jsonl"]
        worker = any(holds_worker_input(load(path), facts.markers) for path in mains)
        for path in entry["files"]:  # one at a time: a transcript can be large
            transcript = Transcript(path, from_time, until, path in mains)
            transcript.worker = worker
            transcript.waiting = self.waits_for_owner(transcript)
            waiting += transcript.waiting
            transcript.counted = self.counted(transcript)
            self.handovers += [(row.time, row.handover) for row in transcript.rows if row.time and row.handover]
            self.denied_calls(transcript)
            self.repeated_commands(transcript)
            self.stopped_workers(transcript)
            self.owner_inputs(transcript)
        self.waiting = merged(waiting)
        for event in self.events:  # the wait for the owner can be in another transcript of the session
            own = event.pop("background", None)
            if own:
                event["spans"] = merged(event["spans"] + without(own, self.waiting))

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
            if previous is not None and not row.queued and row.starts_turn() and self.is_owner_input(transcript, row):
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
            if previous is not None and (row.queued or not row.starts_turn()):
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

    # ---- events ----

    def add(self, kind, transcript, index, label, spans):
        rows = transcript.rows
        before = [row for row in rows[:index][::-1] if holds_content(row)][:CONTEXT_ROWS][::-1]
        after = []
        for row in rows[index + 1:]:
            if len(after) == CONTEXT_ROWS:
                break
            if holds_content(row):
                after.append(row)
        event = {"event": kind, "session": self.id, "transcript": transcript.path, "row": rows[index].number,
                 "time": iso(rows[index].time), "label": label, "spans": spans, "sample": before + [rows[index]] + after}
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
                self.unknown += 1
            if failed is not None and transcript.used(failed):
                failures[normal_command(call.input["command"])].append((failed, call_id))
        for command, found in failures.items():
            if len(found) < REPEATS:
                continue
            last = max(index for index, _ in found)
            start = min(transcript.time(transcript.calls[call_id].row) for _, call_id in found)
            spans = clipped(transcript.counted, start, transcript.time(last))
            written = next(transcript.calls[call_id].input["command"] for index, call_id in found if index == last)
            own = []  # a background command has its own duration (spec 6.7, B19)
            for _, call_id in found:
                end = transcript.background_end(call_id)
                if end is not None:
                    own.append((transcript.time(transcript.calls[call_id].row), transcript.time(end)))
            if is_wait(written):
                own = without(own, transcript.idle)
            label = written.strip().removesuffix(FAILED_SUFFIX)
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
            starts = not row.queued and row.starts_turn()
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


def sample_text(event):
    head = f"### sample: session {event['session']}, transcript {os.path.basename(event['transcript'])}, row {event['row']}"
    return "\n".join([head] + [row_line(row) for row in event["sample"]])


def group_block(group, events, unverified):
    measured = "not measured" if group["minutes"] is None else group["minutes"]
    head = [f"## {group['id']} {group['event']}", f"label: {group['label']}", f"count: {group['count']}", f"minutes: {measured}"]
    if unverified and group["event"] == "owner-input":
        head.append("note: worker sessions and successor prompts were not told apart, so this can be a dispatch or successor prompt")
    samples = [sample_text(event) for event in events[:SAMPLES]]
    while True:
        block = "\n".join(head + samples) + "\n\n"
        if len(block.encode("utf-8", "replace")) <= BATCH_BYTES or len(samples) == 1:
            return block
        samples.pop()  # a batch holds whole groups, so a large group gives fewer samples


def grouped(events, unverified):
    """(the groups, {batch name: text}). Sets the group of each event."""
    found = {}
    for number, event in enumerate(events):
        event["label"] = label_of(event["label"])
        key = (event["event"], event["label"], number if event["event"] == "owner-input" else None)
        found.setdefault(key, []).append(event)
    groups, batches, size = [], [], 0
    for number, members in enumerate(found.values(), 1):
        spans = collections.defaultdict(list)  # one minute of one transcript counts once (spec 6.8)
        for event in members:
            if event["spans"] is not None:
                spans[event["transcript"]] += event["spans"]
        measured = any(event["spans"] is not None for event in members)
        group = {"id": f"g{number}", "event": members[0]["event"], "label": members[0]["label"], "count": len(members),
                 "minutes": round(sum(minutes_of(merged(value)) for value in spans.values()), 4) if measured else None}
        for event in members:
            event["group"] = group["id"]
        block = group_block(group, members, unverified)
        length = len(block.encode("utf-8", "replace"))
        if not batches or size + length > BATCH_BYTES:
            batches.append([])
            size = 0
        batches[-1].append(block)
        size += length
        group["batch"] = f"events-{len(batches)}.md"
        groups.append(group)
    return groups, {f"events-{number}.md": "".join(blocks) for number, blocks in enumerate(batches, 1)}


def find_events(read, until, exported):
    """The events of the read sessions: the keys of the run data, and {batch name: text}. `exported` is None with no export."""
    Facts = collections.namedtuple("Facts", "markers prompts")
    facts = Facts((), ()) if exported is None else Facts(exported["worker_markers"], exported["successor_prompts"])
    sessions = [Session(entry, until, facts) for entry in read]
    handovers = [item for session in sessions for item in session.handovers]
    events = []
    for session in sessions:
        for event in session.events:
            dispatch = event.pop("dispatch", None)
            time = parse_time(event["time"])
            if dispatch and any(earlier < time and dispatch in text for earlier, text in handovers):
                continue  # a context handover (spec 6.11)
            events.append(event)
    groups, batches = grouped(events, exported is None)
    for event in events:
        del event["sample"], event["label"]
        spans = event["spans"]
        event["minutes"] = None if spans is None else minutes_of(spans)
        event["spans"] = None if spans is None else [[iso(start), iso(end)] for start, end in spans]
    data = {"events": events, "groups": groups, "batches": list(batches),
            "waiting_minutes": round(sum(minutes_of(session.waiting) for session in sessions), 4),
            "unknown_results": sum(session.unknown for session in sessions)}
    return data, batches
