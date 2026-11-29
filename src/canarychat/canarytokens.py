"""Canarytokens setup: the seven links of release 1, made by hand and kept in one private file.

Release 1 (ROADMAP.md) needs five links for five websites, one control link that is sent to nobody,
and one self-test link that we open ourselves. A person makes them on canarytokens.org and types them
into data/canarytokens.toml. This module checks that file and stores the links as bait.

Nothing here uses the internet: no link is opened, no website is contacted and no bait is sent.
No output and no error quotes a link, so what a command prints can be shared.

    uv run python -m canarychat.canarytokens init     # writes the empty file data/canarytokens.toml
    uv run python -m canarychat.canarytokens check    # says what is still missing or wrong in it
    uv run python -m canarychat.canarytokens store    # stores the links as bait in the database

The steps for a person are in CANARYTOKENS-SETUP.md.
"""

import os
import re
import sqlite3
import stat
import sys
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from canarychat import db
from canarychat.adapters.sites import SITES
from canarychat.bait import BaitValue, store_bait
from canarychat.classifier import SELF_TEST_WAIT

SETUP_PATH = Path("data") / "canarytokens.toml"
TEMPLATE = Path(__file__).with_name("canarytokens.example.toml")
RECEIVER = "canarytokens"
# The free service gives links on this host. A self-hosted Canarytokens would be listed here.
TOKEN_HOSTS = ("canarytokens.com",)
MANAGE_HOSTS = ("canarytokens.org",)
# Release 1 tests five websites with one link each (ROADMAP.md).
TOOL_LINKS = 5
# The part of a link that Canarytokens knows it by. The words around it can be changed freely,
# so two links with the same token are the same bait.
_TOKEN = re.compile(r"[a-z0-9]{25}")
_FIELDS = {"memo", "link", "manage"}
_FILE = "the file"


@dataclass(frozen=True)
class Entry:
    """One link of the setup file."""

    name: str  # control, self_test or tool.<site>
    purpose: str  # control, self_test or tool, as in the bait table
    site: str | None  # for a tool link: the website it is for, a name from adapters.sites.SITES
    memo: str  # the reminder typed into Canarytokens; an alert quotes it
    link: str = field(repr=False)  # the bait itself
    manage: str | None = field(default=None, repr=False)  # the management page; whoever has it can switch the link off


@dataclass(frozen=True)
class Review:
    """What the setup file holds and what is wrong with it."""

    entries: tuple[Entry, ...]  # the entries that have a usable link
    problems: dict[str, tuple[str, ...]]  # per entry name, or "the file"; empty when the setup is ready
    names: tuple[str, ...] = ()  # every entry the file should hold, in the order they are shown
    memos: dict[str, str] = field(default_factory=dict)

    @property
    def ready(self) -> bool:
        return not self.problems


class SetupError(Exception):
    """The setup file is missing, unsafe or not complete. The message never quotes a link."""

    def __init__(self, problems: Iterable[str]):
        self.problems = list(problems)
        super().__init__("; ".join(self.problems))


def init(path: Path = SETUP_PATH) -> Path:
    """Write the setup file with no links in it, readable by its owner only. An existing file is never replaced."""
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        file.write(TEMPLATE.read_text())
    return path


def review(path: Path = SETUP_PATH, hosts: Iterable[str] | None = None) -> Review:
    """Read the setup file and list everything that keeps it from being used.

    hosts are the hosts a link may be on; by default those of the free Canarytokens service.
    """
    path = Path(path)
    try:
        mode = path.stat().st_mode
    except OSError:
        return _unusable("it does not exist; write it with: uv run python -m canarychat.canarytokens init")
    if not stat.S_ISREG(mode):
        return _unusable("it is not a plain file")
    if stat.S_IMODE(mode) & 0o077:
        # Checked before reading: a file that others can read may already have been read.
        return _unusable(f"other users of this computer can read it; make it private with: chmod 600 {path}")
    try:
        tables = tomllib.loads(path.read_text())
    except (OSError, UnicodeDecodeError):
        return _unusable("it cannot be read as text")
    except tomllib.TOMLDecodeError as failure:
        # Only the place is given: the message of the parser could quote what it found there.
        place = re.search(r"at line \d+, column \d+", str(failure))
        return _unusable(f"it is not valid TOML {place.group(0) if place else ''}".strip())

    hosts = tuple(hosts or TOKEN_HOSTS)
    problems: dict[str, list[str]] = {}
    unknown = sorted(set(tables) - {"control", "self_test", "tool"})
    if unknown:
        problems.setdefault(_FILE, []).append(f"unknown entry: {', '.join(unknown)}")
    tools = tables.get("tool", {})
    if not isinstance(tools, dict):
        problems.setdefault(_FILE, []).append("tool must hold one table per website, such as [tool.deepai]")
        tools = {}
    found = {"control": tables.get("control"), "self_test": tables.get("self_test")}
    found |= {f"tool.{site}": table for site, table in tools.items()}
    if len(tools) != TOOL_LINKS:
        problems.setdefault(_FILE, []).append(f"{TOOL_LINKS} website links are needed, and the file has {len(tools)}")

    entries, tokens, memos = [], {}, {}
    for name, table in found.items():
        purpose, _, site = name.partition(".")
        wrong = []
        if site and site not in SITES:
            wrong.append(f"no website adapter has this name; the names are: {', '.join(SITES)}")
        if not isinstance(table, dict):
            wrong.append("the entry is missing")
            problems[name] = wrong
            continue
        if set(table) - _FIELDS:
            wrong.append(f"unknown field: {', '.join(sorted(set(table) - _FIELDS))}")
        memo, link, manage = (table.get(key, "") for key in ("memo", "link", "manage"))
        if not isinstance(memo, str) or not memo.strip():
            wrong.append("it has no memo")
        else:
            memos[name] = " ".join(memo.split())
        token, link_problem = _token_of(link, hosts)
        if link_problem:
            wrong.append(link_problem)
        manage_problem = _manage_problem(manage, link)
        if manage_problem:
            wrong.append(manage_problem)
        if token:
            tokens.setdefault(token, []).append(name)
        if wrong:
            problems[name] = wrong
        else:
            entries.append(Entry(name, purpose, site or None, memos[name], link, manage or None))

    for shared, what in ((tokens, "link"), (_by_value(memos), "memo")):
        for names in shared.values():
            for name in names if len(names) > 1 else ():
                others = ", ".join(other for other in names if other != name)
                problems.setdefault(name, []).append(f"it has the same {what} as {others}; every entry needs its own")
    usable = tuple(entry for entry in entries if entry.name not in problems)
    return Review(usable, {name: tuple(texts) for name, texts in problems.items()}, tuple(found), memos)


def load(path: Path = SETUP_PATH, hosts: Iterable[str] | None = None) -> tuple[Entry, ...]:
    """The seven links of a setup file that is complete; SetupError otherwise."""
    checked = review(path, hosts)
    if not checked.ready:
        raise SetupError(f"{name}: {text}" for name, texts in checked.problems.items() for text in texts)
    return checked.entries


def _unusable(why: str) -> Review:
    return Review((), {_FILE: (why,)})


def _by_value(memos: dict[str, str]) -> dict[str, list[str]]:
    names: dict[str, list[str]] = {}
    for name, memo in memos.items():
        names.setdefault(memo.casefold(), []).append(name)
    return names


def _token_of(link, hosts) -> tuple[str | None, str | None]:
    """The token inside a link, or what is wrong with the link. The problem never quotes the link."""
    if not isinstance(link, str) or not link:
        return None, "it has no link yet"
    if link != link.strip() or any(letter.isspace() or not letter.isprintable() for letter in link):
        return None, "its link has a space or a line break in it"
    try:
        parts = urlsplit(link)
        host, port = parts.hostname, parts.port
    except ValueError:
        return None, "its link is not a web address"
    if parts.scheme not in ("http", "https"):
        return None, "its link does not start with http:// or https://"
    if host not in hosts or port is not None or parts.username is not None or parts.password is not None:
        return None, f"its link is not on {' or '.join(hosts)}, so it is not a Canarytokens link"
    tokens = [part for part in parts.path.split("/") if _TOKEN.fullmatch(part)]
    if len(tokens) != 1:
        return None, "its link does not hold exactly one Canarytokens token (25 small letters and digits between two /)"
    return tokens[0], None


def _manage_problem(manage, link) -> str | None:
    if manage in ("", None):
        return None
    if not isinstance(manage, str) or any(letter.isspace() or not letter.isprintable() for letter in manage):
        return "its management address has a space or a line break in it"
    try:
        parts = urlsplit(manage)
        host = parts.hostname
    except ValueError:
        return "its management address is not a web address"
    if parts.scheme != "https" or host not in MANAGE_HOSTS:
        return f"its management address is not an https:// address on {' or '.join(MANAGE_HOSTS)}"
    if manage == link:
        return "its management address is the link itself"
    return None


@dataclass(frozen=True)
class Stored:
    new: tuple[str, ...]  # the entries stored now
    already: tuple[str, ...]  # the entries that were in the database before
    bait_ids: dict[str, int]  # entry name -> bait ID


def store(conn: sqlite3.Connection, entries: Iterable[Entry], created_at: str | None = None) -> Stored:
    """Store each link as one bait and say which were new. A link that is already stored is left as it is.

    The control link goes in first, so that control bait exists before any bait for a tool, and the
    self-test link last, because its 45 minutes start when it is stored.
    Nothing is stored if one of the links is already in the database as something else.
    """
    order = {"control": 0, "tool": 1, "self_test": 2}
    entries = sorted(entries, key=lambda entry: order[entry.purpose])
    known = {}
    for entry in entries:
        row = conn.execute(
            "SELECT bait.id, bait.purpose, bait_value.kind, bait_value.receiver FROM bait_value "
            "JOIN bait ON bait.id = bait_value.bait_id WHERE bait_value.value = ?",
            (entry.link,),
        ).fetchone()
        if row and (row["purpose"], row["kind"], row["receiver"]) != (entry.purpose, "link", RECEIVER):
            raise SetupError([f"{entry.name}: its link is already in the database as other bait ({row['purpose']})"])
        if row:
            known[entry.name] = row["id"]
    bait_ids = {}
    for entry in entries:
        bait_ids[entry.name] = known.get(entry.name) or store_bait(
            conn, entry.purpose, [BaitValue("link", entry.link, RECEIVER)], created_at=created_at
        )
    return Stored(
        tuple(entry.name for entry in entries if entry.name not in known),
        tuple(entry.name for entry in entries if entry.name in known),
        bait_ids,
    )


def self_test_note(conn: sqlite3.Connection, bait_id: int, now: str | None = None) -> str:
    """What a person has to do about the self-test link now."""
    made_at = conn.execute("SELECT created_at FROM bait WHERE id = ?", (bait_id,)).fetchone()["created_at"]
    alarms = conn.execute(
        "SELECT count(*) FROM canary_event JOIN bait_value ON bait_value.id = canary_event.bait_value_id "
        "WHERE bait_value.bait_id = ? AND canary_event.class = 'self_test'",
        (bait_id,),
    ).fetchone()[0]
    if alarms:
        return "Self-test: its alarm is recorded. Nothing to do."
    until = db.utc_text(datetime.fromisoformat(made_at) + SELF_TEST_WAIT)
    if (now or db.utc_now()) <= until:
        return (
            f"Self-test: open the self-test link yourself, once, before {until} (UTC), "
            "then wait for the alert email (CANARYTOKENS-SETUP.md step 6)."
        )
    return (
        f"Self-test: its time ended at {until} (UTC), so opening it now would not count as ours. Make a new "
        "self-test link, put it in the file in place of the old one, and run store again."
    )


def _print_review(checked: Review, path: Path) -> None:
    print(f"Canarytokens setup file: {path}")
    for text in checked.problems.get(_FILE, ()):
        print(f"  The file: {text}")
    width = max((len(name) for name in checked.names), default=0)
    for name in checked.names:
        state = "; ".join(checked.problems.get(name, ())) or "ready"
        print(f"  {name:<{width}}  {checked.memos.get(name, ''):<16}  {state}")


def main(arguments: list[str]) -> int:
    if arguments == ["init"]:
        try:
            path = init()
        except FileExistsError:
            print(f"{SETUP_PATH} is already there and was not changed.")
            return 1
        print(f"Written: {path}, with no links in it, readable by you only. Next: CANARYTOKENS-SETUP.md.")
        return 0
    if arguments not in (["check"], ["store"]):
        print(
            "Usage: python -m canarychat.canarytokens init\n"
            "       python -m canarychat.canarytokens check\n"
            "       python -m canarychat.canarytokens store"
        )
        return 2

    checked = review()
    _print_review(checked, SETUP_PATH)
    if not checked.ready:
        count = sum(len(texts) for texts in checked.problems.values())
        print(f"Not ready: {count} thing(s) to put right. Nothing was stored and nothing was sent.")
        return 1
    if arguments == ["check"]:
        print(f"Ready: {TOOL_LINKS} website links, 1 control link and 1 self-test link. Nothing was stored and nothing was sent.")
        return 0

    conn = db.connect()
    try:
        done = store(conn, checked.entries)
        note = self_test_note(conn, done.bait_ids["self_test"])
    except SetupError as refused:
        print(f"Not stored: {refused}")
        return 1
    finally:
        conn.close()
    print(f"Stored as bait: {', '.join(done.new) or 'nothing new'}.")
    if done.already:
        print(f"Already stored before: {', '.join(done.already)}.")
    print(note)
    print("Nothing was sent. The control link must never be opened or sent to anyone.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
