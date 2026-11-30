"""Traffic capture: records every request that leaves the test browser (PRD W1).

Uses mitmproxy as a proxy between the browser and the internet.

One mitmdump process runs for one test. It saves the full traffic of that test in one file under
data/traffic/, and its own certificate and settings under data/mitmproxy/. Nothing outside this
folder is read or changed: no system proxy, no system certificate store, no ~/.mitmproxy.

Each request is labelled first party or third party, measured against the website being tested.
The label compares sites, not owners: see party_of().

A run can end before its time: stopped by hand, a crashed browser, a program that is killed. The traffic
file is then still the record of what was captured. The proxy writes each request to it as soon as the
request is done, ends on its own when the runner is gone, and writes the requests it still holds as it ends.
A file that ends in the middle of a request is read as far as it goes (read_traffic). The file is locked
while a runner or a proxy still works on it, so that nothing takes it for finished before it is (at_rest).
"""

import base64
import fcntl
import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, quote_plus, urlsplit

import tldextract
from mitmproxy import http
from mitmproxy import io as flow_io
from mitmproxy.exceptions import FlowReadException

from canarychat import db


def traffic_dir() -> Path:
    """Where the traffic files are saved: in the data folder of the project, wherever the program is started."""
    return db.data_dir() / "traffic"


def conf_dir() -> Path:
    """Where the proxy keeps its own certificate and settings."""
    return db.data_dir() / "mitmproxy"


# The Public Suffix List that comes inside the tldextract package. Without these settings tldextract
# would fetch a newer list from the internet and keep a copy in the user's home folder.
_SUFFIXES = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None, include_psl_private_domains=True)


# The proxy process. Its first argument is the traffic file; the rest are mitmdump's own.
# It holds a lock on the file for as long as it lives. And it ends when the runner does, however the runner
# went: its input is a pipe that only the runner holds open, so the read below returns when the runner is
# gone. It then stops in the ordinary way, which makes mitmdump write the requests it still holds.
_PROXY = """
import fcntl, os, signal, sys, threading
fcntl.flock(os.open(sys.argv.pop(1), os.O_RDONLY), fcntl.LOCK_SH)
def end_with_the_runner():
    while os.read(0, 4096):
        pass
    os.kill(os.getpid(), signal.SIGTERM)
threading.Thread(target=end_with_the_runner, daemon=True).start()
from mitmproxy.tools.main import mitmdump
mitmdump()
"""


class CaptureError(Exception):
    """The proxy could not be started."""


class ProxyStopped(CaptureError):
    """The proxy is no longer running, so what the browser does from now on would not be captured."""


class InUse(Exception):
    """A runner or a proxy still works on the traffic file, so it is not finished."""


@contextmanager
def at_rest(path: Path) -> Iterator[None]:
    """Keep a saved traffic file to ourselves while it is read. InUse when a runner or a proxy still works on it.

    The file is opened for reading only and is never changed.
    """
    handle = os.open(path, os.O_RDONLY)
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise InUse() from None
        yield
    finally:
        os.close(handle)


class Capture:
    """The proxy for one test. start() gives the address the browser must use; stop() gives the saved file."""

    def __init__(self, folder: Path | None = None, confdir: Path | None = None, options: Iterable[str] = ()):
        self.folder = traffic_dir() if folder is None else Path(folder)
        self.confdir = conf_dir() if confdir is None else Path(confdir)
        self.options = tuple(options)  # extra mitmproxy settings, each as "name=value"
        self.path: Path | None = None
        # True after stop() when the proxy was no longer running: what it saved may not be the whole run.
        self.ended_early = False
        self._process: subprocess.Popen | None = None
        self._asked_to_stop = False
        self._lock: int | None = None  # the open traffic file; our lock on it lasts until release()

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def start(self, name: str, wait: float = 20.0) -> str:
        for folder in (self.folder, self.confdir):
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.release()
        self.ended_early = self._asked_to_stop = False
        self.path = self._new_file(name)

        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        settings = [f"save_stream_file={self.path}", f"confdir={self.confdir}", *self.options]
        command = [
            sys.executable, "-c", _PROXY, str(self.path),
            "--quiet", "--listen-host", "127.0.0.1", "--listen-port", str(port),
            *[part for setting in settings for part in ("--set", setting)],
        ]
        # The proxy's own output is thrown away: it can quote addresses, and bait must not reach a log.
        # HOME points into our folder because mitmdump makes ~/.mitmproxy when it fails before reading its settings.
        # A session of its own keeps a Ctrl-C in the terminal from reaching the proxy directly: the runner stops
        # it, after the browser, so that it is still there for the browser's last requests.
        self._process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=os.environ | {"HOME": str(self.confdir.resolve())},
            start_new_session=True,
        )

        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                code = self._process.returncode
                self._forget_process()
                raise CaptureError(f"mitmdump stopped at once with exit code {code}")
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                return f"http://127.0.0.1:{port}"
            except OSError:
                time.sleep(0.05)
        self.stop()
        raise CaptureError("mitmdump did not start listening in time")

    def _new_file(self, name: str) -> Path:
        """An empty file for the traffic, readable by its owner only before anything is written: it will hold bait.

        A file that is already there is the raw record of an earlier run, for example one that a database
        before this one numbered the same. It is never written over; the new file gets a number after its name.

        The file stays open and locked until release(): while a run works on its traffic, no other program
        may take the file for the finished record of a run that was left behind (at_rest).
        """
        for number in range(1, 1000):
            path = self.folder / (f"{name}.flows" if number == 1 else f"{name}-{number}.flows")
            try:
                handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                continue
            os.fchmod(handle, 0o600)
            fcntl.flock(handle, fcntl.LOCK_SH)
            self._lock = handle
            return path
        raise CaptureError("no free name is left for the traffic file")

    def stop(self) -> Path | None:
        """Stop the proxy, which makes it finish writing the file. Safe to call when nothing is running.

        If the wait for the proxy is itself interrupted, a second call finishes the job.
        """
        process = self._process
        if process is None:
            return None
        if not self._asked_to_stop:
            self.ended_early = process.poll() is not None
            self._asked_to_stop = True
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        self._forget_process()
        return self.path

    def _forget_process(self) -> None:
        process, self._process = self._process, None
        if process and process.stdin:
            with suppress(OSError):
                process.stdin.close()

    def release(self) -> None:
        """Let go of the traffic file. Called once its requests are stored, or when nothing more will be done with it."""
        handle, self._lock = self._lock, None
        if handle is not None:
            with suppress(OSError):
                os.close(handle)

    def __del__(self):
        self.release()


@dataclass(frozen=True)
class Request:
    """One request the browser made, in the shape of a capture_flow record."""

    time: str
    method: str
    host: str
    path: str
    party: str | None  # first or third, see party_of(); None: no website was given to measure against
    raw_ref: str  # the saved file, as db.stored_path() names it, and the ID of the flow inside it
    bait_seen: int | None  # None: nothing was searched for
    bait_encoding: str | None


@dataclass(frozen=True)
class Found:
    """One of several groups of texts, found in one request."""

    group: object  # the key of the group, as it was given
    raw_ref: str  # the request, named as in Request.raw_ref
    host: str
    encoding: str


@dataclass(frozen=True)
class Traffic:
    """What a saved file holds, as far as it could be read."""

    requests: list[Request]
    found: list[Found]  # the other groups of texts that were searched for, each with the request it was in
    # The file could not be read to its end: it stops in the middle of a request, as when the proxy was killed
    # while it wrote, or it is damaged from some point on. What came before that point is in requests.
    cut_off: bool


def read_traffic(
    path: Path, search_for: Iterable[str] = (), website: str | None = None, groups: dict[object, Iterable[str]] | None = None
) -> Traffic:
    """Read a saved file as far as it can be read, in one pass: its requests, and where other texts were found.

    This is how the traffic of a run is read for storing. A run that was interrupted can leave a file whose
    last request is cut off; every request before it is still given, and cut_off says that there was more.
    search_for and website are as in read_requests(), groups as in find_texts().
    """
    return _read(path, search_for, website, groups or {}, as_far_as_it_goes=True)


def read_requests(path: Path, search_for: Iterable[str] = (), website: str | None = None) -> list[Request]:
    """Read the requests from a saved file, and note for each whether any of the given texts is in it.

    website is the address of the website being tested. With it, each request is labelled first party
    or third party (see party_of).

    The search covers what the browser sent: the address, the headers, the body, and the messages it
    sent on a WebSocket. It finds the text as it is, URL-encoded, escaped as in JSON, and in base64.
    Text that was encoded in another way, encrypted or split up is not found.

    A file that cannot be read to its end is an error here: the list is either whole or not given.
    """
    return _read(path, search_for, website, {}, as_far_as_it_goes=False).requests


def _read(path, search_for, website, groups, as_far_as_it_goes: bool) -> Traffic:
    forms = [form for text in search_for for form in _forms(text)]
    others = {key: [form for text in texts for form in _forms(text)] for key, texts in groups.items()}
    own_site = site_of(website) if website else None
    # Named as run.traffic_file names it: from the project folder on, so the name of the folders above it, which
    # need not even be text, is not stored with every request, and the pointer holds when the project is moved.
    saved_file = db.stored_path(path)
    requests, found, cut_off = [], [], False
    with open(path, "rb") as file:
        flows = iter(flow_io.FlowReader(file).stream())
        while True:
            try:
                flow = next(flows, None)
            except FlowReadException:
                if not as_far_as_it_goes:
                    raise
                cut_off = True
                break
            if flow is None:
                break
            if not isinstance(flow, http.HTTPFlow):
                continue
            sent = flow.request
            seen, encoding = None, None
            haystack = _sent(flow) if forms or others else b""
            if forms:
                encoding = next((name for name, form in forms if form in haystack), None)
                seen = int(encoding is not None)
            requests.append(Request(
                time=db.utc_text(datetime.fromtimestamp(sent.timestamp_start, timezone.utc)),
                method=sent.method,
                host=sent.pretty_host,
                path=sent.path,
                party=_party(sent.pretty_host, own_site),
                raw_ref=f"{saved_file}#{flow.id}",
                bait_seen=seen,
                bait_encoding=encoding,
            ))
            for key, group in others.items():
                other = next((name for name, form in group if form in haystack), None)
                if other:
                    found.append(Found(key, f"{saved_file}#{flow.id}", sent.pretty_host, other))
    return Traffic(requests, found, cut_off)


def _sent(flow: http.HTTPFlow) -> bytes:
    """Everything the browser sent in one request: the address, the headers, the body, its WebSocket messages."""
    sent = flow.request
    parts = [sent.url.encode(), bytes(sent.headers), sent.get_content(strict=False) or b""]
    if flow.websocket:
        parts += [message.content for message in flow.websocket.messages if message.from_client]
    return b"\n".join(parts)


def find_texts(path: Path, groups: dict[object, Iterable[str]]) -> list[Found]:
    """Search a saved file for several groups of texts at once, and say which group was in which request.

    A group is found in a request when any of its texts is, in any of the forms read_requests() knows.
    """
    return _read(path, (), None, groups, as_far_as_it_goes=False).found


def save_requests(conn: sqlite3.Connection, run_id: int, requests: Iterable[Request]) -> int:
    """Store the requests as capture_flow records of one run and return how many there were."""
    with conn:
        return add_requests(conn, run_id, requests)


def add_requests(conn: sqlite3.Connection, run_id: int, requests: Iterable[Request]) -> int:
    """save_requests() as a part of the caller's own transaction: nothing is committed here."""
    rows = [
        (run_id, item.time, item.method, item.host, item.path, item.party, item.bait_seen, item.bait_encoding, item.raw_ref)
        for item in requests
    ]
    conn.executemany(
        "INSERT INTO capture_flow (run_id, time, method, host, path, party, bait_seen, bait_encoding, raw_ref) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    return len(rows)


def site_of(address: str) -> str | None:
    """The site that a host name or a web address belongs to; None if the address holds no host.

    The site is the name that was registered: the public suffix (com, co.uk, vercel.app) and one label
    before it. So www.example.com and api.example.com are one site, while a.vercel.app and b.vercel.app
    are two, because vercel.app gives names to anyone. An IP address, or a name with nothing to cut
    (localhost, a bare suffix), is a site of its own. The port and the path play no part.
    """
    address = address.strip()
    if "://" in address:
        host = urlsplit(address).hostname or ""
    elif address.startswith("["):  # an IPv6 address in brackets, with or without a port
        host = address[1:].partition("]")[0]
    elif address.count(":") > 1:  # an IPv6 address without brackets
        host = address
    else:
        host = address.partition("/")[0].partition(":")[0]
    host = host.rstrip(".").lower()
    if not host:
        return None
    with suppress(UnicodeError):
        host = host.encode("idna").decode()  # one spelling for names with letters outside ASCII
    parts = _SUFFIXES(host)
    if parts.top_domain_under_public_suffix:
        return parts.top_domain_under_public_suffix
    if parts.suffix or parts.ipv4 or ":" in host:
        return host
    # An ending that is not on the list (.internal, .test) counts as a suffix of one label.
    labels = host.split(".")
    return ".".join(labels[-2:]) if all(labels) else host


def party_of(host: str, website: str) -> str | None:
    """Label a host first or third party, measured against the website being tested.

    first: the host is on the same site as the website (see site_of). third: it is on another site.
    None: one of the two holds no host name.

    The label compares names, not owners. A tool that keeps its own API on a second domain gets
    "third" for it, and a company that owns many sites is "third" on all but the tested one. So
    "third" alone does not show that another company received the request; the owner of the host
    (host_owner) still has to be found.
    """
    return _party(host, site_of(website))


def _party(host: str, own_site: str | None) -> str | None:
    site = site_of(host)
    if site is None or own_site is None:
        return None
    return "first" if site == own_site else "third"


def _forms(text: str) -> list[tuple[str, bytes]]:
    """The byte strings that show a text is present, each with the name of its encoding."""
    raw = text.encode()
    forms = [
        ("plain", raw),
        ("url", quote(text, safe="").encode()),
        ("url", quote_plus(text).encode()),
        ("json", json.dumps(text)[1:-1].encode()),
    ]
    # Base64 turns 3 bytes into 4 characters, so a text inside a longer base64 string looks different
    # for each of the 3 places it can start. The characters at each end depend on the neighbours and are cut.
    for offset, cut_start in ((0, 0), (1, 2), (2, 3)):
        encoded = base64.b64encode(b"\0" * offset + raw)
        cut_end = {0: 0, 1: 3, 2: 2}[(offset + len(raw)) % 3]
        stable = encoded[cut_start : len(encoded) - cut_end]
        if len(stable) >= 8:
            forms += [("base64", stable), ("base64", stable.replace(b"+", b"-").replace(b"/", b"_"))]
    return forms
