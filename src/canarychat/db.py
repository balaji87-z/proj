"""Database: one SQLite file holding the records in DATA-MODEL.md.

The file holds bait and must never leave the owner's machine.
"""

import os
import re
import sqlite3
import stat
import sys
import tomllib
from datetime import datetime, timezone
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


class UnsafeDatabase(RuntimeError):
    """A database file that already exists and is not this user's alone. It was not opened."""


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


def connect(path: str | os.PathLike | None = None) -> sqlite3.Connection:
    """Open the database, creating the file and its tables on first use.

    Without a path it is the database of the project (default_path), the same file from whatever folder
    the program is started in.

    A file that already exists is used only if it is this user's alone: UnsafeDatabase is raised, and nothing
    is opened or changed, when other users can read or write it. A new file is made readable by its owner only.

    A database made by an older version of this code is brought up to date first. Each step only adds
    tables, fields and rules, and happens completely or not at all. If a step fails, the file is left
    as it was and is not kept open.
    """
    path = default_path() if path is None else Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        # The file holds bait, so a new one is readable by its owner only.
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600))
    except FileExistsError:
        pass
    _refuse_shared(path)

    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    try:
        if version == 0:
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
        raise RuntimeError(f"{path} has schema version {version}; this code needs version {SCHEMA_VERSION}")
    try:
        # Checked again on the way out: no step above, and nothing done to the file meanwhile, may have opened it up.
        _refuse_shared(path)
    except UnsafeDatabase:
        conn.close()
        raise
    return conn


if __name__ == "__main__":
    try:
        target = Path(sys.argv[1]) if len(sys.argv) > 1 else default_path()
        connect(target).close()
    except (UnsafeDatabase, ProjectNotFound) as refused:
        sys.exit(f"Not opened: {refused}.")
    print(f"Database ready at {target} (schema version {SCHEMA_VERSION}, {len(TABLES)} tables)")
