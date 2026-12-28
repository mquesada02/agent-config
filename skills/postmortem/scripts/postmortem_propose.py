"""The rules of `propose` (spec #1330, sections 6.8, 8 and 10.1 to 10.5): the new cases, the minutes and the order of the merged
problems, the rule that each problem gets, the action and the text of a proposal, and the private names. `judge` also reads the
texts that the problems name. `postmortem.py` imports this module, reads the input files and writes the state and the report.
"""
import os
import re
from urllib.parse import urlsplit

from postmortem_check import no_space
from postmortem_events import Refusal, iso, minutes_in, parse_time, redact, within
from postmortem_texts import of_main, read_text

CASE_LIMIT, MINUTE_LIMIT = 2, 15  # spec 8.2 rule 4
NOT_APPLIED = (None, "failed")
MASK = "***"  # what `redact` puts in place of a secret


def to_apply(proposal):
    """An accepted proposal with no result or with the result `failed` (spec 10.6)."""
    return proposal.get("answer") == "accept" and proposal.get("result") in NOT_APPLIED


def squeezed(text):
    return " ".join(text.split())


def line_of(content, quote):
    """The line at which `quote` starts in `content`, without regard to white space, else None. Where `content` does not hold the
    quote as it is, a mask in the quote stands for the hidden text, and the shortest such place counts."""
    chars, lines = [], []
    for number, line in enumerate(content.split("\n"), 1):
        part = no_space(line)
        chars.append(part)
        lines += [number] * len(part)
    text, wanted = "".join(chars), no_space(quote)
    found = text.find(wanted)
    if found >= 0:
        return lines[found]
    # a mask stands only for what `redact` hides: the masked text is what a reader saw
    pieces = [re.escape(piece) for piece in wanted.split(MASK) if piece]
    if not pieces or wanted not in no_space(redact(content)):
        return None
    places = [match.span(1) for match in re.finditer(f"(?=({'.+?'.join(pieces)}))", text)]
    return lines[min(places, key=lambda place: place[1] - place[0])[0]] if places else None


# ---- cases ----

def event_case(event, quotes):
    case = {"type": "event", "event": event["event"], "session": event["session"], "transcript": event["transcript"], "row": event["row"],
            "time": event["time"], "minutes": event["minutes"], "quotes": quotes}
    if "pull_request" in event:
        case["link"] = event["pull_request"]["url"]
    details = [*event.get("evidence", ()), *event.get("findings", ())]
    if details:
        case["details"] = details
    return case


def found_part(written, masked):
    """The characters of the first masked file that holds `written` without regard to white space (spec 7.9), else None."""
    pattern = r"\s*".join(map(re.escape, no_space(written)))
    for text in masked:
        found = re.search(pattern, text)
        if found:
            return found[0]
    return None


def statements_of(problem, contents, shown):
    """(the statement cases, the quotes that are no statement) of a problem. A quote that a text of the problem holds is a wrong
    statement of that text. A problem with no group has only statements (spec 7.8, 8.1)."""
    cases, evidence = [], []
    masked = [redact(contents[path]) for path in problem["texts"] if contents.get(path) is not None] + shown
    for written in problem["quotes"]:
        # the characters of a masked file, never a second mask: a fragment alone can hide more than its whole text does
        part = found_part(written, masked)
        quote = redact(written) if part is None else part
        holders = []
        for path in problem["texts"]:
            content = contents.get(path)
            if content is None:
                continue
            line = line_of(content, quote)
            if line:
                holders.append((path, line))
        if not holders and problem["groups"]:
            evidence.append(quote)
            continue
        unread = [path for path in problem["texts"] if contents.get(path) is None]
        for path, line in holders or [((unread or problem["texts"])[0], None)]:
            case = {"type": "statement", "text": redact(path), "quote": quote, "line": line, "minutes": None}
            if not any(same_statement(case, other) for other in cases):
                cases.append(case)
                break
    return cases, evidence


def same_statement(one, other):
    """Spec 8.1: the same text, and one quote holds the other after white space is reduced to one space."""
    first, second = squeezed(one["quote"]), squeezed(other["quote"])
    return one["text"] == other["text"] and (first in second or second in first)


def still_held(proposal, states):
    """True when what `proposal` holds is no new case: rejected, not applied yet, listed, or with an issue that is not closed."""
    if proposal.get("answer") == "reject" or proposal.get("result") in (*NOT_APPLIED, "listed"):
        return True
    return bool(proposal.get("issue")) and states.get(proposal["id"], "unknown") != "closed"


def is_new(case, earlier, states):
    """Spec 8.1. Every event is a new case, but a dead link."""
    if case["type"] == "dead-link":
        def holds(proposal):
            return any(item["text"] == case["text"] and item["target"] == case["target"] for item in proposal.get("dead_targets") or ())
    elif case["type"] == "statement":
        def holds(proposal):
            return any(same_statement(case, item) for item in proposal.get("statements") or ())
    else:
        return True
    return not any(holds(proposal) and still_held(proposal, states) for proposal in earlier)


def cases_of(problem, events, contents, shown):
    """(all cases, the quotes that are no statement, the minutes of the events) of a problem."""
    statements, quotes = statements_of(problem, contents, shown)
    cases, spans = [], {}
    for event in events:
        if event["group"] not in problem["groups"]:
            continue
        if event["event"] == "dead-link":
            cases += [{"type": "dead-link", "text": event["text"], "target": item["target"], "line": item["line"],
                       "source": item["source"], "minutes": None} for item in event["targets"]]
        else:
            cases.append(event_case(event, quotes))
        for path, found in (event["spans"] or {}).items():
            spans.setdefault(path, []).extend((parse_time(start), parse_time(end)) for start, end in found)
    return cases + statements, quotes, minutes_in(spans)


# ---- the target and the action ----

class Targets:
    """Which file belongs to which target (spec 10.1 to 10.4). `config_repo` is the config folder when it is a config repo, else None."""

    def __init__(self, main, worktrees, parents, memory, config, config_repo, tracked):
        self.main, self.memory, self.config, self.config_repo, self.tracked = main, os.path.realpath(memory), config, config_repo, tracked
        self.worktrees, self.parents = worktrees, parents
        self.listed = {}  # one `git ls-files` per repo

    def path(self, written):
        """The full path that `written` names: from the repo root, and a path in a worktree stands for the main checkout."""
        full = os.path.join(self.main, os.path.expanduser(written))
        return of_main(full, self.main, self.worktrees, self.parents)

    def in_memory(self, full):
        """True when the resolved file is inside the `memory/` folder."""
        real = os.path.realpath(full)
        return real != self.memory and within(real, self.memory)

    def of_repo(self, repo, full):
        """True for a file that git tracks in `repo`, and for a new file in a top folder that holds tracked files."""
        if repo not in self.listed:
            found = self.tracked(repo)
            if found is None:
                raise Refusal(f"git cannot list the files of {repo}")
            self.listed[repo] = set(found)
        names = self.listed[repo]
        relative = os.path.relpath(os.path.realpath(full), os.path.realpath(repo))
        if relative in names:
            return True
        top = relative.split(os.sep)[0]
        return not os.path.lexists(full) and top != relative and any(name.startswith(top + "/") for name in names)

    def kind(self, written):
        """"memory", "config", "product" or "other"."""
        try:
            full = self.path(written)
            if self.in_memory(full):
                return "memory"
            roots = {os.path.realpath(self.config): "config"}
            if os.path.realpath(self.main) not in roots:
                roots[os.path.realpath(self.main)] = "product"
            for root in sorted(roots, key=len, reverse=True):  # the deepest folder that holds the target
                if within(full, root):
                    repo = self.config_repo if roots[root] == "config" else self.main
                    return roots[root] if repo and self.of_repo(repo, full) else "other"
        except ValueError:  # a text with a NUL or a lone surrogate is no path
            return "other"
        return "other"


def action_of(kind, known, tracker):
    """Spec 5.9. A known problem gets a comment also when its target is a memory: 8.2 rule 3 says so."""
    if known:
        return "comment"
    if kind == "memory":
        return "edit-memory"
    if kind == "config" or (kind == "product" and tracker):
        return "new-issue"
    return "list"


def filled(value):
    return isinstance(value, str) and bool(value.strip())


def checked_text(action, text, targets, place):
    """The text of a proposal, in the form of its action (spec 5.8). Refuses another form and an edit outside `memory/` (10.1)."""
    if action == "new-issue":
        if not (isinstance(text, dict) and set(text) == {"title", "body"} and filled(text["title"]) and filled(text["body"])
                and text["title"].splitlines() == [text["title"]]):
            raise Refusal(f"{place}: the text of a new issue is an object with a title of one line and a body")
        return text
    if action != "edit-memory":
        if not filled(text):
            raise Refusal(f"{place}: the text of the action {action} is a text")
        return text
    if not (isinstance(text, list) and text and all(isinstance(edit, dict) and set(edit) == {"file", "old", "new"}
            and filled(edit["file"]) and isinstance(edit["old"], str) and isinstance(edit["new"], str) for edit in text)):
        raise Refusal(f"{place}: the text of a memory change is a list of edits with file, old and new")
    edits = []
    for edit in text:
        try:
            full = targets.path(edit["file"])
            inside = targets.in_memory(full)
        except ValueError:
            inside = False
        if not inside:
            raise Refusal(f"{place}: the edit is not inside the memory/ folder: {edit['file']}")
        edits.append({**edit, "file": full})
    return edits


# ---- the private names ----

def held_name(text, names, allowed):
    """The first private name that `text` holds, without regard to case, else None (spec 10.5). A name inside an allowed name that
    stands alone in the text is not held. The number of an issue or of a PR after the name is a part of it."""
    text = text.casefold()
    spans = [found.span() for name in allowed if name
             for found in re.finditer(rf"(?<![\w./-]){re.escape(name.casefold())}(?:/(?:issues|pull)/\d+)?(?![\w/-]|\.\w)", text)]
    for name in names:
        wanted = name.casefold()
        if wanted not in text:  # most names are absent, and each would need its own compiled pattern
            continue
        for found in re.finditer(rf"(?={re.escape(wanted)})", text):
            start, end = found.start(), found.start() + len(wanted)
            if not any(low <= start and end <= high for low, high in spans):
                return name
    return None


def web_parts(link):
    """(host, path) of a link, with or with no scheme, else (None, "")."""
    try:
        parts = urlsplit(link if "//" in link else "//" + link)
        return parts.hostname, parts.path
    except ValueError:
        return None, ""


def in_repo(link, pair):
    """True when the link is in the GitHub repo `pair`, with any scheme, port or `www.`."""
    host, path = web_parts(link)
    return (host or "").removeprefix("www.") == "github.com" and path.casefold().startswith(f"/{pair}/".casefold())


def goes_to_config(action, kind, issue, config_pair, repo_pair):
    """True when the text of the proposal is sent to the config repo. The repo of the run can be another clone of it."""
    if action == "comment":
        return config_pair is not None and in_repo(issue, config_pair)
    return action == "new-issue" and (kind == "config" or (config_pair is not None and repo_pair == config_pair))


# ---- the rules ----

def open_issue(problem, earlier, states):
    """The link of the open issue of a problem, else None: the match when it is open, else that of the newest earlier proposal that
    has one (spec 8.2 rule 3). An `unknown` state counts as open."""
    match = problem["issue"]
    if isinstance(match, dict) and match["state"] == "open":
        return match["link"]
    return next((item["issue"] for item in reversed(earlier) if item.get("issue") and states.get(item["id"], "unknown") != "closed"), None)


def closed_issue(problem, earlier, states):
    match = problem["issue"]
    if isinstance(match, dict) and match["state"] == "closed":
        return match["link"]
    return next((item["issue"] for item in reversed(earlier) if item.get("issue") and states.get(item["id"]) == "closed"), None)


# The fragment of a comment link on GitHub, GitLab and Linear. Another `#` is a part of the link.
COMMENT_FRAGMENT = re.compile(r"#(?:issuecomment-|note_|comment-)\w+$")


def issue_of(link):
    """The link of the issue: the link of a comment, which 5.8 stores as the issue link, names it with a fragment."""
    return COMMENT_FRAGMENT.sub("", link.rstrip("/")).rstrip("/")


def github_issue(link):
    """(`<owner>/<repo>`, number) of an issue link on GitHub, else None."""
    found = re.search(r"github\.com/([\w.-]+/[\w.-]+)/issues/(\d+)$", issue_of(link))
    return found and found.groups()


def same_repo(link, pair):
    found = github_issue(link)
    return bool(found and pair and found[0].casefold() == pair.casefold())


def bare_number(body, number):
    return bool(re.search(rf"(?<![\w./-])#{number}(?!\w)", body))


def links(body, link, pair):
    """True when `body`, sent to the GitHub repo `pair`, holds the link, or for an issue on GitHub `<owner>/<repo>#<number>`
    of its repo, or `#<number>` when its repo is `pair`."""
    link = issue_of(link)
    if re.search(rf"{re.escape(link)}(?![\w-])", body):
        return True
    found = github_issue(link)
    if not found:
        return False
    group, number = found
    long = re.search(rf"(?<![\w./-]){re.escape(group)}#{number}(?!\w)", body, re.IGNORECASE)
    return bool(long) or (same_repo(link, pair) and bare_number(body, number))


def check_closed_link(body, closed, to_config, pairs, names, allowed, place):
    """Refuses the text of a new issue that does not link the closed issue (spec 8.2). A config issue cannot link an issue
    whose link holds a private name (spec 10.5), so it needs no link, but it must not name another issue by the same number."""
    config_pair, repo_pair = pairs
    pair = config_pair if to_config else repo_pair
    if to_config and not same_repo(closed, pair) and held_name(closed, names, allowed):
        found = github_issue(closed)
        if found and bare_number(body, found[1]):
            raise Refusal(f"{place}: the text of the new issue names #{found[1]}, which is another issue in the config repo")
    elif not links(body, closed, pair):
        raise Refusal(f"{place}: the text of the new issue does not link the closed issue: {closed}")


def check_sent(action, kind, issue, closed, text, pairs, names, allowed, place):
    """The checks of a text that is sent, for `propose` and `replace`: the link to a closed issue (spec 8.2) and, for the config
    repo, the private names (spec 10.5)."""
    to_config = goes_to_config(action, kind, issue, *pairs)
    if action == "new-issue" and closed:
        check_closed_link(text["body"], closed, to_config, pairs, names, allowed, place)
    if to_config:
        sent = "\n".join(text.values()) if isinstance(text, dict) else text
        name = held_name(sent, names, allowed)
        if name:
            raise Refusal(f"{place}: the text for the config repo holds a private name: {name}")


def check_problems(problems, run, proposals):
    """Refuses a problem that names something that the run or the state does not have, and a group in two problems (spec 7.13)."""
    groups = {group["id"] for group in run["groups"]}
    known = {item["id"]: item for item in proposals}
    named = {}
    for number, problem in enumerate(problems, 1):
        place = f"problem {number}"
        for group in problem["groups"]:
            if group not in groups:
                raise Refusal(f"{place} names an unknown group id: {group}")
            if named.setdefault(group, number) != number:
                raise Refusal(f"one group is in two problems: {group}")
        for path in problem["texts"]:
            if path not in run["texts_in_scope"]:
                raise Refusal(f"{place} names a path that is not in the list of the texts in scope: {path}")
        for proposal in problem["earlier"]:
            if proposal not in known:
                raise Refusal(f"{place} names an unknown earlier proposal: {proposal}")
            if known[proposal].get("issue") and proposal not in problem["issue_states"]:
                raise Refusal(f"{place} has no state in issue_states for the earlier proposal: {proposal}")


def judge(problems, run, shown, proposals, targets, pairs, allowed, run_id):
    """(one entry per problem in the order of spec 8.3, the new proposals in that order, the cases to add per earlier proposal id,
    why each text that cannot be read cannot be read). `shown` are the masked files that the readers got. `pairs` are the GitHub names of the config repo and of the repo of the run, each or None."""
    check_problems(problems, run, proposals)
    states = {key: value for problem in problems for key, value in problem["issue_states"].items()}
    unreadable = []
    contents = {path: read_text(path, unreadable) for path in dict.fromkeys(path for problem in problems for path in problem["texts"])}

    entries = []
    for number, problem in enumerate(problems, 1):
        cases, quotes, minutes = cases_of(problem, run["events"], contents, shown)
        cases = [case for case in cases if is_new(case, proposals, states)]
        entries.append({"problem": problem, "number": number, "cases": cases, "quotes": quotes, "minutes": minutes})
    entries.sort(key=lambda entry: (-entry["minutes"], -len(entry["cases"]), entry["problem"]["title"]))

    made, added = [], {}
    for entry in entries:
        problem, cases = entry["problem"], entry["cases"]
        named = set(problem["earlier"])
        earlier = [item for item in proposals if item["id"] in named]  # in the order of the state: the newest one is the last
        entry["link"] = open_issue(problem, earlier, states)
        rejected = [item for item in earlier if item.get("answer") == "reject"]
        waiting = [item for item in earlier if to_apply(item)]
        if rejected or waiting:
            entry["section"] = "rejected" if rejected else "to-apply"
            entry["earlier"] = (rejected or waiting)[-1]
            added.setdefault(entry["earlier"]["id"], []).extend(cases)
            continue
        entry["section"] = "known" if entry["link"] else "new"
        if not cases:
            continue
        if not entry["link"] and not (len(cases) >= CASE_LIMIT or entry["minutes"] >= MINUTE_LIMIT or problem["kind"] == "correction"):
            continue
        place = f"problem {entry['number']}"
        kind = targets.kind(problem["target"])
        action = action_of(kind, entry["link"], problem["tracker"])
        text = checked_text(action, problem["text"], targets, place)
        closed = closed_issue(problem, earlier, states)
        check_sent(action, kind, entry["link"], closed, text, pairs, run["private_names"], allowed, place)
        entry["proposal"] = {
            "id": f"{run_id}-p{len(made) + 1}", "run": run_id, "kind": problem["kind"], "title": problem["title"],
            "cause": problem["cause"], "cases": cases, "minutes": entry["minutes"], "statements": held_by(cases, "statement", "quote"),
            "dead_targets": held_by(cases, "dead-link", "target"), "target": problem["target"], "action": action,
            "issue": entry["link"], "text": text, "answer": None, "answered": None, "note": None, "result": None, "link": None}
        entry["checks"] = {"target_kind": kind, "closed_issue": closed}  # for `replace`, in a later call
        made.append(entry["proposal"])
    return entries, made, added, unreadable


def held_by(cases, kind, key):
    return [{"text": case["text"], key: case[key]} for case in cases if case["type"] == kind]


def add_cases(proposals, added):
    """Adds the new cases to the earlier proposals of 8.2 rules 1 and 2. Their text and minutes stay."""
    for proposal in proposals:
        cases = added.get(proposal["id"])
        if cases:
            for key, more in (("cases", cases), ("statements", held_by(cases, "statement", "quote")),
                              ("dead_targets", held_by(cases, "dead-link", "target"))):
                proposal[key] = [*(proposal.get(key) or []), *more]


def run_id(state):
    """An id that no earlier run of this state has."""
    # each run that was stored has its private names, also a run with no proposal
    numbers = [int(found.group(1)) for found in (re.fullmatch(r"r(\d+)", item) for item in state["private_names"]) if found]
    return f"r{max(numbers, default=0) + 1}"


def stored_sessions(run):
    """The session entries of the pending run (spec 5.2): read sessions up to their last row, skipped ones from where they were."""
    sessions = {entry["id"]: {"from": entry["last"]} for entry in run["sessions"]["read"]}
    sessions.update({entry["id"]: {"from": entry["from"], "skipped": True} for entry in run["sessions"]["skipped"]})
    return sessions


def report_date(run):
    """The local date of the run."""
    return parse_time(run["range"]["to"]).astimezone().strftime("%Y-%m-%d")


def finished_before(state, run):
    """True when a run finished after this one was collected: its range starts before the marker, so its rows are read already."""
    return state["marker"] is not None and parse_time(run["range"]["from"]) < parse_time(state["marker"])


def marker_of(run):
    return iso(parse_time(run["range"]["to"]))
