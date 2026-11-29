"""Traffic capture: records every request that leaves the test browser (PRD W1).

Uses mitmproxy as a proxy between the browser and the internet.

One mitmdump process runs for one test. It saves the full traffic of that test in one file under
data/traffic/, and its own certificate and settings under data/mitmproxy/. Nothing outside this
folder is read or changed: no system proxy, no system certificate store, no ~/.mitmproxy.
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
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, quote_plus

from mitmproxy import http
from mitmproxy import io as flow_io

from canarychat import db

TRAFFIC_DIR = Path("data") / "traffic"
CONF_DIR = Path("data") / "mitmproxy"


class CaptureError(Exception):
    """The proxy could not be started."""


class Capture:
    """The proxy for one test. start() gives the address the browser must use; stop() gives the saved file."""

    def __init__(self, folder: Path = TRAFFIC_DIR, confdir: Path = CONF_DIR, options: Iterable[str] = ()):
        self.folder = Path(folder)
        self.confdir = Path(confdir)
        self.options = tuple(options)  # extra mitmproxy settings, each as "name=value"
        self.path: Path | None = None
        self._process: subprocess.Popen | None = None

    def start(self, name: str, wait: float = 20.0) -> str:
        for folder in (self.folder, self.confdir):
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = self.folder / f"{name}.flows"
        # The file will hold bait, so it is made readable by its owner only before anything is written.
        handle = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.fchmod(handle, 0o600)
        os.close(handle)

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

    def stop(self) -> Path | None:
        """Stop the proxy, which makes it finish writing the file. Safe to call when nothing is running."""
        process, self._process = self._process, None
        if process is None:
            return None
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
    raw_ref: str  # the saved file and the ID of the flow inside it
    bait_seen: int | None  # None: nothing was searched for
    bait_encoding: str | None


def read_requests(path: Path, search_for: Iterable[str] = ()) -> list[Request]:
    """Read the requests from a saved file, and note for each whether any of the given texts is in it.

    The search covers what the browser sent: the address, the headers, the body, and the messages it
    sent on a WebSocket. It finds the text as it is, URL-encoded, escaped as in JSON, and in base64.
    Text that was encoded in another way, encrypted or split up is not found.
    """
    forms = [form for text in search_for for form in _forms(text)]
    requests = []
    with open(path, "rb") as file:
        for flow in flow_io.FlowReader(file).stream():
            if not isinstance(flow, http.HTTPFlow):
                continue
            sent = flow.request
            seen, encoding = None, None
            if forms:
                parts = [sent.url.encode(), bytes(sent.headers), sent.get_content(strict=False) or b""]
                if flow.websocket:
                    parts += [message.content for message in flow.websocket.messages if message.from_client]
                haystack = b"\n".join(parts)
                encoding = next((name for name, form in forms if form in haystack), None)
                seen = int(encoding is not None)
            requests.append(Request(
                time=db.utc_text(datetime.fromtimestamp(sent.timestamp_start, timezone.utc)),
                method=sent.method,
                host=sent.pretty_host,
                path=sent.path,
                raw_ref=f"{path}#{flow.id}",
                bait_seen=seen,
                bait_encoding=encoding,
            ))
    return requests


def save_requests(conn: sqlite3.Connection, run_id: int, requests: Iterable[Request]) -> int:
    """Store the requests as capture_flow records of one run and return how many there were."""
    rows = [
        (run_id, item.time, item.method, item.host, item.path, item.bait_seen, item.bait_encoding, item.raw_ref)
        for item in requests
    ]
    with conn:
        conn.executemany(
            "INSERT INTO capture_flow (run_id, time, method, host, path, bait_seen, bait_encoding, raw_ref) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
    return len(rows)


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
