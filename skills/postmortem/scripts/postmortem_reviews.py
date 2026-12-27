"""The sources of events that are no transcript (spec #1330, sections 3.6, 6, 6.5 and 6.9): the review rounds and audit records of the
export, and the closed pull requests that `gh` gives. `postmortem.py` imports this module.
"""
import collections
import datetime
import json
import subprocess

from postmortem_events import parse_time, redact

PULL_LIMIT = 1000
PULL_FIELDS = {"number": int, "title": str, "headRefName": str, "url": str, "isCrossRepository": bool}
TIMEOUT_SECONDS = 120


def branch_events(exported):
    """The events of each branch whose ledger could be used."""
    for entry in (exported or {}).get("branches", {}).values():
        if isinstance(entry.get("events"), list):
            yield entry["events"]


def rounds_of(exported):
    """Each review round of the exported ledgers: the loop and phase, its reviewers and time, the kind of its cap event (or
    None), its Blocking findings when it has a cap event, and `end`, the time of the last round of the phase (spec 6, 6.7 and 6.9)."""
    caps = (exported or {}).get("base_caps")
    caps = caps if isinstance(caps, dict) else {}
    found = []
    for events in branch_events(exported):
        rounds, findings, statuses, verdicts = [], {}, {}, {}
        ends = collections.defaultdict(list)
        for event in events:
            kind = event.get("kind")
            if kind == "round":
                rounds.append(event)
                ends[(event["loop"], event["phase"])].append(parse_time(event["time"]))
            elif kind == "finding":
                findings[event["id"]] = event
            elif kind == "finding-amend":
                findings[event["id"]] = {**findings[event["id"]], "reason": event["reason"]}  # a copy: the export stays
            elif kind == "status":
                statuses[event["finding"]] = event["status"]
            elif kind == "verdict":
                verdicts[event["finding"]] = event["result"]
        for event in rounds:
            phase = (event["loop"], event["phase"])
            blocking = [item for item in findings.values() if item["type"] == "Blocking"
                        and (item["loop"], item["phase"], item["round"]) == (*phase, event["round"])]
            confirmed = any(verdicts.get(item["id"]) == "confirmed" if item["loop"] == "code-review"
                            else statuses.get(item["id"]) != "rejected" for item in blocking)
            cap = caps.get(event["phase"])
            cap_event = None
            if event["round"] == cap and confirmed:
                cap_event = "cap-reached"
            elif isinstance(cap, int) and event["round"] == cap + 1:
                cap_event = "cap-passed"
            found.append({"loop": event["loop"], "phase": event["phase"], "reviewers": event["reviewers"],
                          "time": parse_time(event["time"]), "end": max(ends[phase]), "event": cap_event,
                          "findings": [f"finding {item['id']} {item['loc']}: {redact(item['reason'])}" for item in blocking
                                       if cap_event]})  # only a cap event shows them
    return found


def records_of(exported):
    """The audit records of the exported branches."""
    return [record for entry in (exported or {}).get("branches", {}).values() for record in entry.get("records", ())]


def closed_pulls(pair, since, until, folder, env):
    """(the pull requests of `pair` that were closed with no merge after `since` and before `until`, None), or (None, why the source
    is not available) (spec 6, 6.5)."""
    search = f"is:unmerged closed:>={since.astimezone(datetime.timezone.utc):%Y-%m-%d}"
    command = ["gh", "pr", "list", "--repo", pair, "--state", "closed", "--limit", str(PULL_LIMIT), "--search", search,
               "--json", "number,title,headRefName,closedAt,mergedAt,url,isCrossRepository"]
    try:
        result = subprocess.run(command, cwd=folder, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                errors="replace", timeout=TIMEOUT_SECONDS)
        if result.returncode != 0:
            return None, f"gh exited with status {result.returncode}"
        listed = json.loads(result.stdout)
        if not isinstance(listed, list) or not all(
                isinstance(item, dict) and parse_time(item.get("closedAt"))
                and all(isinstance(item.get(key), form) for key, form in PULL_FIELDS.items()) for item in listed):
            return None, "gh gave another output than a list of pull requests"
    except (OSError, ValueError, RecursionError, subprocess.TimeoutExpired) as problem:
        return None, f"gh failed: {problem}"
    if len(listed) >= PULL_LIMIT:
        return None, f"gh gave {PULL_LIMIT} pull requests or more, so the list is not complete"
    return [item for item in listed if not item.get("mergedAt") and since < parse_time(item["closedAt"]) <= until], None
