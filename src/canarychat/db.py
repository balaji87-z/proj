"""Database: one SQLite file holding the records in DATA-MODEL.md.

The file holds bait and must never leave the owner's machine.
"""

import fcntl
import hashlib
import os
import re
import signal
import sqlite3
import stat
import sys
import tomllib
from collections import Counter
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import cache
from pathlib import Path

SCHEMA_VERSION = 4

# Names the project folder where it cannot be told from the place of this code (project_dir).
PROJECT_VARIABLE = "CANARYCHAT_PROJECT"
PROJECT_NAME = "canarychat"
DATA_FOLDER = "data"
DATABASE_NAME = "canarychat.sqlite"

TABLES = (
    "tool",
    "run",
    "bait",
    "bait_value",
    "message",
    "capture_flow",
    "canary_event",
    "incident",
    "incident_event",
    "finding",
    "finding_incident",
    "disclosure",
    "owner_check",
    "safety_stop",
)

# The stored form of a time, as utc_text() writes it.
UTC_TEXT = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z")

_DIGIT = "[0-9]"
_DATE = f"{_DIGIT * 4}-{_DIGIT * 2}-{_DIGIT * 2}"
# One fixed format, so that sorting the text sorts by time.
_TIME = f"{_DATE}T{_DIGIT * 2}:{_DIGIT * 2}:{_DIGIT * 2}.{_DIGIT * 3}Z"


def _utc(column: str) -> str:
    return f"CHECK ({column} GLOB '{_TIME}')"


def _date(column: str) -> str:
    return f"CHECK ({column} GLOB '{_DATE}')"


# How the owner of a site was verified. Version 2 added this table and the link to it from capture_flow.
_OWNER_CHECK = f"""
-- One row per check of who owns a site. An owner stored with a request always points to the check behind it.
-- A check is never edited: a person corrects one by adding a check that replaces it.
CREATE TABLE owner_check (
    id          INTEGER PRIMARY KEY,
    site        TEXT NOT NULL CHECK (trim(site) <> ''),
    owner       TEXT CHECK (trim(owner) <> ''),
    method      TEXT NOT NULL CHECK (method IN ('list', 'tool_record', 'manual')),
    source      TEXT NOT NULL CHECK (trim(source) <> ''),
    checked_at  TEXT NOT NULL {_utc("checked_at")},
    replaces_id INTEGER UNIQUE REFERENCES owner_check (id),
    -- Only a check that takes an earlier one back has no owner, and only a person takes one back.
    CHECK (owner IS NOT NULL OR replaces_id IS NOT NULL),
    CHECK (replaces_id IS NULL OR method = 'manual')
) STRICT;
"""

_OWNER_CHECK_RULES = """
CREATE INDEX owner_check_site ON owner_check (site);
CREATE INDEX capture_flow_owner_check ON capture_flow (owner_check_id);

CREATE TRIGGER owner_check_replaces_a_manual_check_of_the_same_site BEFORE INSERT ON owner_check
WHEN EXISTS (SELECT 1 FROM owner_check WHERE id = NEW.replaces_id AND (site <> NEW.site OR method <> 'manual'))
BEGIN
    SELECT RAISE(ABORT, 'a check replaces only a manual check of the same site');
END;

CREATE TRIGGER owner_check_no_update BEFORE UPDATE ON owner_check
BEGIN
    SELECT RAISE(ABORT, 'a check is never edited; add a check that replaces it (DATA-MODEL.md rule 1)');
END;

CREATE TRIGGER owner_check_no_delete BEFORE DELETE ON owner_check
BEGIN
    SELECT RAISE(ABORT, 'records are never deleted (DATA-MODEL.md rule 1)');
END;

-- An owner without a check behind it would be an unverified name.
CREATE TRIGGER capture_flow_owner_has_its_check_insert BEFORE INSERT ON capture_flow
WHEN (NEW.host_owner IS NOT NULL AND NEW.owner_check_id IS NULL)
  OR EXISTS (SELECT 1 FROM owner_check WHERE id = NEW.owner_check_id AND owner IS NOT NEW.host_owner)
BEGIN
    SELECT RAISE(ABORT, 'an owner is stored only together with the check that verified it');
END;

CREATE TRIGGER capture_flow_owner_has_its_check_update BEFORE UPDATE OF host_owner, owner_check_id ON capture_flow
WHEN (NEW.host_owner IS NOT NULL AND NEW.owner_check_id IS NULL)
  OR EXISTS (SELECT 1 FROM owner_check WHERE id = NEW.owner_check_id AND owner IS NOT NEW.host_owner)
BEGIN
    SELECT RAISE(ABORT, 'an owner is stored only together with the check that verified it');
END;
"""

# Saved in the error of a run whose traffic held bait that was not its own. The words are fixed: they hold no bait.
ISOLATION_FAULT = "isolation: bait of another test was in the traffic"

# Why no bait is sent from this database any more. Version 3 added this table and the rules around it.
_SAFETY_STOP = f"""
-- One row per cause of the safety stop. While this table holds a row, no message with bait can be stored,
-- and the message is stored before it is typed, so no bait is sent. A row is never changed or deleted.
-- control_alarm: bait_id is the control bait and canary_event_id the access to it.
-- isolation_fault: run_id is the run whose traffic held bait that was not its own, bait_id that bait,
-- capture_flow_id the first request that held it and requests how many requests did.
CREATE TABLE safety_stop (
    id              INTEGER PRIMARY KEY,
    reason          TEXT NOT NULL CHECK (reason IN ('control_alarm', 'isolation_fault')),
    recorded_at     TEXT NOT NULL {_utc("recorded_at")},
    bait_id         INTEGER REFERENCES bait (id),
    canary_event_id INTEGER UNIQUE REFERENCES canary_event (id),
    run_id          INTEGER REFERENCES run (id),
    capture_flow_id INTEGER REFERENCES capture_flow (id),
    requests        INTEGER CHECK (requests > 0),
    detail          TEXT NOT NULL CHECK (trim(detail) <> ''),
    CHECK (
        (reason = 'control_alarm' AND canary_event_id IS NOT NULL AND bait_id IS NOT NULL
            AND run_id IS NULL AND capture_flow_id IS NULL AND requests IS NULL)
        OR (reason = 'isolation_fault' AND run_id IS NOT NULL AND canary_event_id IS NULL)
    ),
    UNIQUE (run_id, bait_id)
) STRICT;
"""

# What a database of version 2 already holds that is a cause: every access to control bait, and every run
# that was marked as having other bait in its traffic. Which bait that was, and in which request, was not
# stored then, so those rows say so.
_SAFETY_STOP_FROM_OLDER_RECORDS = f"""
INSERT INTO safety_stop (reason, recorded_at, bait_id, canary_event_id, detail)
SELECT 'control_alarm', canary_event.learned_at, bait.id, canary_event.id,
       'control bait, which is sent to nobody, was accessed: ' || canary_event.kind || ' at ' || canary_event.occurred_at
FROM canary_event
JOIN bait_value ON bait_value.id = canary_event.bait_value_id
JOIN bait ON bait.id = bait_value.bait_id
WHERE bait.purpose = 'control'
ORDER BY canary_event.id;

INSERT INTO safety_stop (reason, recorded_at, run_id, detail)
SELECT 'isolation_fault', coalesce(finished_at, started_at), id,
       'bait of another test was in the traffic of this run; which bait and which request was not stored at the time'
FROM run
WHERE instr(error, '{ISOLATION_FAULT}') > 0
ORDER BY id;
"""

_SAFETY_STOP_RULES = """
CREATE INDEX safety_stop_run ON safety_stop (run_id);
CREATE INDEX safety_stop_bait ON safety_stop (bait_id);

-- Any access to control bait stops the sending, whoever records the access and however.
CREATE TRIGGER canary_event_on_control_bait_is_a_safety_stop AFTER INSERT ON canary_event
WHEN (SELECT bait.purpose FROM bait_value JOIN bait ON bait.id = bait_value.bait_id
      WHERE bait_value.id = NEW.bait_value_id) = 'control'
BEGIN
    INSERT INTO safety_stop (reason, recorded_at, bait_id, canary_event_id, detail)
    VALUES (
        'control_alarm', NEW.learned_at, (SELECT bait_id FROM bait_value WHERE id = NEW.bait_value_id), NEW.id,
        'control bait, which is sent to nobody, was accessed: ' || NEW.kind || ' at ' || NEW.occurred_at
    );
END;

CREATE TRIGGER safety_stop_control_alarm_is_an_access_to_control_bait BEFORE INSERT ON safety_stop
WHEN NEW.reason = 'control_alarm' AND NOT EXISTS (
    SELECT 1 FROM canary_event
    JOIN bait_value ON bait_value.id = canary_event.bait_value_id
    JOIN bait ON bait.id = bait_value.bait_id
    WHERE canary_event.id = NEW.canary_event_id AND bait.id = NEW.bait_id AND bait.purpose = 'control'
)
BEGIN
    SELECT RAISE(ABORT, 'a control alarm stop needs the access to control bait that caused it');
END;

CREATE TRIGGER safety_stop_isolation_fault_is_other_bait_in_a_request_of_the_run BEFORE INSERT ON safety_stop
WHEN NEW.reason = 'isolation_fault' AND (
    EXISTS (SELECT 1 FROM message WHERE run_id = NEW.run_id AND bait_id = NEW.bait_id)
    OR EXISTS (SELECT 1 FROM capture_flow WHERE id = NEW.capture_flow_id AND run_id <> NEW.run_id)
)
BEGIN
    SELECT RAISE(ABORT, 'an isolation fault stop names bait that is not the bait of the run, and a request of that run');
END;

CREATE TRIGGER safety_stop_no_update BEFORE UPDATE ON safety_stop
BEGIN
    SELECT RAISE(ABORT, 'a safety stop is never changed (DATA-MODEL.md rule 1)');
END;

CREATE TRIGGER safety_stop_no_delete BEFORE DELETE ON safety_stop
BEGIN
    SELECT RAISE(ABORT, 'records are never deleted (DATA-MODEL.md rule 1)');
END;

CREATE TRIGGER message_no_bait_after_a_safety_stop BEFORE INSERT ON message
WHEN EXISTS (SELECT 1 FROM safety_stop)
BEGIN
    SELECT RAISE(ABORT, 'a safety stop is on record, so no bait is sent from this database');
END;
"""

# How a run ended before its time, and how much of its traffic is stored. Version 4 added these fields to run.
# traffic_file: the file the capture proxy saves the traffic of the run in, written before the browser opens,
# so that a run the program never finished can still be given its requests.
# interrupted: by_hand (Ctrl-C or a signal), browser_crash, or program_ended (found unfinished by a later command).
# traffic: complete (the stored requests are the whole traffic of a run that came to its end) or partial.
_RUN_ENDING_FIELDS = """
ALTER TABLE run ADD COLUMN traffic_file TEXT;
ALTER TABLE run ADD COLUMN interrupted TEXT CHECK (interrupted IN ('by_hand', 'browser_crash', 'program_ended'));
ALTER TABLE run ADD COLUMN traffic TEXT CHECK (traffic IN ('complete', 'partial'));
"""

_RUN_ENDING_RULES = """
-- Traffic counts as complete only for a run that came to its end. No record may say so of a run that was cut short.
CREATE TRIGGER run_traffic_is_complete_only_for_a_run_that_ended_insert BEFORE INSERT ON run
WHEN NEW.traffic = 'complete' AND (NEW.interrupted IS NOT NULL OR NEW.result IS NULL OR NEW.finished_at IS NULL)
BEGIN
    SELECT RAISE(ABORT, 'the traffic of a run that was interrupted or never finished is not complete');
END;

CREATE TRIGGER run_traffic_is_complete_only_for_a_run_that_ended_update
BEFORE UPDATE OF traffic, interrupted, result, finished_at ON run
WHEN NEW.traffic = 'complete' AND (NEW.interrupted IS NOT NULL OR NEW.result IS NULL OR NEW.finished_at IS NULL)
BEGIN
    SELECT RAISE(ABORT, 'the traffic of a run that was interrupted or never finished is not complete');
END;

-- Written once: partial traffic never becomes complete later, and a run keeps the file its traffic was saved in.
CREATE TRIGGER run_ending_is_recorded_once BEFORE UPDATE OF traffic_file, interrupted, traffic ON run
WHEN (OLD.traffic_file IS NOT NULL AND NEW.traffic_file IS NOT OLD.traffic_file)
  OR (OLD.interrupted IS NOT NULL AND NEW.interrupted IS NOT OLD.interrupted)
  OR (OLD.traffic IS NOT NULL AND NEW.traffic IS NOT OLD.traffic)
BEGIN
    SELECT RAISE(ABORT, 'the traffic file of a run, how it was interrupted and how much of its traffic is stored are recorded once');
END;
"""

# The steps that bring an older database up to date, by the version they start from.
_MIGRATIONS = {
    1: _OWNER_CHECK
    + "ALTER TABLE capture_flow ADD COLUMN owner_check_id INTEGER REFERENCES owner_check (id);\n"
    + _OWNER_CHECK_RULES,
    2: _SAFETY_STOP + _SAFETY_STOP_FROM_OLDER_RECORDS + _SAFETY_STOP_RULES,
    # Runs from before get no value: what their file was, and whether their traffic was whole, was not recorded.
    3: _RUN_ENDING_FIELDS + _RUN_ENDING_RULES,
}

_LEVELS = (
    "'leak_proven', 'prompts_retained', 'shares_prompts', "
    "'no_alarm_so_far', 'result_pending', 'not_testable'"
)

SCHEMA = f"""
CREATE TABLE tool (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL,
    type          TEXT NOT NULL CHECK (type IN ('website', 'telegram_bot', 'extension', 'android_app')),
    address       TEXT NOT NULL,
    operator      TEXT,
    users         INTEGER,
    users_source  TEXT,
    needs_login   TEXT NOT NULL DEFAULT 'unknown' CHECK (needs_login IN ('yes', 'no', 'unknown')),
    tool_group    TEXT NOT NULL CHECK (tool_group IN ('target', 'comparison', 'control')),
    status        TEXT NOT NULL CHECK (status IN ('candidate', 'active', 'not_testable', 'dropped')),
    status_reason TEXT,
    added_at      TEXT NOT NULL {_date("added_at")}
) STRICT;

CREATE TABLE run (
    id              INTEGER PRIMARY KEY,
    tool_id         INTEGER NOT NULL REFERENCES tool (id),
    started_at      TEXT NOT NULL {_utc("started_at")},
    finished_at     TEXT {_utc("finished_at")},
    adapter         TEXT NOT NULL,
    adapter_version TEXT NOT NULL,
    sender_ip       TEXT,
    result          TEXT CHECK (result IN ('sent', 'failed', 'blocked')),
    error           TEXT,
    traffic_file    TEXT,
    interrupted     TEXT CHECK (interrupted IN ('by_hand', 'browser_crash', 'program_ended')),
    traffic         TEXT CHECK (traffic IN ('complete', 'partial'))
) STRICT;

CREATE TABLE bait (
    id         INTEGER PRIMARY KEY,
    purpose    TEXT NOT NULL CHECK (purpose IN ('tool', 'control', 'self_test')),
    created_at TEXT NOT NULL {_utc("created_at")},
    retired_at TEXT {_utc("retired_at")}
) STRICT;

CREATE TABLE bait_value (
    id       INTEGER PRIMARY KEY,
    bait_id  INTEGER NOT NULL REFERENCES bait (id),
    kind     TEXT NOT NULL CHECK (kind IN ('link', 'login', 'aws_key', 'dns')),
    value    TEXT NOT NULL UNIQUE,
    receiver TEXT NOT NULL
) STRICT;

-- bait_id is unique: one bait is used for one message only (DATA-MODEL.md rule 5).
CREATE TABLE message (
    id        INTEGER PRIMARY KEY,
    run_id    INTEGER NOT NULL REFERENCES run (id),
    bait_id   INTEGER NOT NULL UNIQUE REFERENCES bait (id),
    template  TEXT NOT NULL,
    text_sent TEXT NOT NULL,
    answer    TEXT,
    sent_at   TEXT NOT NULL {_utc("sent_at")}
) STRICT;

CREATE TABLE capture_flow (
    id            INTEGER PRIMARY KEY,
    run_id        INTEGER NOT NULL REFERENCES run (id),
    time          TEXT NOT NULL {_utc("time")},
    method        TEXT NOT NULL,
    host          TEXT NOT NULL,
    path          TEXT NOT NULL,
    host_owner    TEXT,
    party         TEXT CHECK (party IN ('first', 'third')),
    bait_seen     INTEGER CHECK (bait_seen IN (0, 1)),
    bait_encoding TEXT,
    raw_ref       TEXT NOT NULL,
    owner_check_id INTEGER REFERENCES owner_check (id)
) STRICT;

CREATE TABLE canary_event (
    id            INTEGER PRIMARY KEY,
    bait_value_id INTEGER NOT NULL REFERENCES bait_value (id),
    occurred_at   TEXT NOT NULL {_utc("occurred_at")},
    learned_at    TEXT NOT NULL {_utc("learned_at")},
    kind          TEXT NOT NULL CHECK (kind IN ('link_open', 'dns_lookup', 'login_try', 'aws_call')),
    source_ip     TEXT,
    network       TEXT,
    country       TEXT,
    client        TEXT,
    detail        TEXT,
    class         TEXT CHECK (class IN (
                      'platform_fetch', 'expected_fetch', 'unclear', 'delayed_access',
                      'credential_use', 'after_disclosure', 'control_alarm', 'self_test')),
    raw           TEXT NOT NULL
) STRICT;

CREATE TABLE incident (
    id         INTEGER PRIMARY KEY,
    tool_id    INTEGER NOT NULL REFERENCES tool (id),
    level      TEXT CHECK (level IN ({_LEVELS})),
    summary    TEXT,
    control_ok INTEGER NOT NULL CHECK (control_ok IN (0, 1))
) STRICT;

-- The events an incident groups. One event belongs to at most one incident.
CREATE TABLE incident_event (
    canary_event_id INTEGER PRIMARY KEY REFERENCES canary_event (id),
    incident_id     INTEGER NOT NULL REFERENCES incident (id)
) STRICT;

CREATE TABLE finding (
    id          INTEGER PRIMARY KEY,
    tool_id     INTEGER NOT NULL REFERENCES tool (id),
    level       TEXT NOT NULL CHECK (level IN ({_LEVELS})),
    first_seen  TEXT NOT NULL {_date("first_seen")},
    last_seen   TEXT NOT NULL {_date("last_seen")},
    tests_total INTEGER NOT NULL CHECK (tests_total >= 0),
    state       TEXT NOT NULL CHECK (state IN ('draft', 'disclosed', 'published', 'fixed', 'withdrawn')),
    CHECK (first_seen <= last_seen)
) STRICT;

-- The incidents that support a finding. One incident supports at most one finding.
CREATE TABLE finding_incident (
    incident_id INTEGER PRIMARY KEY REFERENCES incident (id),
    finding_id  INTEGER NOT NULL REFERENCES finding (id)
) STRICT;

CREATE TABLE disclosure (
    id            INTEGER PRIMARY KEY,
    finding_id    INTEGER NOT NULL REFERENCES finding (id),
    sent_to       TEXT NOT NULL,
    sent_at       TEXT NOT NULL {_utc("sent_at")},
    shared        TEXT NOT NULL,
    reply         TEXT,
    publish_after TEXT NOT NULL {_date("publish_after")}
) STRICT;

CREATE INDEX run_tool ON run (tool_id);
CREATE INDEX bait_value_bait ON bait_value (bait_id);
CREATE INDEX message_run ON message (run_id);
CREATE INDEX capture_flow_run ON capture_flow (run_id);
CREATE INDEX canary_event_bait_value ON canary_event (bait_value_id);
CREATE INDEX incident_tool ON incident (tool_id);
CREATE INDEX incident_event_incident ON incident_event (incident_id);
CREATE INDEX finding_tool ON finding (tool_id);
CREATE INDEX finding_incident_finding ON finding_incident (finding_id);
CREATE INDEX disclosure_finding ON disclosure (finding_id);
{_OWNER_CHECK}{_OWNER_CHECK_RULES}{_SAFETY_STOP}{_SAFETY_STOP_RULES}{_RUN_ENDING_RULES}
-- Control bait is sent to nobody and self-test bait is opened by us, so neither is ever in a message.
CREATE TRIGGER message_bait_is_for_a_tool BEFORE INSERT ON message
WHEN (SELECT purpose FROM bait WHERE id = NEW.bait_id) <> 'tool'
BEGIN
    SELECT RAISE(ABORT, 'only bait with purpose tool can be sent in a message');
END;
""" + "".join(
    f"""
CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table}
BEGIN
    SELECT RAISE(ABORT, 'records are never deleted (DATA-MODEL.md rule 1)');
END;
"""
    for table in TABLES
    if table not in ("owner_check", "safety_stop")
)


def utc_text(moment: datetime) -> str:
    """The stored form of a time: UTC, milliseconds, ending in Z."""
    if moment.tzinfo is None:
        raise ValueError("a time without a time zone cannot be stored")
    return moment.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def utc_now() -> str:
    return utc_text(datetime.now(timezone.utc))


class ProjectNotFound(RuntimeError):
    """The project folder cannot be told. No file of the project was looked for, read or made."""


def project_dir() -> Path:
    """The folder of the project: the one that holds pyproject.toml, src/ and the private data folder.

    It is found from the place of this code, never from the folder a command is started in, so every
    command works on the same files wherever it is started. The variable CANARYCHAT_PROJECT names another
    folder; it is needed only where this code runs as a copy outside its project folder. Whatever cannot
    name one certain folder that exists raises ProjectNotFound: no other folder is used in its place.
    """
    named = os.environ.get(PROJECT_VARIABLE)
    if named:
        folder = Path(named)
        if not folder.is_absolute():
            # A path that starts in the current folder would name another folder from every folder.
            raise ProjectNotFound(f"{PROJECT_VARIABLE} must be the full path of the project folder, and it is {named!r}")
        if not folder.is_dir():
            raise ProjectNotFound(f"{PROJECT_VARIABLE} names {named!r}, which is not a folder")
        return folder.resolve()
    folder = Path(__file__).resolve().parents[2]
    try:
        with open(folder / "pyproject.toml", "rb") as file:
            name = tomllib.load(file).get("project", {}).get("name")
    except (OSError, ValueError, AttributeError):
        name = None
    if name != PROJECT_NAME:
        raise ProjectNotFound(
            f"this code is not in its project folder (it is in {Path(__file__).resolve().parent}), so the folder with "
            f"the database cannot be told from it; set {PROJECT_VARIABLE} to the full path of the project folder"
        )
    return folder


def data_dir() -> Path:
    """The private folder of the project. Every file the commands keep is in it."""
    return project_dir() / DATA_FOLDER


def default_path() -> Path:
    """The database of the project, the one every command uses."""
    return data_dir() / DATABASE_NAME


def stored_path(path: str | os.PathLike) -> str:
    """The form in which the place of a file is stored: from the project folder on for a file inside it.

    What is stored then names the same file from whatever folder a later command is started in, and still
    does after the project folder is moved. A file outside the project folder is stored with its full path.
    """
    full = Path(path).resolve()
    try:
        return full.relative_to(project_dir()).as_posix()
    except (ValueError, ProjectNotFound):
        return str(full)


def path_from_stored(text: str) -> Path:
    """The file that a stored place names (stored_path)."""
    path = Path(text)
    return path if path.is_absolute() else project_dir() / path


class DatabaseRefused(RuntimeError):
    """A database file that is there and that this code does not use. Nothing in it was changed."""


class UnsafeDatabase(DatabaseRefused):
    """A database file that already exists and is not this user's alone. It was not opened."""


class DamagedDatabase(DatabaseRefused):
    """A database file that is damaged. It was only read: not repaired, not written over, not removed, not replaced."""


class UnsupportedDatabase(DatabaseRefused):
    """A database file this code cannot use: another schema version, or not its tables. It was only read."""


# What SQLite keeps beside the database while it writes. Each can hold the same records as the file itself.
_BESIDE = ("", "-journal", "-wal", "-shm")


def _refuse_shared(path: Path) -> None:
    """Raise UnsafeDatabase unless the file, and what SQLite keeps beside it, is this user's alone."""
    for ending in _BESIDE:
        file = path.with_name(path.name + ending)
        try:
            status = file.stat()
        except FileNotFoundError:
            if ending:
                continue
            raise UnsafeDatabase(f"{file} is a link to a file that does not exist, so it is not used") from None
        except OSError as failure:
            raise UnsafeDatabase(f"{file} cannot be checked ({type(failure).__name__}), so it is not used") from None
        if not stat.S_ISREG(status.st_mode):
            raise UnsafeDatabase(f"{file} is not a file, so it is not used")
        if status.st_uid != os.geteuid():
            raise UnsafeDatabase(f"{file} belongs to another user of this computer, so it is not used")
        mode = stat.S_IMODE(status.st_mode)
        if mode & 0o077:
            raise UnsafeDatabase(
                f"{file} is open to other users of this computer (its permissions are {mode:03o}), so it is not used; "
                f"if nobody else has changed it, make it private with: chmod 600 {file}"
            )


# What a file that holds an SQLite database begins with, and how many bytes SQLite's own header is.
_MAGIC = b"SQLite format 3\x00"
_HEADER = 100
# How many findings SQLite's integrity check is asked for. A damaged file can have thousands.
_FINDINGS = 20
# Errors that say nothing about the file: it is in use, or it cannot be reached. They are passed on as they are.
_NO_VERDICT = (
    "SQLITE_BUSY",
    "SQLITE_LOCKED",
    "SQLITE_CANTOPEN",
    "SQLITE_PERM",
    "SQLITE_AUTH",
    "SQLITE_IOERR",
    "SQLITE_NOMEM",
    "SQLITE_FULL",
    "SQLITE_INTERRUPT",
    "SQLITE_PROTOCOL",
    "SQLITE_NOLFS",
)
_LINK = re.compile(r"\w+://\S+")
_ADDED = re.compile(r"CREATE\s+(TABLE|INDEX|TRIGGER)\s+(\w+)|ALTER\s+TABLE\s+(\w+)\s+ADD\s+COLUMN\s+(\w+)", re.IGNORECASE)


def _added_by(step: str) -> frozenset[str]:
    """The tables, fields, indexes and triggers that one step of _MIGRATIONS adds, named as _shape names them."""
    names = set()
    for kind, name, table, field in _ADDED.findall(step):
        names.add(f"{kind.lower()} {name}" if kind else f"field {table}.{field}")
    return frozenset(names)


# Read once, here: what a database of an older version must not hold yet.
_ADDED_SINCE = {version: _added_by(step) for version, step in _MIGRATIONS.items()}


@dataclass(frozen=True)
class Health:
    """What examine() found in a database file. The file was only read.

    version: the schema version the file carries, or None where it could not be read that far.
    damage: what is wrong with the file as a database, one text per finding. No text holds a stored value.
    unsupported: why this code cannot use the file although it can be read, or None.
    unfinished_write: a write to the file was cut off, and SQLite's journal of that write is still beside it.
        Such a file cannot be checked by reading alone, so nothing else is known about it.
    """

    path: Path
    version: int | None = None
    damage: tuple[str, ...] = ()
    unsupported: str | None = None
    unfinished_write: bool = False

    @property
    def sound(self) -> bool:
        return not (self.damage or self.unsupported or self.unfinished_write)


class _UnfinishedWrite(Exception):
    pass


def _plain(text: object, limit: int = 200) -> str:
    """Words of SQLite, or a name read from a file, made fit to print: one line, no link, not long."""
    line = " ".join("".join(sign if sign.isprintable() else " " for sign in str(text)).split())
    line = _LINK.sub("(link left out)", line)
    return line if len(line) <= limit else line[:limit] + "..."


def _read(conn: sqlite3.Connection, sql: str, damage: list[str], values: tuple = ()) -> list:
    """The rows of a query. Where SQLite cannot read the file to the end, what stopped it is added to `damage`,
    and the rows it gave until then are kept: an integrity check that breaks off has already said something.
    """
    rows = []
    try:
        for row in conn.execute(sql, values):
            rows.append(row)
    except sqlite3.Error as failure:
        name = getattr(failure, "sqlite_errorname", None) or ""
        if name == "SQLITE_READONLY_ROLLBACK":
            raise _UnfinishedWrite from None
        if not name or name.startswith(_NO_VERDICT):
            raise
        finding = f"SQLite cannot read it: {_plain(failure)}"
        if finding not in damage:
            damage.append(finding)
    return rows


def _shape(conn: sqlite3.Connection, damage: list[str]) -> frozenset[str] | None:
    """The name of every table, field, index and trigger in a database, or None where they cannot be read."""
    readable = len(damage)
    found = set()
    for kind, name in _read(conn, "SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite~_%' ESCAPE '~'", damage):
        found.add(f"{kind} {name}")
        if kind == "table":
            fields = _read(conn, "SELECT name FROM pragma_table_info(?)", damage, (name,))
            found.update(f"field {name}.{field}" for (field,) in fields)
    return frozenset(found) if len(damage) == readable else None


@cache
def _current_shape() -> frozenset[str]:
    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript(SCHEMA)
        return _shape(conn, [])
    finally:
        conn.close()


def _expected_shape(version: int) -> frozenset[str]:
    """What a database of this schema version holds: the current tables and rules without what later steps add."""
    later = set()
    for step in range(version, SCHEMA_VERSION):
        later |= _ADDED_SINCE[step]
    tables = tuple(name.replace("table ", "field ", 1) + "." for name in later if name.startswith("table "))
    return frozenset(name for name in _current_shape() if name not in later and not name.startswith(tables))


def _unsupported(conn: sqlite3.Connection, version: int, damage: list[str]) -> str | None:
    """Why this code cannot use a database that carries this schema version, or None."""
    if not 0 <= version <= SCHEMA_VERSION:
        return (
            f"it has schema version {version}, and this code knows versions 1 to {SCHEMA_VERSION}: "
            "a newer version of this code made it, or another program"
        )
    found = None if damage else _shape(conn, damage)
    if found is None:
        return None
    if version == 0:
        tables = sum(name.startswith("table ") for name in found)
        holds = f"holds {tables} table(s) of its own" if tables else "holds no tables"
        return f"it carries no schema version and {holds}: it is not a database that this code made"
    expected = _expected_shape(version)
    differences = [f"no {name}" for name in sorted(expected - found)]
    differences += [f"a {name} that this code does not make" for name in sorted(found - expected)]
    if not differences:
        return None
    more = f" (and {len(differences) - 3} more difference(s))" if len(differences) > 3 else ""
    return (
        f"it has schema version {version}, and its tables and rules are not the ones this code makes "
        f"for that version: {_plain('; '.join(differences[:3]), 400)}{more}"
    )


def examine(path: str | os.PathLike | None = None, timeout: float = 5.0, immutable: bool = False) -> Health:
    """Say whether a database file is sound, by reading it only. Without a path it is the database of the project.

    The file is opened read-only. It is never created, written, repaired or brought up to date here, and
    SQLite is kept from writing anything beside it, and from removing anything there. A file with the name
    of a write-ahead log beside the database is such a case: SQLite would take it for a part of the database,
    write a second file beside it, and delete it once the database is opened for writing. This code never
    makes one, so a database with one beside it is not opened at all. (An empty file of that name is no
    such case: SQLite takes it for no file.)

    immutable: for a file that no program writes to and that has no working files of its own, such as a copy
    this program has just written. SQLite then reads the file and nothing else: it takes no lock, and does
    not look for a journal or a write-ahead log beside it, whoever put one there. Never for a database in
    use: a write that was cut off would not be seen.

    Looked at: SQLite's own integrity check (the structure
    of the file, every index against its table, NOT NULL and field types), every link between records
    (foreign keys), the schema version, and whether the tables, fields, indexes and triggers are the ones
    this code makes for that version.

    Raises FileNotFoundError where there is no file, UnsafeDatabase where the file is not this user's alone,
    and passes on SQLite's own error where the file is in use or cannot be reached: none of these says
    anything about damage.
    """
    path = default_path() if path is None else Path(path)
    if not os.path.lexists(path):
        raise FileNotFoundError(f"{path} does not exist")
    _refuse_shared(path)
    with open(path, "rb") as file:
        start = file.read(_HEADER)
    if not start:
        empty = (
            "it is an empty file where a database is expected; whether it ever held records cannot be told from it "
            "(a first start that was cut off leaves such a file too)"
        )
        return Health(path, damage=(empty,))
    if len(start) < _HEADER or not start.startswith(_MAGIC):
        return Health(path, damage=("it does not begin the way an SQLite database does",))
    if 2 in start[18:20]:
        # A reader of such a file makes two files beside it, so it is not opened at all.
        return Health(
            path,
            unsupported="it is in SQLite's write-ahead-log mode, which this code never sets, "
            "and it cannot be read in that mode without writing beside it",
        )
    log = path.with_name(path.name + "-wal")
    try:
        # SQLite itself takes an empty file of that name for no file, and leaves it alone.
        logged = os.stat(log).st_size > 0
    except OSError:
        logged = False
    if logged and not immutable:
        return Health(
            path,
            unsupported=f"{log.name} is beside it, which has the name of a write-ahead log; this code never makes "
            "one, and SQLite would take it for a part of the database, write beside it and in the end delete it",
        )

    damage: list[str] = []
    version = unsupported = None
    address = f"{path.absolute().as_uri()}?mode=ro" + ("&immutable=1" if immutable else "")
    conn = sqlite3.connect(address, uri=True, timeout=timeout)
    try:
        rows = _read(conn, "PRAGMA user_version", damage)
        version = rows[0][0] if rows else None
        for (text,) in _read(conn, f"PRAGMA integrity_check({_FINDINGS})", damage):
            for line in str(text).splitlines():
                line = _plain(line)
                if line and line != "ok" and not line.startswith("***") and line not in damage:
                    damage.append(line)
        broken = Counter((row[0], row[2]) for row in _read(conn, "PRAGMA foreign_key_check", damage))
        for (table, parent), count in sorted(broken.items()):
            # Counted, never quoted: a record can hold bait.
            damage.append(f"{count} record(s) of {_plain(table, 60)} point to a record of {_plain(parent, 60)} that does not exist")
        if version is not None:
            unsupported = _unsupported(conn, version, damage)
    except _UnfinishedWrite:
        return Health(path, unfinished_write=True)
    finally:
        conn.close()
    return Health(path, version, tuple(damage), unsupported)


def _journal(path: Path) -> Path:
    return path.with_name(path.name + "-journal")


def _refusal(health: Health) -> DatabaseRefused | None:
    """The error for a database that was looked at and is damaged or not one of this code, or None."""
    path = health.path
    if health.damage:
        more = f" (and {len(health.damage) - 1} more finding(s))" if len(health.damage) > 1 else ""
        return DamagedDatabase(
            f"{path} is damaged, so it is not used: {health.damage[0]}{more}; it was only read and is as it was "
            "found: nothing was repaired, replaced or removed, and no new database was made in its place; "
            f"to see every finding: uv run python -m canarychat.db --check {path}"
        )
    if health.unsupported:
        return UnsupportedDatabase(f"{path} is not used: {health.unsupported}; it was only read and is as it was found")
    return None


def _refuse_unusable(path: Path) -> None:
    """Raise DamagedDatabase or UnsupportedDatabase unless the file that is there is a sound database of this code."""
    health = examine(path)
    if health.unfinished_write:
        # Until SQLite has undone the write that was cut off, the file cannot be read at all, by this code or
        # any other. SQLite undoes it from its own journal when the file is opened for writing: the file then
        # holds what it held before that write. This is how SQLite keeps a write whole. It is not a repair.
        conn = sqlite3.connect(path)
        try:
            conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        except sqlite3.Error:
            pass  # the look below says how the file is now
        finally:
            conn.close()
        health = examine(path)
        if health.unfinished_write:
            raise DamagedDatabase(
                f"{path} was left in the middle of a write that was cut off, and SQLite could not undo that write "
                f"here, so it is not used; it and {_journal(path)} are as they were found"
            )
        print(
            f"Note: the last write to {path} was cut off before it was complete. SQLite has undone it from its "
            "journal, so the database holds what it held before that write.",
            file=sys.stderr,
        )
    refusal = _refusal(health)
    if refusal is not None:
        raise refusal


def connect(path: str | os.PathLike | None = None) -> sqlite3.Connection:
    """Open the database, creating the file and its tables on first use.

    Without a path it is the database of the project (default_path), the same file from whatever folder
    the program is started in.

    A file that already exists is used only if it is this user's alone: UnsafeDatabase is raised, and nothing
    is opened or changed, when other users can read or write it. A new file is made readable by its owner only.

    A file that already exists is also looked at first, read-only (examine). DamagedDatabase is raised when it
    is damaged, UnsupportedDatabase when it has a schema version this code does not know or is not a database
    of this code. Such a file is left exactly as it was found: it is not repaired, written over, removed or
    replaced. A database is made only in a file that this call created itself, so nothing that is already there,
    not even an empty file, becomes a new database, and none is made where the file is gone and what SQLite
    keeps beside it is still there. All three errors are a DatabaseRefused.

    A database made by an older version of this code is brought up to date first. Each step only adds
    tables, fields and rules, and happens completely or not at all. If a step fails, the file is left
    as it was and is not kept open.
    """
    path = default_path() if path is None else Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not os.path.lexists(path):
        for ending in _BESIDE[1:]:
            beside = path.with_name(path.name + ending)
            if os.path.lexists(beside):
                raise DamagedDatabase(
                    f"{path} is missing, and {beside} is there, which SQLite keeps beside a database only while it "
                    "works on it: the database was moved or removed; no new database is made in its place, "
                    "and nothing was changed"
                )
    try:
        # The file holds bait, so a new one is readable by its owner only.
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600))
        new = True
    except FileExistsError:
        new = False
    _refuse_shared(path)
    if not new:
        _refuse_unusable(path)

    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    try:
        if new and version == 0:
            conn.executescript(f"BEGIN;\n{SCHEMA}\nPRAGMA user_version = {SCHEMA_VERSION};\nCOMMIT;")
            version = SCHEMA_VERSION
        while version in _MIGRATIONS:
            conn.executescript(f"BEGIN;\n{_MIGRATIONS[version]}\nPRAGMA user_version = {version + 1};\nCOMMIT;")
            version += 1
    except sqlite3.Error as failure:
        # A step that stops half way leaves its transaction open. Without this the file would stay locked.
        conn.rollback()
        conn.close()
        if version == 0:
            raise
        raise RuntimeError(
            f"{path} could not be brought from schema version {version} to {version + 1}; nothing was changed"
        ) from failure
    if version != SCHEMA_VERSION:
        conn.close()
        raise UnsupportedDatabase(f"{path} has schema version {version}; this code needs version {SCHEMA_VERSION}")
    try:
        # Checked again on the way out: no step above, and nothing done to the file meanwhile, may have opened it up.
        _refuse_shared(path)
    except UnsafeDatabase:
        conn.close()
        raise
    return conn


class BackupRefused(RuntimeError):
    """No backup was made. The database was only read, and no file was written over or left behind."""


class BackupIncomplete(BackupRefused):
    """A backup was begun and not accepted. What was written of it was taken away again; no file carries its name."""


BACKUP_FOLDER = "backups"
# The name a backup has until it is accepted. A file of this name is never a backup.
PARTIAL = ".partial"
# The folder a backup keeps beside its unfinished copy while SQLite writes it: the name of the copy with this
# added. It is private and closed to new files, holds a second name of the copy and nothing else, and is gone
# before the copy is checked.
WORKING = PARTIAL + ".work"
# The second name of the copy, in that folder. SQLite opens the copy under this name only.
_SECOND_NAME = "copy"
# How many pages SQLite copies in one step. Between two steps a Ctrl-C is heard.
_BACKUP_STEP = 256


@dataclass(frozen=True)
class Backup:
    """A backup that was accepted: complete, checked, and readable by its owner only.

    taken_at: the moment whose records it holds. sha256: of the backup file, to tell later whether it changed.
    """

    path: Path
    source: Path
    version: int
    records: int
    taken_at: str
    size: int
    sha256: str


def backup_dir() -> Path:
    """Where a backup goes that is given no name. Private, like everything in the data folder."""
    return data_dir() / BACKUP_FOLDER


def _what_is_there(path: Path) -> str | None:
    """What is under a name, or None if nothing is. One look: what is found is what is told."""
    try:
        mode = os.lstat(path).st_mode
    except (OSError, ValueError):
        return None
    return "a link" if stat.S_ISLNK(mode) else "a folder" if stat.S_ISDIR(mode) else "a file"


def _backup_place(target: Path, source: Path) -> Path:
    """The full path a backup may be written to. Raises BackupRefused for a place that is not safe or not free."""
    name = target.name
    if name in ("", "..") or name.endswith(_BESIDE[1:] + (PARTIAL, WORKING)):
        raise BackupRefused(f"{target} is not a name for a backup: SQLite and this code use such names for working files")
    try:
        folder = target.parent.resolve(strict=True)
        status = folder.stat()
    except OSError:
        raise BackupRefused(
            f"the folder {target.parent} is not there or cannot be reached; no folder is made for a backup that is given a name"
        ) from None
    if not stat.S_ISDIR(status.st_mode):
        raise BackupRefused(f"{folder} is not a folder")
    if status.st_uid != os.geteuid():
        raise BackupRefused(f"the folder {folder} belongs to another user of this computer, and the backup holds the bait")
    if stat.S_IMODE(status.st_mode) & 0o022:
        raise BackupRefused(
            f"other users of this computer can write to the folder {folder} "
            f"(its permissions are {stat.S_IMODE(status.st_mode):03o}), so they could put another file in the place of the backup"
        )
    place = folder / name
    original = source.resolve()
    if place == original:
        raise BackupRefused(f"{place} is the database itself")
    if place in [original.with_name(original.name + ending) for ending in _BESIDE[1:]]:
        raise BackupRefused(f"{place} is the name of a working file that SQLite keeps beside the database")
    try:
        project = project_dir()
    except ProjectNotFound:
        project = None
    private = () if project is None else (project / DATA_FOLDER, (project / DATA_FOLDER).resolve())
    if project is not None and place.is_relative_to(project) and not any(place.is_relative_to(folder) for folder in private):
        # Only the data folder is kept out of the repository for certain, whatever the file is called.
        raise BackupRefused(
            f"{place} is in the project folder and outside its {DATA_FOLDER} folder, where a file can end up in the "
            f"repository; inside the project a backup goes under {project / DATA_FOLDER}"
        )
    there = _what_is_there(place)
    if there is not None:
        raise BackupRefused(f"{place} is already there ({there}), and nothing is written over")
    partial = place.with_name(name + PARTIAL)
    if os.path.lexists(partial):
        raise _unfinished_in_the_way(partial, place)
    if os.path.lexists(_working_folder(place)):
        raise _folder_in_the_way(place)
    for file in _beside_a_backup(place):
        if os.path.lexists(file):
            raise BackupRefused(
                f"{file} is in the way of a backup to {place}: it is a working file of SQLite; it was not touched"
            )
    return place


def _unfinished_in_the_way(partial: Path, place: Path) -> BackupRefused:
    return BackupRefused(
        f"{partial} is in the way of a backup to {place}: it belongs to a backup that is being written at this "
        "moment or was cut off, and is not a backup; it was not touched"
    )


def _working_folder(place: Path) -> Path:
    return place.with_name(place.name + WORKING)


def _folder_in_the_way(place: Path) -> BackupRefused:
    return BackupRefused(
        f"{_working_folder(place)} is in the way of a backup to {place}: it has the name of the working folder of a "
        "backup that is being written at this moment or was cut off; it was not touched"
    )


def _beside_a_backup(place: Path) -> list[Path]:
    """The names that SQLite would take for working files of a backup, or of the copy it is until it is accepted."""
    partial = place.with_name(place.name + PARTIAL)
    return [base.with_name(base.name + ending) for base in (place, partial) for ending in _BESIDE[1:]]


def _refuse_what_appeared(place: Path) -> None:
    """Raise BackupRefused if another program has put a file where the backup, or a working file of it, would be.

    This code makes no such file, and SQLite is given the copy under another name in a folder of its own, so
    whatever is there is somebody else's. It is left alone, and so that SQLite never takes it for a working
    file of the backup, no backup is made.
    """
    for file in (place, *_beside_a_backup(place)):
        if os.path.lexists(file):
            left = "nothing is written over" if file == place else "it was not touched, and no backup is made beside it"
            raise BackupRefused(f"{file} appeared while the backup was written, and {left}")


def _contents(conn: sqlite3.Connection) -> tuple[str, int]:
    """A hash over the schema version, every table, index and trigger and every record, and the number of records."""
    digest = hashlib.sha256()
    records = 0
    things = conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name").fetchall()
    digest.update(repr((conn.execute("PRAGMA user_version").fetchone()[0], [tuple(thing) for thing in things])).encode())
    for kind, name, _, _ in things:
        if kind != "table":
            continue
        quoted = name.replace('"', '""')
        digest.update(repr(name).encode())
        for row in conn.execute(f'SELECT * FROM "{quoted}" ORDER BY rowid'):
            digest.update(repr(tuple(row)).encode())
            records += 1
    return digest.hexdigest(), records


def _copy_pages(source: sqlite3.Connection, copy: sqlite3.Connection, progress) -> None:
    """SQLite's own backup: every page of one database into another, a few at a time."""
    source.backup(copy, pages=_BACKUP_STEP, progress=progress)


def _copy(source: Path, second: Path, progress, timeout: float) -> tuple[str, int, tuple[str, int], int]:
    """Copy the database, from one moment of it, into the file under its second name.

    Gives that moment, the schema version, the contents, and the size in bytes that the copy must have.

    SQLite writes the pages into the file as it reads them, a few at a time, so no more of the database is
    held in memory than the page caches of the two connections. It keeps no journal for the copy: one would
    only be of use for going back to the empty file, and an unfinished copy is thrown away whole.
    """
    taken = sqlite3.connect(f"{source.absolute().as_uri()}?mode=ro", uri=True, timeout=timeout)
    try:
        # From the first read to the end, no other program can change the database: the copy and the hash of
        # the records it is compared with are of the same moment.
        taken.execute("BEGIN")
        version = taken.execute("PRAGMA user_version").fetchone()[0]
        taken.execute("SELECT count(*) FROM sqlite_master").fetchone()
        taken_at = utc_now()
        size = taken.execute("PRAGMA page_count").fetchone()[0] * taken.execute("PRAGMA page_size").fetchone()[0]
        # mode=rw: SQLite opens the file that is there and makes none.
        copy = sqlite3.connect(f"{second.as_uri()}?mode=rw", uri=True, timeout=timeout)
        try:
            if copy.execute("PRAGMA journal_mode=OFF").fetchone()[0] != "off":
                raise BackupIncomplete("SQLite would keep a journal for the copy, and no working file is kept for a backup")
            _copy_pages(taken, copy, progress)
        finally:
            copy.close()
        return taken_at, version, _contents(taken), size
    finally:
        taken.rollback()
        taken.close()


def _flush(handle: int) -> None:
    """Have the disk hold what was written, as far as the system can promise that."""
    if hasattr(fcntl, "F_FULLFSYNC"):
        with suppress(OSError):
            fcntl.fcntl(handle, fcntl.F_FULLFSYNC)
            return
    os.fsync(handle)


def _is_the_file(path: Path, made: os.stat_result) -> bool:
    """Whether the file under this name is the one this call made. The name alone does not say so."""
    try:
        status = os.lstat(path)
    except OSError:
        return False
    return (status.st_dev, status.st_ino) == (made.st_dev, made.st_ino)


def _set_the_folder(folder: Path, made_folder: os.stat_result, mode: int) -> list[str] | None:
    """Give the folder this call made these permissions and say what is in it. None if that could not be done.

    The folder is told by what it is: it is opened without following a link, and nothing is changed unless
    what was opened is the folder that was made.
    """
    try:
        handle = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        status = os.fstat(handle)
        if (status.st_dev, status.st_ino) != (made_folder.st_dev, made_folder.st_ino):
            return None
        os.fchmod(handle, mode)
        if stat.S_IMODE(os.fstat(handle).st_mode) != mode:
            return None
        return sorted(os.listdir(handle))
    except OSError:
        return None
    finally:
        os.close(handle)


def _second_name(place: Path, made: os.stat_result) -> tuple[Path, os.stat_result, int]:
    """Make the private folder beside the copy and give the copy a second name in it.

    Gives that name, the folder, and an open handle on the folder, which the caller closes once the folder
    has been left. The folder is told by its number on the disk, and a number is only its own while it is
    held open: Linux file systems such as ext4 give the number of a folder that was removed to the next one
    that is made. Without the handle, a folder that another program made in the place of this one, after
    removing it, would be taken for it.

    SQLite takes the names of its working files from the name it opens a database under: that name with
    "-journal", "-wal" or "-shm" added. Whatever lies under such a name it reads, plays into the database
    and deletes. Under its second name those names are in a folder that this call makes, which only this
    user can enter. Once the second name is in it, the folder is closed: no file can be made in it any more,
    by SQLite or by anybody else, and only then is it looked into. So SQLite finds the copy there and
    nothing else. The names beside the copy and beside the backup are not SQLite's to touch: what another
    program puts there stays.
    """
    partial = place.with_name(place.name + PARTIAL)
    folder = _working_folder(place)
    try:
        os.mkdir(folder, 0o700)
    except FileExistsError:
        raise _folder_in_the_way(place) from None
    except OSError as failure:
        raise BackupRefused(f"no folder can be made in {place.parent} ({type(failure).__name__})") from None
    try:
        held = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        # Under the name is no folder that can be opened any more, so nothing there is this backup's to remove.
        raise BackupIncomplete(f"{folder} is not as this backup made it; what is there was not touched") from None
    made_folder = os.fstat(held)
    try:
        if not stat.S_ISDIR(made_folder.st_mode) or made_folder.st_uid != os.geteuid() or stat.S_IMODE(made_folder.st_mode) & 0o077:
            raise BackupRefused(f"a folder made in {place.parent} is not this user's alone: that place does not keep permissions")
        second = folder / _SECOND_NAME
        if not _is_the_file(partial, made):
            raise BackupIncomplete(f"{partial} is not the file this backup made any more; what is there now was not touched")
        try:
            os.link(partial, second)
        except OSError as failure:
            raise BackupRefused(
                f"the copy could not be given a second name in {folder} ({type(failure).__name__}): a place for a "
                "backup must be able to give a file a second name"
            ) from None
        # SQLite is given the second name only if it leads to the copy and nothing else is in the folder.
        if _set_the_folder(folder, made_folder, 0o500) != [_SECOND_NAME] or not _is_the_file(second, made):
            raise BackupIncomplete(f"{folder} is not as this backup made it; what is there was not touched")
    except BaseException:
        _leave_the_folder(folder, made_folder, made)
        os.close(held)
        raise
    return second, made_folder, held


def _leave_the_folder(folder: Path, made_folder: os.stat_result, made: os.stat_result) -> bool:
    """Take the second name off the copy and take away the folder made for it, and nothing else. True if it is gone.

    Both are told by what they are, not by their names. The folder goes only if it is empty then: what another
    program put into it stays, and the folder with it. To be called while the handle on the folder that
    _second_name gave is still open.
    """
    with suppress(OSError):
        if _set_the_folder(folder, made_folder, 0o700) is not None:
            if _is_the_file(folder / _SECOND_NAME, made):
                os.unlink(folder / _SECOND_NAME)
            os.rmdir(folder)
    return not os.path.lexists(folder)


def _discard(partial: Path, made: os.stat_result) -> None:
    """Take the working name off the file that this call made, and remove nothing else.

    The file is told by what it is, not by its name: if another file is under the name by now, it stays.
    Nothing beside it is removed either. This code keeps no working file beside the copy and SQLite knows
    the copy under another name, so a journal or any other file next to it was made by somebody else. To be
    called while the file is still open here: until then nothing else can take its place in the eyes of this check.
    """
    with suppress(OSError):
        if _is_the_file(partial, made):
            os.unlink(partial)


def _in_use(failure: BaseException) -> bool:
    return (getattr(failure, "sqlite_errorname", None) or "").startswith(("SQLITE_BUSY", "SQLITE_LOCKED"))


def backup(
    target: str | os.PathLike | None = None,
    source: str | os.PathLike | None = None,
    progress=None,
    timeout: float = 5.0,
) -> Backup:
    """Write a backup of the database to a new file, and accept it only once it is complete and checked.

    Without a source it is the database of the project; without a target the backup goes to the private
    folder data/backups, under a name with the time in it. progress(status, remaining, total) is called
    after every step of the copy, as sqlite3.Connection.backup calls it.

    The database is only read: it is opened read-only and never written, repaired, brought up to date,
    moved or removed, and its permissions stay as they are. It is looked at first (examine), and only a
    sound database of this code is backed up; DamagedDatabase, UnsupportedDatabase and UnsafeDatabase are
    raised for the others, FileNotFoundError where there is none, and BackupRefused for one that was left in
    the middle of a write, because reading alone cannot undo that write.

    The copy is made by SQLite's backup API, from one moment of the database, into a file that this code
    creates itself under the name of the backup with ".partial" added, readable by its owner only. SQLite
    writes the pages into it as it reads them, so a large database is never held in memory. For that it is
    given the file under a second name, in a private folder made beside it (the same name with ".partial.work"
    added), and it keeps no journal: its working files would be in that folder, never beside the copy, and
    while SQLite has the copy open no file can be made in that folder (permissions 500). The folder is taken
    away again before the copy is checked. The copy gets
    the name of the backup only when all of this holds: SQLite's integrity check and the check of every link between
    records pass on the copy, it has the tables and rules of its schema version, and a hash over every record
    in it is the same as over the records of the database at that moment. An accepted backup can only be read
    (permissions 400). Until then no file carries the name of the backup, so a backup that was interrupted,
    or that failed its check, is never taken for one. What was written of it is taken away again, unless
    the program was killed outright: then the ".partial" file and its folder stay, and they are in the way
    of the same name. The folder is still closed then: it takes "chmod u+w" before it can be removed.

    All this call ever removes is the ".partial" file it created itself, the folder it made for it and the
    second name of the file in that folder, and it tells each by what it is, not by its name. It holds the
    file and the folder open for as long as it tells them so: what they are is a number on the disk, and on
    Linux the number of a file or folder that is gone is given to the next one made. A file that
    another program puts under one of those names, into that folder, under the name of the backup or under
    the name of a working file of the copy or the backup, at any moment, is not written to, not played into
    the copy and not removed: the backup is refused, or given up, and that file stays as it is.

    BackupRefused is raised, and nothing is written, for a target that is already there (a file, a folder
    or a link: nothing is ever written over), for the database itself or a working file of it, for a folder
    that is not there, that belongs to another user or that others can write to, and for a place in the
    project folder outside its data folder. BackupIncomplete is raised for a backup that was begun and not
    accepted.

    Not to be called while this program has the same database open itself: on macOS and Linux, a second
    look at a file takes away the locks of the first when it ends.
    """
    source = default_path() if source is None else Path(source)
    try:
        health = examine(source, timeout)
    except sqlite3.Error as failure:
        if _in_use(failure):
            raise BackupRefused(f"{source} is in use by another program at this moment; try again when it is done") from None
        raise
    if health.unfinished_write:
        raise BackupRefused(
            f"{source} was left in the middle of a write that was cut off; it cannot be read, and so cannot be backed "
            f"up, before SQLite has undone that write, which the next command that uses the database lets it do; "
            f"it and {_journal(source)} are as they were found"
        )
    refusal = _refusal(health)
    if refusal is not None:
        raise refusal
    if target is None:
        for folder in (data_dir(), backup_dir()):
            folder.mkdir(mode=0o700, exist_ok=True)
        target = backup_dir() / f"{PROJECT_NAME}-{re.sub('[-:]', '', utc_now())}.sqlite"
    place = _backup_place(Path(target), source)
    partial = place.with_name(place.name + PARTIAL)
    try:
        handle = os.open(partial, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        # Another backup to the same name took the working name since the place was found free.
        raise _unfinished_in_the_way(partial, place) from None
    except OSError as failure:
        raise BackupRefused(f"no file can be made in {place.parent} ({type(failure).__name__})") from None
    held = None
    try:
        made = os.fstat(handle)
        made_folder = None
        try:
            if made.st_uid != os.geteuid() or stat.S_IMODE(made.st_mode) & 0o077:
                raise BackupRefused(f"a file made in {place.parent} is not this user's alone: that place does not keep permissions")
            second, made_folder, held = _second_name(place, made)
            taken_at, version, contents, size = _copy(source, second, progress, timeout)
            if not _leave_the_folder(second.parent, made_folder, made):
                raise BackupIncomplete(
                    f"{second.parent} could not be taken away again: it is not as this backup made it; "
                    "what is there was not touched"
                )
            made_folder = None
            _flush(handle)
            # From here on the copy is read by its name, so the name must still lead to the file that was written.
            # And nothing may lie where a working file of the backup would be: whoever opens the backup later
            # has SQLite take such a file for a part of it.
            _refuse_what_appeared(place)
            if os.fstat(handle).st_size != size:
                raise BackupIncomplete(f"the copy for {place} was not written to its end")
            if not _is_the_file(partial, made):
                raise BackupIncomplete(f"{partial} is not the file this backup wrote any more; what is there now was not touched")
            if os.fstat(handle).st_nlink != 1:
                raise BackupIncomplete(
                    f"the copy for {place} has a second name that this backup did not give it, so it is not kept as a "
                    "backup; the file under that name was not touched"
                )
            # Read as a file that stands alone: SQLite looks at nothing beside the copy, so a journal or a log
            # that another program puts there in this moment is not played into it, added to or removed.
            copied = examine(partial, immutable=True)
            if not copied.sound or copied.version != version:
                finding = (*copied.damage, copied.unsupported, "its schema version is not that of the database")[0]
                raise BackupIncomplete(f"the copy for {place} did not pass its check ({finding}), so it is not kept as a backup")
            check = sqlite3.connect(f"{partial.as_uri()}?mode=ro&immutable=1", uri=True)
            try:
                same = _contents(check) == contents
            finally:
                check.close()
            if not same:
                raise BackupIncomplete(f"the copy for {place} does not hold the records of the database, so it is not kept as a backup")
            _refuse_what_appeared(place)
            os.fchmod(handle, 0o400)
            if not _is_the_file(partial, made):
                raise BackupIncomplete(f"{partial} is not the file this backup wrote any more; what is there now was not touched")
            try:
                # Gives the copy its name only if nothing has that name: a file that appeared meanwhile is not written over.
                os.link(partial, place)
            except FileExistsError:
                raise BackupRefused(f"{place} appeared while the backup was written, and nothing is written over") from None
            except OSError as failure:
                raise BackupIncomplete(
                    f"the finished copy could not be given the name {place} ({type(failure).__name__}): a place for a "
                    "backup must be able to give a file a second name, which is how nothing is written over"
                ) from None
            if not _is_the_file(place, made):
                raise BackupIncomplete(f"{place} is not the copy this backup wrote; what is there was not touched")
        except BaseException as failure:
            if made_folder is not None:
                _leave_the_folder(_working_folder(place), made_folder, made)
            _discard(partial, made)
            if isinstance(failure, (sqlite3.Error, OSError)):
                if _in_use(failure):
                    raise BackupRefused(f"{source} is in use by another program at this moment; try again when it is done") from None
                words = _plain(failure) if isinstance(failure, sqlite3.Error) else type(failure).__name__
                raise BackupIncomplete(f"the backup to {place} could not be written to its end ({words})") from failure
            raise
        # The backup has its name. Its working name goes, if it is still the name of this file.
        _discard(partial, made)
    finally:
        if held is not None:
            os.close(held)
        os.close(handle)
    with suppress(OSError):
        folder = os.open(place.parent, os.O_RDONLY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)
    kept = hashlib.sha256()
    with open(place, "rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            kept.update(block)
    return Backup(place, source, version, contents[1], taken_at, place.stat().st_size, kept.hexdigest())


@contextmanager
def _signals_stop_like_ctrl_c():
    """While a backup is written, kill and a closed terminal stop it the way Ctrl-C does, so nothing of it is left."""

    def stop(number, frame):
        raise KeyboardInterrupt

    before = {}
    for name in ("SIGTERM", "SIGHUP"):
        # ValueError: this is not the main thread, where signals cannot be set and do not arrive either.
        with suppress(ValueError, OSError, AttributeError):
            number = getattr(signal, name)
            if signal.getsignal(number) is not signal.SIG_IGN:
                before[number] = signal.signal(number, stop)
    try:
        yield
    finally:
        for number, handler in before.items():
            with suppress(ValueError, OSError):
                signal.signal(number, signal.SIG_DFL if handler is None else handler)


def _backup_command(target: Path | None) -> int:
    """Write a backup of the database of the project and say what was made. Gives 0 only for an accepted backup."""
    try:
        with _signals_stop_like_ctrl_c():
            made = backup(target)
    except FileNotFoundError:
        print(f"There is no database at {default_path()}, so there is nothing to back up. Nothing was made.")
        return 1
    except KeyboardInterrupt:
        print("Stopped by hand. No backup was made: what was written of it was taken away again, and the database was only read.")
        return 130
    print(f"Backup written: {made.path}")
    print(
        f"It holds the {made.records} record(s) of {made.source} (schema version {made.version}) as they were at "
        f"{made.taken_at}. It was accepted after SQLite's integrity check, the check of every link between records "
        "and a comparison of every record with the database. It is readable by you only and cannot be written to."
    )
    print(f"SHA-256 of the backup file: {made.sha256}")
    print("The database itself was only read.")
    for left in sorted(made.path.parent.glob(f"*{PARTIAL}")):
        print(f"Note: {left} is left from a backup that was cut off. It is not a backup, and it can hold bait.")
    for left in sorted(made.path.parent.glob(f"*{WORKING}")):
        print(
            f"Note: the folder {left} is left from a backup that was cut off. It holds a second name of an unfinished "
            "copy, which can hold bait. It is closed to changes: chmod u+w it before removing it."
        )
    return 0


def _check_command(path: Path) -> int:
    """Print what examine() finds. Gives 0 for a sound database and 1 for anything else. Only reads."""
    try:
        health = examine(path)
    except FileNotFoundError:
        print(f"There is no database at {path}. None was made.")
        return 1
    if path.name.endswith(PARTIAL) and not (health.damage or health.unsupported or health.unfinished_write):
        print(
            f"NOT A BACKUP: {path} is what a backup that was cut off left behind. It was never checked against "
            "the database it was copied from, so it may lack records, whatever a look at it alone finds."
        )
        print("The file was only read and is as it was found.")
        return 1
    if health.sound:
        update = ""
        if health.version != SCHEMA_VERSION:
            update = f" The first command that uses it brings it to version {SCHEMA_VERSION}."
        print(
            f"Sound: {path} (schema version {health.version}). SQLite's integrity check found no damage, every "
            f"link between records leads to a record, and the tables and rules are the ones of this code.{update}"
        )
        print("The file was only read.")
        return 0
    if health.unfinished_write:
        print(f"UNFINISHED WRITE: {path}")
        print(
            "The last write to it was cut off before it was complete, so it cannot be checked by reading alone. "
            f"{_journal(path)} holds what SQLite needs to undo that write. SQLite undoes it the next time a "
            "command opens the database, and the database is checked then."
        )
    if health.damage:
        print(f"DAMAGED: {path}" + (f" (schema version {health.version})" if health.version is not None else ""))
        for finding in health.damage:
            print(f"- {finding}")
        if len(health.damage) >= _FINDINGS:
            print("- there may be more: the check stops after this many findings")
    if health.unsupported:
        print(f"NOT A DATABASE THIS CODE CAN USE: {path}")
        print(f"- {health.unsupported}")
    print(
        "The file was only read and is as it was found: nothing was repaired, replaced or removed, and no new "
        "database was made. No command uses it as it is. Keep it, and try nothing on it except on a copy."
    )
    return 1


_NOT_DONE = {None: "Not opened", "--check": "Not checked", "--backup": "No backup was made"}


def main(arguments: list[str]) -> int:
    mode = arguments[0] if arguments[:1] in (["--check"], ["--backup"]) else None
    names = arguments[1:] if mode else arguments
    if len(names) > 1 or any(name.startswith("--") for name in names):
        print(
            "Usage: python -m canarychat.db [FILE]           (make the database, or bring an older one up to date)\n"
            "       python -m canarychat.db --check [FILE]   (say whether it is sound; reads only, makes nothing)\n"
            "       python -m canarychat.db --backup [FILE]  (write a checked backup of the database to a new file)"
        )
        return 2
    try:
        if mode == "--backup":
            return _backup_command(Path(names[0]) if names else None)
        target = Path(names[0]) if names else default_path()
        if mode == "--check":
            return _check_command(target)
        connect(target).close()
    except (DatabaseRefused, BackupRefused, ProjectNotFound) as refused:
        sys.exit(f"{_NOT_DONE[mode]}: {refused}.")
    print(f"Database ready at {target} (schema version {SCHEMA_VERSION}, {len(TABLES)} tables)")
    return 0


def print_what_cannot_be_encoded() -> None:
    """Make standard output spell out what it cannot encode, as standard error always does.

    On Linux the name of a folder need not be text in any encoding, and an output set to plain ASCII cannot
    encode an accented letter. A path with such a name is then printed with the odd bytes spelled out
    (odd-\\udcff), instead of the command ending in an error where it prints the path, which can be after its
    work is done. Every command calls this first, where it is started as a program: not in main(), which is
    also called by code that has an output of its own.
    """
    with suppress(AttributeError, ValueError):
        sys.stdout.reconfigure(errors="backslashreplace")


if __name__ == "__main__":
    print_what_cannot_be_encoded()
    sys.exit(main(sys.argv[1:]))
