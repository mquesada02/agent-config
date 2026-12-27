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
"""
import json

from postmortem_events import Refusal

KINDS = ("failure", "correction", "waste", "stale")
TEXT_KEYS = ("title", "cause", "change")
LIST_KEYS = ("groups", "texts", "quotes", "contradicts")
KEYS = frozenset(("kind", "target", *TEXT_KEYS, *LIST_KEYS))
QUOTE_MIN, QUOTE_MAX = 8, 500  # spec 11.9: the limits of the findings ledger


def need(condition, reason):
    if not condition:
        raise Refusal(reason)


def read_answer(path):
    """The problems of an answer file, with their form checked."""
    try:
        with open(path, encoding="utf-8") as handle:
            answer = json.load(handle)
    except (OSError, ValueError, RecursionError) as problem:
        raise Refusal(f"the answer is not valid JSON or cannot be read: {path}: {problem}")
    wrong = f"the answer is not of this form: {path}"
    need(isinstance(answer, list), f"{wrong}: it is no list of problems")
    for number, problem in enumerate(answer, 1):
        place = f"{wrong}: problem {number}"
        need(isinstance(problem, dict) and set(problem) <= KEYS, f"{place} is no object with the keys of a problem")
        need(isinstance(problem.get("target"), str) and problem["target"].strip(), f"{place} has no target")
        need(problem.get("kind") in list(KINDS), f"{place} has an unknown kind")
        need(all(isinstance(problem.get(key), str) and problem[key].strip() for key in TEXT_KEYS), f"{place} lacks a text")
        for key in LIST_KEYS:
            value = problem.get(key, [] if key in ("groups", "texts") else None)
            need(isinstance(value, list) and all(isinstance(item, str) for item in value), f"{place}: {key} is no list of texts")
            problem[key] = value
        need(problem["groups"] or problem["texts"], f"{place} names no group and no text: it is not of this form")
        need(problem["quotes"], f"{place} has no quote: it is not of this form")
    return answer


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
