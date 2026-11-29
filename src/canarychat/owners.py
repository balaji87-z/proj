"""Host owners: names the company behind each host a captured request went to (PRD W1).

This step runs after traffic capture and changes nothing in it. It fills capture_flow.host_owner,
and only where that field is still empty. A name is given in two cases only:

1. The registered name of the host (capture.site_of) is listed, letter for letter, under exactly one
   company in the ownership list: the entity map of DuckDuckGo Tracker Radar.
2. The host is on the tested website's own site and the tool record names who runs the tool.

In every other case the owner stays empty, which means unknown. Nothing is guessed from how a name
looks. A name under an ending that is handed out to anyone (a.github.io) is not given to the company
that runs the ending, and an IP address has no owner here.

The list is not part of this repository. It is fetched once into data/owners/ and read from there:

    uv run python -m canarychat.owners fetch    # the only step here that uses the internet
    uv run python -m canarychat.owners label    # fills in the owners of stored requests that have none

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

OWNERS_DIR = Path("data") / "owners"
LIST_PATH = OWNERS_DIR / "tracker-radar-entity-map.json"
LIST_URL = "https://raw.githubusercontent.com/duckduckgo/tracker-radar/main/build-data/generated/entity_map.json"


class OwnerListError(Exception):
    """The ownership list is missing or is not an entity map."""


class OwnerList:
    """Which company owns which site, as far as the ownership list says."""

    def __init__(self, sites: Mapping[str, str], entities: int = 0):
        self.sites = dict(sites)  # registered name -> company
        self.entities = entities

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
            if not company.strip() or not isinstance(listed, list) or not all(isinstance(site, str) for site in listed):
                raise OwnerListError("the ownership list is not an entity map")
            for site in listed:
                site = site.strip().rstrip(".").lower()
                if sites.setdefault(site, company) != company:
                    disputed.add(site)
        # A site listed under two companies has no owner we can rely on.
        for site in disputed:
            del sites[site]
        if not sites:
            raise OwnerListError("the ownership list names no site")
        return cls(sites, len(entities))

    @classmethod
    def load(cls, path: Path = LIST_PATH) -> "OwnerList":
        try:
            text = Path(path).read_bytes()
        except OSError as failure:
            raise OwnerListError(f"the ownership list cannot be read: {type(failure).__name__}") from failure
        return cls.parse(text)

    def owner_of(self, host: str) -> str | None:
        """The company the list names for the site of this host; None when it names none."""
        site = site_of(host)
        return self.sites.get(site) if site else None


def identify(host: str, owners: OwnerList | None, website: str | None = None, operator: str | None = None) -> str | None:
    """The owner of a host, or None when it cannot be verified.

    website is the address of the tested website and operator is who runs that tool, where known.
    The list goes first, so that a tool's hosts and other hosts are named in the same way.
    """
    listed = owners.owner_of(host) if owners else None
    if listed:
        return listed
    operator = (operator or "").strip()
    site = site_of(host)
    if operator and website and site and site == site_of(website):
        return operator
    return None


class Labelled(NamedTuple):
    known: int  # requests that now have an owner
    unknown: int  # requests whose owner could not be verified and stays empty


def label_flows(conn: sqlite3.Connection, owners: OwnerList | None, run_id: int | None = None) -> Labelled:
    """Fill in the owner of stored requests that have none, for one run or for all runs.

    An owner that is already stored is never changed. Without a list, only the tool's own hosts can be named.
    """
    rows = conn.execute(
        "SELECT flow.id, flow.host, tool.id AS tool_id, tool.type, tool.address, tool.operator "
        "FROM capture_flow AS flow JOIN run ON run.id = flow.run_id JOIN tool ON tool.id = run.tool_id "
        "WHERE flow.host_owner IS NULL AND (? IS NULL OR flow.run_id = ?) ORDER BY flow.id",
        (run_id, run_id),
    ).fetchall()
    found: dict[tuple[int, str], str | None] = {}
    updates = []
    for row in rows:
        key = (row["tool_id"], row["host"])
        if key not in found:
            website = row["address"] if row["type"] == "website" else None
            found[key] = identify(row["host"], owners, website, row["operator"])
        if found[key]:
            updates.append((found[key], row["id"]))
    with conn:
        conn.executemany("UPDATE capture_flow SET host_owner = ? WHERE id = ? AND host_owner IS NULL", updates)
    return Labelled(len(updates), len(rows) - len(updates))


def fetch(path: Path = LIST_PATH, url: str = LIST_URL, timeout: float = 60.0) -> OwnerList:
    """Download the ownership list. A download that is not an entity map leaves the list in place untouched.

    Next to the list, a small file records where it came from, when, and its SHA-256.
    """
    path = Path(path)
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
    if arguments == ["fetch"]:
        try:
            owners = fetch()
        except (OwnerListError, OSError) as failure:
            print(f"The ownership list was not fetched: {failure}")
            return 1
        print(f"Ownership list saved to {LIST_PATH}: {owners.entities} companies, {len(owners.sites)} sites")
        return 0
    if arguments == ["label"]:
        try:
            owners = OwnerList.load()
        except OwnerListError as failure:
            print(f"{failure}. Run: uv run python -m canarychat.owners fetch")
            return 1
        conn = db.connect()
        done = label_flows(conn, owners)
        conn.close()
        print(f"{done.known} stored requests now have an owner; for {done.unknown} the owner is unknown")
        return 0
    print("Usage: python -m canarychat.owners fetch | label")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
