"""A backup of the database is written to a new file by reading the database only, and is accepted only once it is
complete and checked. Nothing is ever written over, and what is not a whole backup never carries the name of one.

Only files in test folders are used. Every record is a dummy, as in test_db_integrity.py: the tool, the hosts and
the bait values are made up, on names that cannot resolve. Nothing is sent anywhere.
"""

import hashlib
import os
import re
import signal
import sqlite3
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from test_db_integrity import (
    DAMAGE,
    MARK,
    OLD_SCHEMAS,
    PAGE,
    RECORDS,
    UNSUPPORTED,
    T,
    as_it_is,
    by_hand,
    database,
    killed_while_writing,
    old_database,
    write_over,
)

from canarychat import db

# One tool, one run, and a bait, a bait value and a request for each of RECORDS.
ALL_RECORDS = 2 + 3 * RECORDS


@pytest.fixture
def path(tmp_path):
    """Where the database to back up is."""
    return tmp_path / "store" / "test.sqlite"


@pytest.fixture
def disk(tmp_path_factory):
    """A private folder outside the project folder, as another disk would be."""
    return tmp_path_factory.mktemp("disk")


@pytest.fixture
def small_steps(monkeypatch):
    """The copy is made a few pages at a time, so that a test can step in between."""
    monkeypatch.setattr(db, "_BACKUP_STEP", 4)


def everything_in(path):
    """The schema version, every table, index and trigger, and every record of a database, read without writing."""
    conn = sqlite3.connect(f"{Path(path).as_uri()}?mode=ro", uri=True)
    try:
        things = conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name").fetchall()
        found = {"version": conn.execute("PRAGMA user_version").fetchone()[0], "things": things}
        for kind, name, _, _ in things:
            if kind == "table":
                found[name] = conn.execute(f'SELECT * FROM "{name}" ORDER BY rowid').fetchall()
        return found
    finally:
        conn.close()


def mode_of(path):
    return stat.S_IMODE(os.lstat(path).st_mode)


def names_in(folder):
    return sorted(file.name for file in folder.iterdir())


# A backup that is accepted.


def test_a_backup_holds_every_record_and_leaves_the_database_exactly_as_it_was(path, disk):
    database(path)
    before = as_it_is(path.parent)

    made = db.backup(disk / "copy.sqlite", path)

    assert made.path == disk / "copy.sqlite" and made.source == path
    assert everything_in(made.path) == everything_in(path)
    assert (made.version, made.records) == (db.SCHEMA_VERSION, ALL_RECORDS)
    assert db.UTC_TEXT.fullmatch(made.taken_at)
    assert as_it_is(path.parent) == before
    assert names_in(disk) == ["copy.sqlite"]  # no working file, and nothing with another name


def test_a_backup_is_a_sound_database_that_only_its_owner_can_read_and_nobody_can_write_to(path, disk):
    database(path)

    made = db.backup(disk / "copy.sqlite", path)

    assert db.examine(made.path) == db.Health(made.path, version=db.SCHEMA_VERSION)
    assert mode_of(made.path) == 0o400
    assert (made.size, made.sha256) == (made.path.stat().st_size, hashlib.sha256(made.path.read_bytes()).hexdigest())
    if os.geteuid() != 0:  # permissions do not hold root back
        conn = sqlite3.connect(made.path)
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute("INSERT INTO bait (purpose, created_at) VALUES ('tool', ?)", (T,))
        conn.close()
    assert names_in(disk) == ["copy.sqlite"]


def test_a_backup_without_a_name_goes_to_the_private_backup_folder_of_the_project(tmp_path):
    original = database(db.default_path())
    before = (original.read_bytes(), mode_of(original), original.stat().st_mtime_ns)

    made = db.backup()

    assert made.path.parent == tmp_path / "data" / "backups" == db.backup_dir()
    assert re.fullmatch(r"canarychat-\d{8}T\d{6}\.\d{3}Z\.sqlite", made.path.name)
    assert made.path.name[11:26] == re.sub("[-:]", "", made.taken_at)[:15]  # the time in the name, to the second
    assert mode_of(made.path.parent) == 0o700 and mode_of(made.path) == 0o400
    assert everything_in(made.path) == everything_in(original)
    assert (original.read_bytes(), mode_of(original), original.stat().st_mtime_ns) == before
    assert names_in(tmp_path / "data") == ["backups", "canarychat.sqlite"]


@pytest.mark.parametrize("mode", [0o600, 0o400, 0o700], ids=lambda mode: f"{mode:03o}")
def test_the_permissions_of_the_database_stay_as_they_are(path, disk, mode):
    database(path)
    path.chmod(mode)
    before = as_it_is(path.parent)

    made = db.backup(disk / "copy.sqlite", path)

    assert as_it_is(path.parent) == before and mode_of(path) == mode
    assert mode_of(made.path) == 0o400  # the backup is never more open than the database


def test_a_database_in_a_folder_that_cannot_be_written_to_is_backed_up(path, disk):
    database(path)
    path.chmod(0o400)
    path.parent.chmod(0o500)
    try:
        before = as_it_is(path.parent)
        made = db.backup(disk / "copy.sqlite", path)
        assert as_it_is(path.parent) == before
    finally:
        path.parent.chmod(0o700)

    assert everything_in(made.path) == everything_in(path)


def test_the_database_is_opened_for_reading_only(path, disk, monkeypatch):
    database(path)
    opened, real_connect = [], sqlite3.connect

    def connect(name, *more, **options):
        opened.append(str(name))
        return real_connect(name, *more, **options)

    monkeypatch.setattr(sqlite3, "connect", connect)

    db.backup(disk / "copy.sqlite", path)

    read_only = f"{(disk / 'copy.sqlite.partial').as_uri()}?mode=ro&immutable=1"
    assert [name for name in opened if "test.sqlite" in name] == [f"{path.as_uri()}?mode=ro"] * 2  # the look, the copy
    # SQLite writes the copy under its second name, in the private folder, and may make no file there. Under its
    # own name the copy is only read, as a file that stands alone: once to look at it and once to compare its records.
    written = f"{(disk / 'copy.sqlite.partial.work' / 'copy').as_uri()}?mode=rw"
    assert [name for name in opened if "test.sqlite" not in name] == [written, read_only, read_only]


@pytest.mark.parametrize("version", OLD_SCHEMAS)
def test_an_older_database_is_backed_up_as_it_is_and_not_brought_up_to_date(path, disk, version):
    old_database(path, version)
    before = as_it_is(path.parent)

    made = db.backup(disk / "copy.sqlite", path)

    assert made.version == version and db.examine(made.path) == db.Health(made.path, version=version)
    assert everything_in(made.path) == everything_in(path)
    assert as_it_is(path.parent) == before


def test_the_database_is_used_as_before_after_a_backup_and_a_later_backup_holds_the_later_records(path, disk):
    database(path)
    first = db.backup(disk / "first.sqlite", path)

    conn = db.connect(path)
    with conn:
        conn.execute("INSERT INTO bait (purpose, created_at) VALUES ('control', ?)", (T,))
    conn.close()
    second = db.backup(disk / "second.sqlite", path)

    assert (first.records, second.records) == (ALL_RECORDS, ALL_RECORDS + 1)
    assert first.sha256 != second.sha256
    assert everything_in(second.path) == everything_in(path) != everything_in(first.path)
    assert names_in(disk) == ["first.sqlite", "second.sqlite"]


def test_a_backup_can_be_backed_up(path, disk):
    database(path)
    first = db.backup(disk / "first.sqlite", path)

    second = db.backup(disk / "second.sqlite", first.path)

    assert everything_in(second.path) == everything_in(path)
    assert mode_of(first.path) == mode_of(second.path) == 0o400


def test_a_name_is_read_from_the_folder_the_command_is_started_in(path, disk, monkeypatch):
    database(path)
    monkeypatch.chdir(disk)

    made = db.backup("copy.sqlite", path)

    assert made.path == disk / "copy.sqlite" and made.path.exists()


def test_the_hash_of_the_contents_changes_with_any_record_and_with_nothing_else(tmp_path):
    one, same, other = (database(tmp_path / name / "test.sqlite") for name in ("one", "same", "other"))
    by_hand(other, "UPDATE capture_flow SET host = 'cdn7.example.invalid.' WHERE id = 8")

    def contents(path):
        conn = sqlite3.connect(path)
        try:
            return db._contents(conn)
        finally:
            conn.close()

    assert contents(one) == contents(same) and contents(one)[1] == ALL_RECORDS
    assert contents(other)[0] != contents(one)[0] and contents(other)[1] == ALL_RECORDS


# A database in use.


def test_a_backup_holds_what_was_written_for_good_and_not_what_another_program_is_still_writing(path, disk):
    database(path)
    writer = sqlite3.connect(path)
    writer.execute("BEGIN IMMEDIATE")
    writer.execute("INSERT INTO bait (purpose, created_at) VALUES ('control', ?)", (T,))
    try:
        made = db.backup(disk / "copy.sqlite", path)
    finally:
        writer.commit()
        writer.close()

    assert made.records == ALL_RECORDS
    assert len(everything_in(made.path)["bait"]) == RECORDS and len(everything_in(path)["bait"]) == RECORDS + 1


def test_the_copy_is_of_one_moment_no_other_program_changes_the_database_while_it_is_made(path, disk, small_steps):
    database(path)
    other = sqlite3.connect(path, timeout=0)
    refused = []

    def write(status, remaining, total):
        # A copy of a database that changes under it starts again from the beginning, each time.
        assert len(refused) < 200, "the database could be written to while it was copied"
        try:
            other.execute("INSERT INTO bait (purpose, created_at) VALUES ('control', ?)", (T,))
            other.commit()
            refused.append("written")
        except sqlite3.OperationalError as failure:
            other.rollback()
            refused.append(str(failure))

    made = db.backup(disk / "copy.sqlite", path, progress=write)

    assert len(refused) > 4 and set(refused) == {"database is locked"}
    assert made.records == ALL_RECORDS and everything_in(made.path) == everything_in(path)
    other.execute("INSERT INTO bait (purpose, created_at) VALUES ('control', ?)", (T,))  # and afterwards it can
    other.commit()
    other.close()


def test_a_database_that_another_program_holds_is_not_backed_up_and_nothing_is_left(path, disk):
    database(path)
    before = as_it_is(path.parent)
    holder = sqlite3.connect(path)
    holder.execute("BEGIN EXCLUSIVE")
    try:
        with pytest.raises(db.BackupRefused, match="is in use by another program at this moment"):
            db.backup(disk / "copy.sqlite", path, timeout=0.1)
    finally:
        holder.rollback()
        holder.close()

    assert names_in(disk) == [] and as_it_is(path.parent) == before


def test_a_database_taken_by_another_program_after_the_look_is_not_backed_up_and_nothing_is_left(path, disk, monkeypatch):
    database(path)
    holder = sqlite3.connect(path)
    real_examine = db.examine

    def look_and_then_another_program_takes_it(*given, **named):
        health = real_examine(*given, **named)
        holder.execute("BEGIN EXCLUSIVE")
        return health

    monkeypatch.setattr(db, "examine", look_and_then_another_program_takes_it)
    try:
        with pytest.raises(db.BackupRefused, match="is in use by another program at this moment"):
            db.backup(disk / "copy.sqlite", path, timeout=0.1)
    finally:
        holder.rollback()
        holder.close()

    assert names_in(disk) == []


# A database that is not sound.


@pytest.mark.parametrize("damage", DAMAGE)
def test_a_damaged_database_is_not_backed_up_and_is_left_exactly_as_it_was(path, disk, damage):
    database(path)
    DAMAGE[damage](path)
    before = as_it_is(path.parent)

    with pytest.raises(db.DamagedDatabase) as refused:
        db.backup(disk / "copy.sqlite", path)

    assert f"{path} is damaged" in str(refused.value) and MARK not in str(refused.value)
    assert as_it_is(path.parent) == before  # not repaired, not written over, not removed
    assert names_in(disk) == []  # and no file that could be taken for a backup of it


@pytest.mark.parametrize("kind", UNSUPPORTED)
def test_a_database_this_code_does_not_know_is_not_backed_up(path, disk, kind):
    UNSUPPORTED[kind][0](path)
    before = as_it_is(path.parent)

    with pytest.raises(db.UnsupportedDatabase):
        db.backup(disk / "copy.sqlite", path)

    assert as_it_is(path.parent) == before and names_in(disk) == []


def test_a_database_left_in_the_middle_of_a_write_is_not_backed_up_and_the_write_is_not_undone(path, disk):
    database(path)
    killed_while_writing(path)
    before = as_it_is(path.parent)

    with pytest.raises(db.BackupRefused, match="was left in the middle of a write that was cut off"):
        db.backup(disk / "copy.sqlite", path)

    assert as_it_is(path.parent) == before  # the database and SQLite's journal of that write are both as they were
    assert names_in(disk) == []


def test_a_database_that_others_can_read_is_not_backed_up(path, disk):
    database(path)
    path.chmod(0o644)

    with pytest.raises(db.UnsafeDatabase):
        db.backup(disk / "copy.sqlite", path)

    assert mode_of(path) == 0o644 and names_in(disk) == []


def test_no_backup_and_no_folder_is_made_where_there_is_no_database(tmp_path, disk):
    with pytest.raises(FileNotFoundError):
        db.backup(disk / "copy.sqlite", tmp_path / "store" / "test.sqlite")
    with pytest.raises(FileNotFoundError):
        db.backup()

    assert names_in(disk) == [] and names_in(tmp_path) == []


# A copy that is not what it should be.


def test_a_copy_that_is_damaged_is_not_accepted_as_a_backup(path, disk, monkeypatch):
    database(path)
    before = as_it_is(path.parent)
    real_examine = db.examine

    def look_at_a_copy_that_the_disk_spoiled(file, *more, **named):
        if Path(file).name.endswith(".partial"):
            write_over(file, PAGE * 5, bytes(range(256)) * (PAGE // 256))
        return real_examine(file, *more, **named)

    monkeypatch.setattr(db, "examine", look_at_a_copy_that_the_disk_spoiled)

    with pytest.raises(db.BackupIncomplete, match=r"did not pass its check \(SQLite cannot read it: .*\), so it is not kept as a backup"):
        db.backup(disk / "copy.sqlite", path)

    assert names_in(disk) == [] and as_it_is(path.parent) == before


def test_a_sound_copy_that_does_not_hold_the_records_of_the_database_is_not_accepted(tmp_path, path, disk, monkeypatch):
    database(path)
    other = tmp_path / "data" / "other.sqlite"  # as large as the database, sound, and one record is another
    other.parent.mkdir(mode=0o700)
    other.write_bytes(path.read_bytes())
    by_hand(other, "UPDATE capture_flow SET host = 'cdn7.example.invalid.' WHERE id = 8")
    another = sqlite3.connect(other)
    before = as_it_is(path.parent)
    monkeypatch.setattr(db, "_copy_pages", lambda source, copy, progress: another.backup(copy))

    with pytest.raises(db.BackupIncomplete, match="does not hold the records of the database, so it is not kept as a backup"):
        db.backup(disk / "copy.sqlite", path)

    another.close()
    assert names_in(disk) == [] and as_it_is(path.parent) == before


def test_a_sound_copy_that_is_shorter_than_the_database_is_not_accepted(tmp_path, path, disk, monkeypatch):
    database(path)
    emptier = db.connect(tmp_path / "data" / "emptier.sqlite")
    before = as_it_is(path.parent)
    monkeypatch.setattr(db, "_copy_pages", lambda source, copy, progress: emptier.backup(copy))

    with pytest.raises(db.BackupIncomplete, match="was not written to its end"):
        db.backup(disk / "copy.sqlite", path)

    emptier.close()
    assert names_in(disk) == [] and as_it_is(path.parent) == before


def test_a_copy_with_one_record_changed_is_not_accepted(path, disk, monkeypatch):
    database(path)
    real_examine = db.examine

    def look_at_a_copy_with_a_changed_record(file, *more, **named):
        if Path(file).name.endswith(".partial"):
            by_hand(file, "UPDATE capture_flow SET host = 'cdn7.example.invalid.' WHERE id = 8")
        return real_examine(file, *more, **named)

    monkeypatch.setattr(db, "examine", look_at_a_copy_with_a_changed_record)

    with pytest.raises(db.BackupIncomplete, match="does not hold the records of the database"):
        db.backup(disk / "copy.sqlite", path)

    assert names_in(disk) == []


def test_a_copy_that_was_never_written_is_not_accepted(path, disk, monkeypatch):
    database(path)
    monkeypatch.setattr(db, "_copy_pages", lambda source, copy, progress: None)

    with pytest.raises(db.BackupIncomplete, match="was not written to its end"):
        db.backup(disk / "copy.sqlite", path)

    assert names_in(disk) == []


# A backup that is interrupted.

MOMENTS = {
    "after the first step": lambda remaining, total, steps: steps == 1,
    "half way": lambda remaining, total, steps: remaining <= total // 2,
    "after the last step": lambda remaining, total, steps: remaining == 0,
}


def at(moment, action):
    """A progress function that does something once, at a moment of the copy."""
    steps = []

    def progress(status, remaining, total):
        steps.append(remaining)
        if MOMENTS[moment](remaining, total, len(steps)) and not getattr(progress, "done", False):
            progress.done = True
            action()

    return progress


def stop_by_hand():
    raise KeyboardInterrupt


def lose_the_disk():
    raise OSError("dummy: the disk is gone")


@pytest.mark.parametrize("moment", MOMENTS)
def test_a_backup_stopped_by_hand_leaves_no_backup_and_no_part_of_one(path, disk, small_steps, moment):
    database(path)
    before = as_it_is(path.parent)
    progress = at(moment, stop_by_hand)

    with pytest.raises(KeyboardInterrupt):
        db.backup(disk / "copy.sqlite", path, progress=progress)

    assert progress.done
    assert names_in(disk) == [] and as_it_is(path.parent) == before


@pytest.mark.parametrize("moment", MOMENTS)
def test_a_backup_that_fails_while_it_is_written_leaves_no_backup_and_no_part_of_one(path, disk, small_steps, moment):
    database(path)
    before = as_it_is(path.parent)

    with pytest.raises(db.BackupIncomplete, match=r"could not be written to its end \(OSError\)"):
        db.backup(disk / "copy.sqlite", path, progress=at(moment, lose_the_disk))

    assert names_in(disk) == [] and as_it_is(path.parent) == before


def test_a_backup_that_sqlite_cannot_write_to_its_end_is_not_accepted(path, disk, monkeypatch):
    database(path)
    real_copy = db._copy_pages

    def copy_part_and_fail(source, copy, progress):
        real_copy(source, copy, at("half way", lambda: (_ for _ in ()).throw(sqlite3.OperationalError("dummy: disk I/O error"))))

    monkeypatch.setattr(db, "_BACKUP_STEP", 4)
    monkeypatch.setattr(db, "_copy_pages", copy_part_and_fail)

    with pytest.raises(db.BackupIncomplete, match=r"could not be written to its end \(dummy: disk I/O error\)"):
        db.backup(disk / "copy.sqlite", path)

    assert names_in(disk) == []


KILLED_BACKUP = """
import os, signal, sys
from canarychat import db
db._BACKUP_STEP = 4

def kill(status, remaining, total):
    if remaining <= total // 2:
        os.kill(os.getpid(), signal.SIGKILL)

db.backup(sys.argv[2], sys.argv[1], progress=kill)
"""


def killed_while_backing_up(path, target):
    """A program that is killed outright in the middle of writing a backup."""
    done = subprocess.run([sys.executable, "-c", KILLED_BACKUP, str(path), str(target)])
    assert done.returncode == -signal.SIGKILL


def test_a_backup_whose_program_is_killed_leaves_a_file_that_does_not_carry_the_name_of_a_backup(path, disk):
    database(path)
    before = as_it_is(path.parent)

    killed_while_backing_up(path, disk / "copy.sqlite")

    # No backup: the unfinished copy, and the private folder with its second name. SQLite kept no journal for it.
    assert names_in(disk) == ["copy.sqlite.partial", "copy.sqlite.partial.work"]
    assert names_in(disk / "copy.sqlite.partial.work") == ["copy"]
    assert mode_of(disk / "copy.sqlite.partial") == 0o600 and mode_of(disk / "copy.sqlite.partial.work") == 0o500
    assert as_it_is(path.parent) == before


def test_what_a_killed_backup_left_is_never_taken_for_a_backup_and_is_not_written_over(path, disk):
    database(path)
    killed_while_backing_up(path, disk / "copy.sqlite")
    left = as_it_is(disk)

    with pytest.raises(db.BackupRefused) as refused:
        db.backup(disk / "copy.sqlite", path)

    assert str(refused.value) == (
        f"{disk / 'copy.sqlite.partial'} is in the way of a backup to {disk / 'copy.sqlite'}: "
        "it belongs to a backup that is being written at this moment or was cut off, and is not a backup; it was not touched"
    )
    assert as_it_is(disk) == left
    made = db.backup(disk / "another.sqlite", path)  # under another name the backup is made, whole
    assert everything_in(made.path) == everything_in(path)
    assert {name: state for name, state in as_it_is(disk).items() if name.startswith("copy")} == {
        name: state for name, state in left.items() if name.startswith("copy")
    }


SIGNALLED_BACKUP = """
import os, signal, sys
from canarychat import db
db._BACKUP_STEP = 4
real = db._copy_pages

def copy_and_be_signalled(source, copy, progress):
    def step(status, remaining, total):
        if remaining <= total // 2:
            os.kill(os.getpid(), getattr(signal, sys.argv[1]))
    real(source, copy, step)

db._copy_pages = copy_and_be_signalled
sys.exit(db.main(["--backup", *sys.argv[2:]]))
"""


@pytest.mark.parametrize("sent", ["SIGINT", "SIGTERM", "SIGHUP"])
@pytest.mark.parametrize("named", [False, True], ids=["to the backup folder", "to a named file"])
def test_the_backup_command_stopped_by_a_signal_leaves_no_backup_and_no_part_of_one(tmp_path, disk, sent, named):
    original = database(db.default_path())
    before = (original.read_bytes(), mode_of(original), original.stat().st_mtime_ns)
    target = [str(disk / "copy.sqlite")] if named else []

    done = subprocess.run([sys.executable, "-c", SIGNALLED_BACKUP, sent, *target], capture_output=True, text=True)

    assert done.returncode == 130, done.stderr
    assert done.stdout.startswith("Stopped by hand. No backup was made: what was written of it was taken away again")
    assert "Traceback" not in done.stderr
    assert names_in(disk) == []
    if named:
        assert names_in(tmp_path / "data") == ["canarychat.sqlite"]
    else:
        assert names_in(tmp_path / "data") == ["backups", "canarychat.sqlite"] and names_in(tmp_path / "data" / "backups") == []
    assert (original.read_bytes(), mode_of(original), original.stat().st_mtime_ns) == before


# A file that is already there.


def a_link_to_a_file(target):
    (target.parent / "elsewhere.txt").write_text("dummy")
    target.symlink_to(target.parent / "elsewhere.txt")


ALREADY_THERE = {
    "a file": (lambda target, path: target.write_text("dummy: the notes of the owner"), "a file"),
    "an empty file": (lambda target, path: target.touch(), "a file"),
    "an earlier backup": (lambda target, path: db.backup(target, path), "a file"),
    "a folder": (lambda target, path: target.mkdir(), "a folder"),
    "a link to a file": (lambda target, path: a_link_to_a_file(target), "a link"),
    "a link to nothing": (lambda target, path: target.symlink_to(target.parent / "nothing"), "a link"),
    "a link to the database": (lambda target, path: target.symlink_to(path), "a link"),
    "a second name of the database": (lambda target, path: os.link(path, target), "a file"),
}


@pytest.mark.parametrize("what", ALREADY_THERE)
def test_nothing_that_is_already_there_is_written_over(path, disk, what):
    database(path)
    make, kind = ALREADY_THERE[what]
    make(disk / "copy.sqlite", path)
    there, before = as_it_is(disk), as_it_is(path.parent)

    with pytest.raises(db.BackupRefused) as refused:
        db.backup(disk / "copy.sqlite", path)

    assert str(refused.value) == f"{disk / 'copy.sqlite'} is already there ({kind}), and nothing is written over"
    assert not isinstance(refused.value, db.BackupIncomplete)  # it was not even begun
    assert as_it_is(disk) == there and as_it_is(path.parent) == before


@pytest.mark.parametrize("spelled", ["{path}", "{folder}/../store/test.sqlite", "{folder}/./test.sqlite"])
def test_the_database_itself_is_never_the_place_of_its_backup(path, spelled):
    database(path)
    before = as_it_is(path.parent)

    with pytest.raises(db.BackupRefused, match="is the database itself"):
        db.backup(spelled.format(path=path, folder=path.parent), path)

    assert as_it_is(path.parent) == before


@pytest.mark.parametrize("ending", ["-journal", "-wal", "-shm", ".partial", ".partial-journal"])
def test_a_working_file_under_the_name_of_the_backup_is_in_the_way_and_is_not_touched(path, disk, ending):
    database(path)
    (disk / f"copy.sqlite{ending}").write_bytes(b"dummy working file")
    there = as_it_is(disk)

    with pytest.raises(db.BackupRefused, match=f"copy.sqlite{ending} is in the way of a backup to .*; it was not touched"):
        db.backup(disk / "copy.sqlite", path)

    assert as_it_is(disk) == there


def test_a_file_that_appears_under_the_name_while_the_backup_is_written_is_not_written_over(path, disk, small_steps):
    database(path)
    before = as_it_is(path.parent)
    appear = at("after the last step", lambda: (disk / "copy.sqlite").write_text("dummy: made by another program"))

    with pytest.raises(db.BackupRefused, match="appeared while the backup was written, and nothing is written over"):
        db.backup(disk / "copy.sqlite", path, progress=appear)

    assert names_in(disk) == ["copy.sqlite"] and (disk / "copy.sqlite").read_text() == "dummy: made by another program"
    assert as_it_is(path.parent) == before


def test_a_file_that_appears_under_the_working_name_at_the_last_moment_is_not_written_into(path, disk, monkeypatch):
    database(path)
    real_place = db._backup_place

    def find_the_place_free_and_then_lose_it(target, source):
        place = real_place(target, source)
        place.with_name(place.name + ".partial").write_text("dummy: made by another program")
        return place

    monkeypatch.setattr(db, "_backup_place", find_the_place_free_and_then_lose_it)

    with pytest.raises(db.BackupRefused, match=r"copy\.sqlite\.partial is in the way of a backup to .*; it was not touched"):
        db.backup(disk / "copy.sqlite", path)

    assert names_in(disk) == ["copy.sqlite.partial"]
    assert (disk / "copy.sqlite.partial").read_text() == "dummy: made by another program"


def test_two_backups_without_a_name_in_the_same_moment_do_not_share_a_file(monkeypatch):
    database(db.default_path())
    monkeypatch.setattr(db, "utc_now", lambda: T)
    first = db.backup()
    kept = as_it_is(first.path.parent)

    with pytest.raises(db.BackupRefused, match="is already there \\(a file\\), and nothing is written over"):
        db.backup()

    assert first.path.name == "canarychat-20261203T091502.123Z.sqlite" and as_it_is(first.path.parent) == kept


# A place that is not safe.


def test_no_folder_is_made_for_a_backup_that_is_given_a_name(path, disk):
    database(path)

    with pytest.raises(db.BackupRefused, match="is not there or cannot be reached; no folder is made"):
        db.backup(disk / "new" / "copy.sqlite", path)

    assert names_in(disk) == []


@pytest.mark.parametrize("mode", [0o770, 0o707, 0o777, 0o1777, 0o720, 0o702], ids=lambda mode: f"{mode:o}")
def test_a_folder_that_others_can_write_to_is_refused(path, disk, mode):
    database(path)
    folder = disk / "shared"
    folder.mkdir()
    folder.chmod(mode)

    with pytest.raises(db.BackupRefused, match=f"other users of this computer can write to the folder .* \\(its permissions are {mode:03o}\\)"):
        db.backup(folder / "copy.sqlite", path)

    assert names_in(folder) == []


@pytest.mark.parametrize("mode", [0o700, 0o750, 0o755], ids=lambda mode: f"{mode:o}")
def test_a_folder_that_only_its_owner_can_write_to_is_accepted_and_the_backup_in_it_is_private(path, disk, mode):
    database(path)
    folder = disk / "mine"
    folder.mkdir()
    folder.chmod(mode)

    made = db.backup(folder / "copy.sqlite", path)

    assert mode_of(made.path) == 0o400 and mode_of(folder) == mode


@pytest.mark.skipif(os.geteuid() == 0 or os.stat("/tmp").st_uid == os.geteuid(), reason="needs a folder of another user")
def test_a_folder_of_another_user_is_refused(path):
    database(path)
    name = f"canarychat-dummy-{os.getpid()}.sqlite"

    with pytest.raises(db.BackupRefused, match="belongs to another user of this computer"):
        db.backup(Path("/tmp") / name, path)

    assert not os.path.lexists(Path("/tmp") / name) and not os.path.lexists(Path("/tmp") / f"{name}.partial")


@pytest.mark.skipif(os.geteuid() == 0, reason="permissions do not hold root back")
def test_a_folder_that_cannot_be_written_to_gets_no_backup(path, disk):
    database(path)
    folder = disk / "closed"
    folder.mkdir()
    folder.chmod(0o500)
    try:
        with pytest.raises(db.BackupRefused, match=r"no file can be made in .* \(PermissionError\)"):
            db.backup(folder / "copy.sqlite", path)
        assert names_in(folder) == []
    finally:
        folder.chmod(0o700)


def test_a_file_in_the_place_of_the_folder_is_refused(path, disk):
    database(path)
    (disk / "notes.txt").write_text("dummy")

    with pytest.raises(db.BackupRefused, match="is not a folder"):
        db.backup(disk / "notes.txt" / "copy.sqlite", path)

    assert (disk / "notes.txt").read_text() == "dummy"


@pytest.mark.parametrize("place", ["backup.sqlite", "store/backup.sqlite", "src/canarychat/backup.sqlite", "notes/backup.txt"])
def test_inside_the_project_a_backup_goes_nowhere_but_the_data_folder(tmp_path, path, place):
    """Only the data folder is kept out of the repository whatever a file in it is called."""
    database(path)
    target = tmp_path / place
    target.parent.mkdir(parents=True, exist_ok=True)
    before = names_in(target.parent)

    with pytest.raises(db.BackupRefused, match="is in the project folder and outside its data folder"):
        db.backup(target, path)

    assert names_in(target.parent) == before


def test_a_named_backup_inside_the_data_folder_is_accepted(tmp_path, path):
    database(path)
    (tmp_path / "data" / "kept").mkdir(parents=True)

    made = db.backup(tmp_path / "data" / "kept" / "before-the-test-day.sqlite", path)

    assert everything_in(made.path) == everything_in(path)


def test_a_link_to_a_folder_is_judged_by_the_folder_it_leads_to(tmp_path, path, disk):
    database(path)
    (tmp_path / "notes").mkdir()
    (disk / "into-the-project").symlink_to(tmp_path / "notes")
    (tmp_path / "data" / "out").parent.mkdir(exist_ok=True)
    (tmp_path / "data" / "out").symlink_to(disk)

    with pytest.raises(db.BackupRefused, match="is in the project folder and outside its data folder"):
        db.backup(disk / "into-the-project" / "copy.sqlite", path)
    made = db.backup(tmp_path / "data" / "out" / "copy.sqlite", path)

    assert names_in(tmp_path / "notes") == []
    assert made.path == disk / "copy.sqlite" and made.path.exists()


@pytest.mark.parametrize(
    "name", ["copy.sqlite-journal", "copy.sqlite-wal", "copy.sqlite-shm", "copy.sqlite.partial", "copy.sqlite.partial.work", ".."]
)
def test_a_name_that_working_files_have_is_not_a_name_for_a_backup(path, disk, name):
    database(path)

    with pytest.raises(db.BackupRefused, match="is not a name for a backup"):
        db.backup(disk / name, path)

    assert names_in(disk) == []


def test_a_place_that_does_not_keep_a_file_private_gets_no_backup(path, disk, monkeypatch):
    database(path)
    real_open = os.open

    def open_on_a_disk_without_permissions(file, flags, mode=0o777, **more):
        handle = real_open(file, flags, mode, **more)
        if str(file).endswith(".partial"):
            os.fchmod(handle, 0o644)
        return handle

    monkeypatch.setattr(os, "open", open_on_a_disk_without_permissions)

    with pytest.raises(db.BackupRefused, match="is not this user's alone: that place does not keep permissions"):
        db.backup(disk / "copy.sqlite", path)

    assert names_in(disk) == []


def test_a_place_where_a_file_cannot_be_given_a_second_name_gets_no_backup(path, disk, monkeypatch):
    """Some disks cannot give a file a second name. Renaming instead could write over a file that appeared meanwhile."""
    database(path)

    def no_second_names(*given, **named):
        raise PermissionError("dummy: this disk has no hard links")

    monkeypatch.setattr(os, "link", no_second_names)

    with pytest.raises(db.BackupRefused, match=r"could not be given a second name in .* \(PermissionError\)"):
        db.backup(disk / "copy.sqlite", path)

    assert names_in(disk) == []


def test_a_finished_copy_that_cannot_be_given_its_name_safely_is_not_renamed_and_not_kept(path, disk, monkeypatch):
    database(path)
    real_link = os.link

    def no_name_for_the_backup(source, target):
        if Path(target).name == "copy.sqlite":
            raise PermissionError("dummy: no more names on this disk")
        real_link(source, target)

    monkeypatch.setattr(os, "link", no_name_for_the_backup)

    with pytest.raises(db.BackupIncomplete, match=r"could not be given the name .* \(PermissionError\)"):
        db.backup(disk / "copy.sqlite", path)

    assert names_in(disk) == []


# The backup command.


def command(*arguments, cwd=None):
    return subprocess.run([sys.executable, "-m", "canarychat.db", "--backup", *arguments], cwd=cwd, capture_output=True, text=True)


def test_the_backup_command_writes_a_backup_of_the_database_of_the_project_and_says_what_it_made(tmp_path, disk):
    original = database(db.default_path())
    before = (original.read_bytes(), mode_of(original), original.stat().st_mtime_ns)

    done = command(cwd=disk)

    assert done.returncode == 0 and done.stderr == ""
    (made,) = (tmp_path / "data" / "backups").iterdir()
    lines = done.stdout.splitlines()
    assert lines[0] == f"Backup written: {made}"
    assert lines[1].startswith(f"It holds the {ALL_RECORDS} record(s) of {original} (schema version 4) as they were at 20")
    assert lines[2] == f"SHA-256 of the backup file: {hashlib.sha256(made.read_bytes()).hexdigest()}"
    assert lines[3:] == ["The database itself was only read."]
    assert MARK not in done.stdout
    assert everything_in(made) == everything_in(original) and mode_of(made) == 0o400
    assert (original.read_bytes(), mode_of(original), original.stat().st_mtime_ns) == before
    assert names_in(disk) == []  # nothing in the folder it was started in


def test_the_backup_command_writes_to_the_file_it_is_given(disk):
    original = database(db.default_path())

    done = command("copy.sqlite", cwd=disk)

    assert done.returncode == 0 and done.stdout.startswith(f"Backup written: {disk / 'copy.sqlite'}\n")
    assert everything_in(disk / "copy.sqlite") == everything_in(original)
    assert names_in(original.parent) == ["canarychat.sqlite"]  # and makes no backup folder then


def test_a_backup_made_by_the_command_passes_the_check_command(disk):
    database(db.default_path())
    command("copy.sqlite", cwd=disk)

    done = subprocess.run([sys.executable, "-m", "canarychat.db", "--check", "copy.sqlite"], cwd=disk, capture_output=True, text=True)

    assert done.returncode == 0 and done.stdout.startswith(f"Sound: copy.sqlite (schema version {db.SCHEMA_VERSION}).")


def test_the_backup_command_makes_nothing_where_there_is_no_database(tmp_path, disk):
    done = command(cwd=disk)

    assert done.returncode == 1
    assert done.stdout == f"There is no database at {db.default_path()}, so there is nothing to back up. Nothing was made.\n"
    assert names_in(tmp_path) == [] and names_in(disk) == []


def test_the_backup_command_refuses_a_file_that_is_already_there(disk):
    database(db.default_path())
    (disk / "copy.sqlite").write_text("dummy: the notes of the owner")

    done = command("copy.sqlite", cwd=disk)

    assert done.returncode == 1 and done.stdout == ""
    assert done.stderr == f"No backup was made: {disk / 'copy.sqlite'} is already there (a file), and nothing is written over.\n"
    assert (disk / "copy.sqlite").read_text() == "dummy: the notes of the owner" and names_in(disk) == ["copy.sqlite"]


@pytest.mark.parametrize("damage", ["cut off in the middle", "emptied", "a record that points to nothing"])
def test_the_backup_command_refuses_a_damaged_database_and_makes_no_backup_folder(tmp_path, damage):
    original = database(db.default_path())
    DAMAGE[damage](original)
    before = as_it_is(tmp_path / "data")

    done = command()

    assert done.returncode == 1 and done.stdout == ""
    assert done.stderr.startswith(f"No backup was made: {original} is damaged, so it is not used: ")
    assert "Traceback" not in done.stderr and MARK not in done.stderr
    assert as_it_is(tmp_path / "data") == before


def test_the_backup_command_does_not_undo_a_write_that_was_cut_off(tmp_path):
    original = database(db.default_path())
    killed_while_writing(original)
    before = as_it_is(tmp_path / "data")

    done = command()

    assert done.returncode == 1
    assert done.stderr.startswith(f"No backup was made: {original} was left in the middle of a write that was cut off")
    assert as_it_is(tmp_path / "data") == before


def test_the_backup_command_names_what_a_killed_backup_left_in_the_folder(tmp_path):
    original = database(db.default_path())
    db.backup_dir().mkdir(mode=0o700)
    killed_while_backing_up(original, db.backup_dir() / "cut-off.sqlite")

    done = command()

    left = [db.backup_dir() / "cut-off.sqlite.partial", db.backup_dir() / "cut-off.sqlite.partial.work"]
    assert done.returncode == 0
    assert done.stdout.splitlines()[-2:] == [
        f"Note: {left[0]} is left from a backup that was cut off. It is not a backup, and it can hold bait.",
        f"Note: the folder {left[1]} is left from a backup that was cut off. It holds a second name of an unfinished "
        "copy, which can hold bait. It is closed to changes: chmod u+w it before removing it.",
    ]
    assert left[0].is_file() and names_in(left[1]) == ["copy"]


def test_the_check_command_does_not_call_what_a_cut_off_backup_left_sound_even_when_it_is_whole(path, disk):
    database(path)
    left = disk / "copy.sqlite.partial"
    left.write_bytes(path.read_bytes())
    left.chmod(0o600)
    before = as_it_is(disk)

    done = subprocess.run([sys.executable, "-m", "canarychat.db", "--check", str(left)], capture_output=True, text=True)

    assert done.returncode == 1
    assert done.stdout.startswith(f"NOT A BACKUP: {left} is what a backup that was cut off left behind.")
    assert "Sound" not in done.stdout and as_it_is(disk) == before


def test_the_check_command_says_so_when_what_a_cut_off_backup_left_is_damaged(path, disk):
    database(path)
    killed_while_backing_up(path, disk / "copy.sqlite")

    done = subprocess.run([sys.executable, "-m", "canarychat.db", "--check", str(disk / "copy.sqlite.partial")], capture_output=True, text=True)

    assert done.returncode == 1 and "Sound" not in done.stdout


@pytest.mark.parametrize("arguments", [["one", "two"], ["--check"], ["--backup"]])
def test_the_backup_command_explains_itself_and_makes_nothing_when_it_is_not_understood(tmp_path, arguments):
    database(db.default_path())

    done = command(*arguments, cwd=tmp_path)

    assert done.returncode == 2 and "python -m canarychat.db --backup [FILE]" in done.stdout
    assert names_in(tmp_path) == ["data"] and names_in(tmp_path / "data") == ["canarychat.sqlite"]
