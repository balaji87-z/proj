"""Classifier: gives each event a class and each tool a result level (PRD W5, A1).

Applies EVIDENCE-RULES.md.

So far: the two classes that follow from the purpose of the bait, the control checks
(EVIDENCE-RULES.md section 4, checks 2 and 3), and the safety stop: the record of why no bait is sent
from a database any more. The other classes and the result levels come later.
"""

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from canarychat import db
from canarychat.db import ISOLATION_FAULT

# Self-test bait is made and then opened by us straight away. AWS key alerts can take 30 minutes
# to arrive (TECH-STACK.md), so the self-test is given a little longer than that.
SELF_TEST_WAIT = timedelta(minutes=45)


def class_from_purpose(purpose: str, made_at: str, occurred_at: str) -> str | None:
    """The class that follows from the purpose of the bait alone, or None.

    Any access to control bait is a control alarm. An access to self-test bait is a self-test only
    in the time we open it ourselves; a later one is not ours and is left for a person to judge.
    Bait sent to a tool gets its class later.
    """
    if purpose == "control":
        return "control_alarm"
    # No lower limit on the time: a receiver's clock can run a little behind ours.
    if purpose == "self_test" and datetime.fromisoformat(occurred_at) <= datetime.fromisoformat(made_at) + SELF_TEST_WAIT:
        return "self_test"
    return None


@dataclass(frozen=True)
class ControlStatus:
    control_bait_alarms: int  # accesses to control bait, which was sent to nobody (check 2)
    control_tool_alarms: int  # accesses to bait sent to a tool we run ourselves (check 3)
    # Results that rest on bait made before this time are no longer trusted (THREAT-MODEL.md section 4).
    first_control_bait_alarm_at: str | None

    @property
    def ok(self) -> bool:
        """False means our own store or the carrying platform has leaked: publishing stops, no leak claim is made."""
        return self.control_bait_alarms == 0 and self.control_tool_alarms == 0


def control_status(conn: sqlite3.Connection, until: str | None = None) -> ControlStatus:
    """Count the control alarms that happened up to a time (up to now by default).

    The count goes by the purpose of the bait and the group of the tool, not by the class written on the event.
    For a control tool, a fetch by the carrying platform is not an alarm; an event without a class counts.
    """
    until = until or "9999-12-31T23:59:59.999Z"
    control_bait = conn.execute(
        "SELECT count(*) AS alarms, min(canary_event.occurred_at) AS first FROM canary_event "
        "JOIN bait_value ON bait_value.id = canary_event.bait_value_id "
        "JOIN bait ON bait.id = bait_value.bait_id "
        "WHERE bait.purpose = 'control' AND canary_event.occurred_at <= ?",
        (until,),
    ).fetchone()
    control_tool = conn.execute(
        "SELECT count(*) AS alarms FROM canary_event "
        "JOIN bait_value ON bait_value.id = canary_event.bait_value_id "
        "JOIN message ON message.bait_id = bait_value.bait_id "
        "JOIN run ON run.id = message.run_id "
        "JOIN tool ON tool.id = run.tool_id "
        "WHERE tool.tool_group = 'control' AND canary_event.class IS NOT 'platform_fetch' "
        "AND canary_event.occurred_at <= ?",
        (until,),
    ).fetchone()
    return ControlStatus(control_bait["alarms"], control_tool["alarms"], control_bait["first"])


@dataclass(frozen=True)
class SafetyStop:
    """One cause of the safety stop, as the safety_stop table holds it, with what it points to.

    While one is on record, no bait is sent from the database, by any command, ever again.
    """

    id: int
    reason: str  # control_alarm or isolation_fault
    recorded_at: str
    bait_id: int | None  # the bait that was where it must not be; None: not stored at the time
    bait_purpose: str | None  # control, self_test or tool
    canary_event_id: int | None  # control_alarm: the access to the control bait
    occurred_at: str | None  # control_alarm: when the access happened
    run_id: int | None  # isolation_fault: the run whose traffic held the bait
    tool: str | None  # isolation_fault: the tool of that run
    capture_flow_id: int | None  # isolation_fault: the first request that held the bait
    host: str | None  # isolation_fault: where that request went
    requests: int | None  # isolation_fault: how many requests of the run held the bait
    sent_in_run: int | None  # isolation_fault: the run that bait was sent in, if it was sent
    sent_to: str | None  # isolation_fault: the tool that bait was sent to, if it was sent
    detail: str

    @property
    def since(self) -> str:
        """When the cause happened: the access to the control bait, or the recording of the run's traffic."""
        return self.occurred_at or self.recorded_at

    @property
    def cause(self) -> str:
        """What happened, in one sentence part. It names records by their numbers and holds no bait."""
        if self.reason == "control_alarm":
            return (
                f"a control alarm is recorded: the control bait (bait {self.bait_id}), which is sent to nobody, "
                f"was accessed at {self.occurred_at} (canary event {self.canary_event_id})"
            )
        tool = " ".join((self.tool or "").split())
        where = f"the traffic of run {self.run_id}" + (f" ({tool})" if tool else "")
        if self.bait_id is None:
            return f"bait of another test was in {where}; which bait and which request was not stored at the time"
        if self.bait_purpose == "control":
            whose = f"the control bait (bait {self.bait_id}), which is sent to nobody"
        elif self.bait_purpose == "self_test":
            whose = f"the self-test bait (bait {self.bait_id})"
        elif self.sent_in_run is not None:
            whose = f"bait {self.bait_id}, which was sent to {' '.join((self.sent_to or '').split())} in run {self.sent_in_run}"
        else:
            whose = f"bait {self.bait_id}, which was made for a tool and never sent"
        first = f"; the first was request {self.capture_flow_id} to {self.host}" if self.capture_flow_id else ""
        return f"bait of another test was in {where}: {whose}, in {self.requests} request(s){first}"


def safety_stops(conn: sqlite3.Connection, until: str | None = None) -> list[SafetyStop]:
    """Every cause of the safety stop that had happened by a time (by now by default), in the order they were recorded."""
    rows = conn.execute(
        "SELECT stop.id, stop.reason, stop.recorded_at, stop.bait_id, bait.purpose AS bait_purpose, "
        "stop.canary_event_id, event.occurred_at, stop.run_id, tool.name AS tool, stop.capture_flow_id, "
        "flow.host, stop.requests, message.run_id AS sent_in_run, sent_tool.name AS sent_to, stop.detail "
        "FROM safety_stop AS stop "
        "LEFT JOIN bait ON bait.id = stop.bait_id "
        "LEFT JOIN canary_event AS event ON event.id = stop.canary_event_id "
        "LEFT JOIN run ON run.id = stop.run_id LEFT JOIN tool ON tool.id = run.tool_id "
        "LEFT JOIN capture_flow AS flow ON flow.id = stop.capture_flow_id "
        "LEFT JOIN message ON message.bait_id = stop.bait_id "
        "LEFT JOIN run AS sent_run ON sent_run.id = message.run_id LEFT JOIN tool AS sent_tool ON sent_tool.id = sent_run.tool_id "
        "WHERE coalesce(event.occurred_at, stop.recorded_at) <= ? ORDER BY stop.id",
        (until or "9999-12-31T23:59:59.999Z",),
    )
    return [SafetyStop(**dict(row)) for row in rows]


@dataclass(frozen=True)
class OtherBait:
    """Bait that is not a run's own, found in one request of that run."""

    bait_id: int
    raw_ref: str  # the request, as capture_flow.raw_ref names it
    host: str
    encoding: str


def record_isolation_stops(conn: sqlite3.Connection, run_id: int, found: Iterable[OtherBait]) -> list[int]:
    """Record, as causes of the safety stop, each bait that was in the traffic of a run and is not its own.

    One record per bait: the run, the bait, the first stored request that held it, and how many did.
    Returns the IDs of the records, old and new; recording the same find again adds nothing.
    """
    by_bait: dict[int, list[OtherBait]] = {}
    for item in found:
        by_bait.setdefault(item.bait_id, []).append(item)
    stops = []
    with conn:
        for bait_id, items in sorted(by_bait.items()):
            refs = list(dict.fromkeys(item.raw_ref for item in items))
            first = conn.execute(
                f"SELECT min(id) FROM capture_flow WHERE run_id = ? AND raw_ref IN ({', '.join('?' * len(refs))})",
                (run_id, *refs),
            ).fetchone()[0]
            hosts = ", ".join(sorted({item.host for item in items}))
            forms = ", ".join(sorted({item.encoding for item in items}))
            conn.execute(
                "INSERT OR IGNORE INTO safety_stop (reason, recorded_at, bait_id, run_id, capture_flow_id, requests, detail) "
                "VALUES ('isolation_fault', ?, ?, ?, ?, ?, ?)",
                (
                    db.utc_now(), bait_id, run_id, first, len(refs),
                    f"bait {bait_id} was in {len(refs)} request(s) of run {run_id}, to: {hosts}; found as: {forms}",
                ),
            )
            stops.append(conn.execute(
                "SELECT id FROM safety_stop WHERE run_id = ? AND bait_id = ?", (run_id, bait_id)
            ).fetchone()["id"])
    return stops


def unrecorded_isolation_faults(conn: sqlite3.Connection) -> list[int]:
    """Runs that are marked as having had other bait in their traffic, with no safety stop that says so.

    There should be none: the runner records the stop together with the mark. If recording it failed,
    the mark alone still counts, so that a fault can never go by unnoticed.
    """
    rows = conn.execute(
        "SELECT id FROM run WHERE instr(error, ?) > 0 "
        "AND NOT EXISTS (SELECT 1 FROM safety_stop WHERE run_id = run.id) ORDER BY id",
        (ISOLATION_FAULT,),
    )
    return [row["id"] for row in rows]
