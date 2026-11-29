"""A backup removes one file only: the unfinished copy that it made itself. Whatever another program puts in its way,
at whatever moment, stays as it is, also when the backup is interrupted, fails or is killed.

Before, SQLite wrote the copy into the file itself and kept a journal beside it, under a name that anybody can
take. A file that another program put under that name was written into and deleted by SQLite, or removed when
the backup cleaned up after itself.

Only files in test folders are used, and every record is a dummy, as in test_db_integrity.py. The "other program"
is the test, or a second copy of this program started by the test. Nothing is sent anywhere.
"""

# ruff: noqa: F811  (the fixtures disk, path and small_steps come from test_db_backup)

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from test_db_backup import (  # noqa: F401  (disk, path and small_steps are fixtures)
    at,
    disk,
    everything_in,
    lose_the_disk,
    mode_of,
    names_in,
    path,
    small_steps,
    stop_by_hand,
)
from test_db_integrity import as_it_is, database, killed_while_writing

from canarychat import db

FOREIGN = b"dummy: the working file of another program"
# The names SQLite would take for working files of the unfinished copy, and of the backup itself.
BESIDE = [
    "copy.sqlite.partial-journal",
    "copy.sqlite.partial-wal",
    "copy.sqlite.partial-shm",
    "copy.sqlite-journal",
    "copy.sqlite-wal",
    "copy.sqlite-shm",
]


def put(file, content=FOREIGN, mode=0o644):
    """What another program does: make a file. Gives everything that tells whether it was touched afterwards."""
    file.write_bytes(content)
    file.chmod(mode)
    return state(file)


def state(file):
    status = os.lstat(file)
    content = file.read_bytes() if file.is_file() and not file.is_symlink() else None
    return content, status.st_ino, mode_of(file), status.st_mtime_ns


def after_the_place_was_found_free(monkeypatch, action):
    """Do something in the moment between the look at the place of the backup and the making of the copy."""
    real_place = db._backup_place

    def find_the_place_free(target, source):
        place = real_place(target, source)
        action()
        return place

    monkeypatch.setattr(db, "_backup_place", find_the_place_free)


def then(*progress):
    """Several progress functions as one."""

    def all_of_them(status, remaining, total):
        for function in progress:
            function(status, remaining, total)

    return all_of_them


# A file that another program puts where a working file of the backup would be.


@pytest.mark.parametrize("name", BESIDE)
def test_a_file_put_beside_the_copy_right_after_the_place_was_found_free_is_not_removed(path, disk, monkeypatch, name):
    """Before, SQLite deleted such a journal as it opened the copy, and the backup was made as if nothing had been there."""
    database(path)
    before = as_it_is(path.parent)
    there = {}
    after_the_place_was_found_free(monkeypatch, lambda: there.update(file=put(disk / name)))

    with pytest.raises(db.BackupRefused) as refused:
        db.backup(disk / "copy.sqlite", path)

    assert str(refused.value) == f"{disk / name} appeared while the backup was written, and it was not touched, and no backup is made beside it"
    assert state(disk / name) == there["file"]
    assert names_in(disk) == [name]  # no backup, and the unfinished copy is gone
    assert as_it_is(path.parent) == before


ENDINGS = {
    "goes on": (lambda: None, db.BackupRefused),
    "is stopped by hand": (stop_by_hand, KeyboardInterrupt),
    "fails": (lose_the_disk, db.BackupIncomplete),
}


@pytest.mark.parametrize("ending", ENDINGS)
@pytest.mark.parametrize("name", BESIDE)
def test_a_file_put_beside_the_copy_while_it_is_made_is_not_removed_however_the_backup_ends(path, disk, small_steps, name, ending):
    """Before, cleaning up after a backup that did not end well removed the journal beside the copy, whoever had made it."""
    database(path)
    before = as_it_is(path.parent)
    action, error = ENDINGS[ending]
    there = {}
    progress = then(at("half way", lambda: there.update(file=put(disk / name))), at("after the last step", action))

    with pytest.raises(error):
        db.backup(disk / "copy.sqlite", path, progress=progress)

    assert state(disk / name) == there["file"]
    assert names_in(disk) == [name]
    assert as_it_is(path.parent) == before


def test_no_working_file_is_beside_the_copy_at_any_moment_of_a_backup(path, disk, small_steps, monkeypatch):
    """So a file under such a name is never one of this backup, and there is nothing of its own to clean up but the copy."""
    database(path)
    seen = []
    real_examine, real_contents = db.examine, db._contents
    monkeypatch.setattr(db, "examine", lambda *given, **named: seen.append(names_in(disk)) or real_examine(*given, **named))
    monkeypatch.setattr(db, "_contents", lambda conn: seen.append(names_in(disk)) or real_contents(conn))

    db.backup(disk / "copy.sqlite", path, progress=lambda status, remaining, total: seen.append(names_in(disk)))

    assert len(seen) > 10 and {tuple(names) for names in seen} == {(), ("copy.sqlite.partial",)}
    assert names_in(disk) == ["copy.sqlite"]


# The journal of another database, which SQLite would play back into the copy.


@pytest.fixture
def hot_journal(tmp_path):
    """The journal that a program left which was killed in the middle of a write to another dummy database."""
    other = database(tmp_path / "data" / "other" / "other.sqlite")
    killed_while_writing(other)
    return other.with_name("other.sqlite-journal").read_bytes()


def test_the_journal_of_another_database_put_beside_the_copy_is_not_played_into_it_and_not_removed(path, disk, monkeypatch, hot_journal):
    database(path)
    journal = disk / "copy.sqlite.partial-journal"
    there = {}
    after_the_place_was_found_free(monkeypatch, lambda: there.update(file=put(journal, hot_journal)))

    with pytest.raises(db.BackupRefused, match="appeared while the backup was written, and it was not touched"):
        db.backup(disk / "copy.sqlite", path)

    assert state(journal) == there["file"] and names_in(disk) == [journal.name]


def test_a_journal_that_appears_in_the_moment_before_sqlite_reads_the_copy_is_not_played_into_it_and_not_removed(
    path, disk, monkeypatch, hot_journal
):
    """The latest moment: the look for such a file is over. SQLite is told to read the copy and nothing beside it."""
    database(path)
    journal = disk / "copy.sqlite.partial-journal"
    there = {}
    real_examine = db.examine

    def look_after_a_journal_appeared(file, *more, **named):
        if Path(file).name.endswith(".partial"):
            there.update(file=put(journal, hot_journal, mode=0o600), copy=Path(file).read_bytes())
        health = real_examine(file, *more, **named)
        if Path(file).name.endswith(".partial"):
            there.update(health=health, copy_after=Path(file).read_bytes())
        return health

    monkeypatch.setattr(db, "examine", look_after_a_journal_appeared)

    with pytest.raises(db.BackupRefused, match="appeared while the backup was written, and it was not touched"):
        db.backup(disk / "copy.sqlite", path)

    assert there["health"].sound  # SQLite did not so much as look at the journal: the copy was read as it is
    assert there["copy_after"] == there["copy"] and len(there["copy"]) == path.stat().st_size
    assert state(journal) == there["file"] and names_in(disk) == [journal.name]


def test_a_journal_that_others_can_read_and_that_appears_in_that_moment_is_not_even_read(path, disk, monkeypatch, hot_journal):
    database(path)
    journal = disk / "copy.sqlite.partial-journal"
    there = {}
    real_examine = db.examine

    def look_after_a_journal_appeared(file, *more, **named):
        if Path(file).name.endswith(".partial"):
            there.update(file=put(journal, hot_journal, mode=0o644))
        return real_examine(file, *more, **named)

    monkeypatch.setattr(db, "examine", look_after_a_journal_appeared)

    with pytest.raises(db.UnsafeDatabase, match="copy.sqlite.partial-journal is open to other users of this computer"):
        db.backup(disk / "copy.sqlite", path)

    assert state(journal) == there["file"] and names_in(disk) == [journal.name]


def test_a_journal_that_appears_while_the_records_of_the_copy_are_compared_is_not_removed(path, disk, monkeypatch, hot_journal):
    database(path)
    journal = disk / "copy.sqlite.partial-journal"
    there = {}
    real_contents = db._contents

    def compare_after_a_journal_appeared(conn):
        if (disk / "copy.sqlite.partial").exists() and (disk / "copy.sqlite.partial").stat().st_size and "looked" in there:
            there.update(file=put(journal, hot_journal, mode=0o600))
        there["looked"] = True
        return real_contents(conn)

    monkeypatch.setattr(db, "_contents", compare_after_a_journal_appeared)

    with pytest.raises(db.BackupRefused, match="appeared while the backup was written, and it was not touched"):
        db.backup(disk / "copy.sqlite", path)

    assert state(journal) == there["file"] and names_in(disk) == [journal.name]


@pytest.mark.parametrize("name", BESIDE)
def test_a_file_put_beside_the_copy_after_it_was_looked_at_still_keeps_it_from_becoming_a_backup(path, disk, monkeypatch, name):
    """The place is looked over once more just before the copy gets its name. Until then SQLite has the copy open,
    and it makes nothing of the new file: no second file beside a log, as it does for a database it takes to be in use."""
    database(path)
    there = {}
    real_contents = db._contents

    def compare_after_a_file_appeared(conn):
        if "looked" in there:
            there.update(file=put(disk / name))
        there["looked"] = True
        return real_contents(conn)

    monkeypatch.setattr(db, "_contents", compare_after_a_file_appeared)

    with pytest.raises(db.BackupRefused, match="appeared while the backup was written, and it was not touched, and no backup is made beside it"):
        db.backup(disk / "copy.sqlite", path)

    assert state(disk / name) == there["file"] and names_in(disk) == [name]


def test_a_journal_that_appears_beside_a_backup_in_the_moment_it_gets_its_name_is_not_removed_or_played_back(
    path, disk, monkeypatch, hot_journal
):
    """Nothing can be done about this moment but to leave both files alone. The backup cannot be written to."""
    database(path)
    journal = disk / "copy.sqlite-journal"
    there = {}
    real_fchmod = os.fchmod

    def accept_while_a_journal_appears(handle, mode):
        real_fchmod(handle, mode)
        there.update(file=put(journal, hot_journal, mode=0o600))

    monkeypatch.setattr(os, "fchmod", accept_while_a_journal_appears)

    made = db.backup(disk / "copy.sqlite", path)

    assert state(journal) == there["file"] and names_in(disk) == ["copy.sqlite", journal.name]
    assert db.examine(made.path).unfinished_write  # a look says so, and changes nothing
    assert state(journal) == there["file"] and mode_of(made.path) == 0o400
    journal.rename(disk / "moved-away")  # by its owner; the backup beside it was whole all the time
    assert db.examine(made.path).sound and everything_in(made.path) == everything_in(path)


# Another file under the working name of the copy.


def another_file(partial):
    partial.unlink()
    partial.write_bytes(FOREIGN)


def another_file_and_ours_moved_away(partial):
    partial.rename(partial.with_name("moved-away"))
    partial.write_bytes(FOREIGN)


def a_folder(partial):
    partial.unlink()
    partial.mkdir()


def a_link_to_another_file(partial):
    partial.unlink()
    partial.with_name("elsewhere").write_bytes(FOREIGN)
    partial.symlink_to(partial.with_name("elsewhere"))


IN_ITS_PLACE = {
    "another file": (another_file, ["copy.sqlite.partial"]),
    "another file, ours moved away": (another_file_and_ours_moved_away, ["copy.sqlite.partial", "moved-away"]),
    "a folder": (a_folder, ["copy.sqlite.partial"]),
    "a link to another file": (a_link_to_another_file, ["copy.sqlite.partial", "elsewhere"]),
}


@pytest.mark.parametrize("ending", ENDINGS)
@pytest.mark.parametrize("what", IN_ITS_PLACE)
def test_what_another_program_put_under_the_working_name_is_not_removed_however_the_backup_ends(path, disk, small_steps, what, ending):
    """The copy is told by what it is, not by its name."""
    database(path)
    partial = disk / "copy.sqlite.partial"
    replace, left = IN_ITS_PLACE[what]
    action, error = ENDINGS[ending]
    there = {}

    def take_its_place():
        replace(partial)
        there.update(file=state(partial))

    with pytest.raises(error if ending != "goes on" else db.BackupIncomplete) as given_up:
        db.backup(disk / "copy.sqlite", path, progress=then(at("half way", take_its_place), at("after the last step", action)))

    if ending == "goes on":
        assert str(given_up.value) == f"{partial} is not the file this backup wrote any more; what is there now was not touched"
    assert state(partial) == there["file"]
    assert names_in(disk) == left  # and no backup


def test_a_file_that_takes_the_name_of_the_backup_in_the_last_moment_is_not_written_over(path, disk, monkeypatch):
    database(path)
    there = {}
    real_fchmod = os.fchmod

    def accept_while_a_file_appears(handle, mode):
        real_fchmod(handle, mode)
        there.update(file=put(disk / "copy.sqlite"))

    monkeypatch.setattr(os, "fchmod", accept_while_a_file_appears)

    with pytest.raises(db.BackupRefused, match="appeared while the backup was written, and nothing is written over"):
        db.backup(disk / "copy.sqlite", path)

    assert state(disk / "copy.sqlite") == there["file"] and names_in(disk) == ["copy.sqlite"]


def test_a_file_that_got_the_name_of_the_backup_in_place_of_the_copy_is_not_taken_for_the_backup_and_not_removed(path, disk, monkeypatch):
    """The working name was taken over between the last look at it and the moment the copy gets its name."""
    database(path)
    foreign = disk / "elsewhere"
    there = {"file": put(foreign)}
    real_link = os.link
    monkeypatch.setattr(os, "link", lambda source, target: real_link(foreign, target))

    with pytest.raises(db.BackupIncomplete, match="is not the copy this backup wrote; what is there was not touched"):
        db.backup(disk / "copy.sqlite", path)

    assert (disk / "copy.sqlite").read_bytes() == FOREIGN and state(foreign) == there["file"]
    assert names_in(disk) == ["copy.sqlite", "elsewhere"]  # the copy itself is gone


# What the clean-up removes.


def made_here(file):
    """A file as the backup makes its copy: new, and held open. Gives the open file and what it is."""
    handle = os.open(file, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    return handle, os.fstat(handle)


def test_the_clean_up_removes_the_copy_it_made_and_nothing_beside_it(disk):
    partial = disk / "copy.sqlite.partial"
    handle, made = made_here(partial)
    others = {name: put(disk / name) for name in [*BESIDE, "copy.sqlite", "copy.sqlite.partial.partial"]}

    db._discard(partial, made)
    os.close(handle)

    assert names_in(disk) == sorted(others)
    assert {name: state(disk / name) for name in others} == others


@pytest.mark.parametrize("what", IN_ITS_PLACE)
def test_the_clean_up_leaves_what_is_under_the_name_of_the_copy_when_it_is_not_the_copy(disk, what):
    partial = disk / "copy.sqlite.partial"
    handle, made = made_here(partial)
    replace, left = IN_ITS_PLACE[what]
    replace(partial)
    there = state(partial)

    db._discard(partial, made)
    os.close(handle)

    assert state(partial) == there and names_in(disk) == left


def test_the_clean_up_does_nothing_when_the_copy_is_gone(disk):
    partial = disk / "copy.sqlite.partial"
    handle, made = made_here(partial)
    partial.unlink()
    journal = put(disk / "copy.sqlite.partial-journal")

    db._discard(partial, made)
    os.close(handle)

    assert names_in(disk) == ["copy.sqlite.partial-journal"] and state(disk / "copy.sqlite.partial-journal") == journal


# An interruption while the copy is written to its file.


def half_written(action):
    def write_half(handle, image):
        os.write(handle, image[: len(image) // 2])
        action()

    return write_half


@pytest.mark.parametrize("ending", ["is stopped by hand", "fails"])
@pytest.mark.parametrize("beside", [None, "copy.sqlite.partial-journal", "copy.sqlite-journal"])
def test_a_backup_interrupted_while_its_file_is_written_leaves_no_part_of_it_and_removes_nothing_else(
    path, disk, monkeypatch, ending, beside
):
    database(path)
    before = as_it_is(path.parent)
    action, error = ENDINGS[ending]
    there = {}

    def another_program_and_the_ending():
        if beside:
            there.update(file=put(disk / beside))
        action()

    monkeypatch.setattr(db, "_write", half_written(another_program_and_the_ending))

    with pytest.raises(error):
        db.backup(disk / "copy.sqlite", path)

    assert names_in(disk) == ([beside] if beside else [])
    assert not beside or state(disk / beside) == there["file"]
    assert as_it_is(path.parent) == before


def test_a_file_that_was_not_written_to_its_end_is_not_accepted(path, disk, monkeypatch):
    database(path)
    monkeypatch.setattr(db, "_write", half_written(lambda: None))

    with pytest.raises(db.BackupIncomplete, match="was not written to its end"):
        db.backup(disk / "copy.sqlite", path)

    assert names_in(disk) == []


def test_a_disk_that_takes_a_little_at_a_time_still_gets_the_whole_backup(path, disk, monkeypatch):
    database(path)
    real_write, calls = os.write, []
    monkeypatch.setattr(os, "write", lambda handle, data: calls.append(1) or real_write(handle, bytes(data[:1000])))

    made = db.backup(disk / "copy.sqlite", path)

    monkeypatch.undo()
    assert len(calls) > 100 and everything_in(made.path) == everything_in(path)


KILLED_WHILE_WRITING_THE_FILE = """
import os, signal, sys
from canarychat import db

def write_half_and_be_killed(handle, image):
    os.write(handle, image[: len(image) // 2])
    os.kill(os.getpid(), signal.SIGKILL)

db._write = write_half_and_be_killed
db.backup(sys.argv[2], sys.argv[1])
"""


def test_a_program_killed_while_the_file_is_written_leaves_half_a_copy_that_is_never_a_backup(path, disk):
    database(path)
    before = as_it_is(path.parent)

    done = subprocess.run([sys.executable, "-c", KILLED_WHILE_WRITING_THE_FILE, str(path), str(disk / "copy.sqlite")])

    partial = disk / "copy.sqlite.partial"
    assert done.returncode == -signal.SIGKILL
    assert names_in(disk) == ["copy.sqlite.partial"] and partial.stat().st_size == path.stat().st_size // 2
    assert as_it_is(path.parent) == before
    left = state(partial)
    journal = put(disk / "copy.sqlite.partial-journal")  # and whatever is put beside it later
    with pytest.raises(db.BackupRefused, match="is in the way of a backup"):
        db.backup(disk / "copy.sqlite", path)
    checked = subprocess.run([sys.executable, "-m", "canarychat.db", "--check", str(partial)], capture_output=True, text=True)
    assert checked.returncode == 1 and "Sound" not in checked.stdout
    assert state(partial) == left and state(disk / "copy.sqlite.partial-journal") == journal
    assert names_in(disk) == ["copy.sqlite.partial", "copy.sqlite.partial-journal"]


# Two backups at the same time.

HELD_BACKUP = """
import sys, time
from pathlib import Path
from canarychat import db
db._BACKUP_STEP = 4
reached, go_on = Path(sys.argv[3]), Path(sys.argv[4])

def wait_half_way(status, remaining, total):
    if remaining <= total // 2 and not reached.exists():
        reached.touch()
        until = time.monotonic() + 60
        while not go_on.exists() and time.monotonic() < until:
            time.sleep(0.01)

made = db.backup(sys.argv[2], sys.argv[1], progress=wait_half_way)
print(made.records)
"""


def test_a_second_backup_to_the_same_name_does_not_touch_the_one_that_is_being_written(tmp_path, path, disk):
    database(path)
    flags = tmp_path / "data" / "flags"
    flags.mkdir(parents=True)
    first = subprocess.Popen(
        [sys.executable, "-c", HELD_BACKUP, str(path), str(disk / "copy.sqlite"), str(flags / "reached"), str(flags / "go-on")],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        until = time.monotonic() + 60
        while not (flags / "reached").exists() and time.monotonic() < until:
            time.sleep(0.01)
        assert (flags / "reached").exists() and first.poll() is None
        being_written = state(disk / "copy.sqlite.partial")

        with pytest.raises(db.BackupRefused) as refused:
            db.backup(disk / "copy.sqlite", path)
        second = db.backup(disk / "another.sqlite", path)  # under another name it is made at the same time

        assert "it belongs to a backup that is being written at this moment or was cut off" in str(refused.value)
        assert state(disk / "copy.sqlite.partial") == being_written
        assert names_in(disk) == ["another.sqlite", "copy.sqlite.partial"]
    finally:
        (flags / "go-on").touch()
        out, _ = first.communicate(timeout=60)

    assert first.returncode == 0 and out.strip() == str(second.records)
    assert names_in(disk) == ["another.sqlite", "copy.sqlite"]
    assert everything_in(disk / "copy.sqlite") == everything_in(disk / "another.sqlite") == everything_in(path)


@pytest.mark.parametrize("round", range(3))
def test_of_several_backups_started_at_once_for_one_name_exactly_one_is_made_and_the_others_remove_nothing(disk, round):
    original = database(db.default_path())
    command = [sys.executable, "-m", "canarychat.db", "--backup", str(disk / "copy.sqlite")]

    started = [subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(5)]
    done = [(program.communicate(timeout=120), program.returncode) for program in started]

    assert sorted(code for _, code in done) == [0, 1, 1, 1, 1]
    for (out, error), code in done:
        assert "Traceback" not in error
        if code:
            # Which file a loser finds in its way depends on the moment; each message names it.
            assert out == "" and error.startswith("No backup was made: ") and "copy.sqlite" in error
            assert any(found in error for found in ("is in the way of a backup", "is already there", "appeared while"))
    assert names_in(disk) == ["copy.sqlite"]  # whole, and no unfinished copy of a loser beside it
    assert everything_in(disk / "copy.sqlite") == everything_in(original) and db.examine(disk / "copy.sqlite").sound
