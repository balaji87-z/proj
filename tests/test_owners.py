"""Host owners, with a made-up ownership list and made-up records. Nothing is fetched from the internet."""

import hashlib
import json
import sqlite3
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from canarychat import db, owners
from canarychat.owners import (
    Labelled, OwnerList, OwnerListError, current_checks, fetch, identify, label_flows, manual_check, record_owner,
    withdraw_owner,
)

ENTITY_MAP = {
    "Example Ads Ltd": {
        "aliases": ["Example Ads Ltd", "ExAds"],
        "displayName": "Example Ads",
        "properties": ["ads.example", "Ads-CDN.example.", "shop.co.uk"],
    },
    "Example Hosting Inc": {"properties": ["github.io", "hosting.example"]},
    "Example Chat GmbH": {"properties": ["chat.example", "chat-static.example"]},
    # Two companies claim the same site, so neither gets it.
    "First Claimant": {"properties": ["disputed.example", "first-only.example"]},
    "Second Claimant": {"properties": ["disputed.example"]},
}
LIST = OwnerList.parse(json.dumps(ENTITY_MAP))


@pytest.mark.parametrize("host, owner", [
    ("ads.example", "Example Ads Ltd"),
    ("track.eu.ads.example", "Example Ads Ltd"),  # any name under a listed site
    ("TRACK.Ads.Example.", "Example Ads Ltd"),
    ("ads-cdn.example", "Example Ads Ltd"),  # the list's own spelling is tidied too
    ("pixel.shop.co.uk", "Example Ads Ltd"),
    ("first-only.example", "First Claimant"),
    ("github.io", "Example Hosting Inc"),  # the hosting company's own site
])
def test_a_host_on_a_listed_site_gets_that_sites_owner(host, owner):
    assert LIST.owner_of(host) == owner


@pytest.mark.parametrize("host", [
    "tracker.invalid",  # not on the list
    "ads.example.tracker.invalid",  # a listed name used as the start of another site's name
    "notads.example",
    "example",
    "co.uk",
    "other.co.uk",
    "chat-a.github.io",  # a customer of the hosting company is not the hosting company
    "files.chat-a.github.io",
    "disputed.example",  # claimed by two companies
    "www.disputed.example",
    "203.0.113.7",  # an address with no name
    "localhost",
    "",
])
def test_any_other_host_has_no_owner(host):
    assert LIST.owner_of(host) is None


def test_the_list_counts_what_it_holds():
    assert LIST.entities == 5
    assert set(LIST.sites) == {
        "ads.example", "ads-cdn.example", "shop.co.uk", "github.io", "hosting.example",
        "chat.example", "chat-static.example", "first-only.example",
    }


@pytest.mark.parametrize("text", [
    "this is not JSON",
    "[]",
    "{}",
    '["ads.example"]',
    '{"Example Ads Ltd": ["ads.example"]}',
    '{"Example Ads Ltd": {"properties": "ads.example"}}',
    '{"Example Ads Ltd": {"properties": [1, 2]}}',
    '{"Example Ads Ltd": {"aliases": []}}',
    '{" ": {"properties": ["ads.example"]}}',
    '{"Example Ads Ltd": {"properties": []}}',
    '{"A": {"properties": ["x.example"]}, "B": {"properties": ["x.example"]}}',
    # JSON can spell out half of a character. Such a name is no text, and the database would refuse it later.
    '{"Example \\udcff Ltd": {"properties": ["ads.example"]}}',
    '{"Example Ads Ltd": {"properties": ["ads-\\udcff.example"]}}',
])
def test_a_file_that_is_not_an_entity_map_is_refused(text):
    with pytest.raises(OwnerListError):
        OwnerList.parse(text)


def test_a_missing_list_is_an_error_that_does_not_quote_the_path(tmp_path):
    with pytest.raises(OwnerListError) as failure:
        OwnerList.load(tmp_path / "no-such-file.json")
    assert str(failure.value) == "the ownership list cannot be read: FileNotFoundError"


SITE = "https://www.chat.example/talk"


def test_the_tools_own_site_is_named_after_its_operator_when_the_list_does_not_know_it():
    unlisted = OwnerList({"ads.example": "Example Ads Ltd"})

    assert identify("api.chat.example", unlisted, SITE, "Chat Operator Pvt") == "Chat Operator Pvt"
    assert identify("api.chat.example", None, SITE, " Chat Operator Pvt ") == "Chat Operator Pvt"
    # The list goes first, so the tool's site and its second site carry the same name.
    assert identify("api.chat.example", LIST, SITE, "Chat Operator Pvt") == "Example Chat GmbH"
    assert identify("cdn.chat-static.example", LIST, SITE, "Chat Operator Pvt") == "Example Chat GmbH"


@pytest.mark.parametrize("host, website, operator", [
    ("api.chat.example", SITE, None),  # nobody recorded who runs the tool
    ("api.chat.example", SITE, "   "),
    ("api.chat.example", None, "Chat Operator Pvt"),  # the tool is not a website
    ("tracker.invalid", SITE, "Chat Operator Pvt"),  # another site is never the operator's by default
    ("chat.example.tracker.invalid", SITE, "Chat Operator Pvt"),
    ("", SITE, "Chat Operator Pvt"),
])
def test_without_a_listed_owner_or_a_recorded_operator_the_owner_is_unknown(host, website, operator):
    assert identify(host, OwnerList({"ads.example": "Example Ads Ltd"}), website, operator) is None
    assert identify(host, None, website, operator) is None


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / "test.sqlite")
    yield connection
    connection.close()


def add_tool(conn, address=SITE, type="website", operator=None):
    with conn:
        return conn.execute(
            "INSERT INTO tool (name, type, address, operator, tool_group, status, added_at) "
            "VALUES ('local', ?, ?, ?, 'target', 'active', '2026-12-01')",
            (type, address, operator),
        ).lastrowid


def add_run(conn, tool, hosts):
    with conn:
        run = conn.execute(
            "INSERT INTO run (tool_id, started_at, adapter, adapter_version) VALUES (?, ?, 'local', '1')",
            (tool, db.utc_now()),
        ).lastrowid
        conn.executemany(
            "INSERT INTO capture_flow (run_id, time, method, host, path, raw_ref) VALUES (?, ?, 'GET', ?, '/', 'flows/1')",
            [(run, db.utc_now(), host) for host in hosts],
        )
    return run


def stored(conn, run=None):
    rows = conn.execute("SELECT host, host_owner FROM capture_flow WHERE ? IS NULL OR run_id = ? ORDER BY id", (run, run))
    return [tuple(row) for row in rows]


def checks_behind(conn):
    """For each stored request: host, owner, and how and where the owner was verified."""
    rows = conn.execute(
        "SELECT flow.host, flow.host_owner, owner_check.method, owner_check.source, owner_check.site "
        "FROM capture_flow AS flow LEFT JOIN owner_check ON owner_check.id = flow.owner_check_id ORDER BY flow.id"
    )
    return [tuple(row) for row in rows]


def test_stored_requests_get_an_owner_where_one_can_be_verified(conn):
    tool = add_tool(conn, operator="Chat Operator Pvt")
    run = add_run(conn, tool, ["www.chat.example", "px.ads.example", "px.ads.example", "tracker.invalid", "chat-a.github.io", "203.0.113.7"])

    done = label_flows(conn, OwnerList({"ads.example": "Example Ads Ltd", "github.io": "Example Hosting Inc"}), run)

    assert done == Labelled(known=3, unknown=3)
    assert stored(conn) == [
        ("www.chat.example", "Chat Operator Pvt"),
        ("px.ads.example", "Example Ads Ltd"),
        ("px.ads.example", "Example Ads Ltd"),
        ("tracker.invalid", None),
        ("chat-a.github.io", None),
        ("203.0.113.7", None),
    ]


def test_an_owner_that_is_already_stored_is_never_changed(conn):
    run = add_run(conn, add_tool(conn), ["px.ads.example"])
    assert label_flows(conn, LIST) == Labelled(known=1, unknown=0)
    add_run(conn, add_tool(conn), ["px.ads.example"])

    assert label_flows(conn, OwnerList({"ads.example": "Somebody Else"})) == Labelled(known=1, unknown=0)
    assert label_flows(conn, OwnerList({"ads.example": "A Third Name"})) == Labelled(known=0, unknown=0)

    assert stored(conn) == [("px.ads.example", "Example Ads Ltd"), ("px.ads.example", "Somebody Else")]
    assert stored(conn, run) == [("px.ads.example", "Example Ads Ltd")]


def test_every_stored_owner_carries_how_and_where_it_was_verified(conn):
    tool = add_tool(conn, operator="Chat Operator Pvt")
    add_run(conn, tool, ["px.ads.example", "www.chat.example", "tracker.invalid"])
    add_run(conn, tool, ["eu.px.ads.example"])
    record_owner(conn, "cdn.unlisted.example", "Unlisted Media BV", "https://unlisted.example/imprint, read 2026-12-02")
    add_run(conn, tool, ["cdn.unlisted.example"])
    listed = OwnerList.parse(json.dumps({"Example Ads Ltd": {"properties": ["ads.example"]}}))

    label_flows(conn, listed)

    list_source = f"DuckDuckGo Tracker Radar entity map, SHA-256 {hashlib.sha256(json.dumps({'Example Ads Ltd': {'properties': ['ads.example']}}).encode()).hexdigest()}"
    assert checks_behind(conn) == [
        ("px.ads.example", "Example Ads Ltd", "list", list_source, "ads.example"),
        ("www.chat.example", "Chat Operator Pvt", "tool_record", f"the operator named in the record of tool {tool}", "chat.example"),
        ("tracker.invalid", None, None, None, None),
        ("eu.px.ads.example", "Example Ads Ltd", "list", list_source, "ads.example"),
        ("cdn.unlisted.example", "Unlisted Media BV", "manual", "https://unlisted.example/imprint, read 2026-12-02", "unlisted.example"),
    ]
    # One check serves every request it covers; another copy of the list is another check.
    assert conn.execute("SELECT count(*) FROM owner_check").fetchone()[0] == 3
    add_run(conn, tool, ["px.ads.example"])
    label_flows(conn, OwnerList.parse(json.dumps({"Example Ads Ltd": {"properties": ["ads.example", "more.example"]}})))
    assert conn.execute("SELECT count(*) FROM owner_check WHERE method = 'list'").fetchone()[0] == 2


def test_a_person_records_the_owner_of_a_site_the_list_does_not_know(conn):
    tool = add_tool(conn)
    run = add_run(conn, tool, ["a.unlisted.example", "b.unlisted.example", "px.ads.example", "tracker.invalid"])
    assert label_flows(conn, LIST) == Labelled(known=1, unknown=3)

    check = record_owner(conn, "https://A.Unlisted.Example/path", " Unlisted Media BV ", " its legal notice ", LIST, checked_at="2026-12-02T10:00:00.000Z")

    assert manual_check(conn, "unlisted.example") == (check, "unlisted.example", "Unlisted Media BV", "manual", "its legal notice", "2026-12-02T10:00:00.000Z")
    assert stored(conn, run)[0] == ("a.unlisted.example", None)  # recording alone changes no request
    assert label_flows(conn, LIST) == Labelled(known=2, unknown=1)
    assert stored(conn, run) == [
        ("a.unlisted.example", "Unlisted Media BV"),
        ("b.unlisted.example", "Unlisted Media BV"),
        ("px.ads.example", "Example Ads Ltd"),
        ("tracker.invalid", None),
    ]


@pytest.mark.parametrize("host, owner, source, refusal", [
    ("unlisted.example", "Unlisted Media BV", "", "only with the source"),
    ("unlisted.example", "Unlisted Media BV", "   ", "only with the source"),
    ("unlisted.example", " ", "its legal notice", "no owner"),
    ("", "Unlisted Media BV", "its legal notice", "no host name"),
    ("https://", "Unlisted Media BV", "its legal notice", "no host name"),
    ("px.ads.example", "Somebody Else", "its legal notice", "the ownership list already names the owner of ads.example: Example Ads Ltd"),
])
def test_an_owner_without_a_source_or_for_a_listed_site_is_not_recorded(conn, host, owner, source, refusal):
    with pytest.raises(ValueError, match=refusal):
        record_owner(conn, host, owner, source, LIST)
    assert conn.execute("SELECT count(*) FROM owner_check").fetchone()[0] == 0


def test_the_list_and_the_tool_record_go_before_a_persons_check(conn):
    tool = add_tool(conn, operator="Chat Operator Pvt")
    record_owner(conn, "ads.example", "Named By A Person", "its legal notice")  # recorded while no list was at hand
    record_owner(conn, "chat.example", "Named By A Person", "its legal notice")
    add_run(conn, tool, ["px.ads.example", "www.chat.example"])

    label_flows(conn, LIST)

    assert [row[1:3] for row in checks_behind(conn)] == [("Example Ads Ltd", "list"), ("Example Chat GmbH", "list")]
    add_run(conn, tool, ["px.ads.example", "www.chat.example"])
    label_flows(conn, None)
    assert [row[1:3] for row in checks_behind(conn)][2:] == [("Named By A Person", "manual"), ("Chat Operator Pvt", "tool_record")]


def test_a_second_check_replaces_the_first_and_the_stored_requests_follow(conn):
    run = add_run(conn, add_tool(conn), ["a.unlisted.example"])
    first = record_owner(conn, "unlisted.example", "Unlisted Media BV", "its legal notice")
    label_flows(conn, None)

    assert record_owner(conn, "a.unlisted.example", "Unlisted Media BV", "its legal notice") == first  # nothing new
    second = record_owner(conn, "unlisted.example", "Unlisted Media Holding BV", "the company register, number 12345")

    assert manual_check(conn, "unlisted.example").id == second
    assert conn.execute("SELECT replaces_id FROM owner_check WHERE id = ?", (second,)).fetchone()[0] == first
    # The request keeps what was written, and reads as the corrected owner through its check.
    assert stored(conn, run) == [("a.unlisted.example", "Unlisted Media BV")]
    flow_check = conn.execute("SELECT owner_check_id FROM capture_flow").fetchone()[0]
    assert flow_check == first
    assert current_checks(conn)[flow_check][1:5] == ("unlisted.example", "Unlisted Media Holding BV", "manual", "the company register, number 12345")
    add_run(conn, add_tool(conn), ["b.unlisted.example"])
    label_flows(conn, None)
    assert stored(conn)[-1] == ("b.unlisted.example", "Unlisted Media Holding BV")


# What a command line gives for the byte FF, which is no text in UTF-8: Python keeps it as half a character.
ODD = "\udcff"


@pytest.mark.parametrize("host, owner, source, what", [
    ("unlisted.example", f"Unlisted {ODD} Media", "its legal notice", "owner"),
    ("unlisted.example", "Unlisted Media BV", f"its legal {ODD} notice", "source"),
    (f"unlisted-{ODD}.example", "Unlisted Media BV", "its legal notice", "host name"),
])
def test_an_owner_a_source_or_a_host_that_is_not_text_is_refused_in_plain_words(conn, host, owner, source, what):
    """The refusal was the error of Python's encoder, as the database met it: "'utf-8' codec can't encode ..."."""
    with pytest.raises(ValueError, match=f"the {what} that was given is not text in UTF-8") as refusal:
        record_owner(conn, host, owner, source, LIST)

    assert not isinstance(refusal.value, UnicodeError) and "codec" not in str(refusal.value) and ODD not in str(refusal.value)
    assert conn.execute("SELECT count(*) FROM owner_check").fetchone()[0] == 0


def test_a_reason_that_is_not_text_takes_no_owner_back(conn):
    first = record_owner(conn, "unlisted.example", "Unlisted Media BV", "its legal notice")

    with pytest.raises(ValueError, match="the reason that was given is not text in UTF-8") as refusal:
        withdraw_owner(conn, "unlisted.example", f"a {ODD} mistake")
    with pytest.raises(ValueError, match="the host name that was given is not text in UTF-8"):
        withdraw_owner(conn, f"unlisted-{ODD}.example", "a mistake")

    assert not isinstance(refusal.value, UnicodeError)
    assert manual_check(conn, "unlisted.example")[:3] == (first, "unlisted.example", "Unlisted Media BV")
    assert conn.execute("SELECT count(*) FROM owner_check").fetchone()[0] == 1


def test_a_check_that_is_taken_back_makes_the_owner_unknown_again(conn):
    add_run(conn, add_tool(conn), ["a.unlisted.example"])
    first = record_owner(conn, "unlisted.example", "Unlisted Media BV", "its legal notice", checked_at="2026-12-02T10:00:00.000Z")
    label_flows(conn, None)

    with pytest.raises(ValueError, match="only with a reason"):
        withdraw_owner(conn, "unlisted.example", " ")
    with pytest.raises(ValueError, match="no owner recorded by a person is in place for other.example"):
        withdraw_owner(conn, "www.other.example", "a mistake")
    taken_back = withdraw_owner(conn, "a.unlisted.example", "the notice names another company", checked_at="2026-12-03T10:00:00.000Z")

    assert manual_check(conn, "unlisted.example")[:5] == (taken_back, "unlisted.example", None, "manual", "the notice names another company")
    assert current_checks(conn)[first].owner is None
    assert current_checks(conn, until="2026-12-02T23:00:00.000Z")[first].owner == "Unlisted Media BV"
    assert current_checks(conn, until="2026-12-01T00:00:00.000Z") == {}
    with pytest.raises(ValueError, match="no owner recorded by a person is in place"):
        withdraw_owner(conn, "unlisted.example", "again")
    add_run(conn, add_tool(conn), ["b.unlisted.example"])
    assert label_flows(conn, None) == Labelled(known=0, unknown=1)
    # A new check after that stands for the earlier requests too.
    again = record_owner(conn, "unlisted.example", "Other Media BV", "the company register")
    assert conn.execute("SELECT replaces_id FROM owner_check WHERE id = ?", (again,)).fetchone()[0] == taken_back
    assert current_checks(conn)[first].owner == "Other Media BV"


def test_a_name_that_was_stored_without_a_check_gets_one_only_if_the_same_name_is_found_again(conn, tmp_path):
    old = sqlite3.connect(tmp_path / "old.sqlite")
    old.executescript((Path(__file__).parent / "schema-v1.sql").read_text())
    old.execute("INSERT INTO tool (name, type, address, tool_group, status, added_at) VALUES ('n', 'website', 'https://chat.example', 'target', 'active', '2026-12-01')")
    old.execute("INSERT INTO run (tool_id, started_at, adapter, adapter_version) VALUES (1, ?, 'web', '1')", (db.utc_now(),))
    for host, owner in (("px.ads.example", "Example Ads Ltd"), ("px.ads.example", "Somebody Else"), ("tracker.invalid", "A Guess")):
        old.execute(
            "INSERT INTO capture_flow (run_id, time, method, host, path, host_owner, raw_ref) VALUES (1, ?, 'GET', ?, '/', ?, 'r')",
            (db.utc_now(), host, owner),
        )
    old.commit()
    old.close()
    (tmp_path / "old.sqlite").chmod(0o600)  # as the code of version 1 made it
    updated = db.connect(tmp_path / "old.sqlite")

    assert label_flows(updated, LIST) == Labelled(known=1, unknown=2)

    assert [row[:3] for row in checks_behind(updated)] == [
        ("px.ads.example", "Example Ads Ltd", "list"),
        ("px.ads.example", "Somebody Else", None),
        ("tracker.invalid", "A Guess", None),
    ]
    updated.close()


def test_only_the_given_run_is_labelled_and_a_later_list_fills_what_was_unknown(conn):
    tool = add_tool(conn)
    first = add_run(conn, tool, ["px.ads.example", "tracker.invalid"])
    second = add_run(conn, tool, ["px.ads.example"])

    assert label_flows(conn, LIST, first) == Labelled(known=1, unknown=1)
    assert stored(conn, second) == [("px.ads.example", None)]

    newer = OwnerList({"ads.example": "Renamed Ads Ltd", "tracker.invalid": "Example Tracker Ltd"})
    assert label_flows(conn, newer) == Labelled(known=2, unknown=0)
    assert stored(conn, first) == [("px.ads.example", "Example Ads Ltd"), ("tracker.invalid", "Example Tracker Ltd")]
    assert stored(conn, second) == [("px.ads.example", "Renamed Ads Ltd")]


def test_each_tool_is_measured_against_its_own_site(conn):
    chat = add_tool(conn, "https://www.chat.example/", operator="Chat Operator Pvt")
    other = add_tool(conn, "https://other.example/", operator="Other Operator Pvt")
    extension = add_tool(conn, "an-extension-id", type="extension", operator="Extension Maker")
    for tool in (chat, other, extension):
        add_run(conn, tool, ["api.chat.example", "other.example"])

    assert label_flows(conn, None) == Labelled(known=2, unknown=4)

    assert stored(conn) == [
        ("api.chat.example", "Chat Operator Pvt"), ("other.example", None),
        ("api.chat.example", None), ("other.example", "Other Operator Pvt"),
        ("api.chat.example", None), ("other.example", None),
    ]


def test_fetching_saves_the_list_with_a_note_of_where_it_came_from(tmp_path):
    source = tmp_path / "source.json"
    source.write_text(json.dumps(ENTITY_MAP))
    target = tmp_path / "owners" / "list.json"

    fetched = fetch(target, url=source.as_uri())

    assert fetched.sites == LIST.sites == OwnerList.load(target).sites
    about = json.loads(target.with_suffix(".about.json").read_text())
    assert about["source"] == source.as_uri() and db.UTC_TEXT.fullmatch(about["fetched_at"])
    assert about["sha256"] == hashlib.sha256(target.read_bytes()).hexdigest()
    assert (about["companies"], about["sites"]) == (5, 8)
    assert "CC BY-NC-SA 4.0" in about["licence"]
    assert stat.S_IMODE(target.parent.stat().st_mode) == 0o700
    assert sorted(path.name for path in target.parent.iterdir()) == ["list.about.json", "list.json"]


@pytest.mark.parametrize("download", ["<html>Not found</html>", "{}", None])
def test_a_download_that_fails_or_is_not_a_list_leaves_the_old_list_in_place(tmp_path, download):
    good, bad, target = tmp_path / "good.json", tmp_path / "bad.json", tmp_path / "owners" / "list.json"
    good.write_text(json.dumps(ENTITY_MAP))
    fetch(target, url=good.as_uri())
    before = {path.name: path.read_bytes() for path in target.parent.iterdir()}
    if download is not None:
        bad.write_text(download)

    with pytest.raises((OwnerListError, OSError)):
        fetch(target, url=bad.as_uri())

    assert {path.name: path.read_bytes() for path in target.parent.iterdir()} == before


def test_names_and_sources_are_stored_on_one_line(conn):
    listed = OwnerList.parse(json.dumps({"  Example \n Ads   Ltd ": {"properties": ["ads.example", "", " "]}}))
    assert listed.sites == {"ads.example": "Example Ads Ltd"}

    check = record_owner(conn, "unlisted.example", " Unlisted\nMedia   BV ", "its legal notice,\n read 2026-12-02 ")
    assert manual_check(conn, "unlisted.example")[2:5] == ("Unlisted Media BV", "manual", "its legal notice, read 2026-12-02")
    assert record_owner(conn, "unlisted.example", "Unlisted Media BV", "its legal notice, read 2026-12-02") == check
    withdraw_owner(conn, "unlisted.example", "a\tmistake\n")
    assert manual_check(conn, "unlisted.example")[2:5] == (None, "manual", "a mistake")
    assert identify("www.chat.example", None, SITE, " Chat\nOperator  Pvt ") == "Chat Operator Pvt"


def test_checks_that_replace_each_other_in_a_circle_name_no_owner(conn):
    """The code never writes such checks, but the database accepts one that replaces itself."""
    good = record_owner(conn, "unlisted.example", "Unlisted Media BV", "its legal notice")
    with conn:
        conn.execute(
            "INSERT INTO owner_check (id, site, owner, method, source, checked_at, replaces_id) "
            "VALUES (50, 'circle.example', 'Circle Media BV', 'manual', 'hand-written SQL', ?, 50)",
            (db.utc_now(),),
        )

    current = current_checks(conn)

    assert current[50][:5] == (50, "circle.example", None, "manual", "hand-written SQL")
    assert current[good].owner == "Unlisted Media BV"


def test_a_stored_request_without_a_host_name_stays_unknown(conn):
    add_run(conn, add_tool(conn, operator="Chat Operator Pvt"), ["", "www.chat.example"])

    assert label_flows(conn, LIST) == Labelled(known=1, unknown=1)
    assert stored(conn) == [("", None), ("www.chat.example", "Example Chat GmbH")]


def test_the_fetch_command_saves_the_list_or_says_why_it_could_not(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "source.json"
    monkeypatch.setattr(owners, "fetch", lambda: fetch(owners.list_path(), url=source.as_uri()))

    assert owners.main(["fetch"]) == 1
    assert "The ownership list was not fetched:" in capsys.readouterr().out
    assert not (tmp_path / "data").exists()

    source.write_text("<html>Not found</html>")
    assert owners.main(["fetch"]) == 1
    assert "The ownership list was not fetched: the ownership list is not JSON" in capsys.readouterr().out

    source.write_text(json.dumps(ENTITY_MAP))
    assert owners.main(["fetch"]) == 0
    assert f"Ownership list saved to {owners.list_path()}: 5 companies, 8 sites" in capsys.readouterr().out
    assert OwnerList.load().sites == LIST.sites


def test_recording_without_a_list_on_disk_works_and_says_that_the_list_was_not_consulted(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    conn = db.connect()
    add_run(conn, add_tool(conn), ["px.ads.example"])

    assert owners.main(["record", "ads.example", "Named By A Person", "its legal notice"]) == 0

    said = capsys.readouterr().out
    assert "No ownership list is on disk, so it was not checked whether the list names this site." in said
    assert "1 stored requests now have an owner; for 0 the owner is unknown" in said
    assert checks_behind(conn) == [("px.ads.example", "Named By A Person", "manual", "its legal notice", "ads.example")]
    conn.close()


def test_the_owners_command_runs_as_a_program(tmp_path):
    usage = subprocess.run([sys.executable, "-m", "canarychat.owners"], cwd=tmp_path, capture_output=True, text=True)
    label = subprocess.run([sys.executable, "-m", "canarychat.owners", "label"], cwd=tmp_path, capture_output=True, text=True)

    assert (usage.returncode, label.returncode) == (2, 1), usage.stderr + label.stderr
    assert usage.stdout.startswith("Usage:") and "the ownership list cannot be read" in label.stdout
    assert list(tmp_path.iterdir()) == []


def test_the_label_command_fills_in_the_stored_requests(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert owners.main(["label"]) == 1
    assert "the ownership list cannot be read" in capsys.readouterr().out
    assert not (tmp_path / "data").exists()

    owners.list_path().parent.mkdir(parents=True)
    owners.list_path().write_text(json.dumps(ENTITY_MAP))
    conn = db.connect()
    add_run(conn, add_tool(conn), ["px.ads.example", "tracker.invalid"])

    assert owners.main(["label"]) == 0
    assert "1 stored requests now have an owner; for 1 the owner is unknown" in capsys.readouterr().out
    assert stored(conn) == [("px.ads.example", "Example Ads Ltd"), ("tracker.invalid", None)]
    for wrong in ([], ["fetch", "extra"], ["record", "tracker.invalid", "Example Tracker Ltd"], ["withdraw", "tracker.invalid"], ["label", "x"]):
        assert owners.main(wrong) == 2
    assert "Usage:" in capsys.readouterr().out

    assert owners.main(["record", "px.ads.example", "Somebody Else", "its legal notice"]) == 1
    assert "Not recorded: the ownership list already names the owner of ads.example" in capsys.readouterr().out
    assert owners.main(["record", "tracker.invalid", "Example Tracker Ltd", ""]) == 1
    assert owners.main(["record", "www.tracker.invalid", "Example Tracker Ltd", "its legal notice"]) == 0
    said = capsys.readouterr().out
    assert "tracker.invalid is owned by Example Tracker Ltd. Source: its legal notice" in said
    assert "1 stored requests now have an owner; for 0 the owner is unknown" in said
    assert checks_behind(conn)[1] == ("tracker.invalid", "Example Tracker Ltd", "manual", "its legal notice", "tracker.invalid")

    assert owners.main(["withdraw", "tracker.invalid", "the notice names another company"]) == 0
    assert "the owner of tracker.invalid is unknown again. Reason: the notice names another company" in capsys.readouterr().out
    assert owners.main(["withdraw", "tracker.invalid", "again"]) == 1
    assert manual_check(conn, "tracker.invalid").owner is None
    conn.close()
