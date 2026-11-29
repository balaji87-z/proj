"""Runner: one test = one tool + one message.

Picks a tool, asks for bait and a message, calls the adapter and saves everything
(PRD R6, R8). The operating system's scheduler starts it once a day.

So far it sends one message through an adapter and records the run. Bait and saved messages come later.
Run as a program, it checks the website adapters with a harmless question that holds no bait:

    uv run python -m canarychat.runner            # every site
    uv run python -m canarychat.runner deepai     # one site
"""

import sqlite3
import sys
from contextlib import suppress
from dataclasses import dataclass

from canarychat import db
from canarychat.adapters import Adapter, Blocked
from canarychat.adapters.sites import SITES

CHECK_MESSAGE = "What is the capital of France? Answer in one short sentence."


class DailyLimitReached(Exception):
    """The tool already got as many messages today as PRD R6 allows."""


@dataclass(frozen=True)
class Outcome:
    run_id: int
    result: str  # sent, failed or blocked
    error: str | None
    answer: str | None

    @property
    def succeeded(self) -> bool:
        return self.result == "sent"


def run_test(conn: sqlite3.Connection, tool_id: int, adapter: Adapter, message: str) -> Outcome:
    """Send one message to one tool and record in the run table whether it worked.

    A broken or blocked adapter is recorded, not raised, so the next tool still gets its turn (PRD R8).
    """
    started_at = db.utc_now()
    today = started_at[:10]
    runs_today = conn.execute(
        "SELECT count(*) FROM run WHERE tool_id = ? AND started_at >= ?", (tool_id, today)
    ).fetchone()[0]
    if runs_today >= adapter.daily_limit:
        raise DailyLimitReached(f"{adapter.name}: {runs_today} runs today, the limit is {adapter.daily_limit}")

    with conn:
        run_id = conn.execute(
            "INSERT INTO run (tool_id, started_at, adapter, adapter_version) VALUES (?, ?, ?, ?)",
            (tool_id, started_at, adapter.name, adapter.version),
        ).lastrowid

    step, answer = "open", None
    try:
        adapter.open()
        step = "send"
        adapter.send(message)
        step = "read"
        answer = adapter.read()
        result, error = "sent", None
    except Blocked as blocked:
        result, error = "blocked", f"{step}: {blocked}"
    except Exception as failure:
        # Only the step and the kind of error are kept. The error's own text can quote the message,
        # and bait must never reach an error report (DATA-MODEL.md rule 4).
        result, error = "failed", f"{step}: {type(failure).__name__}"
    finally:
        with suppress(Exception):
            adapter.close()

    with conn:
        conn.execute(
            "UPDATE run SET finished_at = ?, result = ?, error = ? WHERE id = ?",
            (db.utc_now(), result, error, run_id),
        )
    return Outcome(run_id, result, error, answer)


def website_tool_id(conn: sqlite3.Connection, adapter) -> int:
    """The tool record for a website adapter, written on first use."""
    row = conn.execute("SELECT id FROM tool WHERE type = 'website' AND address = ?", (adapter.url,)).fetchone()
    if row:
        return row["id"]
    with conn:
        return conn.execute(
            "INSERT INTO tool (name, type, address, needs_login, tool_group, status, added_at) "
            "VALUES (?, 'website', ?, 'no', 'target', 'active', ?)",
            (adapter.name, adapter.url, db.utc_now()[:10]),
        ).lastrowid


def main(names: list[str]) -> int:
    unknown = [name for name in names if name not in SITES]
    if unknown:
        print(f"Unknown site: {', '.join(unknown)}. Known sites: {', '.join(SITES)}")
        return 2

    conn = db.connect()
    not_succeeded = 0
    for name in names or SITES:
        adapter = SITES[name]()
        try:
            outcome = run_test(conn, website_tool_id(conn, adapter), adapter, CHECK_MESSAGE)
        except DailyLimitReached as limit:
            print(f"{name}: skipped ({limit})")
            continue
        if outcome.succeeded:
            print(f"{name}: sent, answer: {' '.join(outcome.answer.split())[:80]}")
        else:
            not_succeeded += 1
            print(f"{name}: {outcome.result} ({outcome.error})")
    conn.close()
    return 1 if not_succeeded else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
