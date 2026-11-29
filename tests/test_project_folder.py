"""Every command works on the files of the project folder, from whatever folder it is started in.

The project folder is found from the place of the code. The tests that must see that for themselves run
a copy of the code in a project folder of its own, inside the test folder, as programs started in other
folders. The other tests name a project folder with the variable, as conftest.py does for every test.

Only files in a test folder are used. The websites are stand-ins that only remember what they were
given, the requests of the one captured run go to a page served from this machine, and every link is
made up, on a host that cannot resolve.
"""

import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest
from test_bait_sending import FakeSite, NoCapture, fake_sites  # noqa: F401  (fake_sites is a fixture)
from test_capture import through
from test_db_permissions import ready_folder  # noqa: F401  (a fixture)
from test_interrupted_runs import SavedCapture, StepsAdapter, website  # noqa: F401  (website is a fixture)

from canarychat import canarytokens, db, owners, runner
from canarychat.capture import Capture
from canarychat.runner import run_test

REPO = Path(__file__).resolve().parent.parent


def everything_in(folder):
    return sorted(str(path.relative_to(folder)) for path in folder.rglob("*"))


def databases_under(folder):
    return sorted(path for ending in ("*.sqlite", "*.sqlite3", "*.db") for path in folder.rglob(ending))


@pytest.fixture
def elsewhere(tmp_path_factory):
    """An empty folder that is not in the project folder."""
    return tmp_path_factory.mktemp("elsewhere")


# Where the project folder is.


def test_the_project_folder_is_the_folder_of_the_code_whatever_the_current_folder_is(tmp_path, elsewhere, monkeypatch):
    monkeypatch.delenv(db.PROJECT_VARIABLE)
    found = set()
    for folder in (REPO, REPO / "src" / "canarychat", tmp_path, elsewhere, Path("/")):
        monkeypatch.chdir(folder)
        found.add((db.project_dir(), db.data_dir(), db.default_path()))

    assert found == {(REPO, REPO / "data", REPO / "data" / "canarychat.sqlite")}


def test_a_named_project_folder_is_used_from_every_folder_and_an_empty_name_counts_as_none(tmp_path, elsewhere, monkeypatch):
    for folder in (tmp_path, elsewhere, REPO):
        monkeypatch.chdir(folder)
        assert db.default_path() == tmp_path / "data" / "canarychat.sqlite"
    monkeypatch.setenv(db.PROJECT_VARIABLE, "")
    assert db.project_dir() == REPO


@pytest.mark.parametrize("named", ["data", ".", "..", "work/project", "~/project"])
def test_a_project_folder_named_from_the_current_folder_on_is_refused(tmp_path, monkeypatch, named):
    """Such a name would be another folder in every folder a command is started in."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "work" / "project").mkdir(parents=True)
    monkeypatch.setenv(db.PROJECT_VARIABLE, named)

    with pytest.raises(db.ProjectNotFound, match="must be the full path of the project folder"):
        db.connect()

    assert everything_in(tmp_path) == ["work", "work/project"]


def test_a_named_project_folder_that_is_not_there_is_refused_and_not_made(tmp_path, monkeypatch):
    """A mistyped name must not end in a new, empty database."""
    (tmp_path / "a-file").write_text("")
    for named in (tmp_path / "mistyped", tmp_path / "mistyped" / "deeper", tmp_path / "a-file"):
        monkeypatch.setenv(db.PROJECT_VARIABLE, str(named))
        with pytest.raises(db.ProjectNotFound, match="which is not a folder"):
            db.connect()

    assert everything_in(tmp_path) == ["a-file"]


# Each command, with what it gives and says when it finds the files of a project that is ready (ready_folder).
IN_PROCESS = {
    "owners label": (owners, ["label"], 0, "0 stored requests now have an owner"),
    "owners record": (owners, ["record", "unlisted.example", "Example Media Ltd", "its legal notice"], 0, "Check 1: unlisted.example is owned by"),
    "owners withdraw": (owners, ["withdraw", "unlisted.example", "the notice names another company"], 1, "no owner recorded by a person is in place"),
    "canarytokens init": (canarytokens, ["init"], 1, "is already there and was not changed"),
    "canarytokens check": (canarytokens, ["check"], 0, "Ready: 5 website links, 1 control link and 1 self-test link."),
    "canarytokens store": (canarytokens, ["store"], 0, "Already stored before: control, tool.deepai"),
    "canarytokens alert": (canarytokens, ["alert", "{alert}"], 0, "Already recorded as event 1. Nothing was added."),
    "runner recover": (runner, ["--recover"], 0, "No run was left unfinished: the traffic of every run is stored."),
    "runner plan": (runner, ["--plan"], 0, "iask: its own link is stored and was never sent"),
    "runner send-bait": (runner, ["--send-bait", "all"], 0, "iask: run 5, sent"),
    "runner check": (runner, [], 0, "iask: sent, answer:"),
    "runner check of one site": (runner, ["deepai"], 0, "deepai: sent, answer:"),
}
# These two read the setup file only.
OPEN_NO_DATABASE = {"canarytokens init", "canarytokens check"}


@pytest.mark.parametrize("command", IN_PROCESS)
def test_a_command_that_cannot_tell_the_project_folder_says_so_and_does_nothing(tmp_path, tmp_path_factory, elsewhere, monkeypatch, capsys, command):
    FakeSite.received, FakeSite.opened = {}, []
    monkeypatch.setattr(runner, "SITES", {site: FakeSite.for_name(site) for site in runner.SITES})
    monkeypatch.setattr(runner, "Capture", NoCapture)
    monkeypatch.chdir(elsewhere)
    monkeypatch.setenv(db.PROJECT_VARIABLE, str(tmp_path / "mistyped"))
    alert = tmp_path_factory.mktemp("mail") / "alert.eml"
    alert.write_text("a saved alert")
    alert.chmod(0o600)
    program, arguments, *_ = IN_PROCESS[command]

    code = program.main([str(alert) if argument == "{alert}" else argument for argument in arguments])

    output = capsys.readouterr().out
    assert code == 1 and output == f"Nothing was done: {db.PROJECT_VARIABLE} names {str(tmp_path / 'mistyped')!r}, which is not a folder.\n"
    assert everything_in(tmp_path) == [] and everything_in(elsewhere) == []
    assert FakeSite.opened == [] and FakeSite.received == {}


# Every command, started in another folder.


@pytest.mark.parametrize("command", IN_PROCESS)
def test_every_command_started_in_another_folder_works_on_the_database_of_the_project(
    ready_folder, fake_sites, tmp_path, elsewhere, monkeypatch, capsys, command  # noqa: F811
):
    database = ready_folder
    program, arguments, gives, says = IN_PROCESS[command]
    arguments = [str(tmp_path / "data" / "self-test.eml") if argument == "{alert}" else argument for argument in arguments]
    opened, real_connect = [], sqlite3.connect

    def connect(path, *more, **options):
        # The look at the file before it is used names it as an address: file:///the/full/path?mode=ro
        opened.append(Path(unquote(urlsplit(path).path)) if options.get("uri") else Path(path))
        return real_connect(path, *more, **options)

    monkeypatch.setattr(sqlite3, "connect", connect)
    monkeypatch.chdir(elsewhere)

    code = program.main(arguments)

    output = capsys.readouterr().out
    assert code == gives and says in output, output
    if command in OPEN_NO_DATABASE:
        assert opened == [] and str(tmp_path / "data" / "canarytokens.toml") in output
    else:
        assert opened and set(opened) == {database}
    assert everything_in(elsewhere) == []  # no data folder, no database, no report, no traffic
    assert databases_under(tmp_path) == [database]


def test_what_one_command_stores_the_next_finds_from_another_folder(ready_folder, fake_sites, tmp_path, tmp_path_factory, monkeypatch, capsys):  # noqa: F811
    folders = [tmp_path_factory.mktemp("started-in") for _ in range(4)]

    monkeypatch.chdir(folders[0])
    assert runner.main(["--send-bait", "deepai"]) == 0
    monkeypatch.chdir(folders[1])
    assert runner.main(["--plan", "deepai", "toolbaz"]) == 1
    planned = capsys.readouterr().out
    monkeypatch.chdir(folders[2])
    assert owners.main(["record", "unlisted.example", "Example Media Ltd", "its legal notice"]) == 0
    monkeypatch.chdir(folders[3])
    assert owners.main(["withdraw", "unlisted.example", "the notice names another company"]) == 0

    assert "deepai: cannot be sent (tool.deepai: its link was already used in run 1" in planned
    assert "toolbaz: its own link is stored and was never sent" in planned
    assert "Check 2: the owner of unlisted.example is unknown again." in capsys.readouterr().out
    assert list(fake_sites.received) == ["deepai"]
    assert [everything_in(folder) for folder in folders] == [[], [], [], []]
    assert databases_under(tmp_path) == [ready_folder]


def test_connecting_without_a_path_opens_the_same_database_from_every_folder(tmp_path, elsewhere, monkeypatch):
    monkeypatch.chdir(elsewhere)
    first = db.connect()
    with first:
        first.execute("INSERT INTO bait (purpose, created_at) VALUES ('control', ?)", (db.utc_now(),))
    first.close()
    (elsewhere / "deeper").mkdir()

    for folder in (tmp_path, tmp_path / "data", elsewhere / "deeper"):
        monkeypatch.chdir(folder)
        conn = db.connect()
        assert conn.execute("SELECT count(*) FROM bait").fetchone()[0] == 1
        conn.close()

    assert everything_in(elsewhere) == ["deeper"] and everything_in(tmp_path) == ["data", "data/canarychat.sqlite"]


# The commands as programs, with the project folder found from the place of the code.


def code_copied_to(folder):
    shutil.copytree(REPO / "src" / "canarychat", folder / "canarychat", ignore=shutil.ignore_patterns("__pycache__"))
    return folder


def start(code, folder, module, *arguments, project=None):
    """Start a command of the copied code in this folder. No project folder is named unless one is given."""
    env = {name: value for name, value in os.environ.items() if name != db.PROJECT_VARIABLE}
    env |= {"PYTHONPATH": str(code), "PYTHONDONTWRITEBYTECODE": "1"}
    if project is not None:
        env[db.PROJECT_VARIABLE] = str(project)
    # First, that the copy is what runs: the code of this checkout would work on the data folder of this checkout.
    which = subprocess.run([sys.executable, "-c", "import canarychat.db; print(canarychat.db.__file__)"], cwd=folder, env=env, capture_output=True, text=True)
    assert which.stdout.strip() == str(code / "canarychat" / "db.py"), which.stdout + which.stderr
    done = subprocess.run([sys.executable, "-m", module, *arguments], cwd=folder, env=env, capture_output=True, text=True)
    assert "Traceback" not in done.stderr, done.stderr
    return done.returncode, done.stdout + done.stderr


@pytest.fixture
def project(tmp_path):
    """A project folder of its own: a copy of the code and of pyproject.toml, and no data folder yet."""
    folder = tmp_path / "project"
    code_copied_to(folder / "src")
    shutil.copy(REPO / "pyproject.toml", folder)
    return folder


def test_commands_started_as_programs_in_different_folders_share_the_one_database_of_the_project(tmp_path, project):
    code, database = project / "src", project / "data" / "canarychat.sqlite"
    before = everything_in(project)
    empty, other = tmp_path / "empty", tmp_path / "other"
    # A folder where the commands were once started the old way: it has a data folder and a database of its own.
    stray = tmp_path / "stray" / "data" / "canarychat.sqlite"
    for folder in (empty, other):
        folder.mkdir()
    db.connect(stray).close()
    stray_before = (stray.read_bytes(), stray.stat().st_mtime_ns, everything_in(stray.parent))

    # No database yet: a command that only reads says so, and makes none.
    assert start(code, empty, "canarychat.runner", "--recover") == (0, "There is no database yet, so no run was left unfinished.\n")
    assert everything_in(project) == before

    made = start(code, empty, "canarychat.db")
    first = start(code, other, "canarychat.owners", "record", "ads.example", "Example Ads Ltd", "its legal notice")
    second = start(code, stray.parent.parent, "canarychat.owners", "record", "tracker.example", "Example Tracker Ltd", "its imprint")
    third = start(code, stray.parent, "canarychat.owners", "withdraw", "ads.example", "the notice names another company")
    recovered = start(code, project / "src" / "canarychat", "canarychat.runner", "--recover")
    report = start(code, Path("/"), "canarychat.reports")
    again = start(code, project, "canarychat.db")

    assert made == (0, f"Database ready at {database} (schema version {db.SCHEMA_VERSION}, {len(db.TABLES)} tables)\n")
    assert again == made
    # Each command found what the one before it had stored.
    assert first[0] == 0 and "Check 1: ads.example is owned by Example Ads Ltd." in first[1]
    assert second[0] == 0 and "Check 2: tracker.example is owned by Example Tracker Ltd." in second[1]
    assert third[0] == 0 and "Check 3: the owner of ads.example is unknown again." in third[1]
    assert recovered == (0, "No run was left unfinished: the traffic of every run is stored.\n")
    written = project / "data" / "reports" / f"experiment-{db.utc_now()[:10]}.md"
    assert report[0] == 0 and report[1].rstrip().endswith(f"Written to {written}") and written.is_file()
    conn = db.connect(database)
    assert [row[0] for row in conn.execute("SELECT site FROM owner_check ORDER BY id")] == ["ads.example", "tracker.example", "ads.example"]
    conn.close()
    # One database, in the project, and nothing where a command was started.
    assert databases_under(tmp_path) == [database, stray]
    assert everything_in(project) == sorted([*before, "data", "data/canarychat.sqlite", "data/reports", f"data/reports/{written.name}"])
    assert everything_in(empty) == [] and everything_in(other) == []
    assert (stray.read_bytes(), stray.stat().st_mtime_ns, everything_in(stray.parent)) == stray_before


def test_code_that_is_not_in_its_project_folder_makes_no_database_until_the_folder_is_named(tmp_path):
    """As when the code is installed as a copy, here inside the folder of another project."""
    code = code_copied_to(tmp_path / "another-project" / "lib")
    (tmp_path / "another-project" / "pyproject.toml").write_text('[project]\nname = "another-project"\n')
    named, started_in = tmp_path / "named", tmp_path / "started-in"
    named.mkdir()
    started_in.mkdir()
    before = everything_in(tmp_path)

    refused = [
        start(code, started_in, module, *arguments)
        for module, *arguments in (
            ["canarychat.db"], ["canarychat.reports"], ["canarychat.owners", "label"], ["canarychat.canarytokens", "init"],
            ["canarychat.canarytokens", "store"], ["canarychat.runner", "--recover"], ["canarychat.runner", "--plan"],
        )
    ]

    for code_given, output in refused:
        assert code_given == 1 and "this code is not in its project folder" in output and f"set {db.PROJECT_VARIABLE}" in output
    assert everything_in(tmp_path) == before

    made = start(code, started_in, "canarychat.db", project=named)

    assert made[0] == 0 and f"Database ready at {named / 'data' / 'canarychat.sqlite'} " in made[1]
    assert everything_in(tmp_path) == sorted([*before, "named/data", "named/data/canarychat.sqlite"])


# The traffic file of a run, which the database names.


def test_the_place_of_a_file_is_stored_from_the_project_folder_on_and_read_back_from_any_folder(tmp_path, elsewhere, monkeypatch):
    inside, outside = tmp_path / "data" / "traffic" / "run-1.flows", elsewhere / "run-1.flows"
    inside.parent.mkdir(parents=True)

    for folder in (tmp_path, inside.parent, elsewhere):
        monkeypatch.chdir(folder)
        assert db.stored_path(inside) == "data/traffic/run-1.flows" and db.stored_path(outside) == str(outside)
        assert db.path_from_stored("data/traffic/run-1.flows") == inside and db.path_from_stored(str(outside)) == outside
    # A file named from the current folder on is stored as the file it is, not as it was named.
    assert db.stored_path("run-1.flows") == str(outside)
    monkeypatch.chdir(inside.parent)
    assert db.stored_path("run-1.flows") == "data/traffic/run-1.flows"


def test_a_run_that_one_command_left_unfinished_is_closed_by_a_command_started_in_another_folder(
    tmp_path, tmp_path_factory, monkeypatch, capsys, website  # noqa: F811
):
    one, another = tmp_path_factory.mktemp("one"), tmp_path_factory.mktemp("another")
    monkeypatch.chdir(one)
    capture = Capture()
    proxy = capture.start("run-1")
    for path in ("/one", "/two"):
        through(proxy, f"http://127.0.0.1:{website.server_port}{path}")
    traffic = capture.stop()
    capture.release()
    conn = db.connect()
    with conn:
        tool = conn.execute(
            "INSERT INTO tool (name, type, address, tool_group, status, added_at) "
            "VALUES ('local', 'website', 'http://127.0.0.1:1/chat', 'target', 'active', '2026-12-01')"
        ).lastrowid

    def stopped_while_storing(*given):
        raise KeyboardInterrupt

    with monkeypatch.context() as patched:
        patched.setattr(runner, "add_requests", stopped_while_storing)
        with pytest.raises(KeyboardInterrupt):
            run_test(conn, tool, StepsAdapter(), "hello", capture=SavedCapture(traffic))
    left = conn.execute("SELECT traffic, traffic_file FROM run").fetchone()
    conn.close()
    assert traffic == tmp_path / "data" / "traffic" / "run-1.flows"
    assert (left["traffic"], left["traffic_file"]) == (None, "data/traffic/run-1.flows")

    monkeypatch.chdir(another)
    assert runner.main(["--recover"]) == 0

    output = capsys.readouterr().out
    assert "The 2 request(s) in its traffic file are now stored with it, as partial traffic" in output
    assert f"The file is kept: {traffic}" in output
    conn = db.connect()
    assert [row["path"] for row in conn.execute("SELECT path FROM capture_flow ORDER BY id")] == ["/one", "/two"]
    assert conn.execute("SELECT traffic, traffic_file FROM run").fetchone()[:] == ("partial", "data/traffic/run-1.flows")
    conn.close()
    assert everything_in(one) == [] and everything_in(another) == []
    assert databases_under(tmp_path) == [tmp_path / "data" / "canarychat.sqlite"]
