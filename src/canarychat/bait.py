"""Bait maker: creates unique bait for one message (PRD B1 to B4, W8).

Also keeps control bait that is sent to nobody, and self-test bait that we open ourselves.

So far it stores bait whose values were made elsewhere. Making the values comes later.
"""

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass

from canarychat import db


@dataclass(frozen=True)
class BaitValue:
    kind: str  # link, login, aws_key or dns
    value: str  # the secret itself
    receiver: str  # which receiver waits for it


def store_bait(
    conn: sqlite3.Connection, purpose: str, values: Iterable[BaitValue], created_at: str | None = None
) -> int:
    """Store one bait with its values and return the bait ID.

    purpose is tool (for one message to one tool), control (sent to nobody) or self_test (opened by us).
    """
    values = list(values)
    if not values:
        raise ValueError("a bait needs at least one value")
    with conn:
        bait_id = conn.execute(
            "INSERT INTO bait (purpose, created_at) VALUES (?, ?)", (purpose, created_at or db.utc_now())
        ).lastrowid
        conn.executemany(
            "INSERT INTO bait_value (bait_id, kind, value, receiver) VALUES (?, ?, ?, ?)",
            [(bait_id, item.kind, item.value, item.receiver) for item in values],
        )
    return bait_id
