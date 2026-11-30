"""Host owners: names the company behind each host a captured request went to (PRD W1).

This step runs after traffic capture and changes nothing in it. It fills capture_flow.host_owner,
and only where that field is still empty. A name is given in three cases only, tried in this order:

1. The registered name of the host (capture.site_of) is listed, letter for letter, under exactly one
   company in the ownership list: the entity map of DuckDuckGo Tracker Radar.
2. The host is on the tested website's own site and the tool record names who runs the tool.
3. A person looked the owner up and recorded it, together with where it was verified. This is only
   for a site the list does not know.

In every other case the owner stays empty, which means unknown. Nothing is guessed from how a name
looks. A name under an ending that is handed out to anyone (a.github.io) is not given to the company
that runs the ending, and an IP address has no owner unless a person records one.

Every owner is stored with an owner_check record that says how it was verified: the copy of the list,
the tool record, or the person's source. A person's check is corrected by a new check that replaces
it, or taken back; the requests that were labelled from it follow (current_checks).

The list is not part of this repository. It is fetched once into data/owners/ and read from there:

    uv run python -m canarychat.owners fetch    # the only step here that uses the internet
    uv run python -m canarychat.owners label    # fills in the owners of stored requests that have none
    uv run python -m canarychat.owners record SITE "OWNER" "WHERE IT WAS VERIFIED"
    uv run python -m canarychat.owners withdraw SITE "WHY"

Tracker Radar is licensed CC BY-NC-SA 4.0: name the source, non-commercial use only.
"""

import hashlib
import json
import os
import sqlite3
import sys
import urllib.request
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple

from canarychat import db
from canarychat.capture import site_of

LIST_FILE = "tracker-radar-entity-map.json"
LIST_URL = "https://raw.githubusercontent.com/duckduckgo/tracker-radar/main/build-data/generated/entity_map.json"
LIST_NAME = "DuckDuckGo Tracker Radar entity map"


def list_path() -> Path:
    """Where the fetched list is kept: in the data folder of the project, wherever the program is started."""
    return db.data_dir() / "owners" / LIST_FILE


class OwnerListError(Exception):
    """The ownership list is missing or is not an entity map."""


class OwnerList:
    """Which company owns which site, as far as the ownership list says."""

    def __init__(self, sites: Mapping[str, str], entities: int = 0, source: str = "an ownership list given in code"):
        self.sites = dict(sites)  # registered name -> company
        self.entities = entities
        self.source = source  # stored with every owner that this list names

    @classmethod
    def parse(cls, text: str | bytes) -> "OwnerList":
        """Read an entity map: {company: {"properties": [the sites it owns], ...}, ...}."""
        try:
            entities = json.loads(text)
        except ValueError as failure:
            raise OwnerListError("the ownership list is not JSON") from failure
        if not isinstance(entities, dict) or not entities:
            raise OwnerListError("the ownership list is not an entity map")
        sites: dict[str, str] = {}
        disputed = set()
        for company, entry in entities.items():
            listed = entry.get("properties") if isinstance(entry, dict) else None
            company = _tidy(company)
            if not company or not isinstance(listed, list) or not all(isinstance(site, str) for site in listed):
                raise OwnerListError("the ownership list is not an entity map")
            if not all(map(_is_text, (company, *listed))):
                raise OwnerListError("the ownership list holds a name that is not text")
            for site in listed:
                site = site.strip().rstrip(".").lower()
                if site and sites.setdefault(site, company) != company:
                    disputed.add(site)
        # A site listed under two companies has no owner we can rely on.
        for site in disputed:
            del sites[site]
        if not sites:
            raise OwnerListError("the ownership list names no site")
        data = text.encode() if isinstance(text, str) else text
        return cls(sites, len(entities), f"{LIST_NAME}, SHA-256 {hashlib.sha256(data).hexdigest()}")

    @classmethod
    def load(cls, path: Path | None = None) -> "OwnerList":
        try:
            text = (list_path() if path is None else Path(path)).read_bytes()
        except OSError as failure:
            raise OwnerListError(f"the ownership list cannot be read: {type(failure).__name__}") from failure
        return cls.parse(text)

    def owner_of(self, host: str) -> str | None:
        """The company the list names for the site of this host; None when it names none."""
        site = site_of(host)
        return self.sites.get(site) if site else None


def _tidy(text: str) -> str:
    """A name or a source on one line, without spaces around it or runs of spaces inside it."""
    return " ".join(text.split())


def _is_text(text: str) -> bool:
    """Whether this can be stored. What a command line gives in an encoding that is not UTF-8 cannot: the
    bytes that are no text are kept in it as they came, and the database takes text only."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


_NOT_TEXT = "the {} that was given is not text in UTF-8, so it cannot be stored; nothing was recorded"


def identify(host: str, owners: OwnerList | None, website: str | None = None, operator: str | None = None) -> str | None:
    """The owner of a host, or None when it cannot be verified.

    website is the address of the tested website and operator is who runs that tool, where known.
    The list goes first, so that a tool's hosts and other hosts are named in the same way.
    """
    listed = owners.owner_of(host) if owners else None
    if listed:
        return listed
    operator = _tidy(operator or "")
    site = site_of(host)
    if operator and website and site and site == site_of(website):
        return operator
    return None


class Check(NamedTuple):
    """One owner_check record: how the owner of a site was verified."""

    id: int
    site: str
    owner: str | None  # None: an earlier check was taken back, so the owner is unknown
    method: str  # list, tool_record or manual
    source: str
    checked_at: str


_CHECK_FIELDS = "id, site, owner, method, source, checked_at"


def current_checks(conn: sqlite3.Connection, until: str | None = None) -> dict[int, Check]:
    """For every check, the check that stands in its place now: itself, or the last one that replaced it.

    With a time given, checks recorded after it are left out, so a request points to nothing
    if its owner was verified only later.
    """
    rows = conn.execute(
        f"SELECT {_CHECK_FIELDS}, replaces_id FROM owner_check WHERE checked_at <= ? ORDER BY id",
        (until or "9999-12-31T23:59:59.999Z",),
    ).fetchall()
    checks = {row["id"]: Check(*tuple(row)[:6]) for row in rows}
    replaced_by = {row["replaces_id"]: row["id"] for row in rows if row["replaces_id"] is not None}
    current = {}
    for check_id, check in checks.items():
        last, passed = check_id, {check_id}
        while last in replaced_by:
            last = replaced_by[last]
            if last in passed:
                # Checks that replace each other in a circle name no owner. Only hand-written SQL can make them.
                last = None
                break
            passed.add(last)
        current[check_id] = checks[last] if last is not None else check._replace(owner=None)
    return current


def manual_check(conn: sqlite3.Connection, site: str) -> Check | None:
    """The check a person recorded for this site that has not been replaced; its owner is None if it was taken back."""
    row = conn.execute(
        f"SELECT {_CHECK_FIELDS} FROM owner_check AS manual WHERE site = ? AND method = 'manual' "
        "AND NOT EXISTS (SELECT 1 FROM owner_check WHERE replaces_id = manual.id) ORDER BY id DESC",
        (site,),
    ).fetchone()
    return Check(*row) if row else None


def record_owner(
    conn: sqlite3.Connection,
    host: str,
    owner: str,
    source: str,
    owners: OwnerList | None = None,
    checked_at: str | None = None,
) -> int:
    """Record that a person verified who owns a site, and where. Returns the ID of the check.

    host may be a host name or a web address; the check is stored for its site (capture.site_of).
    source says where the owner was verified, such as the address of the site's legal notice.
    It is refused for a site whose owner the list already names: a person's check is for the unknown ones.
    A second check of the same site replaces the first.
    """
    site = site_of(host)
    owner, source = _tidy(owner), _tidy(source)
    if not site:
        raise ValueError("no host name was given")
    if not owner:
        raise ValueError("no owner was given")
    if not source:
        raise ValueError("an owner is recorded only with the source that verified it")
    for what, given in (("host name", site), ("owner", owner), ("source", source)):
        if not _is_text(given):
            raise ValueError(_NOT_TEXT.format(what))
    listed = owners.owner_of(site) if owners else None
    if listed:
        raise ValueError(f"the ownership list already names the owner of {site}: {listed}")
    earlier = manual_check(conn, site)
    if earlier and (earlier.owner, earlier.source) == (owner, source):
        return earlier.id
    return _add_manual(conn, site, owner, source, earlier, checked_at)


def withdraw_owner(conn: sqlite3.Connection, host: str, reason: str, checked_at: str | None = None) -> int:
    """Take back the owner a person recorded for a site, so that it is unknown again. Returns the ID of the new check."""
    site = site_of(host)
    reason = _tidy(reason)
    for what, given in (("host name", site or ""), ("reason", reason)):
        if not _is_text(given):
            raise ValueError(_NOT_TEXT.format(what))
    earlier = manual_check(conn, site) if site else None
    if not earlier or earlier.owner is None:
        raise ValueError(f"no owner recorded by a person is in place for {site or 'this host'}")
    if not reason:
        raise ValueError("a recorded owner is taken back only with a reason")
    return _add_manual(conn, site, None, reason, earlier, checked_at)


def _add_manual(conn, site, owner, source, earlier, checked_at):
    with conn:
        return conn.execute(
            "INSERT INTO owner_check (site, owner, method, source, checked_at, replaces_id) VALUES (?, ?, 'manual', ?, ?, ?)",
            (site, owner, source, checked_at or db.utc_now(), earlier.id if earlier else None),
        ).lastrowid


def _automatic_check(conn, site, owner, method, source) -> int:
    """The check that says this list or tool record names this owner; written on first use."""
    row = conn.execute(
        "SELECT id FROM owner_check WHERE site = ? AND owner = ? AND method = ? AND source = ?",
        (site, owner, method, source),
    ).fetchone()
    if row:
        return row["id"]
    return conn.execute(
        "INSERT INTO owner_check (site, owner, method, source, checked_at) VALUES (?, ?, ?, ?, ?)",
        (site, owner, method, source, db.utc_now()),
    ).lastrowid


class Labelled(NamedTuple):
    known: int  # requests that now have an owner and the check behind it
    unknown: int  # requests whose owner could not be verified and stays empty


def label_flows(conn: sqlite3.Connection, owners: OwnerList | None, run_id: int | None = None) -> Labelled:
    """Fill in the owner of stored requests that have none, for one run or for all runs.

    Each owner is stored with the check that verified it: the list, the tool record, or a person's
    check where those two know nothing. An owner that is already stored is never changed. A name
    stored without a check gets one only if the same name is found again; otherwise it stays unverified.
    """
    rows = conn.execute(
        "SELECT flow.id, flow.host, flow.host_owner, tool.id AS tool_id, tool.type, tool.address, tool.operator "
        "FROM capture_flow AS flow JOIN run ON run.id = flow.run_id JOIN tool ON tool.id = run.tool_id "
        "WHERE flow.owner_check_id IS NULL AND (? IS NULL OR flow.run_id = ?) ORDER BY flow.id",
        (run_id, run_id),
    ).fetchall()
    found: dict[tuple[int, str], tuple[str, int] | None] = {}
    updates = []
    with conn:
        for row in rows:
            key = (row["tool_id"], row["host"])
            if key not in found:
                found[key] = _verify(conn, row, owners)
            if found[key] and row["host_owner"] in (None, found[key][0]):
                updates.append((*found[key], row["id"]))
        conn.executemany(
            "UPDATE capture_flow SET host_owner = ?, owner_check_id = ? WHERE id = ? AND owner_check_id IS NULL",
            updates,
        )
    return Labelled(len(updates), len(rows) - len(updates))


def _verify(conn, row, owners) -> tuple[str, int] | None:
    """The owner of the host of one stored request and the ID of the check behind it; None when unknown."""
    site = site_of(row["host"])
    if not site:
        return None
    listed = owners.owner_of(row["host"]) if owners else None
    if listed:
        return listed, _automatic_check(conn, site, listed, "list", owners.source)
    website = row["address"] if row["type"] == "website" else None
    operator = identify(row["host"], None, website, row["operator"])
    if operator:
        source = f"the operator named in the record of tool {row['tool_id']}"
        return operator, _automatic_check(conn, site, operator, "tool_record", source)
    by_hand = manual_check(conn, site)
    if by_hand and by_hand.owner:
        return by_hand.owner, by_hand.id
    return None


def fetch(path: Path | None = None, url: str = LIST_URL, timeout: float = 60.0) -> OwnerList:
    """Download the ownership list. A download that is not an entity map leaves the list in place untouched.

    Next to the list, a small file records where it came from, when, and its SHA-256.
    """
    path = list_path() if path is None else Path(path)
    with urllib.request.urlopen(url, timeout=timeout) as response:
        data = response.read()
    owners = OwnerList.parse(data)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    about = {
        "source": url,
        "fetched_at": db.utc_now(),
        "sha256": hashlib.sha256(data).hexdigest(),
        "companies": owners.entities,
        "sites": len(owners.sites),
        "licence": "CC BY-NC-SA 4.0 (DuckDuckGo Tracker Radar)",
    }
    for target, content in ((path, data), (path.with_suffix(".about.json"), json.dumps(about, indent=2).encode() + b"\n")):
        partial = target.with_name(target.name + ".part")
        partial.write_bytes(content)
        os.replace(partial, target)
    return owners


def main(arguments: list[str]) -> int:
    try:
        return _command(arguments)
    except db.ProjectNotFound as refused:
        print(f"Nothing was done: {refused}.")
        return 1


def _command(arguments: list[str]) -> int:
    if arguments == ["fetch"]:
        try:
            owners = fetch()
        except (OwnerListError, OSError) as failure:
            print(f"The ownership list was not fetched: {failure}")
            return 1
        print(f"Ownership list saved to {list_path()}: {owners.entities} companies, {len(owners.sites)} sites")
        return 0
    command, values = (arguments[0], arguments[1:]) if arguments else ("", [])
    try:
        owners = OwnerList.load()
    except OwnerListError as failure:
        owners = None
        if command == "label":
            print(f"{failure}. Run: uv run python -m canarychat.owners fetch")
            return 1
    if (command, len(values)) not in {("label", 0), ("record", 3), ("withdraw", 2)}:
        print(
            "Usage: python -m canarychat.owners fetch\n"
            "       python -m canarychat.owners label\n"
            '       python -m canarychat.owners record SITE "OWNER" "WHERE IT WAS VERIFIED"\n'
            '       python -m canarychat.owners withdraw SITE "WHY"'
        )
        return 2
    try:
        conn = db.connect()
    except db.DatabaseRefused as refused:
        print(f"Nothing was done: {refused}.")
        return 1
    try:
        if command == "record":
            if owners is None:
                print("No ownership list is on disk, so it was not checked whether the list names this site.")
            check = record_owner(conn, values[0], values[1], values[2], owners)
            print(f"Check {check}: {site_of(values[0])} is owned by {_tidy(values[1])}. Source: {_tidy(values[2])}")
        elif command == "withdraw":
            check = withdraw_owner(conn, values[0], values[1])
            print(f"Check {check}: the owner of {site_of(values[0])} is unknown again. Reason: {_tidy(values[1])}")
        done = label_flows(conn, owners)
    except ValueError as refused:
        print(f"Not recorded: {refused}")
        return 1
    finally:
        conn.close()
    print(f"{done.known} stored requests now have an owner; for {done.unknown} the owner is unknown")
    return 0


if __name__ == "__main__":
    db.print_what_cannot_be_encoded()
    sys.exit(main(sys.argv[1:]))
