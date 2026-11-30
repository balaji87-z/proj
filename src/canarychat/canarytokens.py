"""Canarytokens setup: the seven links of release 1, made by hand and kept in one private file.

Release 1 (ROADMAP.md) needs five links for five websites, one control link that is sent to nobody,
and one self-test link that we open ourselves. A person makes them on canarytokens.org and types them
into data/canarytokens.toml. This module checks that file and stores the links as bait.
When the person has opened the self-test link, Canarytokens sends an alert email. Saved as a file,
that email is read here, matched to the stored self-test link by its token, and recorded as the
self-test alarm. An alert for the control link is recorded as a control alarm, and with it the
safety stop: from then on no bait is sent from this database. An alert for a website link is recorded
as an access to that bait, with no class: whether it says anything about the website is not judged here.
A self-test alarm allows bait to be sent on its own day only: the same day as the sending, both in UTC
and by the clock of this computer (same_day, self_test_blocker).

Nothing here uses the internet: no link is opened, no website is contacted and no bait is sent.
No output and no error quotes a link, a token or an address, so what a command prints can be shared.

    uv run python -m canarychat.canarytokens init     # writes the empty file data/canarytokens.toml
    uv run python -m canarychat.canarytokens check    # says what is still missing or wrong in it
    uv run python -m canarychat.canarytokens store    # stores the links as bait in the database
    uv run python -m canarychat.canarytokens self-test FILE   # records the saved alert email of the self-test
    uv run python -m canarychat.canarytokens alert FILE       # the same command: any saved alert email, also one for the control link or a website link

The steps for a person are in CANARYTOKENS-SETUP.md.
"""

import email
import email.policy
import ipaddress
import os
import re
import sqlite3
import stat
import sys
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

from canarychat import db
from canarychat.adapters.sites import SITES
from canarychat.bait import BaitValue, store_bait
from canarychat.classifier import SELF_TEST_WAIT, control_status, safety_stops, unrecorded_isolation_faults
from canarychat.receivers import Alert, record_event, self_test_status

SETUP_FILE = "canarytokens.toml"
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
# What the check may print of the file: a short name, or a short reminder. A link pasted into the wrong
# place is longer than a name, and it has a token or the marks of a web address in it.
_NAME = re.compile(r"[A-Za-z0-9_-]{1,24}")
_MEMO_LENGTH = 60
_LINK_SIGNS = re.compile(r"[a-z0-9]{25}|://|canarytokens|www\.", re.IGNORECASE)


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


def setup_path() -> Path:
    """Where the setup file is kept: in the data folder of the project, wherever the program is started."""
    return db.data_dir() / SETUP_FILE


def init(path: Path | None = None) -> Path:
    """Write the setup file with no links in it, readable by its owner only. An existing file is never replaced."""
    path = setup_path() if path is None else Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # The file is UTF-8, as TOML always is, whatever encoding the system is set to.
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
        file.write(TEMPLATE.read_text(encoding="utf-8"))
    return path


def review(path: Path | None = None, hosts: Iterable[str] | None = None) -> Review:
    """Read the setup file and list everything that keeps it from being used.

    hosts are the hosts a link may be on; by default those of the free Canarytokens service.
    """
    path = setup_path() if path is None else Path(path)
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
        tables = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return _unusable("it cannot be read as text")
    except tomllib.TOMLDecodeError as failure:
        # Only the place is given: the message of the parser could quote what it found there.
        place = re.search(r"at line \d+, column \d+", str(failure))
        return _unusable(f"it is not valid TOML {place.group(0) if place else ''}".strip())

    hosts = tuple(hosts or TOKEN_HOSTS)
    problems: dict[str, list[str]] = {}
    unknown = set(tables) - {"control", "self_test", "tool"}
    if unknown:
        problems.setdefault(_FILE, []).append(f"unknown entry: {_shown(unknown)}")
    tools = tables.get("tool", {})
    if not isinstance(tools, dict):
        problems.setdefault(_FILE, []).append("tool must hold one table per website, such as [tool.deepai]")
        tools = {}
    found = {"control": tables.get("control"), "self_test": tables.get("self_test")}
    found |= {f"tool.{site}": table for site, table in tools.items() if _NAME.fullmatch(site)}
    if len(found) != len(tools) + 2:
        odd = [site for site in tools if not _NAME.fullmatch(site)]
        problems.setdefault(_FILE, []).append(f"under tool, where the name of a website belongs, there is {_shown(odd)}")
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
            wrong.append(f"unknown field: {_shown(set(table) - _FIELDS)}")
        memo, link, manage = (table.get(key, "") for key in ("memo", "link", "manage"))
        if not isinstance(memo, str) or not memo.strip():
            wrong.append("it has no memo")
        elif len(memo) > _MEMO_LENGTH or _LINK_SIGNS.search(memo) or not memo.isprintable():
            # The memo is printed by this check and quoted by every alert, so a link must never be in its place.
            wrong.append(
                "its memo is not shown: it looks like a link or a token, or it is longer than "
                f"{_MEMO_LENGTH} letters. A memo is the short reminder, such as cc-r1-control"
            )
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


def load(path: Path | None = None, hosts: Iterable[str] | None = None) -> tuple[Entry, ...]:
    """The seven links of a setup file that is complete; SetupError otherwise."""
    checked = review(path, hosts)
    if not checked.ready:
        raise SetupError(f"{name}: {text}" for name, texts in checked.problems.items() for text in texts)
    return checked.entries


def _unusable(why: str) -> Review:
    return Review((), {_FILE: (why,)})


def _shown(names: Iterable[str]) -> str:
    """Names from the file as they may be printed: one that does not look like a name is only counted."""
    names = sorted(names)
    plain = [name for name in names if _NAME.fullmatch(name)]
    hidden = len(names) - len(plain)
    return ", ".join(plain + ([f"{hidden} with a name that is not shown, because it does not look like a name"] if hidden else []))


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
    Nothing is stored if one of the links is already in the database as something else, or if its token
    is: the token is the bait, so the same token inside other words would be one bait stored twice.
    """
    order = {"control": 0, "tool": 1, "self_test": 2}
    entries = sorted(entries, key=lambda entry: order[entry.purpose])
    known = {}
    for entry in entries:
        token = token_of(entry.link)
        earlier = _stored_link(conn, token) if token else None
        if earlier and earlier["value"] != entry.link:
            raise SetupError([(
                f"{entry.name}: the token of its link is already in the database inside another link "
                f"(stored as {earlier['purpose']} bait). A token is one bait, whatever the words around it; "
                "paste the link exactly as it was stored, or make a new one"
            )])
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
            "then save the alert email and record it (CANARYTOKENS-SETUP.md step 5)."
        )
    return (
        f"Self-test: its time ended at {until} (UTC), so opening it now would not count as ours. Make a new "
        "self-test link, put it in the file in place of the old one, and run store again."
    )


ALERT_MAX_BYTES = 2_000_000
# An alert gives its time to the minute, so an access can read up to a minute early.
# The rest is for a clock at Canarytokens that differs a little from ours.
ALERT_CLOCK_SLACK = timedelta(minutes=2)
_DATE = re.compile(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})")
_TIME = re.compile(r"(\d{1,2}):(\d{2})(?::\d{2})?(?!\d)")
_HALF_DAY = re.compile(r"\s*([ap])\.?m\b\.?", re.IGNORECASE)
_OFFSET = re.compile(r"(?:UTC|GMT)?\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?", re.IGNORECASE)
# A saved email has some of these; the text of an alert copied out of a mail program has none.
_MAIL_HEADERS = ("Received", "MIME-Version", "Message-ID", "From", "To")
# The labels an alert puts above its values. A label with nothing under it is followed by the next label.
_LABELS = {"reminder", "source ip", "date", "time", "identity", "user agent", "location", "referer", "canarytoken id", "alert history", "manage alert"}


class AlertError(Exception):
    """An alert that cannot be read or does not belong to the self-test bait.

    The message never quotes the token, the link or an address from the alert.
    """


@dataclass(frozen=True)
class AlertMail:
    """What a Canarytokens alert email says about one access."""

    token: str = field(repr=False)  # which link was opened
    memo: str  # the reminder that was typed in when the link was made
    occurred_at: str  # UTC in the stored form; the alert gives the minute, so the seconds are zero
    source_ip: str | None = field(default=None, repr=False)
    client: str | None = None  # the user agent


@dataclass(frozen=True)
class Recorded:
    event_id: int
    new: bool  # False: this alert was recorded before, and nothing was added
    counted: bool  # True: it is the self-test alarm. False: it came too late to be ours
    bait_id: int
    occurred_at: str
    stored_at: str  # when the self-test link was stored; its 45 minutes count from then


class _Text(HTMLParser):
    """The text of an HTML email, one piece per line."""

    def __init__(self):
        super().__init__()
        self.pieces: list[str] = []
        self._skipped = 0

    def handle_starttag(self, tag, attributes):
        self._skipped += tag in ("style", "script", "title")

    def handle_endtag(self, tag):
        self._skipped -= tag in ("style", "script", "title") and self._skipped > 0

    def handle_data(self, data):
        if not self._skipped:
            self.pieces.append(data)


def _lines(text: str, html: bool) -> list[str]:
    if html:
        parser = _Text()
        parser.feed(text)
        parser.close()
        text = "\n".join(parser.pieces)
    return [line.strip() for line in text.splitlines() if line.strip()]


def _bodies(data: bytes) -> list[list[str]]:
    """The lines of each readable text in an alert: the parts of a saved email, or a text copied out of one."""
    text = data.decode("utf-8", errors="replace")
    try:
        message = email.message_from_bytes(data, policy=email.policy.default)
        is_mail = any(message[name] for name in _MAIL_HEADERS)
    except Exception:
        is_mail = False
    if not is_mail:
        return [_lines(text, html="<html" in text.lower() or "<td" in text.lower())]
    bodies = []
    for kind in ("plain", "html"):
        for part in message.walk():
            if part.get_content_type() == f"text/{kind}" and not part.is_attachment():
                try:
                    bodies.append(_lines(part.get_content(), html=kind == "html"))
                except Exception:
                    continue
    return bodies


def _one(lines: list[str], label: str, name: str, needed: bool = True) -> str | None:
    """The one value an alert gives under a label, on the same line or on the line below."""
    values = set()
    for index, line in enumerate(lines):
        head, colon, rest = line.partition(":")
        if head.strip().casefold() != label:
            continue
        if colon and rest.strip():
            values.add(rest.strip())
        elif index + 1 < len(lines) and lines[index + 1].rstrip(":").strip().casefold() not in _LABELS:
            values.add(lines[index + 1])
    if len(values) > 1:
        raise AlertError(f"the alert gives more than one {name}")
    if not values and needed:
        raise AlertError(f"the alert gives no {name}")
    return values.pop() if values else None


def _read_body(lines: list[str]) -> AlertMail:
    token = _one(lines, "canarytoken id", "Canarytoken ID")
    if not _TOKEN.fullmatch(token):
        raise AlertError("the Canarytoken ID in the alert is not a token (25 small letters and digits)")
    memo = " ".join(_one(lines, "reminder", "reminder").split())
    when = _alert_time(_one(lines, "date", "date"), _one(lines, "time", "time"))
    source_ip = _one(lines, "source ip", "source address", needed=False)
    try:
        source_ip = str(ipaddress.ip_address(source_ip)) if source_ip else None
    except ValueError:
        source_ip = None
    client = _one(lines, "user agent", "user agent", needed=False)
    return AlertMail(token, memo, db.utc_text(when), source_ip, " ".join(client.split())[:500] if client else None)


def _alert_time(date_text: str, time_text: str) -> datetime:
    """The moment an alert names, to the minute. Its day decides whether a self-test still counts, so nothing is guessed.

    Canarytokens gives the time in UTC, and a time with no zone, or with UTC, GMT or Z, is read as that.
    A time with an offset such as +05:30 is moved to UTC, which can move it to another day. A time with
    AM or PM is read by the 12-hour clock. A zone given by a name such as IST or PST is refused: such
    names stand for more than one zone.
    """
    unreadable = AlertError("the date and time in the alert cannot be read")
    day, minute = _DATE.search(date_text), _TIME.search(time_text)
    if not day or not minute:
        raise unreadable
    hour, rest = int(minute.group(1)), time_text[minute.end():]
    half_day = _HALF_DAY.match(rest)
    if half_day:
        if not 1 <= hour <= 12:
            raise unreadable
        hour = hour % 12 + (12 if half_day.group(1).lower() == "p" else 0)
        rest = rest[half_day.end():]
    zone = rest.strip().strip("()").strip()
    offset = _OFFSET.fullmatch(zone)
    if zone.upper() in ("", "UTC", "GMT", "Z"):
        ahead = timedelta(0)
    elif offset and int(offset.group(2)) <= 14 and int(offset.group(3) or 0) <= 59:
        ahead = timedelta(hours=int(offset.group(2)), minutes=int(offset.group(3) or 0)) * (1 if offset.group(1) == "+" else -1)
    else:
        raise AlertError(
            "the time in the alert names a time zone that is neither UTC nor an offset such as +05:30, "
            "so its day cannot be told"
        )
    try:
        return datetime(*map(int, day.groups()), hour, int(minute.group(2)), tzinfo=timezone(ahead))
    except ValueError:
        raise unreadable from None


def read_alert(data: bytes) -> AlertMail:
    """Read a Canarytokens alert: a saved email (.eml), or the text of the alert copied into a file.

    The alert must name exactly one token, one reminder, one date and one time. Nothing is guessed.
    """
    if not data.strip():
        raise AlertError("the file is empty")
    failure = AlertError("the file holds no text that can be read")
    for lines in _bodies(data):
        try:
            return _read_body(lines)
        except AlertError as unreadable:
            failure = unreadable
    raise failure


def _stored_link(conn: sqlite3.Connection, token: str) -> sqlite3.Row | None:
    """The stored Canarytokens link that holds this token."""
    rows = conn.execute(
        "SELECT bait_value.id, bait_value.value, bait.id AS bait_id, bait.purpose, bait.created_at "
        "FROM bait_value JOIN bait ON bait.id = bait_value.bait_id "
        "WHERE bait_value.kind = 'link' AND bait_value.receiver = ? ORDER BY bait_value.id",
        (RECEIVER,),
    )
    for row in rows:
        if token in urlsplit(row["value"]).path.split("/"):
            return row
    return None


def record_self_test(
    conn: sqlite3.Connection, data: bytes, entries: Iterable[Entry], now: str | None = None
) -> Recorded:
    """Record the alert email of the self-test as a canary event on the self-test bait it belongs to.

    data is the saved alert and entries are the links of the setup file. The alert is matched by its token
    to a link in the database, and it is refused (AlertError) unless all of this holds: the link is stored as
    self-test bait; the setup file holds the same link as its self-test entry; the reminder in the alert is
    the memo of that entry; and the time is neither before the link was stored nor after now.
    The same alert given again, also when it was saved in another form, adds nothing.
    An alert from more than 45 minutes after the link was stored is recorded, because something did open
    the link, but it gets no class and is not the self-test (EVIDENCE-RULES.md section 2).
    """
    now = now or db.utc_now()
    mail = read_alert(data)
    stored = _stored_link(conn, mail.token)
    if stored is None:
        raise AlertError("unknown alert: its token belongs to no Canarytokens link in the database")
    if stored["purpose"] == "control":
        raise AlertError(
            "this alert is for the CONTROL link, not the self-test link, so it was not recorded as a self-test. "
            "The alert command records it as a control alarm. The control link is sent to nobody, "
            "so keep the email and stop: send and publish nothing (EVIDENCE-RULES.md section 4, check 2)"
        )
    if stored["purpose"] != "self_test":
        raise AlertError(
            "this alert is for a website link, not the self-test link. It was not recorded here. "
            "Keep the email: it is the raw record of that access"
        )
    entry = next((entry for entry in entries if entry.link == stored["value"]), None)
    if entry is None or entry.purpose != "self_test":
        raise AlertError("the setup file does not hold this link as its self-test link, so the alert cannot be checked against it")
    if mail.memo.casefold() != " ".join(entry.memo.split()).casefold():
        raise AlertError("the reminder in the alert is not the memo of the self-test entry in the setup file")
    if datetime.fromisoformat(mail.occurred_at) < datetime.fromisoformat(stored["created_at"]) - ALERT_CLOCK_SLACK:
        raise AlertError(
            f"the alert is from {mail.occurred_at}, before this self-test link was stored ({stored['created_at']}), "
            "so it is not the self-test of this bait"
        )
    if datetime.fromisoformat(mail.occurred_at) > datetime.fromisoformat(now) + ALERT_CLOCK_SLACK:
        raise AlertError(f"the alert is from {mail.occurred_at}, which has not come yet")

    same = conn.execute(
        "SELECT id, class FROM canary_event WHERE bait_value_id = ? AND occurred_at = ? AND kind = 'link_open' "
        "AND source_ip IS ? AND client IS ? ORDER BY id",
        (stored["id"], mail.occurred_at, mail.source_ip, mail.client),
    ).fetchone()
    if same:
        return Recorded(same["id"], False, same["class"] == "self_test", stored["bait_id"], mail.occurred_at, stored["created_at"])
    event_id = record_event(
        conn,
        Alert(
            stored["value"], "link_open", mail.occurred_at, data.decode("utf-8", errors="replace"),
            source_ip=mail.source_ip, client=mail.client, detail=f"Canarytokens alert email, reminder {mail.memo}",
        ),
        learned_at=now,
    )
    counted = conn.execute("SELECT class FROM canary_event WHERE id = ?", (event_id,)).fetchone()["class"] == "self_test"
    return Recorded(event_id, True, counted, stored["bait_id"], mail.occurred_at, stored["created_at"])


@dataclass(frozen=True)
class ControlAlarm:
    """An alert for the control link, recorded. With it the safety stop is on record."""

    event_id: int
    new: bool  # False: this alert was recorded before, and nothing was added
    stop_id: int  # the safety_stop record that this access caused
    bait_id: int
    occurred_at: str
    read: bool  # False: only the token of the control link was found; the time is when the alert was recorded


def _control_link_in(conn: sqlite3.Connection, data: bytes) -> sqlite3.Row | None:
    """The stored control link whose token is anywhere in an alert, read or not."""
    texts = [data.decode("utf-8", errors="replace"), *("\n".join(lines) for lines in _bodies(data))]
    rows = conn.execute(
        "SELECT bait_value.id, bait_value.value, bait.id AS bait_id, bait.purpose, bait.created_at "
        "FROM bait_value JOIN bait ON bait.id = bait_value.bait_id "
        "WHERE bait.purpose = 'control' AND bait_value.kind = 'link' AND bait_value.receiver = ? ORDER BY bait_value.id",
        (RECEIVER,),
    )
    for row in rows:
        marks = [mark for mark in (row["value"], token_of(row["value"])) if mark]
        if any(mark in text for mark in marks for text in texts):
            return row
    return None


def _record_control_alarm(conn: sqlite3.Connection, stored: sqlite3.Row, data: bytes, mail: AlertMail | None, now: str) -> ControlAlarm:
    """Record an access to the control link. Nothing about the alert can make this be refused:
    whatever its reminder and its time say, something has the control link, and that ends the sending.
    """
    raw = data.decode("utf-8", errors="replace")
    if mail:
        same = conn.execute(
            "SELECT id FROM canary_event WHERE bait_value_id = ? AND occurred_at = ? AND kind = 'link_open' "
            "AND source_ip IS ? AND client IS ? ORDER BY id",
            (stored["id"], mail.occurred_at, mail.source_ip, mail.client),
        ).fetchone()
        alert = Alert(
            stored["value"], "link_open", mail.occurred_at, raw, source_ip=mail.source_ip, client=mail.client,
            detail=f"Canarytokens alert email, reminder {mail.memo}",
        )
    else:
        same = conn.execute(
            "SELECT id FROM canary_event WHERE bait_value_id = ? AND kind = 'link_open' AND raw = ? ORDER BY id",
            (stored["id"], raw),
        ).fetchone()
        alert = Alert(
            stored["value"], "link_open", now, raw,
            detail="Canarytokens alert that could not be read in full; the time is when it was recorded",
        )
    event_id = same["id"] if same else record_event(conn, alert, learned_at=now)
    occurred_at = conn.execute("SELECT occurred_at FROM canary_event WHERE id = ?", (event_id,)).fetchone()[0]
    # The database writes the stop itself, in the same step as the event (db.py).
    stop_id = conn.execute("SELECT id FROM safety_stop WHERE canary_event_id = ?", (event_id,)).fetchone()["id"]
    return ControlAlarm(event_id, same is None, stop_id, stored["bait_id"], occurred_at, mail is not None)


@dataclass(frozen=True)
class SiteAccess:
    """An alert for a website link, recorded as an access to that bait. It is given no class here."""

    event_id: int
    new: bool  # False: this alert was recorded before, and nothing was added
    bait_id: int
    occurred_at: str
    entry: str | None  # the entry of the setup file that holds the link; None: no usable file holds it for a website
    memo_differs: bool  # the reminder in the alert is not the memo of that entry
    run_id: int | None  # the run whose message carried the link; None: the link went into no message
    tool: str | None  # the tool of that run
    sent_at: str | None  # when that message was stored, which is just before it was typed

    @property
    def before_it_was_sent(self) -> bool:
        """The access is from before the message was stored, so the website cannot have caused it."""
        return self.sent_at is not None and (
            datetime.fromisoformat(self.occurred_at) < datetime.fromisoformat(self.sent_at) - ALERT_CLOCK_SLACK
        )


def _record_site_access(
    conn: sqlite3.Connection, stored: sqlite3.Row, data: bytes, mail: AlertMail, entries: Iterable[Entry], now: str
) -> SiteAccess:
    """Record an access to a website link as an event with no class.

    The token names the link, so neither the reminder nor the setup file keeps the access off the record:
    a link whose reminder was mistyped when it was made, or whose entry was replaced since, was opened
    all the same. An access from before the link was stored or sent is recorded too. It does not point at
    the website, and it is what keeps that link from being given out (site_bait). Only a time that has
    not come yet is refused: such an alert can be recorded once its time has come.
    """
    if datetime.fromisoformat(mail.occurred_at) > datetime.fromisoformat(now) + ALERT_CLOCK_SLACK:
        raise AlertError(f"the alert is from {mail.occurred_at}, which has not come yet")
    entry = next((entry for entry in entries if entry.link == stored["value"] and entry.purpose == "tool"), None)
    memo_differs = entry is not None and mail.memo.casefold() != " ".join(entry.memo.split()).casefold()
    same = conn.execute(
        "SELECT id FROM canary_event WHERE bait_value_id = ? AND occurred_at = ? AND kind = 'link_open' "
        "AND source_ip IS ? AND client IS ? ORDER BY id",
        (stored["id"], mail.occurred_at, mail.source_ip, mail.client),
    ).fetchone()
    event_id = same["id"] if same else record_event(
        conn,
        Alert(
            stored["value"], "link_open", mail.occurred_at, data.decode("utf-8", errors="replace"),
            source_ip=mail.source_ip, client=mail.client, detail=f"Canarytokens alert email, reminder {mail.memo}",
        ),
        learned_at=now,
    )
    sent = conn.execute(
        "SELECT message.run_id, message.sent_at, tool.name AS tool FROM message "
        "JOIN run ON run.id = message.run_id JOIN tool ON tool.id = run.tool_id WHERE message.bait_id = ?",
        (stored["bait_id"],),
    ).fetchone()
    return SiteAccess(
        event_id, same is None, stored["bait_id"], mail.occurred_at, entry.name if entry else None, memo_differs,
        *((sent["run_id"], sent["tool"], sent["sent_at"]) if sent else (None, None, None)),
    )


def record_alert(
    conn: sqlite3.Connection, data: bytes, entries: Iterable[Entry], now: str | None = None,
    setup_problem: str | None = None,
) -> Recorded | ControlAlarm | SiteAccess:
    """Record a saved alert: the self-test alarm, an access to the control link, or an access to a website link.

    An alert for the control link is always recorded, as a control alarm, and the database then holds the
    safety stop. It needs no setup file, and it is recorded even when only the token of the control link
    can be found in it. An alert for a website link is recorded as an access to that bait
    (_record_site_access); it needs no setup file either, but it must be read in full. Every other alert
    goes the way of record_self_test(), with all its checks; setup_problem says why the setup file cannot
    be used for them, if it cannot.
    """
    now = now or db.utc_now()
    try:
        mail = read_alert(data)
    except AlertError:
        control = _control_link_in(conn, data)
        if control is None:
            raise
        return _record_control_alarm(conn, control, data, None, now)
    stored = _stored_link(conn, mail.token)
    if stored is not None and stored["purpose"] == "control":
        return _record_control_alarm(conn, stored, data, mail, now)
    if stored is not None and stored["purpose"] == "tool":
        return _record_site_access(conn, stored, data, mail, () if setup_problem else entries, now)
    if setup_problem:
        raise AlertError(setup_problem)
    return record_self_test(conn, data, entries, now)


def read_private_file(path: Path, limit: int = ALERT_MAX_BYTES) -> bytes:
    """The content of a saved alert, refused unless it is a plain file of a sane size that only its owner can read."""
    path = Path(path)
    try:
        status = path.stat()
    except OSError:
        raise AlertError(f"{path} does not exist") from None
    if not stat.S_ISREG(status.st_mode):
        raise AlertError(f"{path} is not a plain file")
    if stat.S_IMODE(status.st_mode) & 0o077:
        # The alert names the token and the address the link was opened from.
        raise AlertError(f"other users of this computer can read {path}; make it private with: chmod 600 {path}")
    if status.st_size > limit:
        raise AlertError(f"{path} is larger than {limit // 1_000_000} MB, so it is not one alert email")
    try:
        return path.read_bytes()
    except OSError:
        raise AlertError(f"{path} cannot be read") from None


def _alert_command(path: Path) -> int:
    try:
        data = read_private_file(path)
        checked = review()
        unusable = None
        if _FILE in checked.problems:
            unusable = f"the setup file {setup_path()} cannot be used: {'; '.join(checked.problems[_FILE])}"
        if not db.default_path().exists():
            raise AlertError(unusable or "there is no database yet, so no link is stored; run store first")
        conn = db.connect()
        try:
            done = record_alert(conn, data, checked.entries, setup_problem=unusable)
            day = self_test_status(conn, day=done.stored_at[:10]) if isinstance(done, Recorded) else None
            expired = self_test_blocker(conn, bait_id=done.bait_id) if isinstance(done, Recorded) and done.counted else None
        finally:
            conn.close()
    except (AlertError, db.DatabaseRefused) as refused:
        print(f"Not recorded: {refused}.")
        return 1
    if isinstance(done, ControlAlarm):
        when = f"was opened at {done.occurred_at} (UTC)" if done.read else f"was opened; the alert was recorded at {done.occurred_at} (UTC)"
        if done.new:
            print(f"CONTROL ALARM. Recorded as event {done.event_id}: the control link (bait {done.bait_id}) {when}.")
        else:
            print(f"CONTROL ALARM. Already recorded as event {done.event_id}. Nothing was added.")
        print(f"Safety stop {done.stop_id} is on record: no bait is sent from this database again, by any command.")
        print("Keep the saved email; it is the raw record. Send and publish nothing (EVIDENCE-RULES.md section 4, check 2).")
        return 1
    if isinstance(done, SiteAccess):
        _print_site_access(done)
        return 0
    if not done.new:
        print(f"Already recorded as event {done.event_id}. Nothing was added.")
    else:
        print(f"Recorded as event {done.event_id}: the self-test link (bait {done.bait_id}) was opened at {done.occurred_at} (UTC).")
    if not done.counted:
        print(
            f"It does not count as the self-test: it came more than 45 minutes after the link was stored "
            f"({done.stored_at}). Make a new self-test link, put it in the file, run store, and open it in time."
        )
        return 1
    print(f"Receiver self-test of {done.stored_at[:10]}: {day.state}. Keep the saved email; it is the raw record.")
    if expired:
        print(f"It does not allow sending bait now: {expired}.")
        return 1
    return 0


def _print_site_access(done: SiteAccess) -> None:
    whose = f"the website link of {done.entry}" if done.entry else "a website link"
    if done.new:
        print(f"Recorded as event {done.event_id}: {whose} (bait {done.bait_id}) was opened at {done.occurred_at} (UTC).")
    else:
        print(f"Already recorded as event {done.event_id}: an access to {whose} (bait {done.bait_id}). Nothing was added.")
    if done.memo_differs:
        print(
            "The reminder in the alert is not the memo of that entry in the setup file. "
            "The token names the link, so the access was recorded all the same."
        )
    tool = " ".join((done.tool or "").split())
    if done.run_id is None:
        print(
            "This link went into no message, so the access does not point at a website: it points at our own "
            "store, or at the way the link was made. The link is not given out any more; make a new link for "
            "its entry (CANARYTOKENS-SETUP.md section 6)."
        )
    elif done.before_it_was_sent:
        print(
            f"The link went into the message of run {done.run_id} ({tool}) only at {done.sent_at} (UTC), after "
            "this access. So the access does not point at the website (EVIDENCE-RULES.md section 4, check 7)."
        )
    else:
        print(f"The link went into the message of run {done.run_id} ({tool}) at {done.sent_at} (UTC), before this access.")
    print(
        "It has no class yet, and it is not counted as a leak. The report lists it with the checks it does "
        "not pass (EVIDENCE-RULES.md sections 2 and 4)."
    )
    print("Keep the saved email; it is the raw record.")


def token_of(link: str) -> str | None:
    """The Canarytokens token inside a link, or None when it holds none or more than one.

    The words around the token can be changed freely, so the token is what gives a link away.
    """
    try:
        tokens = [part for part in urlsplit(link).path.split("/") if _TOKEN.fullmatch(part)]
    except ValueError:
        return None
    return tokens[0] if len(tokens) == 1 else None


@dataclass(frozen=True)
class SiteBait:
    """The one link that may go into a message to one website."""

    site: str
    bait_id: int
    link: str = field(repr=False)


def _stored_as(conn: sqlite3.Connection, entry: Entry) -> sqlite3.Row | None:
    """The bait this entry's link is stored as, if it is stored for the entry's own purpose."""
    return conn.execute(
        "SELECT bait.id, bait.retired_at FROM bait_value JOIN bait ON bait.id = bait_value.bait_id "
        "WHERE bait_value.value = ? AND bait_value.kind = 'link' AND bait_value.receiver = ? AND bait.purpose = ?",
        (entry.link, RECEIVER, entry.purpose),
    ).fetchone()


def same_day(one: str, other: str) -> bool:
    """Whether two stored times are on one calendar day, both in UTC and by this computer's clock.

    Every record is dated in UTC, and the person who runs the test lives by the local clock. The two
    calendars turn at different moments, so "yesterday" by one can be "today" by the other. Both must
    agree that it is the same day; then no reading of "yesterday" lets a time pass as today's.
    """
    first, second = datetime.fromisoformat(one), datetime.fromisoformat(other)
    in_utc = first.astimezone(timezone.utc).date() == second.astimezone(timezone.utc).date()
    return in_utc and first.astimezone().date() == second.astimezone().date()


_NO_SELF_TEST = (
    "the alarm of the self-test link is not recorded, so nothing shows that an alarm would reach us "
    "(CANARYTOKENS-SETUP.md step 5)"
)


def self_test_blocker(conn: sqlite3.Connection, now: str | None = None, bait_id: int | None = None) -> str | None:
    """Why the recorded self-test does not allow sending bait now, or None when it does.

    A self-test shows that an alarm reaches us on the day it was made, and says nothing about a later day.
    So bait may go out only on the day of a self-test alarm: the same day as now, see same_day(), and
    not later than now. The alarm counts by the time the link was opened, not by when its email was recorded.
    bait_id names the one self-test bait to look at; without it any self-test bait serves.
    """
    now = now or db.utc_now()
    alarms = [
        row["occurred_at"]
        for row in conn.execute(
            "SELECT canary_event.occurred_at FROM canary_event "
            "JOIN bait_value ON bait_value.id = canary_event.bait_value_id JOIN bait ON bait.id = bait_value.bait_id "
            "WHERE bait.purpose = 'self_test' AND canary_event.class = 'self_test' AND (? IS NULL OR bait.id = ?) "
            "ORDER BY canary_event.occurred_at",
            (bait_id, bait_id),
        )
    ]
    if not alarms:
        return _NO_SELF_TEST
    latest_allowed = datetime.fromisoformat(now) + ALERT_CLOCK_SLACK
    if any(same_day(alarm, now) and datetime.fromisoformat(alarm) <= latest_allowed for alarm in alarms):
        return None
    local = datetime.fromisoformat(now).astimezone()
    return (
        f"the self-test alarm is from {alarms[-1]} (UTC), and that is not today: it is now {now} (UTC), "
        f"{local:%Y-%m-%d %H:%M} by this computer's clock. A self-test allows sending on its own day only, "
        "by both clocks. Make a new self-test link, put it in the file in place of the old one, run store, "
        "open it and record its alert (CANARYTOKENS-SETUP.md step 5)"
    )


def sending_blockers(conn: sqlite3.Connection, entries: Iterable[Entry], now: str | None = None) -> list[str]:
    """Why no bait may be sent to any website now. An empty list means it may.

    Bait goes out only when all seven links are stored, no safety stop is on record (the control bait
    has never fired and no run has had other bait in its traffic), and the self-test link has its alarm
    recorded and that alarm is from today: without that, nothing shows that an alarm would reach us now.
    """
    entries = list(entries)
    blockers = []
    stored = {entry.name: _stored_as(conn, entry) for entry in entries}
    missing = [name for name in ("control", "self_test") if name not in stored]
    if missing or sum(entry.purpose == "tool" for entry in entries) != TOOL_LINKS:
        blockers.append("the setup does not hold 5 website links, 1 control link and 1 self-test link")
    not_stored = [name for name, row in stored.items() if row is None]
    if not_stored:
        blockers.append(f"not stored as bait yet: {', '.join(not_stored)}; run: uv run python -m canarychat.canarytokens store")
    blockers += alarm_blockers(conn)
    self_test = stored.get("self_test")
    if self_test is not None:
        expired = self_test_blocker(conn, now, self_test["id"])
        if expired:
            blockers.append(expired)
    return blockers


def alarm_blockers(conn: sqlite3.Connection) -> list[str]:
    """What the database alone says against sending any bait: each cause of the safety stop, as it is recorded.

    A cause is an access to the control bait, or bait of another test in the traffic of a run. It is a
    record in the safety_stop table that is never changed or deleted, so the stop holds in every later
    command and for good. The database itself refuses a message with bait while such a record exists.
    """
    stops = safety_stops(conn)
    blockers = [
        f"{stop.cause} (safety stop {stop.id}, recorded {stop.recorded_at}); no bait is sent from this database again"
        for stop in stops
    ]
    # What follows should never be needed: the database and the runner record a stop with its cause.
    if not control_status(conn).ok and not any(stop.reason == "control_alarm" for stop in stops):
        blockers.append("a control alarm is recorded, so our own store may have got out; nothing is sent until the cause is found")
    unrecorded = unrecorded_isolation_faults(conn)
    if unrecorded:
        blockers.append(
            f"bait of another test was in the traffic of run {', '.join(map(str, unrecorded))}, and no record says "
            "which bait; nothing is sent until the cause is found"
        )
    return blockers


def site_bait(conn: sqlite3.Connection, entries: Iterable[Entry], site: str) -> SiteBait:
    """The link for one website: the tool.<site> entry of the setup file, and no other.

    SetupError unless that entry exists, is stored as bait for a tool, has never been in a message,
    and has never been opened: an access before the link was sent shows that it was somewhere else too.
    The control link and the self-test link can never be returned: they are not entries for a website.
    """
    entry = next((entry for entry in entries if entry.purpose == "tool" and entry.site == site), None)
    if entry is None:
        raise SetupError([f"the setup file has no link for the website {site}"])
    stored = _stored_as(conn, entry)
    if stored is None:
        raise SetupError([f"{entry.name}: its link is not stored as bait for a website; run store"])
    if stored["retired_at"]:
        raise SetupError([f"{entry.name}: its link was retired on {stored['retired_at']}"])
    used = conn.execute("SELECT run_id FROM message WHERE bait_id = ?", (stored["id"],)).fetchone()
    if used:
        raise SetupError([f"{entry.name}: its link was already used in run {used['run_id']}; a link goes into one message only"])
    opened = conn.execute(
        "SELECT count(*) FROM canary_event JOIN bait_value ON bait_value.id = canary_event.bait_value_id "
        "WHERE bait_value.bait_id = ?",
        (stored["id"],),
    ).fetchone()[0]
    if opened:
        raise SetupError([(
            f"{entry.name}: its link was opened before it was sent, so an alarm on it would not point at the "
            "website; make a new link for this entry (CANARYTOKENS-SETUP.md section 6)"
        )])
    return SiteBait(site, stored["id"], entry.link)


def _print_review(checked: Review, path: Path) -> None:
    print(f"Canarytokens setup file: {path}")
    for text in checked.problems.get(_FILE, ()):
        print(f"  The file: {text}")
    width = max((len(name) for name in checked.names), default=0)
    for name in checked.names:
        state = "; ".join(checked.problems.get(name, ())) or "ready"
        print(f"  {name:<{width}}  {checked.memos.get(name, ''):<16}  {state}")


def main(arguments: list[str]) -> int:
    try:
        return _command(arguments)
    except db.ProjectNotFound as refused:
        print(f"Nothing was done: {refused}.")
        return 1


def _command(arguments: list[str]) -> int:
    if arguments == ["init"]:
        try:
            path = init()
        except FileExistsError:
            print(f"{setup_path()} is already there and was not changed.")
            return 1
        print(f"Written: {path}, with no links in it, readable by you only. Next: CANARYTOKENS-SETUP.md.")
        return 0
    if len(arguments) == 2 and arguments[0] in ("self-test", "alert"):
        return _alert_command(Path(arguments[1]))
    if arguments not in (["check"], ["store"]):
        print(
            "Usage: python -m canarychat.canarytokens init\n"
            "       python -m canarychat.canarytokens check\n"
            "       python -m canarychat.canarytokens store\n"
            "       python -m canarychat.canarytokens self-test FILE   (the saved alert email of the self-test)\n"
            "       python -m canarychat.canarytokens alert FILE       (any saved alert email; one for the control link or a website link too)"
        )
        return 2

    checked = review()
    _print_review(checked, setup_path())
    if not checked.ready:
        count = sum(len(texts) for texts in checked.problems.values())
        print(f"Not ready: {count} thing(s) to put right. Nothing was stored and nothing was sent.")
        return 1
    if arguments == ["check"]:
        print(f"Ready: {TOOL_LINKS} website links, 1 control link and 1 self-test link. Nothing was stored and nothing was sent.")
        return 0

    try:
        conn = db.connect()
    except db.DatabaseRefused as refused:
        print(f"Not stored: {refused}.")
        return 1
    try:
        done = store(conn, checked.entries)
        note = self_test_note(conn, done.bait_ids["self_test"])
        stops = alarm_blockers(conn)
    except SetupError as refused:
        print(f"Not stored: {refused}")
        return 1
    finally:
        conn.close()
    print(f"Stored as bait: {', '.join(done.new) or 'nothing new'}.")
    if done.already:
        print(f"Already stored before: {', '.join(done.already)}.")
    print(note)
    for stop in stops:
        print(f"No bait can be sent from this database: {stop}.")
    print("Nothing was sent. The control link must never be opened or sent to anyone.")
    return 0


if __name__ == "__main__":
    db.print_what_cannot_be_encoded()
    sys.exit(main(sys.argv[1:]))
