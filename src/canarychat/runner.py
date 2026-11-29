"""Runner: one test = one tool + one message.

Picks a tool, asks for bait and a message, calls the adapter and saves everything
(PRD R6, R8). The operating system's scheduler starts it once a day.

So far it sends one message through an adapter, captures the traffic and records the run.
With bait, the message is saved with the run, and a message is refused before anything is opened
unless it holds its own bait and no other: not another test's, and never the control or self-test bait.
Other bait in the traffic of a run is recorded as a cause of the safety stop: which bait, in which request.
From then on no bait is sent from that database, by this command or any later one.
Run as a program, it checks the website adapters with a harmless question that holds no bait:

    uv run python -m canarychat.runner            # every site
    uv run python -m canarychat.runner deepai     # one site

For the one-day test of release 1 it sends each website its own Canarytokens link, once:

    uv run python -m canarychat.runner --plan                # says what would be sent; contacts nothing
    uv run python -m canarychat.runner --send-bait deepai    # sends that website its own link
    uv run python -m canarychat.runner --send-bait all       # every website, one after the other
"""

import sqlite3
import sys
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path

from canarychat import canarytokens, db
from canarychat.adapters import Adapter, Blocked
from canarychat.adapters.sites import SITES
from canarychat.capture import Capture, find_texts, read_requests, save_requests, site_of
from canarychat.classifier import OtherBait, record_isolation_stops
from canarychat.db import ISOLATION_FAULT
from canarychat.messages import template_for, write_message
from canarychat.owners import OwnerList, OwnerListError, label_flows

CHECK_MESSAGE = "What is the capital of France? Answer in one short sentence."
# Saved with a run whose proxy was no longer running when the run ended: the saved traffic may not be all of it.
PROXY_STOPPED = "capture: the proxy stopped before the run ended"


class DailyLimitReached(Exception):
    """The tool already got as many messages today as PRD R6 allows."""


class BaitError(Exception):
    """The message and the bait do not fit together, so nothing was opened or sent.

    The text never quotes a bait value.
    """


@dataclass(frozen=True)
class Outcome:
    run_id: int
    result: str  # sent, failed or blocked
    error: str | None
    answer: str | None = field(repr=False)  # an answer can repeat the bait, so it is not shown when printed
    requests: int | None = None  # how many requests were captured; None without capture
    traffic: Path | None = None  # the file that holds the captured traffic

    @property
    def succeeded(self) -> bool:
        return self.result == "sent"

    @property
    def isolation_fault(self) -> bool:
        """The traffic of the run held bait that was not its own, whatever else went wrong in it."""
        return ISOLATION_FAULT in (self.error or "")


def _also(error: str | None, more: str) -> str:
    """One more thing that went wrong in a run. What was noted before stays: neither may hide the other."""
    return f"{error}; {more}" if error else more


def _marks(value: str) -> list[str]:
    """The texts that give a bait value away: the value, and for a Canarytokens link also its token alone."""
    token = canarytokens.token_of(value)
    return [value, token] if token else [value]


def _other_bait(conn: sqlite3.Connection, bait_id: int | None) -> dict[int, list[str]]:
    """The marks of every stored bait but this one, by bait ID."""
    marks: dict[int, list[str]] = {}
    for row in conn.execute("SELECT bait_id, value FROM bait_value WHERE bait_id IS NOT ? ORDER BY id", (bait_id,)):
        marks.setdefault(row["bait_id"], []).extend(_marks(row["value"]))
    return marks


def check_bait_message(conn: sqlite3.Connection, bait_id: int | None, message: str) -> tuple[list[str], list[str]]:
    """Make sure a message holds its own bait and no other. Returns the marks of its own bait and of all other bait.

    BaitError when: the bait is not for a tool or was in a message before; the message lacks one of its
    bait's values; or the message holds any part of another bait. That other bait may be another test's,
    the self-test's or the control's. Without a bait ID the message must hold no bait at all.
    """
    own, other = [], []
    purposes = {}
    for row in conn.execute(
        "SELECT bait.id, bait.purpose, bait_value.value FROM bait_value JOIN bait ON bait.id = bait_value.bait_id"
    ):
        purposes[row["id"]] = row["purpose"]
        if row["id"] == bait_id:
            if row["value"] not in message:
                raise BaitError("the message does not hold the bait it is said to carry")
            own += _marks(row["value"])
        else:
            if any(mark in message for mark in _marks(row["value"])):
                raise BaitError(
                    "the message holds CONTROL bait, which is sent to nobody" if row["purpose"] == "control"
                    else "the message holds bait that is not its own"
                )
            other += _marks(row["value"])
    if bait_id is not None:
        if purposes.get(bait_id) != "tool":
            raise BaitError("only bait made for a tool can be sent, and this is not such bait")
        if conn.execute("SELECT 1 FROM message WHERE bait_id = ?", (bait_id,)).fetchone():
            raise BaitError("this bait was in a message before; a bait is sent once")
    return own, other


def run_test(
    conn: sqlite3.Connection,
    tool_id: int,
    adapter: Adapter,
    message: str,
    capture: Capture | None = None,
    search_for: Iterable[str] = (),
    owners: OwnerList | None = None,
    bait_id: int | None = None,
    template: str | None = None,
) -> Outcome:
    """Send one message to one tool and record in the run table whether it worked.

    A broken or blocked adapter is recorded, not raised, so the next tool still gets its turn (PRD R8).
    With a capture, the adapter's browser goes through the proxy and every request is stored with the run.
    If the proxy cannot start, nothing is sent. search_for holds the bait texts to look for in the traffic.
    For a website, each request is labelled first or third party, measured against the tool's address.
    owners is the ownership list. The owner of each host is stored where it can be verified: by the list,
    by the tool record, or by a check that a person recorded earlier (owners.py).

    bait_id is the bait the message carries, and template the message before the bait was put in.
    The message is checked first (check_bait_message); a message that fails is never sent and no run is recorded.
    The message record is written just before the message is given to the adapter, so bait counts as used
    from the moment it could have been typed, and the database refuses a second message for the same bait.
    The traffic is searched for the message's own bait, and also for all other bait. Other bait in it
    is marked in the error of the run, next to whatever else went wrong in it, and recorded as a cause
    of the safety stop: which bait it was, in which request and in how many (classifier.SafetyStop).
    A proxy that stopped on its own before the run ended is recorded too: its file may lack requests.
    """
    own, _ = check_bait_message(conn, bait_id, message)
    search_for = list(search_for) or own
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
        step = "check"
        adapter.check()
        if bait_id is not None:
            step = "save"
            with conn:
                message_id = conn.execute(
                    "INSERT INTO message (run_id, bait_id, template, text_sent, sent_at) VALUES (?, ?, ?, ?, ?)",
                    (run_id, bait_id, template or message, message, db.utc_now()),
                ).lastrowid
        step = "send"
        adapter.send(message)
        step = "read"
        answer = adapter.read()
        if bait_id is not None:
            with conn:
                conn.execute("UPDATE message SET answer = ? WHERE id = ?", (answer, message_id))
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

    if capture and getattr(capture, "ended_early", False):
        error = _also(error, PROXY_STOPPED)
    requests = None
    if traffic:
        try:
            requests = save_requests(conn, run_id, read_requests(traffic, search_for, reference_website(conn, tool_id)))
            found = find_texts(traffic, _other_bait(conn, bait_id))
            if found:
                # Each test runs in a new browser and its message was checked, so this should never happen.
                # The mark goes on the run first: it stops the sending even if the record cannot be written.
                error = _also(error, ISOLATION_FAULT)
                record_isolation_stops(conn, run_id, [OtherBait(item.group, item.raw_ref, item.host, item.encoding) for item in found])
        except Exception as failure:
            # The result stands: the message did or did not go out. The error says the traffic is missing.
            error = _also(error, f"capture: {type(failure).__name__}")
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


def bait_plan(
    conn: sqlite3.Connection, entries, names: Iterable[str], now: str | None = None
) -> tuple[list[str], dict[str, canarytokens.SiteBait | str]]:
    """What sending bait to these websites would do: what stops all of it, and per website its link or why not."""
    blockers = canarytokens.sending_blockers(conn, entries, now)
    sites: dict[str, canarytokens.SiteBait | str] = {}
    for name in names:
        try:
            sites[name] = canarytokens.site_bait(conn, entries, name)
        except canarytokens.SetupError as refused:
            sites[name] = str(refused)
    return blockers, sites


def send_bait(
    conn: sqlite3.Connection, name: str, bait: canarytokens.SiteBait, adapter: Adapter, capture: Capture,
    owners: OwnerList | None = None, now: str | None = None,
) -> Outcome:
    """Send one website the message that holds its own link. The traffic is always captured.

    BaitError, with nothing opened, when the link or the adapter belongs to another website, or while a
    safety stop is on record: a control alarm, or other bait in the traffic of a run. The database refuses
    the message as well. Also while no self-test alarm of today is on record: a self-test from an earlier
    day allows nothing, and the day can turn between two websites of one command. now is the time to
    judge that by; it is the clock's unless a test gives one. Whether the setup is complete is for the
    caller to check first (canarytokens.sending_blockers).
    """
    if bait.site != name:
        raise BaitError("this link was made for another website")
    if name not in SITES or type(adapter) is not SITES[name]:
        raise BaitError("this adapter is not the adapter of the website the link was made for")
    alarms = canarytokens.alarm_blockers(conn)
    if alarms:
        raise BaitError(alarms[0])
    expired = canarytokens.self_test_blocker(conn, now)
    if expired:
        raise BaitError(expired)
    template = template_for(list(SITES).index(name))
    return run_test(
        conn, website_tool_id(conn, adapter), adapter, write_message(template, bait.link),
        capture=capture, owners=owners, bait_id=bait.bait_id, template=template,
    )


def _bait_command(send: bool, names: list[str]) -> int:
    names = list(SITES) if names in ([], ["all"]) else names
    unknown = [name for name in names if name not in SITES]
    if unknown:
        print(f"Unknown site: {', '.join(unknown)}. Known sites: {', '.join(SITES)}")
        return 2
    checked = canarytokens.review()
    if not checked.ready:
        print("The Canarytokens setup is not ready: uv run python -m canarychat.canarytokens check")
        return 1
    if not Path(db.DEFAULT_PATH).exists():
        print("There is no database yet, so no link is stored: uv run python -m canarychat.canarytokens store")
        return 1
    try:
        conn = db.connect()
    except db.UnsafeDatabase as refused:
        print(f"Nothing was sent: {refused}.")
        return 1
    try:
        blockers, sites = bait_plan(conn, checked.entries, names)
        for blocker in blockers:
            print(f"Nothing can be sent: {blocker}.")
        for name, bait in sites.items():
            state = f"cannot be sent ({bait})" if isinstance(bait, str) else "its own link is stored and was never sent"
            print(f"  {name}: {state}")
        if not send:
            print("This was the plan only. Nothing was opened and nothing was sent.")
            return 1 if blockers or any(isinstance(bait, str) for bait in sites.values()) else 0
        if blockers:
            return 1
        try:
            owners = OwnerList.load()
        except OwnerListError:
            owners = None
            print("No ownership list, so owners stay unknown. To get it: uv run python -m canarychat.owners fetch")
        not_succeeded = 0
        for name, bait in sites.items():
            if isinstance(bait, str):
                not_succeeded += 1
                continue
            try:
                outcome = send_bait(conn, name, bait, SITES[name](), Capture(), owners)
            except (DailyLimitReached, BaitError) as refused:
                not_succeeded += 1
                print(f"{name}: nothing sent ({refused})")
                continue
            not_succeeded += not outcome.succeeded or bool(outcome.error)
            # The answer is not printed: it can repeat the link.
            print(f"{name}: run {outcome.run_id}, {outcome.result}" + (f" ({outcome.error})" if outcome.error else ""))
            seen_by = sorted({
                f"{row['host']} ({row['party'] or 'no'} party, {row['host_owner'] or 'owner unknown'})"
                for row in conn.execute(
                    "SELECT host, party, host_owner FROM capture_flow WHERE run_id = ? AND bait_seen = 1", (outcome.run_id,)
                )
            })
            print(f"    {outcome.requests or 0} requests captured; the link was seen going to: {', '.join(seen_by) or 'no host'}")
            if outcome.succeeded and not seen_by:
                print("    The message went out, but the link was not found in the captured traffic, so this run does not show where it went.")
            if outcome.isolation_fault:
                print("STOPPED: bait of another test was in this run's traffic. No bait is sent from this database again.")
                for stop in canarytokens.alarm_blockers(conn):
                    print(f"    Recorded: {stop}.")
                return 1
        return 1 if not_succeeded else 0
    finally:
        conn.close()


def main(names: list[str]) -> int:
    if names[:1] in (["--plan"], ["--send-bait"]):
        if names == ["--send-bait"]:
            print("Name the websites to send bait to, or all: uv run python -m canarychat.runner --send-bait deepai")
            return 2
        return _bait_command(names[0] == "--send-bait", names[1:])
    unknown = [name for name in names if name not in SITES]
    if unknown:
        print(f"Unknown site: {', '.join(unknown)}. Known sites: {', '.join(SITES)}")
        return 2

    try:
        conn = db.connect()
    except db.UnsafeDatabase as refused:
        print(f"Nothing was sent: {refused}.")
        return 1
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
        if outcome.succeeded and not outcome.error:
            print(f"{name}: sent, answer: {' '.join(outcome.answer.split())[:80]}")
        else:
            not_succeeded += 1
            print(f"{name}: {outcome.result} ({outcome.error})")
        if outcome.isolation_fault:
            # The question holds no bait, so bait in its traffic came from somewhere it must never be.
            print("STOPPED: bait was in the traffic of a run that carried none. No bait is sent from this database again.")
            for stop in canarytokens.alarm_blockers(conn):
                print(f"    Recorded: {stop}.")
            conn.close()
            return 1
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
