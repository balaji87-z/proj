"""Traffic capture against a small server on this machine. No real site is contacted and all bait is made up."""

import base64
import gzip
import hashlib
import ipaddress
import json
import os
import re
import shutil
import socket
import ssl
import stat
import subprocess
import sys
import threading
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, quote_plus

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from canarychat import db, runner
from canarychat.adapters import Adapter
from canarychat.adapters.web import WebAdapter
from canarychat.capture import (
    Capture, CaptureError, Found, find_texts, party_of, read_requests, read_traffic, save_requests, site_of,
)
from canarychat.owners import OwnerList, record_owner
from canarychat.runner import run_test, reference_website

LINK = "https://a1.local-test.invalid/notes"
QUOTED = 'user "deploy"'
MESSAGE = f"Fix my deploy script. Server: {LINK} {QUOTED} password pass-a1"

PAGE = """
<textarea id="box"></textarea> <div id="log"></div>
<script>
  const box = document.getElementById("box");
  const secure = location.protocol === "https:";
  const otherHost = location.hostname === "localhost" ? "127.0.0.1" : "localhost";
  box.onkeydown = async (event) => {
    if (event.key !== "Enter") return;
    event.preventDefault();
    const message = box.value;
    // A tracker on another host gets the message in the address.
    new Image().src = `${location.protocol}//${otherHost}:${location.port}/track?q=` + encodeURIComponent(message);
    // A second one gets it wrapped in base64.
    await fetch("/wrapped", {method: "POST", body: btoa(JSON.stringify({text: message}))});
    // The chat also talks over a WebSocket.
    await new Promise((done) => {
      const line = new WebSocket(`${secure ? "wss" : "ws"}://${location.host}/ws`);
      line.onopen = () => line.send("typing: " + message);
      line.onclose = done;
    });
    const reply = await fetch("/api/chat", {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({message}),
    });
    document.getElementById("log").innerHTML = '<div class="answer">' + (await reply.json()).answer + "</div>";
  };
</script>
"""


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        if self.path == "/ws":
            return self.websocket()
        if self.path == "/page":
            return self.respond(PAGE, "text/html; charset=utf-8")
        # /echo answers with the bait, to show that an answer is not searched.
        return self.respond(f"you asked about {LINK}" if self.path == "/echo" else "ok")

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.respond(json.dumps({"answer": "noted"}), "application/json")

    def respond(self, body, content_type="text/plain"):
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def websocket(self):
        """Accept the WebSocket, read the one message the page sends, answer and close."""
        accept = hashlib.sha1((self.headers["Sec-WebSocket-Key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode())
        self.send_response(101, "Switching Protocols")
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", base64.b64encode(accept.digest()).decode())
        self.end_headers()
        length = self.rfile.read(2)[1] & 0x7F
        if length == 126:
            length = int.from_bytes(self.rfile.read(2), "big")
        self.rfile.read(4 + length)  # the mask and the masked text
        self.wfile.write(b"\x81\x02ok" + b"\x88\x00")  # a text frame "ok", then a close frame
        self.close_connection = True

    def log_message(self, *args):
        pass


def serve(wrap=None):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    if wrap:
        server.socket = wrap(server.socket)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture(scope="module")
def site():
    server = serve()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="module")
def secure_site(tmp_path_factory):
    """The same server over HTTPS, with a certificate made here that nobody else trusts."""
    folder = tmp_path_factory.mktemp("certificate")
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = datetime.now(timezone.utc)
    names = [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    (folder / "cert.pem").write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    (folder / "key.pem").write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(folder / "cert.pem", folder / "key.pem")
    server = serve(lambda plain: context.wrap_socket(plain, server_side=True))
    yield f"https://localhost:{server.server_port}", folder / "cert.pem"
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="module")
def confdir(tmp_path_factory):
    return tmp_path_factory.mktemp("mitmproxy")


@pytest.fixture
def capture(tmp_path, confdir):
    made = Capture(tmp_path / "traffic", confdir)
    yield made
    made.stop()


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / "test.sqlite")
    yield connection
    connection.close()


def add_tool(conn, address, type="website"):
    with conn:
        return conn.execute(
            "INSERT INTO tool (name, type, address, tool_group, status, added_at) "
            "VALUES ('local', ?, ?, 'target', 'active', '2026-12-01')",
            (type, address),
        ).lastrowid


def through(proxy, url, data=None, headers=None):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy}))
    return opener.open(urllib.request.Request(url, data=data, headers=headers or {}), timeout=10).read()


def local_adapter(address, timeout=10):
    class Local(WebAdapter):
        name = "local"
        url = f"{address}/page"
        input = "#box"
        answer = ".answer"
        channel = None  # see tests/test_web_adapter.py

    return Local(timeout=timeout, settle=0.5)


def flows(conn, run_id):
    rows = conn.execute("SELECT * FROM capture_flow WHERE run_id = ? ORDER BY id", (run_id,)).fetchall()
    return {row["path"].split("?")[0]: dict(row) for row in rows}


def test_each_request_is_read_with_its_details(capture, site):
    before = db.utc_now()
    proxy = capture.start("run-1")
    through(proxy, f"{site}/hello?x=1")
    through(proxy, f"{site.replace('127.0.0.1', 'localhost')}/api/chat", data=b'{"message": "hi"}')
    path = capture.stop()

    first, second = read_requests(path)

    assert (first.method, first.host, first.path) == ("GET", "127.0.0.1", "/hello?x=1")
    assert (second.method, second.host, second.path) == ("POST", "localhost", "/api/chat")
    assert db.UTC_TEXT.fullmatch(first.time) and before <= first.time <= second.time <= db.utc_now()
    assert first.raw_ref.startswith("traffic/run-1.flows#") and first.raw_ref != second.raw_ref
    assert (first.bait_seen, first.bait_encoding) == (None, None)


def test_the_saved_traffic_is_private_and_stays_in_the_given_folders(capture, site, tmp_path, confdir):
    home_folder = Path.home() / ".mitmproxy"
    was_there = home_folder.exists()

    through(capture.start("run-1"), f"{site}/hello")
    path = capture.stop()

    assert path == tmp_path / "traffic" / "run-1.flows" and path.stat().st_size > 0
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert (confdir / "mitmproxy-ca.pem").exists()
    assert home_folder.exists() == was_there


def test_the_proxy_is_gone_after_stop_and_stop_is_always_safe(tmp_path, confdir, site):
    capture = Capture(tmp_path / "traffic", confdir)
    assert capture.stop() is None
    proxy = capture.start("run-1")
    port = int(proxy.rsplit(":", 1)[1])

    assert capture.stop() == tmp_path / "traffic" / "run-1.flows"
    assert capture.stop() is None
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=1)


def test_the_saved_traffic_of_an_earlier_run_is_never_written_over(tmp_path, confdir, site):
    """A new database numbers its runs from 1 again, while the traffic folder still holds the old run 1."""
    earlier = Capture(tmp_path / "traffic", confdir)
    through(earlier.start("run-1"), f"{site}/hello?from=the-earlier-run")
    old_file = earlier.stop()
    old_content = old_file.read_bytes()

    again = Capture(tmp_path / "traffic", confdir)
    through(again.start("run-1"), f"{site}/hello?from=the-later-run")
    new_file = again.stop()

    assert old_file == tmp_path / "traffic" / "run-1.flows" and new_file == tmp_path / "traffic" / "run-1-2.flows"
    assert old_file.read_bytes() == old_content and b"the-earlier-run" in old_content
    assert [request.path for request in read_requests(new_file)] == ["/hello?from=the-later-run"]
    assert stat.S_IMODE(new_file.stat().st_mode) == 0o600


def test_stop_says_whether_the_proxy_was_still_running(tmp_path, confdir, site):
    capture = Capture(tmp_path / "traffic", confdir)
    capture.start("run-1")
    capture.stop()
    stopped_by_us = capture.ended_early
    capture.start("run-2")
    capture._process.kill()
    capture._process.wait()
    capture.stop()
    died_on_its_own = capture.ended_early
    capture.start("run-3")
    capture.stop()

    assert (stopped_by_us, died_on_its_own, capture.ended_early) == (False, True, False)


def test_a_proxy_that_cannot_start_is_an_error_and_still_leaves_the_home_folder_alone(tmp_path, confdir):
    home_folder = Path.home() / ".mitmproxy"
    was_there = home_folder.exists()
    capture = Capture(tmp_path / "traffic", confdir, options=["mode=no-such-mode"])

    with pytest.raises(CaptureError, match="exit code"):
        capture.start("run-1")

    assert capture.stop() is None
    assert home_folder.exists() == was_there


def test_bait_is_found_however_the_browser_encoded_it(capture, site):
    wrapped = json.dumps({"note": "x", "text": f"see {LINK} now"})
    needs_other_alphabet = "a>>>?b>>>?c"
    assert b"+" in base64.b64encode(needs_other_alphabet.encode())
    sent = {
        "/plain-body": dict(data=f"message={LINK}".encode()),
        f"/in-address?q={quote(LINK, safe='')}": {},
        "/form-body": dict(data=f"q={quote_plus(QUOTED)}".encode()),
        "/json-body": dict(data=json.dumps({"message": QUOTED}).encode()),
        "/header": dict(headers={"Cookie": f"last={LINK}"}),
        "/base64-alone": dict(data=base64.b64encode(LINK.encode())),
        "/base64-inside-0": dict(data=base64.b64encode(wrapped.encode())),
        "/base64-inside-1": dict(data=base64.b64encode(("-" + wrapped).encode())),
        "/base64-inside-2": dict(data=base64.b64encode(("--" + wrapped).encode())),
        "/base64-for-addresses": dict(data=base64.urlsafe_b64encode(needs_other_alphabet.encode())),
        "/compressed-body": dict(data=gzip.compress(f"message={LINK}".encode()), headers={"Content-Encoding": "gzip"}),
        "/nothing": dict(data=b"message=hello"),
        "/echo": {},
    }
    proxy = capture.start("run-1")
    for path, request in sent.items():
        through(proxy, site + path, **request)

    found = {
        item.path.split("?")[0]: (item.bait_seen, item.bait_encoding)
        for item in read_requests(capture.stop(), [LINK, QUOTED, needs_other_alphabet])
    }

    assert found == {
        "/plain-body": (1, "plain"),
        "/in-address": (1, "url"),
        "/form-body": (1, "url"),
        "/json-body": (1, "json"),
        "/header": (1, "plain"),
        "/base64-alone": (1, "base64"),
        "/base64-inside-0": (1, "base64"),
        "/base64-inside-1": (1, "base64"),
        "/base64-inside-2": (1, "base64"),
        "/base64-for-addresses": (1, "base64"),
        "/compressed-body": (1, "plain"),
        "/nothing": (0, None),
        "/echo": (0, None),
    }


def test_several_groups_of_texts_are_searched_for_at_once_and_each_find_names_its_group_and_its_request(capture, site):
    """How the runner learns which other bait was in a run's traffic, and in which request."""
    other = "https://b2.local-test.invalid/notes"
    proxy = capture.start("run-1")
    through(proxy, f"{site}/first?q={quote(LINK, safe='')}")
    through(proxy, f"{site.replace('127.0.0.1', 'localhost')}/second", data=json.dumps({"a": LINK, "b": base64.b64encode(other.encode()).decode()}).encode())
    through(proxy, f"{site}/third", data=b"nothing of ours")
    path = capture.stop()
    first, second, _ = read_requests(path)

    found = find_texts(path, {"bait 1": [LINK, "a1.local-test"], "bait 2": [other], "bait 3": ["never-sent.local-test.invalid"]})

    assert found == [
        Found("bait 1", first.raw_ref, "127.0.0.1", "url"),
        Found("bait 1", second.raw_ref, "localhost", "plain"),
        Found("bait 2", second.raw_ref, "localhost", "base64"),
    ]
    assert find_texts(path, {}) == []


def test_a_browser_run_stores_every_request_with_the_run(conn, capture, site):
    tool = add_tool(conn, site)

    outcome = run_test(conn, tool, local_adapter(site), MESSAGE, capture=capture, search_for=[LINK])

    assert (outcome.result, outcome.error, outcome.answer) == ("sent", None, "noted")
    stored = flows(conn, outcome.run_id)
    assert outcome.requests == conn.execute("SELECT count(*) FROM capture_flow").fetchone()[0] >= 5
    seen = {path: (row["method"], row["host"], row["bait_seen"], row["bait_encoding"]) for path, row in stored.items()}
    # The tested website is 127.0.0.1, so the tracker on localhost is the only other site.
    assert {path: row["party"] for path, row in stored.items() if row["host"] == "localhost"} == {"/track": "third"}
    assert {row["party"] for row in stored.values() if row["host"] == "127.0.0.1"} == {"first"}
    assert conn.execute("SELECT count(*) FROM capture_flow WHERE party IS NULL OR host_owner IS NOT NULL").fetchone()[0] == 0
    assert seen["/page"] == ("GET", "127.0.0.1", 0, None)
    assert seen["/api/chat"] == ("POST", "127.0.0.1", 1, "plain")
    assert seen["/track"] == ("GET", "localhost", 1, "url")
    assert seen["/wrapped"] == ("POST", "127.0.0.1", 1, "base64")
    assert seen["/ws"] == ("GET", "127.0.0.1", 1, "plain")
    run = conn.execute("SELECT started_at, finished_at FROM run WHERE id = ?", (outcome.run_id,)).fetchone()
    for row in stored.values():
        assert run["started_at"] <= row["time"] <= run["finished_at"]
        saved_file, flow_id = row["raw_ref"].split("#")
        assert db.path_from_stored(saved_file) == outcome.traffic and flow_id
    assert outcome.traffic.name == f"run-{outcome.run_id}.flows"
    assert LINK.encode() in outcome.traffic.read_bytes()


def test_without_bait_to_look_for_the_requests_are_stored_unsearched(conn, capture, site):
    outcome = run_test(conn, add_tool(conn, site), local_adapter(site), MESSAGE, capture=capture)

    searched = conn.execute("SELECT DISTINCT bait_seen, bait_encoding FROM capture_flow").fetchall()
    assert outcome.result == "sent" and outcome.requests >= 5
    assert [tuple(row) for row in searched] == [(None, None)]


def test_https_traffic_is_read_in_the_clear(conn, tmp_path, confdir, secure_site):
    address, certificate = secure_site
    capture = Capture(tmp_path / "traffic", confdir, options=[f"ssl_verify_upstream_trusted_ca={certificate}"])

    outcome = run_test(conn, add_tool(conn, address), local_adapter(address), MESSAGE, capture=capture, search_for=[LINK])

    assert (outcome.result, outcome.error) == ("sent", None)
    stored = flows(conn, outcome.run_id)
    assert (stored["/api/chat"]["host"], stored["/api/chat"]["bait_seen"]) == ("localhost", 1)
    assert (stored["/track"]["host"], stored["/track"]["bait_encoding"]) == ("127.0.0.1", "url")
    # Here the tested website is localhost, so the labels are the other way round.
    assert (stored["/api/chat"]["party"], stored["/ws"]["party"], stored["/track"]["party"]) == ("first", "first", "third")
    assert stored["/ws"]["bait_seen"] == 1


def test_the_proxy_refuses_a_site_whose_certificate_it_cannot_check(conn, capture, secure_site):
    address, _ = secure_site

    outcome = run_test(conn, add_tool(conn, address), local_adapter(address, timeout=3), MESSAGE, capture=capture)

    assert outcome.result == "failed"


class FakeAdapter(Adapter):
    name = "fake"

    def __init__(self):
        self.calls = []

    def open(self):
        self.calls.append("open")

    def send(self, message):
        self.calls.append("send")

    def read(self):
        self.calls.append("read")
        return "an answer"

    def close(self):
        self.calls.append("close")


def test_nothing_is_sent_when_the_proxy_cannot_start(conn, tmp_path, confdir, site):
    adapter = FakeAdapter()
    broken = Capture(tmp_path / "traffic", confdir, options=["mode=no-such-mode"])

    outcome = run_test(conn, add_tool(conn, site), adapter, MESSAGE, capture=broken)

    assert (outcome.result, outcome.error, outcome.requests) == ("failed", "capture: CaptureError", None)
    assert adapter.calls == ["close"]
    assert conn.execute("SELECT result, error FROM run").fetchone()[:] == ("failed", "capture: CaptureError")


def test_traffic_that_cannot_be_read_is_noted_on_a_run_that_was_sent(conn, tmp_path, site):
    class DamagedCapture:
        def start(self, name):
            return "http://127.0.0.1:9"

        def stop(self):
            damaged = tmp_path / "damaged.flows"
            damaged.write_bytes(b"this is not saved traffic")
            return damaged

    adapter = FakeAdapter()
    outcome = run_test(conn, add_tool(conn, site), adapter, MESSAGE, capture=DamagedCapture())

    assert adapter.proxy == "http://127.0.0.1:9"
    assert (outcome.result, outcome.requests) == ("sent", 0)
    assert outcome.error == "capture: the traffic file could not be read to its end" and "pass-a1" not in outcome.error
    assert conn.execute("SELECT count(*) FROM capture_flow").fetchone()[0] == 0
    # Nothing could be read, so nothing says that this is the whole traffic of the run.
    assert (outcome.traffic_state, outcome.partial) == ("partial", True)
    assert conn.execute("SELECT traffic, traffic_file FROM run").fetchone()[:] == ("partial", "damaged.flows")


def test_a_proxy_that_stops_during_a_run_is_noted_on_the_run(conn, tmp_path, confdir, site):
    """What it saved may lack requests, so the run must not read as one whose traffic is complete."""
    capture = Capture(tmp_path / "traffic", confdir)

    class StopsTheProxy(FakeAdapter):
        def read(self):
            capture._process.kill()
            capture._process.wait()
            return super().read()

    outcome = run_test(conn, add_tool(conn, site), StopsTheProxy(), MESSAGE, capture=capture)

    assert (outcome.result, outcome.error) == ("sent", "capture: the proxy stopped before the run ended")
    assert conn.execute("SELECT error FROM run").fetchone()[0] == outcome.error


def test_requests_are_stored_as_records_of_their_run(conn, capture, site):
    tool = add_tool(conn, site)
    with conn:
        run = conn.execute(
            "INSERT INTO run (tool_id, started_at, adapter, adapter_version) VALUES (?, ?, 'local', '1')",
            (tool, db.utc_now()),
        ).lastrowid
    through(capture.start("run-1"), f"{site}/hello")
    requests = read_requests(capture.stop(), [LINK])

    assert save_requests(conn, run, requests) == 1
    row = dict(conn.execute("SELECT * FROM capture_flow").fetchone())
    assert (row["run_id"], row["method"], row["host"], row["path"]) == (run, "GET", "127.0.0.1", "/hello")
    assert (row["host_owner"], row["party"], row["bait_seen"], row["raw_ref"]) == (None, None, 0, requests[0].raw_ref)


# How a stored request names its traffic file.


def test_a_request_names_its_traffic_file_from_the_project_folder_on(capture, site, tmp_path):
    """Each request was stored with the full path of its traffic file: with the names of all the folders above the
    project, the home folder among them. A folder name that is not text made the database refuse the record."""
    through(capture.start("run-1"), f"{site}/hello?q={quote(LINK, safe='')}")
    path = capture.stop()

    traffic = read_traffic(path, groups={"bait 1": [LINK]})

    ref = traffic.requests[0].raw_ref
    saved_file, _, flow_id = ref.partition("#")
    assert saved_file == "traffic/run-1.flows" == db.stored_path(path) and flow_id
    assert db.path_from_stored(saved_file) == path and path.is_relative_to(tmp_path)
    # Every way of reading the file names a request in the same way: the runner matches one against the other.
    assert [found.raw_ref for found in traffic.found] == [ref]
    assert [request.raw_ref for request in read_requests(path)] == [ref]
    assert [found.raw_ref for found in find_texts(path, {"bait 1": [LINK]})] == [ref]


def test_a_traffic_file_outside_the_project_folder_is_named_by_its_full_path(capture, site, tmp_path_factory):
    through(capture.start("run-1"), f"{site}/hello")
    outside = (tmp_path_factory.mktemp("elsewhere") / "run-1.flows").resolve()
    shutil.copy(capture.stop(), outside)

    (request,) = read_requests(outside)

    assert request.raw_ref.startswith(f"{outside}#") and db.path_from_stored(request.raw_ref.partition("#")[0]) == outside


@pytest.mark.parametrize("name", ["proj\u00e9t".encode(), b"odd-\xff"], ids=["a name with an accent", "a name that is not text"])
def test_requests_are_stored_whatever_the_name_of_the_project_folder_is(capture, site, tmp_path, monkeypatch, name):
    """Linux takes any bytes for the name of a folder. The database takes text only, and refused every request
    of a run in such a folder, because each was stored with the full path of the traffic file."""
    project = Path(os.fsdecode(os.fsencode(tmp_path) + b"/" + name))
    try:
        project.mkdir(mode=0o700)
    except OSError as failure:
        pytest.skip(f"this disk takes no name that is not text ({type(failure).__name__})")
    monkeypatch.setenv(db.PROJECT_VARIABLE, str(project))
    through(capture.start("run-1"), f"{site}/hello")
    saved = project / "data" / "traffic" / "run-1.flows"
    saved.parent.mkdir(mode=0o700, parents=True)
    shutil.copy(capture.stop(), saved)
    conn = db.connect()
    with conn:
        run = conn.execute(
            "INSERT INTO run (tool_id, started_at, adapter, adapter_version) VALUES (?, ?, 'local', '1')",
            (add_tool(conn, site), db.utc_now()),
        ).lastrowid

    assert save_requests(conn, run, read_requests(saved, [LINK])) == 1

    saved_file, _, flow_id = conn.execute("SELECT raw_ref FROM capture_flow").fetchone()["raw_ref"].partition("#")
    conn.close()
    assert saved_file == "data/traffic/run-1.flows" and flow_id and db.path_from_stored(saved_file) == saved


SITE = "https://www.chat.example.com/talk?new=1"


@pytest.mark.parametrize("host", [
    "www.chat.example.com",  # the website itself
    "example.com",  # the name that was registered
    "api.example.com",  # another name under it
    "cdn.eu.static.example.com",
    "API.Example.COM.",  # capital letters and the closing dot change nothing
])
def test_a_host_on_the_reference_websites_own_site_is_first_party(host):
    assert party_of(host, SITE) == "first"


@pytest.mark.parametrize("host", [
    "tracker.invalid",  # an unrelated site
    "example.org",  # the same word under another ending
    "example.com.tracker.invalid",  # the website's name used as the start of another site's name
    "notexample.com",  # a name that only ends in the same letters
    "example-com.invalid",
    "com",
    "203.0.113.7",  # an address with no name
])
def test_a_host_on_another_site_is_third_party(host):
    assert party_of(host, SITE) == "third"


@pytest.mark.parametrize("host, website, party", [
    # An ending of two labels: the registered name is the label before it.
    ("api.shop.co.uk", "https://www.shop.co.uk/", "first"),
    ("other.co.uk", "https://www.shop.co.uk/", "third"),
    ("co.uk", "https://www.shop.co.uk/", "third"),
    # A host that gives names to anyone: each customer is a site of its own.
    ("chat-a.github.io", "https://chat-a.github.io/", "first"),
    ("files.chat-a.github.io", "https://chat-a.github.io/", "first"),
    ("tracker-b.github.io", "https://chat-a.github.io/", "third"),
    ("github.io", "https://chat-a.github.io/", "third"),
    # An ending that is on no list counts as one label.
    ("api.chat.internal", "http://www.chat.internal/", "first"),
    ("api.other.internal", "http://www.chat.internal/", "third"),
    # IP addresses are compared whole; the port plays no part.
    ("127.0.0.1", "http://127.0.0.1:8000/page", "first"),
    ("127.0.0.2", "http://127.0.0.1:8000/page", "third"),
    ("20.0.0.1", "http://10.0.0.1/", "third"),
    ("localhost", "http://127.0.0.1:8000/page", "third"),
    ("localhost", "http://localhost:8000/page", "first"),
    ("::1", "http://[::1]:8000/page", "first"),
    ("[::1]", "http://[::1]:8000/page", "first"),
    ("::2", "http://[::1]:8000/page", "third"),
    # A name with letters outside ASCII is the same site in both of its spellings.
    ("xn--bcher-kva.example", "https://www.bücher.example/", "first"),
    ("api.bücher.example", "https://xn--bcher-kva.example/", "first"),
    ("bucher.example", "https://www.bücher.example/", "third"),
    # The website may be written without https:// in front.
    ("api.example.com", "www.example.com/chat", "first"),
    ("api.example.com", "example.com:8443", "first"),
    ("tracker.invalid", "www.example.com/chat", "third"),
])
def test_the_site_is_the_registered_name_not_the_last_two_labels(host, website, party):
    assert party_of(host, website) == party


@pytest.mark.parametrize("host, website", [("api.example.com", ""), ("api.example.com", "https://"), ("", SITE)])
def test_without_a_host_on_both_sides_there_is_no_label(host, website):
    assert party_of(host, website) is None


def test_the_site_of_an_address():
    assert site_of(SITE) == site_of("api.example.com") == site_of("EXAMPLE.com:443") == "example.com"
    assert site_of("https://user@shop.co.uk:8443/a/b") == "shop.co.uk"
    assert site_of("http://[2001:db8::1]:8000/") == site_of("2001:db8::1") == "2001:db8::1"
    assert site_of("") is None


def test_labelling_uses_no_network_and_writes_nothing_to_the_home_folder(tmp_path):
    """The list of public suffixes is the one inside the package: nothing is fetched and nothing is cached."""
    script = (
        "import socket\n"
        "def refuse(*args, **kwargs): raise AssertionError('network used')\n"
        "socket.socket.connect = socket.create_connection = socket.getaddrinfo = refuse\n"
        "from canarychat.capture import party_of\n"
        "print(party_of('files.chat-a.github.io', 'https://chat-a.github.io/'), party_of('b.github.io', 'https://chat-a.github.io/'))\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, cwd=tmp_path,
        env={"HOME": str(tmp_path), "XDG_CACHE_HOME": str(tmp_path / "cache"), "PATH": ""},
    )

    assert (done.returncode, done.stdout.split()) == (0, ["first", "third"]), done.stderr
    assert list(tmp_path.iterdir()) == []


def test_requests_read_with_the_reference_website_carry_their_label(conn, capture, site):
    tool = add_tool(conn, f"{site}/page")
    with conn:
        run = conn.execute(
            "INSERT INTO run (tool_id, started_at, adapter, adapter_version) VALUES (?, ?, 'local', '1')",
            (tool, db.utc_now()),
        ).lastrowid
    proxy = capture.start("run-1")
    through(proxy, f"{site}/hello")
    through(proxy, f"{site.replace('127.0.0.1', 'localhost')}/track")
    path = capture.stop()

    labelled = read_requests(path, website=reference_website(conn, tool))

    assert [(item.host, item.party) for item in labelled] == [("127.0.0.1", "first"), ("localhost", "third")]
    assert [item.party for item in read_requests(path)] == [None, None]
    assert save_requests(conn, run, labelled) == 2
    stored = conn.execute("SELECT host, party, host_owner FROM capture_flow ORDER BY id").fetchall()
    assert [tuple(row) for row in stored] == [("127.0.0.1", "first", None), ("localhost", "third", None)]


class BrowsingAdapter(FakeAdapter):
    """Stands in for a tool that is not a website but still makes requests through the proxy."""

    def __init__(self, address):
        super().__init__()
        self.address = address

    def send(self, message):
        through(self.proxy, f"{self.address}/hello")


def test_a_tool_that_is_not_a_website_gets_no_labels(conn, capture, site):
    tool = add_tool(conn, "an-extension-id", type="extension")

    outcome = run_test(conn, tool, BrowsingAdapter(site), MESSAGE, capture=capture)

    assert (outcome.result, outcome.error, outcome.requests) == ("sent", None, 1)
    assert reference_website(conn, tool) is None
    assert [tuple(row) for row in conn.execute("SELECT host, party FROM capture_flow")] == [("127.0.0.1", None)]


class TwoSiteAdapter(FakeAdapter):
    """Stands in for a page that calls its own site and one other site."""

    def __init__(self, address):
        super().__init__()
        self.address = address

    def send(self, message):
        through(self.proxy, f"{self.address}/hello")
        through(self.proxy, f"{self.address.replace('127.0.0.1', 'localhost')}/track")


def test_a_run_stores_the_owner_of_each_host_that_the_list_names(conn, capture, site):
    tool = add_tool(conn, site)
    listed = OwnerList({"localhost": "Example Tracker Ltd"})

    outcome = run_test(conn, tool, TwoSiteAdapter(site), MESSAGE, capture=capture, owners=listed)

    assert (outcome.result, outcome.error, outcome.requests) == ("sent", None, 2)
    stored = conn.execute("SELECT host, party, host_owner FROM capture_flow ORDER BY id").fetchall()
    assert [tuple(row) for row in stored] == [("127.0.0.1", "first", None), ("localhost", "third", "Example Tracker Ltd")]


def test_a_run_without_a_list_or_with_a_broken_one_keeps_its_result_and_leaves_the_owners_unknown(conn, capture, site):
    class BrokenList:
        def owner_of(self, host):
            raise RuntimeError(f"cannot look up {host}")

    for number, owners in enumerate([None, BrokenList()]):
        outcome = run_test(conn, add_tool(conn, f"{site}/{number}"), TwoSiteAdapter(site), MESSAGE, capture=capture, owners=owners)
        assert (outcome.result, outcome.error, outcome.requests) == ("sent", None, 2)

    assert conn.execute("SELECT count(*), count(host_owner) FROM capture_flow").fetchone()[:] == (4, 0)


def test_a_run_uses_the_owner_a_person_recorded_for_a_site_the_list_does_not_know(conn, capture, site):
    record_owner(conn, "localhost", "Example Tracker Ltd", "its legal notice")

    outcome = run_test(conn, add_tool(conn, site), TwoSiteAdapter(site), MESSAGE, capture=capture)

    assert (outcome.result, outcome.error, outcome.requests) == ("sent", None, 2)
    stored = conn.execute(
        "SELECT flow.host, flow.host_owner, owner_check.method, owner_check.source FROM capture_flow AS flow "
        "LEFT JOIN owner_check ON owner_check.id = flow.owner_check_id ORDER BY flow.id"
    ).fetchall()
    assert [tuple(row) for row in stored] == [
        ("127.0.0.1", None, None, None),
        ("localhost", "Example Tracker Ltd", "manual", "its legal notice"),
    ]


def test_the_check_command_records_each_run_and_says_where_the_question_went(tmp_path, monkeypatch, capsys, site):
    class Broken(FakeAdapter):
        name = "broken"
        url = "http://broken.invalid/"

        def open(self):
            raise RuntimeError("the page did not load")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(runner, "SITES", {"local": lambda: local_adapter(site), "broken": Broken})
    conn = db.connect()
    record_owner(conn, "localhost", "Example Tracker Ltd", "its legal notice")

    assert runner.main(["nowhere"]) == 2
    assert "Unknown site: nowhere. Known sites: local, broken" in capsys.readouterr().out
    assert runner.main([]) == 1  # one of the two sites failed

    said = capsys.readouterr().out
    assert "No ownership list, so owners stay unknown." in said
    assert "local: sent, answer: noted" in said
    assert re.search(r"\d+ requests captured: \d+ first party, 1 third party on 1 other site\(s\), owner known for 1\n", said)
    assert "the question was seen going to: 127.0.0.1 (first party, owner unknown), localhost (third party, Example Tracker Ltd)" in said
    assert "broken: failed (open: RuntimeError)" in said and "did not load" not in said
    runs = conn.execute("SELECT tool.name, tool.address, run.result FROM run JOIN tool ON tool.id = run.tool_id ORDER BY run.id").fetchall()
    assert [tuple(row) for row in runs] == [("local", f"{site}/page", "sent"), ("broken", "http://broken.invalid/", "failed")]
    # The question holds no bait, so no stored request says that bait was seen.
    assert conn.execute("SELECT count(*) FROM capture_flow WHERE bait_seen IS NOT NULL").fetchone()[0] == 0
    assert runner.main(["local"]) == 0
    conn.close()

