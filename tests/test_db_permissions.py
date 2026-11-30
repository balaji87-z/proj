"""The database file is this user's alone: who may read or write it is checked each time it is opened.

Only files in a test folder are used. The websites are stand-ins, and every link is made up.
"""

import json
import os
import re
import sqlite3
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from test_bait_sending import fake_sites, record_the_self_test  # noqa: F401  (fake_sites is a fixture)

from canarychat import canarytokens, db, owners, runner

HERE = Path(__file__).parent
OLD_SCHEMAS = {1: HERE / "schema-v1.sql", 2: HERE / "schema-v2.sql"}
UNSAFE_MODES = [0o604, 0o602, 0o640, 0o620, 0o644, 0o660, 0o666, 0o606, 0o601, 0o610, 0o777]
BESIDE = ("-journal", "-wal", "-shm")


def mode_of(path):
    return stat.S_IMODE(Path(path).stat().st_mode)


def new_database(path, mode=0o600):
    """An up-to-date database with one record in it, left with these permissions."""
    conn = db.connect(path)
    with conn:
        conn.execute("INSERT INTO bait (purpose, created_at) VALUES ('control', ?)", (db.utc_now(),))
    conn.close()
    path.chmod(mode)
    return path


def old_database(path, version, mode=0o600):
    """A database as an older version of the code left it, with one record in it."""
    old = sqlite3.connect(path)
    old.executescript(OLD_SCHEMAS[version].read_text())
    old.execute("INSERT INTO bait (purpose, created_at) VALUES ('control', ?)", (db.utc_now(),))
    old.commit()
    old.close()
    path.chmod(mode)
    return path


def version_of(path):
    check = sqlite3.connect(path)
    try:
        return check.execute("PRAGMA user_version").fetchone()[0]
    finally:
        check.close()


def left_beside(path):
    return sorted(file.name for file in path.parent.iterdir() if file.name != path.name)


@pytest.fixture
def umask():
    """Sets what new files are allowed to be opened up to, and puts it back."""
    before = os.umask(0o022)

    def set_to(value):
        os.umask(value)

    yield set_to
    os.umask(before)


# An existing file that others can read or write.


@pytest.mark.parametrize("mode", UNSAFE_MODES, ids=lambda mode: f"{mode:03o}")
def test_an_existing_database_that_others_can_reach_is_refused_and_left_as_it_was(tmp_path, mode):
    path = new_database(tmp_path / "test.sqlite", mode)
    before = path.read_bytes()

    with pytest.raises(db.UnsafeDatabase, match=rf"its permissions are {mode:03o}\), so it is not used; .*chmod 600 ") as refused:
        db.connect(path)

    assert str(path) in str(refused.value)
    assert path.read_bytes() == before and mode_of(path) == mode  # not opened, not changed, not quietly made private
    assert left_beside(path) == []


@pytest.mark.parametrize("version", OLD_SCHEMAS)
@pytest.mark.parametrize("mode", [0o644, 0o660, 0o606])
def test_an_older_database_that_others_can_reach_is_refused_before_it_is_brought_up_to_date(tmp_path, version, mode):
    path = old_database(tmp_path / "old.sqlite", version, mode)
    before = path.read_bytes()

    with pytest.raises(db.UnsafeDatabase, match="chmod 600"):
        db.connect(path)

    assert path.read_bytes() == before and mode_of(path) == mode
    assert version_of(path) == version


def test_an_empty_file_that_others_can_reach_is_not_filled_with_tables(tmp_path):
    path = tmp_path / "test.sqlite"
    path.touch(mode=0o666)
    path.chmod(0o666)

    with pytest.raises(db.UnsafeDatabase):
        db.connect(path)

    assert path.read_bytes() == b"" and mode_of(path) == 0o666


@pytest.mark.parametrize("ending", BESIDE)
def test_a_file_that_sqlite_keeps_beside_the_database_must_be_private_too(tmp_path, ending):
    path = new_database(tmp_path / "test.sqlite")
    beside = tmp_path / f"test.sqlite{ending}"
    beside.write_bytes(b"")
    beside.chmod(0o644)

    with pytest.raises(db.UnsafeDatabase, match=re.escape(f"{beside} is open to other users")):
        db.connect(path)

    beside.chmod(0o600)
    db.connect(path).close()


def test_a_database_that_belongs_to_another_user_is_refused(tmp_path, monkeypatch):
    path = new_database(tmp_path / "test.sqlite")
    monkeypatch.setattr(os, "geteuid", lambda: path.stat().st_uid + 1)

    with pytest.raises(db.UnsafeDatabase, match="belongs to another user"):
        db.connect(path)


def test_a_link_is_judged_by_the_file_it_leads_to(tmp_path):
    target = new_database(tmp_path / "real.sqlite")
    path = tmp_path / "test.sqlite"
    path.symlink_to(target)
    db.connect(path).close()

    target.chmod(0o644)
    with pytest.raises(db.UnsafeDatabase, match="chmod 600"):
        db.connect(path)

    target.unlink()
    with pytest.raises(db.UnsafeDatabase, match="a link to a file that does not exist"):
        db.connect(path)
    assert not target.exists()  # nothing was created where the link points


def test_a_folder_in_the_place_of_the_database_is_refused(tmp_path):
    path = tmp_path / "test.sqlite"
    path.mkdir(mode=0o700)

    with pytest.raises(db.UnsafeDatabase, match="is not a file"):
        db.connect(path)


def test_a_database_opened_up_while_it_was_being_opened_is_not_handed_out(tmp_path, monkeypatch):
    path = new_database(tmp_path / "test.sqlite")
    real_connect = sqlite3.connect

    def connect_and_open_up(*arguments, **options):
        path.chmod(0o644)
        return real_connect(*arguments, **options)

    monkeypatch.setattr(sqlite3, "connect", connect_and_open_up)
    with pytest.raises(db.UnsafeDatabase):
        db.connect(path)
    monkeypatch.undo()

    # The connection was closed: the file is free at once.
    check = sqlite3.connect(path, timeout=0)
    check.execute("INSERT INTO bait (purpose, created_at) VALUES ('control', ?)", (db.utc_now(),))
    check.commit()
    check.close()


# An existing file that is the owner's alone.


@pytest.mark.parametrize("mode", [0o600, 0o700])
def test_a_private_database_is_opened_and_keeps_its_records_and_its_permissions(tmp_path, mode):
    path = new_database(tmp_path / "test.sqlite", mode)

    conn = db.connect(path)
    with conn:
        conn.execute("INSERT INTO bait (purpose, created_at) VALUES ('self_test', ?)", (db.utc_now(),))
    assert [row[0] for row in conn.execute("SELECT purpose FROM bait ORDER BY id")] == ["control", "self_test"]
    conn.close()

    assert mode_of(path) == mode
    assert left_beside(path) == []


def test_a_private_database_that_its_owner_may_only_read_is_opened_for_reading(tmp_path):
    path = new_database(tmp_path / "test.sqlite", 0o400)

    conn = db.connect(path)
    assert conn.execute("SELECT purpose FROM bait").fetchone()[0] == "control"
    conn.close()

    assert mode_of(path) == 0o400


def test_an_empty_private_file_is_not_made_into_a_database_and_stays_empty_and_private(tmp_path):
    """It may be what is left of a database. Only a file that the program made itself gets the tables."""
    path = tmp_path / "test.sqlite"
    path.touch(mode=0o600)

    with pytest.raises(db.DamagedDatabase, match="an empty file where a database is expected"):
        db.connect(path)

    assert path.read_bytes() == b"" and mode_of(path) == 0o600 and left_beside(path) == []


# A new file.


@pytest.mark.parametrize("allowed", [0o000, 0o002, 0o022, 0o077], ids=lambda value: f"umask-{value:03o}")
def test_a_new_database_is_private_whatever_new_files_are_allowed_to_be(tmp_path, umask, allowed):
    umask(allowed)
    path = tmp_path / "store" / "test.sqlite"

    conn = db.connect(path)

    assert mode_of(path) == 0o600
    assert mode_of(path.parent) == 0o700
    # While a record is being written SQLite keeps a second file beside the database. It is private too.
    conn.execute("INSERT INTO bait (purpose, created_at) VALUES ('control', ?)", (db.utc_now(),))
    journal = path.with_name("test.sqlite-journal")
    assert journal.exists() and mode_of(journal) == 0o600
    conn.commit()
    conn.close()
    assert mode_of(path) == 0o600 and left_beside(path) == []
    db.connect(path).close()  # and the file it made is one it accepts


def test_the_database_command_makes_a_private_file_and_refuses_one_that_is_not(tmp_path):
    def command(name):
        return subprocess.run([sys.executable, "-m", "canarychat.db", name], cwd=tmp_path, capture_output=True, text=True)

    made = command("new.sqlite")
    assert made.returncode == 0, made.stderr
    assert mode_of(tmp_path / "new.sqlite") == 0o600

    (tmp_path / "new.sqlite").chmod(0o640)
    refused = command("new.sqlite")
    assert refused.returncode == 1 and refused.stdout == ""
    assert refused.stderr.startswith("Not opened: new.sqlite is open to other users of this computer (its permissions are 640)")
    assert "Traceback" not in refused.stderr


# Bringing an older database up to date.


@pytest.mark.parametrize("version", OLD_SCHEMAS)
@pytest.mark.parametrize("allowed", [0o000, 0o022], ids=lambda value: f"umask-{value:03o}")
def test_bringing_a_database_up_to_date_keeps_it_private(tmp_path, umask, version, allowed):
    umask(allowed)
    path = old_database(tmp_path / "old.sqlite", version)
    identity = (path.stat().st_ino, path.stat().st_dev)

    conn = db.connect(path)

    assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
    assert conn.execute("SELECT purpose FROM bait").fetchone()[0] == "control"
    conn.close()
    assert mode_of(path) == 0o600
    assert (path.stat().st_ino, path.stat().st_dev) == identity  # the same file, not a looser copy in its place
    assert left_beside(path) == []  # and no copy or working file is left next to it


@pytest.mark.parametrize("version", OLD_SCHEMAS)
def test_the_files_sqlite_writes_during_an_update_are_private(tmp_path, monkeypatch, umask, version):
    umask(0o000)
    path = old_database(tmp_path / "old.sqlite", version)
    seen = []
    real_connect = sqlite3.connect

    def connect_and_watch(*arguments, **options):
        conn = real_connect(*arguments, **options)
        conn.create_function("look", 0, lambda: seen.extend((file.name, mode_of(file)) for file in tmp_path.iterdir()) or 0)
        return conn

    monkeypatch.setattr(sqlite3, "connect", connect_and_watch)
    for step in range(version, db.SCHEMA_VERSION):
        monkeypatch.setitem(db._MIGRATIONS, step, db._MIGRATIONS[step] + "\nSELECT look();\n")

    db.connect(path).close()

    assert ("old.sqlite-journal", 0o600) in seen
    assert {mode for _, mode in seen} == {0o600}


def test_an_update_that_opens_the_file_up_is_not_accepted(tmp_path, monkeypatch):
    """No step does this. If one ever did, the database would be refused, not used."""
    path = old_database(tmp_path / "old.sqlite", 2)
    real_connect = sqlite3.connect

    def connect_with_a_careless_step(*arguments, **options):
        conn = real_connect(*arguments, **options)
        conn.create_function("open_up", 0, lambda: path.chmod(0o644) or 0)
        return conn

    monkeypatch.setattr(sqlite3, "connect", connect_with_a_careless_step)
    monkeypatch.setitem(db._MIGRATIONS, 2, db._MIGRATIONS[2] + "\nSELECT open_up();\n")

    with pytest.raises(db.UnsafeDatabase, match="its permissions are 644"):
        db.connect(path)


def test_a_failed_update_leaves_the_permissions_as_they_were(tmp_path, monkeypatch):
    path = old_database(tmp_path / "old.sqlite", 1)
    monkeypatch.setitem(db._MIGRATIONS, 1, db._MIGRATIONS[1] + "\nCREATE TABLE tool (id INTEGER);\n")

    with pytest.raises(RuntimeError, match="nothing was changed"):
        db.connect(path)

    assert mode_of(path) == 0o600 and left_beside(path) == []


# Every command.


def in_process(program, *arguments):
    return lambda capsys: (program.main(list(arguments)), capsys.readouterr().out)


def as_a_program(module, *arguments):
    def run(capsys):
        done = subprocess.run([sys.executable, "-m", module, *arguments], capture_output=True, text=True)
        return done.returncode, done.stdout + done.stderr

    return run


COMMANDS = {
    "db": as_a_program("canarychat.db"),
    "report": as_a_program("canarychat.reports"),
    "result": as_a_program("canarychat.reports", "result"),
    "owners label": in_process(owners, "label"),
    "owners record": in_process(owners, "record", "ads.example", "Example Ads Ltd", "its legal notice"),
    "owners withdraw": in_process(owners, "withdraw", "ads.example", "the notice names another company"),
    "canarytokens store": in_process(canarytokens, "store"),
    "canarytokens self-test": in_process(canarytokens, "self-test", "data/self-test.eml"),
    "canarytokens alert": in_process(canarytokens, "alert", "data/self-test.eml"),
    "runner plan": in_process(runner, "--plan"),
    "runner send-bait": in_process(runner, "--send-bait", "all"),
    "runner check": in_process(runner),
    "runner check of one site": in_process(runner, "deepai"),
}


@pytest.fixture
def ready_folder(tmp_path, fake_sites, capsys):
    """A folder where every command has all it needs: stored links, today's self-test and its saved alert, an ownership list."""
    record_the_self_test(tmp_path)
    (tmp_path / "data" / "owners").mkdir()
    owners.list_path().write_text(json.dumps({"Example Ads Ltd": {"properties": ["ads.example"]}}))
    capsys.readouterr()
    return db.default_path()


@pytest.mark.parametrize("command", COMMANDS)
@pytest.mark.parametrize("mode", [0o644, 0o620], ids=["others-can-read", "others-can-write"])
def test_every_command_refuses_a_database_that_others_can_reach(ready_folder, fake_sites, capsys, command, mode):
    ready_folder.chmod(mode)
    before = ready_folder.read_bytes()
    files = sorted(str(file) for file in ready_folder.parent.rglob("*"))

    code, output = COMMANDS[command](capsys)

    assert code == 1
    assert f"is open to other users of this computer (its permissions are {mode:03o}), so it is not used" in output
    assert f"chmod 600 {db.default_path()}" in output
    assert "Traceback" not in output
    assert ready_folder.read_bytes() == before and mode_of(ready_folder) == mode
    assert sorted(str(file) for file in ready_folder.parent.rglob("*")) == files  # no report, no traffic, nothing new
    assert fake_sites.opened == [] and fake_sites.received == {}  # and no website was opened


@pytest.mark.parametrize("command", [name for name in COMMANDS if name != "owners record"])
def test_the_same_commands_use_the_database_once_it_is_private(ready_folder, fake_sites, capsys, command):
    """So the refusal above is the permissions and nothing else in the folder."""
    if command == "owners withdraw":
        assert owners.main(["record", "other.example", "Example Ads Ltd", "its legal notice"]) == 0
        code, output = in_process(owners, "withdraw", "other.example", "the notice names another company")(capsys)
    else:
        code, output = COMMANDS[command](capsys)

    assert "is not used" not in output
    # The result is written, and says that the check of release 1 is not passed: no bait has been sent here.
    assert code == (1 if command == "result" else 0), output
    assert mode_of(ready_folder) == 0o600


def test_no_part_of_the_program_opens_a_database_except_through_the_check():
    opened = [
        file.name
        for file in sorted((HERE.parent / "src" / "canarychat").rglob("*.py"))
        if re.search(r"sqlite3\s*\.\s*connect\s*\(|from sqlite3 import|sqlite3 as ", file.read_text())
    ]
    assert opened == ["db.py"]
