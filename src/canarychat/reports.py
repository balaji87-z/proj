"""Outputs: the private evidence report, the public leak board and the block list (PRD O1 to O4).

Public outputs are built only from published findings and test counts.

So far: the private experiment report. It sorts what the database holds into verified evidence,
observations that are not evidence yet, and tests that are complete, incomplete, failed or blocked.
A test counts as complete only if its run is on record as having its whole traffic stored. A run that was
interrupted, and traffic that is partial or not stored yet, is named as such wherever it is counted.
It gives no result level, and it never prints a bait value, a message, an answer or a request path.
Where a host is shown, its owner is shown with it, or "owner unknown" when that could not be verified.
An owner counts only through the owner_check record that says how it was verified (owners.py).
Traffic to another site counts as evidence only for a tool whose own operator is verified in the same way.

    uv run python -m canarychat.reports     # writes data/reports/experiment-<date>.md and prints it
"""

import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from canarychat import db
from canarychat.capture import site_of
from canarychat.classifier import control_status, safety_stops
from canarychat.owners import current_checks
from canarychat.receivers import self_test_status


def report_dir() -> Path:
    """Where the reports are written: in the data folder of the project, wherever the program is started."""
    return db.data_dir() / "reports"


# The classes that count as a leak (EVIDENCE-RULES.md section 2).
LEAK_CLASSES = {"credential_use": "strong", "delayed_access": "weak"}
# A "Shares prompts" result needs the bait in traffic in this many separate runs (section 3).
RUNS_NEEDED = 2
# Traffic can be captured only where the test runs in our own browser (ARCHITECTURE.md section 4).
TRAFFIC_TYPES = ("website", "extension")


def build_report(conn: sqlite3.Connection, now: str | None = None) -> str:
    """The report as Markdown. With a time given, it shows only what had happened by then."""
    # Without a time, nothing is left out: an alarm stamped by a clock that runs ahead of ours must still show.
    until = now or "9999-12-31T23:59:59.999Z"
    now = now or db.utc_now()
    tests = _tests(conn, until)
    traffic = _traffic(conn, until)
    events = _events(conn, until)
    verified = [item for item in traffic + events if not item["problems"]]
    unverified = [item for item in traffic + events if item["problems"]]

    lines = [
        "# CanaryChat experiment report",
        "",
        f"Made {now} from the database. Private: findings in it have not been disclosed or published.",
        "This report gives no result level and makes no claim about any tool.",
        "",
        "## 1. Summary",
        "",
        _bottom_line(verified, tests),
        "",
        *_table(
            ["", "Count"],
            [
                ["Tools with at least one test", len({test["tool"] for test in tests})],
                ["Tests", len(tests)],
                *[[f"Tests: {state}", sum(test["state"] == state for test in tests)] for state in _STATES],
                ["Verified evidence", len(verified)],
                ["Observations that are not evidence yet", len(unverified)],
            ],
        ),
        "",
        "What the words mean:",
        "",
        "- Complete test: the bait was sent, an answer came back, the traffic was captured and the bait was found in it.",
        "- Incomplete test: the message went out, but one of those parts is missing. It supports no evidence.",
        "- Failed test: the adapter broke or no answer came. Blocked test: a login or bot check stopped it.",
        (
            "- Interrupted run: it was stopped by hand, its browser crashed, or the program ended before it did. "
            "The requests captured until then are stored as partial traffic: there may have been more. "
            "A test with partial traffic is never complete."
        ),
        "- Verified evidence: an observation that passed every check the database can make.",
        "  Checks 4, 5 and 8 in EVIDENCE-RULES.md section 4 need a person and are still required before any claim.",
        "",
        "## 2. Our own checks",
        "",
        *_own_checks(conn, now, until),
        "",
        "## 3. Verified evidence",
        "",
        *(_evidence_table(verified, with_reason=False) if verified else ["None."]),
        "",
        "## 4. Observations that are not evidence yet",
        "",
        *(_evidence_table(unverified, with_reason=True) if unverified else ["None."]),
        "",
        "## 5. Tests by tool",
        "",
        *_tests_by_tool(tests),
        "",
        "## 6. Tests that are not complete",
        "",
        *_open_tests(tests),
        "",
        "## 7. Where the test browser's requests went",
        "",
        *_contacts(conn, until),
        "",
        "## 8. Limits",
        "",
        "- No canary event is not proof that nothing leaked. A leak that never uses the bait is not seen.",
        "- Traffic shows only what leaves our test browser, not what a tool's own server passes on.",
        (
            "- The bait is found in traffic only as plain text, URL-encoded, JSON-escaped or in base64. A test whose "
            "bait was found in none of its own requests is incomplete: its page sent the message in a form the "
            "search cannot read or on a way around the proxy, so its traffic does not show where the message went."
        ),
        (
            "- First party and third party compare the site of a host with the site of the tested website. "
            "They do not say who owns a host, so traffic counts as verified only when the owner is known "
            "and is not the tool's own."
        ),
        (
            "- That comparison needs to know who runs the tool. Traffic counts for a tool only when a check that "
            "stands names the owner of the tool's own site. Until then no traffic of that tool is evidence, "
            "whoever owns the other host, because the other host may be the tool's own."
        ),
        (
            "- An owner counts only with a record of how it was verified: the ownership list (DuckDuckGo Tracker "
            "Radar) names the registered name of the host, the tool record names the operator of the tool's own "
            "site, or a person looked it up and recorded the source. The list can be wrong or out of date, "
            "so a person confirms the owner before any claim."
        ),
        "- Whether the saved raw traffic and raw alerts still exist on disk is not checked here.",
    ]
    return "\n".join(lines) + "\n"


_STATES = ("complete", "incomplete", "failed", "blocked")


def _tests(conn, until):
    rows = conn.execute(
        "SELECT run.id, run.started_at, run.result, run.error, tool.name AS tool, tool.type, "
        "run.interrupted, run.traffic, run.traffic_file, "
        "(SELECT count(*) FROM message WHERE run_id = run.id) AS messages, "
        "(SELECT count(*) FROM capture_flow WHERE run_id = run.id) AS flows, "
        "(SELECT count(*) FROM capture_flow WHERE run_id = run.id AND bait_seen IS NULL) AS unsearched, "
        "(SELECT count(*) FROM capture_flow WHERE run_id = run.id AND bait_seen = 1) AS found "
        "FROM run JOIN tool ON tool.id = run.tool_id WHERE run.started_at <= ? ORDER BY run.started_at, run.id",
        (until,),
    )
    tests = []
    for row in rows:
        test = dict(row)
        interrupted = _INTERRUPTED.get(row["interrupted"])
        if row["result"] is None:
            state, notes = "incomplete", [f"interrupted: {interrupted}" if interrupted else "the run never finished"]
            if row["error"]:
                notes.append(row["error"])
            if row["messages"]:
                notes.append("its bait counts as used")
        elif row["result"] != "sent":
            state, notes = row["result"], [row["error"] or "no error recorded"]
            if interrupted:
                notes.append(f"interrupted: {interrupted}")
            if row["messages"]:
                notes.append("its bait counts as used")
        else:
            notes = []
            if row["error"]:
                # The message went out, but something about the run is wrong, such as other bait in its traffic.
                notes.append(row["error"])
            if interrupted:
                notes.append(f"interrupted: {interrupted}")
            if not row["messages"]:
                notes.append("no bait was sent (a check of the adapter only)")
            if row["type"] in TRAFFIC_TYPES and not _unstored(row):
                if not row["flows"]:
                    if row["traffic"] != "partial":
                        notes.append("no traffic was captured")
                elif row["unsearched"]:
                    notes.append("the captured traffic was not searched for the bait")
                elif row["messages"] and not row["found"]:
                    # Not even the request that carried the message to the tool was recognised.
                    notes.append("the bait was not found in the captured traffic, so the traffic does not show where the message went")
                if row["flows"] and row["traffic"] is None:
                    # A run from before this was recorded, or requests that were written into the database by other means.
                    notes.append("it is not on record that the stored traffic is the whole traffic of the run")
            state = "incomplete" if notes else "complete"
        if row["traffic"] == "partial":
            # Said of every run with partial traffic, whatever else it is: nobody may read its requests as all of them.
            notes.append(f"its traffic is partial: {row['flows']} request(s) are stored and there may have been more")
            state = "incomplete" if state == "complete" else state
        elif _unstored(row):
            notes.append(f"the requests in its traffic file are not stored yet ({_RECOVER})")
            state = "incomplete" if state == "complete" else state
        tests.append(test | {"state": state, "notes": notes})
    return tests


# How a run was cut short (run.interrupted), in words.
_INTERRUPTED = {
    "by_hand": "the run was stopped by hand before it ended",
    "browser_crash": "the browser crashed during the run",
    "program_ended": "the program ended before the run did",
}
_RECOVER = "to store them: uv run python -m canarychat.runner --recover"


def _unstored(row) -> bool:
    """The traffic file of the run is on record, and its requests are not: the run was left unfinished."""
    return row["traffic_file"] is not None and row["traffic"] is None


_UNKNOWN = "owner unknown"
_HOW = {
    "list": "named by the ownership list",
    "tool_record": "named in the tool record",
    "manual": "checked by a person",
}


def _flows_by_owner(conn, until):
    """The stored requests per tool, host and party, each group with the verified owner of the host.

    The owner is the one its owner_check record stands for now, so a corrected check is followed and
    a check that was taken back gives no owner. A name without such a record is not an owner here:
    the group then has no check, and "unverified" says why.
    """
    checks = current_checks(conn, until)
    rows = conn.execute(
        "SELECT tool.id AS tool_id, tool.name AS tool, flow.host, flow.host_owner, flow.owner_check_id, flow.party, "
        "flow.bait_seen, count(*) AS requests, group_concat(DISTINCT flow.run_id) AS runs, "
        "min(flow.time) AS first, max(flow.time) AS last "
        "FROM capture_flow AS flow JOIN run ON run.id = flow.run_id JOIN tool ON tool.id = run.tool_id "
        "WHERE flow.time <= ? "
        "GROUP BY tool.id, flow.host, flow.host_owner, flow.owner_check_id, flow.party, flow.bait_seen "
        "ORDER BY tool.name, tool.id, flow.host",
        (until,),
    )
    groups = {}
    for row in rows:
        check = checks.get(row["owner_check_id"])
        if row["host_owner"] is None:
            check, unverified = None, "the owner of this host is not known"
        elif check is None:
            unverified = "a name is stored for the owner of this host without a record of how it was verified"
        elif check.owner is None:
            check, unverified = None, "the check that named the owner of this host was taken back"
        else:
            unverified = None
        key = (row["tool_id"], row["host"], row["party"], row["bait_seen"], check.owner if check else unverified)
        group = groups.setdefault(key, {
            "tool_id": row["tool_id"], "tool": row["tool"], "host": row["host"], "party": row["party"],
            "bait_seen": row["bait_seen"], "check": check, "unverified": unverified,
            "requests": 0, "runs": set(), "first": row["first"], "last": row["last"],
        })
        group["requests"] += row["requests"]
        group["runs"].update(row["runs"].split(","))
        group["first"], group["last"] = min(group["first"], row["first"]), max(group["last"], row["last"])
    return list(groups.values())


def _name_key(name: str) -> str:
    """A company name without case, spaces and punctuation, so that "Example Ads, Inc." equals "example ads inc"."""
    return "".join(letter for letter in name.casefold() if letter.isalnum())


_OPERATOR_UNVERIFIED = (
    "who runs this tool is not verified, so this host cannot be shown to belong to another company"
)


def _own_owners(conn, flows):
    """What is known about who runs each tool: the tool's own names, and the tools whose operator is verified.

    The names are those under which the tool itself appears as an owner, as _name_key gives them.
    An operator is verified when a check that stands names the owner of a host on the tool's own site.
    A name in the tool record alone is not: it makes a host of that name the tool's own, which can only
    take evidence away, but it lets no traffic count until the requests to the tool's own site are labelled from it.
    """
    own, verified = {}, set()
    for row in conn.execute("SELECT id, operator FROM tool WHERE operator IS NOT NULL"):
        if _name_key(row["operator"]):
            own.setdefault(row["id"], set()).add(_name_key(row["operator"]))
    for flow in flows:
        if flow["party"] == "first" and flow["check"]:
            own.setdefault(flow["tool_id"], set()).add(_name_key(flow["check"].owner))
            verified.add(flow["tool_id"])
    return own, verified


def _traffic(conn, until):
    """Bait seen in traffic to a host that is not the tool's own, per tool and host."""
    flows = _flows_by_owner(conn, until)
    own, verified = _own_owners(conn, flows)
    items = []
    for flow in flows:
        if flow["bait_seen"] != 1 or flow["party"] == "first":
            continue
        problems = []
        check, runs = flow["check"], len(flow["runs"])
        if flow["party"] is None:
            problems.append("this host has no first or third party label")
        if check is None:
            # A third party label says only that the host is on another site than the tool's.
            problems.append(flow["unverified"])
        elif _name_key(check.owner) in own.get(flow["tool_id"], ()):
            problems.append("this host has the same owner as the tool, so it does not show another company")
        if flow["tool_id"] not in verified:
            # Without the tool's own operator, a verified owner of this host may still be the tool itself.
            problems.append(_OPERATOR_UNVERIFIED)
        if runs < RUNS_NEEDED:
            problems.append(f"seen in {runs} run; {RUNS_NEEDED} separate runs are needed")
        owner = f"{check.owner}, {_HOW[check.method]}" if check else _UNKNOWN
        items.append({
            "kind": "Traffic",
            "tool": flow["tool"],
            "what": f"The bait was seen in traffic from our test browser to {flow['host']} ({owner}) in {runs} run(s)",
            "when": flow["first"] if flow["first"] == flow["last"] else f"{flow['first']} to {flow['last']}",
            "problems": problems,
        })
    return items


def _contacts(conn, until):
    """Per tool, where every captured request went: its own site, other owners, and sites nobody could name."""
    flows = _flows_by_owner(conn, until)
    if not flows:
        return ["No traffic has been captured."]
    own, verified = _own_owners(conn, flows)
    tools = {}
    for flow in flows:
        tool = tools.setdefault(flow["tool_id"], {
            "name": flow["tool"], "runs": set(), "first": 0, "third": 0, "unlabelled": 0, "owners": set(), "unknown": set(),
        })
        tool["runs"].update(flow["runs"])
        tool[{"first": "first", "third": "third"}.get(flow["party"], "unlabelled")] += flow["requests"]
        if flow["party"] == "first":
            continue
        if flow["check"] is None:
            tool["unknown"].add(site_of(flow["host"]) or flow["host"])
        elif _name_key(flow["check"].owner) in own.get(flow["tool_id"], ()):
            tool["owners"].add(f"{flow['check'].owner} (the tool's own owner)")
        else:
            tool["owners"].add(flow["check"].owner)
    table = _table(
        ["Tool", "Runs", "Requests to its own site", "Requests to other sites", "Owners of the other sites", "Other sites, owner unknown"],
        [
            [
                tool["name"],
                len(tool["runs"]),
                tool["first"],
                f"{tool['third']}" + (f" (and {tool['unlabelled']} with no first or third party label)" if tool["unlabelled"] else ""),
                ", ".join(sorted(tool["owners"], key=str.casefold)) or "none",
                f"{len(tool['unknown'])}: {', '.join(sorted(tool['unknown']))}" if tool["unknown"] else "0",
            ]
            for tool in tools.values()
        ],
    )
    cut_short = [
        f"run {row['id']} ({' '.join(row['tool'].split())})"
        for row in conn.execute(
            "SELECT run.id, tool.name AS tool FROM run JOIN tool ON tool.id = run.tool_id "
            "WHERE run.started_at <= ? AND (run.traffic = 'partial' OR (run.traffic_file IS NOT NULL AND run.traffic IS NULL)) "
            "ORDER BY run.id",
            (until,),
        )
    ]
    partial = [
        (
            f"Partial traffic: {', '.join(cut_short)}. These runs were interrupted or their capture was cut short, so "
            "requests may be missing from the counts above, and hosts from the lists. They do not show everything "
            "the page contacted."
        ),
        "",
    ] if cut_short else []
    by_hand = sorted(
        {check for flow in flows if (check := flow["check"]) and check.method == "manual"}, key=lambda check: check.site
    )
    unverified = [" ".join(tool["name"].split()) for tool_id, tool in tools.items() if tool_id not in verified]
    operators = [
        (
            f"Who runs these tools is not verified: {', '.join(unverified)}. An owner named for them above may be "
            "the tool's own, and no traffic counts as evidence for them. To change that, record the owner of the "
            "tool's own site with the source that verified it, or name the operator in the tool record and "
            "label the stored requests again."
        ),
        "",
    ] if unverified else []
    return [
        (
            "Every request of the test runs is counted here, whether or not bait was in it. This is not evidence: "
            "a request says nothing about what was in it, and the browser's own background requests are counted too."
        ),
        (
            "An owner is named only with a record of how it was verified: the ownership list names the site, "
            "the tool record names the operator of the tool's own site, or a person looked it up and recorded the "
            "source. Unknown means the owner could not be verified, not that there is none."
        ),
        "",
        *table,
        "",
        *partial,
        *operators,
        "Owners that a person looked up, for sites the ownership list does not know:",
        "",
        *(
            _table(
                ["Site", "Owner", "Where it was verified", "Recorded (UTC)"],
                [[check.site, check.owner, check.source, check.checked_at] for check in by_hand],
            )
            if by_hand
            else ["None."]
        ),
    ]


def _events(conn, until):
    """Accesses to bait that was made for a tool, each with the checks it does not pass."""
    control = control_status(conn, until=until)
    faults = [stop for stop in safety_stops(conn, until) if stop.reason == "isolation_fault"]
    rows = conn.execute(
        "SELECT event.id, event.occurred_at, event.kind, event.class, event.raw, bait.retired_at, "
        "message.sent_at, run.result, tool.name AS tool, tool.tool_group, "
        "(SELECT count(*) FROM bait AS control WHERE control.purpose = 'control' "
        " AND control.created_at <= event.occurred_at) AS control_baits "
        "FROM canary_event AS event "
        "JOIN bait_value ON bait_value.id = event.bait_value_id JOIN bait ON bait.id = bait_value.bait_id "
        "LEFT JOIN message ON message.bait_id = bait.id LEFT JOIN run ON run.id = message.run_id "
        "LEFT JOIN tool ON tool.id = run.tool_id "
        "WHERE bait.purpose = 'tool' AND event.occurred_at <= ? ORDER BY event.occurred_at, event.id",
        (until,),
    )
    items = []
    for row in rows:
        if row["sent_at"] is None:
            problems = ["the bait was never sent to a tool, so this access points at our own store"]
        elif row["tool_group"] == "control":
            problems = ["the bait went to our own control tool, so this says nothing about a tool under test"]
        elif row["class"] is None:
            problems = ["not classified yet"]
        elif row["class"] not in LEAK_CLASSES:
            problems = [f"class {row['class']} does not count as a leak"]
        else:
            problems = []
            if row["result"] != "sent":
                problems.append("the test that carried the bait did not succeed, so the tool may never have got it")
            if not row["control_baits"]:
                problems.append("no control bait existed at the time (check 2)")
            if not control.ok:
                problems.append("a control alarm has been recorded (checks 2 and 3)")
            if faults:
                problems.append("a run had bait of another test in its traffic, so an access may not point at one tool")
            if row["retired_at"] and row["occurred_at"] >= row["retired_at"]:
                problems.append("it came after a disclosure that held the bait (check 6)")
            if row["occurred_at"] < row["sent_at"]:
                problems.append("its time is before the message was sent (check 7)")
            if not row["raw"].strip():
                problems.append("the raw alert is empty (check 7)")
        what = f"Event {row['id']}: {row['kind']}, class {row['class'] or 'none'}"
        if row["class"] in LEAK_CLASSES:
            what += f" ({LEAK_CLASSES[row['class']]} evidence)"
        if row["sent_at"] and row["occurred_at"] >= row["sent_at"]:
            what += f", {_gap(row['sent_at'], row['occurred_at'])} after the message"
        items.append({
            "kind": "Canary",
            "tool": row["tool"] or "none",
            "what": what,
            "when": row["occurred_at"],
            "problems": problems,
        })
    return items


def _gap(start: str, end: str) -> str:
    minutes = (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds() / 60
    if minutes < 120:
        return f"{minutes:.0f} minute(s)"
    if minutes < 48 * 60:
        return f"{minutes / 60:.0f} hours"
    return f"{minutes / 1440:.0f} days"


def _bottom_line(verified, tests) -> str:
    if verified:
        return (
            f"{len(verified)} observation(s) passed every check the database can make (section 3). "
            "A person must still make the remaining checks before anything is claimed."
        )
    if not tests:
        return "No test has been run. There is no evidence of any kind."
    return "Nothing in this report is verified evidence about any tool."


def _own_checks(conn, now, until):
    control = control_status(conn, until=until)
    control_baits = conn.execute(
        "SELECT count(*) FROM bait WHERE purpose = 'control' AND created_at <= ?", (until,)
    ).fetchone()[0]
    if control.control_bait_alarms:
        control_line = (
            f"ALARM. Control bait was accessed {control.control_bait_alarms} time(s), first at "
            f"{control.first_control_bait_alarm_at}. Our own store may have leaked: publishing stops, and results "
            "that rest on bait made before that time are not trusted."
        )
    elif control_baits:
        control_line = f"Silent. {control_baits} control bait(s) made, none accessed."
    else:
        control_line = "Not in place. No control bait has been made, so a leak of our own store would go unnoticed."
    lines = [f"- Control bait: {control_line}"]
    if control.control_tool_alarms:
        lines.append(
            f"- Control tool: ALARM. Bait sent to a tool we run ourselves was accessed "
            f"{control.control_tool_alarms} time(s). The leak is not in the tools under test."
        )

    # The stop is the safety stop of the database. A report never uses that word: nobody may read it as a
    # statement about a tool (EVIDENCE-RULES.md section 7).
    stops = safety_stops(conn, until)
    if stops:
        lines.append(
            f"- Stop on all sending: ON since {min(stop.since for stop in stops)}. No bait is sent from this "
            f"database again, by any command. {len(stops)} cause(s) on record:"
        )
        lines += [f"  - Stop {stop.id}, recorded {stop.recorded_at}: {stop.cause}." for stop in stops]
    else:
        lines.append("- Stop on all sending: none on record.")

    days = [
        row[0]
        for row in conn.execute(
            "SELECT DISTINCT substr(created_at, 1, 10) FROM bait WHERE purpose = 'self_test' AND created_at <= ? "
            "ORDER BY 1",
            (until,),
        )
    ]
    passed = [day for day in days if self_test_status(conn, day=day, now=now).passed]
    today = self_test_status(conn, now=now)
    if not days:
        self_test_line = "Never run. It is not known that an alarm would reach the database, so silence means nothing."
    else:
        self_test_line = f"Passed on {len(passed)} of {len(days)} day(s) it was run"
        self_test_line += f", last on {passed[-1]}. " if passed else ". "
        self_test_line += f"Today: {'not run' if today.state == 'missing' else today.state}"
        if today.without_alarm:
            self_test_line += f" (no alarm yet for: {', '.join(today.without_alarm)})"
        self_test_line += "."
        if not passed:
            self_test_line += " It is not known that an alarm would reach the database, so silence means nothing."
    lines.append(f"- Receiver self-test: {self_test_line}")

    strays = conn.execute(
        "SELECT count(*) FROM canary_event JOIN bait_value ON bait_value.id = canary_event.bait_value_id "
        "JOIN bait ON bait.id = bait_value.bait_id "
        "WHERE bait.purpose = 'self_test' AND canary_event.class IS NOT 'self_test' AND canary_event.occurred_at <= ?",
        (until,),
    ).fetchone()[0]
    if strays:
        lines.append(f"- Self-test bait was accessed {strays} time(s) outside our own self-test. A person must look at this.")

    unstored = [
        str(row["id"])
        for row in conn.execute(
            "SELECT id FROM run WHERE traffic_file IS NOT NULL AND traffic IS NULL AND started_at <= ? ORDER BY id", (until,)
        )
    ]
    if unstored:
        lines.append(
            f"- Traffic not stored yet: run(s) {', '.join(unstored)} were left unfinished. Their traffic files have not "
            f"been read, so they have not been searched for bait of other tests either ({_RECOVER})."
        )

    sent = conn.execute("SELECT count(*) FROM message WHERE sent_at <= ?", (until,)).fetchone()[0]
    lines.append(f"- Bait sent to tools: {sent} message(s)." if sent else "- Bait sent to tools: none, so no canary event about a tool can exist yet.")
    return lines


def _evidence_table(items, with_reason: bool):
    headers = ["Kind", "Tool", "What was seen", "When (UTC)"] + (["Why it is not evidence yet"] if with_reason else [])
    rows = [
        [item["kind"], item["tool"], item["what"], item["when"]] + (["; ".join(item["problems"])] if with_reason else [])
        for item in items
    ]
    return _table(headers, rows)


def _tests_by_tool(tests):
    if not tests:
        return ["No test has been run."]
    tools = {}
    for test in tests:
        counts = tools.setdefault(test["tool"], dict.fromkeys(_STATES, 0) | {"last": ""})
        counts[test["state"]] += 1
        counts["last"] = f"{test['state']} at {test['started_at']}"
    return _table(
        ["Tool", "Tests", "Complete", "Incomplete", "Failed", "Blocked", "Latest test"],
        [
            [tool, sum(counts[state] for state in _STATES), *[counts[state] for state in _STATES], counts["last"]]
            for tool, counts in tools.items()
        ],
    )


def _open_tests(tests):
    rows = [
        [test["id"], test["tool"], test["started_at"], test["state"], "; ".join(test["notes"])]
        for test in tests
        if test["state"] != "complete"
    ]
    if not rows:
        return ["None." if tests else "No test has been run."]
    return _table(["Run", "Tool", "Started (UTC)", "State", "What is missing or what went wrong"], rows)


def _table(headers, rows):
    def line(cells):
        # A line break or a bar inside a cell would break the table.
        return "| " + " | ".join(" ".join(str(cell).split()).replace("|", "\\|") for cell in cells) + " |"

    return [line(headers), line(["---"] * len(headers)), *[line(row) for row in rows]]


def write_report(conn: sqlite3.Connection, folder: Path | None = None) -> Path:
    folder = report_dir() if folder is None else Path(folder)
    text = build_report(conn)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / f"experiment-{db.utc_now()[:10]}.md"
    # The report names tools before any disclosure, so only the owner may read it.
    # Written as UTF-8 whatever encoding the system is set to: a name in the report need not fit that encoding.
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
        file.write(text)
    return path


if __name__ == "__main__":
    db.print_what_cannot_be_encoded()
    try:
        connection = db.connect()
    except (db.DatabaseRefused, db.ProjectNotFound) as refused:
        sys.exit(f"No report was written: {refused}.")
    written = write_report(connection)
    connection.close()
    print(written.read_text(encoding="utf-8"))
    print(f"Written to {written}")
