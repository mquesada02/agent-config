"""The dead-link scan (spec #1330, 6.6): the dead paths, links and commands of Markdown texts. `postmortem_texts.py` says which
texts are scanned. The CommonMark parser `markdown-it` reads the Markdown: its blocks, links and code spans (spec 1.3). A command
inside a text is not a Bash call: it follows 6.6 and section 12. Heredocs and quotes of a fenced block are read with the Bash
reader of this repo.
"""
import errno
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
NAME_BYTES = 255  # the longest name of a file, in bytes
MANAGERS = ("npm", "pnpm", "yarn")
MANAGER_VALUE_FLAGS = ("-w", "--workspace", "--prefix")
TRAILING_OPERATOR = re.compile(r"(?:&&|\|\|?)\s*$")
ONE_PATTERN = r"""(?:[^\s()|;&<>'"`$]+|"[^"]*"|'[^']*')"""
CASE_PATTERN = re.compile(rf"\s*\(?{ONE_PATTERN}(?:\s*\|\s*{ONE_PATTERN})*\)")
FUNCTION = re.compile(r"\s*[^\s()'\"]+\s*\(\s*\)")
QUOTED_WORD = re.compile(r"""\s*(["'])(.*?)\1(?=$|[\s;&|()<>])""")
ASSIGNMENT = re.compile(r"[A-Za-z_]\w*(\[[^\]]*\])?\+?=")
SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]+:")
PLACE_SUFFIX = re.compile(r"(::?[\w\[\],-]+|#[\w-]*)+$")  # `file.py:12`, `:3,5`, `:L12`, `::name`, `file.md#part`
REDIRECTION = re.compile(r"\d*[<>](?![^<>\s]*>)")  # `2>x`, not the placeholder `<name>`
# An escape, a quoted word or a comment stays. An ANSI-C string `$'..'` can hold `\'`, which the Bash reader does not know. One on
# one line is masked; so the mask never takes the end line of a heredoc.
ANSI_C = re.compile(r"""(?P<kept>\\.|'[^']*'|"(?:\\.|[^"\\])*"|(?<![^\s;&|()])#[^\n]*)|\$'(?:\\[^\n]|[^'\\\n])*'""", re.DOTALL)
# An escape or a quoted word stays. A comment starts only where a word starts.
COMMENT = re.compile(r"""(?P<kept>\\.|'[^']*'|"(?:\\.|[^"\\])*")|(?<![^\s;&|()])#.*""")
CASE_OPENS = re.compile(r"(?<![\w-])case\s.+?\sin(?![\w-])")
CASE_CLOSES = re.compile(r"(?<![\w-])esac(?![\w-])")


def missing(path):
    """True when nothing is at `path`. A path that cannot be reached is not known to be missing."""
    try:
        os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError as problem:
        # a longer name is no file; a whole path over its own limit, with the same error, can be one
        return problem.errno == errno.ENAMETOOLONG and any(len(os.fsencode(part)) > NAME_BYTES for part in path.split("/"))
    except ValueError:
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
    """Whether a link of a text is dead (spec 6.6)."""
    place = PLACE_SUFFIX.search(target.split("#")[0])
    if place and {".", "/"} & set(target[:place.start()]):  # `file.md:12`, not `tel:123`
        target = target[:place.start()]
    if not_checked(target) or target.startswith(("/", "#", "~")) or SCHEME.match(target):
        return False
    path = urllib.parse.unquote(target.split("#")[0].split("?")[0])
    return bool(path) and missing(os.path.join(folder, path))


def words_of(line):
    """The words of a command line. A line with a quote that does not close is split at its spaces."""
    line = COMMENT.sub(lambda found: found.group("kept") or "", line)
    if (len(line) - len(line.rstrip("\\"))) % 2:  # the backslash that continues the line is no part of a word
        line = line[:-1]
    try:
        return shlex.split(line)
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
    """Whether the command of a shell line is dead (spec 6.6)."""
    if not_checked(word) or word in SHELL_WORDS:
        return False
    if "/" not in word and not word.startswith("~") and shutil.which(word):
        return False
    return all(missing(at(word, base)) for base in bases)


def dead_scripts(line, scripts):
    """The dead script runs of a command line (spec 6.6)."""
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
    """The line without its comment. None when it has a comment with no `&&`, `||` or `|` before it: such a line continues no
    line."""
    start = next((start for kind, start, _, _ in audit._units(line, tolerant=True) if kind == "comment"), None)
    if start is None:
        return line
    cut = line[:start].rstrip()
    return cut if TRAILING_OPERATOR.search(cut) else None


def command_lines(body):
    """(index, line) of the lines of a shell block that are checked as commands (spec 6.6). In a block with `$ ` prompts, these are
    prompt lines."""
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


def path_with_spaces(words, whole):
    """Whether a span with spaces is read as one path, and not as a command with its arguments."""
    if len(words) == 1 or any(word.startswith("-") for word in words[1:]) or not_checked(whole):
        return False
    first, end = words[0], PLACE_SUFFIX.sub("", whole)
    return not first.endswith("/") and "." not in os.path.basename(first) and bool(re.search(r"(\.\w+|/)$", end))


def span_targets(content, bases, scripts):
    words = content.split()
    if not words:
        return
    # a path with a space is the whole span; else the span is a command, and its first word is checked when it is a path
    whole = content.strip()
    if path_with_spaces(words, whole) and not any(os.path.isfile(at(words[0], base)) for base in bases):
        if dead_path(whole, bases):
            yield whole
    elif dead_path(words[0], bases) and all(missing(at(name, base)) for name in (whole, PLACE_SUFFIX.sub("", whole))
                                            for base in bases):
        yield words[0]
    yield from dead_scripts(content, scripts)


def placed(rule):
    """The inline rule of the parser, which also notes on its tokens the source line, counted in their block, and whether a link is
    a footnote use (`[^1]`). The parser gives neither."""
    def noted(state, silent):
        start, count = state.pos, len(state.tokens)
        found = rule(state, silent)
        if found and not silent:
            footnote = False
            label = start + 1 if state.src[start] == "!" else start
            if state.src[label] == "[":
                end = state.md.helpers.parseLinkLabel(state, label)
                if not (state.src[end + 1:end + 2] == "(" and state.pos > end + 1):  # a reference link, not an inline link
                    second = state.src[end + 2:state.pos - 1] if state.src[end + 1:end + 2] == "[" else ""
                    footnote = (second or state.src[label + 1:end]).startswith("^")
            line = state.src.count("\n", 0, start)
            for token in state.tokens[count:]:
                token.meta.setdefault("line", line)
                token.meta.setdefault("footnote", footnote)
        return found
    return noted


def markdown_parser():
    """The CommonMark parser (spec 1.3). It is loaded here only: no other part of the script needs the package."""
    from markdown_it import MarkdownIt
    from markdown_it.rules_inline import autolink, backtick, image, link
    parser = MarkdownIt("commonmark")
    parser.normalizeLink = lambda url: url  # a target keeps the form of the text, as a file name on the disk does
    for name, rule in (("autolink", autolink), ("backticks", backtick), ("image", image), ("link", link)):
        parser.inline.ruler.at(name, placed(rule))
    return parser


def inline_targets(tokens, folder, bases, scripts):
    """(line in the block, target) of each dead target of the inline tokens of one block. The line is that where the link or the
    code span starts (spec section 12, "line of #1341")."""
    for token in tokens:
        if token.type == "code_inline":
            for target in span_targets(token.content, bases, scripts):
                yield token.meta["line"], target
        elif token.type in ("link_open", "image"):
            line, target = token.meta["line"], token.attrGet("href" if token.type == "link_open" else "src")
            if not token.meta["footnote"] and dead_link(target, folder):
                yield line, target
            for inner, found in inline_targets(token.children or [], folder, bases, scripts):  # the text of an image
                yield line + inner, found


def shell_targets(body, bases, scripts):
    """(line index, target) of each dead command and script name of a shell block."""
    cases = 0  # open `case` statements: only there is `name)` a pattern
    for index, line in command_lines(body):
        cases = max(0, cases + len(CASE_OPENS.findall(line)) - len(CASE_CLOSES.findall(line)))
        word = command_word(line, cases)
        if word and dead_command(word, bases):
            yield index, word
        for target in dead_scripts(line, scripts):
            yield index, target


def block_start(token, lines):
    """The line of the first line of an inline block. The parser strips its content, also of a line of a Unicode space only."""
    first = token.content.split("\n")[0]
    return next((n for n in range(*token.map) if first in lines[n]), token.map[0])


def markdown_targets(parser, text, folder, bases, scripts):
    """(line index, target) of each dead target of a text."""
    env, lines = {}, text.split("\n")
    for token in parser.parse(text, env):
        if token.type == "inline":
            start = block_start(token, lines)
            for line, target in inline_targets(token.children, folder, bases, scripts):
                yield start + line, target
        elif token.type == "fence" and (token.info.split() or [""])[0].lower() in LANGUAGES:
            for index, target in shell_targets(token.content, bases, scripts):
                yield token.map[0] + 1 + index, target
    # a reference definition gives no token, used or not
    for reference in (*env.get("references", {}).items(), *((entry["label"], entry) for entry in env.get("duplicate_refs", ()))):
        label, definition = reference
        if not label.startswith("^") and dead_link(definition["href"], folder):  # `[^1]: text` is a footnote
            yield definition["map"][0], definition["href"]


def dead_targets(text, folder, root, scripts, parser):
    """[(target, line number, line)] of one text, each target once. `folder` is the folder of the text, `root` the repo root,
    `scripts` the script names of the tracked package.json files, or None when they are not known, and `parser` that of
    `markdown_parser`."""
    lines, seen = text.split("\n"), {}
    for index, target in sorted(markdown_targets(parser, text, folder, (root, folder), scripts), key=lambda item: item[0]):
        seen.setdefault(target, (target, index + 1, lines[index].strip()))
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
