"""The Canarytokens setup file of release 1: checking it and storing its links as bait.

Every link here is made up. The host ends in .invalid, which can never resolve, and nothing is opened or sent.
"""

import json
import re
import socket
import stat
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path

import pytest

from canarychat import canarytokens, db
from canarychat.adapters.sites import SITES
from canarychat.canarytokens import (
    AlertError,
    ControlAlarm,
    SetupError,
    init,
    load,
    read_alert,
    read_private_file,
    record_alert,
    record_self_test,
    review,
    self_test_note,
    sending_blockers,
    store,
)
from canarychat.classifier import control_status
from canarychat.receivers import Alert, record_event, self_test_status
from canarychat.reports import build_report

HOST = "tokens.local-test.invalid"
NOON = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
NAMES = ["control", "self_test", *[f"tool.{site}" for site in SITES]]
REPO = Path(__file__).parent.parent


def at(minutes=0):
    return db.utc_text(NOON + timedelta(minutes=minutes))


def token(index):
    return f"madeup{index:02d}".ljust(25, "x")


def link(index, page="index.html", host=HOST):
    return f"http://{host}/static/{token(index)}/{page}"


def setup_fields():
    """A complete setup: seven entries, each with its own memo and its own made-up link."""
    return {name: {"memo": f"cc-test-{index}", "link": link(index)} for index, name in enumerate(NAMES)}


def write_setup(folder, fields=None, mode=0o600, extra=""):
    fields = setup_fields() if fields is None else fields
    text = extra
    for name, values in fields.items():
        text += f"[{name}]\n" + "".join(f"{key} = {json.dumps(value)}\n" for key, value in values.items())
    path = folder / "canarytokens.toml"
    path.write_text(text)
    path.chmod(mode)
    return path


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / "test.sqlite")
    yield connection
    connection.close()


def all_texts(checked):
    return " ".join(text for texts in checked.problems.values() for text in texts)


def test_init_writes_an_empty_private_file_and_never_replaces_one(tmp_path):
    path = init(tmp_path / "data" / "canarytokens.toml")

    assert path.read_text() == canarytokens.TEMPLATE.read_text()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    path.write_text("# filled in by hand\n")
    with pytest.raises(FileExistsError):
        init(path)
    assert path.read_text() == "# filled in by hand\n"


def test_the_empty_file_names_all_seven_links_and_holds_none(tmp_path):
    checked = review(init(tmp_path / "canarytokens.toml"))

    assert list(checked.names) == NAMES
    assert not checked.ready and checked.entries == ()
    assert checked.problems == {name: ("it has no link yet",) for name in NAMES}
    assert len(set(checked.memos.values())) == 7
    # The committed file must stay empty: no web address in it at all, outside the comment that shows the form.
    lines = [line for line in canarytokens.TEMPLATE.read_text().splitlines() if not line.startswith("#")]
    assert "://" not in "\n".join(lines)


def test_a_complete_file_is_ready_and_gives_the_seven_links(tmp_path):
    fields = setup_fields()
    fields["control"]["manage"] = "https://canarytokens.org/nest/manage/made-up"
    path = write_setup(tmp_path, fields)

    checked = review(path, hosts=[HOST])
    entries = load(path, hosts=[HOST])

    assert checked.ready and checked.problems == {}
    assert [(entry.name, entry.purpose, entry.site) for entry in entries] == [
        ("control", "control", None),
        ("self_test", "self_test", None),
        *[(f"tool.{site}", "tool", site) for site in SITES],
    ]
    assert len({entry.link for entry in entries}) == 7
    assert entries[0].manage == "https://canarytokens.org/nest/manage/made-up" and entries[1].manage is None
    # Printing an entry by accident must not show the bait or the address that can switch it off.
    assert "http" not in repr(entries) and "madeup" not in repr(entries)


def test_a_link_of_the_real_service_is_accepted_by_default_and_any_other_host_is_not(tmp_path):
    real = canarytokens.TOKEN_HOSTS[0]
    on_the_service = {name: values | {"link": link(index, host=real)} for index, (name, values) in enumerate(setup_fields().items())}

    assert review(write_setup(tmp_path, on_the_service)).ready
    elsewhere = review(write_setup(tmp_path))
    assert set(elsewhere.problems) == set(NAMES)
    assert f"its link is not on {real}, so it is not a Canarytokens link" in all_texts(elsewhere)


@pytest.mark.parametrize("change, entry, problem", [
    (lambda fields: fields.pop("control"), "control", "the entry is missing"),
    (lambda fields: fields.pop("self_test"), "self_test", "the entry is missing"),
    (lambda fields: fields.pop("tool.iask"), "the file", "5 website links are needed, and the file has 4"),
    (lambda fields: fields.update({"tool.sixth": {"memo": "m", "link": link(50)}}), "the file", "5 website links are needed, and the file has 6"),
    (lambda fields: fields.update({"tool.sixth": {"memo": "m", "link": link(50)}}), "tool.sixth", "no website adapter has this name"),
    (lambda fields: fields.update({"extra": {"memo": "m", "link": link(50)}}), "the file", "unknown entry: extra"),
    (lambda fields: fields["control"].update(lnk="x"), "control", "unknown field: lnk"),
    (lambda fields: fields["control"].update(memo="  "), "control", "it has no memo"),
    (lambda fields: fields["control"].update(memo="CC-Test-1"), "self_test", "it has the same memo as control"),
    (lambda fields: fields["control"].update(link=""), "control", "it has no link yet"),
    (lambda fields: fields["control"].update(link=7), "control", "it has no link yet"),
    (lambda fields: fields["control"].update(link=link(0) + " "), "control", "its link has a space or a line break in it"),
    (lambda fields: fields["control"].update(link=link(0).replace("http", "ftp")), "control", "its link does not start with http:// or https://"),
    (lambda fields: fields["control"].update(link="http://[half/" + token(0)), "control", "its link is not a web address"),
    (lambda fields: fields["control"].update(link=link(0, host="other.invalid")), "control", "so it is not a Canarytokens link"),
    # The allowed name in front of an @ is a user name, not the host.
    (lambda fields: fields["control"].update(link=link(0, host=f"{HOST}@other.invalid")), "control", "so it is not a Canarytokens link"),
    (lambda fields: fields["control"].update(link=link(0, host=f"user@{HOST}")), "control", "so it is not a Canarytokens link"),
    (lambda fields: fields["control"].update(link=link(0, host=f"{HOST}:8080")), "control", "so it is not a Canarytokens link"),
    (lambda fields: fields["control"].update(link=f"http://{HOST}/static/index.html"), "control", "does not hold exactly one Canarytokens token"),
    (lambda fields: fields["control"].update(link=f"http://{HOST}/{token(0)}/{token(60)}/a"), "control", "does not hold exactly one Canarytokens token"),
    (lambda fields: fields["control"].update(link=link(0).upper().replace("HTTP", "http")), "control", "does not hold exactly one Canarytokens token"),
    # The words around the token can be changed freely, so this is the control link again.
    (lambda fields: fields["tool.deepai"].update(link=link(0, page="terms.php")), "tool.deepai", "it has the same link as control; every entry needs its own"),
    (lambda fields: fields["tool.deepai"].update(link=link(0, page="terms.php")), "control", "it has the same link as tool.deepai"),
    (lambda fields: fields["control"].update(manage="http://canarytokens.org/manage"), "control", "its management address is not an https:// address on canarytokens.org"),
    (lambda fields: fields["control"].update(manage="https://other.invalid/manage"), "control", "its management address is not an https:// address on canarytokens.org"),
    (lambda fields: fields["control"].update(manage="https://canarytokens.org/a b"), "control", "its management address has a space or a line break in it"),
])
def test_each_thing_wrong_with_the_file_is_named_without_quoting_a_link(tmp_path, change, entry, problem):
    fields = setup_fields()
    change(fields)
    path = write_setup(tmp_path, fields)

    checked = review(path, hosts=[HOST])

    assert not checked.ready
    assert any(problem in text for text in checked.problems[entry]), checked.problems
    assert "madeup" not in all_texts(checked) and "static" not in all_texts(checked)
    with pytest.raises(SetupError) as refused:
        load(path, hosts=[HOST])
    assert problem in str(refused.value) and "madeup" not in str(refused.value)
    # An entry with something wrong is never handed on, whatever else is right about it.
    assert entry not in [found.name for found in checked.entries]


@pytest.mark.parametrize("mistake", [
    lambda fields: fields["control"].update(memo=fields["control"]["link"], link=fields["control"]["memo"]),
    lambda fields: fields["control"].update(memo=token(0)),
    lambda fields: fields["control"].update(memo=f"www.{HOST}/static/x"),
    lambda fields: fields["control"].update({link(60): "pasted where a field name belongs"}),
    lambda fields: fields.update({f'tool."{link(61)}"': {"memo": "cc-test-61", "link": link(62)}}),
    lambda fields: fields.update({f'"{link(63)}"': {"memo": "cc-test-63", "link": link(64)}}),
    lambda fields: fields.update({token(65): {"memo": "cc-test-65", "link": link(66)}}),
], ids=["memo and link swapped", "token as the memo", "address as the memo", "link as a field name", "link as a website name", "link as an entry name", "token as an entry name"])
def test_a_link_pasted_into_the_wrong_place_is_never_printed_by_the_check(tmp_path, monkeypatch, capsys, mistake):
    """What the check prints can be shared, so it shows a name or a memo only when it cannot be a link."""
    fields = setup_fields()
    mistake(fields)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(canarytokens, "TOKEN_HOSTS", (HOST,))
    (tmp_path / "data").mkdir()
    text = "".join(
        f"[{name}]\n" + "".join(f"{json.dumps(key)} = {json.dumps(value)}\n" for key, value in values.items())
        for name, values in fields.items()
    )
    (tmp_path / "data" / "canarytokens.toml").write_text(text)
    (tmp_path / "data" / "canarytokens.toml").chmod(0o600)

    assert canarytokens.main(["check"]) == 1

    output = capsys.readouterr().out
    assert "Not ready" in output and "not shown" in output
    assert "madeup" not in output and f"{HOST}/" not in output and "static" not in output
    checked = review(tmp_path / "data" / "canarytokens.toml", hosts=[HOST])
    assert "madeup" not in repr(checked) and HOST not in repr(checked)


def test_a_file_that_others_can_read_is_refused_before_it_is_read(tmp_path):
    path = write_setup(tmp_path, mode=0o640)

    checked = review(path, hosts=[HOST])

    assert checked.entries == () and checked.names == ()
    assert checked.problems == {"the file": (f"other users of this computer can read it; make it private with: chmod 600 {path}",)}
    path.chmod(0o600)
    assert review(path, hosts=[HOST]).ready


@pytest.mark.parametrize("make, problem", [
    (lambda path: None, "it does not exist; write it with: uv run python -m canarychat.canarytokens init"),
    (lambda path: path.mkdir(mode=0o700), "it is not a plain file"),
    (lambda path: write_setup(path.parent, extra=f'broken = "{link(70)}\n'), "it is not valid TOML at line 1, column"),
    (lambda path: (path.write_bytes(b"\xff\xfe"), path.chmod(0o600)), "it cannot be read as text"),
    (lambda path: write_setup(path.parent, {}, extra='tool = "five"\ncontrol = 1\n'), "tool must hold one table per website"),
])
def test_a_file_that_cannot_be_used_is_named_as_such(tmp_path, make, problem):
    path = tmp_path / "canarytokens.toml"
    make(path)

    checked = review(path, hosts=[HOST])

    assert not checked.ready and checked.entries == ()
    assert problem in all_texts(checked) and "madeup" not in all_texts(checked)


def bait_rows(conn):
    return [
        tuple(row)
        for row in conn.execute(
            "SELECT bait.purpose, bait_value.kind, bait_value.receiver FROM bait JOIN bait_value ON bait_value.bait_id = bait.id ORDER BY bait.id"
        )
    ]


def test_store_puts_each_link_in_the_database_as_one_bait_control_first_and_self_test_last(tmp_path, conn):
    entries = load(write_setup(tmp_path), hosts=[HOST])

    done = store(conn, entries, created_at=at())

    assert bait_rows(conn) == [("control", "link", "canarytokens")] + [("tool", "link", "canarytokens")] * 5 + [("self_test", "link", "canarytokens")]
    assert done.new == ("control", *[f"tool.{site}" for site in SITES], "self_test") and done.already == ()
    assert sorted(done.bait_ids) == sorted(NAMES) and len(set(done.bait_ids.values())) == 7
    assert {row[0] for row in conn.execute("SELECT value FROM bait_value")} == {entry.link for entry in entries}
    # Stored is not sent: no message and no run exists, and the control checks are in place and silent.
    assert conn.execute("SELECT (SELECT count(*) FROM message) + (SELECT count(*) FROM run)").fetchone()[0] == 0
    assert control_status(conn).ok
    report = build_report(conn, now=at(1))
    assert "Control bait: Silent. 1 control bait(s) made, none accessed." in report
    assert "Bait sent to tools: none" in report and "madeup" not in report


def test_storing_again_changes_nothing_and_a_replaced_self_test_link_is_stored_as_new_bait(tmp_path, conn):
    fields = setup_fields()
    first = store(conn, load(write_setup(tmp_path, fields), hosts=[HOST]), created_at=at())

    again = store(conn, load(write_setup(tmp_path, fields), hosts=[HOST]), created_at=at(5))
    fields["self_test"]["link"] = link(80)
    replaced = store(conn, load(write_setup(tmp_path, fields), hosts=[HOST]), created_at=at(60))

    assert again.new == () and set(again.already) == set(NAMES) and again.bait_ids == first.bait_ids
    assert replaced.new == ("self_test",) and len(replaced.already) == 6
    assert conn.execute("SELECT count(*) FROM bait").fetchone()[0] == 8
    assert replaced.bait_ids["self_test"] != first.bait_ids["self_test"]
    assert replaced.bait_ids["control"] == first.bait_ids["control"]


def test_store_refuses_a_link_that_is_already_other_bait_and_stores_nothing(tmp_path, conn):
    fields = setup_fields()
    store(conn, load(write_setup(tmp_path, fields), hosts=[HOST]), created_at=at())
    # The control link, typed in as the link for a website: sending it would end the control.
    fields["control"]["link"], fields["tool.deepai"]["link"] = link(90), link(0)

    with pytest.raises(SetupError, match=r"tool\.deepai: its link is already in the database as other bait \(control\)") as refused:
        store(conn, load(write_setup(tmp_path, fields), hosts=[HOST]), created_at=at(5))

    assert "madeup" not in str(refused.value)
    assert conn.execute("SELECT count(*) FROM bait").fetchone()[0] == 7


@pytest.mark.parametrize("entry, number, stored_as", [("self_test", 1, "self_test"), ("tool.deepai", 0, "control"), ("control", 2, "tool")])
def test_store_refuses_a_token_that_is_already_stored_inside_another_link(tmp_path, conn, entry, number, stored_as):
    """Canarytokens knows a link by its token alone, so the same token with other words around it is the same bait."""
    fields = setup_fields()
    store(conn, load(write_setup(tmp_path, fields), hosts=[HOST]), created_at=at())
    for values in fields.values():
        if values["link"] == link(number):
            values["link"] = link(90)  # the entry that had this token gets a new link
    fields[entry]["link"] = link(number, page="another-name.gif")

    with pytest.raises(SetupError, match=rf"{entry}: the token of its link is already in the database inside another link \(stored as {stored_as} bait\)") as refused:
        store(conn, load(write_setup(tmp_path, fields), hosts=[HOST]), created_at=at(5))

    assert "madeup" not in str(refused.value)
    assert conn.execute("SELECT count(*) FROM bait").fetchone()[0] == 7


def test_the_self_test_note_says_what_to_do_until_the_alarm_is_recorded(tmp_path, conn):
    entries = load(write_setup(tmp_path), hosts=[HOST])
    self_test = store(conn, entries, created_at=at()).bait_ids["self_test"]

    in_time = self_test_note(conn, self_test, now=at(44))
    too_late = self_test_note(conn, self_test, now=at(46))
    record_event(conn, Alert(link(1), "link_open", at(10), '{"memo": "cc-test-1"}'))

    assert "open the self-test link yourself, once, before 2026-12-03T12:45:00.000Z (UTC)" in in_time
    assert "its time ended at 2026-12-03T12:45:00.000Z (UTC)" in too_late and "Make a new self-test link" in too_late
    assert self_test_note(conn, self_test, now=at(46)) == "Self-test: its alarm is recorded. Nothing to do."
    assert self_test_status(conn, now=at(46)).passed
    assert "madeup" not in in_time + too_late


def test_an_access_to_the_stored_control_link_is_a_control_alarm(tmp_path, conn):
    store(conn, load(write_setup(tmp_path), hosts=[HOST]), created_at=at())

    record_event(conn, Alert(link(0), "link_open", at(30), '{"memo": "cc-test-0"}'))

    assert not control_status(conn).ok
    assert "Control bait: ALARM" in build_report(conn, now=at(40))


def test_the_commands_take_the_setup_from_empty_to_stored_without_printing_a_link(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(canarytokens, "TOKEN_HOSTS", (HOST,))

    assert canarytokens.main([]) == 2 and "Usage:" in capsys.readouterr().out
    assert canarytokens.main(["send"]) == 2
    assert canarytokens.main(["check"]) == 1 and "it does not exist" in capsys.readouterr().out
    assert canarytokens.main(["init"]) == 0
    assert canarytokens.main(["init"]) == 1 and "already there and was not changed" in capsys.readouterr().out
    assert canarytokens.main(["store"]) == 1
    empty = capsys.readouterr().out
    assert "Not ready: 7 thing(s) to put right. Nothing was stored and nothing was sent." in empty
    assert not (tmp_path / "data" / "canarychat.sqlite").exists()  # an unfinished setup does not even make the database

    write_setup(tmp_path / "data")
    assert canarytokens.main(["check"]) == 0
    checked = capsys.readouterr().out
    assert checked.count("ready") == 7 and "Ready: 5 website links, 1 control link and 1 self-test link." in checked
    assert not (tmp_path / "data" / "canarychat.sqlite").exists()
    assert canarytokens.main(["store"]) == 0
    stored = capsys.readouterr().out
    assert "Stored as bait: control, tool.deepai, tool.toolbaz, tool.aichatting, tool.chatai, tool.iask, self_test." in stored
    assert "Self-test: open the self-test link yourself, once, before " in stored and "Nothing was sent." in stored
    assert canarytokens.main(["store"]) == 0
    again = capsys.readouterr().out
    assert "Stored as bait: nothing new." in again and "Already stored before: control, " in again

    for output in (empty, checked, stored, again):
        assert "madeup" not in output and "http" not in output
    connection = db.connect(tmp_path / "data" / "canarychat.sqlite")
    assert len(bait_rows(connection)) == 7
    connection.close()


def test_the_store_command_says_why_it_stored_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(canarytokens, "TOKEN_HOSTS", (HOST,))
    fields = setup_fields()
    (tmp_path / "data").mkdir()
    write_setup(tmp_path / "data", fields)
    assert canarytokens.main(["store"]) == 0
    fields["control"]["link"], fields["self_test"]["link"] = link(90), link(0)
    write_setup(tmp_path / "data", fields)
    capsys.readouterr()

    assert canarytokens.main(["store"]) == 1

    assert "Not stored: self_test: its link is already in the database as other bait (control)" in capsys.readouterr().out


def test_the_setup_command_runs_as_a_program(tmp_path):
    done = subprocess.run([sys.executable, "-m", "canarychat.canarytokens", "init"], cwd=tmp_path, capture_output=True, text=True)

    assert done.returncode == 0, done.stderr
    assert stat.S_IMODE((tmp_path / "data" / "canarytokens.toml").stat().st_mode) == 0o600


def test_no_step_of_the_setup_uses_the_network(tmp_path, monkeypatch):
    def refuse(*arguments, **options):
        raise AssertionError("the Canarytokens setup tried to use the network")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(canarytokens, "TOKEN_HOSTS", (HOST,))

    assert canarytokens.main(["init"]) == 0
    write_setup(tmp_path / "data")
    assert canarytokens.main(["check"]) == 0
    assert canarytokens.main(["store"]) == 0
    mail = tmp_path / "data" / "alert.eml"
    mail.write_bytes(alert_mail(when=datetime.now(timezone.utc)))
    mail.chmod(0o600)
    assert canarytokens.main(["self-test", str(mail)]) == 0


def git(*arguments):
    if not (REPO / ".git").exists():
        pytest.skip("not a git checkout")
    return subprocess.run(["git", *arguments], cwd=REPO, capture_output=True, text=True)


def test_the_filled_in_file_can_never_be_committed():
    assert git("check-ignore", "-q", "data/canarytokens.toml").returncode == 0
    assert git("check-ignore", "-q", "canarytokens.toml").returncode == 0  # a copy left in the wrong folder
    assert git("check-ignore", "-q", "data/alerts/self-test.eml").returncode == 0
    assert git("check-ignore", "-q", "self-test.eml").returncode == 0  # a saved alert left in the wrong folder
    assert git("check-ignore", "-q", "src/canarychat/canarytokens.example.toml").returncode == 1


def test_no_committed_file_holds_a_canarytokens_link():
    live_link = re.compile(r"canarytokens\.(com|org)/[^\s\"'<>]*[a-z0-9]{25}")
    for name in git("ls-files").stdout.splitlines():
        path = REPO / name
        if path.is_file() and path.stat().st_size < 2_000_000:
            assert not live_link.search(path.read_text(errors="ignore")), name


# The alert email of the self-test. The texts below follow the alert template of Canarytokens;
# every token, memo and address in them is made up, and 192.0.2.x is an address range kept for examples.

SELF_TEST, CONTROL, DEEPAI = 1, 0, 2  # the index of each entry in NAMES, which is also the number in its made-up link
OUR_IP = "192.0.2.10"
BROWSER = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Firefox/140.0"


def alert_text(index=SELF_TEST, minutes=7, memo=None, ip=OUR_IP, when=None, token_text=None):
    """The plain text of an alert, as the template of Canarytokens writes it."""
    when = when or NOON + timedelta(minutes=minutes)
    memo = f"cc-test-{index}" if memo is None else memo
    return (
        "Your Canarytoken was triggered!\n-------------------------------\n\n"
        f"A Web bug Canarytoken has been triggered by the Source IP {ip}\n\n"
        f"Reminder:\n  {memo}\n\nSource IP:\n  {ip}\n\n"
        f"Date:\n  {when:%Y/%m/%d}\n\nTime:\n  {when:%H:%M} UTC\n\n"
        f"User agent:\n  {BROWSER}\n\n"
        f"Canarytoken ID:\n  {token(index) if token_text is None else token_text}\n\n"
        "Alert History:\n  https://alerts.local-test.invalid/history\n\n"
        "Manage Alert:\n  https://alerts.local-test.invalid/manage\n"
    )


def alert_html(**fields):
    """The same alert as a web page in one line: each label in one cell and its value in the next."""
    lines = [line.strip() for line in alert_text(**fields).splitlines() if line.strip()]
    cells = "".join(f"<td>{line.rstrip(':')}</td>" for line in lines[2:])
    return f"<html><head><title>Time</title><style>td {{ color: red }}</style></head><body><table><tr>{cells}</tr></table></body></html>"


def alert_mail(html_only=False, serial=1, **fields):
    """The alert as a saved email (.eml) with its headers."""
    message = EmailMessage()
    message["From"] = "Alerts <alerts@local-test.invalid>"
    message["To"] = "project@local-test.invalid"
    message["Subject"] = "Canarytokens Alert"
    message["Date"] = "Thu, 03 Dec 2026 12:07:31 +0000"
    message["Message-ID"] = f"<{serial}@local-test.invalid>"
    if html_only:
        message.set_content(alert_html(**fields), subtype="html")
    else:
        message.set_content(alert_text(**fields))
        message.add_alternative(alert_html(**fields), subtype="html")
    return message.as_bytes()


@pytest.fixture
def stored(tmp_path, conn):
    """The seven made-up links, checked and stored at noon. Gives the entries of the setup file."""
    entries = load(write_setup(tmp_path), hosts=[HOST])
    store(conn, entries, created_at=at())
    return entries


def events(conn):
    return [tuple(row) for row in conn.execute("SELECT bait.purpose, event.kind, event.class, event.occurred_at FROM canary_event AS event JOIN bait_value ON bait_value.id = event.bait_value_id JOIN bait ON bait.id = bait_value.bait_id ORDER BY event.id")]


@pytest.mark.parametrize("make", [
    lambda: alert_mail(),
    lambda: alert_mail(html_only=True),
    lambda: alert_text().encode(),  # the text of the alert copied out of a mail program
    lambda: alert_html().encode(),
    lambda: alert_text().replace(":\n  ", ": ").encode(),  # each value on the line of its label
    lambda: alert_text().replace("\n", "\r\n").encode(),
], ids=["email", "email with a web page only", "copied text", "copied web page", "values beside labels", "windows line ends"])
def test_an_alert_is_read_the_same_from_every_form_it_can_be_saved_in(make):
    alert = read_alert(make())

    assert alert.token == token(SELF_TEST) and alert.memo == "cc-test-1"
    assert alert.occurred_at == "2026-12-03T12:07:00.000Z"
    assert alert.source_ip == OUR_IP and alert.client == BROWSER
    assert token(SELF_TEST) not in repr(alert) and OUR_IP not in repr(alert)


def test_the_self_test_alert_is_recorded_on_the_self_test_bait_and_the_self_test_passes(conn, stored):
    before = self_test_status(conn, now=at(10))
    mail = alert_mail()

    done = record_self_test(conn, mail, stored, now=at(10))

    assert before.state == "waiting"
    assert done.new and done.counted and done.occurred_at == at(7) and done.stored_at == at()
    row = conn.execute("SELECT * FROM canary_event WHERE id = ?", (done.event_id,)).fetchone()
    assert (row["kind"], row["class"], row["occurred_at"], row["learned_at"]) == ("link_open", "self_test", at(7), at(10))
    assert (row["source_ip"], row["client"]) == (OUR_IP, BROWSER)
    assert row["raw"] == mail.decode() and "cc-test-1" in row["detail"]  # the email itself is kept, unchanged
    assert events(conn) == [("self_test", "link_open", "self_test", at(7))]
    assert done.bait_id == conn.execute("SELECT id FROM bait WHERE purpose = 'self_test'").fetchone()[0]
    assert self_test_status(conn, now=at(10)).passed
    assert self_test_note(conn, done.bait_id, now=at(10)) == "Self-test: its alarm is recorded. Nothing to do."
    report = build_report(conn, now=at(10))
    assert "Receiver self-test: Passed on 1 of 1 day(s) it was run, last on 2026-12-03. Today: passed." in report
    assert "Control bait: Silent" in report and token(SELF_TEST) not in report and OUR_IP not in report


def test_an_alert_in_the_minute_the_link_was_stored_is_accepted(tmp_path, conn):
    """The alert gives the minute only: a link stored at 12:00:40 and opened at 12:00:50 reads as 12:00."""
    entries = load(write_setup(tmp_path), hosts=[HOST])
    store(conn, entries, created_at=db.utc_text(NOON + timedelta(seconds=40)))

    done = record_self_test(conn, alert_text(minutes=0).encode(), entries, now=at(5))

    assert done.new and done.counted and done.occurred_at == at(0)


@pytest.mark.parametrize("make, reason", [
    (lambda: alert_text(index=77), "unknown alert: its token belongs to no Canarytokens link in the database"),
    (lambda: alert_text(index=CONTROL), "this alert is for the CONTROL link, not the self-test link"),
    (lambda: alert_text(index=DEEPAI), "this alert is for a website link, not the self-test link"),
    (lambda: alert_text(memo="cc-test-0"), "the reminder in the alert is not the memo of the self-test entry"),
    (lambda: alert_text(memo=""), "the alert gives no reminder"),
    (lambda: alert_text(minutes=-3), "before this self-test link was stored"),
    (lambda: alert_text(minutes=-24 * 60), "before this self-test link was stored"),
    (lambda: alert_text(minutes=13), "which has not come yet"),
    (lambda: alert_text(token_text="short"), "the Canarytoken ID in the alert is not a token"),
    (lambda: alert_text(token_text=token(SELF_TEST).upper()), "the Canarytoken ID in the alert is not a token"),
    (lambda: alert_text().replace("Canarytoken ID:", "Token:"), "the alert gives no Canarytoken ID"),
    (lambda: alert_text() + f"Canarytoken ID:\n  {token(CONTROL)}\n", "the alert gives more than one Canarytoken ID"),
    (lambda: alert_text() + "Reminder:\n  cc-test-0\n", "the alert gives more than one reminder"),
    (lambda: alert_text().replace("Time:", "Clock:"), "the alert gives no time"),
    (lambda: alert_text().replace("2026/12/03", "2026/13/45"), "the date and time in the alert cannot be read"),
    (lambda: alert_text().replace("12:07 UTC", "noon"), "the date and time in the alert cannot be read"),
    (lambda: alert_text() + "Date:\n  2026/12/04\n", "the alert gives more than one date"),
    (lambda: "Hello, this is another email.\n", "the alert gives no Canarytoken ID"),
])
def test_an_unknown_or_mismatched_alert_is_refused_and_nothing_is_recorded(conn, stored, make, reason):
    for data in (make().encode(), b"\xff\xfe" + make().encode()):
        with pytest.raises(AlertError) as refused:
            record_self_test(conn, data, stored, now=at(10))

        assert reason in str(refused.value)
        for secret in ("madeup", OUR_IP, HOST, "http://"):
            assert secret not in str(refused.value)
    assert events(conn) == []
    assert control_status(conn).ok and self_test_status(conn, now=at(10)).state == "waiting"


def test_an_alert_is_refused_when_the_setup_file_no_longer_holds_the_link_as_its_self_test(tmp_path, conn, stored):
    fields = setup_fields()
    fields["self_test"]["link"] = link(80)
    replaced = load(write_setup(tmp_path, fields), hosts=[HOST])

    for entries in (replaced, [], [entry for entry in stored if entry.purpose != "self_test"]):
        with pytest.raises(AlertError, match="the setup file does not hold this link as its self-test link"):
            record_self_test(conn, alert_mail(), entries, now=at(10))
    assert events(conn) == []


def test_a_refused_email_with_a_web_page_part_names_the_fault_of_its_text(conn, stored):
    with pytest.raises(AlertError, match="unknown alert"):
        record_self_test(conn, alert_mail(index=77), stored, now=at(10))
    for nothing in (b"", b"  \n"):
        with pytest.raises(AlertError, match="the file is empty"):
            read_alert(nothing)
    with pytest.raises(AlertError, match="the file holds no text that can be read"):
        read_alert(b"From: a@local-test.invalid\nContent-Type: image/png\n\nnot text\n")


def test_the_same_alert_given_again_is_recorded_once(conn, stored):
    first = record_self_test(conn, alert_mail(), stored, now=at(10))

    again = record_self_test(conn, alert_mail(), stored, now=at(11))
    as_text = record_self_test(conn, alert_text().encode(), stored, now=at(12))  # saved a second time, another way
    resent = record_self_test(conn, alert_mail(serial=2), stored, now=at(13))  # the same access in a second email

    assert first.new and not again.new and not as_text.new and not resent.new
    assert {again.event_id, as_text.event_id, resent.event_id} == {first.event_id}
    assert again.counted and as_text.counted
    assert events(conn) == [("self_test", "link_open", "self_test", at(7))]
    assert conn.execute("SELECT learned_at FROM canary_event").fetchone()[0] == at(10)  # the first record stands


def test_a_second_access_is_a_second_event_not_a_duplicate(conn, stored):
    first = record_self_test(conn, alert_mail(), stored, now=at(20))

    another_minute = record_self_test(conn, alert_mail(minutes=9), stored, now=at(20))
    another_address = record_self_test(conn, alert_mail(ip="192.0.2.99"), stored, now=at(20))

    assert another_minute.new and another_address.new
    assert len({first.event_id, another_minute.event_id, another_address.event_id}) == 3
    assert conn.execute("SELECT count(*) FROM canary_event").fetchone()[0] == 3


def test_an_alert_from_after_the_45_minutes_is_recorded_but_is_not_the_self_test(conn, stored):
    done = record_self_test(conn, alert_mail(minutes=50), stored, now=at(55))
    again = record_self_test(conn, alert_mail(minutes=50), stored, now=at(56))

    assert done.new and not done.counted and not again.new and not again.counted
    assert events(conn) == [("self_test", "link_open", None, at(50))]
    assert self_test_status(conn, now=at(55)).state == "failed"
    report = build_report(conn, now=at(55))
    assert "Self-test bait was accessed 1 time(s) outside our own self-test" in report and "Today: failed" in report


@pytest.mark.parametrize("make, reason", [
    (lambda path: None, "does not exist"),
    (lambda path: path.mkdir(), "is not a plain file"),
    (lambda path: (path.write_bytes(alert_mail()), path.chmod(0o644)), "other users of this computer can read"),
    (lambda path: (path.write_bytes(b"x" * 2_000_001), path.chmod(0o600)), "is larger than 2 MB"),
])
def test_a_saved_alert_is_read_only_from_a_private_plain_file_of_a_sane_size(tmp_path, make, reason):
    path = tmp_path / "alert.eml"
    make(path)

    with pytest.raises(AlertError, match=reason):
        read_private_file(path)


def alert_now(index=SELF_TEST, **fields):
    """An alert for this very minute, for the commands, which take the time from the clock."""
    return alert_mail(index=index, when=datetime.now(timezone.utc), **fields)


def save(path, data, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    path.chmod(mode)
    return str(path)


def test_the_self_test_command_records_the_saved_email_once_and_prints_nothing_secret(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(canarytokens, "TOKEN_HOSTS", (HOST,))
    alerts = tmp_path / "data" / "alerts"
    mail = save(alerts / "self-test.eml", alert_now())

    assert canarytokens.main(["self-test"]) == 2 and "self-test FILE" in capsys.readouterr().out
    assert canarytokens.main(["self-test", mail]) == 1
    assert f"Not recorded: the setup file {tmp_path / 'data' / 'canarytokens.toml'} cannot be used: it does not exist" in capsys.readouterr().out
    write_setup(tmp_path / "data")
    assert canarytokens.main(["self-test", mail]) == 1
    assert "there is no database yet" in capsys.readouterr().out
    assert not (tmp_path / "data" / "canarychat.sqlite").exists()
    assert canarytokens.main(["store"]) == 0
    capsys.readouterr()

    assert canarytokens.main(["self-test", str(alerts / "missing.eml")]) == 1
    assert canarytokens.main(["self-test", save(alerts / "open.eml", alert_now(), mode=0o644)]) == 1
    assert canarytokens.main(["self-test", save(alerts / "unknown.eml", alert_now(index=77))]) == 1
    assert canarytokens.main(["self-test", save(alerts / "website.eml", alert_now(index=DEEPAI))]) == 1
    assert canarytokens.main(["self-test", save(alerts / "memo.eml", alert_now(memo="cc-test-5"))]) == 1
    refused = capsys.readouterr().out
    for reason in ("missing.eml does not exist", "chmod 600", "unknown alert", "website link", "is not the memo of the self-test entry"):
        assert reason in refused
    assert refused.count("Not recorded: ") == 5

    assert canarytokens.main(["self-test", mail]) == 0
    recorded = capsys.readouterr().out
    assert "Recorded as event 1: the self-test link (bait 7) was opened at " in recorded
    assert f"Receiver self-test of {db.utc_now()[:10]}: passed." in recorded
    assert canarytokens.main(["self-test", mail]) == 0
    again = capsys.readouterr().out
    assert "Already recorded as event 1. Nothing was added." in again

    for output in (refused, recorded, again):
        for secret in ("madeup", OUR_IP, "http", "Mozilla"):
            assert secret not in output
    connection = db.connect(tmp_path / "data" / "canarychat.sqlite")
    assert events(connection)[0][:3] == ("self_test", "link_open", "self_test") and len(events(connection)) == 1
    connection.close()


def test_the_self_test_command_says_when_an_alert_came_too_late_to_count(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(canarytokens, "TOKEN_HOSTS", (HOST,))
    (tmp_path / "data").mkdir()
    write_setup(tmp_path / "data")
    connection = db.connect(tmp_path / "data" / "canarychat.sqlite")
    an_hour_ago = db.utc_text(datetime.now(timezone.utc) - timedelta(hours=1))
    store(connection, load(tmp_path / "data" / "canarytokens.toml", hosts=[HOST]), created_at=an_hour_ago)
    connection.close()

    assert canarytokens.main(["self-test", save(tmp_path / "data" / "alerts" / "late.eml", alert_now())]) == 1

    output = capsys.readouterr().out
    assert "Recorded as event 1" in output and "It does not count as the self-test" in output
    assert "Make a new self-test link" in output


# An alert for the control link: the control alarm, and with it the safety stop.


def stops(conn):
    return [dict(row) for row in conn.execute("SELECT * FROM safety_stop ORDER BY id")]


def control_bait_id(conn):
    return conn.execute("SELECT id FROM bait WHERE purpose = 'control'").fetchone()[0]


def test_an_alert_for_the_control_link_is_recorded_as_a_control_alarm_and_as_the_cause_of_the_safety_stop(conn, stored):
    mail = alert_mail(index=CONTROL, minutes=20)
    before = sending_blockers(conn, stored)

    done = record_alert(conn, mail, stored, now=at(25))
    again = record_alert(conn, alert_text(index=CONTROL, minutes=20).encode(), stored, now=at(40))  # the same alert, saved another way

    control = control_bait_id(conn)
    assert done == ControlAlarm(event_id=1, new=True, stop_id=1, bait_id=control, occurred_at=at(20), read=True)
    assert again == ControlAlarm(event_id=1, new=False, stop_id=1, bait_id=control, occurred_at=at(20), read=True)
    assert events(conn) == [("control", "link_open", "control_alarm", at(20))]
    event = conn.execute("SELECT source_ip, client, learned_at, raw, detail FROM canary_event").fetchone()
    assert (event["source_ip"], event["client"], event["learned_at"]) == (OUR_IP, BROWSER, at(25))
    assert event["raw"] == mail.decode() and event["detail"] == "Canarytokens alert email, reminder cc-test-0"
    # The cause is on record exactly: which bait, which access, when.
    assert stops(conn) == [dict(
        id=1, reason="control_alarm", recorded_at=at(25), bait_id=control, canary_event_id=1, run_id=None,
        capture_flow_id=None, requests=None,
        detail=f"control bait, which is sent to nobody, was accessed: link_open at {at(20)}",
    )]
    assert not control_status(conn).ok
    assert before == ["the alarm of the self-test link is not recorded, so nothing shows that an alarm would reach us (CANARYTOKENS-SETUP.md step 5)"]
    blockers = sending_blockers(conn, stored)
    assert blockers[0] == (
        f"a control alarm is recorded: the control bait (bait {control}), which is sent to nobody, was accessed at {at(20)} "
        f"(canary event 1) (safety stop 1, recorded {at(25)}); no bait is sent from this database again"
    )
    assert "madeup" not in " ".join(blockers) and OUR_IP not in " ".join(blockers)


def test_a_second_access_to_the_control_link_is_a_second_cause(conn, stored):
    record_alert(conn, alert_mail(index=CONTROL, minutes=20), stored, now=at(25))

    later = record_alert(conn, alert_mail(index=CONTROL, minutes=31, ip="192.0.2.99"), stored, now=at(35))

    assert (later.event_id, later.new, later.stop_id) == (2, True, 2)
    assert [(stop["canary_event_id"], stop["recorded_at"]) for stop in stops(conn)] == [(1, at(25)), (2, at(35))]


@pytest.mark.parametrize("make, read", [
    (lambda: alert_text(index=CONTROL, memo="some other reminder"), True),
    (lambda: alert_text(index=CONTROL, memo=""), False),
    (lambda: alert_text(index=CONTROL, minutes=-24 * 60), True),  # before the link was stored, by the alert's clock
    (lambda: alert_text(index=CONTROL, minutes=600), True),  # a time that has not come yet
    (lambda: alert_text(index=CONTROL).replace("Date:", "Day:"), False),
    (lambda: f"Something opened {link(CONTROL)} today.", False),
    (lambda: f"an alert that was cut off ... {token(CONTROL)}", False),
    (lambda: alert_html(index=CONTROL), True),
], ids=["another reminder", "no reminder", "too early", "too late", "no date", "only the link", "only the token", "web page"])
def test_nothing_about_an_alert_for_the_control_link_keeps_it_from_stopping_the_sending(conn, stored, make, read):
    """A self-test alert is refused for each of these. For the control link they change nothing: something has the link."""
    done = record_alert(conn, make().encode(), entries=(), now=at(30), setup_problem="the setup file cannot be used")

    assert isinstance(done, ControlAlarm) and done.new and done.read == read
    assert done.occurred_at == (at(30) if not read else done.occurred_at)
    assert events(conn)[0][:3] == ("control", "link_open", "control_alarm")
    assert [(stop["reason"], stop["bait_id"], stop["canary_event_id"]) for stop in stops(conn)] == [("control_alarm", control_bait_id(conn), 1)]
    assert "a control alarm is recorded" in sending_blockers(conn, stored)[0]
    # The same file again adds nothing, also when its time could not be read.
    assert not record_alert(conn, make().encode(), entries=(), now=at(50)).new and len(stops(conn)) == 1


def test_an_alert_that_names_no_stored_link_is_still_refused_and_stops_nothing(conn, stored):
    for data in (alert_text(index=77), "nothing that is an alert", alert_text(index=DEEPAI)):
        with pytest.raises(AlertError):
            record_alert(conn, data.encode(), stored, now=at(30))
    with pytest.raises(AlertError, match="the setup file cannot be used"):
        record_alert(conn, alert_text().encode(), stored, now=at(30), setup_problem="the setup file cannot be used")

    assert events(conn) == [] and stops(conn) == []
    assert record_alert(conn, alert_text().encode(), stored, now=at(30)).counted  # the self-test goes the same way as before


def test_the_alert_command_records_a_control_alarm_loudly_and_prints_nothing_secret(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(canarytokens, "TOKEN_HOSTS", (HOST,))
    alerts = tmp_path / "data" / "alerts"
    mail = save(alerts / "control.eml", alert_now(index=CONTROL))
    setup = write_setup(tmp_path / "data")
    assert canarytokens.main(["store"]) == 0
    capsys.readouterr()

    assert canarytokens.main(["alert", mail]) == 1
    first = capsys.readouterr().out
    assert canarytokens.main(["self-test", mail]) == 1  # the older name of the command does the same
    again = capsys.readouterr().out
    setup.unlink()  # the control alarm needs no setup file
    assert canarytokens.main(["alert", save(alerts / "cut.txt", f"cut off ... {token(CONTROL)}".encode())]) == 1
    without_file = capsys.readouterr().out

    assert "CONTROL ALARM. Recorded as event 1: the control link (bait 1) was opened at " in first
    assert "Safety stop 1 is on record: no bait is sent from this database again, by any command." in first
    assert "Send and publish nothing" in first
    assert "CONTROL ALARM. Already recorded as event 1. Nothing was added." in again and "Safety stop 1 is on record" in again
    assert "CONTROL ALARM. Recorded as event 2: the control link (bait 1) was opened; the alert was recorded at " in without_file
    assert "Safety stop 2 is on record" in without_file
    for output in (first, again, without_file):
        for secret in ("madeup", OUR_IP, "http", "Mozilla"):
            assert secret not in output
    connection = db.connect(tmp_path / "data" / "canarychat.sqlite")
    assert [event[:3] for event in events(connection)] == [("control", "link_open", "control_alarm")] * 2
    assert [stop["reason"] for stop in stops(connection)] == ["control_alarm"] * 2
    assert "Control bait: ALARM" in build_report(connection)
    connection.close()
    # Storing links after the stop says that nothing can be sent from this database.
    write_setup(tmp_path / "data")
    assert canarytokens.main(["store"]) == 0
    assert "No bait can be sent from this database: a control alarm is recorded" in capsys.readouterr().out
