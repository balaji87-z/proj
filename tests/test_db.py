import re
import sqlite3
import stat
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from canarychat import db

DATA_MODEL = Path(__file__).parent.parent / "DATA-MODEL.md"
T = "2026-12-03T09:15:02.123Z"

# child table, child column -> parent table, as drawn in DATA-MODEL.md section 1
LINKS = {
    ("run", "tool_id"): "tool",
    ("message", "run_id"): "run",
    ("message", "bait_id"): "bait",
    ("bait_value", "bait_id"): "bait",
    ("capture_flow", "run_id"): "run",
    ("canary_event", "bait_value_id"): "bait_value",
    ("incident", "tool_id"): "tool",
    ("incident_event", "canary_event_id"): "canary_event",
    ("incident_event", "incident_id"): "incident",
    ("finding", "tool_id"): "tool",
    ("finding_incident", "incident_id"): "incident",
    ("finding_incident", "finding_id"): "finding",
    ("disclosure", "finding_id"): "finding",
    ("capture_flow", "owner_check_id"): "owner_check",
    ("owner_check", "replaces_id"): "owner_check",
    ("safety_stop", "bait_id"): "bait",
    ("safety_stop", "canary_event_id"): "canary_event",
    ("safety_stop", "run_id"): "run",
    ("safety_stop", "capture_flow_id"): "capture_flow",
}
V1_SCHEMA = Path(__file__).parent / "schema-v1.sql"
V2_SCHEMA = Path(__file__).parent / "schema-v2.sql"  # the tables as version 2 of the code made them, kept as they were
V3_SCHEMA = Path(__file__).parent / "schema-v3.sql"
ISOLATION_FAULT = "isolation: bait of another test was in the traffic"


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / "store" / "test.sqlite")
    yield connection
    connection.close()


def insert(conn, table, **fields):
    columns = ", ".join(fields)
    marks = ", ".join("?" for _ in fields)
    return conn.execute(f"INSERT INTO {table} ({columns}) VALUES ({marks})", tuple(fields.values())).lastrowid


def add_tool(conn, **fields):
    values = dict(
        name="ExampleChat", type="website", address="https://chat.example", tool_group="target",
        status="active", added_at="2026-12-01",
    )
    return insert(conn, "tool", **(values | fields))


def add_run(conn, tool_id):
    return insert(conn, "run", tool_id=tool_id, started_at=T, adapter="web", adapter_version="1")


def add_bait(conn, purpose="tool"):
    return insert(conn, "bait", purpose=purpose, created_at=T)


def add_message(conn, run_id, bait_id):
    return insert(
        conn, "message", run_id=run_id, bait_id=bait_id,
        template="Server: {LINK}", text_sent="Server: https://bait.example/a1", sent_at=T,
    )


def add_value(conn, bait_id, value="https://bait.example/a1", kind="link"):
    return insert(conn, "bait_value", bait_id=bait_id, kind=kind, value=value, receiver="canarytokens")


def add_event(conn, bait_value_id, **fields):
    values = dict(bait_value_id=bait_value_id, occurred_at=T, learned_at=T, kind="link_open", raw="{}")
    return insert(conn, "canary_event", **(values | fields))


def add_incident(conn, tool_id):
    return insert(conn, "incident", tool_id=tool_id, level="leak_proven", control_ok=1)


def add_check(conn, **fields):
    values = dict(site="ads.example", owner="Example Ads Ltd", method="manual", source="its legal notice", checked_at=T)
    return insert(conn, "owner_check", **(values | fields))


def add_finding(conn, tool_id, **fields):
    values = dict(
        tool_id=tool_id, level="leak_proven", first_seen="2026-12-05", last_seen="2026-12-05",
        tests_total=40, state="draft",
    )
    return insert(conn, "finding", **(values | fields))


def documented_fields():
    """Table name -> field names, read from the tables in DATA-MODEL.md section 2."""
    records = DATA_MODEL.read_text().split("## 2. Records")[1].split("\n## ")[0]
    fields = {}
    for section in records.split("\n### ")[1:]:
        name, _, body = section.partition("\n")
        rows = re.findall(r"^\| ([a-z_, ]+) \|", body, flags=re.MULTILINE)
        fields[name.strip()] = {field for row in rows for field in row.split(", ")}
    return fields


def columns(conn, table):
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}


def test_tables_and_fields_are_the_documented_ones(conn):
    documented = documented_fields()
    tables = {row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}

    assert tables == set(documented) == set(db.TABLES)
    for table in db.TABLES:
        assert columns(conn, table) == documented[table], table


def test_links_are_the_documented_ones(conn):
    links = {
        (table, row["from"]): row["table"]
        for table in db.TABLES
        for row in conn.execute(f"PRAGMA foreign_key_list({table})")
    }
    assert links == LINKS


# The link from a control alarm stop to its event is checked by a rule of its own, in the tests of the safety stop.
@pytest.mark.parametrize(("table", "column"), [link for link in LINKS if link != ("safety_stop", "canary_event_id")])
def test_every_link_must_point_to_an_existing_record(conn, table, column):
    tool = add_tool(conn)
    run = add_run(conn, tool)
    bait = add_bait(conn)
    value = add_value(conn, bait)
    event = add_event(conn, value)
    incident = add_incident(conn, tool)
    finding = add_finding(conn, tool)
    check = add_check(conn)
    other_bait = add_bait(conn)
    flow = insert(conn, "capture_flow", run_id=run, time=T, method="GET", host="px.ads.example", path="/", raw_ref="flows/0")
    good = {
        "safety_stop": dict(reason="isolation_fault", recorded_at=T, run_id=run, bait_id=other_bait, capture_flow_id=flow,
                            requests=1, detail="bait of another test in one request"),
        "owner_check": dict(site="ads.example", owner="Example Ads Corp", method="manual", source="its legal notice",
                            checked_at=T, replaces_id=check),
        "run": dict(tool_id=tool, started_at=T, adapter="web", adapter_version="1"),
        "message": dict(run_id=run, bait_id=bait, template="t", text_sent="t", sent_at=T),
        "bait_value": dict(bait_id=bait, kind="dns", value="a1.bait.example", receiver="canarytokens"),
        "capture_flow": dict(run_id=run, time=T, method="POST", host="px.ads.example", path="/api", raw_ref="flows/1",
                             host_owner="Example Ads Ltd", owner_check_id=check),
        "canary_event": dict(bait_value_id=value, occurred_at=T, learned_at=T, kind="link_open", raw="{}"),
        "incident": dict(tool_id=tool, control_ok=1),
        "incident_event": dict(canary_event_id=event, incident_id=incident),
        "finding": dict(tool_id=tool, level="leak_proven", first_seen="2026-12-05", last_seen="2026-12-05",
                        tests_total=1, state="draft"),
        "finding_incident": dict(incident_id=incident, finding_id=finding),
        "disclosure": dict(finding_id=finding, sent_to="maker", sent_at=T, shared="first 4 characters",
                           publish_after="2027-01-05"),
    }[table]

    wrong = good | {column: 999}
    if (table, column) == ("safety_stop", "run_id"):
        del wrong["capture_flow_id"]  # a request of another run is refused by a rule of its own
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        insert(conn, table, **wrong)
    insert(conn, table, **good)


def test_an_event_is_traced_to_one_bait_one_message_and_one_tool(conn):
    tool = add_tool(conn)
    other_tool = add_tool(conn, name="OtherChat", address="https://other.example")
    for index, tool_id in enumerate([tool, other_tool]):
        bait = add_bait(conn)
        add_message(conn, add_run(conn, tool_id), bait)
        add_value(conn, bait, value=f"https://bait.example/{index}")
        add_value(conn, bait, value=f"user{index}:pass{index}", kind="login")
    login = conn.execute("SELECT id FROM bait_value WHERE value = 'user0:pass0'").fetchone()["id"]
    event = add_event(conn, login, kind="login_try")

    rows = conn.execute(
        """
        SELECT tool.name FROM canary_event
        JOIN bait_value ON bait_value.id = canary_event.bait_value_id
        JOIN message ON message.bait_id = bait_value.bait_id
        JOIN run ON run.id = message.run_id
        JOIN tool ON tool.id = run.tool_id
        WHERE canary_event.id = ?
        """,
        (event,),
    ).fetchall()

    assert [row["name"] for row in rows] == ["ExampleChat"]


def test_a_bait_is_used_for_one_message_only(conn):
    tool = add_tool(conn)
    bait = add_bait(conn)
    add_message(conn, add_run(conn, tool), bait)

    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        add_message(conn, add_run(conn, tool), bait)


@pytest.mark.parametrize("purpose", ["control", "self_test"])
def test_control_and_self_test_bait_is_never_in_a_message(conn, purpose):
    run = add_run(conn, add_tool(conn))

    with pytest.raises(sqlite3.IntegrityError, match="purpose tool"):
        add_message(conn, run, add_bait(conn, purpose))


def test_a_bait_value_exists_once(conn):
    add_value(conn, add_bait(conn))

    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        add_value(conn, add_bait(conn))


def test_a_bait_holds_several_values_and_a_value_several_events(conn):
    bait = add_bait(conn)
    link = add_value(conn, bait)
    add_value(conn, bait, value="user:pass", kind="login")
    add_event(conn, link)
    add_event(conn, link)

    assert conn.execute("SELECT count(*) FROM bait_value WHERE bait_id = ?", (bait,)).fetchone()[0] == 2
    assert conn.execute("SELECT count(*) FROM canary_event WHERE bait_value_id = ?", (link,)).fetchone()[0] == 2


def test_an_event_belongs_to_one_incident_and_an_incident_to_one_finding(conn):
    tool = add_tool(conn)
    value = add_value(conn, add_bait(conn))
    first_event, second_event = add_event(conn, value), add_event(conn, value)
    incident, other_incident = add_incident(conn, tool), add_incident(conn, tool)
    finding, other_finding = add_finding(conn, tool), add_finding(conn, tool)

    insert(conn, "incident_event", canary_event_id=first_event, incident_id=incident)
    insert(conn, "incident_event", canary_event_id=second_event, incident_id=incident)
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        insert(conn, "incident_event", canary_event_id=first_event, incident_id=other_incident)

    insert(conn, "finding_incident", incident_id=incident, finding_id=finding)
    insert(conn, "finding_incident", incident_id=other_incident, finding_id=finding)
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        insert(conn, "finding_incident", incident_id=incident, finding_id=other_finding)


@pytest.mark.parametrize(
    ("table", "column", "allowed"),
    [
        ("tool", "type", ["website", "telegram_bot", "extension", "android_app"]),
        ("tool", "needs_login", ["yes", "no", "unknown"]),
        ("tool", "tool_group", ["target", "comparison", "control"]),
        ("tool", "status", ["candidate", "active", "not_testable", "dropped"]),
        ("run", "result", ["sent", "failed", "blocked"]),
        ("run", "interrupted", ["by_hand", "browser_crash", "program_ended"]),
        ("run", "traffic", ["complete", "partial"]),
        ("bait", "purpose", ["tool", "control", "self_test"]),
        ("bait_value", "kind", ["link", "login", "aws_key", "dns"]),
        ("capture_flow", "party", ["first", "third"]),
        ("canary_event", "kind", ["link_open", "dns_lookup", "login_try", "aws_call"]),
        ("canary_event", "class", ["platform_fetch", "expected_fetch", "unclear", "delayed_access",
                                   "credential_use", "after_disclosure", "control_alarm", "self_test"]),
        ("incident", "level", ["leak_proven", "prompts_retained", "shares_prompts", "no_alarm_so_far",
                               "result_pending", "not_testable"]),
        ("finding", "level", ["leak_proven", "prompts_retained", "shares_prompts", "no_alarm_so_far",
                              "result_pending", "not_testable"]),
        ("finding", "state", ["draft", "disclosed", "published", "fixed", "withdrawn"]),
        ("owner_check", "method", ["list", "tool_record", "manual"]),
    ],
)
def test_listed_values_are_the_only_ones_accepted(conn, table, column, allowed):
    tool = add_tool(conn)
    run = add_run(conn, tool)
    value = add_value(conn, add_bait(conn), value="seed")
    rows = {
        "tool": dict(name="n", type="website", address="a", tool_group="target", status="active",
                     added_at="2026-12-01"),
        "run": dict(tool_id=tool, started_at=T, finished_at=T, adapter="web", adapter_version="1", result="sent"),
        "bait": dict(created_at=T),
        "bait_value": dict(bait_id=add_bait(conn), receiver="canarytokens"),
        "capture_flow": dict(run_id=run, time=T, method="GET", host="h", path="/", raw_ref="r"),
        "canary_event": dict(bait_value_id=value, occurred_at=T, learned_at=T, kind="link_open", raw="{}"),
        "incident": dict(tool_id=tool, control_ok=1),
        "finding": dict(tool_id=tool, level="leak_proven", first_seen="2026-12-05", last_seen="2026-12-05",
                        tests_total=1, state="draft"),
        "owner_check": dict(site="ads.example", owner="Example Ads Ltd", source="its legal notice", checked_at=T),
    }
    for index, word in enumerate(allowed):
        extra = {"value": f"v{index}"} if table == "bait_value" else {}
        insert(conn, table, **(rows[table] | extra | {column: word}))

    extra = {"value": "last"} if table == "bait_value" else {}
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        insert(conn, table, **(rows[table] | extra | {column: "other"}))


@pytest.mark.parametrize(
    "bad_time",
    ["2026-12-03 09:15:02", "2026-12-03T09:15:02Z", "2026-12-03T14:45:02.123+05:30", "1796289302", ""],
)
def test_times_are_stored_in_one_utc_format(conn, bad_time):
    tool = add_tool(conn)

    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        insert(conn, "run", tool_id=tool, started_at=bad_time, adapter="web", adapter_version="1")


def test_every_time_and_date_field_is_checked(conn):
    found = 0
    for table in db.TABLES:
        sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = ?", (table,)).fetchone()["sql"]
        for column in columns(conn, table):
            if column.endswith("_at") or column in {"time", "first_seen", "last_seen", "publish_after"}:
                assert f"CHECK ({column} GLOB" in sql, f"{table}.{column}"
                found += 1
    assert found == 15


def test_utc_text_converts_to_utc_and_sorts_by_time():
    india = timezone(timedelta(hours=5, minutes=30))
    assert db.utc_text(datetime(2026, 12, 3, 14, 45, 2, 123456, tzinfo=india)) == T
    assert db.utc_text(datetime(2026, 12, 3, 9, 15, 2, tzinfo=timezone.utc)) == "2026-12-03T09:15:02.000Z"
    assert db.utc_text(datetime(2026, 12, 3, 9, 15, 2, tzinfo=timezone.utc)) < T
    with pytest.raises(ValueError):
        db.utc_text(datetime(2026, 12, 3, 9, 15, 2))


def test_utc_now_is_accepted_by_the_database(conn):
    insert(conn, "bait", purpose="control", created_at=db.utc_now())


def test_records_are_never_deleted(conn):
    tool = add_tool(conn)
    run = add_run(conn, tool)
    bait = add_bait(conn)
    add_message(conn, run, bait)
    value = add_value(conn, bait)
    event = add_event(conn, value)
    incident = add_incident(conn, tool)
    finding = add_finding(conn, tool)
    insert(conn, "capture_flow", run_id=run, time=T, method="GET", host="h", path="/", raw_ref="r")
    insert(conn, "incident_event", canary_event_id=event, incident_id=incident)
    insert(conn, "finding_incident", incident_id=incident, finding_id=finding)
    insert(conn, "disclosure", finding_id=finding, sent_to="maker", sent_at=T, shared="s", publish_after="2027-01-05")
    add_check(conn)
    insert(conn, "safety_stop", reason="isolation_fault", recorded_at=T, run_id=run, detail="from an older database")

    for table in db.TABLES:
        with pytest.raises(sqlite3.IntegrityError, match="never deleted"):
            conn.execute(f"DELETE FROM {table}")
        assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 1


def test_the_file_is_private_and_keeps_its_records_when_reopened(tmp_path):
    path = tmp_path / "store" / "test.sqlite"
    conn = db.connect(path)
    with conn:
        add_tool(conn)
    conn.close()

    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    reopened = db.connect(path)
    assert reopened.execute("SELECT name FROM tool").fetchone()["name"] == "ExampleChat"
    assert reopened.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    reopened.close()


def test_a_database_from_another_version_is_refused(tmp_path):
    path = tmp_path / "test.sqlite"
    conn = db.connect(path)
    conn.execute(f"PRAGMA user_version = {db.SCHEMA_VERSION + 1}")
    conn.close()

    with pytest.raises(RuntimeError, match="schema version"):
        db.connect(path)


def test_an_owner_is_stored_only_with_the_check_that_verified_it(conn):
    run = add_run(conn, add_tool(conn))
    check = add_check(conn)
    flow = dict(run_id=run, time=T, method="GET", host="px.ads.example", path="/", raw_ref="r")

    for wrong in (dict(host_owner="Example Ads Ltd"), dict(host_owner="Somebody Else", owner_check_id=check), dict(owner_check_id=check)):
        with pytest.raises(sqlite3.IntegrityError, match="together with the check"):
            insert(conn, "capture_flow", **(flow | wrong))
    unknown = insert(conn, "capture_flow", **flow)
    insert(conn, "capture_flow", **(flow | dict(host_owner="Example Ads Ltd", owner_check_id=check)))

    for wrong in ("host_owner = 'Example Ads Ltd'", "owner_check_id = 1", "host_owner = 'Somebody Else', owner_check_id = 1"):
        with pytest.raises(sqlite3.IntegrityError, match="together with the check"):
            conn.execute(f"UPDATE capture_flow SET {wrong} WHERE id = ?", (unknown,))
    conn.execute("UPDATE capture_flow SET host_owner = 'Example Ads Ltd', owner_check_id = ? WHERE id = ?", (check, unknown))
    with pytest.raises(sqlite3.IntegrityError, match="together with the check"):
        conn.execute("UPDATE capture_flow SET owner_check_id = NULL WHERE id = ?", (unknown,))


def test_a_check_needs_a_site_an_owner_and_a_source(conn):
    for missing in (dict(site=" "), dict(owner=" "), dict(owner=None), dict(source=""), dict(source="  ")):
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            add_check(conn, **missing)
    for missing in ("site", "source", "method", "checked_at"):
        with pytest.raises(sqlite3.IntegrityError, match="NOT NULL"):
            add_check(conn, **{missing: None})


def test_a_check_is_never_edited_and_is_corrected_only_by_a_manual_check_of_the_same_site(conn):
    first = add_check(conn)
    listed = add_check(conn, site="listed.example", method="list", source="a list")

    with pytest.raises(sqlite3.IntegrityError, match="never edited"):
        conn.execute("UPDATE owner_check SET owner = 'Somebody Else' WHERE id = ?", (first,))
    with pytest.raises(sqlite3.IntegrityError, match="same site"):
        add_check(conn, site="other.example", replaces_id=first)
    with pytest.raises(sqlite3.IntegrityError, match="manual check"):
        add_check(conn, site="listed.example", replaces_id=listed)
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        add_check(conn, method="list", replaces_id=first)

    taken_back = add_check(conn, owner=None, source="the legal notice names another company", replaces_id=first)
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        add_check(conn, owner="Example Ads Corp", replaces_id=first)
    add_check(conn, owner="Example Ads Corp", replaces_id=taken_back)


def old_database(path):
    """A database as version 1 of the code made it, holding one request with an owner and one without."""
    old = sqlite3.connect(path)
    old.executescript(V1_SCHEMA.read_text())
    old.execute("INSERT INTO tool (name, type, address, tool_group, status, added_at) VALUES ('n', 'website', 'a', 'target', 'active', '2026-12-01')")
    old.execute("INSERT INTO run (tool_id, started_at, adapter, adapter_version) VALUES (1, ?, 'web', '1')", (T,))
    for owner in ("Example Ads Ltd", None):
        old.execute(
            "INSERT INTO capture_flow (run_id, time, method, host, path, host_owner, raw_ref) VALUES (1, ?, 'GET', 'px.ads.example', '/', ?, 'r')",
            (T, owner),
        )
    old.commit()
    old.close()
    path.chmod(0o600)  # as the code of version 1 made it


def shape(conn):
    """Every table with its fields and links, and every index and trigger with its text."""
    found = {}
    for name, kind, sql in conn.execute("SELECT name, type, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall():
        if kind == "table":
            fields = [tuple(row)[1:] for row in conn.execute(f"PRAGMA table_info({name})")]
            links = sorted(tuple(row)[2:] for row in conn.execute(f"PRAGMA foreign_key_list({name})"))
            found[name] = (fields, links)
        else:
            found[name] = sql
    return found


def test_a_database_from_version_1_is_brought_up_to_date_and_keeps_its_records(tmp_path, conn):
    old_database(tmp_path / "old.sqlite")

    updated = db.connect(tmp_path / "old.sqlite")

    assert updated.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION == 4
    assert shape(updated) == shape(conn)
    assert updated.execute("PRAGMA foreign_key_check").fetchall() == []
    rows = updated.execute("SELECT host_owner, owner_check_id FROM capture_flow ORDER BY id").fetchall()
    # The name that was stored without a check is kept as it was. It has no check, so no report counts it.
    assert [tuple(row) for row in rows] == [("Example Ads Ltd", None), (None, None)]
    assert updated.execute("SELECT count(*) FROM owner_check").fetchone()[0] == 0
    with pytest.raises(sqlite3.IntegrityError, match="together with the check"):
        updated.execute("UPDATE capture_flow SET host_owner = 'Example Ads Ltd' WHERE host_owner IS NULL")
    updated.close()
    reopened = db.connect(tmp_path / "old.sqlite")
    assert reopened.execute("SELECT count(*) FROM capture_flow").fetchone()[0] == 2
    reopened.close()


def test_every_record_of_a_version_1_database_is_still_there_after_the_update(tmp_path):
    path = tmp_path / "old.sqlite"
    old = sqlite3.connect(path)
    old.executescript(V1_SCHEMA.read_text())
    tool = add_tool(old)
    run = add_run(old, tool)
    bait = add_bait(old)
    add_message(old, run, bait)
    event = add_event(old, add_value(old, bait))
    incident = add_incident(old, tool)
    finding = add_finding(old, tool)
    insert(old, "capture_flow", run_id=run, time=T, method="GET", host="h", path="/", party="third", bait_seen=1,
           bait_encoding="plain", raw_ref="r")
    insert(old, "incident_event", canary_event_id=event, incident_id=incident)
    insert(old, "finding_incident", incident_id=incident, finding_id=finding)
    insert(old, "disclosure", finding_id=finding, sent_to="maker", sent_at=T, shared="s", publish_after="2027-01-05")
    old.commit()
    old_tables = [table for table in db.TABLES if table not in ("owner_check", "safety_stop")]
    before = {table: [tuple(row) for row in old.execute(f"SELECT * FROM {table}")] for table in old_tables}
    old.close()
    path.chmod(0o600)  # as the code of version 1 made it
    assert all(len(rows) == 1 for rows in before.values())

    updated = db.connect(path)

    after = {table: [tuple(row) for row in updated.execute(f"SELECT * FROM {table}")] for table in old_tables}
    before["capture_flow"] = [row + (None,) for row in before["capture_flow"]]  # the new field, empty
    before["run"] = [row + (None, None, None) for row in before["run"]]  # the three fields of version 4, empty
    assert after == before
    assert updated.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert updated.execute("PRAGMA foreign_key_check").fetchall() == []
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    # The old rules still hold, and the updated file takes new records of every kind.
    with pytest.raises(sqlite3.IntegrityError, match="never deleted"):
        updated.execute("DELETE FROM capture_flow")
    check = add_check(updated)
    insert(updated, "capture_flow", run_id=run, time=T, method="GET", host="px.ads.example", path="/", raw_ref="r",
           host_owner="Example Ads Ltd", owner_check_id=check)
    updated.close()


def test_an_update_that_fails_changes_nothing_and_leaves_the_file_usable(tmp_path, monkeypatch):
    path = tmp_path / "old.sqlite"
    old_database(path)
    before = path.read_bytes()
    monkeypatch.setitem(db._MIGRATIONS, 1, db._MIGRATIONS[1] + "\nCREATE TABLE tool (id INTEGER);\n")

    with pytest.raises(RuntimeError, match="could not be brought from schema version 1 to 2; nothing was changed"):
        db.connect(path)

    assert path.read_bytes() == before
    check = sqlite3.connect(path, timeout=0)
    assert check.execute("PRAGMA user_version").fetchone()[0] == 1
    assert check.execute("SELECT count(*) FROM sqlite_master WHERE name = 'owner_check'").fetchone()[0] == 0
    # The failed try does not keep the file locked: it can be written to at once.
    check.execute("UPDATE tool SET name = 'still writable'")
    check.commit()
    check.close()
    monkeypatch.undo()
    updated = db.connect(path)
    assert updated.execute("PRAGMA user_version").fetchone()[0] == 4
    assert updated.execute("SELECT name FROM tool").fetchone()[0] == "still writable"
    assert updated.execute("SELECT count(*) FROM capture_flow").fetchone()[0] == 2
    updated.close()


def test_a_file_that_is_not_our_database_is_refused_and_not_kept_open(tmp_path):
    path = tmp_path / "other.sqlite"
    other = sqlite3.connect(path)
    other.execute("CREATE TABLE tool (anything)")
    other.commit()
    other.close()
    path.chmod(0o600)

    before = path.read_bytes()

    with pytest.raises(db.UnsupportedDatabase, match="not a database that this code made"):
        db.connect(path)

    assert path.read_bytes() == before
    other = sqlite3.connect(path, timeout=0)
    other.execute("INSERT INTO tool VALUES (1)")
    other.commit()
    assert [row[0] for row in other.execute("SELECT name FROM sqlite_master")] == ["tool"]
    other.close()


def test_the_database_command_creates_a_new_file_and_updates_an_old_one(tmp_path):
    old_database(tmp_path / "old.sqlite")

    for name in ("new.sqlite", "old.sqlite"):
        done = subprocess.run([sys.executable, "-m", "canarychat.db", name], cwd=tmp_path, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        assert done.stdout.strip() == f"Database ready at {name} (schema version 4, 14 tables)"
        check = sqlite3.connect(tmp_path / name)
        assert check.execute("PRAGMA user_version").fetchone()[0] == 4
        check.close()



# The safety stop: the record of why no bait is sent from a database any more.


def control_alarm(conn, value="https://bait.example/control"):
    """Control bait and one access to it. Gives the bait and the event."""
    bait = add_bait(conn, purpose="control")
    return bait, add_event(conn, add_value(conn, bait, value=value), occurred_at="2026-12-03T10:00:00.000Z")


def stops(conn):
    return [dict(row) for row in conn.execute("SELECT * FROM safety_stop ORDER BY id")]


def test_an_access_to_control_bait_is_recorded_as_a_safety_stop_by_the_database_itself(conn):
    """No code has to remember it: storing the event stores the stop, with the bait and the event that caused it."""
    tool_bait = add_bait(conn)
    add_event(conn, add_value(conn, tool_bait, value="https://bait.example/tool"))
    before = stops(conn)

    bait, event = control_alarm(conn)

    assert before == []  # an access to bait for a tool is no stop
    assert stops(conn) == [dict(
        id=1, reason="control_alarm", recorded_at=T, bait_id=bait, canary_event_id=event, run_id=None,
        capture_flow_id=None, requests=None,
        detail="control bait, which is sent to nobody, was accessed: link_open at 2026-12-03T10:00:00.000Z",
    )]
    add_event(conn, 2, occurred_at="2026-12-03T11:00:00.000Z")
    assert [stop["canary_event_id"] for stop in stops(conn)] == [event, event + 1]  # each access is on record


@pytest.mark.parametrize("cause", ["control_alarm", "isolation_fault"])
def test_no_message_with_bait_is_stored_once_a_safety_stop_is_on_record(conn, cause):
    """The message is stored before it is typed, so what the database refuses here is never sent."""
    run = add_run(conn, add_tool(conn))
    first, second = add_bait(conn), add_bait(conn)
    add_message(conn, run, first)
    if cause == "control_alarm":
        control_alarm(conn)
    else:
        insert(conn, "safety_stop", reason="isolation_fault", recorded_at=T, run_id=run, bait_id=second, requests=1, detail="found")
    conn.commit()

    with pytest.raises(sqlite3.IntegrityError, match="a safety stop is on record, so no bait is sent from this database"):
        add_message(conn, add_run(conn, 1), second)

    assert conn.execute("SELECT count(*) FROM message").fetchone()[0] == 1
    # What was sent before stays, and its answer can still be filled in.
    conn.execute("UPDATE message SET answer = 'an answer that came late' WHERE bait_id = ?", (first,))


def test_a_safety_stop_is_never_changed_or_deleted_and_still_stands_when_the_file_is_opened_again(tmp_path):
    path = tmp_path / "test.sqlite"
    conn = db.connect(path)
    run = add_run(conn, add_tool(conn))
    bait, event = control_alarm(conn)
    conn.commit()

    for change in ("UPDATE safety_stop SET reason = 'isolation_fault'", "UPDATE safety_stop SET detail = 'nothing happened'"):
        with pytest.raises(sqlite3.IntegrityError, match="a safety stop is never changed"):
            conn.execute(change)
    with pytest.raises(sqlite3.IntegrityError, match="never deleted"):
        conn.execute("DELETE FROM safety_stop")
    # The event behind it cannot be taken away either.
    with pytest.raises(sqlite3.IntegrityError, match="never deleted"):
        conn.execute("DELETE FROM canary_event")
    conn.close()

    for _ in range(2):  # opened again, and again
        reopened = db.connect(path)
        assert [(stop["reason"], stop["bait_id"], stop["canary_event_id"]) for stop in stops(reopened)] == [("control_alarm", bait, event)]
        with pytest.raises(sqlite3.IntegrityError, match="a safety stop is on record"):
            add_message(reopened, run, add_bait(reopened))
        reopened.rollback()
        reopened.close()


def test_a_safety_stop_names_what_caused_it(conn):
    tool = add_tool(conn)
    run, other_run = add_run(conn, tool), add_run(conn, tool)
    own, other = add_bait(conn), add_bait(conn)
    add_message(conn, run, own)
    flow = insert(conn, "capture_flow", run_id=other_run, time=T, method="GET", host="h", path="/", raw_ref="r")
    bait, event = control_alarm(conn)
    tool_event = add_event(conn, add_value(conn, other, value="https://bait.example/other"))
    isolation = dict(reason="isolation_fault", recorded_at=T, run_id=run, bait_id=other, requests=1, detail="found")
    control = dict(reason="control_alarm", recorded_at=T, bait_id=bait, canary_event_id=event, detail="again")

    for wrong, message in [
        (isolation | {"bait_id": own}, "names bait that is not the bait of the run"),  # its own bait is no fault
        (isolation | {"capture_flow_id": flow}, "a request of that run"),  # a request of another run
        (isolation | {"run_id": None}, "CHECK"),
        (isolation | {"canary_event_id": event}, "CHECK"),
        (isolation | {"requests": 0}, "CHECK"),
        (isolation | {"detail": " "}, "CHECK"),
        (isolation | {"reason": "other"}, "CHECK"),
        (control | {"canary_event_id": tool_event}, "needs the access to control bait that caused it"),  # not control bait
        (control | {"canary_event_id": 999}, "needs the access to control bait that caused it"),
        (control | {"bait_id": other}, "needs the access to control bait that caused it"),
        (control | {"canary_event_id": None}, "needs the access to control bait that caused it"),
        (control | {"run_id": run}, "CHECK|UNIQUE"),
        (control, "UNIQUE"),  # the database wrote the stop for this access already
    ]:
        with pytest.raises(sqlite3.IntegrityError, match=message):
            insert(conn, "safety_stop", **wrong)
    insert(conn, "safety_stop", **isolation)
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):  # one record per run and bait
        insert(conn, "safety_stop", **isolation)
    assert [stop["reason"] for stop in stops(conn)] == ["control_alarm", "isolation_fault"]


def version_2_database(path):
    """A database as version 2 of the code left it: one bait sent, the control bait opened twice, one run marked for other bait."""
    old = sqlite3.connect(path)
    old.executescript(V2_SCHEMA.read_text())
    tool = add_tool(old)
    run = add_run(old, tool)
    add_message(old, run, add_bait(old))
    control = add_value(old, add_bait(old, purpose="control"), value="https://bait.example/control")
    add_event(old, control, occurred_at="2026-12-03T10:00:00.000Z", learned_at="2026-12-03T10:05:00.000Z", **{"class": "control_alarm"})
    add_event(old, control, occurred_at="2026-12-03T11:00:00.000Z", learned_at="2026-12-03T11:05:00.000Z", kind="dns_lookup")
    add_event(old, add_value(old, add_bait(old, purpose="self_test"), value="https://bait.example/self"), **{"class": "self_test"})
    marked = insert(old, "run", tool_id=tool, started_at=T, finished_at="2026-12-03T09:20:00.000Z", adapter="web",
                    adapter_version="1", result="failed", error=f"read: NoAnswer; {ISOLATION_FAULT}")
    insert(old, "run", tool_id=tool, started_at=T, adapter="web", adapter_version="1", result="failed", error="read: NoAnswer")
    old.commit()
    counts = {table: old.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in db.TABLES if table != "safety_stop"}
    old.close()
    path.chmod(0o600)
    return marked, counts


def test_a_database_from_version_2_gets_the_safety_stops_its_records_already_call_for(tmp_path, conn):
    path = tmp_path / "old.sqlite"
    marked, counts = version_2_database(path)

    updated = db.connect(path)

    assert updated.execute("PRAGMA user_version").fetchone()[0] == 4
    assert shape(updated) == shape(conn)
    assert updated.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and updated.execute("PRAGMA foreign_key_check").fetchall() == []
    assert {table: updated.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in counts} == counts
    found = [(stop["reason"], stop["recorded_at"], stop["bait_id"], stop["canary_event_id"], stop["run_id"]) for stop in stops(updated)]
    assert found == [
        ("control_alarm", "2026-12-03T10:05:00.000Z", 2, 1, None),
        ("control_alarm", "2026-12-03T11:05:00.000Z", 2, 2, None),
        ("isolation_fault", "2026-12-03T09:20:00.000Z", None, None, marked),
    ]
    assert stops(updated)[1]["detail"] == "control bait, which is sent to nobody, was accessed: dns_lookup at 2026-12-03T11:00:00.000Z"
    assert "which bait and which request was not stored at the time" in stops(updated)[2]["detail"]
    with pytest.raises(sqlite3.IntegrityError, match="a safety stop is on record"):
        add_message(updated, 1, add_bait(updated))
    updated.close()
    # Opening it again adds nothing.
    reopened = db.connect(path)
    assert len(stops(reopened)) == 3
    reopened.close()


def test_a_database_from_version_2_without_such_records_gets_no_safety_stop(tmp_path):
    path = tmp_path / "old.sqlite"
    old = sqlite3.connect(path)
    old.executescript(V2_SCHEMA.read_text())
    run = add_run(old, add_tool(old))
    add_message(old, run, add_bait(old))
    add_event(old, add_value(old, add_bait(old, purpose="self_test")), **{"class": "self_test"})
    old.commit()
    old.close()
    path.chmod(0o600)

    updated = db.connect(path)

    assert stops(updated) == []
    add_message(updated, run, add_bait(updated))  # bait can still be sent
    updated.close()


def test_the_kept_version_2_schema_is_what_the_update_starts_from(tmp_path):
    """The update of a version 2 database must end in exactly the tables and rules a new database has."""
    old = sqlite3.connect(tmp_path / "old.sqlite")
    old.executescript(V2_SCHEMA.read_text())
    assert old.execute("PRAGMA user_version").fetchone()[0] == 2
    assert old.execute("SELECT count(*) FROM sqlite_master WHERE name = 'safety_stop'").fetchone()[0] == 0
    old.close()


# How a run ended before its time, and how much of its traffic is stored (version 4).


def finished_run(conn, **fields):
    values = dict(tool_id=add_tool(conn), started_at=T, finished_at=T, adapter="web", adapter_version="1", result="sent")
    return insert(conn, "run", **(values | fields))


@pytest.mark.parametrize("cut_short", [
    dict(interrupted="by_hand", result=None),
    dict(interrupted="browser_crash", result="failed"),
    dict(interrupted="program_ended", result=None),
    dict(result=None),  # no result on record
    dict(finished_at=None, result=None),  # still running, or never finished
    dict(interrupted="by_hand"),  # a result, and interrupted all the same
])
def test_the_traffic_of_a_run_that_was_cut_short_is_never_recorded_as_complete(conn, cut_short):
    reason = "the traffic of a run that was interrupted or never finished is not complete"
    with pytest.raises(sqlite3.IntegrityError, match=reason):
        finished_run(conn, traffic="complete", **cut_short)
    run = finished_run(conn, **cut_short)

    with pytest.raises(sqlite3.IntegrityError, match=reason):
        conn.execute("UPDATE run SET traffic = 'complete' WHERE id = ?", (run,))

    conn.execute("UPDATE run SET traffic = 'partial' WHERE id = ?", (run,))
    assert conn.execute("SELECT traffic FROM run WHERE id = ?", (run,)).fetchone()[0] == "partial"


def test_a_run_with_complete_traffic_cannot_be_turned_into_one_that_was_cut_short(conn):
    run = finished_run(conn, traffic="complete")

    for change in ("interrupted = 'by_hand'", "result = NULL", "finished_at = NULL"):
        with pytest.raises(sqlite3.IntegrityError, match="is not complete"):
            conn.execute(f"UPDATE run SET {change} WHERE id = ?", (run,))

    conn.execute("UPDATE run SET error = 'capture: something else' WHERE id = ?", (run,))  # other fields stay free


def test_the_ending_of_a_run_is_recorded_once_and_partial_traffic_never_becomes_complete(conn):
    reason = "are recorded once"
    run = finished_run(conn, result="failed", interrupted="browser_crash", traffic="partial", traffic_file="data/traffic/run-1.flows")

    for change in (
        "traffic = 'complete'", "traffic = NULL", "interrupted = 'by_hand'", "interrupted = NULL",
        "traffic_file = 'data/traffic/another.flows'", "traffic_file = NULL",
    ):
        with pytest.raises(sqlite3.IntegrityError, match=reason):
            conn.execute(f"UPDATE run SET {change} WHERE id = ?", (run,))

    # Writing the same again changes nothing and is let through, and each field can be filled when it is empty.
    conn.execute("UPDATE run SET traffic = 'partial', interrupted = 'browser_crash', traffic_file = 'data/traffic/run-1.flows' WHERE id = ?", (run,))
    later = finished_run(conn, finished_at=None, result=None)
    conn.execute("UPDATE run SET traffic_file = 'data/traffic/run-2.flows' WHERE id = ?", (later,))
    conn.execute("UPDATE run SET finished_at = ?, interrupted = 'program_ended' WHERE id = ?", (T, later))
    conn.execute("UPDATE run SET traffic = 'partial' WHERE id = ?", (later,))
    kept = conn.execute("SELECT interrupted, traffic, traffic_file FROM run WHERE id = ?", (later,)).fetchone()
    assert tuple(kept) == ("program_ended", "partial", "data/traffic/run-2.flows")


def test_a_database_from_version_3_gets_the_new_fields_empty_and_keeps_its_records(tmp_path, conn):
    """What the fields would say of an older run was not recorded then, so none of them is filled in for it."""
    path = tmp_path / "old.sqlite"
    old = sqlite3.connect(path)
    old.executescript(V3_SCHEMA.read_text())
    assert old.execute("PRAGMA user_version").fetchone()[0] == 3
    tool = add_tool(old)
    sent = insert(old, "run", tool_id=tool, started_at=T, finished_at=T, adapter="web", adapter_version="1", result="sent")
    insert(old, "capture_flow", run_id=sent, time=T, method="GET", host="h", path="/", raw_ref="data/traffic/run-1.flows#abc")
    unfinished = add_run(old, tool)
    add_message(old, sent, add_bait(old))
    old.commit()
    before = {table: [tuple(row) for row in old.execute(f"SELECT * FROM {table}")] for table in db.TABLES}
    old.close()
    path.chmod(0o600)

    updated = db.connect(path)

    assert updated.execute("PRAGMA user_version").fetchone()[0] == 4
    assert shape(updated) == shape(conn)
    assert updated.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and updated.execute("PRAGMA foreign_key_check").fetchall() == []
    before["run"] = [row + (None, None, None) for row in before["run"]]
    assert {table: [tuple(row) for row in updated.execute(f"SELECT * FROM {table}")] for table in db.TABLES} == before
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    # The new rules hold in the updated file.
    with pytest.raises(sqlite3.IntegrityError, match="is not complete"):
        updated.execute("UPDATE run SET traffic = 'complete' WHERE id = ?", (unfinished,))
    with updated:
        updated.execute("UPDATE run SET traffic = 'partial' WHERE id = ?", (unfinished,))
    with pytest.raises(sqlite3.IntegrityError, match="are recorded once"):
        updated.execute("UPDATE run SET traffic = NULL WHERE id = ?", (unfinished,))
    updated.close()
    reopened = db.connect(path)  # opening it again changes nothing
    assert reopened.execute("SELECT count(*) FROM run WHERE traffic IS NOT NULL").fetchone()[0] == 1
    reopened.close()


def test_the_kept_version_3_schema_is_what_the_update_starts_from(tmp_path):
    old = sqlite3.connect(tmp_path / "old.sqlite")
    old.executescript(V3_SCHEMA.read_text())
    assert old.execute("PRAGMA user_version").fetchone()[0] == 3
    assert {row[1] for row in old.execute("PRAGMA table_info(run)")} & {"traffic_file", "interrupted", "traffic"} == set()
    assert old.execute("SELECT count(*) FROM sqlite_master WHERE name = 'safety_stop'").fetchone()[0] == 1
    old.close()
