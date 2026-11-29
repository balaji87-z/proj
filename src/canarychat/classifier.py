"""Classifier: gives each event a class and each tool a result level (PRD W5, A1).

Applies EVIDENCE-RULES.md.

So far: the two classes that follow from the purpose of the bait, the control checks
(EVIDENCE-RULES.md section 4, checks 2 and 3), and the list of runs whose traffic held bait that was
not their own. The other classes and the result levels come later.
"""

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta

# Self-test bait is made and then opened by us straight away. AWS key alerts can take 30 minutes
# to arrive (TECH-STACK.md), so the self-test is given a little longer than that.
SELF_TEST_WAIT = timedelta(minutes=45)
# Saved in the error of a run whose traffic held bait that was not its own. The words are fixed: they hold no bait.
ISOLATION_FAULT = "isolation: bait of another test was in the traffic"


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


def isolation_faults(conn: sqlite3.Connection, until: str | None = None) -> list[int]:
    """The runs, up to a time, whose traffic held bait that was not their own.

    Each test has a new browser and a checked message, so this list should stay empty. A run on it gave
    one test's bait to another test's tool, and an access to that bait no longer points at one tool.
    """
    rows = conn.execute(
        "SELECT id FROM run WHERE instr(error, ?) > 0 AND started_at <= ? ORDER BY id",
        (ISOLATION_FAULT, until or "9999-12-31T23:59:59.999Z"),
    )
    return [row["id"] for row in rows]
