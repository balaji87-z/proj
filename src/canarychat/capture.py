"""Traffic capture: records every request that leaves the test browser (PRD W1).

Uses mitmproxy as a proxy between the browser and the internet.

One mitmdump process runs for one test. It saves the full traffic of that test in one file under
data/traffic/, and its own certificate and settings under data/mitmproxy/. Nothing outside this
folder is read or changed: no system proxy, no system certificate store, no ~/.mitmproxy.

Each request is labelled first party or third party, measured against the website being tested.
The label compares sites, not owners: see party_of().
"""

import base64
import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, quote_plus, urlsplit

import tldextract
from mitmproxy import http
from mitmproxy import io as flow_io

from canarychat import db

TRAFFIC_DIR = Path("data") / "traffic"
CONF_DIR = Path("data") / "mitmproxy"

# The Public Suffix List that comes inside the tldextract package. Without these settings tldextract
# would fetch a newer list from the internet and keep a copy in the user's home folder.
_SUFFIXES = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None, include_psl_private_domains=True)


class CaptureError(Exception):
    """The proxy could not be started."""


class Capture:
    """The proxy for one test. start() gives the address the browser must use; stop() gives the saved file."""

    def __init__(self, folder: Path = TRAFFIC_DIR, confdir: Path = CONF_DIR, options: Iterable[str] = ()):
        self.folder = Path(folder)
        self.confdir = Path(confdir)
        self.options = tuple(options)  # extra mitmproxy settings, each as "name=value"
        self.path: Path | None = None
        # True after stop() when the proxy was no longer running: what it saved may not be the whole run.
        self.ended_early = False
        self._process: subprocess.Popen | None = None

    def start(self, name: str, wait: float = 20.0) -> str:
        for folder in (self.folder, self.confdir):
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.ended_early = False
        self.path = self._new_file(name)

        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        settings = [f"save_stream_file={self.path}", f"confdir={self.confdir}", *self.options]
        command = [
            sys.executable, "-c", "from mitmproxy.tools.main import mitmdump; mitmdump()",
            "--quiet", "--listen-host", "127.0.0.1", "--listen-port", str(port),
            *[part for setting in settings for part in ("--set", setting)],
        ]
        # The proxy's own output is thrown away: it can quote addresses, and bait must not reach a log.
        # HOME points into our folder because mitmdump makes ~/.mitmproxy when it fails before reading its settings.
        self._process = subprocess.Popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=os.environ | {"HOME": str(self.confdir.resolve())},
        )

        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                code, self._process = self._process.returncode, None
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
        """
        for number in range(1, 1000):
            path = self.folder / (f"{name}.flows" if number == 1 else f"{name}-{number}.flows")
            try:
                handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                continue
            os.fchmod(handle, 0o600)
            os.close(handle)
            return path
        raise CaptureError("no free name is left for the traffic file")

    def stop(self) -> Path | None:
        """Stop the proxy, which makes it finish writing the file. Safe to call when nothing is running."""
        process, self._process = self._process, None
        if process is None:
            return None
        self.ended_early = process.poll() is not None
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        return self.path


@dataclass(frozen=True)
class Request:
    """One request the browser made, in the shape of a capture_flow record."""

    time: str
    method: str
    host: str
    path: str
    party: str | None  # first or third, see party_of(); None: no website was given to measure against
    raw_ref: str  # the saved file and the ID of the flow inside it
    bait_seen: int | None  # None: nothing was searched for
    bait_encoding: str | None


def read_requests(path: Path, search_for: Iterable[str] = (), website: str | None = None) -> list[Request]:
    """Read the requests from a saved file, and note for each whether any of the given texts is in it.

    website is the address of the website being tested. With it, each request is labelled first party
    or third party (see party_of).

    The search covers what the browser sent: the address, the headers, the body, and the messages it
    sent on a WebSocket. It finds the text as it is, URL-encoded, escaped as in JSON, and in base64.
    Text that was encoded in another way, encrypted or split up is not found.
    """
    forms = [form for text in search_for for form in _forms(text)]
    own_site = site_of(website) if website else None
    requests = []
    with open(path, "rb") as file:
        for flow in flow_io.FlowReader(file).stream():
            if not isinstance(flow, http.HTTPFlow):
                continue
            sent = flow.request
            seen, encoding = None, None
            if forms:
                haystack = _sent(flow)
                encoding = next((name for name, form in forms if form in haystack), None)
                seen = int(encoding is not None)
            requests.append(Request(
                time=db.utc_text(datetime.fromtimestamp(sent.timestamp_start, timezone.utc)),
                method=sent.method,
                host=sent.pretty_host,
                path=sent.path,
                party=_party(sent.pretty_host, own_site),
                raw_ref=f"{path}#{flow.id}",
                bait_seen=seen,
                bait_encoding=encoding,
            ))
    return requests


def _sent(flow: http.HTTPFlow) -> bytes:
    """Everything the browser sent in one request: the address, the headers, the body, its WebSocket messages."""
    sent = flow.request
    parts = [sent.url.encode(), bytes(sent.headers), sent.get_content(strict=False) or b""]
    if flow.websocket:
        parts += [message.content for message in flow.websocket.messages if message.from_client]
    return b"\n".join(parts)


@dataclass(frozen=True)
class Found:
    """One of several groups of texts, found in one request."""

    group: object  # the key of the group, as it was given
    raw_ref: str  # the request, named as in Request.raw_ref
    host: str
    encoding: str


def find_texts(path: Path, groups: dict[object, Iterable[str]]) -> list[Found]:
    """Search a saved file for several groups of texts at once, and say which group was in which request.

    A group is found in a request when any of its texts is, in any of the forms read_requests() knows.
    """
    forms = {key: [form for text in texts for form in _forms(text)] for key, texts in groups.items()}
    found = []
    with open(path, "rb") as file:
        for flow in flow_io.FlowReader(file).stream():
            if not isinstance(flow, http.HTTPFlow):
                continue
            haystack = _sent(flow)
            for key, group in forms.items():
                encoding = next((name for name, form in group if form in haystack), None)
                if encoding:
                    found.append(Found(key, f"{path}#{flow.id}", flow.request.pretty_host, encoding))
    return found


def save_requests(conn: sqlite3.Connection, run_id: int, requests: Iterable[Request]) -> int:
    """Store the requests as capture_flow records of one run and return how many there were."""
    rows = [
        (run_id, item.time, item.method, item.host, item.path, item.party, item.bait_seen, item.bait_encoding, item.raw_ref)
        for item in requests
    ]
    with conn:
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
