"""The rules of `text`, `replace` and `apply` (spec #1330, 2.5, 5.8, 10.1 and 10.6): the file form of a text per action, the action
that fits a target, and the state and effect of each memory edit. `postmortem.py` imports this module and writes the files.
"""
import json
import os

from postmortem_events import Refusal


def fits(action, kind):
    """True when a proposal with `action` can have a target of the kind `kind` of `Targets.kind` (spec 5.9, 10.1 to 10.4). A comment
    goes to its issue link, and a text in plain words is only shown, so both fit every target."""
    if action == "edit-memory":
        return kind == "memory"
    if action == "new-issue":
        return kind in ("config", "product")
    return True


def file_form(action, text):
    """The text of a proposal as the content of a file (spec 2.5)."""
    if action == "edit-memory":
        return json.dumps(text, indent=1) + "\n"
    if action == "new-issue":
        return f"{text['title']}\n\n{text['body']}"
    return text


def from_file_form(action, content, place):
    """The text that a file in the form of `file_form` holds. `checked_text` checks the form of its parts."""
    if action == "edit-memory":
        try:
            return json.loads(content)
        except (ValueError, RecursionError):
            raise Refusal(f"{place}: the text of a memory change is a list of edits with file, old and new")
    if action == "new-issue":
        parts = content.split("\n", 2)
        if len(parts) < 3 or parts[1]:
            raise Refusal(f"{place}: the text of a new issue is an object with a title of one line and a body")
        return {"title": parts[0], "body": parts[2]}
    return content


def state_of(content, old, new):
    """"done", "write" or "changed": the first line of the table of spec 10.6 that fits one edit of a file with `content`."""
    if (not old or old in new) and new in content:
        return "done"
    if not old:
        return "write"
    if old in content:
        return "write" if content.find(old) == content.rfind(old) else "changed"
    return "done" if new in content else "changed"


def edited(content, old, new):
    """`content` with one edit that is to write. An addition goes to the end, on a new line (spec 5.8)."""
    if old:
        return content.replace(old, new)
    before = "\n" if content and not content.endswith("\n") else ""
    return content + before + new + ("" if new.endswith("\n") else "\n")


def old_content(path):
    """The content of the file that a write replaces, or None when there is none."""
    try:
        with open(path, encoding="utf-8", newline="") as handle:
            return handle.read()
    except FileNotFoundError:
        return None


def planned(edits):
    """(the numbers of the changed edits, {resolved file: (content, old content, None for a new file)} for each file to write). Each edit gets its state before
    any write, on the content that the edits before it leave, so two edits of one text do not write twice. Raises OSError or
    ValueError for a file that cannot be read."""
    contents, found, changed = {}, {}, []
    for number, edit in enumerate(edits, 1):
        path = os.path.realpath(edit["file"])
        if path not in contents:
            found[path] = old_content(path)
            contents[path] = found[path] or ""
        state = state_of(contents[path], edit["old"], edit["new"])
        if state == "changed":
            changed.append(number)
        elif state == "write":
            contents[path] = edited(contents[path], edit["old"], edit["new"])
    writes = {path: (content, found[path]) for path, content in contents.items() if content != (found[path] or "")}
    return changed, writes
