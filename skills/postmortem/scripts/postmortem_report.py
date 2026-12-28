"""The report of a run (spec #1330, 9.1 and 9.2). Each text is masked alone (a quote arrives masked), and each free text is on one line or in a quoted
block, so no text of a transcript can look like a heading. The proposal part is the last part, from `PROPOSALS_HEADING` on, so a later
command can write it again.
"""
from postmortem_events import redact

PROPOSALS_HEADING = "## Proposals"
SECTIONS = (("new", "Problems"), ("known", "Known problems"), ("rejected", "Rejected problems"),
            ("to-apply", "Problems with a proposal to apply"))


def line(value):
    """A value as one masked line."""
    return " ".join(redact(str(value)).split())


def quoted(value):
    """A quote of a proposal as one line. A second mask of the fragment alone can hide all of it."""
    return " ".join(value.split())


def block(value):
    """A value as a masked quoted block."""
    return ["  > " + part for part in redact(str(value)).splitlines()]


def measured(minutes):
    return "not measured" if minutes is None else f"{minutes:g} minutes"


def listing(items):
    return [f"- {item}" for item in items] or ["- none"]


def case_lines(case):
    if case["type"] == "statement":
        place = line(case["text"]) + ("" if case["line"] is None else f", line {case['line']}")
        return [f"- statement, {measured(case['minutes'])}: {quoted(case['quote'])} ({place})"]
    if case["type"] == "dead-link":
        return [f"- dead link, {measured(case['minutes'])}: {line(case['target'])} ({line(case['text'])}, line {case['line']}: "
                f"{line(case['source'])})"]
    if case.get("link"):
        place = line(case["link"])
    elif case["transcript"] is None:  # a review round with no row before it: its findings are the evidence
        place = f"session {line(case['session'])}, no row"
    else:
        place = f"session {line(case['session'])}, transcript {line(case['transcript'])}, row {case['row']}"
    return [f"- {case['event']}, {measured(case['minutes'])}: {place}"] + [f"  - {line(item)}" for item in case.get("details", ())]


def problem_lines(entry):
    problem = entry["problem"]
    lines = [f"### {line(problem['title'])}", "",
             f"{problem['kind']}, new cases: {len(entry['cases'])}, minutes: {entry['minutes']:g}", f"Cause: {line(problem['cause'])}"]
    if entry["link"]:
        lines.append(f"Open issue: {line(entry['link'])}")
    if entry["section"] == "rejected":
        lines.append(f"Rejected on {line(entry['earlier'].get('answered') or 'an unknown date')} ({line(entry['earlier']['id'])})")
    if entry["section"] == "to-apply":
        lines.append(f"Proposal {line(entry['earlier']['id'])} is to apply, result: {line(entry['earlier'].get('result') or 'none')}")
    lines.append(f"Proposal: {entry['proposal']['id']}" if "proposal" in entry else "No proposal")
    lines += [f"Quote: {quoted(quote)}" for quote in entry["quotes"]]
    for case in entry["cases"]:
        lines += case_lines(case)
    return lines + [""]


def text_lines(proposal):
    """The change of a proposal: a change that the skill cannot write stays readable here."""
    text = proposal.get("text")
    if isinstance(text, list):
        lines = []
        for edit in text:
            lines += [f"- file: {line(edit['file'])}", "  old:", *block(edit["old"]), "  new:", *block(edit["new"])]
        return lines
    if isinstance(text, dict):
        return [f"- title: {line(text['title'])}", *block(text["body"])]
    return block(text)


def state_lines(proposal):
    """What `answer`, `replace`, `apply` and `result` stored for a proposal."""
    lines = [f"answer: {proposal.get('answer') or 'none'}, result: {proposal.get('result') or 'none'}"]
    for key in ("answered", "issue", "link", "reason"):
        if proposal.get(key):
            lines.append(f"{key}: {line(proposal[key])}")
    text = proposal.get("text")
    lines += [f"changed edit {number}: {line(text[number - 1]['file'])}" for number in proposal.get("changed") or ()]
    if proposal.get("note"):
        lines += ["note:", *block(proposal["note"])]
    return lines


def with_proposals(written, proposals):
    """The report `written` with its proposal part written again. The part is the last one, from its heading on."""
    head = written.rfind(f"\n{PROPOSALS_HEADING}\n")
    return (written[:head] if head >= 0 else written.rstrip("\n") + "\n") + "\n" + proposal_part(proposals)


def proposal_part(proposals):
    """The part of the report with each proposal of the run, its answer and its result."""
    lines = [PROPOSALS_HEADING, ""]
    for proposal in proposals:
        lines += [f"### {proposal['id']}: {line(proposal['title'])}", "",
                  f"action: {proposal['action']}, target: {line(proposal['target'])}",
                  *state_lines(proposal), *text_lines(proposal), ""]
    if not proposals:
        lines += ["No proposal.", ""]
    return "\n".join(lines)


def session_lines(sessions):
    lines = [f"Read: {len(sessions['read'])}"]
    lines += [f"- {line(entry['id'])}: from {entry['from']} to {entry['last']}" for entry in sessions["read"]]
    lines.append(f"Skipped, they run: {len(sessions['skipped'])}")
    lines += [f"- {line(entry['id'])}: read from {entry['from']} in the next run" for entry in sessions["skipped"]]
    lines.append("Unattributed, not read:")
    return lines + listing(f"{line(entry['parent'])}: {entry['sessions']} sessions" for entry in sessions["unattributed"])


def source_reasons(run, problems):
    """Each source that was not available, with its reason."""
    found = [f"{line(item['source'])}: {line(item['reason'])}" for item in run["unavailable"]]
    found += [f"{item['event']} not checked: {line(item['reason'])}" for item in run["not_checked"]]
    found += [f"tracker: the search for an issue failed: {line(problem['title'])}" for problem in problems if problem["issue"] == "unknown"]
    return found


def report(run_id, run, problems, entries, proposals, unknown_issues):
    """The text of the report. `entries` are those of `judge`, in the order of spec 8.3."""
    lost = run["lost"]
    lost_period = f"{lost['from']} to {lost['to']}" if lost else "none"
    lines = [f"# Postmortem {run_id}", "", "## Run", "",
             f"- range: {run['range']['from']} to {run['range']['to']}",
             f"- lost period: {lost_period}"]
    if run["lost_at_boot"]:
        lines.append(f"- the ledgers and the audit records from before {run['lost_at_boot']} are lost")
    lines += [f"- waiting time for the owner: {run['waiting_minutes']:g} minutes", f"- unreadable rows: {run['invalid_rows']}",
              f"- calls with an unknown result, counted as not failed: {run['unknown_results']}",
              f"- review rounds not used, their reviewer has no transcript: {run['rounds_without_transcript']}",
              "", "## Sessions", "", *session_lines(run["sessions"]), "", "## Sources not available", "",
              *listing(source_reasons(run, problems)), "", "## Issues with an unknown state", "",
              *listing(line(link) for link in unknown_issues), ""]
    for section, heading in SECTIONS:
        lines += [f"## {heading}", ""]
        found = [entry for entry in entries if entry["section"] == section]
        for entry in found:
            lines += problem_lines(entry)
        if not found:
            lines += ["None.", ""]
    named = {group for problem in problems for group in problem["groups"]}
    lines += ["## Groups that no problem names", "",
              *listing(f"{group['id']} {group['event']}: {line(group['label'])} (count {group['count']}, {measured(group['minutes'])})"
                       for group in run["groups"] if group["id"] not in named and group["event"] != "owner-input"), ""]
    return "\n".join(lines) + "\n" + proposal_part(proposals)
