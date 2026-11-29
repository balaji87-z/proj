"""Recording canary events, the control checks and the self-test.

All bait here is made up. The names end in .invalid, which can never resolve, and nothing is sent anywhere.
"""

import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from canarychat import db
from canarychat.bait import BaitValue, store_bait
from canarychat.classifier import control_status
from canarychat.receivers import Alert, UnknownBait, record_event, self_test_status

NOON = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


def at(minutes=0, days=0):
    return db.utc_text(NOON + timedelta(minutes=minutes, days=days))


def local_values(tag):
    return [
        BaitValue("link", f"https://{tag}.local-test.invalid/notes", "local-test"),
        BaitValue("login", f"user-{tag}:pass-{tag}", "local-test"),
    ]


def link_open(tag, minutes=0, days=0, **fields):
    when = at(minutes, days)
    raw = json.dumps({"receiver": "local-test", "what": "link opened", "time": when})
    return Alert(f"https://{tag}.local-test.invalid/notes", "link_open", when, raw, **fields)


def login_try(tag, minutes=0, days=0, **fields):
    when = at(minutes, days)
    raw = json.dumps({"receiver": "local-test", "what": "password tried", "time": when})
    return Alert(f"user-{tag}:pass-{tag}", "login_try", when, raw, **fields)


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / "test.sqlite")
    yield connection
    connection.close()


def send_to_tool(conn, tag, tool_group="target"):
    """Store bait and the records that say it went to one tool, without contacting anything."""
    with conn:
        tool = conn.execute(
            "INSERT INTO tool (name, type, address, tool_group, status, added_at) "
            "VALUES (?, 'website', ?, ?, 'active', '2026-12-01')",
            (f"{tag}-chat", f"https://{tag}-chat.invalid", tool_group),
        ).lastrowid
        run = conn.execute(
            "INSERT INTO run (tool_id, started_at, adapter, adapter_version) VALUES (?, ?, 'local-test', '1')",
            (tool, at()),
        ).lastrowid
    bait = store_bait(conn, "tool", local_values(tag), created_at=at())
    with conn:
        conn.execute(
            "INSERT INTO message (run_id, bait_id, template, text_sent, sent_at) VALUES (?, ?, 't', 't', ?)",
            (run, bait, at()),
        )
    return bait


def event(conn, event_id):
    return dict(conn.execute("SELECT * FROM canary_event WHERE id = ?", (event_id,)).fetchone())


def test_bait_is_stored_with_its_values(conn):
    bait = store_bait(conn, "control", local_values("c1"), created_at=at())

    assert dict(conn.execute("SELECT * FROM bait").fetchone()) == {
        "id": bait, "purpose": "control", "created_at": at(), "retired_at": None,
    }
    kinds = [row["kind"] for row in conn.execute("SELECT kind FROM bait_value WHERE bait_id = ?", (bait,))]
    assert kinds == ["link", "login"]


def test_bait_without_values_or_with_a_used_value_is_refused(conn):
    with pytest.raises(ValueError):
        store_bait(conn, "control", [])
    store_bait(conn, "control", local_values("c1"))
    with pytest.raises(sqlite3.IntegrityError):
        store_bait(conn, "tool", local_values("c1"))

    assert conn.execute("SELECT count(*) FROM bait").fetchone()[0] == 1


def test_an_access_is_recorded_with_its_details_and_raw_alert(conn):
    send_to_tool(conn, "t1")
    alert = login_try(
        "t1", days=2, source_ip="203.0.113.7", network="Example Hosting", country="NL",
        client="curl/8.5", detail="user name typed: user-t1",
    )

    saved = event(conn, record_event(conn, alert, learned_at=at(5, days=2)))

    value = conn.execute("SELECT id FROM bait_value WHERE value = ?", (alert.value,)).fetchone()["id"]
    assert saved == {
        "id": saved["id"], "bait_value_id": value, "occurred_at": at(days=2), "learned_at": at(5, days=2),
        "kind": "login_try", "source_ip": "203.0.113.7", "network": "Example Hosting", "country": "NL",
        "client": "curl/8.5", "detail": "user name typed: user-t1", "class": None, "raw": alert.raw,
    }


def test_an_event_leads_back_to_the_one_tool_that_got_the_bait(conn):
    send_to_tool(conn, "t1")
    send_to_tool(conn, "t2")

    event_id = record_event(conn, link_open("t2", days=3))

    tools = conn.execute(
        "SELECT tool.name FROM canary_event "
        "JOIN bait_value ON bait_value.id = canary_event.bait_value_id "
        "JOIN message ON message.bait_id = bait_value.bait_id "
        "JOIN run ON run.id = message.run_id JOIN tool ON tool.id = run.tool_id "
        "WHERE canary_event.id = ?",
        (event_id,),
    ).fetchall()
    assert [row["name"] for row in tools] == ["t2-chat"]


def test_an_alert_for_a_value_we_never_made_is_refused_without_quoting_it(conn):
    send_to_tool(conn, "t1")

    with pytest.raises(UnknownBait) as refused:
        record_event(conn, link_open("never-made"))

    assert "never-made" not in str(refused.value)
    assert conn.execute("SELECT count(*) FROM canary_event").fetchone()[0] == 0


def test_the_kind_of_access_must_fit_the_kind_of_value(conn):
    send_to_tool(conn, "t1")
    wrong = Alert("user-t1:pass-t1", "link_open", at(), "{}")

    with pytest.raises(ValueError) as refused:
        record_event(conn, wrong)

    assert "pass-t1" not in str(refused.value)
    assert conn.execute("SELECT count(*) FROM canary_event").fetchone()[0] == 0


def test_the_same_alert_twice_is_one_event_and_a_second_access_is_a_second_event(conn):
    send_to_tool(conn, "t1")

    first = record_event(conn, link_open("t1", minutes=1))
    again = record_event(conn, link_open("t1", minutes=1))
    later = record_event(conn, link_open("t1", minutes=2))

    assert first == again != later
    assert conn.execute("SELECT count(*) FROM canary_event").fetchone()[0] == 2


@pytest.mark.parametrize("bad_time", ["2026-12-03 17:30:00", "2026-12-03T17:30:00+05:30", "2026-12-03T12:00:00Z", ""])
def test_a_time_that_is_not_in_the_stored_utc_form_is_refused(conn, bad_time):
    send_to_tool(conn, "t1")
    store_bait(conn, "self_test", local_values("s1"), created_at=at())

    for tag in ("t1", "s1"):
        with pytest.raises(ValueError, match="UTC"):
            record_event(conn, Alert(f"https://{tag}.local-test.invalid/notes", "link_open", bad_time, "{}"))

    assert conn.execute("SELECT count(*) FROM canary_event").fetchone()[0] == 0


def test_control_is_ok_while_nothing_touches_control_bait(conn):
    store_bait(conn, "control", local_values("c1"), created_at=at())
    send_to_tool(conn, "t1")
    record_event(conn, login_try("t1", days=2))

    status = control_status(conn)

    assert status.ok
    assert (status.control_bait_alarms, status.control_tool_alarms) == (0, 0)
    assert status.first_control_bait_alarm_at is None


@pytest.mark.parametrize("alert", [link_open("c1", days=4), login_try("c1", days=4)])
def test_any_access_to_control_bait_is_a_control_alarm(conn, alert):
    store_bait(conn, "control", local_values("c1"), created_at=at())

    saved = event(conn, record_event(conn, alert))

    assert saved["class"] == "control_alarm"
    status = control_status(conn)
    assert not status.ok
    assert status.control_bait_alarms == 1
    assert status.first_control_bait_alarm_at == at(days=4)


def test_control_status_can_be_asked_for_an_earlier_time(conn):
    store_bait(conn, "control", local_values("c1"), created_at=at())
    record_event(conn, link_open("c1", days=4))
    record_event(conn, link_open("c1", days=6))

    assert control_status(conn, until=at(days=3)).ok
    assert control_status(conn, until=at(days=4)).control_bait_alarms == 1
    assert control_status(conn, until=at(days=5)).first_control_bait_alarm_at == at(days=4)
    assert control_status(conn).control_bait_alarms == 2


def test_a_control_alarm_is_counted_even_if_the_class_on_the_event_is_missing(conn):
    bait = store_bait(conn, "control", local_values("c1"), created_at=at())
    value = conn.execute("SELECT id FROM bait_value WHERE bait_id = ?", (bait,)).fetchone()["id"]
    conn.execute(
        "INSERT INTO canary_event (bait_value_id, occurred_at, learned_at, kind, raw) VALUES (?, ?, ?, 'link_open', '{}')",
        (value, at(days=1), at(days=1)),
    )

    assert not control_status(conn).ok


def test_an_access_to_bait_sent_to_our_own_control_tool_fails_the_control_check(conn):
    send_to_tool(conn, "own-bot", tool_group="control")
    send_to_tool(conn, "t1")
    record_event(conn, link_open("t1", days=2))
    assert control_status(conn).ok

    record_event(conn, login_try("own-bot", days=2))

    status = control_status(conn)
    assert not status.ok
    assert (status.control_bait_alarms, status.control_tool_alarms) == (0, 1)
    assert status.first_control_bait_alarm_at is None


def test_a_platform_fetch_on_control_tool_bait_is_not_an_alarm(conn):
    send_to_tool(conn, "own-bot", tool_group="control")
    event_id = record_event(conn, link_open("own-bot", minutes=1))
    conn.execute("UPDATE canary_event SET class = 'platform_fetch' WHERE id = ?", (event_id,))

    assert control_status(conn).ok


def test_no_self_test_bait_today_means_missing(conn):
    store_bait(conn, "self_test", local_values("s0"), created_at=at(days=-1))
    store_bait(conn, "control", local_values("c1"), created_at=at())

    assert self_test_status(conn, now=at(10)).state == "missing"


def test_the_self_test_passes_when_every_value_we_opened_shows_up(conn):
    bait = store_bait(conn, "self_test", local_values("s1"), created_at=at())

    first = event(conn, record_event(conn, link_open("s1", minutes=1)))
    half_done = self_test_status(conn, now=at(5))
    second = event(conn, record_event(conn, login_try("s1", minutes=2), learned_at=at(30)))
    done = self_test_status(conn, now=at(31))

    assert first["class"] == second["class"] == "self_test"
    assert (half_done.state, half_done.bait_id, half_done.without_alarm) == ("waiting", bait, ("login",))
    assert (done.state, done.passed, done.without_alarm) == ("passed", True, ())
    assert control_status(conn).ok


def test_the_self_test_fails_when_an_alarm_has_not_come_in_time(conn):
    store_bait(conn, "self_test", local_values("s1"), created_at=at())
    record_event(conn, link_open("s1", minutes=1))

    assert self_test_status(conn, now=at(45)).state == "waiting"
    late = self_test_status(conn, now=at(46))
    assert (late.state, late.passed, late.without_alarm) == ("failed", False, ("login",))


def test_a_later_access_to_self_test_bait_is_not_ours(conn):
    store_bait(conn, "self_test", local_values("s1"), created_at=at())

    stray = event(conn, record_event(conn, link_open("s1", days=2)))

    assert stray["class"] is None
    assert self_test_status(conn, day=at()[:10], now=at(days=2)).state == "failed"


def test_each_day_has_its_own_self_test(conn):
    store_bait(conn, "self_test", local_values("s1"), created_at=at())
    record_event(conn, link_open("s1", minutes=1))
    record_event(conn, login_try("s1", minutes=1))
    store_bait(conn, "self_test", local_values("s2"), created_at=at(days=1))

    assert self_test_status(conn, day=at()[:10], now=at(10, days=1)).passed
    assert self_test_status(conn, now=at(10, days=1)).state == "waiting"


def test_the_newest_self_test_bait_of_the_day_is_the_one_checked(conn):
    store_bait(conn, "self_test", local_values("s1"), created_at=at())
    newest = store_bait(conn, "self_test", local_values("s2"), created_at=at(60))
    record_event(conn, link_open("s2", minutes=61))
    record_event(conn, login_try("s2", minutes=61))

    status = self_test_status(conn, now=at(70))
    assert (status.state, status.bait_id) == ("passed", newest)
