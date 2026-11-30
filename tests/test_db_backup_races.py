"""A backup removes only what it made itself: the unfinished copy, and the private folder in which SQLite is given
that copy under a second name. Whatever another program puts in its way, at whatever moment, stays as it is, also
when the backup is interrupted, fails or is killed.

At first SQLite wrote the copy under its own name and kept a journal beside it, under a name that anybody can
take. A file that another program put under that name was written into and deleted by SQLite, or removed when
the backup cleaned up after itself. Now the names SQLite takes for working files are in the private folder,
and it keeps no journal there either.

Only files in test folders are used, and every record is a dummy, as in test_db_integrity.py. The "other program"
is the test, or a second copy of this program started by the test. Nothing is sent anywhere.
"""

# ruff: noqa: F811  (the fixtures disk, path and small_steps come from test_db_backup)

import os
import sqlite3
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
WORK = "copy.sqlite.partial.work"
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


def test_no_working_file_is_beside_the_copy_or_in_its_private_folder_at_any_moment_of_a_backup(path, disk, small_steps, monkeypatch):
    """So a file under such a name is never one of this backup, and there is nothing of its own to clean up but the
    copy, its second name and the folder made for that name."""
    database(path)
    seen, inside, checked = [], [], []
    real_examine, real_contents = db.examine, db._contents

    def look(*at_the_copy):
        seen.append(names_in(disk))
        if (disk / WORK).exists():
            inside.append((names_in(disk / WORK), mode_of(disk / WORK), (disk / WORK / "copy").samefile(disk / "copy.sqlite.partial")))
        if at_the_copy:
            checked.append(names_in(disk))

    def examine(file, *more, **named):
        look(*[True] * Path(file).name.endswith(".partial"))
        return real_examine(file, *more, **named)

    monkeypatch.setattr(db, "examine", examine)
    monkeypatch.setattr(db, "_contents", lambda conn: look() or real_contents(conn))

    db.backup(disk / "copy.sqlite", path, progress=lambda status, remaining, total: look())

    assert len(seen) > 10 and {tuple(names) for names in seen} == {(), ("copy.sqlite.partial",), ("copy.sqlite.partial", WORK)}
    # The folder is private and closed, and holds the second name of the copy and nothing else: SQLite makes no file in it.
    assert len(inside) > 10 and all(found == (["copy"], 0o500, True) for found in inside)
    # And it is gone before the copy is looked at.
    assert checked == [["copy.sqlite.partial"]]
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
        if mode == 0o400:  # the copy is made read-only just before it gets its name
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
        if mode == 0o400:  # the copy is made read-only just before it gets its name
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
    # Only where the copy gets the name of the backup; its second name in the private folder is given as it is.
    monkeypatch.setattr(os, "link", lambda source, target: real_link(foreign if Path(target).name == "copy.sqlite" else source, target))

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


# The private folder in which SQLite is given the copy under a second name.


def a_file(folder):
    folder.write_bytes(FOREIGN)


def a_folder_with_a_file_in_it(folder):
    folder.mkdir()
    (folder / "copy-journal").write_bytes(FOREIGN)


def a_link_to_a_folder(folder):
    """SQLite would follow it, and write into the file named "copy" in the folder it leads to."""
    elsewhere = folder.with_name("elsewhere")
    elsewhere.mkdir()
    (elsewhere / "copy").write_bytes(FOREIGN)
    folder.symlink_to(elsewhere)


UNDER_THE_NAME_OF_THE_FOLDER = {
    "a file": a_file,
    "a folder with a file in it": a_folder_with_a_file_in_it,
    "a link to a folder": a_link_to_a_folder,
}


def files_in(folder):
    """Everything in a folder and below it, without the time of the folder itself."""
    return {name: found for name, found in as_it_is(folder).items() if name != "."}


@pytest.mark.parametrize("what", UNDER_THE_NAME_OF_THE_FOLDER)
def test_what_has_the_name_of_the_private_folder_is_in_the_way_and_is_not_touched(path, disk, what):
    database(path)
    UNDER_THE_NAME_OF_THE_FOLDER[what](disk / WORK)
    left = as_it_is(disk)

    with pytest.raises(db.BackupRefused) as refused:
        db.backup(disk / "copy.sqlite", path)

    assert str(refused.value) == (
        f"{disk / WORK} is in the way of a backup to {disk / 'copy.sqlite'}: it has the name of the working folder "
        "of a backup that is being written at this moment or was cut off; it was not touched"
    )
    assert as_it_is(disk) == left


@pytest.mark.parametrize("what", UNDER_THE_NAME_OF_THE_FOLDER)
def test_what_takes_the_name_of_the_private_folder_at_the_last_moment_is_not_used_and_not_removed(path, disk, monkeypatch, what):
    database(path)
    before = as_it_is(path.parent)
    there = {}

    def take_the_name():
        UNDER_THE_NAME_OF_THE_FOLDER[what](disk / WORK)
        there.update(files=files_in(disk))

    after_the_place_was_found_free(monkeypatch, take_the_name)

    with pytest.raises(db.BackupRefused, match=r"copy\.sqlite\.partial\.work is in the way of a backup to .*; it was not touched"):
        db.backup(disk / "copy.sqlite", path)

    assert files_in(disk) == there["files"]  # and the unfinished copy is gone again
    assert as_it_is(path.parent) == before


INSIDE = ["copy-journal", "copy-wal", "copy-shm", "notes"]


def open_the_folder_and_put(file, content=FOREIGN):
    """What only a program that means to can do: open the closed folder of a backup again, and make a file in it."""
    file.parent.chmod(0o700)
    return put(file, content)


@pytest.mark.skipif(os.geteuid() == 0, reason="permissions do not hold root back")
@pytest.mark.parametrize("name", INSIDE)
def test_no_file_can_be_made_in_the_private_folder_while_sqlite_has_the_copy_open(path, disk, small_steps, name):
    database(path)
    tried = []

    def try_to_put_a_file():
        try:
            put(disk / WORK / name)
        except PermissionError:
            tried.append(names_in(disk / WORK))

    made = db.backup(disk / "copy.sqlite", path, progress=at("half way", try_to_put_a_file))

    assert tried == [["copy"]]
    assert names_in(disk) == ["copy.sqlite"] and everything_in(made.path) == everything_in(path)


@pytest.mark.parametrize("name", INSIDE)
def test_a_file_put_into_the_private_folder_before_it_is_closed_is_found_before_sqlite_opens_the_copy(path, disk, monkeypatch, name, hot_journal):
    """SQLite would have deleted a journal or a log in that folder as it opened the copy, or played it into the copy."""
    database(path)
    before = as_it_is(path.parent)
    there, opened = {}, []
    real_link, real_connect = os.link, sqlite3.connect

    def give_the_second_name_while_a_file_appears(source, target):
        real_link(source, target)
        if Path(target).parent.name == WORK:
            there.update(file=put(disk / WORK / name, hot_journal, mode=0o600))

    monkeypatch.setattr(os, "link", give_the_second_name_while_a_file_appears)
    monkeypatch.setattr(sqlite3, "connect", lambda name, *more, **options: opened.append(str(name)) or real_connect(name, *more, **options))

    with pytest.raises(db.BackupIncomplete) as given_up:
        db.backup(disk / "copy.sqlite", path)

    assert str(given_up.value) == f"{disk / WORK} is not as this backup made it; what is there was not touched"
    assert not [name for name in opened if WORK in name]  # SQLite was not given the copy
    assert state(disk / WORK / name) == there["file"]
    assert names_in(disk) == [WORK] and names_in(disk / WORK) == [name]
    assert as_it_is(path.parent) == before


def test_another_file_under_the_second_name_before_the_folder_is_closed_is_not_given_to_sqlite(path, disk, monkeypatch):
    database(path)
    there, opened = {}, []
    real_link, real_connect = os.link, sqlite3.connect

    def give_the_second_name_and_lose_it(source, target):
        real_link(source, target)
        if Path(target).parent.name == WORK:
            Path(target).unlink()
            there.update(file=put(Path(target), mode=0o600))

    monkeypatch.setattr(os, "link", give_the_second_name_and_lose_it)
    monkeypatch.setattr(sqlite3, "connect", lambda name, *more, **options: opened.append(str(name)) or real_connect(name, *more, **options))

    with pytest.raises(db.BackupIncomplete, match="is not as this backup made it; what is there was not touched"):
        db.backup(disk / "copy.sqlite", path)

    assert not [name for name in opened if WORK in name]  # SQLite was not given that file
    assert state(disk / WORK / "copy") == there["file"]
    assert names_in(disk) == [WORK] and names_in(disk / WORK) == ["copy"]


def test_a_file_that_takes_the_working_name_in_the_instant_its_second_name_is_made_is_not_given_to_sqlite(path, disk, monkeypatch):
    """The second name is made from the working name, so in that instant it can lead to another file. That file is
    then neither opened nor removed; it keeps the second name it got."""
    database(path)
    partial = disk / "copy.sqlite.partial"
    there, opened = {}, []
    real_link, real_connect = os.link, sqlite3.connect

    def give_a_second_name_to_what_is_there_now(source, target):
        if Path(target).parent.name == WORK:
            partial.unlink()
            there.update(file=put(partial, mode=0o600))
        real_link(source, target)

    monkeypatch.setattr(os, "link", give_a_second_name_to_what_is_there_now)
    monkeypatch.setattr(sqlite3, "connect", lambda name, *more, **options: opened.append(str(name)) or real_connect(name, *more, **options))

    with pytest.raises(db.BackupIncomplete, match="is not as this backup made it; what is there was not touched"):
        db.backup(disk / "copy.sqlite", path)

    assert not [name for name in opened if WORK in name]
    assert state(partial) == there["file"] and (disk / WORK / "copy").samefile(partial)
    assert names_in(disk) == ["copy.sqlite.partial", WORK] and names_in(disk / WORK) == ["copy"]


def test_sqlite_makes_no_file_where_the_second_name_of_the_copy_was(path, disk, monkeypatch):
    database(path)
    real_connect = sqlite3.connect

    def connect_when_the_name_is_gone(name, *more, **options):
        if WORK in str(name):
            (disk / WORK).chmod(0o700)
            (disk / WORK / "copy").unlink()
        return real_connect(name, *more, **options)

    monkeypatch.setattr(sqlite3, "connect", connect_when_the_name_is_gone)

    with pytest.raises(db.BackupIncomplete, match=r"could not be written to its end \(unable to open database file\)"):
        db.backup(disk / "copy.sqlite", path)

    assert names_in(disk) == []


@pytest.mark.parametrize("ending", ENDINGS)
@pytest.mark.parametrize("name", INSIDE)
def test_a_file_put_into_the_private_folder_while_the_copy_is_made_is_not_removed_however_the_backup_ends(
    path, disk, small_steps, name, ending
):
    """The folder is closed then, so this takes a program that opens it again first."""
    database(path)
    before = as_it_is(path.parent)
    action, error = ENDINGS[ending]
    there = {}
    progress = then(
        at("half way", lambda: there.update(file=open_the_folder_and_put(disk / WORK / name))), at("after the last step", action)
    )

    with pytest.raises(error) as given_up:
        db.backup(disk / "copy.sqlite", path, progress=progress)

    if ending == "goes on":
        assert str(given_up.value) == (
            f"{disk / WORK} could not be taken away again: it is not as this backup made it; what is there was not touched"
        )
    assert state(disk / WORK / name) == there["file"]
    # No backup and no unfinished copy. The second name of the copy is gone; the folder stays for the file in it.
    assert names_in(disk) == [WORK] and names_in(disk / WORK) == [name]
    assert as_it_is(path.parent) == before


@pytest.mark.parametrize("ending", ENDINGS)
def test_another_file_under_the_second_name_of_the_copy_is_not_removed_however_the_backup_ends(path, disk, small_steps, ending):
    database(path)
    action, error = ENDINGS[ending]
    second = disk / WORK / "copy"
    there = {}

    def take_its_place():
        second.parent.chmod(0o700)
        second.unlink()
        there.update(file=put(second))

    with pytest.raises(error):
        db.backup(disk / "copy.sqlite", path, progress=then(at("half way", take_its_place), at("after the last step", action)))

    assert state(second) == there["file"]
    assert names_in(disk) == [WORK] and names_in(disk / WORK) == ["copy"]


def test_a_copy_that_another_program_gave_a_name_of_its_own_is_not_kept_as_a_backup(path, disk, small_steps):
    database(path)
    taken = disk / "taken"

    with pytest.raises(db.BackupIncomplete) as given_up:
        db.backup(disk / "copy.sqlite", path, progress=at("half way", lambda: os.link(disk / WORK / "copy", taken)))

    assert str(given_up.value) == (
        f"the copy for {disk / 'copy.sqlite'} has a second name that this backup did not give it, so it is not kept "
        "as a backup; the file under that name was not touched"
    )
    assert names_in(disk) == ["taken"] and mode_of(taken) == 0o600  # the name another program made is not removed


def test_another_folder_in_the_place_of_the_private_folder_is_not_removed_and_no_backup_is_made(path, disk, small_steps):
    database(path)
    there = {}

    def take_its_place():
        (disk / WORK).rename(disk / "moved-away")
        a_folder_with_a_file_in_it(disk / WORK)
        there.update(folder=files_in(disk / WORK))

    with pytest.raises(db.BackupIncomplete, match="could not be taken away again: it is not as this backup made it"):
        db.backup(disk / "copy.sqlite", path, progress=at("half way", take_its_place))

    assert files_in(disk / WORK) == there["folder"]
    assert names_in(disk) == [WORK, "moved-away"]  # no backup, and the working name of the copy is gone


def test_a_file_that_took_the_working_name_before_sqlite_is_given_the_copy_is_not_written_into(path, disk, monkeypatch):
    """SQLite is given the copy by a second name, which is made from the working name. The file it then opens
    must be the one this backup made."""
    database(path)
    partial = disk / "copy.sqlite.partial"
    there = {}
    real_mkdir = os.mkdir

    def make_the_folder_while_the_name_is_taken(folder, mode=0o777):
        real_mkdir(folder, mode)
        partial.unlink()
        there.update(file=put(partial, mode=0o600))

    monkeypatch.setattr(os, "mkdir", make_the_folder_while_the_name_is_taken)

    with pytest.raises(db.BackupIncomplete, match="is not the file this backup made any more; what is there now was not touched"):
        db.backup(disk / "copy.sqlite", path)

    assert state(partial) == there["file"] and os.lstat(partial).st_nlink == 1
    assert names_in(disk) == ["copy.sqlite.partial"]  # the folder and the second name made in it are gone again


def test_a_place_that_does_not_keep_a_folder_private_gets_no_backup(path, disk, monkeypatch):
    database(path)
    real_mkdir = os.mkdir

    def mkdir_on_a_disk_without_permissions(folder, mode=0o777):
        real_mkdir(folder, mode)
        os.chmod(folder, 0o755)

    monkeypatch.setattr(os, "mkdir", mkdir_on_a_disk_without_permissions)

    with pytest.raises(db.BackupRefused, match="a folder made in .* is not this user's alone: that place does not keep permissions"):
        db.backup(disk / "copy.sqlite", path)

    assert names_in(disk) == []


def test_a_place_where_the_folder_cannot_be_closed_gets_no_backup(path, disk, monkeypatch):
    database(path)
    real_fchmod, opened, real_connect = os.fchmod, [], sqlite3.connect
    monkeypatch.setattr(os, "fchmod", lambda handle, mode: None if mode == 0o500 else real_fchmod(handle, mode))
    monkeypatch.setattr(sqlite3, "connect", lambda name, *more, **options: opened.append(str(name)) or real_connect(name, *more, **options))

    with pytest.raises(db.BackupIncomplete, match="is not as this backup made it"):
        db.backup(disk / "copy.sqlite", path)

    assert not [name for name in opened if WORK in name] and names_in(disk) == []


def test_a_place_where_no_folder_can_be_made_gets_no_backup(path, disk, monkeypatch):
    database(path)

    def no_folders(folder, mode=0o777):
        raise PermissionError("dummy: no folders on this disk")

    monkeypatch.setattr(os, "mkdir", no_folders)

    with pytest.raises(db.BackupRefused, match=r"no folder can be made in .* \(PermissionError\)"):
        db.backup(disk / "copy.sqlite", path)

    assert names_in(disk) == []


def test_leaving_the_private_folder_removes_the_second_name_and_the_folder_and_nothing_beside_them(disk):
    partial = disk / "copy.sqlite.partial"
    handle, made = made_here(partial)
    second, made_folder, held = db._second_name(disk / "copy.sqlite", made)
    others = {name: put(disk / name) for name in [*BESIDE, "copy.sqlite", WORK + ".work", WORK + "-journal"]}
    assert second == disk / WORK / "copy" and second.samefile(partial) and mode_of(disk / WORK) == 0o500

    gone = db._leave_the_folder(disk / WORK, made_folder, made)

    assert gone is True and os.fstat(handle).st_nlink == 1
    os.close(held)
    os.close(handle)
    assert names_in(disk) == sorted([*others, "copy.sqlite.partial"])
    assert {name: state(disk / name) for name in others} == others


@pytest.mark.parametrize("name", INSIDE)
def test_leaving_the_private_folder_leaves_it_when_another_program_put_a_file_into_it(disk, name):
    handle, made = made_here(disk / "copy.sqlite.partial")
    _, made_folder, held = db._second_name(disk / "copy.sqlite", made)
    there = open_the_folder_and_put(disk / WORK / name)

    gone = db._leave_the_folder(disk / WORK, made_folder, made)

    os.close(held)
    os.close(handle)
    assert gone is False and names_in(disk / WORK) == [name] and state(disk / WORK / name) == there


def test_leaving_the_private_folder_removes_nothing_when_another_folder_has_its_name(disk):
    handle, made = made_here(disk / "copy.sqlite.partial")
    _, made_folder, held = db._second_name(disk / "copy.sqlite", made)
    (disk / WORK).rename(disk / "moved-away")
    (disk / WORK).mkdir(mode=0o755)
    there = files_in(disk)

    gone = db._leave_the_folder(disk / WORK, made_folder, made)

    os.close(held)
    os.close(handle)
    assert gone is False and files_in(disk) == there  # the other folder keeps its permissions too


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
        assert names_in(disk) == ["another.sqlite", "copy.sqlite.partial", WORK] and names_in(disk / WORK) == ["copy"]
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
