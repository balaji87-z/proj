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
from pathlib import Path

import pytest

from canarychat import canarytokens, db
from canarychat.adapters.sites import SITES
from canarychat.canarytokens import (
    SetupError,
    init,
    load,
    review,
    self_test_note,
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


def git(*arguments):
    if not (REPO / ".git").exists():
        pytest.skip("not a git checkout")
    return subprocess.run(["git", *arguments], cwd=REPO, capture_output=True, text=True)


def test_the_filled_in_file_can_never_be_committed():
    assert git("check-ignore", "-q", "data/canarytokens.toml").returncode == 0
    assert git("check-ignore", "-q", "canarytokens.toml").returncode == 0  # a copy left in the wrong folder
    assert git("check-ignore", "-q", "src/canarychat/canarytokens.example.toml").returncode == 1


def test_no_committed_file_holds_a_canarytokens_link():
    live_link = re.compile(r"canarytokens\.(com|org)/[^\s\"'<>]*[a-z0-9]{25}")
    for name in git("ls-files").stdout.splitlines():
        path = REPO / name
        if path.is_file() and path.stat().st_size < 2_000_000:
            assert not live_link.search(path.read_text(errors="ignore")), name
