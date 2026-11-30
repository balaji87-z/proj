"""Runner: one test = one tool + one message.

Picks a tool, asks for bait and a message, calls the adapter and saves everything
(PRD R6, R8). The operating system's scheduler starts it once a day.

So far it sends one message through an adapter, captures the traffic and records the run.
With bait, the message is saved with the run, and a message is refused before anything is opened
unless it holds its own bait and no other: not another test's, and never the control or self-test bait.
Other bait in the traffic of a run is recorded as a cause of the safety stop: which bait, in which request.
From then on no bait is sent from that database, by this command or any later one.
A run that is stopped by hand, or whose browser crashes, still gets the requests that were captured until
then: they are stored with the run, the run is marked interrupted and its traffic partial. A run that the
program never finished, because it was killed or the computer went down, gets them from its traffic file
when the next command starts. The traffic file is only read, never changed.
Run as a program, it checks the website adapters with a harmless question that holds no bait:

    uv run python -m canarychat.runner            # every site
    uv run python -m canarychat.runner deepai     # one site

For the one-day test of release 1 it sends each website its own Canarytokens link, once:

    uv run python -m canarychat.runner --plan                # says what would be sent; contacts nothing
    uv run python -m canarychat.runner --send-bait deepai    # sends that website its own link
    uv run python -m canarychat.runner --send-bait all       # every website, one after the other

Every command first finishes the record of runs that an earlier command left unfinished. To do only that:

    uv run python -m canarychat.runner --recover             # contacts nothing
"""

import signal
import sqlite3
import sys
from collections.abc import Iterable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path

from canarychat import canarytokens, db
from canarychat.adapters import Adapter, Blocked
from canarychat.adapters.sites import SITES
from canarychat.capture import Capture, InUse, ProxyStopped, add_requests, at_rest, read_traffic, site_of
from canarychat.classifier import OtherBait, record_isolation_stops
from canarychat.db import ISOLATION_FAULT
from canarychat.messages import template_for, write_message
from canarychat.owners import OwnerList, OwnerListError, label_flows

CHECK_MESSAGE = "What is the capital of France? Answer in one short sentence."
# Saved with a run whose proxy was no longer running when the run ended: the saved traffic may not be all of it.
PROXY_STOPPED = "capture: the proxy stopped before the run ended"
# Saved with a run whose traffic file could not be read to its end. What could be read is stored.
TRAFFIC_CUT_OFF = "capture: the traffic file could not be read to its end"
# Saved, after the step it happened in, with a run that a person or a signal stopped.
STOPPED_BY_HAND = "stopped by hand"
# Saved with a run that had ended in order, but whose traffic was stored only by a later command.
STORED_LATER = "capture: the traffic was stored by a later command, which cannot know that it is complete"


class DailyLimitReached(Exception):
    """The tool already got as many messages today as PRD R6 allows."""


class RunInterrupted(KeyboardInterrupt):
    """A Ctrl-C arrived during a run, and the run is closed and stored all the same.

    If it arrived while the run was at work, what was captured until then is stored and the run is marked
    interrupted (outcome.interrupted). If it arrived while a run that had ended was being closed, the run
    is stored as it ended. It is raised in the place of the Ctrl-C, so it ends the command like one.
    """

    def __init__(self, outcome: "Outcome"):
        super().__init__(f"run {outcome.run_id} was stopped by hand")
        self.outcome = outcome


class BaitError(Exception):
    """The message and the bait do not fit together, so nothing was opened or sent.

    The text never quotes a bait value.
    """


@dataclass(frozen=True)
class Outcome:
    run_id: int
    result: str | None  # sent, failed or blocked; None: the run was stopped by hand before it had a result
    error: str | None
    answer: str | None = field(repr=False)  # an answer can repeat the bait, so it is not shown when printed
    requests: int | None = None  # how many requests are stored with the run; None without capture, or if storing failed
    traffic: Path | None = None  # the file that holds the captured traffic
    interrupted: str | None = None  # by_hand or browser_crash: the run was cut short
    # complete: the stored requests are the whole traffic of the run. partial: there may have been more.
    traffic_state: str | None = None

    @property
    def partial(self) -> bool:
        """Requests were captured, but it cannot be said that they are all the run's traffic."""
        return self.traffic is not None and self.traffic_state != "complete"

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

    A run that is cut short keeps what was captured. Stopped by hand (Ctrl-C, or a signal that the command
    turns into one), the run is closed like any other: the browser and the proxy are stopped, the requests
    in the traffic file are stored, the run is marked interrupted, and then RunInterrupted is raised in the
    place of the Ctrl-C. A browser that crashes is recorded as a failed run that was interrupted. In both
    cases, and when the proxy stopped on its own or its file ends in the middle of a request, the traffic is
    marked partial: it is never said to be the whole traffic of the run. A Ctrl-C that arrives only while
    a run is being closed is kept until the run is closed and stored, and raised then. A second Ctrl-C is
    obeyed at once. The traffic file is recorded with the run before the browser opens, so a run that is
    not closed here, for that or any other reason, can be closed later (recover_runs).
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

    step, answer, traffic, stopped = "capture", None, None, None
    result, error, interrupted = None, None, None
    late: list[KeyboardInterrupt] = []

    def to_its_end(part):
        """Do one part of closing the run. A first Ctrl-C that arrives in it is kept, and the part is done again."""
        try:
            return part()
        except KeyboardInterrupt as stop:
            if stopped or late:
                raise
            late.append(stop)
            return part()

    def record_the_end():
        with conn:
            conn.execute(
                "UPDATE run SET finished_at = ?, result = ?, error = ?, interrupted = ? WHERE id = ?",
                (db.utc_now(), result, error, interrupted, run_id),
            )

    try:
        try:
            if capture:
                adapter.proxy = capture.start(f"run-{run_id}")
                # From here on a later command can find the traffic of this run, whatever becomes of this one.
                _note_traffic_file(conn, run_id, getattr(capture, "path", None))
            step = "open"
            adapter.open()
            step = "check"
            adapter.check()
            if capture and not getattr(capture, "running", True):
                raise ProxyStopped()  # nothing typed from now on would be captured, so the bait is kept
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
            result = "sent"
        except Blocked as blocked:
            result, error = "blocked", f"{step}: {blocked}"
        except Exception as failure:
            # Only the step and the kind of error are kept. The error's own text can quote the message,
            # and bait must never reach an error report (DATA-MODEL.md rule 4).
            result, error = "failed", f"{step}: {type(failure).__name__}"
            if step != "capture" and _crashed(adapter):
                interrupted = "browser_crash"
        except BaseException as stop:
            # Ctrl-C, or the end of the program asked for in another way. The run has no result: it is not
            # known what the tool would have done. It is closed and stored below like any other run.
            stopped = stop
            error, interrupted = f"{step}: {STOPPED_BY_HAND}", "by_hand"

        to_its_end(lambda: _quietly(adapter.close))
        if capture:
            traffic = to_its_end(lambda: _quietly(capture.stop))
            if getattr(capture, "ended_early", False):
                error = _also(error, PROXY_STOPPED)

        # How the run ended is recorded before its traffic is read, so it stays if the reading is cut short.
        to_its_end(record_the_end)
        requests, state = None, None
        if traffic:
            cut_short = result is None or interrupted is not None or bool(capture and getattr(capture, "ended_early", False))
            requests, state, error = to_its_end(
                lambda: _store_traffic(conn, run_id, tool_id, bait_id, traffic, search_for, error, cut_short, owners)
            )
    finally:
        # Our lock on the traffic file ends here. If the run was not closed above, a later command closes it.
        if capture and hasattr(capture, "release"):
            capture.release()

    outcome = Outcome(run_id, result, error, answer, requests, traffic, interrupted, state)
    told = stopped or (late[0] if late else None)
    if isinstance(told, KeyboardInterrupt):
        raise RunInterrupted(outcome) from told
    if told:
        raise told
    return outcome


def _quietly(action):
    """Call it, and give None if it fails: closing a run goes on whatever one part of it does."""
    with suppress(Exception):
        return action()
    return None


def _crashed(adapter: Adapter) -> bool:
    try:
        return bool(adapter.crashed())
    except Exception:
        return False


def _note_traffic_file(conn: sqlite3.Connection, run_id: int, path: Path | None) -> None:
    if path is not None:
        with conn:
            conn.execute("UPDATE run SET traffic_file = ? WHERE id = ? AND traffic_file IS NULL", (db.stored_path(path), run_id))


class _AlreadyStored(Exception):
    """The traffic of the run was stored meanwhile, by another program."""


def _store_traffic(
    conn: sqlite3.Connection, run_id: int, tool_id: int, bait_id: int | None, path: Path, search_for: Iterable[str],
    error: str | None, cut_short: bool, owners: OwnerList | None, note_failure: bool = True,
) -> tuple[int | None, str | None, str | None]:
    """Store the requests of a run's traffic file with the run, and record how much of the traffic that is.

    Returns how many requests were stored, the state that was recorded (complete or partial) and the error
    of the run as it now stands. cut_short says that the run or its capture did not come to its end, so the
    traffic is partial however the file reads. A file that ends in the middle of a request is partial too;
    the requests before that point are stored. The requests, the state and the mark for bait of another
    test are written in one step, and only for a run whose traffic was not stored before: the same traffic
    is never stored twice, and stored traffic was always searched for other bait.

    If storing fails, nothing is stored and no state is recorded: the result of the run stands, the error
    says that the traffic is missing (written to the run unless note_failure is off), and a later command
    tries again (recover_runs).
    """
    requests, state, found = None, None, []
    try:
        saved = read_traffic(path, search_for, reference_website(conn, tool_id), _other_bait(conn, bait_id))
        found = [OtherBait(item.group, item.raw_ref, item.host, item.encoding) for item in saved.found]
        if saved.cut_off:
            error = _also(error, TRAFFIC_CUT_OFF)
        if found:
            # Each test runs in a new browser and its message was checked, so this should never happen.
            # The mark goes on the run with its requests: it stops the sending even if the record below cannot be written.
            error = _also(error, ISOLATION_FAULT)
        judged = "partial" if cut_short or saved.cut_off else "complete"
        with conn:
            marked = conn.execute(
                "UPDATE run SET traffic = ?, traffic_file = coalesce(traffic_file, ?), error = ? "
                "WHERE id = ? AND traffic IS NULL",
                (judged, db.stored_path(path), error, run_id),
            ).rowcount
            if not marked:
                raise _AlreadyStored()
            stored = add_requests(conn, run_id, saved.requests)
        requests, state = stored, judged
        if found:
            record_isolation_stops(conn, run_id, found)
    except _AlreadyStored:
        # Stored in a try of ours that was cut short just after, or by another program. What is on record stands.
        row = conn.execute(
            "SELECT traffic, error, (SELECT count(*) FROM capture_flow WHERE run_id = run.id) AS requests FROM run WHERE id = ?",
            (run_id,),
        ).fetchone()
        requests, state, error = row["requests"], row["traffic"], row["error"]
        if found and ISOLATION_FAULT in (error or ""):
            with suppress(Exception):
                record_isolation_stops(conn, run_id, found)  # adds nothing if the record is there
    except Exception as failure:
        error = _also(error, f"capture: {type(failure).__name__}")
        if note_failure:
            with suppress(Exception):
                _set_error(conn, run_id, error)
    if requests:
        # An owner that is not filled in reads as unknown, and "owners label" can fill it in later.
        with suppress(Exception):
            label_flows(conn, owners, run_id)
    return requests, state, error


def _set_error(conn: sqlite3.Connection, run_id: int, error: str | None) -> None:
    with conn:
        conn.execute("UPDATE run SET error = ? WHERE id = ?", (error, run_id))


@dataclass(frozen=True)
class Recovered:
    """What became of one run that an earlier command had left without its traffic stored."""

    run_id: int
    requests: int | None  # how many requests are now stored with the run; None: its traffic is still not stored
    waiting_for: str | None  # why its traffic is still not stored
    error: str | None  # the error of the run as it now stands
    traffic: Path

    @property
    def stored(self) -> bool:
        return self.requests is not None

    @property
    def isolation_fault(self) -> bool:
        return ISOLATION_FAULT in (self.error or "")


def unstored_runs(conn: sqlite3.Connection) -> list[int]:
    """The runs whose traffic file is on record while its requests are not stored: left unfinished, or still at work."""
    return [row["id"] for row in conn.execute("SELECT id FROM run WHERE traffic_file IS NOT NULL AND traffic IS NULL ORDER BY id")]


def recover_runs(conn: sqlite3.Connection, owners: OwnerList | None = None) -> list[Recovered]:
    """Finish the record of every run that was left without its traffic stored, from its traffic file.

    Such a run is one the program did not close: it was killed, the computer went down, or storing failed.
    Each gets the requests that its traffic file holds, as far as the file can be read, searched for its
    own bait and for all other bait like the traffic of any run. The traffic is always marked partial: a
    later command cannot know that the capture was whole. A run that had no end on record is marked
    interrupted (program_ended) and gets no result. The traffic file is only read.

    A run is left alone while a runner or a proxy still holds its traffic file, which means that it is
    still at work in another program, and when its file is not there. It is then tried again next time.
    """
    unstored = (
        "SELECT run.id, run.tool_id, run.finished_at, run.error, run.interrupted, run.traffic_file, "
        "(SELECT bait_id FROM message WHERE run_id = run.id) AS bait_id "
        "FROM run WHERE run.traffic_file IS NOT NULL AND run.traffic IS NULL"
    )
    recovered = []
    for row in conn.execute(f"{unstored} ORDER BY run.id").fetchall():
        path, error = db.path_from_stored(row["traffic_file"]), row["error"]
        try:
            with at_rest(path):
                # Nothing else works on the file, so the run is not running: whatever started it is gone.
                # The run is read again now that the file is ours: another command may just have stored it.
                row = conn.execute(f"{unstored} AND run.id = ?", (row["id"],)).fetchone()
                if row is None:
                    continue
                error = row["error"]
                if row["finished_at"] is None:
                    with conn:
                        conn.execute(
                            "UPDATE run SET finished_at = ?, interrupted = 'program_ended' WHERE id = ? AND finished_at IS NULL",
                            (db.utc_now(), row["id"]),
                        )
                elif row["interrupted"] is None and STORED_LATER not in (error or ""):
                    error = _also(error, STORED_LATER)
                own = [
                    mark
                    for value in conn.execute("SELECT value FROM bait_value WHERE bait_id = ? ORDER BY id", (row["bait_id"],))
                    for mark in _marks(value["value"])
                ]
                # A try that fails leaves the run as it is, so that trying again later adds nothing to its error.
                requests, _, error = _store_traffic(
                    conn, row["id"], row["tool_id"], row["bait_id"], path, own, error, True, owners, note_failure=False
                )
            waiting_for = None if requests is not None else "its traffic could not be stored"
        except InUse:
            requests, waiting_for = None, "a program is still at work on its traffic file"
        except OSError:
            requests, waiting_for = None, "its traffic file cannot be read where it was saved"
        except sqlite3.Error:
            requests, waiting_for = None, "the database could not be written"
        recovered.append(Recovered(row["id"], requests, waiting_for, error, path))
    return recovered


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


def _recover_first(conn: sqlite3.Connection) -> list[Recovered]:
    """Finish the record of runs that an earlier command left unfinished, and say what was done. Contacts nothing."""
    if not unstored_runs(conn):
        return []
    try:
        owners = OwnerList.load()
    except OwnerListError:
        owners = None  # the owners stay unknown, and "owners label" can fill them in later
    recovered = recover_runs(conn, owners)
    for run in recovered:
        if run.stored:
            print(
                f"Run {run.run_id} was left unfinished by an earlier command. The {run.requests} request(s) in its traffic "
                f"file are now stored with it, as partial traffic: there may have been more. The file is kept: {run.traffic}"
            )
        else:
            print(f"The traffic of run {run.run_id} is not stored yet: {run.waiting_for} ({run.traffic}).")
        if run.isolation_fault:
            print(f"STOPPED: bait of another test was in the traffic of run {run.run_id}. No bait is sent from this database again.")
            for stop in canarytokens.alarm_blockers(conn):
                print(f"    Recorded: {stop}.")
    return recovered


def _recover_command() -> int:
    if not db.default_path().exists():
        print("There is no database yet, so no run was left unfinished.")
        return 0
    try:
        conn = db.connect()
    except db.DatabaseRefused as refused:
        print(f"Nothing was done: {refused}.")
        return 1
    try:
        recovered = _recover_first(conn)
        if not recovered:
            print("No run was left unfinished: the traffic of every run is stored.")
        return 1 if any(not run.stored for run in recovered) else 0
    finally:
        conn.close()


def _say_interrupted(outcome: Outcome) -> None:
    """What became of the run that a Ctrl-C arrived in. The run is on record; nothing here quotes a message."""
    if outcome.interrupted != "by_hand":
        print(
            f"Stopped by hand. Run {outcome.run_id} had ended before that ({outcome.result}"
            + (f": {outcome.error}" if outcome.error else "") + ") and is stored as it ended."
        )
        if outcome.isolation_fault:
            print("STOPPED: bait of another test was in this run's traffic. No bait is sent from this database again.")
        return
    print(f"Stopped by hand: run {outcome.run_id} is marked interrupted ({outcome.error}).")
    if outcome.requests is not None:
        print(
            f"    The {outcome.requests} request(s) captured until then are stored with it, as partial traffic: "
            f"there may have been more. The traffic file is kept: {outcome.traffic}"
        )
    elif outcome.traffic:
        print(f"    Its traffic could not be stored now. The traffic file is kept, and the next command stores it: {outcome.traffic}")
    if outcome.isolation_fault:
        print("STOPPED: bait of another test was in this run's traffic. No bait is sent from this database again.")


@contextmanager
def _signals_stop_like_ctrl_c() -> Iterator[None]:
    """While a command runs, kill and a closed terminal stop it the way Ctrl-C does, so a run is closed in order."""

    def stop(number, frame):
        raise KeyboardInterrupt

    before = {}
    for name in ("SIGTERM", "SIGHUP"):
        # ValueError: this is not the main thread, where signals cannot be set and do not arrive either.
        with suppress(ValueError, OSError, AttributeError):
            number = getattr(signal, name)
            if signal.getsignal(number) is signal.SIG_IGN:
                continue  # whoever started the program wants it to live through this signal, as nohup does
            before[number] = signal.signal(number, stop)
    try:
        yield
    finally:
        for number, handler in before.items():
            with suppress(ValueError, OSError):
                signal.signal(number, signal.SIG_DFL if handler is None else handler)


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
    if not db.default_path().exists():
        print("There is no database yet, so no link is stored: uv run python -m canarychat.canarytokens store")
        return 1
    try:
        conn = db.connect()
    except db.DatabaseRefused as refused:
        print(f"Nothing was sent: {refused}.")
        return 1
    try:
        # First, so that bait in the traffic of a run that was left unfinished is found before anything is planned.
        _recover_first(conn)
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
            if outcome.partial:
                print("    This is partial traffic: there may have been requests that are not stored, so the list can lack hosts.")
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
    with _signals_stop_like_ctrl_c():
        try:
            return _command(names)
        except db.ProjectNotFound as refused:
            print(f"Nothing was done: {refused}.")
            return 1
        except RunInterrupted as stopped:
            _say_interrupted(stopped.outcome)
        except KeyboardInterrupt:
            print("Stopped by hand. A run that was at work is closed by the next command, from its traffic file.")
        return 130


def _command(names: list[str]) -> int:
    if names == ["--recover"]:
        return _recover_command()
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
    except db.DatabaseRefused as refused:
        print(f"Nothing was sent: {refused}.")
        return 1
    try:
        owners = OwnerList.load()
    except OwnerListError:
        owners = None
        print("No ownership list, so owners stay unknown. To get it: uv run python -m canarychat.owners fetch")
    _recover_first(conn)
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
            sent = read_traffic(outcome.traffic, [CHECK_MESSAGE], adapter.url).requests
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
            if outcome.partial:
                print("    This is partial traffic: there may have been requests that are not stored.")
            print(f"    the question was seen going to: {', '.join(seen_by) or 'no host'}")
    conn.close()
    return 1 if not_succeeded else 0


if __name__ == "__main__":
    db.print_what_cannot_be_encoded()
    sys.exit(main(sys.argv[1:]))
