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

Also the one-page result of the one-day test (ROADMAP.md, release 1, step 5). It says, for each website of
that test, which hosts the message with its link was seen going to and who owns them, and whether the three
parts of the check of release 1 hold. When the control link was last looked at is known to the owner only,
so the command takes that time from the owner and says whose statement it is.

    uv run python -m canarychat.reports result                   # writes data/reports/release-1-result-<date>.md and prints it
    uv run python -m canarychat.reports result 2026-12-03 14:30  # the same, with the UTC time of the look at the control link
"""

import os
import sqlite3
import sys
from datetime import datetime, timezone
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


def _write_private(folder: Path | None, name: str, text: str) -> Path:
    folder = report_dir() if folder is None else Path(folder)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / name
    # The report names tools before any disclosure, so only the owner may read it.
    # Written as UTF-8 whatever encoding the system is set to: a name in the report need not fit that encoding.
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
        file.write(text)
    return path


def write_report(conn: sqlite3.Connection, folder: Path | None = None) -> Path:
    return _write_private(folder, f"experiment-{db.utc_now()[:10]}.md", build_report(conn))


# The one-page result of the one-day test (ROADMAP.md, release 1, step 5).

# The check of release 1 asks for this many websites.
RESULT_SITES = 5
_LOOK_COMMAND = "uv run python -m canarychat.reports result DATE TIME"


class ResultRefused(Exception):
    """The time given for the look at the control link cannot be used. No result is written."""


def read_look(date_text: str, time_text: str) -> str:
    """The moment of the look at the control link, typed as a date and a time in UTC, in the stored form."""
    try:
        moment = datetime.strptime(f"{date_text} {time_text}", "%Y-%m-%d %H:%M")
    except ValueError:
        raise ResultRefused(
            "the time of the look at the control link must be a date and a time in UTC, such as 2026-12-03 14:30"
        ) from None
    return db.utc_text(moment.replace(tzinfo=timezone.utc))


def _site_results(conn, sites, until):
    """Per website of the test: its runs that carried bait, where the bait was seen going, and the accesses to it."""
    tests = {test["id"]: test for test in _tests(conn, until)}
    flows = _flows_by_owner(conn, until)
    own, _ = _own_owners(conn, flows)
    results = []
    for name, address in sites:
        tool = conn.execute("SELECT id FROM tool WHERE type = 'website' AND address = ?", (address,)).fetchone()
        runs = conn.execute(
            "SELECT run.id, message.sent_at, message.bait_id FROM run JOIN message ON message.run_id = run.id "
            "JOIN bait ON bait.id = message.bait_id "
            "WHERE run.tool_id = ? AND bait.purpose = 'tool' AND message.sent_at <= ? ORDER BY message.sent_at, run.id",
            (tool["id"] if tool else None, until),
        ).fetchall()
        seen, unknown = [], []
        for flow in flows:
            if not tool or flow["tool_id"] != tool["id"] or flow["bait_seen"] != 1:
                continue
            check = flow["check"]
            if flow["party"] == "first":
                seen.append((0, f"its own site ({flow['host']})"))
            elif check and _name_key(check.owner) in own.get(tool["id"], ()):
                seen.append((1, f"{check.owner}, the owner of the website itself ({flow['host']})"))
            elif check:
                seen.append((2, f"{check.owner} ({flow['host']})"))
            else:
                seen.append((3, f"{_UNKNOWN} ({flow['host']})"))
                unknown.append(flow["host"])
        events = [
            row["id"]
            for run in runs
            for row in conn.execute(
                "SELECT canary_event.id FROM canary_event JOIN bait_value ON bait_value.id = canary_event.bait_value_id "
                "WHERE bait_value.bait_id = ? AND canary_event.occurred_at <= ? ORDER BY canary_event.id",
                (run["bait_id"], until),
            )
        ]
        results.append({
            "name": name,
            "runs": [tests[run["id"]] | {"sent_at": run["sent_at"]} for run in runs],
            "seen": [text for _, text in sorted(set(seen))],
            "unknown": sorted(set(unknown)),
            "events": events,
        })
    return results


def _sites_part(results) -> tuple[bool, str]:
    """Part 1 of the check: for each website, a list of the companies its page sent the message to."""
    def names(items):
        return ", ".join(" ".join(item["name"].split()) for item in items)

    unsent = [site for site in results if not site["runs"]]
    open_ = [site for site in results if site["runs"] and not any(run["state"] == "complete" for run in site["runs"])]
    unknown = [site for site in results if site["unknown"]]
    missing = []
    if len(results) < RESULT_SITES:
        missing.append(f"the test has {len(results)} website(s), and {RESULT_SITES} are needed")
    if unsent:
        missing.append(f"no message with bait was sent to: {names(unsent)}")
    if open_:
        missing.append(f"the test is not complete for: {names(open_)}")
    if unknown:
        missing.append(
            f"the owner of a host that got the message is not verified for: {names(unknown)} "
            "(look it up and record it with its source: uv run python -m canarychat.owners record)"
        )
    if missing:
        return False, "; ".join(missing)
    return True, f"each of the {len(results)} websites has a complete test, and every host that got its message has a verified owner"


def _self_test_part(conn, results, until) -> tuple[bool, str]:
    """Part 2 of the check: the self-test alarm arrived, on each day on which bait was sent and before it was sent.

    The day is the one on which the self-test link was opened, as for the rule that allows the sending
    (canarytokens.self_test_blocker): a link stored just before midnight and opened just after it is the
    self-test of the new day.
    """
    alarms = [
        row[0]
        for row in conn.execute(
            "SELECT canary_event.occurred_at FROM canary_event "
            "JOIN bait_value ON bait_value.id = canary_event.bait_value_id JOIN bait ON bait.id = bait_value.bait_id "
            "WHERE bait.purpose = 'self_test' AND canary_event.class = 'self_test' AND canary_event.occurred_at <= ? "
            "ORDER BY canary_event.occurred_at",
            (until,),
        )
    ]
    first_sent = {}
    for sent_at in sorted(run["sent_at"] for site in results for run in site["runs"]):
        first_sent.setdefault(sent_at[:10], sent_at)
    if first_sent:
        without = [
            day for day, sent_at in first_sent.items()
            if not any(alarm[:10] == day and alarm <= sent_at for alarm in alarms)
        ]
        if without:
            return False, (
                f"bait was sent on {', '.join(without)}, and no self-test alarm of that day from before the sending is on record"
            )
        return True, f"the alarm of the self-test link is on record for {', '.join(first_sent)}, the day the bait was sent"
    if alarms:
        return True, f"the alarm of the self-test link is on record for {alarms[-1][:10]}; no bait has been sent yet"
    return False, "no self-test alarm is on record, so it is not known that an alarm would reach the database"


def _control_part(conn, looked_at, until) -> tuple[bool, str, str | None]:
    """Part 3 of the check: the control link stayed silent. Also the line for an alarm that came after the look.

    It holds only while no cause of the safety stop is on record from before the look (ROADMAP.md, the check of
    release 1): bait of another test in the traffic of a run shows, like a control alarm, that the links were not
    kept where they belong.
    """
    control = control_status(conn, until=until)
    links = conn.execute("SELECT count(*) FROM bait WHERE purpose = 'control' AND created_at <= ?", (until,)).fetchone()[0]
    first = control.first_control_bait_alarm_at
    if not links:
        return False, "no control link is stored, so a leak of our own store would go unnoticed", None
    if first and (looked_at is None or first <= looked_at):
        return False, (
            f"ALARM: the control link, which is sent to nobody, was accessed at {first} (UTC). Our own store may "
            "have got out, and no access to bait counts as evidence"
        ), None
    faults = [
        stop for stop in safety_stops(conn, until)
        if stop.reason == "isolation_fault" and (looked_at is None or stop.since <= looked_at)
    ]
    if faults:
        return False, (
            "no control alarm is on record, but bait of another test was in the traffic of a run (safety stop "
            f"{', '.join(str(stop.id) for stop in faults)}, below). The links were not kept apart, so an access to "
            "one of them could not be put down to one website"
        ), None
    if looked_at is None:
        return False, (
            "no control alarm is on record, but the database knows only the alerts that were recorded by hand. When the "
            "mailbox and the management page of the link were looked at is not stated (CANARYTOKENS-SETUP.md step 8). "
            f"Give that time in UTC: {_LOOK_COMMAND}"
        ), None
    later = (
        f"After that look, at {first} (UTC), the control link was accessed: a control alarm is on record. No access to "
        "bait counts as evidence from then on (EVIDENCE-RULES.md section 4, check 2). What section 2 says about where "
        "the messages went rests on our own traffic and stands."
    ) if first else None
    return True, (
        f"silent up to {looked_at} (UTC). This is the owner's statement of that look: no alert for the control link in "
        "the mailbox or its spam folder, and no access in the history of its management page. No control alarm and "
        "no other cause of a stop on all sending is on record from before that time. Nothing is said about the time after"
    ), later


def build_result(
    conn: sqlite3.Connection, sites, looked_at: str | None = None, now: str | None = None
) -> tuple[str, bool]:
    """The one-page result of the one-day test as Markdown, and whether the check of release 1 is passed.

    sites are the websites of the test, each as its name and the address of its tool record. looked_at is the
    moment, in UTC, at which the owner looked at the control link (CANARYTOKENS-SETUP.md step 8); the database
    cannot know it. It is refused (ResultRefused) when it has not come yet or is before the last message with bait.
    Like the report, the result prints no bait value, message, answer or request path.
    """
    until = now or "9999-12-31T23:59:59.999Z"
    now = now or db.utc_now()
    if looked_at is not None:
        last_sent = conn.execute(
            "SELECT max(message.sent_at) FROM message JOIN bait ON bait.id = message.bait_id "
            "WHERE bait.purpose = 'tool' AND message.sent_at <= ?",
            (until,),
        ).fetchone()[0]
        if looked_at > now:
            raise ResultRefused(f"the look at the control link is given as {looked_at}, which has not come yet")
        if last_sent is None:
            raise ResultRefused("no bait has been sent, so there is no test yet that a look at the control link could close")
        # The look is typed to the minute, so one in the minute of the last message is not before it.
        if looked_at[:16] < last_sent[:16]:
            raise ResultRefused(
                f"the look at the control link is given as {looked_at}, before the last message with bait was sent "
                f"({last_sent}). Look again once every website has had its message"
            )

    results = _site_results(conn, sites, until)
    sites_ok, sites_text = _sites_part(results)
    self_test_ok, self_test_text = _self_test_part(conn, results, until)
    control_ok, control_text, later = _control_part(conn, looked_at, until)
    passed = sites_ok and self_test_ok and control_ok

    def cells(part, ok, text):
        return [part, "Passed" if ok else "Not passed", text[:1].upper() + text[1:]]

    rows = []
    for site in results:
        if site["runs"]:
            test = "; ".join(
                f"run {run['id']}: {run['state']}" + (f" ({'; '.join(run['notes'])})" if run["notes"] else "")
                for run in site["runs"]
            )
        else:
            test = "no message with bait was sent"
        accesses = f"{len(site['events'])}, with no class yet (event {', '.join(map(str, site['events']))})" if site["events"] else "none on record"
        rows.append([
            site["name"], test, ", ".join(run["sent_at"] for run in site["runs"]) or "-",
            "; ".join(site["seen"]) or ("in no request" if site["runs"] else "-"), accesses,
        ])
    stray = conn.execute(
        "SELECT count(*) FROM canary_event JOIN bait_value ON bait_value.id = canary_event.bait_value_id "
        "JOIN bait ON bait.id = bait_value.bait_id WHERE bait.purpose = 'tool' AND canary_event.occurred_at <= ? "
        "AND NOT EXISTS (SELECT 1 FROM message WHERE message.bait_id = bait.id)",
        (until,),
    ).fetchone()[0]
    stops = safety_stops(conn, until)

    lines = [
        "# CanaryChat: result of the one-day test (release 1)",
        "",
        f"Made {now} (UTC) from the database. Private: nothing in it has been disclosed or published.",
        "This result gives no result level and makes no claim about any website.",
        "",
        "## 1. The check of release 1",
        "",
        f"{'Passed' if passed else 'Not passed'}: {sum((sites_ok, self_test_ok, control_ok))} of 3 parts hold.",
        "",
        *_table(
            ["Part of the check", "State", "What it rests on"],
            [
                cells(f"For each of the {RESULT_SITES} websites, a list of the companies its page sent the message to", sites_ok, sites_text),
                cells("The self-test alarm arrived", self_test_ok, self_test_text),
                cells("The control link stayed silent", control_ok, control_text),
            ],
        ),
        "",
        *([later, ""] if later else []),
        *(
            [
                f"All sending of bait from this database has stopped, since {min(stop.since for stop in stops)}:",
                *[f"- Stop {stop.id}, recorded {stop.recorded_at}: {stop.cause}." for stop in stops],
                "",
            ]
            if stops
            else []
        ),
        *(
            [
                f"{stray} access(es) are on record to a website link that went into no message. They point at our own "
                "store or at the way the link was made, not at a website.",
                "",
            ]
            if stray
            else []
        ),
        "## 2. Where each website's page sent the message",
        "",
        *_table(["Website", "Test with bait", "Sent (UTC)", "The message was seen going to", "Accesses to its link"], rows),
        "",
        (
            "\"Seen going to\" names the hosts of the requests in which the link of that website was found, in the traffic "
            "of our own test browser. A company is named only with a record of how its ownership was verified; "
            f"\"{_UNKNOWN}\" means it could not be verified, not that there is none."
        ),
        "",
        "## 3. Limits",
        "",
        (
            f"- This is one run per website. The lowest result level needs the message in traffic to another company in "
            f"{RUNS_NEEDED} separate runs, and a verified operator of the website (EVIDENCE-RULES.md section 3). "
            "So nothing here supports a claim, and a company that is named above is an observation only."
        ),
        (
            "- Traffic shows only what leaves our test browser, not what a website's own server passes on. Requests "
            "on a way around the capture proxy (WebRTC) are not captured, and the link is found only as plain text, "
            "URL-encoded, JSON-escaped or in base64."
        ),
        (
            "- No access to a link is not proof that a message stayed where it was sent. An access that is on record "
            "has no class yet and is not counted for or against a website."
        ),
        (
            "- The self-test and the control link are known to the database only through alert emails that were saved "
            "and recorded by hand. The time of the look at the control link is the owner's statement."
        ),
        "- The details of every test are in the experiment report: uv run python -m canarychat.reports",
    ]
    return "\n".join(lines) + "\n", passed


def write_result(
    conn: sqlite3.Connection, sites, looked_at: str | None = None, folder: Path | None = None
) -> tuple[Path, bool]:
    text, passed = build_result(conn, sites, looked_at)
    return _write_private(folder, f"release-1-result-{db.utc_now()[:10]}.md", text), passed


_USAGE = (
    "Usage: python -m canarychat.reports                    (the private experiment report)\n"
    "       python -m canarychat.reports result             (the one-page result of the one-day test)\n"
    "       python -m canarychat.reports result DATE TIME   (the same, with the UTC time at which you looked at the "
    "control link, such as 2026-12-03 14:30)"
)


def main(arguments: list[str]) -> int:
    result = arguments[:1] == ["result"]
    if arguments and not (result and len(arguments) in (1, 3)):
        print(_USAGE)
        return 2
    try:
        looked_at = read_look(*arguments[1:]) if len(arguments) == 3 else None
    except ResultRefused as refused:
        print(f"No result was written: {refused}.")
        return 2
    try:
        connection = db.connect()
    except (db.DatabaseRefused, db.ProjectNotFound) as refused:
        print(f"No {'result' if result else 'report'} was written: {refused}.", file=sys.stderr)
        return 1
    try:
        if not result:
            written, passed = write_report(connection), True
        else:
            # The websites of the test are the ones the runner sends to.
            from canarychat import runner

            sites = [(site.name, site.url) for site in runner.SITES.values()]
            written, passed = write_result(connection, sites, looked_at)
    except ResultRefused as refused:
        print(f"No result was written: {refused}.")
        return 1
    finally:
        connection.close()
    print(written.read_text(encoding="utf-8"))
    print(f"Written to {written}")
    if not passed:
        print("The check of release 1 is not passed. Section 1 of the result says what is missing.")
    return 0 if passed else 1


if __name__ == "__main__":
    db.print_what_cannot_be_encoded()
    sys.exit(main(sys.argv[1:]))
