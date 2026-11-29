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
    added_at      TEXT NOT NULL CHECK (added_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]')
) STRICT;

CREATE TABLE run (
    id              INTEGER PRIMARY KEY,
    tool_id         INTEGER NOT NULL REFERENCES tool (id),
    started_at      TEXT NOT NULL CHECK (started_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9]Z'),
    finished_at     TEXT CHECK (finished_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9]Z'),
    adapter         TEXT NOT NULL,
    adapter_version TEXT NOT NULL,
    sender_ip       TEXT,
    result          TEXT CHECK (result IN ('sent', 'failed', 'blocked')),
    error           TEXT
) STRICT;

CREATE TABLE bait (
    id         INTEGER PRIMARY KEY,
    purpose    TEXT NOT NULL CHECK (purpose IN ('tool', 'control', 'self_test')),
    created_at TEXT NOT NULL CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9]Z'),
    retired_at TEXT CHECK (retired_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9]Z')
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
    sent_at   TEXT NOT NULL CHECK (sent_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9]Z')
) STRICT;

CREATE TABLE capture_flow (
    id            INTEGER PRIMARY KEY,
    run_id        INTEGER NOT NULL REFERENCES run (id),
    time          TEXT NOT NULL CHECK (time GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9]Z'),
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
    occurred_at   TEXT NOT NULL CHECK (occurred_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9]Z'),
    learned_at    TEXT NOT NULL CHECK (learned_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9]Z'),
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
    level      TEXT CHECK (level IN ('leak_proven', 'prompts_retained', 'shares_prompts', 'no_alarm_so_far', 'result_pending', 'not_testable')),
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
    level       TEXT NOT NULL CHECK (level IN ('leak_proven', 'prompts_retained', 'shares_prompts', 'no_alarm_so_far', 'result_pending', 'not_testable')),
    first_seen  TEXT NOT NULL CHECK (first_seen GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    last_seen   TEXT NOT NULL CHECK (last_seen GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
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
    sent_at       TEXT NOT NULL CHECK (sent_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9]Z'),
    shared        TEXT NOT NULL,
    reply         TEXT,
    publish_after TEXT NOT NULL CHECK (publish_after GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]')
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

-- One row per check of who owns a site. An owner stored with a request always points to the check behind it.
-- A check is never edited: a person corrects one by adding a check that replaces it.
CREATE TABLE owner_check (
    id          INTEGER PRIMARY KEY,
    site        TEXT NOT NULL CHECK (trim(site) <> ''),
    owner       TEXT CHECK (trim(owner) <> ''),
    method      TEXT NOT NULL CHECK (method IN ('list', 'tool_record', 'manual')),
    source      TEXT NOT NULL CHECK (trim(source) <> ''),
    checked_at  TEXT NOT NULL CHECK (checked_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9]Z'),
    replaces_id INTEGER UNIQUE REFERENCES owner_check (id),
    -- Only a check that takes an earlier one back has no owner, and only a person takes one back.
    CHECK (owner IS NOT NULL OR replaces_id IS NOT NULL),
    CHECK (replaces_id IS NULL OR method = 'manual')
) STRICT;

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

-- One row per cause of the safety stop. While this table holds a row, no message with bait can be stored,
-- and the message is stored before it is typed, so no bait is sent. A row is never changed or deleted.
-- control_alarm: bait_id is the control bait and canary_event_id the access to it.
-- isolation_fault: run_id is the run whose traffic held bait that was not its own, bait_id that bait,
-- capture_flow_id the first request that held it and requests how many requests did.
CREATE TABLE safety_stop (
    id              INTEGER PRIMARY KEY,
    reason          TEXT NOT NULL CHECK (reason IN ('control_alarm', 'isolation_fault')),
    recorded_at     TEXT NOT NULL CHECK (recorded_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9]Z'),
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

-- Control bait is sent to nobody and self-test bait is opened by us, so neither is ever in a message.
CREATE TRIGGER message_bait_is_for_a_tool BEFORE INSERT ON message
WHEN (SELECT purpose FROM bait WHERE id = NEW.bait_id) <> 'tool'
BEGIN
    SELECT RAISE(ABORT, 'only bait with purpose tool can be sent in a message');
END;

CREATE TRIGGER tool_no_delete BEFORE DELETE ON tool
BEGIN
    SELECT RAISE(ABORT, 'records are never deleted (DATA-MODEL.md rule 1)');
END;

CREATE TRIGGER run_no_delete BEFORE DELETE ON run
BEGIN
    SELECT RAISE(ABORT, 'records are never deleted (DATA-MODEL.md rule 1)');
END;

CREATE TRIGGER bait_no_delete BEFORE DELETE ON bait
BEGIN
    SELECT RAISE(ABORT, 'records are never deleted (DATA-MODEL.md rule 1)');
END;

CREATE TRIGGER bait_value_no_delete BEFORE DELETE ON bait_value
BEGIN
    SELECT RAISE(ABORT, 'records are never deleted (DATA-MODEL.md rule 1)');
END;

CREATE TRIGGER message_no_delete BEFORE DELETE ON message
BEGIN
    SELECT RAISE(ABORT, 'records are never deleted (DATA-MODEL.md rule 1)');
END;

CREATE TRIGGER capture_flow_no_delete BEFORE DELETE ON capture_flow
BEGIN
    SELECT RAISE(ABORT, 'records are never deleted (DATA-MODEL.md rule 1)');
END;

CREATE TRIGGER canary_event_no_delete BEFORE DELETE ON canary_event
BEGIN
    SELECT RAISE(ABORT, 'records are never deleted (DATA-MODEL.md rule 1)');
END;

CREATE TRIGGER incident_no_delete BEFORE DELETE ON incident
BEGIN
    SELECT RAISE(ABORT, 'records are never deleted (DATA-MODEL.md rule 1)');
END;

CREATE TRIGGER incident_event_no_delete BEFORE DELETE ON incident_event
BEGIN
    SELECT RAISE(ABORT, 'records are never deleted (DATA-MODEL.md rule 1)');
END;

CREATE TRIGGER finding_no_delete BEFORE DELETE ON finding
BEGIN
    SELECT RAISE(ABORT, 'records are never deleted (DATA-MODEL.md rule 1)');
END;

CREATE TRIGGER finding_incident_no_delete BEFORE DELETE ON finding_incident
BEGIN
    SELECT RAISE(ABORT, 'records are never deleted (DATA-MODEL.md rule 1)');
END;

CREATE TRIGGER disclosure_no_delete BEFORE DELETE ON disclosure
BEGIN
    SELECT RAISE(ABORT, 'records are never deleted (DATA-MODEL.md rule 1)');
END;

PRAGMA user_version = 3;
