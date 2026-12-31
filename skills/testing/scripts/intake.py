#!/usr/bin/env python3
"""Read the repo test rules file, detect the repo test facts and print one JSON object.

Usage: python3 intake.py <repo root> [file ...]

Prints {"rules": {...}, "detected": {...}}. "rules" is the check of docs/agents/testing.md.
"rules.invalid_settings" lists {path, message} for each invalid optional key of [[groups]] and
[layout.<language>]; the key is dropped from "rules.settings".
"detected" holds "languages" (name, root, manifest), "entries" (the language entry of each
[file ...] argument: rust, typescript, python or general), "roles" (the role of each [file ...]
argument: support, test, product, interface or other), "large_tools" (for each added kind, the
tools found), "path_patterns" (per language, the candidate paths of the test files as {pattern, count},
the highest count first) and "facts" (per language, each fact is {value, status, source}). The script reads files only: no network, no gh, no child process,
and it never runs repo code. Needs Python 3.11 or newer (tomllib).
Exit code: 0 when the rules file was read (or does not exist), 1 when "rules.error"
is set (the JSON is still printed), 2 for a usage error (also a file outside the repo root).
"""
import ast
import collections
import configparser
import datetime
import fnmatch
import glob
import json
import math
import os
import posixpath
import re
import shlex
import sys
import tomllib

SECTIONS = ("languages", "commands", "groups", "runner", "layout", "libraries")
ARRAY_SECTIONS = ("languages", "groups")
PER_LANGUAGE_SECTIONS = ("commands", "runner", "layout", "libraries")
LANGUAGES = ("rust", "typescript", "python")
CATALOG = {
    "ASSERT-01": "critical",
    "ASSERT-02": "critical",
    "ASSERT-03": "critical",
    "RUN-01": "critical",
    "RS-01": "critical",
    "LRG-02": "critical",
    "RUN-02": "required",
    "RUN-03": "required",
    "RUN-04": "required",
    "PAR-01": "required",
    "PAR-02": "required",
    "GRP-01": "required",
    "TS-01": "required",
    "LRG-01": "required",
    "NAME-01": "suggestion",
    "RUN-05": "suggestion",
    "DBL-01": "suggestion",
}
RULES_FILE = os.path.join("docs", "agents", "testing.md")
TOML_OPEN = re.compile(r"^```toml(?:\s.*)?$")
POSITION = re.compile(r"\s*\(at (?:line \d+, column \d+|end of document)\)$")
FENCE_CLOSE = re.compile(r"^```\s*$")


def unique(items):
    return list(dict.fromkeys(items))


def result(found, settings=None, missing=None, without_reason=None, unknown=None, error=None, invalid=None):
    # An absent `missing` means all six sections are missing: no file, no toml block or a read error.
    return {
        "found": found,
        "settings": settings or {},
        "missing_sections": list(SECTIONS) if missing is None else missing,
        "disabled_without_reason": without_reason or [],
        "unknown_ids": unknown or [],
        "invalid_settings": invalid or [],
        "error": error,
    }


def failure(message, line):
    return result(True, error={"message": message, "line": line})


Block = collections.namedtuple("Block", "opening content closed")


def toml_blocks(lines):
    """Each `toml` fenced block: the 1-based line of its opening fence, its content lines
    and whether it is closed."""
    blocks = []
    index = 0
    while index < len(lines):
        if TOML_OPEN.match(lines[index]):
            start = index
            index += 1
            content = []
            while index < len(lines) and not FENCE_CLOSE.match(lines[index]):
                content.append(lines[index])
                index += 1
            blocks.append(Block(start + 1, content, index < len(lines)))
        index += 1
    return blocks


def parse_error_line(error, content):
    line = getattr(error, "lineno", None)
    if line is None:
        match = re.search(r"line (\d+)", str(error))
        line = int(match.group(1)) if match else len(content)
    return line


def has_reason(rule_id, prose):
    pattern = re.compile(rf"^\s*(?:[-*]\s+)?{re.escape(rule_id)}[:—]\s*\S")
    return any(pattern.match(line) for line in prose)


def disabled_entries(settings):
    """(known candidates, unknown texts) from rules.disabled."""
    rules = settings.get("rules")
    if not isinstance(rules, dict) or "disabled" not in rules:
        return [], []
    value = rules["disabled"]
    if not isinstance(value, list):
        return [], [json.dumps(value, default=str)]
    candidates, unknown = [], []
    for entry in value:
        if isinstance(entry, str) and entry in CATALOG:
            candidates.append(entry)
        else:
            unknown.append(entry if isinstance(entry, str) else json.dumps(entry, default=str))
    return unique(candidates), unique(unknown)


def is_array_of_tables(value):
    return isinstance(value, list) and all(isinstance(item, dict) for item in value)


def counted_languages(settings, fallback=()):
    """The languages of [[languages]], in file order. When the section is absent or of the
    wrong type, the detected languages (fallback) count."""
    entries = settings.get("languages")
    if not is_array_of_tables(entries):
        return list(fallback)
    names = [entry.get("name") for entry in entries]
    return unique(name for name in names if name in LANGUAGES)


def check_sections(settings, fallback=()):
    """The missing_sections list. Drops each required section that is absent or of the wrong
    type from settings."""
    counted = counted_languages(settings, fallback)
    missing = []
    for name in SECTIONS:
        value = settings.get(name)
        valid = is_array_of_tables(value) if name in ARRAY_SECTIONS else isinstance(value, dict)
        if not valid:
            settings.pop(name, None)
            missing.append(name)
            continue
        if name not in PER_LANGUAGE_SECTIONS:
            continue
        for language in counted:
            entry = value.get(language)
            if not isinstance(entry, dict):
                missing.append(f"{name}.{language}")
            elif name == "commands":
                test = entry.get("test")
                if not isinstance(test, str) or not test.strip():
                    missing.append(f"{name}.{language}")
    return missing


PRESENT_KINDS = ("unit", "integration", "property", "snapshot")
ALWAYS_LARGE_KINDS = ("e2e-browser", "e2e-service", "load")
ADDED_KINDS = (*ALWAYS_LARGE_KINDS, "contract")
KINDS = PRESENT_KINDS + ADDED_KINDS
READY_KEYS = ("ready_url", "ready_port", "ready_command")
SERVICE_KEYS = ("start", "stop", *READY_KEYS)
TIMEOUT_KEY = "ready_timeout_s"
TS_EXTENSIONS = (".ts", ".tsx", ".js", ".mjs", ".cjs")
PRODUCT_EXTENSIONS = (".rs", *TS_EXTENSIONS, ".py")
PLACEHOLDERS = ("stem", "ext", "dir", "subdir", "package")
PLACEHOLDER = re.compile(r"<([^<>/]*)>")
# The kinds whose Rust or Python test file has another extension than the language, with the
# extension that <ext> stands for.
RUST_OTHER_EXTENSION = {"e2e-browser": "ts", "load": "js"}
OTHER_EXTENSION = {"rust": RUST_OTHER_EXTENSION, "python": {"load": "js"}}
TEST_FOLDERS = ("test", "tests", "__tests__")


def valid_root(value):
    if not isinstance(value, str) or "\x00" in value:
        return None
    root = posixpath.normpath(value)
    if root.startswith("/") or root == ".." or root.startswith("../"):
        return None
    return root


def is_text(value):
    return isinstance(value, str) and bool(value.strip())


def is_count(value, limit=None):
    return type(value) is int and value > 0 and (limit is None or value <= limit)


def service_problem(group):
    """Why the service keys of a group of an added kind are broken, else None."""
    if not any(key in group for key in SERVICE_KEYS):
        return None
    checks = [key for key in READY_KEYS if key in group]
    if "start" not in group or "stop" not in group or len(checks) != 1:
        return "start, stop and exactly one readiness check are recorded together"
    check = checks[0]
    valid = is_count(group[check], 65535) if check == "ready_port" else is_text(group[check])
    if not (is_text(group["start"]) and is_text(group["stop"]) and valid):
        return "start, stop, ready_url and ready_command are non-empty texts, ready_port is a port number"
    return None


def check_groups(groups, invalid):
    """Drop each invalid new key of each group and add its entry to invalid."""
    for position, group in enumerate(groups, 1):
        name = group.get("name")
        label = f"groups.{name if is_text(name) and name.isprintable() else position}"

        def drop(path, message, keys):
            invalid.append({"path": path, "message": message})
            for key in keys:
                group.pop(key, None)

        kind = group.get("kind")
        bad_kind = None
        if "kind" in group and not (isinstance(kind, str) and kind in KINDS):
            bad_kind = "not one of the eight kinds"
        elif kind in ALWAYS_LARGE_KINDS and group.get("size") != "large":
            bad_kind = f"a group of the kind {kind} has the size large"
        bad_timeout = TIMEOUT_KEY in group and not is_count(group[TIMEOUT_KEY])
        if bad_kind:
            drop(f"{label}.kind", bad_kind, ("kind", "root", *SERVICE_KEYS, TIMEOUT_KEY))
        else:
            added = kind in ADDED_KINDS
            if "root" in group and not added:
                drop(f"{label}.root", "only a group of an added kind has a root", ("root",))
            elif "root" in group and valid_root(group["root"]) is None:
                drop(f"{label}.root", "not a folder inside the repo", ("root",))
            if added:
                problem = service_problem(group)
            elif any(key in group for key in (*SERVICE_KEYS, TIMEOUT_KEY)):
                problem = "only a group of an added kind has service keys"
            else:
                problem = None
            if problem:
                drop(label, problem, (*SERVICE_KEYS, TIMEOUT_KEY))
        if bad_timeout:
            drop(f"{label}.{TIMEOUT_KEY}", "not a positive integer", (TIMEOUT_KEY,))


def gives_product_file(pattern, language, kind):
    """A file name that can be the name of the product file, in a folder that can hold it. A
    folder test, tests or __tests__ never holds a product file."""
    *folders, name = posixpath.normpath(pattern).split("/")
    if any(folder in TEST_FOLDERS for folder in folders):
        return False
    bare = [f"<stem>{extension}" for extension in PRODUCT_EXTENSIONS if extension_language("p" + extension) == language]
    if kind not in OTHER_EXTENSION.get(language, {}):
        bare += ["<stem>.<ext>", "<stem><ext>"]
    # A folder placeholder that is empty is dropped, so it does not tell a test file from the product file.
    return re.sub(r"<(?:dir|subdir|package)>", "", name) in bare


def pattern_problem(pattern, language, kind):
    """Why a pattern of [layout.<language>] is invalid, else None. kind is None for the
    pattern of the language."""
    if not is_text(pattern):
        return "not a non-empty text"
    parts = pattern.split("/")
    if pattern.startswith("/") or ".." in parts or not pattern.isprintable():
        return "not a path from the language root"
    if any(name not in PLACEHOLDERS for name in PLACEHOLDER.findall(pattern)):
        return "the placeholders are <stem>, <ext>, <dir>, <subdir> and <package>"
    if pattern.count("<stem>") != 1 or "<stem>" not in parts[-1]:
        return "<stem> is required, exactly once, in the last path part"
    rust_name = parts[-1].endswith(".rs") or (
        parts[-1].endswith(".<ext>") and kind not in RUST_OTHER_EXTENSION)
    if language == "rust" and rust_name and parts[-2:-1] != ["tests"]:
        return ("a Rust test file needs the folder tests before its name: a test module under src/ "
                "needs a `mod` line in a product file, and write edits no product file")
    if gives_product_file(pattern, language, kind):
        return ("it gives the product file itself: add a mark to the file name, or put it under a folder "
                "test, tests or __tests__")
    return None


def check_layout(layout, invalid):
    """Drop each invalid pattern of each [layout.<language>] and add its entry to invalid."""
    for language in LANGUAGES:
        table = layout.get(language)
        if not isinstance(table, dict):
            continue

        def drop(owner, key, path, message):
            invalid.append({"path": path, "message": message})
            del owner[key]

        base = f"layout.{language}"
        if "test_path_pattern" in table:
            problem = pattern_problem(table["test_path_pattern"], language, None)
            if problem:
                drop(table, "test_path_pattern", f"{base}.test_path_pattern", problem)
        if "kind_path_patterns" not in table:
            continue
        patterns = table["kind_path_patterns"]
        if not isinstance(patterns, dict):
            drop(table, "kind_path_patterns", f"{base}.kind_path_patterns", "not a table from a kind to a text")
            continue
        for kind, pattern in list(patterns.items()):
            problem = "not one of the eight kinds" if kind not in KINDS else pattern_problem(pattern, language, kind)
            if problem:
                label = kind if kind.isprintable() else "?"
                drop(patterns, kind, f"{base}.kind_path_patterns.{label}", problem)


def check_new_keys(settings):
    """rules.invalid_settings: the entries for the invalid new keys, which leave settings."""
    invalid = []
    if is_array_of_tables(settings.get("groups")):
        check_groups(settings["groups"], invalid)
    if isinstance(settings.get("layout"), dict):
        check_layout(settings["layout"], invalid)
    return invalid


def read_rules(repo, fallback=()):
    path = os.path.join(repo, RULES_FILE)
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return result(False)
    except OSError as error:
        return failure(f"cannot read {RULES_FILE}: {error}", None)
    try:
        with open(path, encoding="utf-8-sig") as handle:
            text = handle.read()
    except (OSError, UnicodeDecodeError) as error:
        return failure(f"cannot read {RULES_FILE}: {error}", None)

    # Only "\n" ends a line, as in an editor (splitlines also splits on form feed and others).
    lines = [line.removesuffix("\r") for line in text.split("\n")]
    blocks = toml_blocks(lines)
    if not blocks:
        return result(True)
    block = blocks[0]
    if not block.closed:
        return failure("a toml block has no closing fence", block.opening)
    try:
        parsed = tomllib.loads("\n".join(block.content) + "\n")
    except tomllib.TOMLDecodeError as error:
        message = POSITION.sub("", str(error))
        return failure(f"toml parse error: {message}", block.opening + parse_error_line(error, block.content))
    if len(blocks) > 1:
        return failure("more than one toml block", blocks[1].opening)

    settings = parsed
    missing = check_sections(settings, fallback)
    invalid = check_new_keys(settings)
    after_block = block.opening + len(block.content) + 1
    prose = lines[: block.opening - 1] + lines[after_block:]
    candidates, unknown = disabled_entries(settings)
    without_reason = [rule_id for rule_id in candidates if not has_reason(rule_id, prose)]
    return result(True, settings, missing, without_reason, unknown, invalid=invalid)


SKIP_DIRS = frozenset((".git", "node_modules", "target", "dist", ".venv", "venv", ".tox", "__pycache__"))
# The manifests of each language. The first one that a root holds is its manifest.
KIND = {
    "rust": ("Cargo.toml",), "typescript": ("package.json",),
    "python": ("pyproject.toml", "setup.py", "setup.cfg"),
}
MANIFESTS = tuple((manifest, language) for language, manifests in KIND.items() for manifest in manifests)
OTHER_MANIFESTS = (
    "go.mod", "pom.xml", "build.gradle", "build.gradle.kts",
    "Gemfile", "composer.json", "mix.exs", "Package.swift",
)
TEST_FILE = re.compile(r"\.(?:test|spec)\.(?:js|ts|jsx|tsx|mjs|cjs|mts|cts)$")
SCRIPT_FILE = re.compile(r"\.(?:js|ts|jsx|tsx|mjs|cjs|mts|cts)$")
# File name stems of the node:test patterns in TS_FILE_PATTERNS (the test/ folder is checked apart).
NODE_TEST_STEM = re.compile(r"^(?:test|test[-.].+|.+[.\-_]test)$")
MAX_DEPTH = 8
LOCKFILES = (
    ("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"), ("package-lock.json", "npm"),
    ("bun.lock", "bun"), ("bun.lockb", "bun"),
)
EXEC = {"npm": "npx", "pnpm": "pnpm exec", "yarn": "yarn", "bun": "bunx"}
TS_FILE_PATTERNS = {
    "vitest": ["**/*.{test,spec}.?(c|m)[jt]s?(x)"],
    "jest": ["**/__tests__/**/*.[jt]s?(x)", "**/?(*.)+(spec|test).[jt]s?(x)"],
    "node:test": ["*.test", "*-test", "*_test", "test-*", "test.*", "test/**"],
}
TS_RUNNERS = {
    "vitest": ("vitest run", "--maxWorkers", "--changed"),
    "jest": ("jest --ci", "--maxWorkers", "--onlyChanged"),
    "node:test": ("node --test", "--test-concurrency", None),
}
NO_MANIFEST = "no manifest in the language root"


def fact(value, status, source):
    return {"value": value, "status": status, "source": source}


def non_json_text(value):
    """The text of a value that JSON cannot hold (a non-finite number, a TOML date or time)."""
    if isinstance(value, float):
        return "nan" if value != value else "inf" if value > 0 else "-inf"
    if isinstance(value, datetime.datetime):
        text = value.isoformat()
        return text[:-6] + "Z" if text.endswith("+00:00") else text
    if isinstance(value, (datetime.date, datetime.time)):
        return value.isoformat()
    return str(value)


def plain(value):
    """The value with every item JSON-safe (no depth rule)."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else non_json_text(value)
    if isinstance(value, list):
        return [plain(item) for item in value]
    if isinstance(value, dict):
        return {str(key): plain(item) for key, item in value.items()}
    return non_json_text(value)


def safe(value, depth=1):
    """A value copied from a repo file, made JSON-safe: a container nested deeper than
    MAX_DEPTH levels is replaced by its JSON text."""
    if isinstance(value, (list, dict)):
        if depth > MAX_DEPTH:
            try:
                return json.dumps(plain(value), separators=(",", ":"), ensure_ascii=False)
            except RecursionError:
                return "<too deeply nested>"
        if isinstance(value, list):
            return [safe(item, depth + 1) for item in value]
        return {str(key): safe(item, depth + 1) for key, item in value.items()}
    return plain(value)


def read_text(path):
    """The text of a file, or None when it is not a regular file or cannot be read or decoded.
    A named pipe or a device is never opened: that could block forever."""
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8-sig") as handle:
            return handle.read()
    except (OSError, ValueError):
        return None


def load(path, parse):
    """(data, state) of a TOML or JSON file. The state is ok, missing or invalid."""
    if not os.path.isfile(path):
        return None, "missing"
    text = read_text(path)
    if text is None:
        return None, "invalid"
    try:
        data = parse(text)
    except (ValueError, RecursionError):
        return None, "invalid"
    return (data, "ok") if isinstance(data, dict) else (None, "invalid")


def walk(base):
    """Every folder under base, sorted, without the skipped folders: (folder, dirs, files)."""
    for current, dirs, names in os.walk(base):
        dirs[:] = sorted(name for name in dirs if name not in SKIP_DIRS)
        yield current, dirs, sorted(names)


def parts_of(current, base):
    rel = os.path.relpath(current, base)
    return [] if rel == "." else rel.split(os.sep)


def find_manifests(repo):
    """The folders (relative, shallowest first, then alphabetical) that hold a manifest."""
    found = {language: [] for language in LANGUAGES}
    for current, _, names in walk(repo):
        rel = "/".join(parts_of(current, repo)) or "."
        for language, manifests_of in KIND.items():
            if any(manifest in names for manifest in manifests_of):
                found[language].append(rel)
    for folders in found.values():
        folders.sort(key=lambda rel: (root_length(rel), rel))
    return found


BROWSER_PACKAGES = ("@playwright/test", "playwright", "cypress")
APP_SCRIPTS = ("dev", "start", "build")


def browser_tool_folder(repo, rel):
    """Whether the package.json folder only holds a browser tool, so it is no TypeScript root."""
    folder = os.path.join(repo, rel)
    data, _ = load(os.path.join(folder, "package.json"), json.loads)
    if data is None or data.get("dependencies") or os.path.isdir(os.path.join(folder, "src")):
        return False
    if not any(name in BROWSER_PACKAGES for name in table_of(data, "devDependencies")):
        return False
    if any(name in table_of(data, "scripts") for name in APP_SCRIPTS):
        return False
    manifests = [name for name, _ in MANIFESTS] + list(OTHER_MANIFESTS)
    while rel != ".":
        rel = posixpath.dirname(rel) or "."
        if any(os.path.isfile(os.path.join(repo, rel, name)) for name in manifests):
            return True
    return False


def rules_entries(rules):
    """The valid (name, root) entries of the rules file. An empty list when rules.error is set."""
    if rules["error"] is not None:
        return []
    entries = rules["settings"].get("languages")
    if not is_array_of_tables(entries):
        return []
    found = []
    for entry in entries:
        root = valid_root(entry.get("root"))
        if entry.get("name") in LANGUAGES and root is not None:
            found.append((entry["name"], root))
    return found


def tool_roots(settings):
    """The `root` of each recorded group of an added kind, without the repo root."""
    groups = settings.get("groups")
    return {
        posixpath.normpath(group["root"]) for group in (groups if is_array_of_tables(groups) else [])
        if group.get("kind") in ADDED_KINDS and isinstance(group.get("root"), str)
    } - {"."}


def list_languages(repo, entries, manifests, skipped):
    languages = []
    for name in LANGUAGES:
        roots = [root for entry_name, root in entries if entry_name == name]
        found = [rel for rel in manifests[name] if rel not in skipped]
        if name == "typescript":
            found = [rel for rel in found if not browser_tool_folder(repo, rel)]
        root = roots[0] if roots else (found[0] if found else None)
        if root is None:
            continue
        paths = (posixpath.normpath(posixpath.join(root, manifest)) for manifest in KIND[name])
        manifest = next((path for path in paths if os.path.isfile(os.path.join(repo, path))), None)
        languages.append({"name": name, "root": root, "manifest": manifest})
    return languages


def extension_language(rel):
    extension = posixpath.splitext(rel)[1]
    if extension == ".rs":
        return "rust"
    if extension == ".py":
        return "python"
    return "typescript" if extension in TS_EXTENSIONS else "general"


def root_length(root):
    return 0 if root == "." else root.count("/") + 1


def route(repo, entries, rel):
    held = [
        (root, name) for name, root in entries
        if root == "." or rel == root or rel.startswith(root + "/")
    ]
    if held:
        longest = max(root_length(root) for root, _ in held)
        names = {name for root, name in held if root_length(root) == longest}
        return names.pop() if len(names) == 1 else extension_language(rel)
    folder = posixpath.dirname(rel) or "."
    while True:
        here = os.path.join(repo, folder)
        known = {name for manifest, name in MANIFESTS if os.path.isfile(os.path.join(here, manifest))}
        if len(known) >= 2:
            return extension_language(rel)
        if known:
            return known.pop()
        if any(os.path.isfile(os.path.join(here, manifest)) for manifest in OTHER_MANIFESTS):
            return "general"
        if folder == ".":
            return "general"
        folder = posixpath.dirname(folder) or "."


def scope_path(repo, text):
    """The repo-relative path (with /) of a file argument, or None when it is empty or
    outside the repo root. The check is lexical: no symlink is followed."""
    if text == "":
        return None
    root = os.path.abspath(repo)
    bases = [root, os.path.realpath(repo)]
    path = os.path.normpath(text if os.path.isabs(text) else os.path.join(root, text))
    for base in bases:
        if path == base or path.startswith(base.rstrip(os.sep) + os.sep):
            return os.path.relpath(path, base).replace(os.sep, "/")
    return None


def gitignore_names(repo, root, wanted):
    """(a .gitignore names one of wanted, a .gitignore exists). The .gitignore of the
    language root and of the repo root are both read."""
    exists = named = False
    folders = unique((os.path.normpath(os.path.join(repo, root)), os.path.normpath(repo)))
    for folder in folders:
        path = os.path.join(folder, ".gitignore")
        if not os.path.isfile(path):
            continue
        exists = True
        for line in (read_text(path) or "").splitlines():
            line = line.strip()
            if not line or line.startswith(("#", "!")):
                continue
            if line.startswith("**/"):
                line = line[3:]
            elif line.startswith("/"):
                line = line[1:]
            if line.endswith("/"):
                line = line[:-1]
            named = named or line in wanted
    return named, exists


def commit_fact(library, repo, root, wanted):
    """false when a .gitignore names the files, else true. null (with the status of the
    library fact) when there is no library."""
    if library["value"] is None:
        return fact(None, library["status"], "no library, so no commit rule")
    named, exists = gitignore_names(repo, root, wanted)
    if exists:
        return fact(not named, "detected", ".gitignore")
    return fact(True, "default", "no .gitignore (default: commit the files)")


def limits_facts():
    return {
        "small_ms": fact(100, "default", "default limit of the testing skill"),
        "medium_ms": fact(1000, "default", "default limit of the testing skill"),
    }


def groups_fact():
    return fact([], "unknown", "runner configs that hold groups are code and are not run")


def rust_dependencies(data):
    names = set()
    tables = [data.get(key) for key in ("dependencies", "dev-dependencies", "build-dependencies")]
    workspace = data.get("workspace")
    tables.append(workspace.get("dependencies") if isinstance(workspace, dict) else None)
    for table in tables:
        if isinstance(table, dict):
            names.update(table)
    return names


def rust_manifests(base):
    """(readable manifests as (folder, data), the root state, the first problem text)."""
    root_data, root_state = load(os.path.join(base, "Cargo.toml"), tomllib.loads)
    manifests, problem = [], None
    if root_state == "invalid":
        problem = "Cargo.toml is not valid TOML"
    if root_state != "ok":
        return manifests, root_state, problem
    manifests.append((".", root_data))
    workspace = root_data.get("workspace")
    listed = workspace.get("members") if isinstance(workspace, dict) else None
    for pattern in listed if isinstance(listed, list) else []:
        if not isinstance(pattern, str):
            continue
        if any(char in pattern for char in "*?["):
            matches = sorted(glob.glob(os.path.join(glob.escape(base), pattern)))
            folders = [path for path in matches if os.path.isfile(os.path.join(path, "Cargo.toml"))]
        else:
            folders = [os.path.join(base, pattern)]
        for folder in folders:
            data, state = load(os.path.join(folder, "Cargo.toml"), tomllib.loads)
            rel = posixpath.normpath(os.path.relpath(folder, base).replace(os.sep, "/"))
            if state == "ok":
                manifests.append((rel, data))
            elif problem is None:
                problem = f"{rel}/Cargo.toml is " + ("missing" if state == "missing" else "not valid TOML")
    return manifests, root_state, problem


def nextest_facts(base):
    path = os.path.join(base, ".config", "nextest.toml")
    if not os.path.isfile(path):
        why = "no .config/nextest.toml"
        return {
            "profiles": fact([], "default", why), "test_groups": fact([], "default", why),
            "retries": fact({}, "default", why), "timeouts": fact({}, "default", why),
        }
    data, state = load(path, tomllib.loads)
    if state != "ok":
        why = ".config/nextest.toml is not valid TOML"
        return {
            "profiles": fact([], "unknown", why), "test_groups": fact([], "unknown", why),
            "retries": fact({}, "unknown", why), "timeouts": fact({}, "unknown", why),
        }
    profile = data.get("profile") if isinstance(data.get("profile"), dict) else {}
    groups = data.get("test-groups") if isinstance(data.get("test-groups"), dict) else {}
    retries, timeouts = {}, {}
    for name, entry in profile.items():
        if not isinstance(entry, dict):
            continue
        if "retries" in entry:
            retries[name] = safe(entry["retries"])
        limits = {key: safe(entry[key]) for key in ("slow-timeout", "global-timeout") if key in entry}
        if limits:
            timeouts[name] = limits
    source = ".config/nextest.toml"
    return {
        "profiles": fact(sorted(profile), "detected", source),
        "test_groups": fact(sorted(groups), "detected", source),
        "retries": fact(retries, "detected", source),
        "timeouts": fact(timeouts, "detected", source),
    }


def rust_test_paths(base):
    found = set()
    for current, _, names in walk(base):
        parts = parts_of(current, base)
        for name in names:
            if not name.endswith(".rs"):
                continue
            if "tests" in parts:
                found.add("/".join(parts[: len(parts) - parts[::-1].index("tests")]))
            elif "src" in parts:
                text = read_text(os.path.join(current, name))
                if text is not None and "#[cfg(test)]" in text:
                    found.add("/".join(parts[: len(parts) - parts[::-1].index("src")]))
    return sorted(found)


def rust_facts(repo, root):
    base = os.path.join(repo, root)
    nextest_present = os.path.isfile(os.path.join(base, ".config", "nextest.toml"))
    runner = (
        fact("nextest", "detected", ".config/nextest.toml") if nextest_present
        else fact("cargo test", "default", "no .config/nextest.toml")
    )
    manifests, root_state, problem = rust_manifests(base)
    unreadable = "no Cargo.toml" if root_state == "missing" else problem

    if runner["value"] == "cargo test":
        doc = fact(None, "default", "cargo test runs doc tests")
    elif root_state == "missing":
        doc = fact(None, "unknown", "no Cargo.toml")
    elif problem:
        doc = fact(None, "unknown", problem)
    else:
        libs = [data for folder, data in manifests if os.path.isfile(os.path.join(base, folder, "src", "lib.rs"))]
        usable = [data for data in libs if not (isinstance(data.get("lib"), dict) and data["lib"].get("doctest") is False)]
        if usable:
            doc = fact("cargo test --doc", "detected", "Cargo.toml and src/lib.rs")
        elif not libs:
            doc = fact(None, "default", "no src/lib.rs")
        else:
            doc = fact(None, "default", "doctest = false")
    nextest = runner["value"] == "nextest"
    commands = {
        "test": fact("cargo nextest run" if nextest else "cargo test", runner["status"], runner["source"]),
        "worker_flag": fact("-j" if nextest else "-- --test-threads", "default", "flag of the runner"),
        "changed": fact(None, "default", "neither cargo test nor nextest has a changed-files command"),
        "doc": doc,
    }

    if unreadable:
        features = fact([], "unknown", unreadable)
    else:
        names = set()
        for _, data in manifests:
            tests = data.get("test")
            for entry in tests if isinstance(tests, list) else []:
                required = entry.get("required-features") if isinstance(entry, dict) else None
                if isinstance(required, list):
                    names.update(item for item in required if isinstance(item, str))
        features = fact(sorted(names), "detected", "Cargo.toml [[test]] required-features")
    runner_facts = {"name": runner, **nextest_facts(base), "features": features}

    if root_state != "ok":
        members = fact([], "unknown", unreadable)
    else:
        root_data = manifests[0][1]
        workspace = root_data.get("workspace")
        listed = workspace.get("members") if isinstance(workspace, dict) else None
        package = root_data.get("package")
        name = package.get("name") if isinstance(package, dict) else None
        if isinstance(listed, list):
            members = fact(safe(listed), "detected", "Cargo.toml [workspace] members")
        elif isinstance(name, str):
            members = fact([name], "detected", "Cargo.toml [package] name")
        else:
            members = fact([], "detected", "Cargo.toml has no workspace members and no package name")
    layout = {
        "test_paths": fact(rust_test_paths(base), "detected", "tests folders and #[cfg(test)] in src"),
        "file_pattern": fact(["tests/*.rs", "#[cfg(test)] modules"], "default", "Rust test layout"),
        "setup_files": fact([], "default", "Rust has no runner setup files"),
        "members": members,
    }

    if unreadable:
        library = {key: fact(None, "unknown", unreadable) for key in ("property", "snapshot", "fakes", "async")}
    else:
        deps = set()
        for _, data in manifests:
            deps |= rust_dependencies(data)
        def pick(*names):
            return next((name for name in names if name in deps), None)
        source = "Cargo.toml dependency tables"
        library = {
            "property": fact(pick("proptest", "quickcheck"), "detected", source),
            "snapshot": fact(pick("insta"), "detected", source),
            "fakes": fact(pick("mockall"), "detected", source),
            "async": fact(pick("tokio", "async-std"), "detected", source),
        }
    library["commit_regressions"] = commit_fact(library["property"], repo, root, ("proptest-regressions",))
    library["commit_snapshots"] = commit_fact(library["snapshot"], repo, root, ("*.snap",))
    return {
        "commands": commands, "runner": runner_facts, "layout": layout,
        "libraries": library, "groups": groups_fact(), "limits": limits_facts(),
    }


def scan_typescript(base):
    """(first path segments of the test files, a test file imports node:test, snapshots exist)."""
    tops, imports, snapshots = set(), False, False
    for current, dirs, names in walk(base):
        parts = parts_of(current, base)
        snapshots = snapshots or "__snapshots__" in dirs
        for name in names:
            snapshots = snapshots or name.endswith(".snap")
            is_test = TEST_FILE.search(name) or "__tests__" in parts
            if is_test:
                tops.add(parts[0] if parts else ".")
            if not imports and SCRIPT_FILE.search(name) and (
                    is_test or "test" in parts or NODE_TEST_STEM.match(os.path.splitext(name)[0])):
                text = read_text(os.path.join(current, name))
                imports = text is not None and "node:test" in text
    return sorted(tops), imports, snapshots


def lockfile_manager(lockfiles, base, repo):
    """The package manager fact of the first lockfile in the language root or the repo root, or None."""
    folders = unique((base, repo))
    for lockfile, name in lockfiles:
        if any(os.path.isfile(os.path.join(folder, lockfile)) for folder in folders):
            return fact(name, "detected", lockfile)
    return None


def typescript_facts(repo, root):
    base = os.path.join(repo, root)
    pkg, state = load(os.path.join(base, "package.json"), json.loads)
    broken = "package.json is not valid JSON"
    pkg = pkg or {}
    scripts = pkg.get("scripts") if isinstance(pkg.get("scripts"), dict) else {}
    deps = set()
    for key in ("dependencies", "devDependencies"):
        if isinstance(pkg.get(key), dict):
            deps.update(pkg[key])
    test_paths, imports, snapshots = scan_typescript(base)

    field = pkg.get("packageManager")
    manager_name = field.split("@")[0] if isinstance(field, str) else ""
    if manager_name in EXEC:
        manager = fact(manager_name, "detected", "package.json packageManager")
    else:
        manager = lockfile_manager(LOCKFILES, base, repo)
        manager = manager or fact("npm", "default", "no supported packageManager field and no lockfile")
    pm = manager["value"]
    prefix = EXEC.get(pm, "npx")

    runner_name = None
    found = [name for name in ("vitest", "jest") if name in deps]
    if len(found) == 2:
        script = scripts.get("test")
        runner_name = next((name for name in found if isinstance(script, str) and name in script), "vitest")
    elif found:
        runner_name = found[0]
    elif any(isinstance(item, str) and ("node --test" in item or "node:test" in item) for item in scripts.values()):
        runner_name = "node:test"
    if runner_name is None and imports:
        runner_name = "node:test"
    if runner_name:
        runner = fact(runner_name, "detected", "package.json dependencies, scripts or test files")
        run, flag, changed = TS_RUNNERS[runner_name]
        test_command = "node --test" if runner_name == "node:test" else f"{prefix} {run}"
        commands = {
            "test": fact(test_command, "detected", runner["source"]),
            "worker_flag": fact(flag, "default", "flag of the runner"),
            "changed": fact(changed, "default", "changed-files flag of the runner" if changed else "node:test has no changed-files flag"),
        }
        file_pattern = fact(TS_FILE_PATTERNS[runner_name], "default", "default test file patterns of the runner")
        snapshot = fact(runner_name if snapshots else None, "detected", "__snapshots__ folders and .snap files")
    else:
        why = broken if state == "invalid" else "no test runner dependency, node --test script or node:test import"
        runner = fact(None, "unknown", why)
        commands = {key: fact(None, "unknown", why) for key in ("test", "worker_flag", "changed")}
        file_pattern = fact(None, "unknown", why)
        snapshot = fact(None, "unknown", why)

    tsconfig = os.path.isfile(os.path.join(base, "tsconfig.json"))
    name = next((item for item in ("typecheck", "type-check", "tsc") if item in scripts), None)
    if name:
        commands["typecheck"] = fact(f"{pm} run {name}", "detected", "package.json scripts")
    elif "typescript" in deps or tsconfig:
        commands["typecheck"] = fact(f"{prefix} tsc --noEmit", "default", "typescript dependency or tsconfig.json")
    elif state == "invalid":
        commands["typecheck"] = fact(None, "unknown", broken)
    else:
        commands["typecheck"] = fact(
            None, "default", "no typecheck script, no typescript dependency, no tsconfig.json")

    version = None
    for filename in (".nvmrc", ".node-version"):
        for folder in unique((base, repo)):
            lines = [item.strip() for item in (read_text(os.path.join(folder, filename)) or "").splitlines()]
            first = next((item for item in lines if item), None)
            if first:
                version = fact(first, "detected", filename)
                break
        if version:
            break
    engines = pkg.get("engines")
    if version is None and isinstance(engines, dict) and "node" in engines:
        version = fact(safe(engines["node"]), "detected", "package.json engines.node")
    version = version or fact(None, "unknown", broken if state == "invalid" else "no .nvmrc, .node-version or engines.node")
    kind = pkg.get("type")
    if kind in ("module", "commonjs"):
        module_format = fact("esm" if kind == "module" else "commonjs", "detected", "package.json type")
    else:
        module_format = fact("commonjs", "default", "no type field in package.json")
    runner_facts = {"name": runner, "node_version": version, "package_manager": manager, "module_format": module_format}

    layout = {
        "test_paths": fact(test_paths, "detected", "test files under the language root"),
        "file_pattern": file_pattern,
        "setup_files": fact([], "unknown", "the runner config is code and is not run"),
    }
    why = broken if state == "invalid" else "no package.json in the language root"
    if state == "ok":
        fakes = sorted({"msw", "nock", "sinon", "@sinonjs/fake-timers"} & deps)
        library = {
            "property": fact("fast-check" if "fast-check" in deps else None, "detected", "package.json dependencies"),
            "fakes": fact(fakes, "detected", "package.json dependencies"),
        }
    else:
        library = {"property": fact(None, "unknown", why), "fakes": fact([], "unknown", why)}
    library["snapshot"] = snapshot
    library["async"] = fact(None, "default", "async is built into the language")
    library["commit_regressions"] = fact(None, "default", "TypeScript has no regression files")
    library["commit_snapshots"] = commit_fact(snapshot, repo, root, ("__snapshots__", "*.snap"))
    return {
        "commands": commands, "runner": runner_facts, "layout": layout,
        "libraries": library, "groups": groups_fact(), "limits": limits_facts(),
    }


PYTEST_KEYS = ("addopts", "testpaths", "python_files", "markers", "pythonpath")
PYTHON_LOCKFILES = (("uv.lock", "uv"), ("poetry.lock", "poetry"))
PYTHON_FILE_PATTERNS = {"pytest": ["test_*.py", "*_test.py"], "unittest": ["test*.py"]}
REQUIREMENT_NAME = re.compile(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


def ini_section(path, name):
    """(the section of an ini file or None, whether the file could be read)."""
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    text = read_text(path)
    if text is None:
        return None, False
    try:
        parser.read_string(text)
    except configparser.Error:
        return None, False
    return (dict(parser[name]) if parser.has_section(name) else None), True


def pytest_config(base):
    """(file name, its pytest table, problem text) of the first config file that applies. The
    name is None when no file applies. The order is the one of pytest: files are not merged."""
    for name in ("pytest.toml", ".pytest.toml"):
        data, state = load(os.path.join(base, name), tomllib.loads)
        if state != "missing":
            table = data.get("pytest") if state == "ok" else None
            problem = None if state == "ok" else f"{name} is not valid TOML"
            return name, table if isinstance(table, dict) else {}, problem
    for name in ("pytest.ini", ".pytest.ini"):
        path = os.path.join(base, name)
        if os.path.isfile(path):
            table, readable = ini_section(path, "pytest")
            return name, table or {}, None if readable else f"{name} is not a readable ini file"
    data, state = load(os.path.join(base, "pyproject.toml"), tomllib.loads)
    # A file that is not valid TOML counts only when it names a pytest table.
    if state == "invalid" and "[tool.pytest" in (read_text(os.path.join(base, "pyproject.toml")) or ""):
        return "pyproject.toml", {}, "pyproject.toml is not valid TOML"
    tool = data.get("tool") if state == "ok" else None
    table = tool.get("pytest") if isinstance(tool, dict) else None
    if isinstance(table, dict):
        options = table.get("ini_options")
        return "pyproject.toml", options if isinstance(options, dict) else table, None
    for name, section in (("tox.ini", "pytest"), ("setup.cfg", "tool:pytest")):
        path = os.path.join(base, name)
        if not os.path.isfile(path):
            continue
        table, readable = ini_section(path, section)
        if table is not None:
            return name, table, None
        # A file that configparser refuses counts only when it names the pytest section.
        if not readable and f"[{section}]" in (read_text(path) or ""):
            return name, {}, f"{name} is not a readable ini file"
    return None, {}, None


def pytest_value(key, value):
    """The value of a pytest setting as one text (addopts) or a list of texts, else None. An ini
    file holds a text where a TOML file holds a list."""
    if isinstance(value, list):
        if not all(isinstance(item, str) for item in value):
            return None
        return shlex.join(value) if key == "addopts" else value
    if not isinstance(value, str):
        return None
    if key == "addopts":
        return " ".join(value.split())
    if key == "markers":
        return [line.strip() for line in value.splitlines() if line.strip()]
    return value.split()


def requirement_names(items):
    """The normalized package names of a list of requirement texts."""
    names = set()
    for item in items if isinstance(items, list) else []:
        match = REQUIREMENT_NAME.match(item) if isinstance(item, str) else None
        if match:
            names.add(re.sub(r"[._]+", "-", match.group(1)).lower())
    return names


def table_of(data, *keys):
    for key in keys:
        data = data.get(key) if isinstance(data, dict) else None
    return data if isinstance(data, dict) else {}


SETUP_LISTS = ("install_requires", "tests_require", "extras_require")


def setup_py_dependencies(path):
    """(the requirement lists of the setup() call, whether each could be read). The file is parsed
    and never run. A value that is computed, or a name that is not one literal, cannot be read."""
    try:
        tree = ast.parse(read_text(path))
    except (SyntaxError, ValueError, TypeError, RecursionError, MemoryError):
        return [], False
    names = collections.Counter(
        node.id for node in ast.walk(tree) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store))
    changed = {
        node.value.id for node in ast.walk(tree)
        if isinstance(node, (ast.Attribute, ast.Subscript)) and isinstance(node.value, ast.Name)
    }
    literals = {
        node.targets[0].id: node.value for node in tree.body
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
    }
    def resolve(node):
        if isinstance(node, ast.Name) and names[node.id] == 1 and node.id not in changed:
            return literals.get(node.id, node)
        return node

    lists, readable = [], True
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if getattr(node.func, "id", getattr(node.func, "attr", None)) != "setup":
            continue
        for keyword in node.keywords:
            if keyword.arg is None:
                readable = False
            if keyword.arg not in SETUP_LISTS:
                continue
            values = [resolve(keyword.value)]
            if isinstance(values[0], ast.Dict):
                values = [resolve(node) for node in values[0].values]
            for node in values:
                try:
                    value = ast.literal_eval(node)
                except (ValueError, TypeError, SyntaxError, RecursionError, MemoryError):
                    readable = False
                    continue
                lists += value.values() if isinstance(value, dict) else [value]
    return lists, readable


def python_dependencies(base):
    """(the dependency names of pyproject.toml, setup.py, setup.cfg and each requirements file
    of a language root (*requirements*.txt and requirements/*.txt), problem text of an unreadable one)."""
    data, state = load(os.path.join(base, "pyproject.toml"), tomllib.loads)
    data = data or {}
    problem = "pyproject.toml is not valid TOML" if state == "invalid" else None
    lists = [table_of(data, "project").get("dependencies"), table_of(data, "tool", "uv").get("dev-dependencies")]
    lists += table_of(data, "project", "optional-dependencies").values()
    lists += table_of(data, "dependency-groups").values()
    poetry = table_of(data, "tool", "poetry")
    tables = [table_of(poetry, "dependencies"), table_of(poetry, "dev-dependencies")]
    tables += [table_of(group, "dependencies") for group in table_of(poetry, "group").values()]
    lists += [list(table) for table in tables]
    path = os.path.join(base, "setup.py")
    if os.path.isfile(path):
        found, readable = setup_py_dependencies(path)
        lists += found
        if not readable:
            problem = problem or "setup.py does not give its dependencies as literals"
    path = os.path.join(base, "setup.cfg")
    if os.path.isfile(path):
        options, readable = ini_section(path, "options")
        if not readable:
            problem = problem or "setup.cfg is not a readable ini file"
        extras, _ = ini_section(path, "options.extras_require")
        texts = [(options or {}).get("install_requires", ""), (options or {}).get("tests_require", "")]
        lists += [text.splitlines() for text in [*texts, *(extras or {}).values()]]
    escaped = glob.escape(base)
    files = [path for pattern in ("*requirements*.txt", "requirements/*.txt")
             for path in glob.glob(os.path.join(escaped, pattern))]
    for path in sorted(files):
        text = read_text(path)
        if text is None:
            problem = problem or f"{os.path.relpath(path, base)} is not a readable text file"
        lists.append((text or "").splitlines())
    names = set()
    for items in lists:
        names |= requirement_names(items)
    return names, problem


def fits_python_files(path, patterns):
    """Whether a path fits a python_files glob: the name, or the path for a glob with a slash."""
    return any(
        fnmatch.fnmatchcase("/" + path, "*/" + pattern) if "/" in pattern
        else fnmatch.fnmatchcase(posixpath.basename(path), pattern)
        for pattern in patterns
    )


def python_code(path):
    """The source of a Python file without its strings and comments."""
    return PYTHON_STRING_OR_COMMENT.sub('""', read_text(path) or "")


def test_folders(files, patterns):
    """The first path segments of the files that fit the test file patterns."""
    return sorted({rel.split("/")[0] if "/" in rel else "." for rel in files if fits_python_files(rel, patterns)})


def scan_python(base, patterns):
    """(the .py files, the conftest.py files, a test file imports pytest, a test file uses
    unittest.TestCase)."""
    files, setup, pytest_import, test_case = [], [], False, False
    for current, _, names in walk(base):
        parts = parts_of(current, base)
        for name in names:
            rel = "/".join([*parts, name])
            if name == "conftest.py":
                setup.append(rel)
                continue
            if not name.endswith(".py"):
                continue
            files.append(rel)
            if fits_python_files(rel, patterns) or name.startswith("test") or any(part in TEST_FOLDERS for part in parts):
                code = python_code(os.path.join(current, name))
                pytest_import = pytest_import or bool(PYTEST_IMPORT.search(code))
                test_case = test_case or bool(TEST_CASE_USE.search(code))
    return files, setup, pytest_import, test_case


def python_facts(repo, root):
    base = os.path.join(repo, root)
    config, table, problem = pytest_config(base)
    config_facts = {}
    for key in PYTEST_KEYS:
        value = pytest_value(key, table[key]) if key in table else None
        if problem:
            config_facts[key] = fact(None, "unknown", problem)
        elif value is not None:
            config_facts[key] = fact(value, "detected", config)
        else:
            why = f"{config} sets no {key}" if config else "no pytest config file"
            config_facts[key] = fact(None, "default", why)
    patterns = config_facts["python_files"]["value"] or PYTHON_FILE_PATTERNS["pytest"]
    python_names, setup_files, pytest_import, test_case = scan_python(base, patterns)
    deps, unreadable = python_dependencies(base)

    manager = lockfile_manager(PYTHON_LOCKFILES, base, repo)
    manager = manager or fact(None, "default", "no uv.lock and no poetry.lock")
    prefix = f"{manager['value']} run " if manager["value"] else ""

    signals = (("pytest dependency", "pytest" in deps), (f"pytest config {config}", config),
               ("pytest import in a test file", pytest_import))
    found = [signal for signal, present in signals if present]
    if found:
        runner_name, source = "pytest", ", ".join(found)
    else:
        runner_name = "unittest" if test_case and not unreadable else None  # The list may hold pytest.
        source = "unittest.TestCase in a test file"
    if runner_name:
        runner = fact(runner_name, "detected", source)
        command = "pytest" if runner_name == "pytest" else "python -m unittest"
        xdist = runner_name == "pytest" and "pytest-xdist" in deps
        if xdist:
            worker_flag = fact("-n", "default", "flag of pytest-xdist")
        elif unreadable:
            worker_flag = fact(None, "unknown", unreadable)
        else:
            worker_flag = fact(None, "default", "no pytest-xdist dependency")
        commands = {
            "test": fact(prefix + command, "detected", source),
            "worker_flag": worker_flag,
            "changed": fact(None, "default", f"{runner_name} has no changed-files command"),
        }
        if runner_name == "pytest" and config_facts["python_files"]["status"] == "detected":
            file_pattern = fact(patterns, "detected", config)
        else:
            file_pattern = fact(PYTHON_FILE_PATTERNS[runner_name], "default",
                                "default test file patterns of the runner")
    else:
        why = unreadable or "no pytest dependency, config or import and no unittest.TestCase"
        runner = fact(None, "unknown", why)
        commands = {key: fact(None, "unknown", why) for key in ("test", "worker_flag", "changed")}
        file_pattern = fact(None, "unknown", why)

    test_paths = test_folders(python_names, PYTHON_FILE_PATTERNS["unittest"] if runner_name == "unittest" else patterns)
    source = "dependency lists"
    library = {
        "property": fact("hypothesis" if "hypothesis" in deps else None, "detected", source),
        "snapshot": fact("syrupy" if "syrupy" in deps else None, "detected", source),
        "fakes": fact(sorted({"freezegun", "time-machine"} & deps), "detected", source),
        "async": fact("pytest-asyncio" if "pytest-asyncio" in deps else None, "detected", source),
    }
    if unreadable:
        library = {key: fact(None, "unknown", unreadable) for key in library}
    library |= {
        "commit_regressions": fact(None, "default", "Hypothesis keeps its examples in a local folder"),
        "commit_snapshots": commit_fact(library["snapshot"], repo, root, ("__snapshots__", "*.ambr")),
    }
    layout = {
        "test_paths": fact(test_paths, "detected", "test files under the language root"),
        "file_pattern": file_pattern,
        "setup_files": fact(setup_files, "detected", "conftest.py files under the language root"),
    }
    return {
        "commands": commands, "runner": {"name": runner, "package_manager": manager, **config_facts},
        "layout": layout, "libraries": library, "groups": groups_fact(), "limits": limits_facts(),
    }


SUPPORT_NAMES = ("conftest.py", "setup.py", "noxfile.py")
CONFIG_NAME = re.compile(r".\.config\.[^.]+$")
TEST_NAME = re.compile(r"(?:.\.(?:test|spec|e2e|cy)\.[^.]+|^test_.*|._test\.[^.]+)$")
# One token each: a comment, a type-only statement, an import of a module that only tests use, or a
# string literal. The first token at a place wins, so an import inside a string or a comment is no import.
BLOCK_COMMENT = r"""/\*(?:[^*]|\*(?!/))*\*/"""
SCRIPT_COMMENT = rf"""//[^\n]*|{BLOCK_COMMENT}"""
# A comment between two words of a statement, and any run of spaces and such comments.
COMMENT = rf"""{BLOCK_COMMENT}|//[^\n]*\n"""
GAP = rf"""(?:\s|{COMMENT})*"""
STRING = r"""(?:"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`)"""
SCRIPT_REST = (
    # A type-only import or export loads no module:
    # https://www.typescriptlang.org/docs/handbook/release-notes/typescript-3-8.html
    rf"""|\b(?:import|export){GAP}\btype\b{GAP}"""
    rf"""(?:\{{(?:{COMMENT}|[^{{}}/])*\}}|\*(?:{GAP}as\s+[\w$]+)?|(?!from\b)[\w$]+)"""
    rf"""{GAP}from{GAP}(?:'[^'\n]*'|"[^"\n]*")"""
    r"""|(?P<import>(?:\bfrom\s*|\bimport\s*\(?\s*|\brequire\s*\(\s*)(?P<quote>['"])"""
    r"""(?:@playwright/test|cypress|k6(?:/[^'"\n]*)?)(?P=quote))"""
    rf"""|{STRING}""")
SCRIPT_TOKEN = re.compile(SCRIPT_COMMENT + SCRIPT_REST, re.DOTALL)
PYTHON_STRING_OR_COMMENT = re.compile(
    r"""("{3}|'{3})(?:\\.|(?!\1).)*?\1|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|#[^\n]*""", re.DOTALL)


def python_import(module):
    """A statement that imports the module or a part of it."""
    return re.compile(
        rf"(?:^|[;:])[ \t]*(?:from[ \t]+{module}(?:\.\w+)*[ \t]+import\b"
        rf"|import[ \t]+(?:[\w.]+(?:[ \t]+as[ \t]+\w+)?[ \t]*,[ \t]*)*{module}\b)", re.MULTILINE)


LOCUST_IMPORT = python_import("locust")
PYTEST_IMPORT = python_import("pytest")
UNITTEST_IMPORT = python_import("unittest")
TEST_CASE_USE = re.compile(
    r"\bunittest[ \t]*\.[ \t]*(?:IsolatedAsyncio)?TestCase\b"
    r"|\bfrom[ \t]+unittest[ \t]+import\b(?:[ \t]*\([^)]*?|[^\n]*)\b(?:IsolatedAsyncio)?TestCase\b"
    r"|\bimport[ \t]+unittest[ \t]+as[ \t]+(\w+)\b[\s\S]*?\b\1[ \t]*\.[ \t]*(?:IsolatedAsyncio)?TestCase\b")
OPENAPI_YAML = re.compile(r"""^(['"]?)(?:openapi|swagger)\1[ \t]*:""", re.MULTILINE)
# The test tools whose words after the tool name can name test files. Cargo selects by name, not by
# path: https://doc.rust-lang.org/cargo/commands/cargo-test.html
PATH_TOOLS = (
    "playwright", "cypress", "k6", "pytest", "vitest", "jest", "node", "schemathesis", "st", "oasdiff",
    "locust", "artillery",
)
PACKAGE_MANAGERS = ("npm", "pnpm", "yarn", "bun")
# Flags whose value can name a folder or a file that holds no test, or filters tests by name. The word
# after one of them is no operand. After any other flag the word stays: a word that names nothing
# gives no file a role, but a dropped test folder does.
VALUE_FLAGS = (
    "--project", "-p", "-c", "--config", "--root", "--roots", "--rootdir", "--rootDir", "--dir",
    "--confcutdir", "--tsconfig", "--output", "--outputDir", "--out", "--cov", "--ignore",
    "--ignore-glob", "--deselect", "--exclude", "--testPathIgnorePatterns", "-k", "-m", "-g", "--grep",
    "--grep-invert", "-t", "--testNamePattern", "--test-name-pattern", "--reporter", "--reporters",
    "-e", "--env", "-r", "--require", "--import",
)


# Flags that take each word up to the next flag as a value: Jest project names
# (https://jestjs.io/docs/cli).
MANY_VALUE_FLAGS = ("--selectProjects", "--ignoreProjects")
# Flags whose value after `=` names test files: https://docs.cypress.io/app/references/command-line,
# https://jestjs.io/docs/29.7/cli, https://jestjs.io/docs/cli and
# https://docs.locust.io/en/stable/configuration.html
PATH_VALUE_FLAGS = ("--spec", "--testPathPattern", "--testPathPatterns", "--locustfile")
# A test id of pytest (`::name`, https://docs.pytest.org/en/stable/how-to/usage.html), or a line (`:12`)
# after a file path: https://playwright.dev/docs/test-cli. A column can follow the line (`:12:3`):
# https://github.com/microsoft/playwright/blob/v1.54.0/packages/playwright/src/util.ts
PLACE_IN_FILE = re.compile(r"(\.\w+)(::.*|(:\d+)+)$")
# The words that add packages, by program. The words after one of them name packages, not test files.
INSTALL_WORDS = {
    # https://docs.npmjs.com/cli/v11/commands/npm-install
    "npm": ("install", "add", "i", "in", "ins", "inst", "insta", "instal", "isnt", "isnta", "isntal", "isntall"),
    # https://pnpm.io/cli/add and https://pnpm.io/cli/install
    "pnpm": ("add", "install", "i"),
    # https://classic.yarnpkg.com/en/docs/cli/
    "yarn": ("add", "install"),
    # https://bun.sh/docs/pm/cli/add and https://bun.sh/docs/pm/cli/install; `bun --help` names `a` and `i`
    "bun": ("add", "install", "a", "i"),
    # https://pip.pypa.io/en/stable/cli/pip_install/
    "pip": ("install",),
    "pip3": ("install",),
    # https://docs.astral.sh/uv/reference/cli/
    "uv": ("add",),
    # https://python-poetry.org/docs/cli/
    "poetry": ("add", "install"),
}
# The words that take a workspace name as their value: https://docs.npmjs.com/cli/v11/using-npm/config
# (`workspace`), https://pnpm.io/filtering and https://classic.yarnpkg.com/en/docs/cli/workspace
WORKSPACE_FLAGS = {"npm": ("-w", "--workspace"), "pnpm": ("-F", "--filter"), "yarn": ("workspace",)}
# The flags that run a package manager in another folder: https://docs.npmjs.com/cli/v11/using-npm/config
# (`prefix`), https://pnpm.io/pnpm-cli and https://classic.yarnpkg.com/en/docs/cli/
FOLDER_FLAGS = {"npm": ("--prefix",), "pnpm": ("-C", "--dir"), "yarn": ("--cwd",)}


def imports_test_module(path, extension):
    """Whether the file imports a module that only tests use."""
    if extension == ".py":
        return bool(LOCUST_IMPORT.search(python_code(path)))
    if not SCRIPT_FILE.search(path):
        return False
    text = read_text(path) or ""
    return any(token.group("import") for token in SCRIPT_TOKEN.finditer(text))


def is_interface(path, extension):
    """A .sql file, or a YAML or JSON file with the top-level key openapi or swagger."""
    if extension == ".sql":
        return True
    if extension in (".yaml", ".yml"):
        return bool(OPENAPI_YAML.search(read_text(path) or ""))
    if extension == ".json":
        data, _ = load(path, json.loads)
        return data is not None and ("openapi" in data or "swagger" in data)
    return False


# One token each: a line continuation, a quoted or escaped text, a comment, or a newline.
LINE_TOKEN = re.compile(r"""\\\n|'[^']*'|"(?:\\.|[^"\\])*"|\\.|(?<![^\s;&|()])#[^\n]*|\n""", re.DOTALL)


def one_line(command):
    """The command on one line: a newline that ends a command becomes `;`, and comments go."""
    def replace(match):
        token = match.group()
        if token == "\n":
            return ";"
        if token == "\\\n" or token.startswith("#"):
            return ""
        # A quoted word of shell signs only is a word, not a sign.
        quoted = token[0] in "'\"" and len(token) > 2 and set(token[1:-1]) <= set("();<>|&")
        return '""' if quoted else token

    return LINE_TOKEN.sub(replace, command)


def command_parts(command):
    """The simple commands of a command line, each a list of words, with "(" and ")" between them
    where a subshell starts and ends."""
    lexer = shlex.shlex(one_line(command), posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        words = list(lexer)
    except ValueError:
        return []
    parts = [[]]
    for word in words:
        if word and set(word) <= set(lexer.punctuation_chars):
            parts += [char for char in word if char in "()"]
            parts.append([])
        else:
            parts[-1].append(word)
    return [part for part in parts if part]


def tool_name(word):
    """The name of a program word, without its folder and its `@version`."""
    name = posixpath.basename(word)
    at = name.find("@", 1)
    return name[:at] if at > 0 else name


def tool_arguments(words):
    """The words after the test tool, or after `--` of a package script, else none."""
    names = [tool_name(word) for word in words]
    for index, name in enumerate(names):
        rest = words[index + 1:]
        # Node runs its test runner with --test
        # (https://nodejs.org/api/test.html#running-tests-from-the-command-line); without it, its file is
        # the program and the later words are its arguments (https://nodejs.org/api/cli.html).
        if name == "node" and "--test" not in rest:
            continue
        if name in PATH_TOOLS or names[index:index + 2] == ["bun", "test"]:
            return rest
    if words[0] in PACKAGE_MANAGERS and "--" in words:
        return words[words.index("--") + 1:]
    return []


def installs_packages(words):
    """Whether the command adds packages: an install word of a program, before what it runs."""
    workspace_flags = WORKSPACE_FLAGS.get(tool_name(words[0]), ())
    install_words, value = set(), False
    for word in words:
        if value:
            value = False
            continue
        # The word as written: a folder such as `packages/add` is no install word.
        if word in install_words:
            return True
        if tool_name(word) in PATH_TOOLS or word in ("--", "run", "exec", "test"):
            return False
        value = word in workspace_flags
        install_words.update(INSTALL_WORDS.get(tool_name(word), ()))
    return False


def manager_folder(words):
    """(the folder that a flag of the package manager names, else ".", the words without that flag)."""
    flags = FOLDER_FLAGS.get(tool_name(words[0]), ())
    for index in range(1, len(words)):
        flag, separator, path = words[index].partition("=")
        if flag in flags:
            end = index + (1 if separator else 2)
            return path if separator else "".join(words[index + 1:end]), words[:index] + words[end:]
        if words[index] == "--" or tool_name(words[index]) in PATH_TOOLS:
            break
    return ".", words


def names_source_files(arguments, names):
    """Whether the arguments name product files, whose related tests the tool then runs:
    https://vitest.dev/guide/cli and https://jestjs.io/docs/cli"""
    if any(word.partition("=")[0] == "--findRelatedTests" for word in arguments):
        return True
    if "vitest" not in names:
        return False
    # `related` is a subcommand: the first word that is no flag and no value of a flag.
    pairs = zip([""] + arguments, arguments)
    return next((word for before, word in pairs
                 if not word.startswith("-") and before not in VALUE_FLAGS), None) == "related"


# The shell words that can stand before a command in the same command part:
# https://www.gnu.org/software/bash/manual/html_node/Reserved-Words.html
BEFORE_COMMAND = ("!", "{", "do", "then", "else", "elif", "if", "while", "until", "time")


def path_operands(command):
    """The words of a group command that can name test files or folders, as paths from the folder
    where the command starts. The value of a flag is no operand."""
    folder, pushed, saved, operands, cases = ".", [], [], [], 0
    for words in command_parts(command):
        # A subshell keeps its folder changes:
        # https://www.gnu.org/software/bash/manual/html_node/Command-Grouping.html
        if words == "(":
            saved.append((folder, list(pushed), cases))
            continue
        if words == ")":
            # The `)` after a case pattern ends no subshell.
            if saved and saved[-1][2] == cases:
                folder, pushed, _ = saved.pop()
            continue
        while words and re.match(r"\w+=", words[0]):
            words = words[1:]
        if not words:
            continue
        # https://www.gnu.org/software/bash/manual/html_node/Directory-Stack-Builtins.html
        # The words hold the number of a redirect such as `2>`, which is no argument of the command.
        command_word = next((word for word in words if word not in BEFORE_COMMAND), "")
        cases += {"case": 1, "esac": -1}.get(command_word, 0)
        if words[0] in ("pushd", "popd") and words[-1] in ("1", "2"):
            words = words[:-1]
        if words == ["popd"]:
            folder = pushed.pop() if pushed else folder
            continue
        if words[0] in ("cd", "pushd") and len(words) == 2:
            if words[0] == "pushd":
                pushed.append(folder)
            folder = posixpath.join(folder, words[1])
            continue
        manager_dir, words = manager_folder(words)
        names = [tool_name(word) for word in words]
        arguments = tool_arguments(words)
        if installs_packages(words) or names_source_files(arguments, names):
            continue
        base = posixpath.join(folder, manager_dir)
        value = many = False
        for word in arguments:
            flag, _, path = word.partition("=")
            if path and flag in PATH_VALUE_FLAGS:
                word = path
            elif word.startswith("-"):
                many = word in MANY_VALUE_FLAGS
                value = many or word in VALUE_FLAGS
                continue
            elif value:
                value = many
                continue
            elif word in ("test", "run"):
                continue
            # Cypress takes a comma list of spec files. A comma inside braces is part of a glob.
            names = [PLACE_IN_FILE.sub(r"\1", name) for name in re.split(r",(?![^{}]*\})", word) if name]
            operands += [posixpath.normpath(posixpath.join(base, name)) for name in names]
    return operands


def under(root, rel):
    """rel as a path from root, or None when it is not below it."""
    if root == ".":
        return rel
    return rel[len(root) + 1:] if rel.startswith(root + "/") else None


def fits(path, pattern):
    """Whether a path fits a pattern, by its form only."""
    pieces = PLACEHOLDER.split(posixpath.normpath(pattern))
    expression = re.escape(pieces[0])
    for name, text in zip(pieces[1::2], pieces[2::2]):
        if name in ("stem", "ext"):
            expression += "[^/]+"
        elif text.startswith("/"):
            # A folder placeholder may stand for no folder: then its slash goes too.
            expression += "(?:[^/]+(?:/[^/]+)*/)?"
            text = text[1:]
        else:
            expression += "(?:[^/]+(?:/[^/]+)*)?"
        expression += re.escape(text)
    return re.fullmatch(expression, path) is not None


GLOB_TOKEN = re.compile(r"\*\*/|\*\*|\*|\?|\{[^{}]*\}")


def glob_expression(glob):
    """A glob as a regular expression. `**` crosses folders, `*` and `?` do not cross `/`."""
    tokens = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}
    expression, end = "", 0
    for match in GLOB_TOKEN.finditer(glob):
        token = match.group()
        expression += re.escape(glob[end:match.start()])
        expression += tokens.get(token) or "(?:%s)" % "|".join(map(glob_expression, token[1:-1].split(",")))
        end = match.end()
    return expression + re.escape(glob[end:])


def names_file(operand, rel):
    """Whether a path operand names the file: the file itself, a folder above it, or a glob that
    matches one of these."""
    if rel == operand or under(operand, rel) is not None:
        return True
    if not GLOB_TOKEN.search(operand):
        return False
    expression = glob_expression(operand)
    parts = rel.split("/")
    return any(re.fullmatch(expression, "/".join(parts[:end])) for end in range(1, len(parts) + 1))


def recorded_tests(settings, languages):
    """(the recorded patterns as (root, pattern), the path operands of the groups of an added
    kind as repo paths)."""
    roots = {item["name"]: item["root"] for item in languages}
    patterns, operands, kind_roots = [], [], {}
    groups = settings.get("groups")
    for group in groups if is_array_of_tables(groups) else []:
        kind, language, command = group.get("kind"), group.get("language"), group.get("command")
        if kind not in ADDED_KINDS:
            continue
        language = language if isinstance(language, str) else None
        root = valid_root(group.get("root")) or roots.get(language, ".")
        kind_roots.setdefault((language, kind), root)
        if isinstance(command, str):
            operands += [posixpath.normpath(posixpath.join(root, word)) for word in path_operands(command)]
    layout = settings.get("layout")
    for language in LANGUAGES:
        table = layout.get(language) if isinstance(layout, dict) else None
        if not isinstance(table, dict):
            continue
        base = roots.get(language, ".")
        if "test_path_pattern" in table:
            patterns.append((base, table["test_path_pattern"]))
        for kind, pattern in table.get("kind_path_patterns", {}).items():
            if kind in OTHER_EXTENSION.get(language, {}):
                pattern = pattern.replace("<ext>", OTHER_EXTENSION[language][kind])
            patterns.append((kind_roots.get((language, kind), base), pattern))
    return patterns, operands


def role(repo, patterns, operands, python_files, rel):
    """The role of a file. The first that applies wins."""
    path = os.path.join(repo, rel)
    parts = rel.split("/")
    name, extension = parts[-1], posixpath.splitext(rel)[1]
    if name in SUPPORT_NAMES or CONFIG_NAME.search(name):
        return "support"
    if any(part in TEST_FOLDERS for part in parts) or TEST_NAME.search(name):
        return "test"
    for root, pattern in patterns:
        inside = under(root, rel)
        if inside is not None and fits(inside, pattern):
            return "test"
    if extension == ".py":
        if name.startswith("test") and UNITTEST_IMPORT.search(python_code(path)):
            return "test"
        for root, globs in python_files:
            inside = under(root, rel)
            if inside is not None and fits_python_files(inside, globs):
                return "test"
    product = extension in PRODUCT_EXTENSIONS
    if product and any(names_file(operand, rel) for operand in operands):
        return "test"
    if imports_test_module(path, extension):
        return "test"
    if product:
        return "product"
    return "interface" if is_interface(path, extension) else "other"


# Each tool of an added kind, with the kind that it is for.
TOOL_KINDS = {
    "playwright": "e2e-browser", "cypress": "e2e-browser", "thirtyfour": "e2e-browser", "fantoccini": "e2e-browser",
    "testcontainers": "e2e-service", "pact": "contract", "schemathesis": "contract", "oasdiff": "contract",
    "k6": "load", "locust": "load", "artillery": "load",
}
TYPESCRIPT_TOOL_PACKAGES = {
    "@playwright/test": "playwright", "playwright": "playwright", "cypress": "cypress",
    "testcontainers": "testcontainers", "@pact-foundation/pact": "pact", "k6": "k6", "@types/k6": "k6",
    "artillery": "artillery",
}
# A plain `playwright` package of Python can be a part of the product, so only the test plugin counts.
PYTHON_TOOL_PACKAGES = {
    "pytest-playwright": "playwright", "testcontainers": "testcontainers", "pact-python": "pact",
    "schemathesis": "schemathesis", "locust": "locust",
}
RUST_TOOL_PACKAGES = {
    "testcontainers": "testcontainers", "testcontainers-modules": "testcontainers", "pact_consumer": "pact",
    "pact_verifier": "pact", "thirtyfour": "thirtyfour", "fantoccini": "fantoccini",
}
TOOL_FILES = (
    (re.compile(r"^playwright\.config\.[^.]+$"), "playwright"),
    (re.compile(r"^cypress\.config\.[^.]+$|^cypress\.json$"), "cypress"),
    (re.compile(r"^schemathesis\.toml$"), "schemathesis"),
    (re.compile(r"^\.oasdiff\.ya?ml$"), "oasdiff"),
    (re.compile(r"^locustfile\.py$|^locust\.conf$"), "locust"),
    (re.compile(r"^artillery\.(?:ya?ml|json)$"), "artillery"),
)
SCRIPT_TOOL_IMPORTS = (
    (re.compile(r"^@playwright/test$"), "playwright"), (re.compile(r"^cypress$"), "cypress"),
    (re.compile(r"^testcontainers$|^@testcontainers/"), "testcontainers"),
    (re.compile(r"^@pact-foundation/pact$"), "pact"), (re.compile(r"^k6(?:/|$)"), "k6"),
)
SCRIPT_IMPORT = re.compile(
    r"""//[^\n]*|/\*.*?\*/"""
    r"""|(?:\bfrom\s*|\bimport\s*\(?\s*|\brequire\s*\(\s*)(['"])(?P<module>[^'"\n]*)\1"""
    r"""|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`""", re.DOTALL)
# One pass, so that a comment mark inside a string starts no comment. A raw string has no escapes, and the
# quote in a character literal opens no string.
RUST_COMMENT_OR_STRING = re.compile(
    r'''//[^\n]*|/\*.*?\*/|\bb?r(#*)".*?"\1|'(?:\\.|[^'\\\n])'|"(?:\\.|[^"\\])*"''', re.DOTALL)
PYTHON_TOOL_IMPORTS = tuple((python_import(module), tool) for module, tool in (
    ("pytest_playwright", "playwright"), ("testcontainers", "testcontainers"), ("pact", "pact"),
    ("schemathesis", "schemathesis"), ("locust", "locust"),
))
RUST_TOOL_IMPORT = re.compile(
    r"\b(testcontainers|testcontainers_modules|pact_consumer|pact_verifier|thirtyfour|fantoccini)::")
COMMAND_TOOLS = {
    "playwright": "playwright", "cypress": "cypress", "k6": "k6", "schemathesis": "schemathesis",
    "st": "schemathesis", "oasdiff": "oasdiff", "locust": "locust", "artillery": "artillery",
}


# The words that start another program: the program is the next word that is no flag, assignment or time limit.
# uvx: https://docs.astral.sh/uv/guides/tools/
COMMAND_WRAPPERS = {
    "npx", "npm", "pnpm", "yarn", "bun", "bunx", "exec", "x", "dlx", "run", "uv", "uvx", "poetry", "python", "python3", "env", "timeout",
}
# The time limit that `timeout` takes before its program: https://man7.org/linux/man-pages/man1/timeout.1.html
DURATION = re.compile(r"^\d+(?:\.\d+)?[smhd]?$")
ENV_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
TOOL_IMAGES = {
    "grafana/k6": "k6", "artilleryio/artillery": "artillery", "locustio/locust": "locust",
    "tufin/oasdiff": "oasdiff", "schemathesis/schemathesis": "schemathesis",
}


def command_tool(words):
    """The tool that one simple command starts, else None."""
    if tool_name(words[0]) in ("docker", "podman"):
        images = (TOOL_IMAGES.get(word.split(":")[0]) for word in words[1:])
        return next((tool for tool in images if tool), None)
    for word in words:
        if not (word.startswith("-") or ENV_ASSIGNMENT.match(word) or DURATION.match(word)
                or word in COMMAND_WRAPPERS):
            return COMMAND_TOOLS.get(tool_name(word))
    return None


def manifest_tools(folder, names):
    """The tools that the manifests of one folder name."""
    found = set()
    if "package.json" in names:
        data, _ = load(os.path.join(folder, "package.json"), json.loads)
        for key in ("dependencies", "devDependencies"):
            for name in table_of(data, key):
                if name.startswith("@testcontainers/"):
                    found.add("testcontainers")
                elif name in TYPESCRIPT_TOOL_PACKAGES:
                    found.add(TYPESCRIPT_TOOL_PACKAGES[name])
    if "Cargo.toml" in names:
        data, _ = load(os.path.join(folder, "Cargo.toml"), tomllib.loads)
        data = data or {}
        deps = rust_dependencies(data)
        found |= {RUST_TOOL_PACKAGES[name] for name in deps if name in RUST_TOOL_PACKAGES}
    deps, _ = python_dependencies(folder)
    return found | {PYTHON_TOOL_PACKAGES[name] for name in deps if name in PYTHON_TOOL_PACKAGES}


def import_tools(path, extension):
    """The tools that the imports of one test file name."""
    if extension == ".py":
        code = python_code(path)
        return {tool for pattern, tool in PYTHON_TOOL_IMPORTS if pattern.search(code)}
    text = read_text(path) or ""
    if extension == ".rs":
        names = RUST_TOOL_IMPORT.findall(RUST_COMMENT_OR_STRING.sub(" ", text))
        return {RUST_TOOL_PACKAGES[name.replace("testcontainers_modules", "testcontainers-modules")]
                for name in names}
    modules = [token.group("module") for token in SCRIPT_IMPORT.finditer(text) if token.group("module")]
    return {tool for module in modules for pattern, tool in SCRIPT_TOOL_IMPORTS if pattern.search(module)}


def command_tools(settings):
    """The tools that the commands of the recorded groups start."""
    groups = settings.get("groups")
    found = set()
    for group in groups if is_array_of_tables(groups) else []:
        command = group.get("command")
        parts = command_parts(command) if isinstance(command, str) else []
        # "(" and ")" mark a subshell and are no command.
        found |= {command_tool(words) for words in parts if isinstance(words, list)}
    return found - {None}


def large_tools(repo, settings, patterns, operands, python_files):
    """{added kind: the tools found, in alphabetical order}."""
    found = command_tools(settings)
    for current, _, names in walk(repo):
        found |= manifest_tools(current, names)
        found |= {tool for pattern, tool in TOOL_FILES for name in names if pattern.search(name)}
        for name in names:
            extension = posixpath.splitext(name)[1]
            if extension not in PRODUCT_EXTENSIONS:
                continue
            tools = import_tools(os.path.join(current, name), extension)
            # Only a file that can add a tool needs its role.
            rel = "/".join([*parts_of(current, repo), name])
            if tools - found and role(repo, patterns, operands, python_files, rel) == "test":
                found |= tools
    return {
        kind: sorted(tool for tool in found if TOOL_KINDS[tool] == kind) for kind in sorted(ADDED_KINDS)
    }


# The candidate paths of a test file from the language root, in the order of the detection.
PATH_CANDIDATES = {
    "typescript": (
        "<dir>/<stem>.test.<ext>", "<dir>/<stem>.spec.<ext>", "<dir>/__tests__/<stem>.test.<ext>",
        "tests/<subdir>/<stem>.test.<ext>", "tests/<subdir>/<stem>.spec.<ext>",
        "test/<subdir>/<stem>.test.<ext>", "test/<subdir>/<stem>.spec.<ext>",
    ),
    "python": (
        "tests/test_<stem>.py", "tests/<subdir>/test_<stem>.py", "tests/<stem>_test.py",
        "<dir>/test_<stem>.py", "<dir>/<stem>_test.py",
    ),
    "rust": ("<package>/tests/<stem>.rs", "<package>/tests/<stem>_test.rs", "<package>/tests/test_<stem>.rs"),
}


def rust_place(base, rel):
    """(package folder, stem) of a Rust product file, with the stem of the Rust entry, else None.
    It skips the no-path cases of "Path derivation" that depend on the file. It does not check the
    test layout of the crate or a tests/<stem>/ folder: those are for write, and detection counts
    files that exist. rel and the package folder are paths from the language root `base`."""
    folder = posixpath.dirname(rel)
    while folder and not os.path.isfile(os.path.join(base, folder, "Cargo.toml")):
        folder = posixpath.dirname(folder)
    if not os.path.isfile(os.path.join(base, folder, "src", "lib.rs")):
        return None
    inner = under(posixpath.join(folder, "src"), rel)
    if inner is None or inner == "mod.rs" or inner.startswith("bin/"):
        return None
    if posixpath.basename(inner) in ("main.rs", "build.rs"):
        return None
    parts = inner.removesuffix(".rs").split("/")
    if len(parts) > 1 and parts[-1] == "mod":
        parts.pop()
    stem = "_".join(parts)
    return None if stem == "common" else (folder, stem)


def candidate_path(candidate, values):
    """The path that a candidate gives. An empty folder placeholder is dropped with its slash."""
    for name, value in values.items():
        candidate = candidate.replace(f"<{name}>" if value else f"<{name}>/", value)
    return candidate


def path_patterns(repo, language, root, is_product):
    """[{pattern, count}]: the candidates that test files of existing product files fit, the highest
    count first. A file that fits two candidates counts for the first one."""
    base = os.path.join(repo, root)
    files = set()
    for current, _, names in walk(base):
        parts = parts_of(current, base)
        files.update("/".join([*parts, name]) for name in names)
    first = {}
    for rel in files:
        if extension_language(rel) != language:
            continue
        folder, name = posixpath.split(rel)
        stem, extension = posixpath.splitext(name)
        package = ""
        if language == "rust":
            place = rust_place(base, rel)
            if place is None:
                continue
            package, stem = place
        values = {
            "dir": folder, "subdir": folder.partition("/")[2], "package": package,
            "stem": stem, "ext": extension[1:],
        }
        found = [(position, path) for position, candidate in enumerate(PATH_CANDIDATES[language])
                 if (path := candidate_path(candidate, values)) in files]
        # is_product reads the file, so it runs only for a file that has a candidate test.
        if found and is_product(posixpath.normpath(posixpath.join(root, rel))):
            for position, path in found:
                first[path] = min(position, first.get(path, position))
    counts = collections.Counter(first.values())
    return [
        {"pattern": PATH_CANDIDATES[language][position], "count": count}
        for position, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ]


def detect(repo, rules, scoped, manifests):
    entries = rules_entries(rules)
    languages = list_languages(repo, entries, manifests, tool_roots(rules["settings"]))
    build = {"rust": rust_facts, "typescript": typescript_facts, "python": python_facts}
    patterns, operands = recorded_tests(rules["settings"], languages)
    facts = {item["name"]: build[item["name"]](repo, item["root"]) for item in languages}
    python_files = [
        (item["root"], facts["python"]["runner"]["python_files"]["value"] or [])
        for item in languages if item["name"] == "python"
    ]
    return {
        "languages": languages,
        "entries": {text: route(repo, entries, rel) for text, rel in scoped},
        "roles": {text: role(repo, patterns, operands, python_files, rel) for text, rel in scoped},
        "large_tools": large_tools(repo, rules["settings"], patterns, operands, python_files),
        "path_patterns": {
            item["name"]: path_patterns(
                repo, item["name"], item["root"],
                lambda rel: role(repo, patterns, operands, python_files, rel) == "product",
            )
            for item in languages
        },
        "facts": facts,
    }


def main(argv):
    if len(argv) < 2 or not os.path.isdir(argv[1]):
        print("usage: intake.py <repo root> [file ...]", file=sys.stderr)
        return 2
    repo = argv[1]
    scoped = []
    for text in argv[2:]:
        rel = scope_path(repo, text)
        if rel is None:
            print(f"usage: the file {text!r} is empty or outside the repo root", file=sys.stderr)
            return 2
        scoped.append((text, rel))
    manifests = find_manifests(repo)
    try:
        rules = read_rules(repo, [name for name in LANGUAGES if manifests[name]])
        json.dumps(rules, indent=2, default=str, allow_nan=False)
    except (RecursionError, ValueError):
        rules = failure("the settings cannot be read as JSON (nan, inf or nesting too deep)", None)
    detected = detect(repo, rules, scoped, manifests)
    print(json.dumps({"rules": rules, "detected": detected}, indent=2, default=str, allow_nan=False))
    return 1 if rules["error"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
