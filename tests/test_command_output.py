"""What a command prints when its output cannot encode the path of a file, or a name it was given.

On Linux the name of a folder need not be text in any encoding, and an output set to plain ASCII cannot
encode an accented letter. The database command spelled such a part out; the four other commands ended with
an error at the first path they printed, two of them after their work was done, and one of them said that
a record was not made which was. All five now set their output the same way, with one function of db.py,
and these tests start each of them as a program in a project folder with such a name.

The folder whose name is not text can only be made on Linux; the tests with it are skipped elsewhere, and
say so. The folder with an accented letter and an output set to ASCII runs everywhere.

Two more things of the same kind are tested here. A name that the owner types on the command line in an
encoding that is not UTF-8 is refused in plain words. And the files that the commands read and write as
text are UTF-8 on a system that is set to another encoding.

Only files in test folders are used, and every record is a dummy. No command here opens a website, and
the names of sites and owners are made up, on a host that cannot resolve.
"""

import codecs
import io
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from canarychat import db

CODE = Path(__file__).resolve().parent.parent / "src" / "canarychat"

# The name of the project folder, and an output that cannot encode it: set as on a desktop, where what
# cannot be printed is an error.
NAMES = [
    pytest.param(("proj\u00e9t".encode(), "ascii"), id="a letter that the output lacks"),
    pytest.param((b"odd-\xff", "utf-8"), id="a name that is not text"),
]


class Project:
    """A project folder of a test, and the commands started in it with the output that cannot encode its name."""

    def __init__(self, folder: Path, encoding: str, system: dict[str, str] | None = None):
        self.folder = folder
        self.encoding = encoding
        self.system = system or {}  # settings of the system that the commands are started with
        self.database = folder / db.DATA_FOLDER / db.DATABASE_NAME

    def run(self, *arguments, module: bool = True) -> subprocess.CompletedProcess:
        kept = {name: value for name, value in os.environ.items() if not (self.system and name.startswith(("LC_", "LANG")))}
        settings = {**kept, **self.system, db.PROJECT_VARIABLE: str(self.folder), "PYTHONIOENCODING": f"{self.encoding}:strict"}
        command = [sys.executable, "-m" if module else "-c", *map(os.fsencode, arguments)]
        return subprocess.run(command, capture_output=True, env=settings)

    def printed(self, text) -> bytes:
        """A path or a name as the command has to print it: what the output cannot encode is spelled out."""
        return str(text).encode(self.encoding, "backslashreplace")


@pytest.fixture(params=NAMES)
def project(request, tmp_path):
    name, encoding = request.param
    folder = Path(os.fsdecode(os.fsencode(tmp_path) + b"/" + name))
    try:
        folder.mkdir(mode=0o700)
    except OSError as failure:
        pytest.skip(f"this disk takes no name that is not text ({type(failure).__name__})")
    made = Project(folder.resolve(), encoding)
    # Without this the tests would pass in a folder that every output can print.
    assert b"\\" in made.printed(made.folder)
    with pytest.raises(UnicodeEncodeError):
        str(made.folder).encode(encoding)
    return made


def in_order(done: subprocess.CompletedProcess, result: int) -> bytes:
    """The command ended with this result and without an error of the program. Gives what it printed."""
    assert b"Traceback" not in done.stderr and b"Error" not in done.stderr, done.stderr.decode(errors="replace")
    assert done.returncode == result, (done.stdout + done.stderr).decode(errors="replace")
    return done.stdout


def unfinished_run(project, tool="Dummy chat"):
    """A dummy run that a command left without its traffic stored. Its traffic file was never there."""
    conn = db.connect(project.database)
    with conn:
        conn.execute(
            "INSERT INTO tool (name, type, address, tool_group, status, added_at) "
            "VALUES (?, 'website', 'https://chat.example.invalid', 'target', 'active', '2026-11-29')",
            (tool,),
        )
        conn.execute(
            "INSERT INTO run (tool_id, started_at, adapter, adapter_version, traffic_file) "
            "VALUES (1, ?, 'dummy', '0', 'data/traffic/run-1.flows')",
            (db.utc_now(),),
        )
    conn.close()


# The one function.


def test_the_output_spells_out_what_it_cannot_encode_once_it_is_set(monkeypatch):
    written = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(written, encoding="ascii", errors="strict"))
    odd = os.fsdecode(b"/home/dummy/proj\xc3\xa9t/odd-\xff")
    with pytest.raises(UnicodeEncodeError):
        print(odd)

    db.print_what_cannot_be_encoded()
    print(odd)
    sys.stdout.flush()

    assert sys.stdout.encoding == "ascii" and sys.stdout.errors == "backslashreplace"
    assert written.getvalue().endswith(rb"odd-\udcff" + b"\n") and b"\xff" not in written.getvalue()


def test_an_output_that_cannot_be_set_is_left_as_it_is(monkeypatch):
    kept = io.StringIO()  # has no way to be set, like the output a caller of main() can put in place
    monkeypatch.setattr(sys, "stdout", kept)

    db.print_what_cannot_be_encoded()
    print("still printed")

    assert sys.stdout is kept and kept.getvalue() == "still printed\n"


def test_every_command_sets_its_output_before_it_does_anything_else():
    """A command is a file of the code that can be started as a program. One that is added later is held to this too."""
    first = {}
    for file in sorted(CODE.rglob("*.py")):
        lines = file.read_text(encoding="utf-8").splitlines()
        for number, line in enumerate(lines):
            if line.startswith("if __name__ =="):
                first[file.relative_to(CODE).as_posix()] = lines[number + 1].strip()

    assert first == {
        "db.py": "print_what_cannot_be_encoded()",
        "canarytokens.py": "db.print_what_cannot_be_encoded()",
        "owners.py": "db.print_what_cannot_be_encoded()",
        "reports.py": "db.print_what_cannot_be_encoded()",
        "runner.py": "db.print_what_cannot_be_encoded()",
    }


# The commands, started as programs in a folder whose name their output cannot encode.


def test_the_database_command_names_the_database(project):
    made = in_order(project.run("canarychat.db"), 0)
    checked = in_order(project.run("canarychat.db", "--check"), 0)

    assert made.startswith(b"Database ready at " + project.printed(project.database) + b" (schema version ")
    assert checked.startswith(b"Sound: " + project.printed(project.database) + b" (schema version ")


def test_the_setup_file_is_written_and_named_and_the_command_does_not_fail_after_its_work(project):
    """The file was written and the command then ended with an error while it printed where the file is."""
    setup = project.folder / db.DATA_FOLDER / "canarytokens.toml"

    first = in_order(project.run("canarychat.canarytokens", "init"), 0)
    content = setup.read_bytes()
    again = in_order(project.run("canarychat.canarytokens", "init"), 1)

    assert first.startswith(b"Written: " + project.printed(setup) + b", with no links in it")
    assert again == project.printed(setup) + b" is already there and was not changed.\n"
    assert stat.S_IMODE(setup.stat().st_mode) == 0o600 and setup.read_bytes() == content


@pytest.mark.parametrize("command", ["check", "store"])
def test_the_setup_is_checked_under_the_name_of_its_file(project, command):
    """Both ended at their first line, so in such a folder nothing was checked and no link could be stored."""
    in_order(project.run("canarychat.canarytokens", "init"), 0)

    said = in_order(project.run("canarychat.canarytokens", command), 1).splitlines()

    assert said[0] == b"Canarytokens setup file: " + project.printed(project.folder / db.DATA_FOLDER / "canarytokens.toml")
    # The file has no link in it yet: every entry is listed with what it lacks, which is the whole of the check.
    assert said[-1] == b"Not ready: 7 thing(s) to put right. Nothing was stored and nothing was sent."
    assert not project.database.exists()


def test_an_alert_file_that_is_not_there_is_named(project):
    missing = project.folder / "no-alert-here.eml"

    said = in_order(project.run("canarychat.canarytokens", "alert", missing), 1)

    assert said == b"Not recorded: " + project.printed(missing) + b" does not exist.\n"


def test_the_report_is_written_and_named_and_the_command_does_not_fail_after_its_work(project):
    """The report was written and printed, and the command then ended with an error at its last line."""
    said = in_order(project.run("canarychat.reports"), 0)

    reports = sorted((project.folder / db.DATA_FOLDER / "reports").iterdir())
    assert len(reports) == 1 and reports[0].name.startswith("experiment-")
    assert said.endswith(b"Written to " + project.printed(reports[0]) + b"\n")
    assert said.startswith(project.printed(reports[0].read_text()))


def test_the_traffic_file_of_an_unfinished_run_is_named(project):
    unfinished_run(project)

    said = in_order(project.run("canarychat.runner", "--recover"), 1)

    traffic = project.folder / db.DATA_FOLDER / "traffic" / "run-1.flows"
    assert said.startswith(b"The traffic of run 1 is not stored yet: ") and said.count(b"\n") == 1
    assert b"(" + project.printed(traffic) + b")." in said


@pytest.mark.parametrize(
    "command",
    [
        ("canarychat.runner", "--recover"),
        ("canarychat.owners", "record", "shop.example.invalid", "Dummy Owner", "a dummy source"),
        ("canarychat.reports",),
        ("canarychat.db", "--check"),
    ],
    ids=lambda command: " ".join(command[:2]).removeprefix("canarychat."),
)
def test_a_database_that_others_can_read_is_refused_in_one_line_that_names_it(project, command):
    unfinished_run(project)
    project.database.chmod(0o644)

    done = project.run(*command)

    said = in_order(done, 1) + done.stderr
    assert said.count(b"\n") == 1 and project.printed(project.database) + b" is open to other users" in said
    assert stat.S_IMODE(project.database.stat().st_mode) == 0o644


# A name that the owner gives on the command line.


def test_an_owner_that_the_output_cannot_encode_is_recorded_and_the_command_says_so(tmp_path):
    """The check was stored, and the command then said "Not recorded" and gave the result of a failure,
    because the error of printing the name was taken for a refusal of the record."""
    project = Project(tmp_path, "ascii")
    owner = "Soci\u00e9t\u00e9 D\u00fcmmy"

    said = in_order(project.run("canarychat.owners", "record", "shop.example.invalid", owner, "a dummy source"), 0)

    assert b"Not recorded" not in said
    assert b"Check 1: example.invalid is owned by " + project.printed(owner) + b". Source: a dummy source\n" in said
    assert said.endswith(b"0 stored requests now have an owner; for 0 the owner is unknown\n")
    conn = db.connect(project.database)
    assert [tuple(row) for row in conn.execute("SELECT site, owner, method FROM owner_check")] == [("example.invalid", owner, "manual")]
    conn.close()


@pytest.mark.parametrize(
    "arguments, what",
    [
        (("record", b"shop.example.invalid", b"Dummy \xff Owner", b"a dummy source"), b"owner"),
        (("record", b"shop.example.invalid", b"Dummy Owner", b"a dummy \xff source"), b"source"),
        (("record", b"shop-\xff.invalid", b"Dummy Owner", b"a dummy source"), b"host name"),
        (("withdraw", b"shop.example.invalid", b"a dummy \xff reason"), b"reason"),
    ],
    ids=["owner", "source", "host name", "reason"],
)
def test_a_name_typed_in_an_encoding_that_is_not_utf_8_is_refused_in_plain_words(tmp_path, arguments, what):
    """The refusal was the error of Python's encoder, as the database met it: "'utf-8' codec can't encode ..."."""
    project = Project(tmp_path, "utf-8")
    in_order(project.run("canarychat.owners", "record", "shop.example.invalid", "Dummy Owner", "a dummy source"), 0)

    said = in_order(project.run("canarychat.owners", *arguments), 1).splitlines()

    assert said[-1] == b"Not recorded: the " + what + b" that was given is not text in UTF-8, so it cannot be stored; nothing was recorded"
    assert b"codec" not in said[-1] and b"udcff" not in said[-1] and b"\xff" not in said[-1]
    conn = db.connect(project.database)
    assert [tuple(row) for row in conn.execute("SELECT site, owner, source FROM owner_check")] == [
        ("example.invalid", "Dummy Owner", "a dummy source")
    ]
    conn.close()


# The files that the commands read and write as text, on a system that is set to another encoding than UTF-8.

# Python then reads and writes text files in plain ASCII unless the code names an encoding. These settings
# are there on every system, with no language installed.
ASCII_SYSTEM = {"LC_ALL": "C", "PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0"}
NAME = "Soci\u00e9t\u00e9 \u2602 chat"


@pytest.fixture
def ascii_system(tmp_path):
    project = Project(tmp_path, "ascii", ASCII_SYSTEM)
    asked = project.run("import os; print(open(os.devnull, 'w').encoding)", module=False)
    if codecs.lookup(in_order(asked, 0).decode().strip()).name != "ascii":
        pytest.skip("on this system text files are not ASCII under these settings")
    return project


def test_the_report_is_written_as_utf_8_whatever_the_system_is_set_to(ascii_system):
    """A name in the report that the encoding of the system lacks ended the command with an error, and left
    the report file of the day empty: the file is emptied before it is written."""
    unfinished_run(ascii_system, tool=NAME)

    said = in_order(ascii_system.run("canarychat.reports"), 0)

    (report,) = (ascii_system.folder / db.DATA_FOLDER / "reports").iterdir()
    assert NAME in report.read_bytes().decode("utf-8")
    assert ascii_system.printed(NAME) in said and said.startswith(ascii_system.printed(report.read_text(encoding="utf-8")))
    assert said.endswith(b"Written to " + ascii_system.printed(report) + b"\n")


def test_the_setup_file_is_read_as_utf_8_whatever_the_system_is_set_to(ascii_system):
    """TOML is UTF-8. A reminder with an accent made the whole file "cannot be read as text" on such a system,
    and on a system set to Latin-1 it was read as other letters than the ones in the file."""
    setup = ascii_system.folder / db.DATA_FOLDER / "canarytokens.toml"
    in_order(ascii_system.run("canarychat.canarytokens", "init"), 0)
    template = setup.read_bytes().decode("utf-8")
    assert template.count('memo = "cc-r1-control"') == 1
    setup.write_bytes(template.replace('memo = "cc-r1-control"', 'memo = "cc-r1-caf\u00e9"').encode("utf-8"))

    said = in_order(ascii_system.run("canarychat.canarytokens", "check"), 1)

    assert b"cannot be read as text" not in said
    assert ascii_system.printed("cc-r1-caf\u00e9") in said and b"Not ready: 7 thing(s) to put right." in said
    assert stat.S_IMODE(setup.stat().st_mode) == 0o600
