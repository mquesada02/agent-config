"""The dead-link scan (spec #1330, 6.6): the dead paths, links and commands of Markdown texts. `postmortem_texts.py` says which
texts are scanned. A command inside a text is not a Bash call: the rules here are only those of 6.6. Heredocs and quotes of a
fenced block are read with the Bash reader of this repo.
"""
import json
import os
import re
import shlex
import shutil
import urllib.parse

from postmortem_events import lines_outside_heredocs, redact, shell_reader

# Keywords and builtins of bash: `compgen -k` and `compgen -b`.
SHELL_WORDS = frozenset("""
    if then else elif fi case esac for select while until do done in function time { } ! [[ ]] coproc
    . : [ alias bg bind break builtin caller cd command compgen complete compopt continue declare dirs disown echo enable eval exec
    exit export false fc fg getopts hash help history jobs kill let local logout mapfile popd printf pushd pwd read readarray readonly
    return set shift shopt source suspend test times trap true type typeset ulimit umask unalias unset wait
""".split())
LANGUAGES = ("sh", "bash", "console")
PLACEHOLDER = frozenset("<>*${")
MASK = "***"
MANAGERS = ("npm", "pnpm", "yarn")
MANAGER_VALUE_FLAGS = ("-w", "--workspace", "--prefix")
FENCE = re.compile(r"[ \t]*(`{3,}|~{3,})(.*)")
QUOTE_MARK = re.compile(r"[ \t]{0,3}>[ \t]?")
LIST_ITEM = re.compile(r"[ \t]*(?:[-*+]|\d{1,9}[.)])(?:\s|$)")
TRAILING_OPERATOR = re.compile(r"(?:&&|\|\|?)\s*$")
ONE_PATTERN = r"""(?:[^\s()|;&<>'"`$]+|"[^"]*"|'[^']*')"""
CASE_PATTERN = re.compile(rf"\s*\(?{ONE_PATTERN}(?:\s*\|\s*{ONE_PATTERN})*\)")
FUNCTION = re.compile(r"\s*[^\s()'\"]+\s*\(\s*\)")
QUOTED_WORD = re.compile(r"""\s*(["'])(.*?)\1(?=$|[\s;&|()<>])""")
ASSIGNMENT = re.compile(r"[A-Za-z_]\w*(\[[^\]]*\])?\+?=")
SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]+:")
PLACE_SUFFIX = re.compile(r"(::[\w\[\]-]+|:\d+(?:[-:]\d+)*|#[\w-]*)+$")  # `file.py:12`, `file.md#part`
REDIRECTION = re.compile(r"\d*[<>](?![^<>\s]*>)")  # `2>x`, not the placeholder `<name>`
# An escape, a quoted word or a comment stays. An ANSI-C string `$'..'` can hold `\'`, which the Bash reader does not know.
ANSI_C = re.compile(r"""(?P<kept>\\.|'[^']*'|"(?:\\.|[^"\\])*"|(?<![^\s;&|()])#[^\n]*)|\$'(?:\\.|[^'\\])*'""", re.DOTALL)
CASE_OPENS = re.compile(r"(?<![\w-])case\s.+?\sin(?![\w-])")
CASE_CLOSES = re.compile(r"(?<![\w-])esac(?![\w-])")
ESCAPE = re.compile(r"\\([!-/:-@\[-`{-~])")  # a backslash before punctuation
LINE_SUFFIX = re.compile(r":\d+(?:[-:]\d+)*$")
# One pass over the text of one block, so a link in a code span is none. A link is found by its `](target)`, so its text can hold
# brackets of any depth. A reference definition ends its line.
TITLE = r"""(?:"[^"\n]*"|'[^'\n]*'|\([^()\n]*\))"""
INLINE = re.compile(
    r"(?P<escape>\\.)"
    r"|<!--.*?-->"
    r"|(?<!`)(?P<ticks>`+)(?!`)(?P<span>.+?)(?<!`)(?P=ticks)(?!`)"
    r"|^[ \t]*(?:(?:[-*+]|\d{1,9}[.)])[ \t]+)?\[(?!\^)[^\[\]\n]*[^\[\]\s][^\[\]\n]*\]:[ \t]+"
    r"(?P<definition><[^<>\n]*>|\S+)(?=(?:[ \t]+" + TITLE + r")?[ \t]*$)"
    r"|\]\([ \t]*(?P<target><[^<>\n]*>|(?:[^()\s]|\([^()\s]*\))+)(?:\s+" + TITLE + r")?[ \t]*\)",
    re.DOTALL | re.MULTILINE)
HEADING = re.compile(r"[ \t]*#{1,6}(?:[ \t]|$)")
TABLE_RULE = re.compile(r"(?=.*\|)[ \t]*\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*(?::?-+:?[ \t]*)?)*$")  # `--|:-:`
RAW_HTML = re.compile(r"[ \t]*<(pre|script|style|textarea)(?=[\s>]|$)", re.IGNORECASE)


def missing(path):
    """True when nothing is at `path`. A path that cannot be reached is not known to be missing."""
    try:
        os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except (OSError, ValueError):
        return False
    return False


def not_checked(target):
    """A target with a placeholder character, or a URL (spec 6.6)."""
    return bool(PLACEHOLDER & set(target)) or "://" in target


def at(target, base):
    """The path that `target` names from the folder `base`."""
    return os.path.join(base, os.path.expanduser(target))


def dead_path(word, bases):
    """True when `word` has the form of a path (spec 6.6 and B16) and nothing is there."""
    if not_checked(word):
        return False
    if word.startswith("~/"):
        places = [os.path.expanduser(word)]
    elif word.startswith("/"):
        first = next((part for part in word.split("/") if part), None)
        if first is None or not os.path.isdir("/" + first):
            return False
        places = [word]
    elif "/" in word:
        first = word.split("/", 1)[0]
        places = [os.path.join(base, word) for base in bases if not missing(os.path.join(base, first))]
    else:
        return False
    stripped = [PLACE_SUFFIX.sub("", place) for place in places]
    return bool(places) and all(missing(place) for place in places + stripped)


def dead_link(target, folder):
    """True when a relative Markdown link names nothing."""
    place = LINE_SUFFIX.search(target.split("#")[0])
    if place and {".", "/"} & set(target[:place.start()]):  # `file.md:12`, not `tel:123`
        target = target[:place.start()]
    if not_checked(target) or target.startswith(("/", "#", "~")) or SCHEME.match(target):
        return False
    path = urllib.parse.unquote(ESCAPE.sub(r"\1", target.split("#")[0].split("?")[0]))
    return bool(path) and missing(os.path.join(folder, path))


def words_of(line):
    """The words of a command line, without quotes and without its comment."""
    try:
        return shlex.split(line, comments=True)
    except ValueError:
        return line.split()


def cut_operators(word):
    """The word up to an operator. A word with a `<placeholder>` stays whole."""
    return word if re.search(r"<[^<>]*>", word) else re.split(r"[;&|<>)]" if "(" not in word else r"[;&|<>]", word)[0]


def command_word(line, in_case):
    """The command that the first word of a line names, or None when the word is no command name."""
    if (in_case and CASE_PATTERN.match(line)) or FUNCTION.match(line):
        return None
    quoted = QUOTED_WORD.match(line)
    if quoted:  # its quotes end it, also before an operator
        return None if ASSIGNMENT.match(quoted.group(2)) else quoted.group(2) or None
    words = words_of(line)
    if not words or words[0].startswith(("|", "&", ";", ")", "`")) or REDIRECTION.match(words[0]) or ASSIGNMENT.match(words[0]):
        return None
    if words[0].startswith("((") or words[0].endswith(")") and "(" not in words[0]:  # arithmetic, or a case pattern
        return None
    word = cut_operators(words[0].lstrip("("))
    if "(" in word:  # a function definition
        return None
    return word or None


def dead_command(word, bases):
    """True when no keyword, builtin, program on the PATH or existing path has this name (spec 6.6)."""
    if not_checked(word) or word in SHELL_WORDS:
        return False
    if "/" not in word and not word.startswith("~") and shutil.which(word):
        return False
    return all(missing(at(word, base)) for base in bases)


def dead_scripts(line, scripts):
    """Each `npm run <name>` (also pnpm and yarn) of a command line whose script no tracked package.json has."""
    if scripts is None:  # a package.json cannot be read, so no script is known to be missing
        return
    words = words_of(line)
    for index, word in enumerate(words[:-2]):
        if word.lstrip("(") not in MANAGERS or words[index + 1] != "run":
            continue
        rest = iter(words[index + 2:])
        for name in rest:
            if name in MANAGER_VALUE_FLAGS:
                next(rest, None)
            elif not name.startswith("-"):
                name = cut_operators(name)
                if name and not not_checked(name) and name not in scripts:
                    yield f"{word.lstrip('(')} run {name}"
                break


def arrays(audit, text):
    """(start, end) of each array of a shell text: a `(` after `=` to its `)`."""
    found, depth, opened = [], 0, 0
    for kind, start, _, _ in audit._units(text, tolerant=True):
        if kind != "char":
            continue
        if text[start] == "(" and (depth or text[start - 1:start] == "="):
            opened, depth = opened if depth else start, depth + 1
        elif text[start] == ")" and depth:
            depth -= 1
            if not depth:
                found.append((opened, start))
    return found + ([(opened, len(text))] if depth else [])


def code_of(audit, line):
    """The line without its comment, or None when it has one and so continues no line with a backslash."""
    start = next((start for kind, start, _, _ in audit._units(line, tolerant=True) if kind == "comment"), None)
    if start is None:
        return line
    cut = line[:start].rstrip()
    return cut if TRAILING_OPERATOR.search(cut) else None


def command_lines(body):
    """(index, line) of each line of a shell block that starts a command: no comment, continuation or heredoc line (spec 6.6). In a
    block with `$ ` prompts, only the prompt lines are commands: the others are output."""
    original = body.split("\n")
    body = ANSI_C.sub(lambda found: found.group() if found.group("kept") else re.sub(r"[^\n]", "_", found.group()), body)
    lines = body.split("\n")  # read in place of the original lines; the same length
    audit = shell_reader()
    kept = lines_outside_heredocs(audit, body, open_is_data=True)
    if any(line.lstrip().startswith("$ ") for _, line in kept):
        # without the prompts, a heredoc of a prompt line ends at its end word
        stripped = [line.lstrip()[2:] if line.lstrip().startswith(("$ ", "> ")) else line for line in lines]
        for index, line in lines_outside_heredocs(audit, "\n".join(stripped), open_is_data=True):
            if lines[index].lstrip().startswith("$ "):
                yield index, original[index].lstrip()[2:]
        return
    text = "\n".join(line for _, line in kept)
    inside = [(start, end) for kind, start, end, _ in audit._units(text, tolerant=True)
              if kind in ("single", "double", "backtick", "paren")]
    inside += arrays(audit, text)
    offset = 0
    for index, line in kept:
        start, offset = offset, offset + len(line) + 1
        if any(low < start < high for low, high in inside):
            continue
        before = code_of(audit, lines[index - 1]) if index else ""
        continued = before is not None and (
            (len(before) - len(before.rstrip("\\"))) % 2 == 1 or bool(TRAILING_OPERATOR.search(before)))
        if not continued and line.strip() and not line.lstrip().startswith("#"):
            yield index, original[index]


def unquote_block(line, depth):
    """The line without `depth` quote markers, or None when it has fewer: then its quote ended."""
    for _ in range(depth):
        found = QUOTE_MARK.match(line)
        if found is None:
            return None
        line = line[found.end():]
    return line


def parts(text):
    """([(number of the first line, text) of each block of the prose], [(number of the first line, body) of each shell block]). No
    code span, link or comment crosses a block. A block of the prose has no quote markers."""
    prose, blocks, fence = [], [], None
    open_block, table, quoted = None, False, 0  # the lines of the open prose block, and the quote depth of the line before
    blank, code, in_list, empty = True, False, False, True  # for indented code blocks, outside a fence; `empty`: no prose before
    raw = comment = None  # (tag, quote depth) of an open raw HTML block, and the quote depth of an open comment block

    def close():
        marker, language, indent, depth, first, body = fence
        if language in LANGUAGES:
            blocks.append((first, "\n".join(body)))

    def add(number, line):
        nonlocal open_block, empty
        if open_block is None:
            open_block = []
            prose.append((number, open_block))
        open_block.append(line)
        empty = False

    def end():
        nonlocal open_block, empty
        open_block, empty = None, True

    for number, line in enumerate(text.split("\n"), 1):
        if fence is not None:
            marker, language, indent, depth, first, body = fence
            inner = unquote_block(line, depth)
            if inner is not None:
                found = FENCE.fullmatch(inner)
                if found and found.group(1).startswith(marker) and not found.group(2).strip():
                    close()
                    fence, blank = None, True  # code can follow with no empty line
                else:
                    body.append(inner[min(indent, len(inner) - len(inner.lstrip())):])
                continue
            close()  # the quote ended, so its block ended
            fence, blank = None, True
        depth, inner = 0, line
        while found := QUOTE_MARK.match(inner):
            depth, inner = depth + 1, inner[found.end():]
        deeper, quoted = depth > quoted, depth
        if raw and depth >= raw[1]:
            if f"</{raw[0]}>" in inner.lower():
                raw, blank = None, True
            continue
        raw = None  # the quote ended, so its block ended
        if comment is not None and depth >= comment:
            if "-->" not in inner:
                continue
            comment, blank, inner = None, True, inner.split("-->", 1)[1].lstrip()  # the rest of the line is read
        comment = None
        if not inner.strip():
            blank, table = True, False
            end()
            continue
        if deeper:
            end()
        width = len(inner.expandtabs(4)) - len(inner.expandtabs(4).lstrip())
        code = width >= 4 and not in_list and (blank or code)
        blank = False
        if code:
            table = False
            end()
            continue
        start = 0  # a block can open on the line of a list item
        while item := LIST_ITEM.match(inner, start):
            start = item.end()
        tag, found = RAW_HTML.match(inner, start), FENCE.fullmatch(inner, start)
        if found and found.group(1)[0] == "`" and "`" in found.group(2):
            found = None
        opens_comment = inner[start:].lstrip().startswith("<!--") and "-->" not in inner
        if start or tag or found or opens_comment:
            table = False
            end()
            in_list = in_list or bool(start)
        if opens_comment:
            comment = depth
        elif tag:
            name = tag.group(1).lower()
            raw = None if f"</{name}>" in inner.lower() else (name, depth)
        elif found:
            language = (found.group(2).split() or [""])[0].lower()
            fence = (found.group(1), language, start or len(inner) - len(inner.lstrip()), depth, number + 1, [])
        elif TABLE_RULE.match(inner):  # the line before is the header of the table
            if open_block and len(open_block) > 1:
                header = open_block.pop()
                end()
                add(number - 1, header)
            table = True
            end()
        else:
            alone = table or bool(HEADING.match(inner)) or inner.lstrip().startswith("|")  # a row or a heading is its own block
            if alone:
                end()
            was_empty = empty
            add(number, inner)
            if alone:
                end()
            if LIST_ITEM.match(inner):
                in_list = True
            elif HEADING.match(inner):
                in_list, blank = False, True  # code can follow a heading with no empty line
            elif width == 0 and was_empty:
                in_list = False
    if fence is not None:  # a fence with no end goes to the end of the text
        close()
    return [(first, "\n".join(lines)) for first, lines in prose], blocks


def path_with_spaces(words, whole):
    """True when a span with spaces is one path: its first word has no file extension, it ends like a file or a folder, and it holds
    no option and no placeholder."""
    if len(words) == 1 or words[1].startswith("-") or not_checked(whole):
        return False
    first, end = words[0], PLACE_SUFFIX.sub("", whole)
    return not first.endswith("/") and "." not in os.path.basename(first) and bool(re.search(r"(\.\w+|/)$", end))


def span_targets(content, bases, scripts):
    words = content.split()
    if not words:
        return
    # a path with a space is the whole span; else the span is a command, and its first word is checked when it is a path
    whole = content.strip()
    if dead_path(words[0], bases) and all(missing(at(name, base)) for name in (whole, PLACE_SUFFIX.sub("", whole))
                                          for base in bases):
        yield whole if path_with_spaces(words, whole) else words[0]
    yield from dead_scripts(content, scripts)


def prose_targets(block, folder, bases, scripts):
    """(position, target) of each dead target of one block."""
    for found in INLINE.finditer(block):
        position = found.start()
        if found.group("span") is not None:
            for target in span_targets(found.group("span").replace("\n", " "), bases, scripts):
                yield position, target
        elif found.group("definition") is not None or (found.group("target") is not None and "[" in block[:position]):
            target = found.group("definition") or found.group("target")
            if target.startswith("<") and target.endswith(">"):  # the delimiters are no part of the target
                target = target[1:-1]
            if dead_link(target, folder):
                yield position, target


def dead_targets(text, folder, root, scripts):
    """[(target, line number, line)] of one text, each target once. `folder` is the folder of the text, `root` the repo root and
    `scripts` the script names of the tracked package.json files, or None when they are not known."""
    bases = (root, folder)
    prose, blocks = parts(text)
    found = [(first + block.count("\n", 0, position), target) for first, block in prose
             for position, target in prose_targets(block, folder, bases, scripts)]
    for first, body in blocks:
        cases = 0  # open `case` statements: only there is `name)` a pattern
        for index, line in command_lines(body):
            cases = max(0, cases + len(CASE_OPENS.findall(line)) - len(CASE_CLOSES.findall(line)))
            word = command_word(line, cases)
            if word and dead_command(word, bases):
                found.append((first + index, word))
            found.extend((first + index, target) for target in dead_scripts(line, scripts))
    lines, seen = text.split("\n"), {}
    for number, target in sorted(found, key=lambda item: item[0]):
        seen.setdefault(target, (target, number, lines[number - 1].strip()))
    return masked_targets(text, list(seen.values()))


def masked_targets(text, found):
    """The findings with what `redact` hides in the whole text hidden too: a rule can need more than one line (spec 7.3)."""
    kept = {line.strip() for line in redact(text).split("\n")}
    result = []
    for target, number, line in found:
        if line not in kept:
            line = redact(line) if redact(line) in kept else MASK
            target = redact(target) if redact(target) in line else MASK
        result.append((target, number, line))
    return result


def script_names(files):
    """(the script names of these package.json files, or None when one cannot be read; the reasons)."""
    names, reasons = set(), []
    for path in files:
        try:
            with open(path, encoding="utf-8-sig") as handle:  # npm reads a file with a byte order mark
                data = json.load(handle)
            names.update(dict(data.get("scripts") or {}))
        except FileNotFoundError:
            continue  # tracked and removed
        except (OSError, ValueError, TypeError, AttributeError, RecursionError) as problem:
            reasons.append(f"cannot read {path}: {problem}")
    return (None if reasons else names), reasons
