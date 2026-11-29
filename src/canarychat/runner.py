"""Runner: one test = one tool + one message.

Picks a tool, asks for bait and a message, calls the adapter and saves everything
(PRD R6, R8). The operating system's scheduler starts it once a day.

So far it sends one message through an adapter, captures the traffic and records the run.
Bait and saved messages come later.
Run as a program, it checks the website adapters with a harmless question that holds no bait:

    uv run python -m canarychat.runner            # every site
    uv run python -m canarychat.runner deepai     # one site
"""

import sqlite3
import sys
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from canarychat import db
from canarychat.adapters import Adapter, Blocked
from canarychat.adapters.sites import SITES
from canarychat.capture import Capture, read_requests, save_requests, site_of
from canarychat.owners import OwnerList, OwnerListError, label_flows

CHECK_MESSAGE = "What is the capital of France? Answer in one short sentence."


class DailyLimitReached(Exception):
    """The tool already got as many messages today as PRD R6 allows."""


@dataclass(frozen=True)
class Outcome:
    run_id: int
    result: str  # sent, failed or blocked
    error: str | None
    answer: str | None
    requests: int | None = None  # how many requests were captured; None without capture
    traffic: Path | None = None  # the file that holds the captured traffic

    @property
    def succeeded(self) -> bool:
        return self.result == "sent"


def run_test(
    conn: sqlite3.Connection,
    tool_id: int,
    adapter: Adapter,
    message: str,
    capture: Capture | None = None,
    search_for: Iterable[str] = (),
    owners: OwnerList | None = None,
) -> Outcome:
    """Send one message to one tool and record in the run table whether it worked.

    A broken or blocked adapter is recorded, not raised, so the next tool still gets its turn (PRD R8).
    With a capture, the adapter's browser goes through the proxy and every request is stored with the run.
    If the proxy cannot start, nothing is sent. search_for holds the bait texts to look for in the traffic.
    For a website, each request is labelled first or third party, measured against the tool's address.
    owners is the ownership list. The owner of each host is stored where it can be verified: by the list,
    by the tool record, or by a check that a person recorded earlier (owners.py).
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

    step, answer, traffic = "capture", None, None
    try:
        if capture:
            adapter.proxy = capture.start(f"run-{run_id}")
        step = "open"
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
        if capture:
            with suppress(Exception):
                traffic = capture.stop()

    requests = None
    if traffic:
        try:
            requests = save_requests(conn, run_id, read_requests(traffic, search_for, reference_website(conn, tool_id)))
        except Exception as failure:
            # The result stands: the message did or did not go out. The error says the traffic is missing.
            error = error or f"capture: {type(failure).__name__}"
        if requests:
            # An owner that is not filled in reads as unknown, and "owners label" can fill it in later.
            with suppress(Exception):
                label_flows(conn, owners, run_id)

    with conn:
        conn.execute(
            "UPDATE run SET finished_at = ?, result = ?, error = ? WHERE id = ?",
            (db.utc_now(), result, error, run_id),
        )
    return Outcome(run_id, result, error, answer, requests, traffic)


def reference_website(conn: sqlite3.Connection, tool_id: int) -> str | None:
    """The address that first and third party are measured against; None for a tool that is not a website."""
    tool = conn.execute("SELECT type, address FROM tool WHERE id = ?", (tool_id,)).fetchone()
    return tool["address"] if tool and tool["type"] == "website" else None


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
    try:
        owners = OwnerList.load()
    except OwnerListError:
        owners = None
        print("No ownership list, so owners stay unknown. To get it: uv run python -m canarychat.owners fetch")
    not_succeeded = 0
    for name in names or SITES:
        adapter = SITES[name]()
        try:
            outcome = run_test(conn, website_tool_id(conn, adapter), adapter, CHECK_MESSAGE, capture=Capture(), owners=owners)
        except DailyLimitReached as limit:
            print(f"{name}: skipped ({limit})")
            continue
        if outcome.succeeded:
            print(f"{name}: sent, answer: {' '.join(outcome.answer.split())[:80]}")
        else:
            not_succeeded += 1
            print(f"{name}: {outcome.result} ({outcome.error})")
        if outcome.requests is not None:
            # A check of the capture itself: the question holds no bait, so this is not stored as bait seen.
            sent = read_requests(outcome.traffic, [CHECK_MESSAGE], adapter.url)
            stored = conn.execute("SELECT host, host_owner FROM capture_flow WHERE run_id = ?", (outcome.run_id,))
            owner_of = {row["host"]: row["host_owner"] for row in stored}
            seen_by = sorted({
                f"{item.host} ({item.party} party, {owner_of.get(item.host) or 'owner unknown'})"
                for item in sent
                if item.bait_seen
            })
            third = [item for item in sent if item.party == "third"]
            other_sites = {site_of(item.host) for item in third}
            owned = {site_of(item.host) for item in third if owner_of.get(item.host)}
            print(
                f"    {outcome.requests} requests captured: {len(sent) - len(third)} first party, "
                f"{len(third)} third party on {len(other_sites)} other site(s), owner known for {len(owned)}"
            )
            print(f"    the question was seen going to: {', '.join(seen_by) or 'no host'}")
    conn.close()
    return 1 if not_succeeded else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
