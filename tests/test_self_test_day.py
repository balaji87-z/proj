"""A self-test allows bait to be sent on its own day only.

The day is told twice: in UTC, which dates every record, and by the clock of the computer, which is the day
of the person who runs the test. Both must say "the same day". Every link here is made up, every website is
a stand-in that only remembers what it was given, and the clock of the commands is set by the test.
"""

import time
from datetime import datetime, timezone

import pytest
from test_bait_sending import FakeSite, NoCapture
from test_canarytokens import HOST, NOON, alert_mail, alert_text, at, link, save, setup_fields, token, write_setup

from canarychat import canarytokens, db, runner
from canarychat.adapters.sites import SITES
from canarychat.canarytokens import AlertError, load, read_alert, record_self_test, same_day, sending_blockers, site_bait, store
from canarychat.runner import BaitError, send_bait

SELF_TEST = 1
ALARM = "2026-12-03T12:07:00.000Z"  # when the self-test link of the fixtures below was opened


@pytest.fixture
def local_zone(monkeypatch):
    """Set the time zone of this computer for one test."""

    def set_zone(name):
        monkeypatch.setenv("TZ", name)
        time.tzset()

    yield set_zone
    monkeypatch.undo()
    time.tzset()


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / "test.sqlite")
    yield connection
    connection.close()


@pytest.fixture
def ready(tmp_path, conn):
    """The seven links stored at noon UTC on 3 December, and the self-test alarm of 12:07 recorded."""
    entries = load(write_setup(tmp_path), hosts=[HOST])
    store(conn, entries, created_at=at())
    assert record_self_test(conn, alert_mail(), entries, now=at(10)).counted
    return entries


@pytest.fixture
def stand_ins(monkeypatch):
    monkeypatch.setattr(runner, "SITES", {site: FakeSite.for_name(site) for site in SITES})
    FakeSite.received, FakeSite.opened, FakeSite.fail_at = {}, [], {}
    return FakeSite


@pytest.mark.parametrize("zone, one, other, same", [
    ("UTC", "2026-12-03T00:00:00.000Z", "2026-12-03T23:59:59.999Z", True),
    ("UTC", "2026-12-03T23:59:59.999Z", "2026-12-04T00:00:00.000Z", False),
    ("UTC", "2026-12-03T12:00:00.000Z", "2026-12-04T12:00:00.000Z", False),
    ("UTC", "2026-12-03T12:00:00.000Z", "2027-12-03T12:00:00.000Z", False),  # the same date a year on
    # India is 5 hours 30 minutes ahead: its day turns at 18:30 UTC, in the middle of the UTC day.
    ("Asia/Kolkata", "2026-12-03T12:00:00.000Z", "2026-12-03T18:29:59.999Z", True),
    ("Asia/Kolkata", "2026-12-03T12:00:00.000Z", "2026-12-03T18:30:00.000Z", False),  # tomorrow there, today in UTC
    ("Asia/Kolkata", "2026-12-03T23:55:00.000Z", "2026-12-04T00:10:00.000Z", False),  # one morning there, two days in UTC
    # Los Angeles is 8 hours behind in December: its day turns at 08:00 UTC.
    ("America/Los_Angeles", "2026-12-04T08:00:00.000Z", "2026-12-04T23:59:00.000Z", True),
    ("America/Los_Angeles", "2026-12-04T07:00:00.000Z", "2026-12-04T17:00:00.000Z", False),  # last night there, one day in UTC
    ("America/Los_Angeles", "2026-12-03T23:00:00.000Z", "2026-12-04T01:00:00.000Z", False),  # one afternoon there, two days in UTC
    # The far ends of the map, 26 hours apart.
    ("Pacific/Kiritimati", "2026-12-03T10:00:00.000Z", "2026-12-03T23:00:00.000Z", True),
    ("Pacific/Kiritimati", "2026-12-03T09:59:00.000Z", "2026-12-03T10:00:00.000Z", False),
    ("Etc/GMT+12", "2026-12-03T11:59:00.000Z", "2026-12-03T12:00:00.000Z", False),
    # A place that changes its clocks: 8 March 2026 in Los Angeles has 23 hours.
    ("America/Los_Angeles", "2026-03-08T08:00:00.000Z", "2026-03-08T23:59:00.000Z", True),
    ("America/Los_Angeles", "2026-03-08T23:59:00.000Z", "2026-03-09T06:59:00.000Z", False),
])
def test_two_times_are_on_one_day_only_if_utc_and_the_local_clock_both_say_so(local_zone, zone, one, other, same):
    local_zone(zone)

    assert same_day(one, other) is same and same_day(other, one) is same


def test_bait_may_be_sent_on_the_day_of_the_self_test_and_on_no_later_day(conn, ready, local_zone):
    local_zone("UTC")

    same_day_tries = [sending_blockers(conn, ready, now=now) for now in (at(10), at(300), "2026-12-03T23:59:59.999Z")]
    later = {now: sending_blockers(conn, ready, now=now) for now in (
        "2026-12-04T00:00:00.000Z", "2026-12-04T12:07:00.000Z", "2026-12-10T12:07:00.000Z", "2027-12-03T12:07:00.000Z",
    )}

    assert same_day_tries == [[], [], []]
    for now, blockers in later.items():
        assert len(blockers) == 1, now
        assert f"the self-test alarm is from {ALARM} (UTC), and that is not today: it is now {now} (UTC), {now[:10]} {now[11:16]} by this computer's clock" in blockers[0]
        assert "A self-test allows sending on its own day only" in blockers[0] and "Make a new self-test link" in blockers[0]
        assert "madeup" not in blockers[0] and HOST not in blockers[0]


@pytest.mark.parametrize("zone, now, allowed", [
    ("UTC", "2026-12-03T23:59:59.999Z", True),
    ("UTC", "2026-12-04T00:00:00.000Z", False),
    # In India the alarm was at 17:37 on 3 December.
    ("Asia/Kolkata", "2026-12-03T18:29:00.000Z", True),  # 23:59 that evening
    ("Asia/Kolkata", "2026-12-03T18:30:00.000Z", False),  # midnight there: the next day, though still 3 December in UTC
    ("Asia/Kolkata", "2026-12-04T03:00:00.000Z", False),
    # In Los Angeles the alarm was at 04:07 on 3 December.
    ("America/Los_Angeles", "2026-12-03T23:59:00.000Z", True),  # 15:59 that afternoon
    ("America/Los_Angeles", "2026-12-04T00:30:00.000Z", False),  # 16:30 the same afternoon there, but 4 December in UTC
    ("America/Los_Angeles", "2026-12-04T16:00:00.000Z", False),
    # On Kiritimati the alarm was at 02:07 on 4 December.
    ("Pacific/Kiritimati", "2026-12-03T23:30:00.000Z", True),
    ("Pacific/Kiritimati", "2026-12-04T09:00:00.000Z", False),
])
def test_the_day_turns_where_either_clock_turns_it(conn, ready, local_zone, zone, now, allowed):
    local_zone(zone)

    blockers = sending_blockers(conn, ready, now=now)

    assert (blockers == []) is allowed
    if not allowed:
        assert "the self-test alarm is from 2026-12-03T12:07:00.000Z (UTC), and that is not today" in blockers[0]


def test_an_alarm_that_has_not_happened_yet_by_our_clock_allows_nothing(conn, ready, local_zone):
    """The alert says 12:07. At 12:00 by our clock that is still to come; a clock that differs by two minutes is let through."""
    local_zone("UTC")

    assert len(sending_blockers(conn, ready, now=at(0))) == 1
    assert sending_blockers(conn, ready, now=at(5)) == [] and sending_blockers(conn, ready, now=at(7)) == []


def test_a_new_self_test_on_the_next_day_allows_sending_again_and_yesterdays_does_not_stand_in_for_it(tmp_path, conn, ready, local_zone):
    local_zone("UTC")
    next_day = 24 * 60
    fields = setup_fields()
    fields["self_test"]["link"] = link(80)
    entries = load(write_setup(tmp_path, fields), hosts=[HOST])
    store(conn, entries, created_at=at(next_day))

    before_it_is_opened = sending_blockers(conn, entries, now=at(next_day + 1))
    done = record_self_test(conn, alert_text(token_text=token(80), minutes=next_day + 5).encode(), entries, now=at(next_day + 6))

    # Yesterday's alarm is on another bait. It says nothing about the new link.
    assert before_it_is_opened == ["the alarm of the self-test link is not recorded, so nothing shows that an alarm would reach us (CANARYTOKENS-SETUP.md step 5)"]
    assert done.counted and sending_blockers(conn, entries, now=at(next_day + 10)) == []
    assert len(sending_blockers(conn, entries, now=at(2 * next_day + 10))) == 1  # and that one lasts a day too


def test_the_sending_function_refuses_an_expired_self_test_before_anything_is_opened(conn, ready, stand_ins, local_zone):
    local_zone("UTC")
    bait = site_bait(conn, ready, "deepai")

    for now in ("2026-12-04T00:00:00.000Z", "2026-12-04T12:00:00.000Z"):
        with pytest.raises(BaitError, match="the self-test alarm is from 2026-12-03T12:07:00.000Z \\(UTC\\), and that is not today"):
            send_bait(conn, "deepai", bait, runner.SITES["deepai"](), NoCapture(), now=now)

    assert stand_ins.opened == [] and conn.execute("SELECT count(*) FROM run").fetchone()[0] == 0
    assert site_bait(conn, ready, "deepai").bait_id == bait.bait_id  # the link is not spent
    assert send_bait(conn, "deepai", bait, runner.SITES["deepai"](), NoCapture(), now="2026-12-03T23:59:00.000Z").succeeded
    assert stand_ins.opened == ["deepai"]


# The commands, with the clock set by the test.


@pytest.fixture
def clock(tmp_path, monkeypatch, stand_ins, local_zone):
    """A folder with the seven links stored, stand-in websites, the computer in UTC, and a clock the test moves."""
    local_zone("UTC")
    state = {"now": NOON}
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(canarytokens, "TOKEN_HOSTS", (HOST,))
    monkeypatch.setattr(runner, "Capture", NoCapture)
    monkeypatch.setattr(db, "utc_now", lambda: db.utc_text(state["now"]))
    (tmp_path / "data").mkdir()
    write_setup(tmp_path / "data")

    def move_to(moment):
        state["now"] = moment

    return move_to


def on(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=timezone.utc)


def self_test_mail(tmp_path, when):
    return save(tmp_path / "data" / "alerts" / f"self-test-{when:%d-%H%M}.eml", alert_mail(when=when))


def test_the_commands_send_on_the_day_of_the_self_test_and_refuse_on_the_next_day(tmp_path, clock, stand_ins, capsys):
    clock(on(3, 12))
    assert canarytokens.main(["store"]) == 0
    clock(on(3, 12, 8))
    assert canarytokens.main(["self-test", self_test_mail(tmp_path, on(3, 12, 7))]) == 0
    capsys.readouterr()

    clock(on(3, 23, 59))
    assert runner.main(["--plan"]) == 0
    assert runner.main(["--send-bait", "deepai"]) == 0  # the same day, one minute before it ends
    same_day_output = capsys.readouterr().out
    clock(on(4, 0, 0))
    codes = [runner.main(arguments) for arguments in (["--plan"], ["--send-bait", "toolbaz"], ["--send-bait", "all"])]
    next_day_output = capsys.readouterr().out
    clock(on(9, 12))
    assert runner.main(["--send-bait", "all"]) == 1

    assert "deepai: run 1, sent" in same_day_output
    assert codes == [1, 1, 1]
    refusal = "Nothing can be sent: the self-test alarm is from 2026-12-03T12:07:00.000Z (UTC), and that is not today: it is now 2026-12-04T00:00:00.000Z (UTC)"
    assert next_day_output.count(refusal) == 3
    assert stand_ins.opened == ["deepai"] and list(stand_ins.received) == ["deepai"]  # nothing was opened after midnight
    conn = db.connect(tmp_path / "data" / "canarychat.sqlite")
    assert conn.execute("SELECT (SELECT count(*) FROM run), (SELECT count(*) FROM message)").fetchone()[:] == (1, 1)
    conn.close()
    assert "madeup" not in next_day_output and HOST not in next_day_output


def test_when_the_day_turns_between_two_websites_the_later_ones_get_nothing(tmp_path, clock, stand_ins, monkeypatch, capsys):
    """One command for all five, started ten minutes before midnight. The second website takes until after midnight."""
    clock(on(3, 23, 40))
    assert canarytokens.main(["store"]) == 0
    clock(on(3, 23, 46))
    assert canarytokens.main(["self-test", self_test_mail(tmp_path, on(3, 23, 45))]) == 0
    clock(on(3, 23, 50))

    def close_and_let_the_time_pass(adapter):
        if adapter.site == "toolbaz":
            clock(on(4, 0, 1))

    monkeypatch.setattr(FakeSite, "close", close_and_let_the_time_pass)
    capsys.readouterr()

    assert runner.main(["--send-bait", "all"]) == 1

    output = capsys.readouterr().out
    assert output.count(", sent") == 2 and stand_ins.opened == ["deepai", "toolbaz"]
    for site in ("aichatting", "chatai", "iask"):
        assert f"{site}: nothing sent (the self-test alarm is from 2026-12-03T23:45:00.000Z (UTC), and that is not today" in output
    conn = db.connect(tmp_path / "data" / "canarychat.sqlite")
    assert conn.execute("SELECT count(*) FROM message").fetchone()[0] == 2
    conn.close()


def test_an_alert_that_is_recorded_a_day_late_is_kept_but_allows_nothing(tmp_path, clock, stand_ins, capsys):
    """The link was opened in time, yesterday. Its email is recorded today: a true record, and an expired self-test."""
    clock(on(3, 12))
    assert canarytokens.main(["store"]) == 0
    mail = self_test_mail(tmp_path, on(3, 12, 7))
    clock(on(4, 9))
    capsys.readouterr()

    assert canarytokens.main(["self-test", mail]) == 1
    first = capsys.readouterr().out
    assert canarytokens.main(["self-test", mail]) == 1
    again = capsys.readouterr().out
    assert runner.main(["--send-bait", "all"]) == 1
    sending = capsys.readouterr().out

    assert "Recorded as event 1: the self-test link (bait 7) was opened at 2026-12-03T12:07:00.000Z (UTC)." in first
    assert "Receiver self-test of 2026-12-03: passed." in first
    expired = "It does not allow sending bait now: the self-test alarm is from 2026-12-03T12:07:00.000Z (UTC), and that is not today: it is now 2026-12-04T09:00:00.000Z (UTC)"
    assert expired in first and expired in again and "Already recorded as event 1" in again
    assert "Nothing can be sent: the self-test alarm is from 2026-12-03T12:07:00.000Z (UTC)" in sending
    assert stand_ins.opened == []
    for output in (first, again, sending):
        assert "madeup" not in output and HOST not in output


def test_an_alert_from_after_the_45_minutes_never_allows_sending_whatever_the_day(tmp_path, clock, stand_ins, capsys):
    clock(on(3, 12))
    assert canarytokens.main(["store"]) == 0
    clock(on(3, 13))
    capsys.readouterr()

    assert canarytokens.main(["self-test", self_test_mail(tmp_path, on(3, 12, 50))]) == 1
    assert "It does not count as the self-test" in capsys.readouterr().out
    assert runner.main(["--send-bait", "all"]) == 1

    assert "Nothing can be sent: the alarm of the self-test link is not recorded" in capsys.readouterr().out
    assert stand_ins.opened == []


# The time an alert names. Its day decides, so the zone it is given in must not be read wrongly.


def alert_at(day, time_of_day):
    return alert_text().replace("2026/12/03", day).replace("12:07 UTC", time_of_day).encode()


@pytest.mark.parametrize("day, time_of_day, moment", [
    ("2026/12/03", "12:07 UTC", "2026-12-03T12:07:00.000Z"),
    ("2026/12/03", "12:07", "2026-12-03T12:07:00.000Z"),
    ("2026/12/03", "12:07 (UTC)", "2026-12-03T12:07:00.000Z"),
    ("2026/12/03", "12:07 GMT", "2026-12-03T12:07:00.000Z"),
    ("2026/12/03", "12:07:45 UTC", "2026-12-03T12:07:00.000Z"),
    ("2026/12/03", "17:37 +05:30", "2026-12-03T12:07:00.000Z"),
    ("2026/12/03", "17:37 UTC+5:30", "2026-12-03T12:07:00.000Z"),
    ("2026/12/03", "04:07 -0800", "2026-12-03T12:07:00.000Z"),
    ("2026/12/04", "01:37 +05:30", "2026-12-03T20:07:00.000Z"),  # the day before, in UTC
    ("2026/12/03", "20:07 -08:00", "2026-12-04T04:07:00.000Z"),  # the day after, in UTC
    ("2026/12/03", "12:07 PM UTC", "2026-12-03T12:07:00.000Z"),
    ("2026/12/03", "12:07 AM UTC", "2026-12-03T00:07:00.000Z"),
    ("2026/12/03", "5:37 pm +05:30", "2026-12-03T12:07:00.000Z"),
    ("2026/12/03", "11:59 p.m.", "2026-12-03T23:59:00.000Z"),
])
def test_the_time_of_an_alert_is_read_in_the_zone_it_names(day, time_of_day, moment):
    assert read_alert(alert_at(day, time_of_day)).occurred_at == moment


@pytest.mark.parametrize("time_of_day, reason", [
    ("12:07 IST", "names a time zone that is neither UTC nor an offset"),  # India, Ireland or Israel
    ("12:07 PST", "names a time zone that is neither UTC nor an offset"),
    ("12:07 local time", "names a time zone that is neither UTC nor an offset"),
    ("12:07 +25:00", "names a time zone that is neither UTC nor an offset"),
    ("13:07 PM UTC", "the date and time in the alert cannot be read"),
    ("0:07 AM UTC", "the date and time in the alert cannot be read"),
    ("25:07 UTC", "the date and time in the alert cannot be read"),
    ("noon", "the date and time in the alert cannot be read"),
])
def test_a_time_whose_day_cannot_be_told_is_refused_not_guessed(time_of_day, reason):
    with pytest.raises(AlertError, match=reason):
        read_alert(alert_at("2026/12/03", time_of_day))


def test_the_zone_of_an_alert_decides_whether_it_is_the_self_test(tmp_path, conn, local_zone):
    """The links were stored at 12:00 UTC. "12:07" in India is 06:37 UTC, hours before that; "17:37" in India is 12:07 UTC."""
    local_zone("UTC")
    entries = load(write_setup(tmp_path), hosts=[HOST])
    store(conn, entries, created_at=at())

    with pytest.raises(AlertError, match="before this self-test link was stored"):
        record_self_test(conn, alert_at("2026/12/03", "12:07 +05:30"), entries, now=at(10))
    done = record_self_test(conn, alert_at("2026/12/03", "17:37 +05:30"), entries, now=at(10))

    assert done.counted and done.occurred_at == ALARM
    assert sending_blockers(conn, entries, now=at(10)) == []
    assert len(sending_blockers(conn, entries, now="2026-12-04T00:00:00.000Z")) == 1
