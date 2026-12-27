"""The texts of a run (spec #1330, 6.6, 7.3 and 7.5): the texts in scope, the texts that a used row loaded, the texts of the
dead-link scan and the text batches. `postmortem.py` imports this module and gives it the folders of the repo and of the config.
"""
import os
import stat

from postmortem_events import BATCH_BYTES, redact, within
from postmortem_links import dead_targets, markdown_parser, missing, script_names

MARKDOWN = (".md", ".markdown")
SYNTHETIC_FOLDERS = frozenset(("tests", "evals", "fixtures"))  # spec 11.7


def is_file(path, problems):
    """True for a file that is there. A file that cannot be reached is a problem."""
    try:
        return stat.S_ISREG(os.stat(path).st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError as problem:
        problems.append(f"cannot read {path}: {problem}")
        return False


def walk_markdown(folder, problems):
    """The Markdown files below `folder`, also behind links to folders. Each real folder once."""
    def failed(problem):
        if not isinstance(problem, (FileNotFoundError, NotADirectoryError)):
            problems.append(f"cannot read {problem.filename}: {problem}")

    seen = set()
    for current, folders, files in os.walk(folder, onerror=failed, followlinks=True):
        real = os.path.realpath(current)
        if real in seen:
            folders.clear()
            continue
        seen.add(real)
        folders.sort()
        for name in sorted(files):
            path = os.path.join(current, name)
            if name.lower().endswith(MARKDOWN) and is_file(path, problems):
                yield path


class Texts:
    """The texts of one run. `tracked` maps a repo (its main checkout) to the files that git tracks there, or None when git fails.
    `config_repo` is the config folder when it is a config repo (spec 1.6), else None."""

    def __init__(self, main, memory, config, config_repo, tracked):
        self.main, self.memory, self.config, self.config_repo, self.tracked = main, memory, config, config_repo, tracked
        self.problems, self.unlisted, self.scan_problem = [], set(), None
        self.files = {repo: self.tracked_files(repo) for repo in {main, config_repo} if repo}

    def tracked_files(self, repo):
        names = self.tracked(repo)
        if names is None:
            self.problems.append(f"git cannot list the files of {repo}")
            self.unlisted.add(repo)
        return [os.path.join(repo, name) for name in names or ()]

    def tracked_markdown(self, repo):
        return [path for path in self.files.get(repo, ()) if path.lower().endswith(MARKDOWN) and is_file(path, self.problems)]

    def global_rules(self):
        path = os.path.join(self.config, "CLAUDE.md")
        return [path] if is_file(path, self.problems) else []

    def readable_names(self, paths):
        """The paths that the list of the texts can hold: valid UTF-8 on one line. Each other one is a problem (spec section 12, "file
        names of #1341", and the same for a line break)."""
        for path in paths:
            # a lone surrogate, from a name that is not valid UTF-8, turns into `?`
            if path.encode("utf-8", "replace").decode("utf-8") != path or path.splitlines() != [path]:
                self.problems.append(f"the name of a text is not valid UTF-8 or holds a line break, so it is left out: {ascii(path)}")
                continue
            yield path

    def in_scope(self):
        """The texts in scope (spec 7.5), each real file once."""
        found = [*walk_markdown(self.memory, self.problems), *self.tracked_markdown(self.main), *self.global_rules(),
                 *self.tracked_markdown(self.config_repo), *walk_markdown(os.path.join(self.config, "skills"), self.problems),
                 *walk_markdown(os.path.join(self.main, ".claude", "skills"), self.problems)]
        unique = {}
        for path in self.readable_names(found):
            unique.setdefault(os.path.realpath(path), path)
        return list(unique.values())

    def scanned(self):
        """The path of each text of the dead-link scan (spec 6.6)."""
        groups = [(self.memory, walk_markdown(self.memory, self.problems)), (self.main, self.tracked_markdown(self.main)),
                  (self.main, walk_markdown(os.path.join(self.main, ".claude", "skills"), self.problems))]
        if self.config_repo == self.main:  # a run on the config repo
            groups += [(self.config, self.global_rules()), (self.config, walk_markdown(os.path.join(self.config, "skills"), self.problems))]
        seen = set()
        for base, paths in groups:
            for path in self.readable_names(paths):
                folders = os.path.relpath(os.path.dirname(path), base).split(os.sep)
                real = os.path.realpath(path)
                if real not in seen and not SYNTHETIC_FOLDERS.intersection(folders):
                    seen.add(real)
                    yield path

    def dead_links(self):
        """[(path of a text, its dead targets)]. When the parser cannot be loaded, none, and `scan_problem` says why."""
        try:
            parser = markdown_parser()
        except Exception as problem:  # a package that does not load can raise any error (spec section 12, "parser of #1341")
            self.scan_problem = f"cannot load markdown_it: {problem}"
            return []
        scripts, reasons = script_names([path for path in self.files.get(self.main, ()) if os.path.basename(path) == "package.json"])
        self.problems.extend(reasons)
        if self.main in self.unlisted:  # the package.json files are not known
            scripts = None
        found = []
        for path in self.scanned():
            text = read_text(path, self.problems)
            targets = [] if text is None else dead_targets(text, os.path.dirname(path), self.main, scripts, parser)
            if targets:
                found.append((path, targets))
        return found


def read_text(path, problems):
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as handle:
            return handle.read()
    except OSError as problem:
        problems.append(f"cannot read {path}: {problem}")
        return None


def used_texts(loads, paths, main, worktrees, parents, config):
    """The texts of `paths` that a used row loaded. `loads` holds ("path", path), ("userSettings", name), ("projectSettings", name)
    and ("Skill", name)."""
    by_real = {os.path.realpath(path): path for path in paths}
    trees = sorted((os.path.realpath(tree) for tree in worktrees[1:]), key=len, reverse=True)
    parents = sorted((os.path.realpath(parent) for parent in parents), key=len, reverse=True)

    def of_main(path):
        """A path in a worktree of the repo stands for the same file in the main checkout, also in a
        removed worktree below a known worktree parent."""
        real = os.path.realpath(path)
        for tree in trees:
            if within(real, tree):
                return os.path.join(main, os.path.relpath(real, tree))
        for parent in parents:
            if within(real, parent) and real != parent:
                first, _, rest = os.path.relpath(real, parent).partition(os.sep)
                if rest and missing(os.path.join(parent, first)):
                    return os.path.join(main, rest)
        return real

    def skill(folder, name):
        return by_real.get(os.path.realpath(os.path.join(folder, "skills", name, "SKILL.md")))

    repo_skills, found = os.path.join(main, ".claude"), set()
    for source, value in loads:
        if source == "path":
            try:
                found.add(by_real.get(os.path.realpath(of_main(value))))
            except ValueError:  # a text with a NUL or a lone surrogate is no path, so it names no text
                continue
        elif source == "userSettings":
            found.add(skill(config, value))
        elif source == "projectSettings":
            found.add(skill(repo_skills, value))
        elif ":" not in value:  # a plugin prefix is not in scope; the repo comes first
            found.add(skill(repo_skills, value) or skill(config, value))
    return [path for path in paths if path in found]


# ---- the text batches ----

def size(text):
    return len(text.encode("utf-8", "replace"))


def pieces(text, limit):
    """The text in pieces of at most `limit` bytes, cut after a line when a line fits."""
    piece, used = [], 0
    for line in text.splitlines(keepends=True):
        while size(line) > limit:
            head = line.encode("utf-8", "replace")[:limit].decode("utf-8", "ignore")
            if piece:
                yield "".join(piece)
                piece, used = [], 0
            yield head
            line = line[len(head):]
        if used + size(line) > limit:
            yield "".join(piece)
            piece, used = [], 0
        piece.append(line)
        used += size(line)
    if piece:
        yield "".join(piece)


def text_batches(texts):
    """{batch name: content} of [(path, masked content)]: whole texts up to the limit, a longer text in parts (spec 7.5)."""
    batches, open_batch = [], False
    for path, content in texts:
        block = f"## {path}\n\n{content}\n\n"
        if size(block) > BATCH_BYTES:
            room = BATCH_BYTES - size(f"## {path} (part 999999 of 999999)\n\n\n\n")
            found = list(pieces(content, room))
            batches += [f"## {path} (part {number} of {len(found)})\n\n{piece}\n\n" for number, piece in enumerate(found, 1)]
            open_batch = False
        elif open_batch and size(batches[-1]) + size(block) <= BATCH_BYTES:
            batches[-1] += block
        else:
            batches.append(block)
            open_batch = True
    return {f"texts-{number}.md": batch for number, batch in enumerate(batches, 1)}


def text_files(paths, out):
    """The files of the command `texts`: a masked copy of each text, the index and the batches. Returns (files, output data)."""
    problems, copies, texts, unreadable = [], {}, [], []
    for path in paths:
        content = read_text(path, problems) if is_file(path, problems) else None
        if content is None:
            unreadable.append(path)
            continue
        content = redact(content)
        tail = os.path.basename(path).encode("utf-8", "replace")[-80:].decode("utf-8", "ignore")  # a file name has a byte limit
        name = f"text-{len(copies) + 1:03d}-{tail}"
        copies[name] = content
        texts.append((path, content))
    batches = text_batches(texts)
    index = "".join(f"- {os.path.join(out, name)} : {path}\n" for name, (path, _) in zip(copies, texts))
    data = {"batches": list(batches), "files": list(copies), "unreadable": unreadable}
    return {**copies, **batches, "texts-index.md": "# The texts of this run: copy : original\n\n" + index}, data
