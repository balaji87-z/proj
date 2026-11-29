"""A backup of a database that is larger than the memory SQLite works in.

The copy goes to its file as it is read, a few pages at a time, so no more of the database is held in memory
than SQLite keeps of any database. A backup that is interrupted then leaves a file that is written in part.
It is taken away again like any unfinished copy, with the private folder in which SQLite was given it, and
nothing that another program made is removed.

Only files in test folders are used, and every record is a dummy, as in test_db_integrity.py. The "other program"
is the test, or a second copy of this program started by the test. Nothing is sent anywhere.
"""

# ruff: noqa: F811  (the fixtures disk and path come from test_db_backup)

import os
import signal
import sqlite3
import subprocess
import sys
import time

import pytest
from test_db_backup import (  # noqa: F401  (disk and path are fixtures)
    ALL_RECORDS,
    MOMENTS,
    at,
    disk,
    killed_while_backing_up,
    lose_the_disk,
    mode_of,
    names_in,
    path,
    stop_by_hand,
)
from test_db_backup_races import HELD_BACKUP, WORK, put, state
from test_db_integrity import T, as_it_is, database

from canarychat import db

MIB = 1 << 20
# SQLite keeps about 2 MiB of a database in memory, so a copy of this size cannot stay there until its end.
LARGER = 8
# Large enough that holding it in memory, once or twice, would stand out from everything else the program holds.
MUCH_LARGER = 64

ENDINGS = {"is stopped by hand": (stop_by_hand, KeyboardInterrupt), "fails": (lose_the_disk, db.BackupIncomplete)}


def larger_database(file, megabytes=LARGER):
    """A sound database of about so many MiB, filled with dummy requests. Gives the number of its records."""
    database(file)
    requests = megabytes * 128
    conn = db.connect(file)
    with conn:
        conn.executemany(
            "INSERT INTO capture_flow (run_id, time, method, host, path, raw_ref) VALUES (1, ?, 'GET', ?, ?, 'dummy')",
            ((T, f"cdn{number}.example.invalid", f"/dummy-{number}/" + "x" * 8000) for number in range(requests)),
        )
    conn.close()
    assert file.stat().st_size > megabytes * MIB
    return ALL_RECORDS + requests


def contents_of(file):
    """The hash over every record of a database and the number of records, read without writing."""
    conn = sqlite3.connect(f"{file.as_uri()}?mode=ro", uri=True)
    try:
        return db._contents(conn)
    finally:
        conn.close()


# A larger database is backed up whole.


def test_a_database_larger_than_sqlites_memory_is_backed_up_whole(path, disk):
    records = larger_database(path)
    before = as_it_is(path.parent)

    made = db.backup(disk / "copy.sqlite", path)

    assert made.records == records and made.size == path.stat().st_size == made.path.stat().st_size
    assert contents_of(made.path) == contents_of(path) and db.examine(made.path).sound
    assert names_in(disk) == ["copy.sqlite"] and mode_of(made.path) == 0o400 and os.lstat(made.path).st_nlink == 1
    assert as_it_is(path.parent) == before


def test_the_copy_goes_to_its_file_while_it_is_made_and_not_at_the_end(path, disk):
    larger_database(path)
    sizes = []

    db.backup(disk / "copy.sqlite", path, progress=lambda status, remaining, total: sizes.append((disk / "copy.sqlite.partial").stat().st_size))

    whole = path.stat().st_size
    assert len(sizes) > 4 and sizes == sorted(sizes) and sizes[-1] == whole
    assert 0 < sizes[len(sizes) // 2] < whole  # half way, a part of it is in the file


MEASURED_BACKUP = """
import resource, sys
from canarychat import db

def most_memory_held():
    held = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return held if sys.platform == "darwin" else held * 1024

db.examine(sys.argv[1])  # the look alone, so that what follows is what the copy adds
before = most_memory_held()
made = db.backup(sys.argv[2], sys.argv[1])
print(made.size, most_memory_held() - before)
"""


def test_a_much_larger_database_is_not_held_in_memory_while_it_is_backed_up(path, disk):
    """Before, the whole copy was made in memory and then handed over as bytes: the database was held twice."""
    larger_database(path, MUCH_LARGER)

    done = subprocess.run(
        [sys.executable, "-c", MEASURED_BACKUP, str(path), str(disk / "copy.sqlite")], capture_output=True, text=True
    )

    assert done.returncode == 0, done.stderr
    size, more_memory = (int(number) for number in done.stdout.split())
    assert size == path.stat().st_size > MUCH_LARGER * MIB
    assert more_memory < size // 4
    assert contents_of(disk / "copy.sqlite") == contents_of(path)


# A write that is interrupted.


@pytest.mark.parametrize("ending", ENDINGS)
@pytest.mark.parametrize("moment", MOMENTS)
def test_a_larger_backup_interrupted_while_its_file_is_written_leaves_no_part_of_it(path, disk, moment, ending):
    larger_database(path)
    before = as_it_is(path.parent)
    action, error = ENDINGS[ending]
    written = []

    def interrupt():
        written.append(((disk / "copy.sqlite.partial").stat().st_size, names_in(disk), names_in(disk / WORK)))
        action()

    with pytest.raises(error):
        db.backup(disk / "copy.sqlite", path, progress=at(moment, interrupt))

    size, names, inside = written[0]
    assert names == ["copy.sqlite.partial", WORK] and inside == ["copy"]
    if moment == "half way":
        assert 0 < size < path.stat().st_size  # a part of the copy was in the file
    assert names_in(disk) == []
    assert as_it_is(path.parent) == before
    assert db.backup(disk / "copy.sqlite", path).size == path.stat().st_size  # and nothing is in the way of the next one


@pytest.mark.parametrize("ending", ENDINGS)
@pytest.mark.parametrize("beside", ["copy.sqlite.partial-journal", "copy.sqlite-journal", WORK + "-journal"])
def test_a_larger_backup_interrupted_while_its_file_is_written_removes_nothing_that_another_program_put_beside_it(
    path, disk, beside, ending
):
    larger_database(path)
    action, error = ENDINGS[ending]
    there = {}

    def another_program_and_the_ending():
        there.update(file=put(disk / beside))
        action()

    with pytest.raises(error):
        db.backup(disk / "copy.sqlite", path, progress=at("half way", another_program_and_the_ending))

    assert names_in(disk) == [beside] and state(disk / beside) == there["file"]


def test_a_larger_copy_that_the_disk_cut_short_is_not_accepted(path, disk, monkeypatch):
    larger_database(path)
    real_copy = db._copy_pages

    def copy_and_lose_the_end(source, copy, progress):
        real_copy(source, copy, progress)
        os.truncate(disk / "copy.sqlite.partial", path.stat().st_size // 2)

    monkeypatch.setattr(db, "_copy_pages", copy_and_lose_the_end)

    with pytest.raises(db.BackupIncomplete, match="was not written to its end"):
        db.backup(disk / "copy.sqlite", path)

    assert names_in(disk) == []


def test_a_larger_copy_that_lost_what_was_written_of_it_half_way_is_not_accepted(path, disk):
    """It has its full size at the end, and its first half is empty."""
    larger_database(path)
    lose_the_first_half = at("half way", lambda: os.truncate(disk / "copy.sqlite.partial", 0))

    with pytest.raises(db.BackupIncomplete, match=r"did not pass its check \(.*\), so it is not kept as a backup"):
        db.backup(disk / "copy.sqlite", path, progress=lose_the_first_half)

    assert names_in(disk) == []


def test_a_program_killed_while_a_larger_copy_is_written_leaves_a_part_that_is_never_a_backup(path, disk):
    records = larger_database(path)
    before = as_it_is(path.parent)
    partial, folder = disk / "copy.sqlite.partial", disk / WORK

    killed_while_backing_up(path, disk / "copy.sqlite")

    # What stays: the copy, written in part, and the private folder with its second name. SQLite left no file of its own.
    assert names_in(disk) == ["copy.sqlite.partial", WORK] and names_in(folder) == ["copy"]
    assert 0 < partial.stat().st_size < path.stat().st_size and (folder / "copy").samefile(partial)
    assert mode_of(partial) == 0o600 and mode_of(folder) == 0o500  # the folder is still closed
    assert as_it_is(path.parent) == before
    journal = put(disk / "copy.sqlite.partial-journal")  # and whatever is put beside it later
    left = as_it_is(disk)

    with pytest.raises(db.BackupRefused, match=r"copy\.sqlite\.partial is in the way of a backup"):
        db.backup(disk / "copy.sqlite", path)
    checked = subprocess.run([sys.executable, "-m", "canarychat.db", "--check", str(partial)], capture_output=True, text=True)
    assert checked.returncode == 1 and "Sound" not in checked.stdout
    assert as_it_is(disk) == left and state(disk / "copy.sqlite.partial-journal") == journal

    # Under another name the backup is made, whole, and what the killed one left is not touched.
    assert db.backup(disk / "another.sqlite", path).records == records
    assert {name: found for name, found in as_it_is(disk).items() if name.startswith("copy")} == {
        name: found for name, found in left.items() if name.startswith("copy")
    }

    # The owner takes the unfinished copy away and forgets the folder: it is still in the way, and still not touched.
    partial.unlink()
    (disk / "copy.sqlite.partial-journal").unlink()
    with pytest.raises(db.BackupRefused, match=r"copy\.sqlite\.partial\.work is in the way of a backup"):
        db.backup(disk / "copy.sqlite", path)
    assert names_in(disk) == ["another.sqlite", WORK] and names_in(folder) == ["copy"]

    # With the folder gone too, the backup is made under the name.
    folder.chmod(0o700)
    (folder / "copy").unlink()
    folder.rmdir()
    assert contents_of(db.backup(disk / "copy.sqlite", path).path) == contents_of(path)


SIGNALLED_HALF_WAY = """
import os, signal, sys
from canarychat import db
real = db._copy_pages

def copy_and_be_signalled(source, copy, progress):
    def step(status, remaining, total):
        if remaining <= total // 2:
            print(os.path.getsize(sys.argv[2] + ".partial"), flush=True)
            os.kill(os.getpid(), getattr(signal, sys.argv[1]))
    real(source, copy, step)

db._copy_pages = copy_and_be_signalled
sys.exit(db.main(["--backup", sys.argv[2]]))
"""


@pytest.mark.parametrize("sent", ["SIGINT", "SIGTERM", "SIGHUP"])
def test_the_backup_command_stopped_by_a_signal_while_a_larger_copy_is_written_leaves_no_part_of_it(disk, sent):
    original = db.default_path()
    larger_database(original)
    before = as_it_is(original.parent)

    done = subprocess.run([sys.executable, "-c", SIGNALLED_HALF_WAY, sent, str(disk / "copy.sqlite")], capture_output=True, text=True)

    written, said = done.stdout.splitlines()
    assert done.returncode == 130 and said.startswith("Stopped by hand. No backup was made")
    assert 0 < int(written) < original.stat().st_size  # a part of the copy was in the file when the signal came
    assert names_in(disk) == [] and as_it_is(original.parent) == before


# Several backups at the same time.


def held_half_way(tmp_path, source, target):
    """A second copy of this program that is half way through a backup and waits there. Gives it and what lets it go on."""
    flags = tmp_path / "flags"
    flags.mkdir()
    program = subprocess.Popen(
        [sys.executable, "-c", HELD_BACKUP, str(source), str(target), str(flags / "reached"), str(flags / "go-on")],
        stdout=subprocess.PIPE,
        text=True,
    )
    until = time.monotonic() + 60
    while not (flags / "reached").exists() and time.monotonic() < until and program.poll() is None:
        time.sleep(0.01)
    return program, flags / "go-on"


def test_a_second_backup_to_the_same_name_does_not_touch_a_larger_one_that_is_half_written(tmp_path, path, disk):
    records = larger_database(path)
    first, go_on = held_half_way(tmp_path, path, disk / "copy.sqlite")
    try:
        assert first.poll() is None
        being_written = as_it_is(disk)
        assert 0 < (disk / "copy.sqlite.partial").stat().st_size < path.stat().st_size

        with pytest.raises(db.BackupRefused) as refused:
            db.backup(disk / "copy.sqlite", path)
        second = db.backup(disk / "another.sqlite", path)  # under another name it is made at the same time

        assert "it belongs to a backup that is being written at this moment or was cut off" in str(refused.value)
        assert {name: found for name, found in as_it_is(disk).items() if name.startswith("copy")} == {
            name: found for name, found in being_written.items() if name != "."
        }
        assert names_in(disk) == ["another.sqlite", "copy.sqlite.partial", WORK] and names_in(disk / WORK) == ["copy"]
    finally:
        go_on.touch()
        out, _ = first.communicate(timeout=60)

    assert first.returncode == 0 and int(out) == second.records == records
    assert names_in(disk) == ["another.sqlite", "copy.sqlite"]
    assert contents_of(disk / "copy.sqlite") == contents_of(disk / "another.sqlite") == contents_of(path)


def test_a_database_can_be_written_to_again_as_soon_as_a_larger_backup_of_it_was_killed(tmp_path, path, disk):
    """The backup only reads, so what it holds of the database ends with it."""
    larger_database(path)
    first, go_on = held_half_way(tmp_path, path, disk / "copy.sqlite")
    try:
        assert first.poll() is None
    finally:
        first.send_signal(signal.SIGKILL)
        first.communicate(timeout=60)

    conn = db.connect(path)
    with conn:
        conn.execute("INSERT INTO bait (purpose, created_at) VALUES ('tool', ?)", (T,))
    conn.close()

    assert db.examine(path).sound and not go_on.exists()
    assert names_in(disk) == ["copy.sqlite.partial", WORK]


@pytest.mark.parametrize("round", range(2))
def test_of_several_larger_backups_started_at_once_for_one_name_exactly_one_is_made_and_nothing_is_left(disk, round):
    original = db.default_path()
    larger_database(original)
    command = [sys.executable, "-m", "canarychat.db", "--backup", str(disk / "copy.sqlite")]

    started = [subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(5)]
    done = [(program.communicate(timeout=120), program.returncode) for program in started]

    assert sorted(code for _, code in done) == [0, 1, 1, 1, 1]
    for (out, error), code in done:
        assert "Traceback" not in error
        if code:
            assert out == "" and error.startswith("No backup was made: ") and "copy.sqlite" in error
            assert any(found in error for found in ("is in the way of a backup", "is already there", "appeared while"))
    assert names_in(disk) == ["copy.sqlite"]  # whole, and neither an unfinished copy nor a folder of a loser beside it
    assert contents_of(disk / "copy.sqlite") == contents_of(original) and db.examine(disk / "copy.sqlite").sound


def test_larger_backups_started_at_once_for_different_names_are_all_made_whole(disk):
    original = db.default_path()
    larger_database(original)
    names = [f"copy-{number}.sqlite" for number in range(4)]

    started = [
        subprocess.Popen([sys.executable, "-m", "canarychat.db", "--backup", str(disk / name)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for name in names
    ]
    done = [(program.communicate(timeout=120), program.returncode) for program in started]

    assert [code for _, code in done] == [0, 0, 0, 0], [error for (_, error), _ in done]
    assert names_in(disk) == names
    assert {contents_of(disk / name) for name in names} == {contents_of(original)}
