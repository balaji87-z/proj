"""The one-page result of the one-day test, built from made-up local records. Nothing is sent anywhere."""

import stat
from datetime import datetime, timezone

import pytest
from test_bait_sending import fake_sites, record_the_self_test  # noqa: F401  (fake_sites is a fixture)
from test_reports import (  # noqa: F401  (conn is a fixture)
    SECRET_PATH,
    add_bait_message,
    add_flow,
    add_run,
    add_tool,
    at,
    conn,
    control_bait,
    full_test,
    section,
)

from canarychat import db, reports, runner
from canarychat.bait import BaitValue, store_bait
from canarychat.receivers import Alert, record_event
from canarychat.reports import ResultRefused, build_result, read_look, write_result

NAMES = [f"site{number}-chat" for number in range(1, 6)]
SITES = [(name, f"https://{name}.invalid") for name in NAMES]
LOOK = at(120)


def self_test(conn, minutes=0, days=0):
    """A self-test link stored at this time, and its alarm five minutes later."""
    value = f"https://st{days}-{minutes}.local-test.invalid/notes"
    store_bait(conn, "self_test", [BaitValue("link", value, "local-test")], created_at=at(minutes, days))
    record_event(conn, Alert(value, "link_open", at(minutes + 5, days), "{}"))


def one_day_test(conn, sites=5):
    """The whole one-day test on record: the control link, the self-test, and a complete test of each website."""
    control_bait(conn)
    self_test(conn)
    runs = {}
    for number, name in enumerate(NAMES[:sites], start=1):
        runs[name] = full_test(conn, add_tool(conn, name), f"s{number}", minutes=10 * number)
    return runs


def part(result, name):
    (line,) = [line for line in section(result, 1).splitlines() if line.startswith(f"| {name}")]
    return [cell.strip() for cell in line.strip("|").split(" | ")][1:]


def row(result, name):
    (line,) = [line for line in section(result, 2).splitlines() if line.startswith(f"| {name} |")]
    return [cell.strip() for cell in line.strip("|").split(" | ")]


def test_a_whole_one_day_test_passes_the_check_and_says_where_each_message_was_seen_going(conn):
    runs = one_day_test(conn)
    add_flow(conn, runs["site2-chat"], "px.ads.invalid", tag="s2")
    add_flow(conn, runs["site2-chat"], "cdn.site2-static.invalid", owner="The tool", tag="s2")
    add_flow(conn, runs["site2-chat"], "quiet.other.invalid", owner=None, bait_seen=0, tag="s2")  # no bait in it

    result, passed = build_result(conn, SITES, looked_at=LOOK, now=at(130))

    assert passed and "Passed: 3 of 3 parts hold." in section(result, 1)
    assert part(result, "For each of the 5 websites")[0] == "Passed"
    assert part(result, "The self-test alarm arrived") == ["Passed", "The alarm of the self-test link is on record for 2026-12-03, the day the bait was sent"]
    control = part(result, "The control link stayed silent")
    assert control[0] == "Passed" and control[1].startswith(f"Silent up to {LOOK} (UTC). This is the owner's statement of that look")
    assert "Nothing is said about the time after" in control[1]
    assert row(result, "site1-chat") == [
        "site1-chat", f"run {runs['site1-chat']}: complete", at(10), "its own site (api.own-server.invalid)", "none on record",
    ]
    assert row(result, "site2-chat")[3] == (
        "its own site (api.own-server.invalid); The tool, the owner of the website itself (cdn.site2-static.invalid); "
        "Example Ads Ltd (px.ads.invalid)"
    )
    assert "quiet.other.invalid" not in result
    assert result.startswith("# CanaryChat: result of the one-day test (release 1)\n")
    assert f"Made {at(130)} (UTC) from the database. Private" in result
    assert "This result gives no result level and makes no claim about any website." in result
    assert "This is one run per website." in section(result, 3)


def test_the_result_fits_on_one_page_and_prints_no_bait_message_answer_path_or_forbidden_wording(conn):
    runs = one_day_test(conn)
    for name, run in runs.items():
        add_flow(conn, run, "px.ads.invalid", tag=name[:5])
    record_event(conn, Alert("https://s1.local-test.invalid/notes", "link_open", at(100), "{}", source_ip="203.0.113.7"))

    result, _ = build_result(conn, SITES, looked_at=LOOK, now=at(130))

    assert len(result.splitlines()) <= 45
    for secret in ("pass-", "user-", "local-test.invalid", "Fix my script", "Sure,", SECRET_PATH, "203.0.113.7"):
        assert secret not in result, secret
    for word in ("safe", "steal", "hacked", "leak proven", "spies", "sells"):
        assert word not in result.lower(), word
    tables = [line for line in result.splitlines() if line.startswith("|")]
    assert len(tables) == 5 + 7  # the three parts and the five websites, each table with its two head lines
    for line in tables:
        assert line.count(" | ") == (2 if line in section(result, 1) else 4), line


def test_without_the_time_of_the_look_the_control_link_is_not_said_to_have_stayed_silent(conn):
    one_day_test(conn)

    result, passed = build_result(conn, SITES, now=at(130))

    assert not passed and "Not passed: 2 of 3 parts hold." in result
    control = part(result, "The control link stayed silent")
    assert control[0] == "Not passed" and "the database knows only the alerts that were recorded by hand" in control[1]
    assert "Give that time in UTC: uv run python -m canarychat.reports result DATE TIME" in control[1]
    assert "Silent up to" not in result


def no_message(conn):
    add_run(conn, add_tool(conn, NAMES[4]), minutes=50)  # a check without bait only
    return "no message with bait was sent to: site5-chat"


def no_traffic(conn):
    add_bait_message(conn, add_run(conn, add_tool(conn, NAMES[4]), minutes=50), "s5", minutes=50)
    return "the test is not complete for: site5-chat"


def failed(conn):
    add_bait_message(conn, add_run(conn, add_tool(conn, NAMES[4]), result="failed", error="no answer", minutes=50), "s5", minutes=50)
    return "the test is not complete for: site5-chat"


def partial(conn):
    tool = add_tool(conn, NAMES[4])
    run = add_run(conn, tool, minutes=50, interrupted="by_hand", traffic="partial")
    add_bait_message(conn, run, "s5", minutes=50)
    add_flow(conn, run, "api.own-server.invalid", party="first", owner="The tool", tag="s5")
    return "the test is not complete for: site5-chat"


def unknown_owner(conn):
    add_flow(conn, full_test(conn, add_tool(conn, NAMES[4]), "s5", minutes=50), "px.mystery.invalid", owner=None, tag="s5")
    return "the owner of a host that got the message is not verified for: site5-chat (look it up and record it with its source: uv run python -m canarychat.owners record)"


def never_tested(conn):
    return "no message with bait was sent to: site5-chat"


@pytest.mark.parametrize("fifth", [no_message, no_traffic, failed, partial, unknown_owner, never_tested])
def test_the_first_part_is_not_passed_until_every_website_has_a_complete_test_and_no_unknown_owner(conn, fifth):
    one_day_test(conn, sites=4)
    reason = fifth(conn)

    result, passed = build_result(conn, SITES, looked_at=LOOK, now=at(130))

    assert not passed and "Not passed: 2 of 3 parts hold." in result
    assert part(result, "For each of the 5 websites") == ["Not passed", reason[:1].upper() + reason[1:]]
    assert part(result, "The self-test alarm arrived")[0] == part(result, "The control link stayed silent")[0] == "Passed"


def test_each_state_of_a_websites_test_is_shown_in_its_row(conn):
    one_day_test(conn, sites=3)
    partial(conn)
    tool = conn.execute("SELECT id FROM tool WHERE name = 'site3-chat'").fetchone()[0]
    again = add_run(conn, tool, minutes=60)  # a second link for the same website
    add_bait_message(conn, again, "s3b", minutes=60)
    add_flow(conn, again, "px.mystery.invalid", owner=None, tag="s3b")

    result, _ = build_result(conn, SITES[:5], looked_at=LOOK, now=at(130))

    assert row(result, "site4-chat") == ["site4-chat", "no message with bait was sent", "-", "-", "none on record"]
    fifth = row(result, "site5-chat")
    assert "incomplete (interrupted: the run was stopped by hand before it ended" in fifth[1]
    assert "its traffic is partial: 1 request(s) are stored and there may have been more" in fifth[1]
    third = row(result, "site3-chat")
    assert third[1] == "run 3: complete; run 5: complete" and third[2] == f"{at(30)}, {at(60)}"
    assert third[3] == "its own site (api.own-server.invalid); owner unknown (px.mystery.invalid)"


def test_fewer_than_five_websites_do_not_pass(conn):
    one_day_test(conn, sites=4)

    result, passed = build_result(conn, SITES[:4], looked_at=LOOK, now=at(130))

    assert not passed and part(result, "For each of the 5 websites") == ["Not passed", "The test has 4 website(s), and 5 are needed"]


def test_the_self_test_must_be_on_record_for_the_day_the_bait_was_sent(conn):
    control_bait(conn)
    self_test(conn, days=-1)  # yesterday's self-test only
    for number, name in enumerate(NAMES, start=1):
        full_test(conn, add_tool(conn, name), f"s{number}", minutes=10 * number)

    result, passed = build_result(conn, SITES, looked_at=LOOK, now=at(130))

    assert not passed
    assert part(result, "The self-test alarm arrived") == [
        "Not passed", "Bait was sent on 2026-12-03, and no self-test alarm of that day from before the sending is on record",
    ]


def test_the_day_of_a_self_test_is_the_day_its_link_was_opened_and_it_must_be_before_the_sending(conn):
    """As for the rule that allows the sending: a link stored just before midnight and opened just after it is today's."""
    control_bait(conn)
    self_test(conn, minutes=-12 * 60 - 5)  # stored at 23:55 the day before, opened at 00:00
    runs = [full_test(conn, add_tool(conn, name), f"s{number}", minutes=10 * number) for number, name in enumerate(NAMES, start=1)]

    over_midnight, passed = build_result(conn, SITES, looked_at=LOOK, now=at(130))

    assert passed and part(over_midnight, "The self-test alarm arrived")[0] == "Passed"
    with conn:  # the same alarm, as if the link had been opened only after the first message
        conn.execute("UPDATE canary_event SET occurred_at = ? WHERE class = 'self_test'", (at(15),))
    too_late, passed = build_result(conn, SITES, looked_at=LOOK, now=at(130))
    assert not passed and part(too_late, "The self-test alarm arrived")[0] == "Not passed" and len(runs) == 5


def test_before_any_bait_is_sent_the_result_says_what_is_there(conn):
    empty, passed = build_result(conn, SITES, now=at(130))
    assert not passed and "Not passed: 0 of 3 parts hold." in empty
    assert part(empty, "The self-test alarm arrived")[1] == "No self-test alarm is on record, so it is not known that an alarm would reach the database"
    assert part(empty, "The control link stayed silent")[1] == "No control link is stored, so a leak of our own store would go unnoticed"
    control_bait(conn)
    self_test(conn)

    stored, passed = build_result(conn, SITES, now=at(130))

    assert not passed and "Not passed: 1 of 3 parts hold." in stored
    assert part(stored, "The self-test alarm arrived") == ["Passed", "The alarm of the self-test link is on record for 2026-12-03; no bait has been sent yet"]
    assert part(stored, "For each of the 5 websites")[1].startswith("No message with bait was sent to: site1-chat, site2-chat")


def control_alarm(conn, minutes):
    record_event(conn, Alert("https://c1.local-test.invalid/notes", "link_open", at(minutes), "{}"))


@pytest.mark.parametrize("minutes, looked_at", [(90, LOOK), (120, LOOK), (90, None), (125, None)])
def test_a_control_alarm_from_before_the_look_or_with_no_look_is_not_silence(conn, minutes, looked_at):
    one_day_test(conn)
    control_alarm(conn, minutes)

    result, passed = build_result(conn, SITES, looked_at=looked_at, now=at(130))

    assert not passed
    control = part(result, "The control link stayed silent")
    assert control[0] == "Not passed"
    assert control[1].startswith(f"ALARM: the control link, which is sent to nobody, was accessed at {at(minutes)} (UTC).")
    assert "All sending of bait from this database has stopped" in section(result, 1) and "Stop 1, recorded" in section(result, 1)


def other_bait_in_a_run(conn, minutes):
    """A check without bait, in whose traffic bait of another test was found: the other cause of the safety stop."""
    run = add_run(conn, conn.execute("SELECT id FROM tool WHERE name = 'site1-chat'").fetchone()[0], error="isolation: bait of another test was in the traffic", minutes=minutes)
    bait = conn.execute("SELECT bait_id FROM message ORDER BY id DESC LIMIT 1").fetchone()[0]
    with conn:
        conn.execute(
            "INSERT INTO safety_stop (reason, recorded_at, bait_id, run_id, requests, detail) VALUES ('isolation_fault', ?, ?, ?, 1, 'found')",
            (at(minutes), bait, run),
        )


@pytest.mark.parametrize("looked_at", [LOOK, None])
def test_bait_of_another_test_in_a_run_from_before_the_look_keeps_the_third_part_from_passing(conn, looked_at):
    """Every website has its complete test, and the control link has no alarm: the stop alone must show."""
    one_day_test(conn)
    other_bait_in_a_run(conn, 90)

    result, passed = build_result(conn, SITES, looked_at=looked_at, now=at(130))

    assert not passed and part(result, "For each of the 5 websites")[0] == "Passed"
    control = part(result, "The control link stayed silent")
    assert control[0] == "Not passed"
    assert control[1].startswith("No control alarm is on record, but bait of another test was in the traffic of a run (safety stop 1, below).")
    assert "All sending of bait from this database has stopped" in section(result, 1) and "Stop 1, recorded" in section(result, 1)


def test_bait_of_another_test_in_a_run_after_the_look_is_shown_and_takes_nothing_back(conn):
    one_day_test(conn)
    before, _ = build_result(conn, SITES, looked_at=LOOK, now=at(130))
    other_bait_in_a_run(conn, 300)

    result, passed = build_result(conn, SITES, looked_at=LOOK, now=at(400))

    assert passed and part(result, "The control link stayed silent") == part(before, "The control link stayed silent")
    assert "All sending of bait from this database has stopped" in section(result, 1) and "stopped" not in before


def test_a_control_alarm_after_the_look_adds_a_line_and_takes_nothing_back(conn):
    one_day_test(conn)
    before, _ = build_result(conn, SITES, looked_at=LOOK, now=at(130))
    control_alarm(conn, 300)

    result, passed = build_result(conn, SITES, looked_at=LOOK, now=at(400))

    assert passed and part(result, "The control link stayed silent") == part(before, "The control link stayed silent")
    assert f"After that look, at {at(300)} (UTC), the control link was accessed: a control alarm is on record." in section(result, 1)
    assert "What section 2 says about where the messages went rests on our own traffic and stands." in section(result, 1)
    assert "All sending of bait from this database has stopped" in section(result, 1)
    assert section(result, 2) == section(before, 2) and "After that look" not in before
    # A result made for the time before the alarm does not know of it.
    assert build_result(conn, SITES, looked_at=LOOK, now=at(130))[0] == before


def test_an_access_to_a_websites_link_is_counted_in_its_row_with_no_class(conn):
    one_day_test(conn)
    first = record_event(conn, Alert("https://s2.local-test.invalid/notes", "link_open", at(100), "{}"))
    second = record_event(conn, Alert("user-s2:pass-s2", "login_try", at(110), "{}"))
    store_bait(conn, "tool", [BaitValue("link", "https://spare.local-test.invalid/notes", "local-test")], created_at=at())
    record_event(conn, Alert("https://spare.local-test.invalid/notes", "link_open", at(115), "{}"))

    result, passed = build_result(conn, SITES, looked_at=LOOK, now=at(130))

    assert passed  # an access is not a part of the check
    assert row(result, "site2-chat")[4] == f"2, with no class yet (event {first}, {second})"
    assert row(result, "site1-chat")[4] == "none on record"
    assert "1 access(es) are on record to a website link that went into no message." in section(result, 1)
    assert "has no class yet and is not counted for or against a website" in section(result, 3)


def test_later_records_are_left_out_of_a_result_for_an_earlier_time(conn):
    one_day_test(conn)

    result, _ = build_result(conn, SITES, now=at(25))

    assert row(result, "site2-chat")[1].startswith("run 2: complete") and row(result, "site3-chat")[1] == "no message with bait was sent"
    assert part(result, "For each of the 5 websites")[1] == "No message with bait was sent to: site3-chat, site4-chat, site5-chat"


@pytest.mark.parametrize("looked_at, now, reason", [
    (at(140), at(130), "which has not come yet"),
    (at(49), at(130), f"before the last message with bait was sent ({at(50)}). Look again once every website has had its message"),
])
def test_a_look_that_has_not_come_or_is_before_the_last_message_is_refused(conn, looked_at, now, reason):
    one_day_test(conn)

    with pytest.raises(ResultRefused) as refused:
        build_result(conn, SITES, looked_at=looked_at, now=now)

    assert reason in str(refused.value)
    assert build_result(conn, SITES, looked_at=at(50), now=at(130))[1]  # in the minute of the last message is not before it


def test_a_look_is_refused_while_no_bait_has_been_sent(conn):
    control_bait(conn)
    self_test(conn)

    with pytest.raises(ResultRefused, match="no bait has been sent"):
        build_result(conn, SITES, looked_at=LOOK, now=at(130))


def test_the_time_of_the_look_is_read_as_utc_and_anything_else_is_refused():
    assert read_look("2026-12-03", "14:30") == "2026-12-03T14:30:00.000Z"
    assert read_look("2026-12-03", "14:30") == at(150)
    for date, time in (("2026-13-03", "14:30"), ("2026-12-03", "25:00"), ("03/12/2026", "14:30"), ("2026-12-03", "2:30 PM"), ("today", "now"), ("2026-12-03", "14:30:10+05:30")):
        with pytest.raises(ResultRefused, match="must be a date and a time in UTC, such as 2026-12-03 14:30"):
            read_look(date, time)


def test_the_result_file_is_private_and_is_named_for_its_day(conn, tmp_path):
    one_day_test(conn)

    path, passed = write_result(conn, SITES, folder=tmp_path / "reports")

    assert not passed and path.name == f"release-1-result-{db.utc_now()[:10]}.md"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600 and stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert path.read_text().startswith("# CanaryChat: result of the one-day test (release 1)")


def test_the_result_command_writes_the_result_for_the_websites_of_the_runner(tmp_path, fake_sites, capsys):  # noqa: F811
    record_the_self_test(tmp_path)
    assert runner.main(["--send-bait", "all"]) == 0
    capsys.readouterr()
    now = datetime.now(timezone.utc)

    assert reports.main(["result"]) == 1
    without_look = capsys.readouterr().out
    assert reports.main(["result", f"{now:%Y-%m-%d}", f"{now:%H:%M}"]) == 1
    with_look = capsys.readouterr().out

    written = tmp_path / "data" / "reports" / f"release-1-result-{db.utc_now()[:10]}.md"
    assert stat.S_IMODE(written.stat().st_mode) == 0o600
    assert with_look.startswith(written.read_text()) and f"Written to {written}\n" in with_look
    for output in (without_look, with_look):
        assert output.rstrip().endswith("The check of release 1 is not passed. Section 1 of the result says what is missing.")
        assert output.count("| deepai.invalid/chat | run ") == 1 and output.count("no traffic was captured") == 5
        assert "madeup" not in output and "You wrote" not in output
    assert "| The control link stayed silent | Not passed |" in without_look
    assert "| The control link stayed silent | Passed | Silent up to " in with_look
    assert "| The self-test alarm arrived | Passed |" in with_look
    assert "The test is not complete for: deepai.invalid/chat, toolbaz.invalid/chat" in with_look


def test_the_result_command_refuses_what_it_cannot_read_and_writes_nothing(tmp_path, capsys):
    for arguments in (["result", "2026-12-03"], ["result", "2026-12-03", "14:30", "UTC"], ["results"], ["--result"]):
        assert reports.main(arguments) == 2
        assert capsys.readouterr().out.startswith("Usage: python -m canarychat.reports ")
    assert reports.main(["result", "tomorrow", "noon"]) == 2
    assert "No result was written: the time of the look at the control link must be a date and a time in UTC" in capsys.readouterr().out
    assert not (tmp_path / "data").exists()

    assert reports.main(["result", "2020-01-01", "14:30"]) == 1  # no bait has been sent

    assert "No result was written: no bait has been sent" in capsys.readouterr().out
    assert not (tmp_path / "data" / "reports").exists()


def test_the_report_command_still_writes_the_experiment_report(tmp_path, capsys):
    assert reports.main([]) == 0

    output = capsys.readouterr().out
    written = tmp_path / "data" / "reports" / f"experiment-{db.utc_now()[:10]}.md"
    assert output.startswith("# CanaryChat experiment report") and output.rstrip().endswith(f"Written to {written}")
