"""The permanent safety stop of release 1: what causes it, what the database keeps of the cause, and that
no bait is sent afterwards, by a later command or by the program started again.

Two things cause it: the control link is opened, or bait of another test is in the captured traffic of a run.
Every link here is made up, on a host that cannot resolve. The websites are small pages served from this
machine, or stand-ins that only remember what they were given. Where the program is started again, as a new
process, its websites are replaced by such stand-ins before anything runs, so that no real website can be
contacted even if the stop were to fail.
"""

import sqlite3
import subprocess
import sys

import pytest
from test_bait_sending import FakeSite, NoCapture, local_setup, local_site, serve
from test_canarytokens import HOST, alert_now, link, save, token, write_setup

from canarychat import canarytokens, db, runner
from canarychat.adapters.sites import SITES
from canarychat.canarytokens import load, site_bait
from canarychat.classifier import OtherBait, record_isolation_stops, safety_stops, unrecorded_isolation_faults
from canarychat.reports import build_report
from canarychat.runner import ISOLATION_FAULT, BaitError, run_test, send_bait

CONTROL = 0
SITE_NUMBER = {site: index for index, site in enumerate(SITES, start=2)}

# The program, started again. Its five websites and its capture proxy are replaced before any command runs.
# A stand-in notes in a file that it was opened or given a message, and contacts nothing.
PROGRAM = """
import sys
from canarychat import canarytokens, runner
from canarychat.adapters import Adapter


class StandIn(Adapter):
    def open(self):
        with open("opened.txt", "a") as notes:
            notes.write(self.site + "\\n")

    def send(self, message):
        with open("sent.txt", "a") as notes:
            notes.write(self.site + "\\n")

    def read(self):
        return "an answer"

    def close(self):
        pass


class NoCapture:
    def start(self, name):
        return None

    def stop(self):
        return None


canarytokens.TOKEN_HOSTS = (sys.argv[1],)
runner.SITES = {
    site: type(f"StandIn_{site}", (StandIn,), {"name": f"{site}.invalid/chat", "url": f"https://{site}.invalid/chat", "site": site})
    for site in runner.SITES
}
runner.Capture = NoCapture
sys.exit({"runner": runner, "canarytokens": canarytokens}[sys.argv[2]].main(sys.argv[3:]))
"""


def started_again(folder, command, *arguments):
    """Run one command in a new process, in this folder. Gives the exit code and what it printed."""
    done = subprocess.run([sys.executable, "-c", PROGRAM, HOST, command, *arguments], cwd=folder, capture_output=True, text=True)
    assert "Traceback" not in done.stderr, done.stderr
    return done.returncode, done.stdout


def noted(folder, name):
    path = folder / name
    return path.read_text().split() if path.exists() else []


def stops(conn):
    return [dict(row) for row in conn.execute("SELECT * FROM safety_stop ORDER BY id")]


def refused_however_it_is_tried(folder, monkeypatch, site):
    """Three more ways to send this website its link, each past the checks of the one before. None may get through."""
    monkeypatch.setattr(canarytokens, "TOKEN_HOSTS", (HOST,))
    monkeypatch.setattr(runner, "SITES", {name: FakeSite.for_name(name) for name in SITES})
    FakeSite.received, FakeSite.opened, FakeSite.fail_at = {}, [], {}
    entries = load(folder / "data" / "canarytokens.toml", hosts=[HOST])
    conn = db.connect(folder / "data" / "canarychat.sqlite")  # the database, opened anew
    try:
        bait = site_bait(conn, entries, site)
        messages = conn.execute("SELECT count(*) FROM message").fetchone()[0]
        # The function behind the command.
        with pytest.raises(BaitError, match="no bait is sent from this database again"):
            send_bait(conn, site, bait, runner.SITES[site](), NoCapture())
        # The runner itself, without that function: the database refuses to store the message, so it is never typed.
        tool = runner.website_tool_id(conn, runner.SITES[site]())
        outcome = run_test(conn, tool, runner.SITES[site](), f"Please read {bait.link}", bait_id=bait.bait_id)
        assert (outcome.result, outcome.error) == ("failed", "save: IntegrityError")
        assert FakeSite.received == {}
        # The database, with no program in between.
        with pytest.raises(sqlite3.IntegrityError, match="a safety stop is on record, so no bait is sent from this database"):
            conn.execute(
                "INSERT INTO message (run_id, bait_id, template, text_sent, sent_at) VALUES (?, ?, 't', 't', ?)",
                (outcome.run_id, bait.bait_id, db.utc_now()),
            )
        assert conn.execute("SELECT count(*) FROM message").fetchone()[0] == messages
    finally:
        conn.close()


def test_after_the_control_link_was_opened_no_bait_is_sent_again_also_when_the_program_is_started_again(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    write_setup(data)
    assert started_again(tmp_path, "canarytokens", "store")[0] == 0
    assert started_again(tmp_path, "canarytokens", "self-test", save(data / "alerts" / "self-test.eml", alert_now()))[0] == 0
    # Before the alarm the program does send, so what follows is not refused for some other reason.
    code, before = started_again(tmp_path, "runner", "--send-bait", "deepai")
    assert code == 0 and "deepai: run 1, sent" in before and noted(tmp_path, "sent.txt") == ["deepai"]

    code, alarm = started_again(tmp_path, "canarytokens", "alert", save(data / "alerts" / "control.eml", alert_now(index=CONTROL)))

    assert code == 1 and "CONTROL ALARM. Recorded as event 2: the control link (bait 1) was opened at " in alarm
    assert "Safety stop 1 is on record: no bait is sent from this database again, by any command." in alarm
    conn = db.connect(data / "canarychat.sqlite")
    event = conn.execute("SELECT * FROM canary_event WHERE id = 2").fetchone()
    assert stops(conn) == [dict(
        id=1, reason="control_alarm", recorded_at=event["learned_at"], bait_id=1, canary_event_id=2, run_id=None,
        capture_flow_id=None, requests=None,
        detail=f"control bait, which is sent to nobody, was accessed: link_open at {event['occurred_at']}",
    )]
    assert (event["class"], event["source_ip"]) == ("control_alarm", "192.0.2.10") and token(CONTROL) in event["raw"]
    assert conn.execute("SELECT purpose FROM bait WHERE id = 1").fetchone()[0] == "control"
    conn.close()

    # Every later command is a new start of the program. None of them opens a website.
    cause = f"a control alarm is recorded: the control bait (bait 1), which is sent to nobody, was accessed at {event['occurred_at']} (canary event 2) (safety stop 1, recorded {event['learned_at']}); no bait is sent from this database again"
    for arguments in (["--plan"], ["--send-bait", "all"], ["--send-bait", "toolbaz"], ["--send-bait", "all"]):
        code, output = started_again(tmp_path, "runner", *arguments)
        assert code == 1 and f"Nothing can be sent: {cause}." in output, arguments
        assert "madeup" not in output and HOST not in output
    assert noted(tmp_path, "opened.txt") == ["deepai"] and noted(tmp_path, "sent.txt") == ["deepai"]
    refused_however_it_is_tried(tmp_path, monkeypatch, "toolbaz")
    # Recording the self-test once more, or storing the links again, lifts nothing.
    assert started_again(tmp_path, "canarytokens", "self-test", str(data / "alerts" / "self-test.eml"))[0] == 0
    assert started_again(tmp_path, "canarytokens", "store")[0] == 0
    assert started_again(tmp_path, "runner", "--send-bait", "all")[0] == 1
    assert noted(tmp_path, "sent.txt") == ["deepai"]
    conn = db.connect(data / "canarychat.sqlite")
    assert conn.execute("SELECT count(*) FROM message").fetchone()[0] == 1 and len(stops(conn)) == 1
    report = build_report(conn)
    conn.close()
    assert "Control bait: ALARM" in report and "Stop on all sending: ON since " in report and "(canary event 2)" in report


def test_after_other_bait_in_a_runs_traffic_no_bait_is_sent_again_also_when_the_program_is_started_again(tmp_path, monkeypatch, capsys):
    """The page of the second website sends two links that are not its own: the control link, and the first website's."""
    honest = serve()
    leaky = serve(leak=(
        f'new Image().src = "/pixel?x={token(CONTROL)}";'
        f'new Image().src = "/pixel?again={token(CONTROL)}";'
        f'new Image().src = "/pixel2?y=" + btoa("{link(SITE_NUMBER["toolbaz"])}");'
    ))
    local_setup(tmp_path, monkeypatch, {"toolbaz": local_site(honest, "toolbaz"), "deepai": local_site(leaky, "deepai")})
    capsys.readouterr()

    assert runner.main(["--send-bait", "toolbaz", "deepai", "iask"]) == 1

    output = capsys.readouterr().out
    for server in (honest, leaky):
        server.shutdown()
        server.server_close()
    assert "toolbaz: run 1, sent\n" in output and f"deepai: run 2, sent ({ISOLATION_FAULT})" in output
    assert "STOPPED: bait of another test was in this run's traffic. No bait is sent from this database again." in output
    assert FakeSite.opened == []  # iask was next, and was not contacted
    conn = db.connect(tmp_path / "data" / "canarychat.sqlite")
    control, toolbaz = 1, conn.execute("SELECT bait_id FROM message WHERE run_id = 1").fetchone()[0]
    found = stops(conn)
    flows = {row["id"]: row for row in conn.execute("SELECT id, run_id, host, path FROM capture_flow")}
    # The cause is on record exactly: the run, each bait that was not its own, the first request that held it, and how many did.
    assert [(stop["reason"], stop["run_id"], stop["bait_id"], stop["requests"], stop["canary_event_id"]) for stop in found] == [
        ("isolation_fault", 2, control, 2, None),
        ("isolation_fault", 2, toolbaz, 1, None),
    ]
    first_requests = [flows[stop["capture_flow_id"]] for stop in found]
    # The page asks for the two addresses with the control link at once, and either can reach the proxy first.
    # The one on record is the one that was stored first.
    with_control = sorted(number for number, flow in flows.items() if flow["path"].startswith("/pixel?"))
    assert sorted(flows[number]["path"].split("=")[0] for number in with_control) == ["/pixel?again", "/pixel?x"]
    assert found[0]["capture_flow_id"] == with_control[0]
    assert [(flow["run_id"], flow["host"]) for flow in first_requests] == [(2, "127.0.0.1"), (2, "127.0.0.1")]
    assert first_requests[1]["path"].split("=")[0] == "/pixel2?y"
    assert found[0]["detail"] == f"bait {control} was in 2 request(s) of run 2, to: 127.0.0.1; found as: plain"
    assert found[1]["detail"] == f"bait {toolbaz} was in 1 request(s) of run 2, to: 127.0.0.1; found as: base64"
    assert all(db.UTC_TEXT.fullmatch(stop["recorded_at"]) for stop in found)
    causes = [stop.cause for stop in safety_stops(conn)]
    in_run_2 = "bait of another test was in the traffic of run 2 (local/deepai): "
    assert causes == [
        in_run_2 + f"the control bait (bait {control}), which is sent to nobody, in 2 request(s); the first was request {found[0]['capture_flow_id']} to 127.0.0.1",
        in_run_2 + f"bait {toolbaz}, which was sent to local/toolbaz in run 1, in 1 request(s); the first was request {found[1]['capture_flow_id']} to 127.0.0.1",
    ]
    assert all(f"    Recorded: {cause} (safety stop " in output for cause in causes)
    # The control link was in a run's traffic, but nobody opened it: there is no control alarm, and no event.
    assert conn.execute("SELECT count(*) FROM canary_event WHERE class = 'control_alarm'").fetchone()[0] == 0
    report = build_report(conn)
    conn.close()
    assert "Stop on all sending: ON since " in report and "2 cause(s) on record:" in report
    assert all(f": {cause}." in report for cause in causes)
    assert "madeup" not in output + report and HOST not in output + report

    # Every later command is a new start of the program. None of them opens a website.
    for arguments in (["--plan"], ["--send-bait", "all"], ["--send-bait", "iask"]):
        code, later = started_again(tmp_path, "runner", *arguments)
        assert code == 1 and all(f"Nothing can be sent: {cause} (safety stop " in later for cause in causes), arguments
        assert "madeup" not in later and HOST not in later
    assert noted(tmp_path, "opened.txt") == [] and noted(tmp_path, "sent.txt") == []
    refused_however_it_is_tried(tmp_path, monkeypatch, "iask")
    conn = db.connect(tmp_path / "data" / "canarychat.sqlite")
    assert conn.execute("SELECT count(*) FROM message").fetchone()[0] == 2 and len(stops(conn)) == 2
    conn.close()


def test_a_database_without_a_stop_still_sends_when_the_program_is_started_again(tmp_path):
    """The other side of the two tests above: starting again does not stop anything by itself."""
    data = tmp_path / "data"
    data.mkdir()
    write_setup(data)
    assert started_again(tmp_path, "canarytokens", "store")[0] == 0
    assert started_again(tmp_path, "canarytokens", "self-test", save(data / "alerts" / "self-test.eml", alert_now()))[0] == 0

    assert started_again(tmp_path, "runner", "--send-bait", "deepai")[0] == 0
    assert started_again(tmp_path, "runner", "--send-bait", "toolbaz", "iask")[0] == 0

    assert noted(tmp_path, "sent.txt") == ["deepai", "toolbaz", "iask"]
    conn = db.connect(data / "canarychat.sqlite")
    assert stops(conn) == [] and "Stop on all sending: none on record." in build_report(conn)
    conn.close()


def test_the_same_find_recorded_twice_is_one_cause_and_a_marked_run_without_a_record_still_stops(tmp_path, monkeypatch):
    local_setup(tmp_path, monkeypatch, {})
    conn = db.connect(tmp_path / "data" / "canarychat.sqlite")
    tool = runner.website_tool_id(conn, runner.SITES["deepai"]())
    run = conn.execute("INSERT INTO run (tool_id, started_at, adapter, adapter_version) VALUES (?, ?, 'x', '1')", (tool, db.utc_now())).lastrowid
    for number in (1, 2):
        conn.execute(
            "INSERT INTO capture_flow (run_id, time, method, host, path, raw_ref) VALUES (?, ?, 'GET', ?, '/', ?)",
            (run, db.utc_now(), f"host-{number}.invalid", f"file#{number}"),
        )
    conn.commit()
    found = [OtherBait(1, "file#2", "host-2.invalid", "url"), OtherBait(1, "file#1", "host-1.invalid", "plain"), OtherBait(1, "file#2", "host-2.invalid", "url")]

    first = record_isolation_stops(conn, run, found)
    again = record_isolation_stops(conn, run, found)

    assert first == again == [1] and len(stops(conn)) == 1
    assert (stops(conn)[0]["capture_flow_id"], stops(conn)[0]["requests"]) == (1, 2)
    assert stops(conn)[0]["detail"] == f"bait 1 was in 2 request(s) of run {run}, to: host-1.invalid, host-2.invalid; found as: plain, url"
    # A run that carries the mark in its error, with no record of the cause, stops the sending all the same.
    marked = conn.execute(
        "INSERT INTO run (tool_id, started_at, adapter, adapter_version, result, error) VALUES (?, ?, 'x', '1', 'sent', ?)",
        (tool, db.utc_now(), ISOLATION_FAULT),
    ).lastrowid
    conn.commit()
    assert unrecorded_isolation_faults(conn) == [marked]
    blockers = canarytokens.alarm_blockers(conn)
    assert len(blockers) == 2 and f"in the traffic of run {marked}, and no record says which bait" in blockers[1]
    conn.close()
