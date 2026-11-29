"""Host owners, with a made-up ownership list and made-up records. Nothing is fetched from the internet."""

import hashlib
import json
import stat

import pytest

from canarychat import db, owners
from canarychat.owners import Labelled, OwnerList, OwnerListError, fetch, identify, label_flows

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


def add_run(conn, tool, hosts, owner=None):
    with conn:
        run = conn.execute(
            "INSERT INTO run (tool_id, started_at, adapter, adapter_version) VALUES (?, ?, 'local', '1')",
            (tool, db.utc_now()),
        ).lastrowid
        conn.executemany(
            "INSERT INTO capture_flow (run_id, time, method, host, path, host_owner, raw_ref) VALUES (?, ?, 'GET', ?, '/', ?, 'flows/1')",
            [(run, db.utc_now(), host, owner) for host in hosts],
        )
    return run


def stored(conn, run=None):
    rows = conn.execute("SELECT host, host_owner FROM capture_flow WHERE ? IS NULL OR run_id = ? ORDER BY id", (run, run))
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
    run = add_run(conn, add_tool(conn), ["px.ads.example"], owner="Named By A Person")
    add_run(conn, add_tool(conn), ["px.ads.example"])

    assert label_flows(conn, LIST) == Labelled(known=1, unknown=0)
    assert label_flows(conn, OwnerList({"ads.example": "Somebody Else"})) == Labelled(known=0, unknown=0)

    assert stored(conn) == [("px.ads.example", "Named By A Person"), ("px.ads.example", "Example Ads Ltd")]
    assert stored(conn, run) == [("px.ads.example", "Named By A Person")]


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


def test_the_label_command_fills_in_the_stored_requests(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert owners.main(["label"]) == 1
    assert "the ownership list cannot be read" in capsys.readouterr().out
    assert not (tmp_path / "data").exists()

    owners.LIST_PATH.parent.mkdir(parents=True)
    owners.LIST_PATH.write_text(json.dumps(ENTITY_MAP))
    conn = db.connect()
    add_run(conn, add_tool(conn), ["px.ads.example", "tracker.invalid"])

    assert owners.main(["label"]) == 0
    assert "1 stored requests now have an owner; for 1 the owner is unknown" in capsys.readouterr().out
    assert stored(conn) == [("px.ads.example", "Example Ads Ltd"), ("tracker.invalid", None)]
    conn.close()
    assert owners.main([]) == 2 and owners.main(["fetch", "extra"]) == 2
