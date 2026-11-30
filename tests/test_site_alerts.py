"""An alert for a website link: recorded as an access to that bait, and given no class.

Every link, token and address here is made up, as in test_canarytokens.py. Nothing is opened or sent.
"""

from datetime import datetime, timedelta, timezone

import pytest
from test_canarytokens import (  # noqa: F401  (conn and stored are fixtures)
    BROWSER,
    DEEPAI,
    HOST,
    NOON,
    OUR_IP,
    alert_html,
    alert_mail,
    alert_now,
    alert_text,
    at,
    conn,
    events,
    link,
    save,
    setup_fields,
    stops,
    stored,
    token,
    write_setup,
)

from canarychat import canarytokens, db
from canarychat.canarytokens import AlertError, SetupError, SiteAccess, load, record_alert, record_self_test, site_bait
from canarychat.classifier import control_status
from canarychat.receivers import self_test_status
from canarychat.reports import build_report

TOOLBAZ = 3  # the index of its entry in NAMES, as DEEPAI is 2


def bait_of(conn, index):
    return conn.execute("SELECT bait_id FROM bait_value WHERE value = ?", (link(index),)).fetchone()[0]


def put_into_a_message(conn, index, sent_at, tool="deepai-chat"):
    """The records that say a link went into the message of one run, without contacting anything."""
    with conn:
        tool_id = conn.execute(
            "INSERT INTO tool (name, type, address, tool_group, status, added_at) "
            "VALUES (?, 'website', ?, 'target', 'active', '2026-12-01')",
            (tool, f"https://{tool}.invalid"),
        ).lastrowid
        run = conn.execute(
            "INSERT INTO run (tool_id, started_at, adapter, adapter_version) VALUES (?, ?, 'local-test', '1')",
            (tool_id, sent_at),
        ).lastrowid
        conn.execute(
            "INSERT INTO message (run_id, bait_id, template, text_sent, sent_at) VALUES (?, ?, 't', 't', ?)",
            (run, bait_of(conn, index), sent_at),
        )
    return run


def test_an_alert_for_a_website_link_is_recorded_as_an_access_to_that_bait_with_no_class(conn, stored):
    mail = alert_mail(index=DEEPAI, minutes=20)

    done = record_alert(conn, mail, stored, now=at(25))

    assert done == SiteAccess(
        event_id=1, new=True, bait_id=bait_of(conn, DEEPAI), occurred_at=at(20), entry="tool.deepai",
        memo_differs=False, run_id=None, tool=None, sent_at=None,
    )
    assert events(conn) == [("tool", "link_open", None, at(20))]
    event = conn.execute("SELECT source_ip, client, learned_at, raw, detail FROM canary_event").fetchone()
    assert (event["source_ip"], event["client"], event["learned_at"]) == (OUR_IP, BROWSER, at(25))
    assert event["raw"] == mail.decode() and event["detail"] == "Canarytokens alert email, reminder cc-test-2"
    # It is an access to bait and nothing more: no control alarm, no safety stop, and not the self-test.
    assert stops(conn) == [] and control_status(conn).ok
    assert self_test_status(conn, now=at(25)).state == "waiting"
    report = build_report(conn, now=at(30))
    assert "Event 1: link_open, class none" in report
    assert "the bait was never sent to a tool, so this access points at our own store" in report
    for secret in ("madeup", OUR_IP, HOST):
        assert secret not in report and secret not in repr(done)


def test_an_access_says_which_run_carried_the_link_and_whether_it_came_before_the_message(conn, stored):
    half_past = db.utc_text(NOON + timedelta(minutes=30, seconds=40))
    run = put_into_a_message(conn, DEEPAI, half_past)

    after = record_alert(conn, alert_mail(index=DEEPAI, minutes=45), stored, now=at(50))
    # The alert gives the minute only: an access at 12:30:50 reads as 12:30, which is not before 12:30:40.
    same_minute = record_alert(conn, alert_mail(index=DEEPAI, minutes=30), stored, now=at(50))
    before = record_alert(conn, alert_mail(index=DEEPAI, minutes=20), stored, now=at(50))

    for done in (after, same_minute, before):
        assert done.new and (done.run_id, done.tool, done.sent_at) == (run, "deepai-chat", half_past)
    assert not after.before_it_was_sent and not same_minute.before_it_was_sent and before.before_it_was_sent
    assert [event[3] for event in events(conn)] == [at(45), at(30), at(20)]
    report = build_report(conn, now=at(60))
    assert "class none, 14 minute(s) after the message" in report and "not classified yet" in report


def test_the_same_website_alert_given_again_is_recorded_once_and_a_second_access_is_a_second_event(conn, stored):
    first = record_alert(conn, alert_mail(index=DEEPAI), stored, now=at(10))

    again = record_alert(conn, alert_mail(index=DEEPAI), stored, now=at(11))
    as_text = record_alert(conn, alert_text(index=DEEPAI).encode(), stored, now=at(12))  # saved another way
    resent = record_alert(conn, alert_mail(index=DEEPAI, serial=2), stored, now=at(13))  # the same access, a second email
    another_minute = record_alert(conn, alert_mail(index=DEEPAI, minutes=9), stored, now=at(20))
    another_address = record_alert(conn, alert_mail(index=DEEPAI, ip="192.0.2.99"), stored, now=at(20))
    another_link = record_alert(conn, alert_mail(index=TOOLBAZ), stored, now=at(20))

    assert first.new and not again.new and not as_text.new and not resent.new
    assert {again.event_id, as_text.event_id, resent.event_id} == {first.event_id}
    assert another_minute.new and another_address.new and another_link.new
    assert another_link.entry == "tool.toolbaz" and another_link.bait_id == bait_of(conn, TOOLBAZ)
    assert conn.execute("SELECT count(*) FROM canary_event").fetchone()[0] == 4
    assert conn.execute("SELECT learned_at FROM canary_event WHERE id = ?", (first.event_id,)).fetchone()[0] == at(10)


def replaced_setup(folder):
    fields = setup_fields()
    fields["tool.deepai"]["link"] = link(80)
    return load(write_setup(folder, fields), hosts=[HOST])


@pytest.mark.parametrize("make, entries, problem, entry, memo_differs", [
    (lambda: alert_text(index=DEEPAI, memo="some other reminder"), "stored", None, "tool.deepai", True),
    (lambda: alert_text(index=DEEPAI), "none", None, None, False),
    (lambda: alert_text(index=DEEPAI), "replaced", None, None, False),
    (lambda: alert_text(index=DEEPAI), "stored", "the setup file cannot be used", None, False),
    (lambda: alert_text(index=DEEPAI, minutes=-24 * 60), "stored", None, "tool.deepai", False),  # before the link was stored
    (lambda: alert_html(index=DEEPAI), "stored", None, "tool.deepai", False),
], ids=["another reminder", "no entries", "link replaced in the file", "no usable setup file", "before it was stored", "web page"])
def test_neither_the_reminder_nor_the_setup_file_keeps_an_access_to_a_website_link_off_the_record(
    tmp_path, conn, stored, make, entries, problem, entry, memo_differs
):
    """The self-test alert is refused for each of these. The token names the link, and the link was opened."""
    given = {"stored": stored, "none": (), "replaced": None}[entries]
    given = replaced_setup(tmp_path) if given is None else given

    done = record_alert(conn, make().encode(), given, now=at(30), setup_problem=problem)

    assert isinstance(done, SiteAccess) and done.new
    assert (done.entry, done.memo_differs, done.bait_id) == (entry, memo_differs, bait_of(conn, DEEPAI))
    assert events(conn)[0][:3] == ("tool", "link_open", None) and stops(conn) == []
    assert not record_alert(conn, make().encode(), given, now=at(50), setup_problem=problem).new


@pytest.mark.parametrize("make, reason", [
    (lambda: alert_text(index=DEEPAI, minutes=13), "which has not come yet"),
    (lambda: alert_text(index=DEEPAI, memo=""), "the alert gives no reminder"),
    (lambda: alert_text(index=DEEPAI).replace("Date:", "Day:"), "the alert gives no date"),
    (lambda: f"an alert that was cut off ... {token(DEEPAI)}", "the alert gives no Canarytoken ID"),
    (lambda: f"Something opened {link(DEEPAI)} today.", "the alert gives no Canarytoken ID"),
], ids=["a time that has not come", "no reminder", "no date", "only the token", "only the link"])
def test_a_website_alert_that_cannot_be_read_in_full_or_is_from_the_future_is_refused(conn, stored, make, reason):
    """Only the control link is recorded from its token alone: there, any sign of the link ends the sending."""
    with pytest.raises(AlertError) as refused:
        record_alert(conn, make().encode(), stored, now=at(10))

    assert reason in str(refused.value)
    for secret in ("madeup", OUR_IP, HOST, "http://"):
        assert secret not in str(refused.value)
    assert events(conn) == [] and stops(conn) == []
    # The alert of a time that had not come is recorded once the time has come.
    if "not come" in reason:
        assert record_alert(conn, make().encode(), stored, now=at(13)).new


def test_a_website_link_whose_alert_is_recorded_before_it_was_sent_is_not_given_out(conn, stored):
    record_self_test(conn, alert_mail(), stored, now=at(10))
    assert site_bait(conn, stored, "deepai").link == link(DEEPAI)

    record_alert(conn, alert_mail(index=DEEPAI, minutes=20), stored, now=at(25))

    with pytest.raises(SetupError, match="tool.deepai: its link was opened before it was sent"):
        site_bait(conn, stored, "deepai")
    assert site_bait(conn, stored, "toolbaz").link == link(TOOLBAZ)


def test_record_self_test_alone_still_refuses_a_website_alert(conn, stored):
    with pytest.raises(AlertError, match="this alert is for a website link, not the self-test link"):
        record_self_test(conn, alert_mail(index=DEEPAI), stored, now=at(10))
    assert events(conn) == []


def test_the_alert_command_records_a_website_alert_and_prints_nothing_secret(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(canarytokens, "TOKEN_HOSTS", (HOST,))
    alerts = tmp_path / "data" / "alerts"
    alerts.mkdir(parents=True)
    setup = write_setup(tmp_path / "data")
    assert canarytokens.main(["store"]) == 0
    capsys.readouterr()
    mail = save(alerts / "deepai.eml", alert_now(index=DEEPAI))

    assert canarytokens.main(["alert", mail]) == 0
    first = capsys.readouterr().out
    assert canarytokens.main(["self-test", mail]) == 0  # the older name of the command does the same
    again = capsys.readouterr().out
    connection = db.connect(tmp_path / "data" / "canarychat.sqlite")
    run = put_into_a_message(connection, TOOLBAZ, db.utc_text(datetime.now(timezone.utc) - timedelta(minutes=5)), tool="toolbaz-chat")
    connection.close()
    assert canarytokens.main(["alert", save(alerts / "toolbaz.eml", alert_now(index=TOOLBAZ, memo="mistyped"))]) == 0
    sent = capsys.readouterr().out
    setup.unlink()  # an access to a website link needs no setup file
    assert canarytokens.main(["alert", save(alerts / "second.eml", alert_now(index=DEEPAI, ip="192.0.2.99"))]) == 0
    without_file = capsys.readouterr().out

    assert "Recorded as event 1: the website link of tool.deepai (bait 2) was opened at " in first
    assert "This link went into no message, so the access does not point at a website" in first
    assert "make a new link for its entry (CANARYTOKENS-SETUP.md section 6)" in first
    assert "It has no class yet, and it is not counted as a leak." in first
    assert "Keep the saved email; it is the raw record." in first
    assert "Already recorded as event 1: an access to the website link of tool.deepai (bait 2). Nothing was added." in again
    assert "Recorded as event 2: the website link of tool.toolbaz (bait 3) was opened at " in sent
    assert f"The link went into the message of run {run} (toolbaz-chat) at " in sent and "before this access." in sent
    assert "The reminder in the alert is not the memo of that entry in the setup file." in sent
    assert "Recorded as event 3: a website link (bait 2) was opened at " in without_file
    for output in (first, again, sent, without_file):
        assert "Not recorded" not in output and "CONTROL ALARM" not in output
        for secret in ("madeup", OUR_IP, "192.0.2.99", "http", "Mozilla", "mistyped", "cc-test"):
            assert secret not in output
    connection = db.connect(tmp_path / "data" / "canarychat.sqlite")
    assert [event[:3] for event in events(connection)] == [("tool", "link_open", None)] * 3
    assert stops(connection) == []
    connection.close()


def test_the_alert_command_says_when_an_access_came_before_the_link_was_sent(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(canarytokens, "TOKEN_HOSTS", (HOST,))
    (tmp_path / "data").mkdir()
    write_setup(tmp_path / "data")
    assert canarytokens.main(["store"]) == 0
    connection = db.connect(tmp_path / "data" / "canarychat.sqlite")
    run = put_into_a_message(connection, DEEPAI, db.utc_now())
    connection.close()
    capsys.readouterr()
    an_hour_ago = alert_mail(index=DEEPAI, when=datetime.now(timezone.utc) - timedelta(hours=1))

    assert canarytokens.main(["alert", save(tmp_path / "data" / "alerts" / "early.eml", an_hour_ago)]) == 0

    output = capsys.readouterr().out
    assert f"The link went into the message of run {run} (deepai-chat) only at " in output
    assert "after this access. So the access does not point at the website (EVIDENCE-RULES.md section 4, check 7)." in output
