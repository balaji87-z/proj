"""A database file that is damaged, or that this code does not know, is found by reading it only and left as it is.

Only files in a test folder are used. Every record is a dummy: the tool, the hosts and the bait values are made
up, on names that cannot resolve. The websites of the commands are stand-ins, and nothing is sent anywhere.
"""

import hashlib
import os
import signal
import sqlite3
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from test_bait_sending import fake_sites  # noqa: F401  (a fixture)
from test_db_permissions import COMMANDS, in_process, ready_folder  # noqa: F401  (ready_folder is a fixture)

from canarychat import db, runner

HERE = Path(__file__).parent
OLD_SCHEMAS = {version: HERE / f"schema-v{version}.sql" for version in (1, 2, 3)}
T = "2026-12-03T09:15:02.123Z"
PAGE = 4096
RECORDS = 120
# In every dummy bait value. No word about a database may hold it.
MARK = "dummy-bait-value"


def fill(conn):
    """Dummy records, enough of them to spread over a number of pages."""
    conn.execute(
        "INSERT INTO tool (name, type, address, tool_group, status, added_at) "
        "VALUES ('ExampleChat', 'website', 'https://chat.example.invalid', 'target', 'active', '2026-12-01')"
    )
    conn.execute("INSERT INTO run (tool_id, started_at, adapter, adapter_version) VALUES (1, ?, 'web', '1')", (T,))
    for number in range(RECORDS):
        conn.execute("INSERT INTO bait (purpose, created_at) VALUES ('tool', ?)", (T,))
        conn.execute(
            "INSERT INTO bait_value (bait_id, kind, value, receiver) VALUES (?, 'link', ?, 'dummy')",
            (number + 1, f"https://{MARK}-{number}.example.invalid/"),
        )
        conn.execute(
            "INSERT INTO capture_flow (run_id, time, method, host, path, raw_ref) VALUES (1, ?, 'GET', ?, ?, 'dummy')",
            (T, f"cdn{number}.example.invalid", "/dummy" * 40),
        )


def database(path):
    """A sound, up-to-date database with dummy records in it."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    conn = db.connect(path)
    with conn:
        fill(conn)
    conn.close()
    return path


def old_database(path, version):
    """A sound database as an older version of the code left it, with dummy records in it."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    old = sqlite3.connect(path)
    old.executescript(OLD_SCHEMAS[version].read_text())
    fill(old)
    old.commit()
    old.close()
    path.chmod(0o600)
    return path


def by_hand(path, *statements):
    """Change a database the way another program would: none of the rules of db.connect apply."""
    conn = sqlite3.connect(path)
    for statement in statements:
        conn.execute(statement)
    conn.commit()
    conn.close()


def write_over(path, at, data):
    with open(path, "r+b") as file:
        file.seek(at)
        file.write(data)


def as_it_is(folder):
    """Everything in a folder that a command could change: each file with its content, permissions and time of
    last change, and the folder itself, whose time changes when a file is made in it or taken out of it."""
    found = {".": (None, stat.S_IMODE(folder.stat().st_mode), folder.stat().st_mtime_ns)}
    for file in sorted(folder.rglob("*")):
        status = file.lstat()
        content = hashlib.sha256(file.read_bytes()).hexdigest() if file.is_file() else None
        found[str(file.relative_to(folder))] = (content, stat.S_IMODE(status.st_mode), status.st_mtime_ns)
    return found


def count(path, table="bait"):
    conn = sqlite3.connect(path)
    try:
        return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    finally:
        conn.close()


@pytest.fixture
def path(tmp_path):
    return tmp_path / "store" / "test.sqlite"


# A sound database.


def test_a_sound_database_is_found_sound_and_is_only_read(path):
    database(path)
    before = as_it_is(path.parent)

    health = db.examine(path)

    assert health == db.Health(path, version=db.SCHEMA_VERSION) and health.sound
    assert as_it_is(path.parent) == before


def test_a_sound_database_is_opened_as_before_with_its_records_and_without_a_word(path, capsys):
    database(path)
    before = as_it_is(path.parent)

    conn = db.connect(path)

    assert conn.execute("SELECT count(*) FROM bait_value").fetchone()[0] == RECORDS
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    conn.close()
    assert as_it_is(path.parent) == before  # opening it writes nothing
    assert capsys.readouterr() == ("", "")


def test_the_look_at_a_database_opens_it_read_only(path, monkeypatch):
    database(path)
    opened, real_connect = [], sqlite3.connect

    def connect(name, *more, **options):
        opened.append((str(name), options.get("uri")))
        return real_connect(name, *more, **options)

    monkeypatch.setattr(sqlite3, "connect", connect)

    db.examine(path)

    assert opened == [(f"{path.as_uri()}?mode=ro", True)]


def test_a_database_that_cannot_be_written_to_at_all_can_still_be_looked_at(path):
    database(path)
    path.chmod(0o400)
    path.parent.chmod(0o500)
    try:
        before = as_it_is(path.parent)
        assert db.examine(path).sound
        assert as_it_is(path.parent) == before
    finally:
        path.parent.chmod(0o700)


def test_a_database_in_a_folder_with_signs_that_mean_something_in_an_address_is_looked_at(tmp_path):
    path = database(tmp_path / "odd %41 #x?y" / "a b#c?d%20.sqlite")

    assert db.examine(path).sound
    assert [file.name for file in path.parent.iterdir()] == [path.name]


# A damaged database.


def an_index_that_no_longer_fits_its_table(path):
    by_hand(
        path,
        "PRAGMA writable_schema = ON",
        "UPDATE sqlite_master SET sql = replace(sql, '(run_id)', '(host)') WHERE name = 'capture_flow_run'",
    )


def a_record_without_a_value_it_must_have(path):
    by_hand(
        path,
        "PRAGMA writable_schema = ON",
        "UPDATE sqlite_master SET sql = replace(sql, 'sender_ip       TEXT,', 'sender_ip       TEXT NOT NULL,') WHERE name = 'run'",
    )


def a_record_that_points_to_nothing(path):
    # Written without the check of links that db.connect turns on.
    by_hand(path, f"INSERT INTO run (tool_id, started_at, adapter, adapter_version) VALUES (99, '{T}', 'web', '1')")


DAMAGE = {
    "not a database at all": lambda path: path.write_bytes(b"These are notes, not a database.\n" * 40),
    "its first bytes written over": lambda path: write_over(path, 0, b"X" * 16),
    "cut off in the middle": lambda path: os.truncate(path, path.stat().st_size // 2),
    "cut off inside a page": lambda path: os.truncate(path, path.stat().st_size // 2 + 1000),
    "cut off after 50 bytes": lambda path: os.truncate(path, 50),
    "emptied": lambda path: os.truncate(path, 0),
    "a page of records written over": lambda path: write_over(path, PAGE * 5, bytes(range(256)) * (PAGE // 256)),
    "its second page blanked": lambda path: write_over(path, PAGE, bytes(PAGE)),
    "its last page blanked": lambda path: write_over(path, path.stat().st_size - PAGE, bytes(PAGE)),
    "an index that no longer fits its table": an_index_that_no_longer_fits_its_table,
    "a record without a value it must have": a_record_without_a_value_it_must_have,
    "a record that points to nothing": a_record_that_points_to_nothing,
}


@pytest.mark.parametrize("damage", DAMAGE)
def test_a_damaged_database_is_found_by_reading_it_and_is_left_exactly_as_it_was(path, damage):
    database(path)
    DAMAGE[damage](path)
    before = as_it_is(path.parent)

    health = db.examine(path)

    assert health.damage and not health.sound and not health.unfinished_write
    assert MARK not in " ".join(health.damage)
    assert as_it_is(path.parent) == before


@pytest.mark.parametrize("damage", DAMAGE)
def test_a_damaged_database_is_refused_and_not_repaired_replaced_or_removed(path, damage):
    database(path)
    DAMAGE[damage](path)
    before = as_it_is(path.parent)

    for _ in range(2):  # the second time too: the first left no new database in its place
        with pytest.raises(db.DamagedDatabase) as refused:
            db.connect(path)
        assert f"{path} is damaged, so it is not used: " in str(refused.value)
        assert "nothing was repaired, replaced or removed, and no new database was made in its place" in str(refused.value)
        assert MARK not in str(refused.value)
        assert as_it_is(path.parent) == before


@pytest.mark.parametrize("damage", ["emptied", "cut off after 50 bytes", "not a database at all"])
def test_what_is_left_of_a_database_never_becomes_a_new_empty_database(path, damage):
    """SQLite itself takes a file of a few bytes, or of none, for a database with nothing in it yet."""
    database(path)
    DAMAGE[damage](path)
    left = path.read_bytes()

    with pytest.raises(db.DamagedDatabase):
        db.connect(path)

    assert path.read_bytes() == left
    assert not left.startswith(b"SQLite format 3") or len(left) == 50


def test_the_findings_say_what_is_damaged(path):
    database(path)
    an_index_that_no_longer_fits_its_table(path)
    a_record_that_points_to_nothing(path)
    by_hand(path, f"INSERT INTO message (run_id, bait_id, template, text_sent, sent_at) VALUES (1, 999, 't', 'dummy', '{T}')")
    by_hand(path, f"INSERT INTO message (run_id, bait_id, template, text_sent, sent_at) VALUES (77, 998, 't', 'dummy', '{T}')")

    damage = db.examine(path).damage

    assert "row 1 missing from index capture_flow_run" in damage
    assert "1 record(s) of run point to a record of tool that does not exist" in damage
    assert "2 record(s) of message point to a record of bait that does not exist" in damage
    assert "1 record(s) of message point to a record of run that does not exist" in damage


def test_a_check_that_breaks_off_keeps_what_it_found_until_then(path):
    database(path)
    DAMAGE["a page of records written over"](path)

    damage = db.examine(path).damage

    assert damage[0] == "SQLite cannot read it: database disk image is malformed"  # where the check broke off
    assert any(finding.startswith("Tree ") for finding in damage[1:])  # and what it had found before
    assert all("\n" not in finding and len(finding) <= 203 for finding in damage)


def test_a_refusal_names_the_first_finding_and_how_many_more_there_are(path):
    database(path)
    a_record_that_points_to_nothing(path)
    with pytest.raises(db.DamagedDatabase, match=r"of tool that does not exist; it was only read"):
        db.connect(path)

    an_index_that_no_longer_fits_its_table(path)
    more = len(db.examine(path).damage) - 1
    with pytest.raises(db.DamagedDatabase, match=rf"\(and {more} more finding\(s\)\); it was only read") as refused:
        db.connect(path)
    assert f"uv run python -m canarychat.db --check {path}" in str(refused.value)


def test_words_of_sqlite_are_printed_on_one_line_without_a_link_and_not_at_length():
    words = f"malformed database schema (https://{MARK}-1.example.invalid/x?y=1)\n - \x00odd\x07 " + "long " * 100

    plain = db._plain(words)

    assert plain.startswith("malformed database schema ((link left out) - odd long long")
    assert MARK not in plain and len(plain) == 203 and plain.isprintable()


# A database this code does not know.


def with_the_tables_of_version_3(path, version):
    old_database(path, 3)
    by_hand(path, f"PRAGMA user_version = {version}")


def another_programs_database(path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    by_hand(path, "CREATE TABLE notes (text)", "INSERT INTO notes VALUES ('dummy')")
    path.chmod(0o600)


def a_file_of_sqlite_with_nothing_in_it(path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    by_hand(path, "VACUUM")
    path.chmod(0o600)


def changed(*statements):
    return lambda path: by_hand(database(path), *statements)


def with_a_log_beside_it(content):
    """A file with the name of SQLite's write-ahead log, put beside a sound database by another program."""

    def make(path):
        log = database(path).with_name(path.name + "-wal")
        log.write_bytes(content)
        log.chmod(0o600)

    return make


EXTRA_RULE = "CREATE TRIGGER extra AFTER INSERT ON tool BEGIN SELECT 1; END"

# name -> how the file is made, and words of the reason
UNSUPPORTED = {
    "the next version": (changed(f"PRAGMA user_version = {db.SCHEMA_VERSION + 1}"), "it has schema version 5, and this code knows versions 1 to 4"),
    "a far later version": (changed("PRAGMA user_version = 999"), "it has schema version 999, and this code knows versions 1 to 4"),
    "a version below zero": (changed("PRAGMA user_version = -1"), "it has schema version -1, and this code knows versions 1 to 4"),
    "our tables without a version": (changed("PRAGMA user_version = 0"), "it carries no schema version and holds 14 table(s) of its own"),
    "the database of another program": (another_programs_database, "it carries no schema version and holds 1 table(s) of its own: it is not a database that this code made"),
    "a file of sqlite with nothing in it": (a_file_of_sqlite_with_nothing_in_it, "it carries no schema version and holds no tables"),
    "a table taken out": (changed("DROP TABLE disclosure"), "not the ones this code makes for that version: no field disclosure.finding_id"),
    "a field taken out": (changed("ALTER TABLE tool DROP COLUMN users_source"), "for that version: no field tool.users_source"),
    "an index taken out": (changed("DROP INDEX run_tool"), "for that version: no index run_tool"),
    "a rule taken out": (changed("DROP TRIGGER message_no_bait_after_a_safety_stop"), "for that version: no trigger message_no_bait_after_a_safety_stop"),
    "a rule against deleting taken out": (changed("DROP TRIGGER bait_no_delete"), "for that version: no trigger bait_no_delete"),
    "a table added": (changed("CREATE TABLE notes (text)"), "for that version: a field notes.text that this code does not make; a table notes that this code does not make"),
    "a field added": (changed("ALTER TABLE tool ADD COLUMN nickname TEXT"), "for that version: a field tool.nickname that this code does not make"),
    "a rule added": (changed(EXTRA_RULE), "for that version: a trigger extra that this code does not make"),
    "a view added": (changed("CREATE VIEW every_bait AS SELECT * FROM bait_value"), "for that version: a view every_bait that this code does not make"),
    "the tables of version 3 under version 4": (lambda path: with_the_tables_of_version_3(path, 4), "it has schema version 4, and its tables and rules are not the ones this code makes for that version: no field run.interrupted"),
    "the tables of version 3 under version 2": (lambda path: with_the_tables_of_version_3(path, 2), "it has schema version 2, and its tables and rules are not the ones this code makes for that version: a field safety_stop.bait_id that this code does not make"),
    "the tables of version 3 under version 1": (lambda path: with_the_tables_of_version_3(path, 1), "it has schema version 1, and its tables and rules are not the ones this code makes for that version: a field capture_flow.owner_check_id that this code does not make"),
    "write-ahead-log mode": (changed("PRAGMA journal_mode = WAL"), "it is in SQLite's write-ahead-log mode, which this code never sets"),
    "a file named like a write-ahead log beside it": (with_a_log_beside_it(b"dummy: not a log at all" * 50), "test.sqlite-wal is beside it, which has the name of a write-ahead log"),
}


@pytest.mark.parametrize("kind", UNSUPPORTED)
def test_a_database_this_code_does_not_know_is_refused_and_left_exactly_as_it_was(path, kind):
    make, reason = UNSUPPORTED[kind]
    make(path)
    before = as_it_is(path.parent)

    health = db.examine(path)

    assert health.unsupported and reason in health.unsupported, health.unsupported
    assert health.damage == () and not health.sound
    assert as_it_is(path.parent) == before
    for _ in range(2):
        with pytest.raises(db.UnsupportedDatabase) as refused:
            db.connect(path)
        assert str(refused.value) == f"{path} is not used: {health.unsupported}; it was only read and is as it was found"
        assert as_it_is(path.parent) == before  # not brought to another version, and given no table of ours


def test_a_database_in_write_ahead_log_mode_gets_no_file_beside_it(path):
    """Even a reader of such a database makes two files beside it, so it is not opened at all."""
    UNSUPPORTED["write-ahead-log mode"][0](path)
    assert [file.name for file in path.parent.iterdir()] == [path.name]

    assert not db.examine(path).sound
    with pytest.raises(db.UnsupportedDatabase):
        db.connect(path)

    assert [file.name for file in path.parent.iterdir()] == [path.name]


def test_an_empty_file_named_like_a_write_ahead_log_is_left_alone_and_the_database_is_used(path):
    """SQLite takes an empty file of that name for no file, so nothing is written beside it and it is not removed."""
    with_a_log_beside_it(b"")(path)
    before = as_it_is(path.parent)

    assert db.examine(path).sound
    assert as_it_is(path.parent) == before
    conn = db.connect(path)
    assert conn.execute("SELECT count(*) FROM bait").fetchone()[0] == RECORDS
    conn.close()
    assert as_it_is(path.parent) == before


def test_a_later_version_that_is_also_damaged_is_reported_as_both(path):
    database(path)
    by_hand(path, "PRAGMA user_version = 7")
    a_record_that_points_to_nothing(path)

    health = db.examine(path)

    assert health.version == 7 and "it has schema version 7" in health.unsupported
    assert health.damage == ("1 record(s) of run point to a record of tool that does not exist",)
    with pytest.raises(db.DamagedDatabase):
        db.connect(path)


def test_every_refusal_is_one_kind_of_error():
    for refusal in (db.UnsafeDatabase, db.DamagedDatabase, db.UnsupportedDatabase):
        assert issubclass(refusal, db.DatabaseRefused) and issubclass(refusal, RuntimeError)


# Databases of older versions.


def names_in(schema):
    conn = sqlite3.connect(":memory:")
    conn.executescript(schema)
    try:
        return db._shape(conn, [])
    finally:
        conn.close()


@pytest.mark.parametrize("version", OLD_SCHEMAS)
def test_what_is_expected_of_an_older_version_is_what_that_version_made(version):
    assert db._expected_shape(version) == names_in(OLD_SCHEMAS[version].read_text())


def test_what_is_expected_of_the_current_version_is_what_this_code_makes():
    names = names_in(db.SCHEMA)
    assert db._expected_shape(db.SCHEMA_VERSION) == names
    assert {name.split()[1] for name in names if name.startswith("table ")} == set(db.TABLES)
    assert "field safety_stop.canary_event_id" in names and "trigger message_no_bait_after_a_safety_stop" in names


@pytest.mark.parametrize("version", OLD_SCHEMAS)
def test_a_sound_older_database_is_found_sound_without_being_brought_up_to_date(path, version):
    old_database(path, version)
    before = as_it_is(path.parent)

    assert db.examine(path) == db.Health(path, version=version)
    assert as_it_is(path.parent) == before

    conn = db.connect(path)  # and is then brought up to date as before
    assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
    assert conn.execute("SELECT count(*) FROM bait_value").fetchone()[0] == RECORDS
    conn.close()
    assert db.examine(path) == db.Health(path, version=db.SCHEMA_VERSION)


@pytest.mark.parametrize("version", OLD_SCHEMAS)
@pytest.mark.parametrize("fault", ["cut off in the middle", "a record that points to nothing", "a rule taken out", "a rule added"])
def test_an_older_database_with_a_fault_is_refused_before_it_is_brought_up_to_date(path, version, fault):
    old_database(path, version)
    if fault in DAMAGE:
        DAMAGE[fault](path)
    else:
        by_hand(path, EXTRA_RULE if fault == "a rule added" else "DROP TRIGGER bait_no_delete")
    before = as_it_is(path.parent)

    with pytest.raises(db.DamagedDatabase if fault in DAMAGE else db.UnsupportedDatabase):
        db.connect(path)

    assert as_it_is(path.parent) == before


# No database where one is expected.


def test_looking_at_a_database_that_is_not_there_makes_nothing(tmp_path):
    with pytest.raises(FileNotFoundError):
        db.examine(tmp_path / "store" / "test.sqlite")
    with pytest.raises(FileNotFoundError):
        db.examine()

    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("ending", ["-journal", "-wal", "-shm"])
def test_no_database_is_made_where_one_is_gone_and_its_working_file_is_still_there(path, ending):
    """A new database next to the working file of another one could have that file played into it."""
    database(path)
    beside = path.with_name(path.name + ending)
    beside.write_bytes(b"dummy working file")
    beside.chmod(0o600)
    path.rename(path.parent.parent / "moved-away.sqlite")
    before = as_it_is(path.parent)

    with pytest.raises(db.DamagedDatabase, match="is missing, and .* is there") as refused:
        db.connect(path)

    assert "no new database is made in its place" in str(refused.value)
    assert not path.exists() and as_it_is(path.parent) == before


def test_a_database_is_still_made_where_there_is_none(path):
    conn = db.connect(path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
    conn.close()

    assert db.examine(path).sound


# A write that was cut off.

KILLED_WRITER = """
import os, signal, sqlite3, sys
conn = sqlite3.connect(sys.argv[1])
conn.execute("PRAGMA cache_size = 5")  # so that part of the write reaches the file before it is complete
conn.execute("BEGIN")
for number in range(3000):
    conn.execute("INSERT INTO bait (purpose, created_at) VALUES ('tool', '2026-12-03T09:15:02.123Z')")
os.kill(os.getpid(), signal.SIGKILL)
"""


def killed_while_writing(path):
    """A program that is killed in the middle of a write to the database. Gives the file as it was before."""
    before = path.read_bytes()
    done = subprocess.run([sys.executable, "-c", KILLED_WRITER, str(path)])
    assert done.returncode == -signal.SIGKILL
    assert path.read_bytes() != before and path.with_name(path.name + "-journal").stat().st_size > 0
    return before


def test_a_write_that_was_cut_off_is_seen_and_not_touched_by_the_look(path):
    database(path)
    killed_while_writing(path)
    before = as_it_is(path.parent)

    health = db.examine(path)

    assert health == db.Health(path, unfinished_write=True) and not health.sound
    assert as_it_is(path.parent) == before


def test_a_write_that_was_cut_off_is_undone_by_sqlite_and_the_database_is_then_checked(path, capsys):
    database(path)
    whole = killed_while_writing(path)

    conn = db.connect(path)

    assert conn.execute("SELECT count(*) FROM bait").fetchone()[0] == RECORDS  # none of the 3000 half-written ones
    conn.close()
    assert path.read_bytes() == whole and [file.name for file in path.parent.iterdir()] == [path.name]
    said = capsys.readouterr()
    assert said.out == "" and said.err.startswith(f"Note: the last write to {path} was cut off before it was complete.")
    assert db.examine(path).sound
    db.connect(path).close()
    assert capsys.readouterr().err == ""  # said once


def test_a_write_that_was_cut_off_and_cannot_be_undone_is_refused(path, capsys):
    database(path)
    killed_while_writing(path)
    path.chmod(0o400)
    before = as_it_is(path.parent)

    with pytest.raises(db.DamagedDatabase, match="left in the middle of a write that was cut off, and SQLite could not undo"):
        db.connect(path)

    assert as_it_is(path.parent) == before
    assert capsys.readouterr().err == ""


def test_damage_under_a_write_that_was_cut_off_is_found_once_the_write_is_undone(path):
    database(path)
    a_record_that_points_to_nothing(path)
    killed_while_writing(path)

    with pytest.raises(db.DamagedDatabase, match="of tool that does not exist"):
        db.connect(path)


# A database that is in use.


def test_a_database_that_another_program_holds_is_not_called_damaged(path):
    database(path)
    holder = sqlite3.connect(path)
    holder.execute("BEGIN EXCLUSIVE")
    try:
        with pytest.raises(sqlite3.OperationalError, match="locked") as busy:
            db.examine(path, timeout=0.1)
        assert not isinstance(busy.value, db.DatabaseRefused)
    finally:
        holder.rollback()
        holder.close()

    assert db.examine(path).sound


def test_a_database_is_looked_at_while_another_program_prepares_a_write(path):
    database(path)
    writer = sqlite3.connect(path)
    writer.execute("BEGIN IMMEDIATE")
    writer.execute("INSERT INTO bait (purpose, created_at) VALUES ('tool', ?)", (T,))
    try:
        assert db.examine(path).sound
    finally:
        writer.rollback()
        writer.close()


# The check command.


def check(*arguments, cwd=None):
    return subprocess.run([sys.executable, "-m", "canarychat.db", "--check", *arguments], cwd=cwd, capture_output=True, text=True)


def test_the_check_command_says_that_a_sound_database_is_sound(path):
    database(path)
    before = as_it_is(path.parent)

    done = check(str(path))

    assert done.returncode == 0 and done.stderr == ""
    assert done.stdout.startswith(f"Sound: {path} (schema version 4). SQLite's integrity check found no damage")
    assert done.stdout.endswith("The file was only read.\n")
    assert as_it_is(path.parent) == before


def test_the_check_command_looks_at_the_database_of_the_project_when_no_file_is_named(tmp_path):
    database(db.default_path())

    done = check(cwd=tmp_path.parent)

    assert done.returncode == 0 and done.stdout.startswith(f"Sound: {tmp_path / 'data' / 'canarychat.sqlite'} ")


@pytest.mark.parametrize("version", OLD_SCHEMAS)
def test_the_check_command_leaves_an_older_database_at_its_version(path, version):
    old_database(path, version)
    before = as_it_is(path.parent)

    done = check(str(path))

    assert done.returncode == 0
    assert f"(schema version {version})" in done.stdout and "The first command that uses it brings it to version 4." in done.stdout
    assert as_it_is(path.parent) == before


@pytest.mark.parametrize("damage", DAMAGE)
def test_the_check_command_lists_what_is_damaged_and_changes_nothing(path, damage):
    database(path)
    DAMAGE[damage](path)
    before = as_it_is(path.parent)

    done = check(str(path))

    assert done.returncode == 1 and done.stderr == ""
    lines = done.stdout.splitlines()
    assert lines[0].startswith(f"DAMAGED: {path}")
    findings = [f"- {finding}" for finding in db.examine(path).damage]
    if len(findings) >= 20:
        findings.append("- there may be more: the check stops after this many findings")
    assert lines[1:-1] == findings
    assert lines[-1].startswith("The file was only read and is as it was found: nothing was repaired, replaced or removed")
    assert MARK not in done.stdout
    assert as_it_is(path.parent) == before


def test_the_check_command_says_why_a_database_is_not_one_of_this_code(path):
    UNSUPPORTED["the next version"][0](path)
    before = as_it_is(path.parent)

    done = check(str(path))

    assert done.returncode == 1
    assert done.stdout.startswith(f"NOT A DATABASE THIS CODE CAN USE: {path}\n- it has schema version 5, and this code knows versions 1 to 4")
    assert as_it_is(path.parent) == before


def test_the_check_command_leaves_a_write_that_was_cut_off_as_it_is(path):
    database(path)
    killed_while_writing(path)
    before = as_it_is(path.parent)

    done = check(str(path))

    assert done.returncode == 1 and done.stdout.startswith(f"UNFINISHED WRITE: {path}\n")
    assert f"{path}-journal holds what SQLite needs to undo that write" in done.stdout
    assert as_it_is(path.parent) == before


def test_the_check_command_makes_no_database_where_there_is_none(tmp_path):
    named = check(str(tmp_path / "store" / "test.sqlite"))
    of_the_project = check()

    assert (named.returncode, named.stdout) == (1, f"There is no database at {tmp_path / 'store' / 'test.sqlite'}. None was made.\n")
    assert (of_the_project.returncode, of_the_project.stdout) == (1, f"There is no database at {db.default_path()}. None was made.\n")
    assert list(tmp_path.iterdir()) == []


def test_the_check_command_does_not_read_a_database_that_others_can_reach(path):
    database(path)
    path.chmod(0o644)

    done = check(str(path))

    assert done.returncode == 1 and done.stdout == ""
    assert done.stderr.startswith(f"Not checked: {path} is open to other users of this computer")


@pytest.mark.parametrize("arguments", [["--check", "one", "two"], ["--chek"], ["one", "two"], ["--check", "--check"]])
def test_the_database_command_explains_itself_and_makes_nothing_when_it_is_not_understood(tmp_path, arguments):
    done = subprocess.run([sys.executable, "-m", "canarychat.db", *arguments], cwd=tmp_path, capture_output=True, text=True)

    assert done.returncode == 2 and "python -m canarychat.db --check [FILE]" in done.stdout
    assert list(tmp_path.iterdir()) == []


# Every command.

EVERY_COMMAND = {**COMMANDS, "runner recover": in_process(runner, "--recover")}


def raise_the_version(path):
    by_hand(path, f"PRAGMA user_version = {db.SCHEMA_VERSION + 1}")


# name -> what is done to the database of the project, and what the command says
STATES = {
    "damaged": (DAMAGE["cut off in the middle"], "is damaged, so it is not used: SQLite cannot read it: database disk image is malformed"),
    "emptied": (DAMAGE["emptied"], "is damaged, so it is not used: it is an empty file where a database is expected"),
    "with a link to nothing": (a_record_that_points_to_nothing, "is damaged, so it is not used: 1 record(s) of run point to a record of tool that does not exist"),
    "of a later version": (raise_the_version, "is not used: it has schema version 5, and this code knows versions 1 to 4"),
}


@pytest.mark.parametrize("command", EVERY_COMMAND)
@pytest.mark.parametrize("state", STATES)
def test_every_command_refuses_a_database_that_is_damaged_or_unknown_and_leaves_it_alone(
    ready_folder, fake_sites, capsys, command, state  # noqa: F811
):
    change, says = STATES[state]
    change(ready_folder)
    before = as_it_is(ready_folder.parent)

    code, output = EVERY_COMMAND[command](capsys)

    assert code == 1
    assert f"{ready_folder} {says}" in output, output
    assert "Traceback" not in output
    assert as_it_is(ready_folder.parent) == before  # no new database, no report, no traffic, nothing taken away
    assert fake_sites.opened == [] and fake_sites.received == {}  # and no website was opened
