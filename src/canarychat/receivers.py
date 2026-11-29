"""Canary receivers: collects the access logs of the fake places the bait points to (PRD W2, W3).

The receivers themselves run on the public internet (Canarytokens, a Cloudflare Worker).

So far this records an alert that is already in hand, and checks the daily self-test (PRD W8).
Fetching alerts from the real receivers comes later.
"""

import sqlite3
from dataclasses import dataclass
from datetime import datetime

from canarychat import db
from canarychat.classifier import SELF_TEST_WAIT, class_from_purpose

# What kind of access each kind of bait value can have.
EVENT_KIND = {"link": "link_open", "dns": "dns_lookup", "login": "login_try", "aws_key": "aws_call"}


class UnknownBait(Exception):
    """An alert names a value that is not in the bait store."""


@dataclass(frozen=True)
class Alert:
    """One access to a bait value, as a receiver reported it."""

    value: str  # the bait value that was accessed
    kind: str  # link_open, dns_lookup, login_try or aws_call
    occurred_at: str  # UTC, in the stored form (db.utc_text)
    raw: str  # the alert exactly as the receiver sent it
    source_ip: str | None = None
    network: str | None = None
    country: str | None = None
    client: str | None = None
    detail: str | None = None


def record_event(conn: sqlite3.Connection, alert: Alert, learned_at: str | None = None) -> int:
    """Store one access to a bait value as a canary event and return the event ID.

    An access to control bait is classed control_alarm, and our own access to self-test bait self_test.
    Every other access is left without a class for the classifier.
    The same alert recorded twice gives one event.
    """
    if not db.UTC_TEXT.fullmatch(alert.occurred_at):
        raise ValueError("occurred_at must be a UTC time in the stored form, as db.utc_text() gives it")
    found = conn.execute(
        "SELECT bait_value.id, bait_value.kind, bait.purpose, bait.created_at FROM bait_value "
        "JOIN bait ON bait.id = bait_value.bait_id WHERE bait_value.value = ?",
        (alert.value,),
    ).fetchone()
    # Neither error quotes the value: bait must never reach an error report (DATA-MODEL.md rule 4).
    if found is None:
        raise UnknownBait("the alert names a value that is not in the bait store")
    if alert.kind != EVENT_KIND[found["kind"]]:
        raise ValueError(f"a {found['kind']} value cannot have a {alert.kind} event")

    same = conn.execute(
        "SELECT id FROM canary_event WHERE bait_value_id = ? AND occurred_at = ? AND kind = ? AND raw = ?",
        (found["id"], alert.occurred_at, alert.kind, alert.raw),
    ).fetchone()
    if same:
        return same["id"]

    with conn:
        return conn.execute(
            "INSERT INTO canary_event (bait_value_id, occurred_at, learned_at, kind, source_ip, network, country, "
            "client, detail, class, raw) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                found["id"], alert.occurred_at, learned_at or db.utc_now(), alert.kind, alert.source_ip,
                alert.network, alert.country, alert.client, alert.detail,
                class_from_purpose(found["purpose"], found["created_at"], alert.occurred_at), alert.raw,
            ),
        ).lastrowid


@dataclass(frozen=True)
class SelfTest:
    """The state of one day's self-test.

    passed: every value of that day's self-test bait has a self-test alarm, so the receivers work.
    waiting: some alarms have not arrived, and there is still time.
    failed: the time is up. A receiver may be broken, and real alarms may be getting lost too.
    missing: no self-test bait was made that day.
    """

    state: str
    bait_id: int | None = None
    without_alarm: tuple[str, ...] = ()  # the kinds of value that have no alarm yet

    @property
    def passed(self) -> bool:
        return self.state == "passed"


def self_test_status(conn: sqlite3.Connection, day: str | None = None, now: str | None = None) -> SelfTest:
    """Check the self-test of one UTC day (today by default).

    Self-test bait is made fresh each day and opened by us straight away, so the wait counts from when it was made.
    Only alarms from that time count; a later access to the same bait is not ours.
    """
    now = now or db.utc_now()
    bait = conn.execute(
        "SELECT id, created_at FROM bait WHERE purpose = 'self_test' AND substr(created_at, 1, 10) = ? "
        "ORDER BY created_at DESC, id DESC LIMIT 1",
        (day or now[:10],),
    ).fetchone()
    if bait is None:
        return SelfTest("missing")

    without_alarm = tuple(
        row["kind"]
        for row in conn.execute(
            "SELECT kind FROM bait_value WHERE bait_id = ? "
            "AND NOT EXISTS (SELECT 1 FROM canary_event WHERE bait_value_id = bait_value.id "
            "AND class = 'self_test') ORDER BY id",
            (bait["id"],),
        )
    )
    if not without_alarm:
        return SelfTest("passed", bait["id"])
    time_is_up = datetime.fromisoformat(now) > datetime.fromisoformat(bait["created_at"]) + SELF_TEST_WAIT
    return SelfTest("failed" if time_is_up else "waiting", bait["id"], without_alarm)
