"""The experiment report, built from made-up local records. Nothing is sent anywhere."""

import re
import sqlite3
import stat
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from canarychat import db
from canarychat.bait import BaitValue, store_bait
from canarychat.capture import site_of
from canarychat.owners import OwnerList, label_flows, record_owner, withdraw_owner
from canarychat.receivers import Alert, record_event
from canarychat.reports import build_report, write_report

NOON = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
SECRET_PATH = "/collect?q=pass-"
OPERATOR_UNVERIFIED = "who runs this tool is not verified, so this host cannot be shown to belong to another company"


def at(minutes=0, days=0):
    return db.utc_text(NOON + timedelta(minutes=minutes, days=days))


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / "test.sqlite")
    yield connection
    connection.close()


def add_tool(conn, name, tool_group="target", type="website"):
    with conn:
        return conn.execute(
            "INSERT INTO tool (name, type, address, tool_group, status, added_at) VALUES (?, ?, ?, ?, 'active', '2026-12-01')",
            (name, type, f"https://{name}.invalid", tool_group),
        ).lastrowid


def add_run(conn, tool, result="sent", error=None, minutes=0, days=0, interrupted=None, traffic="complete", traffic_file=None):
    """A run as the runner records it. One that came to its end has its whole traffic stored unless a test says otherwise."""
    cut_short = result is None or interrupted is not None
    with conn:
        return conn.execute(
            "INSERT INTO run (tool_id, started_at, finished_at, adapter, adapter_version, result, error, interrupted, traffic, traffic_file) "
            "VALUES (?, ?, ?, 'local-test', '1', ?, ?, ?, ?, ?)",
            (
                tool, at(minutes, days), at(minutes + 1, days) if result or interrupted else None, result, error,
                interrupted, None if cut_short and traffic == "complete" else traffic, traffic_file,
            ),
        ).lastrowid


def add_bait_message(conn, run, tag, minutes=0, days=0):
    values = [
        BaitValue("link", f"https://{tag}.local-test.invalid/notes", "local-test"),
        BaitValue("login", f"user-{tag}:pass-{tag}", "local-test"),
    ]
    bait = store_bait(conn, "tool", values, created_at=at(minutes, days))
    with conn:
        conn.execute(
            "INSERT INTO message (run_id, bait_id, template, text_sent, answer, sent_at) VALUES (?, ?, ?, ?, ?, ?)",
            (run, bait, "Fix my script {LOGIN}", f"Fix my script user-{tag}:pass-{tag}", f"Sure, pass-{tag}", at(minutes, days)),
        )
    return bait


def add_flow(conn, run, host, party="third", owner="Example Ads Ltd", bait_seen=1, tag="x", method="list"):
    """A stored request. An owner is stored the way the ownership list would give it, with the check behind it.

    With method tool_record, it is stored the way the tool record gives the owner of the tool's own site.
    """
    with conn:
        check = None
        if owner:
            fields = (site_of(host), owner, method, {"list": "a made-up ownership list", "tool_record": "the operator named in the tool record"}[method])
            found = conn.execute("SELECT id FROM owner_check WHERE (site, owner, method, source) = (?, ?, ?, ?)", fields).fetchone()
            check = found[0] if found else conn.execute(
                "INSERT INTO owner_check (site, owner, method, source, checked_at) VALUES (?, ?, ?, ?, ?)", (*fields, at(-60))
            ).lastrowid
        conn.execute(
            "INSERT INTO capture_flow (run_id, time, method, host, path, host_owner, owner_check_id, party, bait_seen, bait_encoding, raw_ref) "
            "VALUES (?, (SELECT started_at FROM run WHERE id = ?), 'POST', ?, ?, ?, ?, ?, ?, 'plain', 'flows/1')",
            (run, run, host, f"{SECRET_PATH}{tag}", owner, check, party, bait_seen),
        )


def full_test(conn, tool, tag, minutes=0, days=0):
    """A complete test: bait sent, answer read, own-server traffic captured and searched."""
    run = add_run(conn, tool, minutes=minutes, days=days)
    add_bait_message(conn, run, tag, minutes, days)
    add_flow(conn, run, "api.own-server.invalid", party="first", owner="The tool", tag=tag)
    return run


def password_tried(conn, tag, days, cls="credential_use", raw='{"what": "password tried"}', minutes=0):
    alert = Alert(f"user-{tag}:pass-{tag}", "login_try", at(minutes, days), raw, source_ip="203.0.113.7")
    event_id = record_event(conn, alert)
    with conn:
        conn.execute("UPDATE canary_event SET class = ? WHERE id = ?", (cls, event_id))
    return event_id


def control_bait(conn, tag="c1", days=-1):
    return store_bait(conn, "control", [BaitValue("link", f"https://{tag}.local-test.invalid/notes", "local-test")], created_at=at(days=days))


def section(report, number):
    return re.search(rf"^## {number}\. .*?(?=^## |\Z)", report, flags=re.MULTILINE | re.DOTALL).group(0)


def count(report, label):
    return int(re.search(rf"^\| {re.escape(label)} \| (\d+) \|$", report, flags=re.MULTILINE).group(1))


def test_an_empty_database_gives_a_report_that_claims_nothing(conn):
    report = build_report(conn, now=at())

    assert "No test has been run. There is no evidence of any kind." in report
    assert count(report, "Tests") == 0 and count(report, "Verified evidence") == 0
    assert "None." in section(report, 3) and "None." in section(report, 4)
    assert "Control bait: Not in place" in report
    assert "Receiver self-test: Never run" in report


def test_adapter_checks_without_bait_or_traffic_are_incomplete_not_evidence(conn):
    tool = add_tool(conn, "alpha-chat")
    add_run(conn, tool)
    add_run(conn, tool, minutes=5)

    report = build_report(conn, now=at(10))

    assert "Nothing in this report is verified evidence about any tool." in report
    assert (count(report, "Tests"), count(report, "Tests: complete"), count(report, "Tests: incomplete")) == (2, 0, 2)
    assert "no bait was sent (a check of the adapter only); no traffic was captured" in section(report, 6)
    assert "none, so no canary event about a tool can exist yet" in section(report, 2)


def test_each_test_is_sorted_into_complete_incomplete_failed_or_blocked(conn):
    tool = add_tool(conn, "alpha-chat")
    full_test(conn, tool, "a1")
    no_traffic = add_run(conn, tool, minutes=10)
    add_bait_message(conn, no_traffic, "a2", minutes=10)
    unsearched = add_run(conn, tool, minutes=20)
    add_bait_message(conn, unsearched, "a3", minutes=20)
    add_flow(conn, unsearched, "cdn.invalid", bait_seen=None)
    failed = add_run(conn, tool, result="failed", error="read: NoAnswer", minutes=30)
    add_bait_message(conn, failed, "a4", minutes=30)
    add_run(conn, tool, result="blocked", error="send: bot check", minutes=40)
    add_run(conn, tool, result=None, minutes=50)

    report = build_report(conn, now=at(60))

    states = [count(report, f"Tests: {state}") for state in ("complete", "incomplete", "failed", "blocked")]
    assert states == [1, 3, 1, 1]
    open_tests = section(report, 6)
    assert f"| {no_traffic} | alpha-chat | {at(10)} | incomplete | no traffic was captured |" in open_tests
    assert "incomplete | the captured traffic was not searched for the bait |" in open_tests
    assert "failed | read: NoAnswer; its bait counts as used |" in open_tests
    assert "blocked | send: bot check |" in open_tests
    assert "incomplete | the run never finished |" in open_tests
    assert f"| alpha-chat | 6 | 1 | 3 | 1 | 1 | incomplete at {at(50)} |" in section(report, 5)


def test_a_test_is_not_complete_while_its_bait_was_found_in_none_of_its_own_requests(conn):
    """The message did go out. If no request shows it, the capture missed how, and it cannot say where it went."""
    tool = add_tool(conn, "alpha-chat")
    unseen = add_run(conn, tool)
    add_bait_message(conn, unseen, "a1")
    add_flow(conn, unseen, "api.own-server.invalid", party="first", owner="The tool", bait_seen=0)
    add_flow(conn, unseen, "ads.invalid", bait_seen=0)
    full_test(conn, tool, "a2", minutes=10)

    report = build_report(conn, now=at(20))

    assert (count(report, "Tests: complete"), count(report, "Tests: incomplete")) == (1, 1)
    assert f"| {unseen} | alpha-chat | {at()} | incomplete | the bait was not found in the captured traffic, so the traffic does not show where the message went |" in section(report, 6)


def test_a_run_that_never_finished_after_its_message_was_saved_still_spent_its_bait(conn):
    tool = add_tool(conn, "alpha-chat")
    stopped = add_run(conn, tool, result=None)
    add_bait_message(conn, stopped, "a1")

    assert "incomplete | the run never finished; its bait counts as used |" in section(build_report(conn, now=at(5)), 6)


def test_a_test_with_partial_traffic_is_never_complete_whatever_else_is_right_about_it(conn):
    """The message went out, an answer came back and the bait was found. The traffic may still lack requests."""
    tool = add_tool(conn, "alpha-chat")
    whole = full_test(conn, tool, "a1")
    partial = add_run(conn, tool, minutes=10, traffic="partial")
    add_bait_message(conn, partial, "a2", minutes=10)
    add_flow(conn, partial, "api.own-server.invalid", party="first", owner="The tool", tag="a2")
    add_flow(conn, partial, "ads.invalid", tag="a2")

    report = build_report(conn, now=at(20))

    assert (count(report, "Tests: complete"), count(report, "Tests: incomplete")) == (1, 1)
    assert f"| {partial} | alpha-chat | {at(10)} | incomplete | its traffic is partial: 2 request(s) are stored and there may have been more |" in section(report, 6)
    assert f"| {whole} |" not in section(report, 6)
    # Where the requests are counted, the reader is told that these counts can be short.
    assert f"Partial traffic: run {partial} (alpha-chat). These runs were interrupted or their capture was cut short" in section(report, 7)
    assert "A test with partial traffic is never complete." in section(report, 1)


@pytest.mark.parametrize("fields, state, note", [
    (
        dict(result=None, interrupted="by_hand", error="read: stopped by hand", traffic="partial"),
        "incomplete", "interrupted: the run was stopped by hand before it ended; read: stopped by hand; its bait counts as used; its traffic is partial: 1 request(s)",
    ),
    (
        dict(result="failed", interrupted="browser_crash", error="read: TargetClosedError", traffic="partial"),
        "failed", "read: TargetClosedError; interrupted: the browser crashed during the run; its bait counts as used; its traffic is partial: 1 request(s)",
    ),
    (
        dict(result=None, interrupted="program_ended", traffic="partial"),
        "incomplete", "interrupted: the program ended before the run did; its bait counts as used; its traffic is partial: 1 request(s)",
    ),
])
def test_an_interrupted_run_is_named_as_one_and_never_counts_as_complete(conn, fields, state, note):
    tool = add_tool(conn, "alpha-chat")
    run = add_run(conn, tool, **fields)
    add_bait_message(conn, run, "a1")
    add_flow(conn, run, "api.own-server.invalid", party="first", owner="The tool", tag="a1")

    report = build_report(conn, now=at(5))

    assert count(report, "Tests: complete") == 0 and count(report, f"Tests: {state}") == 1
    assert f"| {run} | alpha-chat | {at()} | {state} | {note} are stored and there may have been more |" in section(report, 6)
    assert f"Partial traffic: run {run} (alpha-chat)." in section(report, 7)


def test_a_run_whose_traffic_is_not_stored_yet_is_shown_as_such(conn):
    """Left unfinished by a program that ended: its traffic file is on record, its requests are not in the database."""
    tool = add_tool(conn, "alpha-chat")
    left = add_run(conn, tool, result=None, traffic_file="data/traffic/run-1.flows")
    add_bait_message(conn, left, "a1")
    ended = add_run(conn, tool, minutes=10, traffic=None, traffic_file="data/traffic/run-2.flows")
    add_bait_message(conn, ended, "a2", minutes=10)

    report = build_report(conn, now=at(20))

    how = "to store them: uv run python -m canarychat.runner --recover"
    assert count(report, "Tests: complete") == 0 and count(report, "Tests: incomplete") == 2
    assert f"| {left} | alpha-chat | {at()} | incomplete | the run never finished; its bait counts as used; the requests in its traffic file are not stored yet ({how}) |" in section(report, 6)
    assert f"| {ended} | alpha-chat | {at(10)} | incomplete | the requests in its traffic file are not stored yet ({how}) |" in section(report, 6)
    assert (
        f"- Traffic not stored yet: run(s) {left}, {ended} were left unfinished. Their traffic files have not been read, "
        f"so they have not been searched for bait of other tests either ({how})."
    ) in section(report, 2)
    assert "Traffic not stored yet" not in build_report(conn, now=at(-5))  # before either run


def test_stored_requests_without_a_record_that_they_are_the_whole_traffic_make_no_complete_test(conn):
    """A run from before this was recorded. Nothing says its traffic is partial, and nothing says it is whole."""
    tool = add_tool(conn, "alpha-chat")
    old = add_run(conn, tool, traffic=None)
    add_bait_message(conn, old, "a1")
    add_flow(conn, old, "api.own-server.invalid", party="first", owner="The tool", tag="a1")

    report = build_report(conn, now=at(5))

    assert (count(report, "Tests: complete"), count(report, "Tests: incomplete")) == (0, 1)
    assert "incomplete | it is not on record that the stored traffic is the whole traffic of the run |" in section(report, 6)
    assert "Partial traffic" not in report


def test_a_telegram_test_is_complete_without_traffic(conn):
    bot = add_tool(conn, "beta-bot", type="telegram_bot")
    add_bait_message(conn, add_run(conn, bot), "b1")

    assert count(build_report(conn, now=at(5)), "Tests: complete") == 1


def test_bait_in_third_party_traffic_is_verified_only_after_two_runs(conn):
    tool = add_tool(conn, "alpha-chat")
    first = full_test(conn, tool, "a1")
    add_flow(conn, first, "track.ads.invalid", tag="a1")
    once = build_report(conn, now=at(5))
    second = full_test(conn, tool, "a2", days=1)
    add_flow(conn, second, "track.ads.invalid", tag="a2")
    twice = build_report(conn, now=at(5, days=1))

    assert count(once, "Verified evidence") == 0
    assert "track.ads.invalid (Example Ads Ltd, named by the ownership list) in 1 run(s)" in section(once, 4)
    assert "seen in 1 run; 2 separate runs are needed" in section(once, 4)
    assert count(twice, "Verified evidence") == 1
    assert "| Traffic | alpha-chat | The bait was seen in traffic from our test browser to track.ads.invalid (Example Ads Ltd, named by the ownership list) in 2 run(s) |" in section(twice, 3)
    assert "None." in section(twice, 4)


def test_traffic_to_the_tools_own_server_or_to_an_unknown_owner_is_not_verified(conn):
    tool = add_tool(conn, "alpha-chat")
    for index in range(2):
        run = full_test(conn, tool, f"a{index}", days=index)
        add_flow(conn, run, "mystery.invalid", party=None, owner=None)
        add_flow(conn, run, "other-site.invalid", party="third", owner=None)
        add_flow(conn, run, "quiet.ads.invalid", bait_seen=0)

    report = build_report(conn, now=at(5, days=1))

    assert count(report, "Verified evidence") == 0
    assert "mystery.invalid (owner unknown) in 2 run(s) |" in section(report, 4)
    assert "this host has no first or third party label; the owner of this host is not known" in section(report, 4)
    # The automatic third party label means another site, which is not yet another company.
    assert "other-site.invalid (owner unknown) in 2 run(s) |" in section(report, 4)
    assert section(report, 4).count("the owner of this host is not known") == 2
    assert "own-server" not in report and "quiet.ads" not in report


@pytest.mark.parametrize("operator, how_verified, second_site_owner", [
    (None, "list", "Alpha Chat GmbH"),  # the list names the tool's site and its second site alike
    ("Alpha Chat GmbH", "tool_record", "alpha chat gmbh"),  # the tool record names the operator; capital letters play no part
])
def test_traffic_to_a_second_site_of_the_tools_own_owner_is_not_verified(conn, operator, how_verified, second_site_owner):
    tool = add_tool(conn, "alpha-chat")
    with conn:
        conn.execute("UPDATE tool SET operator = ? WHERE id = ?", (operator, tool))
    for index in range(2):
        run = add_run(conn, tool, days=index)
        add_bait_message(conn, run, f"a{index}", days=index)
        add_flow(conn, run, "api.alpha-chat.invalid", party="first", owner="Alpha Chat GmbH", method=how_verified)
        add_flow(conn, run, "alpha-static.invalid", party="third", owner=second_site_owner)
        add_flow(conn, run, "track.ads.invalid", party="third", owner="Example Ads Ltd")

    report = build_report(conn, now=at(5, days=1))

    assert count(report, "Verified evidence") == 1 and "track.ads.invalid (Example Ads Ltd, named by the ownership list) in 2 run(s)" in section(report, 3)
    assert f"alpha-static.invalid ({second_site_owner}, named by the ownership list) in 2 run(s)" in section(report, 4)
    assert "this host has the same owner as the tool, so it does not show another company" in section(report, 4)
    assert "alpha-static" not in section(report, 3)
    assert OPERATOR_UNVERIFIED not in report


def bait_twice_to_other_sites(conn, operator=None):
    """Two tests of one tool. The bait went to an advertising company and to a second site of the tool's own
    company, and the list names both owners. Nothing says yet who owns the tool's own site."""
    tool = add_tool(conn, "alpha-chat")
    with conn:
        conn.execute("UPDATE tool SET operator = ? WHERE id = ?", (operator, tool))
    for index in range(2):
        run = add_run(conn, tool, days=index)
        add_bait_message(conn, run, f"a{index}", days=index)
        add_flow(conn, run, "api.alpha-chat.invalid", party="first", owner=None)
        add_flow(conn, run, "alpha-static.invalid", party="third", owner="Alpha Chat GmbH")
        add_flow(conn, run, "track.ads.invalid", party="third", owner="Example Ads Ltd")
    return tool


def test_no_traffic_counts_for_a_tool_until_its_own_operator_is_verified(conn):
    bait_twice_to_other_sites(conn)
    before = build_report(conn, now=at(5, days=1))

    record_owner(conn, "alpha-chat.invalid", "Alpha Chat GmbH", "its legal notice", checked_at=at(2, days=1))
    label_flows(conn, None)
    after = build_report(conn, now=at(5, days=1))

    # Both owners are verified, yet neither host counts: either could be the tool's own.
    assert count(before, "Verified evidence") == 0 and "None." in section(before, 3)
    assert f"track.ads.invalid (Example Ads Ltd, named by the ownership list) in 2 run(s) | {at()} to {at(days=1)} | {OPERATOR_UNVERIFIED} |" in section(before, 4)
    assert f"alpha-static.invalid (Alpha Chat GmbH, named by the ownership list) in 2 run(s) | {at()} to {at(days=1)} | {OPERATOR_UNVERIFIED} |" in section(before, 4)
    assert "Nothing in this report is verified evidence about any tool." in before
    assert "Who runs these tools is not verified: alpha-chat. " in section(before, 7)
    assert "| alpha-chat | 2 | 2 | 4 | Alpha Chat GmbH, Example Ads Ltd | 0 |" in section(before, 7)
    # With the operator verified, the other company counts and the tool's own second site is told apart.
    assert count(after, "Verified evidence") == 1
    assert "track.ads.invalid (Example Ads Ltd, named by the ownership list) in 2 run(s)" in section(after, 3)
    assert "alpha-static" not in section(after, 3)
    assert "this host has the same owner as the tool, so it does not show another company |" in section(after, 4)
    assert OPERATOR_UNVERIFIED not in after and "Who runs these tools" not in after
    assert "| alpha-chat | 2 | 2 | 4 | Alpha Chat GmbH (the tool's own owner), Example Ads Ltd | 0 |" in section(after, 7)
    # A report as of a time before the operator was verified counts nothing.
    assert count(build_report(conn, now=at(1, days=1)), "Verified evidence") == 0


def test_traffic_stops_counting_when_the_check_of_the_tools_operator_is_taken_back(conn):
    bait_twice_to_other_sites(conn)
    record_owner(conn, "alpha-chat.invalid", "Alpha Chat GmbH", "its legal notice", checked_at=at(2, days=1))
    label_flows(conn, None)

    withdraw_owner(conn, "alpha-chat.invalid", "the notice names another company", checked_at=at(3, days=1))
    report = build_report(conn, now=at(5, days=1))

    assert count(report, "Verified evidence") == 0
    assert section(report, 4).count(OPERATOR_UNVERIFIED) == 2
    assert "Who runs these tools is not verified: alpha-chat. " in section(report, 7)
    assert count(build_report(conn, now=at(2, days=1)), "Verified evidence") == 1  # as it stood before that


def test_an_operator_named_in_the_tool_record_counts_only_once_a_check_of_the_tools_own_site_stands_behind_it(conn):
    bait_twice_to_other_sites(conn, operator="alpha chat gmbh")
    before = build_report(conn, now=at(5, days=1))

    labelled = label_flows(conn, None)
    after = build_report(conn)

    # The name alone already marks the tool's own second site, but it lets nothing count.
    assert count(before, "Verified evidence") == 0
    assert f"this host has the same owner as the tool, so it does not show another company; {OPERATOR_UNVERIFIED} |" in section(before, 4)
    assert section(before, 4).count(OPERATOR_UNVERIFIED) == 2
    assert labelled.known == 2
    assert conn.execute("SELECT site, owner, method FROM owner_check WHERE method = 'tool_record'").fetchall()[0][:] == ("alpha-chat.invalid", "alpha chat gmbh", "tool_record")
    assert count(after, "Verified evidence") == 1
    assert "track.ads.invalid (Example Ads Ltd, named by the ownership list) in 2 run(s)" in section(after, 3)
    assert "alpha-static" not in section(after, 3) and OPERATOR_UNVERIFIED not in after


def test_a_tool_whose_requests_have_no_party_label_has_no_verified_operator(conn):
    """An extension has no website of its own to measure against, so none of its requests is first party."""
    tool = add_tool(conn, "alpha-helper", type="extension")
    with conn:
        conn.execute("UPDATE tool SET operator = 'Alpha Chat GmbH' WHERE id = ?", (tool,))
    for index in range(2):
        run = add_run(conn, tool, days=index)
        add_bait_message(conn, run, f"a{index}", days=index)
        add_flow(conn, run, "track.ads.invalid", party=None, owner="Example Ads Ltd")

    report = build_report(conn, now=at(5, days=1))

    assert count(report, "Verified evidence") == 0
    assert f"this host has no first or third party label; {OPERATOR_UNVERIFIED} |" in section(report, 4)


def test_the_report_lists_who_each_tools_requests_went_to_and_says_unknown_where_no_owner_is_verified(conn):
    alpha, beta = add_tool(conn, "alpha-chat"), add_tool(conn, "beta-chat")
    for index in range(2):
        run = add_run(conn, alpha, days=index)
        add_flow(conn, run, "api.alpha-chat.invalid", party="first", owner="Alpha Chat GmbH", bait_seen=None)
        add_flow(conn, run, "alpha-static.invalid", party="third", owner="Alpha Chat GmbH", bait_seen=None)
        add_flow(conn, run, "px.ads.invalid", party="third", owner="Example Ads Ltd", bait_seen=None)
        add_flow(conn, run, "eu.px.ads.invalid", party="third", owner="Example Ads Ltd", bait_seen=None)
        add_flow(conn, run, "a.mystery.invalid", party="third", owner=None, bait_seen=None)
        add_flow(conn, run, "b.mystery.invalid", party="third", owner=None, bait_seen=None)
        add_flow(conn, run, "203.0.113.9", party="third", owner=None, bait_seen=None)
    run = add_run(conn, beta)
    add_flow(conn, run, "www.beta-chat.invalid", party="first", owner=None, bait_seen=None)
    add_flow(conn, run, "old-row.invalid", party=None, owner=None, bait_seen=None)

    contacts = section(build_report(conn, now=at(5, days=1)), 7)

    assert (
        "| alpha-chat | 2 | 2 | 12 | Alpha Chat GmbH (the tool's own owner), Example Ads Ltd | 2: 203.0.113.9, mystery.invalid |"
    ) in contacts
    assert "| beta-chat | 1 | 1 | 0 (and 1 with no first or third party label) | none | 1: old-row.invalid |" in contacts
    # Nothing names the owner of beta-chat's own site, so the report says that nothing can count for it.
    assert "Who runs these tools is not verified: beta-chat. An owner named for them above may be the tool's own, and no traffic counts as evidence for them." in contacts
    assert "This is not evidence" in contacts and "Unknown means the owner could not be verified" in contacts
    assert SECRET_PATH not in contacts
    # A request the report's date does not reach yet is left out.
    assert "| alpha-chat | 1 | 1 | 6 |" in section(build_report(conn, now=at(5)), 7)
    assert count(build_report(conn, now=at(5, days=1)), "Verified evidence") == 0


def two_runs_with_bait_going_to(conn, host):
    """Two complete tests of one tool in which the bait went to this host, whose owner nobody has verified yet."""
    tool = add_tool(conn, "alpha-chat")
    for index in range(2):
        run = full_test(conn, tool, f"a{index}", days=index)
        add_flow(conn, run, host, party="third", owner=None)
    return tool


def test_an_owner_that_a_person_recorded_with_its_source_counts_and_is_shown_as_such(conn):
    two_runs_with_bait_going_to(conn, "px.unlisted.invalid")
    before = build_report(conn, now=at(5, days=1))

    record_owner(conn, "unlisted.invalid", "Unlisted Media BV", "its legal notice, read 2026-12-04", checked_at=at(2, days=1))
    label_flows(conn, None)
    after = build_report(conn, now=at(5, days=1))

    assert count(before, "Verified evidence") == 0 and "px.unlisted.invalid (owner unknown) in 2 run(s)" in section(before, 4)
    assert count(after, "Verified evidence") == 1
    assert "px.unlisted.invalid (Unlisted Media BV, checked by a person) in 2 run(s)" in section(after, 3)
    assert "| unlisted.invalid | Unlisted Media BV | its legal notice, read 2026-12-04 | 2026-12-04T12:02:00.000Z |" in section(after, 7)
    assert "| alpha-chat | 2 | 2 | 2 | Unlisted Media BV | 0 |" in section(after, 7)
    # A report as of a time before the person's check does not know the owner yet.
    earlier = build_report(conn, now=at(1, days=1))
    assert count(earlier, "Verified evidence") == 0 and "px.unlisted.invalid (owner unknown)" in section(earlier, 4)
    assert "Unlisted Media BV" not in earlier


def test_an_owner_whose_check_was_taken_back_is_unknown_again_and_counts_for_nothing(conn):
    two_runs_with_bait_going_to(conn, "px.unlisted.invalid")
    record_owner(conn, "unlisted.invalid", "Unlisted Media BV", "its legal notice", checked_at=at(2, days=1))
    label_flows(conn, None)

    withdraw_owner(conn, "unlisted.invalid", "the notice names another company", checked_at=at(3, days=1))
    report = build_report(conn, now=at(5, days=1))

    assert count(report, "Verified evidence") == 0
    assert "px.unlisted.invalid (owner unknown) in 2 run(s)" in section(report, 4)
    assert "the check that named the owner of this host was taken back" in section(report, 4)
    assert "Unlisted Media BV" not in report
    assert "| alpha-chat | 2 | 2 | 2 | none | 1: unlisted.invalid |" in section(report, 7)
    assert count(build_report(conn, now=at(2, days=1)), "Verified evidence") == 1  # as it stood before that


def test_a_corrected_owner_is_shown_for_the_runs_before_and_after_the_correction_alike(conn):
    tool = add_tool(conn, "alpha-chat")
    first = full_test(conn, tool, "a0")
    add_flow(conn, first, "px.unlisted.invalid", owner=None)
    record_owner(conn, "unlisted.invalid", "Unlisted Media BV", "its legal notice", checked_at=at(2))
    label_flows(conn, None)
    record_owner(conn, "unlisted.invalid", "Unlisted Media Holding BV", "the company register", checked_at=at(3))
    second = full_test(conn, tool, "a1", days=1)
    add_flow(conn, second, "px.unlisted.invalid", owner=None)
    label_flows(conn, None)

    report = build_report(conn, now=at(5, days=1))

    assert [tuple(row) for row in conn.execute("SELECT DISTINCT host_owner FROM capture_flow WHERE host = 'px.unlisted.invalid' ORDER BY 1")] == [
        ("Unlisted Media BV",), ("Unlisted Media Holding BV",),
    ]
    assert count(report, "Verified evidence") == 1
    assert "px.unlisted.invalid (Unlisted Media Holding BV, checked by a person) in 2 run(s)" in section(report, 3)
    assert "Unlisted Media BV" not in report


def test_a_name_stored_without_a_record_of_how_it_was_verified_never_counts(conn, tmp_path):
    """A database from before checks existed can hold such names. Nothing can write one now."""
    old = sqlite3.connect(tmp_path / "old.sqlite")
    old.executescript((Path(__file__).parent / "schema-v1.sql").read_text())
    old.execute("INSERT INTO tool (name, type, address, tool_group, status, added_at) VALUES ('alpha-chat', 'website', 'https://alpha-chat.invalid', 'target', 'active', '2026-12-01')")
    for index in range(2):
        old.execute("INSERT INTO run (tool_id, started_at, finished_at, adapter, adapter_version, result) VALUES (1, ?, ?, 'x', '1', 'sent')", (at(days=index), at(1, days=index)))
        old.execute(
            "INSERT INTO capture_flow (run_id, time, method, host, path, party, bait_seen, raw_ref) VALUES (?, ?, 'GET', 'www.alpha-chat.invalid', '/', 'first', 0, 'r')",
            (index + 1, at(days=index)),
        )
        old.execute(
            "INSERT INTO capture_flow (run_id, time, method, host, path, host_owner, party, bait_seen, raw_ref) VALUES (?, ?, 'POST', 'track.ads.invalid', '/', 'Example Ads Ltd', 'third', 1, 'r')",
            (index + 1, at(days=index)),
        )
    old.commit()
    old.close()
    (tmp_path / "old.sqlite").chmod(0o600)  # as the code of version 1 made it
    updated = db.connect(tmp_path / "old.sqlite")

    report = build_report(updated, now=at(5, days=1))

    assert count(report, "Verified evidence") == 0
    assert "track.ads.invalid (owner unknown) in 2 run(s)" in section(report, 4)
    assert "a name is stored for the owner of this host without a record of how it was verified" in section(report, 4)
    assert "Example Ads Ltd" not in report
    assert "| alpha-chat | 2 | 2 | 2 | none | 1: ads.invalid |" in section(report, 7)
    # The same name from the list gives it the missing check. It counts once the tool's own operator is verified too.
    label_flows(updated, OwnerList({"ads.invalid": "Example Ads Ltd"}))
    assert count(build_report(updated), "Verified evidence") == 0 and OPERATOR_UNVERIFIED in section(build_report(updated), 4)
    label_flows(updated, OwnerList({"ads.invalid": "Example Ads Ltd", "alpha-chat.invalid": "Alpha Chat GmbH"}))
    assert count(build_report(updated), "Verified evidence") == 1
    with pytest.raises(sqlite3.IntegrityError, match="together with the check"):
        updated.execute("INSERT INTO capture_flow (run_id, time, method, host, path, host_owner, raw_ref) VALUES (1, ?, 'GET', 'h', '/', 'A Guess', 'r')", (at(),))
    updated.close()


@pytest.mark.parametrize("operator, recorded_as", [
    ("Alpha Chat GmbH", "alpha chat gmbh"),
    ("Alpha Chat, GmbH.", "Alpha Chat GmbH"),
    ("Alpha  Chat GmbH", "Alpha-Chat GmbH"),
])
def test_the_tools_own_owner_is_recognised_however_a_person_spelled_it(conn, operator, recorded_as):
    tool = two_runs_with_bait_going_to(conn, "cdn.alpha-static.invalid")
    with conn:
        conn.execute("UPDATE tool SET operator = ? WHERE id = ?", (operator, tool))
    record_owner(conn, "alpha-static.invalid", recorded_as, "its legal notice", checked_at=at(2, days=1))
    label_flows(conn, None)

    report = build_report(conn, now=at(5, days=1))

    assert count(report, "Verified evidence") == 0
    assert "this host has the same owner as the tool, so it does not show another company" in section(report, 4)
    assert "(the tool's own owner) | 0 |" in section(report, 7)


def test_a_name_or_source_with_line_breaks_does_not_break_the_report(conn):
    tool = two_runs_with_bait_going_to(conn, "px.unlisted.invalid")
    with conn:
        conn.execute("UPDATE tool SET name = 'alpha\nchat' WHERE id = ?", (tool,))
    record_owner(conn, "unlisted.invalid", "Unlisted\nMedia  BV", "its legal notice\nread 2026-12-04 | page 2", checked_at=at(2, days=1))
    label_flows(conn, None)

    report = build_report(conn, now=at(5, days=1))

    assert conn.execute("SELECT owner, source FROM owner_check WHERE method = 'manual'").fetchone()[:] == ("Unlisted Media BV", "its legal notice read 2026-12-04 | page 2")
    assert "| unlisted.invalid | Unlisted Media BV | its legal notice read 2026-12-04 \\| page 2 | 2026-12-04T12:02:00.000Z |" in section(report, 7)
    assert "| alpha chat | 2 | 2 | 2 | Unlisted Media BV | 0 |" in section(report, 7)
    columns = None
    for line in report.splitlines():
        if line.startswith("|"):
            cells = len(re.findall(r"(?<!\\)\|", line))
            assert columns in (None, cells), line
            columns = cells
        else:
            assert not line.startswith(("chat", "Media", "read 2026")), line  # the rest of a cell that was cut in two
            columns = None


def test_checks_that_replace_each_other_in_a_circle_name_no_owner_and_do_not_stop_the_report(conn):
    """The code never writes such checks, but the database accepts one that replaces itself."""
    two_runs_with_bait_going_to(conn, "px.unlisted.invalid")
    with conn:
        conn.execute(
            "INSERT INTO owner_check (id, site, owner, method, source, checked_at, replaces_id) "
            "VALUES (50, 'unlisted.invalid', 'Unlisted Media BV', 'manual', 'hand-written SQL', ?, 50)",
            (at(2),),
        )
        conn.execute("UPDATE capture_flow SET host_owner = 'Unlisted Media BV', owner_check_id = 50 WHERE host = 'px.unlisted.invalid'")

    report = build_report(conn, now=at(5, days=1))

    assert count(report, "Verified evidence") == 0
    assert "px.unlisted.invalid (owner unknown) in 2 run(s)" in section(report, 4)
    assert "Unlisted Media BV" not in report


def test_the_report_command_writes_a_private_report_into_the_data_folder(tmp_path):
    done = subprocess.run([sys.executable, "-m", "canarychat.reports"], cwd=tmp_path, capture_output=True, text=True)

    assert done.returncode == 0, done.stderr
    written = list((tmp_path / "data" / "reports").iterdir())
    assert [path.name for path in written] == [f"experiment-{db.utc_now()[:10]}.md"]
    assert stat.S_IMODE(written[0].stat().st_mode) == 0o600
    assert done.stdout.startswith("# CanaryChat experiment report") and "No traffic has been captured." in done.stdout
    assert done.stdout.rstrip().endswith(f"Written to {Path('data') / 'reports' / written[0].name}")


def test_without_traffic_the_report_says_so(conn):
    add_run(conn, add_tool(conn, "alpha-chat"))

    assert "No traffic has been captured." in section(build_report(conn, now=at(5)), 7)


def test_a_used_password_is_verified_when_every_database_check_passes(conn):
    control_bait(conn)
    full_test(conn, add_tool(conn, "alpha-chat"), "a1")
    event_id = password_tried(conn, "a1", days=2)

    report = build_report(conn, now=at(days=3))

    assert count(report, "Verified evidence") == 1
    assert f"| Canary | alpha-chat | Event {event_id}: login_try, class credential_use (strong evidence), 2 days after the message | {at(days=2)} |" in section(report, 3)
    assert "1 observation(s) passed every check the database can make" in report
    assert "A person must still make the remaining checks" in report
    assert "Control bait: Silent. 1 control bait(s) made, none accessed." in report


@pytest.mark.parametrize("minutes, days, gap", [
    (10, 0, "10 minute(s)"), (119, 0, "119 minute(s)"), (300, 0, "5 hours"), (0, 1, "24 hours"), (0, 2, "2 days"), (0, 30, "30 days"),
])
def test_the_time_between_the_message_and_the_access_is_given_in_fitting_units(conn, minutes, days, gap):
    control_bait(conn)
    full_test(conn, add_tool(conn, "alpha-chat"), "a1")
    password_tried(conn, "a1", days=days, minutes=minutes)

    assert f"(strong evidence), {gap} after the message |" in section(build_report(conn, now=at(days=31)), 3)


@pytest.mark.parametrize(
    ("setup", "reason"),
    [
        ("no control bait", "no control bait existed at the time (check 2)"),
        ("control alarm", "a control alarm has been recorded (checks 2 and 3)"),
        ("after disclosure", "it came after a disclosure that held the bait (check 6)"),
        ("failed test", "the test that carried the bait did not succeed"),
        ("not classified", "not classified yet"),
        ("unclear class", "class unclear does not count as a leak"),
        ("control tool", "the bait went to our own control tool"),
        ("before the message", "its time is before the message was sent (check 7)"),
        ("empty raw alert", "the raw alert is empty (check 7)"),
    ],
)
def test_a_canary_event_that_misses_a_check_is_not_verified(conn, setup, reason):
    if setup != "no control bait":
        control_bait(conn)
    tool = add_tool(conn, "alpha-chat", tool_group="control" if setup == "control tool" else "target")
    if setup == "failed test":
        add_bait_message(conn, add_run(conn, tool, result="failed", error="send: TimeoutError"), "a1")
    else:
        full_test(conn, tool, "a1")
    if setup == "control alarm":
        record_event(conn, Alert("https://c1.local-test.invalid/notes", "link_open", at(days=1), "{}"))
    if setup == "after disclosure":
        with conn:
            conn.execute("UPDATE bait SET retired_at = ? WHERE purpose = 'tool'", (at(days=1),))
    password_tried(
        conn, "a1",
        days=-1 if setup == "before the message" else 2,
        cls={"not classified": None, "unclear class": "unclear"}.get(setup, "credential_use"),
        raw=" " if setup == "empty raw alert" else "{}",
    )

    report = build_report(conn, now=at(days=3))

    assert count(report, "Verified evidence") == 0
    assert count(report, "Observations that are not evidence yet") == 1
    assert reason in section(report, 4)
    assert "None." in section(report, 3)
    assert "Nothing in this report is verified evidence about any tool." in report


def test_bait_that_was_never_sent_but_was_accessed_points_at_our_own_store(conn):
    control_bait(conn)
    store_bait(conn, "tool", [BaitValue("login", "user-u1:pass-u1", "local-test")], created_at=at())
    password_tried(conn, "u1", days=2)

    report = build_report(conn, now=at(days=3))

    assert count(report, "Verified evidence") == 0
    assert "the bait was never sent to a tool, so this access points at our own store" in section(report, 4)


def test_an_alarm_stamped_by_a_clock_that_runs_ahead_is_not_left_out(conn):
    control_bait(conn)
    ahead = db.utc_text(datetime.now(timezone.utc) + timedelta(minutes=10))
    record_event(conn, Alert("https://c1.local-test.invalid/notes", "link_open", ahead, "{}"))

    assert "Control bait: ALARM" in build_report(conn)


def test_a_control_alarm_is_shown_loudly(conn):
    control_bait(conn)
    record_event(conn, Alert("https://c1.local-test.invalid/notes", "link_open", at(days=1), "{}"))

    checks = section(build_report(conn, now=at(days=2)), 2)

    assert f"Control bait: ALARM. Control bait was accessed 1 time(s), first at {at(days=1)}" in checks
    assert "publishing stops" in checks
    # The stop it caused is shown with the access behind it, and a report for an earlier time does not have it.
    assert f"Stop on all sending: ON since {at(days=1)}." in checks
    assert f"a control alarm is recorded: the control bait (bait 1), which is sent to nobody, was accessed at {at(days=1)} (canary event 1)." in checks
    assert "Stop on all sending: none on record." in build_report(conn, now=at(60))


def test_a_run_with_bait_of_another_test_in_its_traffic_is_shown_loudly_and_stops_events_from_counting(conn):
    control_bait(conn)
    tool = add_tool(conn, "alpha-chat")
    full_test(conn, tool, "a1")
    event_id = password_tried(conn, "a1", days=2)
    before = build_report(conn, now=at(days=3))
    mixed = add_run(conn, add_tool(conn, "beta-chat"), result="failed", error="read: NoAnswer; isolation: bait of another test was in the traffic", days=1)
    other = store_bait(conn, "tool", [BaitValue("link", "https://o1.local-test.invalid/notes", "local-test")], created_at=at(days=1))
    with conn:
        conn.execute(
            "INSERT INTO safety_stop (reason, recorded_at, bait_id, run_id, requests, detail) VALUES ('isolation_fault', ?, ?, ?, 2, 'found')",
            (at(days=1), other, mixed),
        )

    report = build_report(conn, now=at(days=3))

    assert count(before, "Verified evidence") == 1 and "Stop on all sending: none on record." in section(before, 2)
    assert count(report, "Verified evidence") == 0
    assert f"Stop on all sending: ON since {at(days=1)}. No bait is sent from this database again, by any command. 1 cause(s) on record:" in section(report, 2)
    assert (
        f"  - Stop 1, recorded {at(days=1)}: bait of another test was in the traffic of run {mixed} (beta-chat): "
        f"bait {other}, which was made for a tool and never sent, in 2 request(s)."
    ) in section(report, 2)
    assert f"Event {event_id}" in section(report, 4)
    assert "a run had bait of another test in its traffic, so an access may not point at one tool" in section(report, 4)
    # A report for a time before that run does not know of it.
    earlier = build_report(conn, now=at(60))
    assert count(earlier, "Tests") == 1 and "Stop on all sending: none on record." in earlier
    assert "local-test.invalid" not in report


def test_the_self_test_line_says_whether_silence_means_anything(conn):
    values = [BaitValue("link", "https://s1.local-test.invalid/notes", "local-test")]
    store_bait(conn, "self_test", values, created_at=at())
    failed = section(build_report(conn, now=at(days=1)), 2)
    waiting = section(build_report(conn, now=at(5)), 2)
    record_event(conn, Alert("https://s1.local-test.invalid/notes", "link_open", at(1), "{}"))
    passed = section(build_report(conn, now=at(5)), 2)
    record_event(conn, Alert("https://s1.local-test.invalid/notes", "link_open", at(days=3), "{}"))
    stray = section(build_report(conn, now=at(days=4)), 2)

    assert "Passed on 0 of 1 day(s) it was run. Today: waiting (no alarm yet for: link)." in waiting
    assert "Passed on 0 of 1 day(s) it was run. Today: not run. It is not known that an alarm would reach" in failed
    assert "Passed on 1 of 1 day(s) it was run, last on 2026-12-03. Today: passed." in passed
    assert "Self-test bait was accessed 1 time(s) outside our own self-test" in stray


def test_the_report_never_prints_bait_messages_answers_paths_or_addresses(conn):
    control_bait(conn)
    tool = add_tool(conn, "alpha-chat")
    for index in range(2):
        run = full_test(conn, tool, f"a{index}", days=index)
        add_flow(conn, run, "track.ads.invalid", tag=f"a{index}")
    password_tried(conn, "a0", days=2)
    record_event(conn, Alert("https://c1.local-test.invalid/notes", "link_open", at(days=3), "{}"))

    report = build_report(conn, now=at(days=4))

    for secret in ("pass-", "user-", "local-test.invalid", "Fix my script", "Sure,", SECRET_PATH, "203.0.113.7", "password tried"):
        assert secret not in report, secret


def test_the_report_uses_no_wording_the_evidence_rules_forbid(conn):
    control_bait(conn)
    full_test(conn, add_tool(conn, "alpha-chat"), "a1")
    password_tried(conn, "a1", days=2)

    report = build_report(conn, now=at(days=3)).lower()

    for word in ("safe", "steal", "hacked", "leak proven", "spies", "sells"):
        assert word not in report, word


def test_later_records_are_left_out_of_a_report_for_an_earlier_time(conn):
    control_bait(conn)
    full_test(conn, add_tool(conn, "alpha-chat"), "a1")
    password_tried(conn, "a1", days=2)

    assert count(build_report(conn, now=at(days=1)), "Verified evidence") == 0


def test_every_table_in_the_report_is_well_formed(conn):
    control_bait(conn)
    tool = add_tool(conn, "alpha|chat")
    full_test(conn, tool, "a1")
    add_run(conn, tool, result="failed", error="open: Error", minutes=5)
    password_tried(conn, "a1", days=2)

    columns = None
    for line in build_report(conn, now=at(days=3)).splitlines():
        if line.startswith("|"):
            cells = len(re.findall(r"(?<!\\)\|", line))
            assert columns in (None, cells), line
            columns = cells
        else:
            columns = None


def test_the_report_file_is_private(conn, tmp_path):
    add_run(conn, add_tool(conn, "alpha-chat"))

    path = write_report(conn, tmp_path / "reports")

    assert path.name == f"experiment-{db.utc_now()[:10]}.md"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert path.read_text().startswith("# CanaryChat experiment report")
