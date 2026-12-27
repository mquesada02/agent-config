"""The answer of a reader (spec #1330, 7.8 and 7.9): a JSON list of problems, each with these keys:

    kind         "failure", "correction", "waste" or "stale"
    title        a text
    cause        a text
    groups       the ids of its groups     (groups or texts, or both)
    texts        the paths of its texts
    quotes       a list of one or more quotes
    target       the target file
    change       a text
    contradicts  a list of paths of contradicted texts

The merged problems file of the main session (spec 7.11) is such a list too. Each problem also has:

    earlier      the ids of all earlier proposals with the same cause
    issue        null, "unknown" (the search failed) or {"link": ..., "state": "open" or "closed"}
    issue_states {proposal id: "open", "closed" or "unknown"} for each earlier proposal with an issue link
    tracker      true when the product repo has a tracker
    text         the full text of the change: a list of {"file", "old", "new"} edits (`edit-memory`), {"title", "body"} (`new-issue`),
                 else a text
"""
import json

from postmortem_events import Refusal

KINDS = ("failure", "correction", "waste", "stale")
TEXT_KEYS = ("title", "cause", "change")
LIST_KEYS = ("groups", "texts", "quotes", "contradicts")
KEYS = frozenset(("kind", "target", *TEXT_KEYS, *LIST_KEYS))
MERGED_KEYS = KEYS | {"earlier", "issue", "issue_states", "text", "tracker"}
ISSUE_STATES = ["open", "closed", "unknown"]  # a list compares, so a value of any form can be tested
QUOTE_MIN, QUOTE_MAX = 8, 500  # spec 11.9: the limits of the findings ledger


def need(condition, reason):
    if not condition:
        raise Refusal(reason)


def read_list(path, what):
    try:
        with open(path, encoding="utf-8") as handle:
            found = json.load(handle)
    except (OSError, ValueError, RecursionError) as problem:
        raise Refusal(f"{what} is not valid JSON or cannot be read: {path}: {problem}")
    need(isinstance(found, list), f"{what} is not of this form: {path}: it is no list of problems")
    return found


def check_form(problem, place, keys):
    """Refuses a problem that is no object with these keys and the form of spec 7.8."""
    need(isinstance(problem, dict) and set(problem) <= keys, f"{place} is no object with the keys of a problem")
    need(isinstance(problem.get("target"), str) and problem["target"].strip(), f"{place} has no target")
    need(problem.get("kind") in KINDS, f"{place} has an unknown kind")
    need(all(isinstance(problem.get(key), str) and problem[key].strip() for key in TEXT_KEYS), f"{place} lacks a text")
    for key in LIST_KEYS:
        value = problem.get(key, [] if key in ("groups", "texts") else None)
        need(isinstance(value, list) and all(isinstance(item, str) for item in value), f"{place}: {key} is no list of texts")
        problem[key] = value
    need(problem["groups"] or problem["texts"], f"{place} names no group and no text: it is not of this form")
    need(problem["quotes"], f"{place} has no quote: it is not of this form")


def read_answer(path):
    """The problems of an answer file, with their form checked."""
    answer = read_list(path, "the answer")
    for number, problem in enumerate(answer, 1):
        check_form(problem, f"the answer is not of this form: {path}: problem {number}", KEYS)
    return answer


def read_problems(path):
    """The merged problems of the main session (spec 7.11), with their form checked. The form of `text` depends on the action, so
    `propose` checks it."""
    problems = read_list(path, "the problems file")
    for number, problem in enumerate(problems, 1):
        place = f"the problems file is not of this form: {path}: problem {number}"
        check_form(problem, place, MERGED_KEYS)
        need(all(quote.split() for quote in problem["quotes"]), f"{place}: a quote is blank")
        need(all(key in problem for key in ("earlier", "issue", "text", "tracker")), f"{place} lacks earlier, issue, text or tracker")
        earlier = problem["earlier"]
        need(isinstance(earlier, list) and all(isinstance(item, str) for item in earlier), f"{place}: earlier is no list of ids")
        issue = problem["issue"]
        need(issue in (None, "unknown") or (isinstance(issue, dict) and set(issue) == {"link", "state"}
             and isinstance(issue["link"], str) and issue["link"].strip() and issue["state"] in ("open", "closed")),
             f"{place}: issue is not null, \"unknown\" or a link with the state open or closed")
        states = problem.setdefault("issue_states", {})
        need(isinstance(states, dict) and all(value in ISSUE_STATES for value in states.values()),
             f"{place}: issue_states has a state that is not open, closed or unknown")
        need(isinstance(problem["tracker"], bool), f"{place}: tracker is not true or false")
    return problems


def no_space(text):
    return "".join(text.split())


def check_answer(problems, groups, scope, corpus):
    """Refuses a problem that names an unknown group or text, or that has a wrong quote. `corpus` holds the content of the batch and,
    for a text reader, of each text of the index."""
    corpus = [no_space(content) for content in corpus]
    for number, problem in enumerate(problems, 1):
        place = f"problem {number}"
        for group in problem["groups"]:
            need(group in groups, f"{place} names an unknown group id: {group}")
        for path in (*problem["texts"], *problem["contradicts"]):
            need(path in scope, f"{place} names a path that is not in the list of the texts in scope: {path}")
        for quote in problem["quotes"]:
            # as the ledger counts: at most 500 characters as written, and at least 8 with each run of white space as one
            need(len(quote) <= QUOTE_MAX and len(" ".join(quote.split())) >= QUOTE_MIN, f"{place}: a quote needs 8 to 500 characters")
            need(any(no_space(quote) in content for content in corpus), f"{place}: a quote is not in the batch or in a text: {quote!r}")
