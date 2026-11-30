"""What a backup depends on that Linux does in its own way, and what a review of the backup on Linux found.

The backup was written and tried on macOS. On Linux four things are different, and each has tests here:

- The number that tells a file or a folder on the disk. The file system that most Linux machines use (ext4)
  gives the number of a folder that was removed to the next folder that is made; the file system of macOS never
  uses a number twice. The backup tells its working folder by that number, so on Linux a folder that another
  program made after removing the working folder was taken for it: it was removed, or its permissions were
  changed. The backup now holds its folder open, and a number is not given away while its folder is open.
- Permissions. A folder can hand its group down to every folder made in it, and an access list can open a file
  to one other user. On Linux both show in the permissions that the backup looks at.
- A second name for a link. Linux gives the link itself the second name; macOS follows the link.
- Names. On Linux the name of a folder need not be text in any encoding.

A test that needs something only Linux has is skipped elsewhere, and says so. The others run on macOS too:
there they hold, and on Linux they are the tests that failed before the fix.

Only files in test folders are used, and every record is a dummy, as in test_db_integrity.py. The "other program"
is the test, or a second program started by the test. Nothing is sent anywhere.
"""

# ruff: noqa: F811  (the fixtures disk, path and small_steps come from test_db_backup)

import errno
import fcntl
import os
import sqlite3
import stat
import struct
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
from test_db_backup_large import contents_of, larger_database
from test_db_backup_races import FOREIGN, WORK, files_in, made_here, put, state
from test_db_integrity import as_it_is, database

from canarychat import db

LINUX = sys.platform == "linux"


def open_handles():
    """Every file and folder this program holds open, by its number in the program."""
    found = set()
    for number in range(256):
        try:
            os.fstat(number)
        except OSError:
            continue
        found.add(number)
    return found


def handles_on(file):
    """How many handles this program holds on what is under this name now."""
    wanted = os.lstat(file)
    held = (os.fstat(number) for number in open_handles())
    return sum((status.st_dev, status.st_ino) == (wanted.st_dev, wanted.st_ino) for status in held)


def while_the_records_are_compared(monkeypatch, action):
    """Do something once in the moment after SQLite has closed the copy: the copy is written then, the private
    folder is still there, and the records of the database are read to be compared with it."""
    real_contents, done = db._contents, []

    def contents(conn):
        if not done:
            done.append(True)
            action()
        return real_contents(conn)

    monkeypatch.setattr(db, "_contents", contents)
    return done


# The number of a folder that was removed goes to the next folder that is made (ext4).


def remove_the_private_folder(folder):
    """What only a program that means to can do: open the closed folder of a backup again and take it away."""
    folder.chmod(0o700)
    (folder / "copy").unlink()
    folder.rmdir()


def an_empty_folder(folder):
    folder.mkdir()
    folder.chmod(0o755)


def a_folder_with_notes_in_it(folder):
    an_empty_folder(folder)
    (folder / "notes").write_bytes(FOREIGN)


IN_THE_PLACE_OF_THE_FOLDER = {"an empty folder": an_empty_folder, "a folder with a file in it": a_folder_with_notes_in_it}


def test_the_private_folder_is_held_open_from_the_moment_it_is_made_until_it_is_left(path, disk, small_steps, monkeypatch):
    """While it is held open, no other folder gets its number, so no other folder is ever taken for it."""
    database(path)
    before = open_handles()
    held = {}
    real_link = os.link

    def link(source, target):
        if Path(target).parent.name == WORK:
            held.update(as_soon_as_it_is_made=handles_on(disk / WORK))
        real_link(source, target)

    monkeypatch.setattr(os, "link", link)
    while_the_records_are_compared(monkeypatch, lambda: held.update(once_the_copy_is_written=handles_on(disk / WORK)))

    db.backup(disk / "copy.sqlite", path, progress=at("half way", lambda: held.update(half_way=handles_on(disk / WORK))))

    assert held == {"as_soon_as_it_is_made": 1, "half_way": 1, "once_the_copy_is_written": 1}
    assert open_handles() == before and names_in(disk) == ["copy.sqlite"]


@pytest.mark.parametrize("what", IN_THE_PLACE_OF_THE_FOLDER)
def test_a_folder_made_after_the_private_folder_was_removed_is_not_taken_for_it(path, disk, monkeypatch, what):
    """On ext4 the new folder got the number of the one that was removed. It was then taken for the private folder:
    an empty one was removed and the backup made as if nothing had happened, and one with a file in it had its
    permissions changed. (Where a number is never used twice, this held before the fix as well.)"""
    database(path)
    before = as_it_is(path.parent)
    there = {}

    def take_its_place():
        remove_the_private_folder(disk / WORK)
        IN_THE_PLACE_OF_THE_FOLDER[what](disk / WORK)
        there.update(folder=as_it_is(disk / WORK))

    done = while_the_records_are_compared(monkeypatch, take_its_place)

    with pytest.raises(db.BackupIncomplete) as given_up:
        db.backup(disk / "copy.sqlite", path)

    assert done and str(given_up.value) == (
        f"{disk / WORK} could not be taken away again: it is not as this backup made it; what is there was not touched"
    )
    assert as_it_is(disk / WORK) == there["folder"] and mode_of(disk / WORK) == 0o755
    assert names_in(disk) == [WORK]  # no backup, and the unfinished copy is gone
    assert as_it_is(path.parent) == before


@pytest.mark.parametrize("what", IN_THE_PLACE_OF_THE_FOLDER)
def test_leaving_the_private_folder_removes_nothing_when_a_folder_made_after_it_was_removed_has_its_name(disk, what):
    handle, made = made_here(disk / "copy.sqlite.partial")
    _, made_folder, held = db._second_name(disk / "copy.sqlite", made)
    remove_the_private_folder(disk / WORK)
    IN_THE_PLACE_OF_THE_FOLDER[what](disk / WORK)
    there = files_in(disk)

    gone = db._leave_the_folder(disk / WORK, made_folder, made)

    os.close(held)
    os.close(handle)
    assert gone is False and files_in(disk) == there and mode_of(disk / WORK) == 0o755


ENDINGS = {
    "is made": (lambda: None, None),
    "is stopped by hand": (stop_by_hand, KeyboardInterrupt),
    "fails": (lose_the_disk, db.BackupIncomplete),
}


@pytest.mark.parametrize("ending", ENDINGS)
def test_a_backup_leaves_no_file_and_no_folder_open_however_it_ends(path, disk, small_steps, ending):
    database(path)
    action, error = ENDINGS[ending]
    before = open_handles()

    if error is None:
        db.backup(disk / "copy.sqlite", path)
    else:
        with pytest.raises(error):
            db.backup(disk / "copy.sqlite", path, progress=at("half way", action))

    assert open_handles() == before
    assert names_in(disk) == (["copy.sqlite"] if error is None else [])


def test_a_backup_that_cannot_use_its_private_folder_leaves_no_file_and_no_folder_open(path, disk, monkeypatch):
    database(path)
    before = open_handles()
    real_link = os.link

    def no_second_name(source, target):
        if Path(target).parent.name == WORK:
            raise PermissionError("dummy: no second names on this disk")
        real_link(source, target)

    monkeypatch.setattr(os, "link", no_second_name)

    with pytest.raises(db.BackupRefused, match="could not be given a second name"):
        db.backup(disk / "copy.sqlite", path)

    assert open_handles() == before and names_in(disk) == []


def test_what_takes_the_name_of_the_private_folder_in_the_instant_it_is_made_is_not_used_and_not_removed(path, disk, monkeypatch):
    """The folder is opened by its name right after it is made. A file that has the name by then is not a folder
    of this backup: nothing is put into it, and it stays."""
    database(path)
    there = {}
    real_mkdir = os.mkdir

    def make_the_folder_and_lose_it(folder, mode=0o777):
        real_mkdir(folder, mode)
        if Path(folder).name == WORK:
            os.rmdir(folder)
            there.update(file=put(Path(folder)))

    monkeypatch.setattr(os, "mkdir", make_the_folder_and_lose_it)
    before = open_handles()

    with pytest.raises(db.BackupIncomplete, match="is not as this backup made it; what is there was not touched"):
        db.backup(disk / "copy.sqlite", path)

    assert state(disk / WORK) == there["file"] and names_in(disk) == [WORK]
    assert open_handles() == before


# A folder that hands its group down to what is made in it.


def test_a_backup_is_made_in_a_folder_that_hands_its_group_down_and_its_private_folder_is_closed_all_the_same(
    path, disk, small_steps, monkeypatch
):
    """On Linux a folder made in such a folder carries the same mark, so the private folder of the backup is made
    with permissions 2700 and not 700. It is still this user's alone, and it is closed like any other."""
    database(path)
    disk.chmod(0o2700)
    if mode_of(disk) != 0o2700:
        pytest.skip("this disk does not keep the mark that hands the group of a folder down")
    seen = {"while the copy is made": set()}
    real_mkdir = os.mkdir

    def mkdir(folder, mode=0o777):
        real_mkdir(folder, mode)
        if Path(folder).name == WORK:
            seen.update(made=mode_of(folder))

    monkeypatch.setattr(os, "mkdir", mkdir)

    made = db.backup(disk / "copy.sqlite", path, progress=lambda *step: seen["while the copy is made"].add(mode_of(disk / WORK)))

    if LINUX:
        assert seen["made"] == 0o2700
    assert seen["while the copy is made"] == {0o500}
    assert names_in(disk) == ["copy.sqlite"] and mode_of(made.path) == 0o400
    assert everything_in(made.path) == everything_in(path)


# An access list (POSIX ACL) that opens a file or a folder to one other user. Linux only.

ANOTHER_USER = 12345  # a number, not a user that has to exist
_OWNER, _NAMED_USER, _GROUP, _MASK, _OTHERS = 0x01, 0x02, 0x04, 0x10, 0x20
_NOBODY = 0xFFFFFFFF
READ, WRITE, EVERYTHING = 4, 2, 7


def access_list(owner, another_user):
    """An access list as Linux stores it: the owner, one other user, nobody else."""
    entries = [(_OWNER, owner, _NOBODY), (_NAMED_USER, another_user, ANOTHER_USER), (_GROUP, 0, _NOBODY)]
    entries += [(_MASK, another_user, _NOBODY), (_OTHERS, 0, _NOBODY)]
    return struct.pack("<I", 2) + b"".join(struct.pack("<HHI", *entry) for entry in entries)


def rights_of_others(file):
    """What the access list of a file gives to anybody but its owner, after the mask is applied. 0: nothing."""
    stored = os.getxattr(file, "system.posix_acl_access")
    entries = [struct.unpack("<HHI", stored[start : start + 8]) for start in range(4, len(stored), 8)]
    mask = next(rights for kind, rights, _ in entries if kind == _MASK)
    return max((rights & mask if kind != _OTHERS else rights) for kind, rights, _ in entries if kind != _OWNER and kind != _MASK)


def open_to_another_user(file, rights, handed_down=False):
    """Give one other user rights to a file or a folder, or, handed_down, to everything made in a folder later."""
    if not hasattr(os, "setxattr"):
        pytest.skip("access lists of this kind are a thing of Linux")
    name = "system.posix_acl_default" if handed_down else "system.posix_acl_access"
    before = mode_of(file)
    try:
        os.setxattr(file, name, access_list(before >> 6, rights))
    except OSError as failure:
        pytest.skip(f"this disk takes no access lists ({type(failure).__name__})")
    if handed_down:
        probe = file / "probe"
        probe.touch()
        applied = "system.posix_acl_access" in os.listxattr(probe)
        probe.unlink()
    else:
        applied = mode_of(file) != before
    if not applied:
        pytest.skip("this disk stores an access list and does not apply it")


def test_a_database_that_an_access_list_opens_to_another_user_is_not_backed_up(path, disk):
    """On Linux such a list shows in the permissions, in the place of the group, so the look at them finds it."""
    database(path)
    open_to_another_user(path, READ)
    before = as_it_is(path.parent)

    with pytest.raises(db.UnsafeDatabase, match=r"is open to other users of this computer \(its permissions are 640\)"):
        db.backup(disk / "copy.sqlite", path)

    assert names_in(disk) == [] and as_it_is(path.parent) == before


def test_a_folder_that_an_access_list_lets_another_user_write_to_is_refused(path, disk):
    database(path)
    open_to_another_user(disk, EVERYTHING)

    with pytest.raises(db.BackupRefused, match=r"other users of this computer can write to the folder .* \(its permissions are 770\)"):
        db.backup(disk / "copy.sqlite", path)

    assert names_in(disk) == []


def test_a_folder_that_an_access_list_lets_another_user_only_read_is_accepted(path, disk):
    database(path)
    open_to_another_user(disk, READ | 1)

    made = db.backup(disk / "copy.sqlite", path)

    assert mode_of(disk) == 0o750 and mode_of(made.path) == 0o400 and names_in(disk) == ["copy.sqlite"]


def test_a_backup_in_a_folder_that_hands_an_access_list_down_is_still_its_owners_alone(path, disk, small_steps):
    """Every file made in such a folder gets the list. The copy is made with permissions 600 and the backup has
    400, and that takes the place of the mask of the list: the other user is named in it and is given nothing."""
    database(path)
    open_to_another_user(disk, EVERYTHING, handed_down=True)
    seen = {}

    def look():
        partial, folder = disk / "copy.sqlite.partial", disk / WORK
        seen.update(copy=(mode_of(partial), rights_of_others(partial)), folder=(mode_of(folder), rights_of_others(folder)))

    made = db.backup(disk / "copy.sqlite", path, progress=at("half way", look))

    assert seen == {"copy": (0o600, 0), "folder": (0o500, 0)}
    assert mode_of(made.path) == 0o400 and rights_of_others(made.path) == 0
    assert names_in(disk) == ["copy.sqlite"] and everything_in(made.path) == everything_in(path)


# A second name for a link: Linux gives it to the link itself, macOS to the file the link leads to.


def test_a_link_that_takes_the_working_name_in_the_instant_its_second_name_is_made_is_not_given_to_sqlite(path, disk, monkeypatch):
    database(path)
    partial, elsewhere = disk / "copy.sqlite.partial", disk / "elsewhere"
    there = {"file": put(elsewhere, mode=0o600)}
    opened = []
    real_link, real_connect = os.link, sqlite3.connect

    def give_a_second_name_to_what_is_there_now(source, target):
        if Path(target).parent.name == WORK:
            partial.unlink()
            partial.symlink_to(elsewhere)
        real_link(source, target)

    monkeypatch.setattr(os, "link", give_a_second_name_to_what_is_there_now)
    monkeypatch.setattr(sqlite3, "connect", lambda name, *more, **options: opened.append(str(name)) or real_connect(name, *more, **options))

    with pytest.raises(db.BackupIncomplete, match="is not as this backup made it; what is there was not touched"):
        db.backup(disk / "copy.sqlite", path)

    assert not [name for name in opened if WORK in name]  # SQLite was not given what the link leads to
    assert state(elsewhere) == there["file"] and partial.is_symlink()
    assert names_in(disk) == ["copy.sqlite.partial", WORK, "elsewhere"] and names_in(disk / WORK) == ["copy"]
    if LINUX:
        assert (disk / WORK / "copy").is_symlink() and os.lstat(elsewhere).st_nlink == 1


def test_a_link_that_takes_the_working_name_in_the_instant_the_copy_gets_its_name_is_not_taken_for_the_backup(path, disk, monkeypatch):
    """On Linux the name of the backup then is a link, to a file that is not the copy. The backup says that no
    backup was made, and writes to nothing the link leads to."""
    database(path)
    partial, elsewhere = disk / "copy.sqlite.partial", disk / "elsewhere"
    there = {"file": put(elsewhere, mode=0o600)}
    real_link = os.link

    def name_what_is_there_now(source, target):
        if Path(target).name == "copy.sqlite":
            partial.unlink()
            partial.symlink_to(elsewhere)
        real_link(source, target)

    monkeypatch.setattr(os, "link", name_what_is_there_now)

    with pytest.raises(db.BackupIncomplete, match="is not the copy this backup wrote; what is there was not touched"):
        db.backup(disk / "copy.sqlite", path)

    assert state(elsewhere) == there["file"] and partial.is_symlink()
    assert names_in(disk) == ["copy.sqlite", "copy.sqlite.partial", "elsewhere"]
    if LINUX:
        assert (disk / "copy.sqlite").is_symlink()


# A name that is not text.


@pytest.fixture
def odd(disk):
    """A folder whose name holds a byte that is no UTF-8. Linux file systems take any bytes for a name."""
    folder = Path(os.fsdecode(os.fsencode(disk) + b"/odd-\xff"))
    try:
        folder.mkdir(mode=0o700)
    except OSError as failure:
        pytest.skip(f"this disk takes no name that is not text ({type(failure).__name__})")
    return folder


def test_a_backup_is_made_to_and_from_a_folder_whose_name_is_not_text(odd):
    original = database(odd / "store" / "test.sqlite")

    made = db.backup(odd / "copy.sqlite", original)

    assert names_in(odd) == ["copy.sqlite", "store"] and mode_of(made.path) == 0o400
    assert everything_in(made.path) == everything_in(original)


def test_the_backup_command_prints_a_path_whose_name_is_not_text_and_does_not_fail_after_its_work(odd):
    """The command made the backup and then ended with an error while it printed where the backup is: its last
    word was a traceback and its result said failure. The odd byte is now spelled out."""
    database(db.default_path())
    # As on a desktop whose language is set to UTF-8: what cannot be printed is an error there.
    desktop = {**os.environ, "PYTHONIOENCODING": "utf-8:strict"}
    command = [sys.executable, "-m", "canarychat.db", "--backup", os.fsencode(odd / "copy.sqlite")]

    done = subprocess.run(command, capture_output=True, env=desktop)
    again = subprocess.run(command, capture_output=True, env=desktop)

    assert done.returncode == 0 and b"Traceback" not in done.stderr, done.stderr
    assert done.stdout.startswith(b"Backup written: ") and rb"odd-\udcff/copy.sqlite" in done.stdout
    assert names_in(odd) == ["copy.sqlite"] and contents_of(odd / "copy.sqlite") == contents_of(db.default_path())
    assert again.returncode == 1 and b"Traceback" not in again.stderr and b"is already there (a file)" in again.stderr


# The disk is asked to hold the copy. Linux has one way to ask (fsync); macOS has a stronger one, tried first.


def what_it_is(handle):
    status = os.fstat(handle)
    return ("a folder" if stat.S_ISDIR(status.st_mode) else "a file"), status.st_dev, status.st_ino


def test_the_copy_and_then_its_folder_are_handed_to_the_disk_the_way_linux_has(path, disk, monkeypatch):
    database(path)
    monkeypatch.delattr(fcntl, "F_FULLFSYNC", raising=False)
    asked = []
    real_fsync = os.fsync
    monkeypatch.setattr(os, "fsync", lambda handle: asked.append((what_it_is(handle), names_in(disk))) or real_fsync(handle))

    made = db.backup(disk / "copy.sqlite", path)

    backup, folder = os.lstat(made.path), os.lstat(disk)
    assert asked == [
        # The copy, whole, before it is checked: no working folder is left then, and it has no name of a backup yet.
        (("a file", backup.st_dev, backup.st_ino), ["copy.sqlite.partial"]),
        # And the folder, once the copy has its name and has lost its working name.
        (("a folder", folder.st_dev, folder.st_ino), ["copy.sqlite"]),
    ]


def test_a_copy_that_the_disk_does_not_promise_to_hold_is_not_accepted(path, disk, monkeypatch):
    """Linux reports a failed write only once, to the program that asks. A backup that asked and was refused
    is not accepted, and is not asked for a second time."""
    database(path)
    before = as_it_is(path.parent)
    monkeypatch.delattr(fcntl, "F_FULLFSYNC", raising=False)
    asked = []

    def refuse(handle):
        asked.append(what_it_is(handle)[0])
        raise OSError(errno.EIO, "dummy: the disk did not take what was written")

    monkeypatch.setattr(os, "fsync", refuse)

    with pytest.raises(db.BackupIncomplete, match=r"could not be written to its end \(OSError\)"):
        db.backup(disk / "copy.sqlite", path)

    assert asked == ["a file"] and names_in(disk) == [] and as_it_is(path.parent) == before


# A write that the system itself refuses, not the test.

LIMITED_BACKUP = """
import resource, sys
from canarychat import db

limit = int(sys.argv[3])
resource.setrlimit(resource.RLIMIT_FSIZE, (limit, resource.getrlimit(resource.RLIMIT_FSIZE)[1]))
try:
    db.backup(sys.argv[2], sys.argv[1])
except db.BackupIncomplete as given_up:
    print(given_up)
    sys.exit(7)
"""


def test_a_copy_that_the_system_does_not_let_grow_to_its_end_leaves_no_part_of_it(path, disk):
    """The system is told to let this program write no file longer than a quarter of the database. What stops the
    copy is then the refusal of a real write, as a full disk gives it, half way through the file."""
    larger_database(path)
    before = as_it_is(path.parent)
    limit = path.stat().st_size // 4

    done = subprocess.run(
        [sys.executable, "-c", LIMITED_BACKUP, str(path), str(disk / "copy.sqlite"), str(limit)], capture_output=True, text=True
    )

    assert done.returncode == 7, done.stderr
    assert done.stdout.startswith(f"the backup to {disk / 'copy.sqlite'} could not be written to its end (")
    assert names_in(disk) == [] and as_it_is(path.parent) == before


# Another program that acts at moments of its own.


def test_a_file_under_the_name_of_the_backup_that_is_taken_away_right_after_it_was_seen_is_no_error(path, disk, monkeypatch):
    """The place was looked at twice, once to see whether a file is there and once to say what it is. A file that
    another program took away between the two ended the backup with an error that no command expects, and the
    backup command then said that there is no database. Found by the test below, which is why it is here."""
    database(path)
    place = disk / "copy.sqlite"
    put(place)
    real_lstat, seen = os.lstat, []

    def look_and_lose_it(file, *more, **options):
        found = real_lstat(file, *more, **options)
        if Path(os.fsdecode(file)) == place and not seen:
            seen.append(True)
            place.unlink()
        return found

    monkeypatch.setattr(os, "lstat", look_and_lose_it)

    with pytest.raises(db.BackupRefused, match=r"copy\.sqlite is already there \(a file\), and nothing is written over"):
        db.backup(place, path)

    assert seen and names_in(disk) == []

MARK = b"dummy: put here by another program "
IN_THE_WAY = """
import os, random, stat, sys, time
from pathlib import Path

disk, stop, log, mark = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4].encode()
random.seed(int(sys.argv[5]))
os.umask(0)
ready = log.with_name("ready")
FOLDER = "copy.sqlite.partial.work"
NAMES = ["copy.sqlite", "copy.sqlite.partial", FOLDER] + [
    base + ending for base in ("copy.sqlite", "copy.sqlite.partial") for ending in ("-journal", "-wal", "-shm")
]
put = 0
while not stop.exists():
    name = random.choice(NAMES)
    file = disk / name
    content = mark + os.urandom(8).hex().encode()
    try:
        if name == FOLDER:
            os.mkdir(file, 0o755)
        else:
            # Under its name the file is whole from the first moment, and it takes no name that is in use.
            handle = os.open(ready, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            os.write(handle, content)
            os.close(handle)
            try:
                os.link(ready, file)
            finally:
                os.unlink(ready)
    except FileExistsError:
        continue  # the backup has that name at this moment
    put += 1
    time.sleep(random.random() * 0.002)
    try:
        status = os.lstat(file)
        if name == FOLDER:
            same = stat.S_ISDIR(status.st_mode) and stat.S_IMODE(status.st_mode) == 0o755 and os.listdir(file) == []
            os.rmdir(file)
        else:
            same = stat.S_ISREG(status.st_mode) and stat.S_IMODE(status.st_mode) == 0o644 and status.st_nlink == 1
            same = same and file.read_bytes() == content
            os.unlink(file)
    except OSError as failure:
        same = False
        name = f"{name} ({type(failure).__name__})"
    if not same:
        with open(log, "a") as lines:
            lines.write(f"{name} was not as this program had made it\\n")
    time.sleep(random.random() * 0.02)
print(put)
"""


def only_the_other_programs(disk):
    """Whether what is in the folder now was all put there by the other program. It may take a file away meanwhile."""
    for name in names_in(disk):
        try:
            if name == WORK:
                ours = mode_of(disk / name) != 0o755
            else:
                ours = not (disk / name).read_bytes().startswith(MARK)
        except FileNotFoundError:
            continue
        if ours:
            return False
    return True


@pytest.mark.parametrize("seed", range(2))
def test_a_program_that_keeps_putting_files_in_the_way_never_has_one_changed_or_removed(tmp_path, path, disk, seed):
    """A second program puts a file under the name of the backup, the working name and the six names of working
    files, and a folder under the name of the private folder, at moments of its own, and looks at each again
    before it takes it away. Whatever a backup meets: it is made whole or not at all, and leaves nothing behind."""
    database(path)
    whole = contents_of(path)
    flags = tmp_path / "flags"
    flags.mkdir()
    other = subprocess.Popen(
        [sys.executable, "-c", IN_THE_WAY, str(disk), str(flags / "stop"), str(flags / "log"), MARK.decode(), str(seed)],
        stdout=subprocess.PIPE,
        text=True,
    )
    made = given_up = 0
    try:
        until = time.monotonic() + 60
        while made + given_up < 150 and time.monotonic() < until:
            assert other.poll() is None
            try:
                backup = db.backup(disk / "copy.sqlite", path)
            except (db.BackupRefused, db.UnsafeDatabase):
                # UnsafeDatabase: a file that others can read was put beside the copy just before it was looked at.
                given_up += 1
                assert only_the_other_programs(disk)
                continue
            made += 1
            status = os.lstat(backup.path)
            assert stat.S_ISREG(status.st_mode) and mode_of(backup.path) == 0o400 and status.st_nlink == 1
            # Read as a file that stands alone: the other program may have put a file beside the backup by now.
            check = sqlite3.connect(f"{backup.path.as_uri()}?mode=ro&immutable=1", uri=True)
            try:
                assert db._contents(check) == whole
            finally:
                check.close()
            backup.path.unlink()
            assert only_the_other_programs(disk)
    finally:
        (flags / "stop").touch()
        out, _ = other.communicate(timeout=60)

    assert other.returncode == 0 and int(out) > 0
    assert not (flags / "log").exists(), (flags / "log").read_text()
    assert made + given_up == 150 and names_in(disk) == []
