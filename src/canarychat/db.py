"""Database: one SQLite file holding the records in DATA-MODEL.md.

The file holds bait and must never leave the owner's machine.
"""

import os
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 1
DEFAULT_PATH = Path("data") / "canarychat.sqlite"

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
    error           TEXT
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
    raw_ref       TEXT NOT NULL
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
)


def utc_text(moment: datetime) -> str:
    """The stored form of a time: UTC, milliseconds, ending in Z."""
    if moment.tzinfo is None:
        raise ValueError("a time without a time zone cannot be stored")
    return moment.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def utc_now() -> str:
    return utc_text(datetime.now(timezone.utc))


def connect(path: str | os.PathLike = DEFAULT_PATH) -> sqlite3.Connection:
    """Open the database, creating the file and its tables on first use."""
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # The file holds bait, so a new one is readable by its owner only.
    os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))

    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version == 0:
        conn.executescript(f"BEGIN;\n{SCHEMA}\nPRAGMA user_version = {SCHEMA_VERSION};\nCOMMIT;")
    elif version != SCHEMA_VERSION:
        conn.close()
        raise RuntimeError(f"{path} has schema version {version}; this code needs version {SCHEMA_VERSION}")
    return conn


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_PATH
    connect(target).close()
    print(f"Database ready at {target} (schema version {SCHEMA_VERSION}, {len(TABLES)} tables)")
