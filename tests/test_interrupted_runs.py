"""Runs that end before their time: stopped by hand, a crashed browser, a proxy that stops, a program that is killed.

What was captured until then must end up in the database, the run must be marked interrupted, its traffic
partial, and the traffic file must stay as it was. Partial traffic is never reported as complete.

The websites are small pages served from this machine, opened in a real browser through the real capture
proxy, or stand-ins that only remember what they were given. Every link is made up, on a host that cannot
resolve. Where the program runs as a process of its own, to be stopped by a real signal, its websites are
replaced before anything runs, so that no real website can be contacted.
"""

import hashlib
import os
import signal
import socket
import sqlite3
import stat
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from mitmproxy.exceptions import FlowReadException
from playwright.sync_api import Error as PlaywrightError
from test_bait_sending import FakeSite, NoCapture, local_setup, local_site, serve
from test_canarytokens import HOST, link, token
from test_capture import through

from canarychat import canarytokens, capture as capture_module, db, runner
from canarychat.adapters import Adapter
from canarychat.adapters.sites import SITES
from canarychat.adapters.web import NoAnswer
from canarychat.canarytokens import load, site_bait
from canarychat.capture import Capture, InUse, at_rest, find_texts, read_requests, read_traffic
from canarychat.reports import build_report
from canarychat.runner import (
    PROXY_STOPPED, STORED_LATER, TRAFFIC_CUT_OFF, RunInterrupted, recover_runs, run_test, unstored_runs,
)

CONTROL = 0
DEEPAI = list(SITES).index("deepai") + 2  # the number in the made-up link of this website


def wait_until(condition, seconds=20.0, what="the condition"):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.05)
    raise AssertionError(f"{what} did not come true in {seconds} seconds")


def message_arrived(server):
    """The page sent the message to its own server and to its tracker, and both requests are answered."""
    got = "\n".join(server.received)
    return "/api/chat " in got and "/track?q=" in got


def in_use(path):
    try:
        with at_rest(path):
            return False
    except InUse:
        return True


def fingerprint(path):
    status = path.stat()
    return hashlib.sha256(path.read_bytes()).hexdigest(), status.st_size, stat.S_IMODE(status.st_mode)


def database(tmp_path):
    return db.connect(tmp_path / "data" / "canarychat.sqlite")


def the_run(conn, run_id=1):
    return dict(conn.execute("SELECT * FROM run WHERE id = ?", (run_id,)).fetchone())


def bait_seen_by(conn, run_id=1):
    rows = conn.execute("SELECT host, path, party FROM capture_flow WHERE run_id = ? AND bait_seen = 1", (run_id,))
    return {(row["host"], row["path"].split("?")[0], row["party"]) for row in rows}


def stored_requests(conn, run_id=1):
    """The requests stored with a run, each named by its ID inside the traffic file."""
    rows = conn.execute("SELECT raw_ref FROM capture_flow WHERE run_id = ? ORDER BY id", (run_id,))
    return [row["raw_ref"].rpartition("#")[2] for row in rows]


def requests_in(traffic):
    return [request.raw_ref.rpartition("#")[2] for request in read_traffic(traffic).requests]


OWN_SERVER_AND_TRACKER = {("127.0.0.1", "/api/chat", "first"), ("localhost", "/track", "third")}


@pytest.fixture
def website():
    server = serve()
    yield server
    server.shutdown()
    server.server_close()


def set_up(tmp_path, monkeypatch, adapter):
    """A folder with a stored setup and a recorded self-test, where deepai is this adapter. Gives its traffic file."""
    local_setup(tmp_path, monkeypatch, {"deepai": adapter})
    return tmp_path / "data" / "traffic" / "run-1.flows"


def waits_for_an_answer_that_never_comes(server, seconds=60):
    return local_site(server, "deepai", answer=".never-shown", timeout=seconds)


# Stopped by hand.


def test_a_run_that_is_stopped_by_hand_keeps_what_was_captured_and_is_marked_interrupted(tmp_path, monkeypatch, capsys, website):
    class StoppedWhileItWaits(waits_for_an_answer_that_never_comes(website)):
        def read(self):
            wait_until(lambda: message_arrived(website), what="the message")
            self.page.wait_for_timeout(300)
            raise KeyboardInterrupt  # Ctrl-C, while the run waits for the answer

    traffic = set_up(tmp_path, monkeypatch, StoppedWhileItWaits)
    capsys.readouterr()

    assert runner.main(["--send-bait", "all"]) == 130

    output = capsys.readouterr().out
    assert "Stopped by hand: run 1 is marked interrupted (read: stopped by hand)." in output
    assert "captured until then are stored with it, as partial traffic: there may have been more" in output
    assert FakeSite.opened == []  # the command ended there: no other website was opened
    conn = database(tmp_path)
    run = the_run(conn)
    assert (run["result"], run["error"], run["interrupted"], run["traffic"]) == (None, "read: stopped by hand", "by_hand", "partial")
    assert run["started_at"] <= run["finished_at"] and run["traffic_file"] == "data/traffic/run-1.flows"
    # Every request that was captured is stored, the two that carried the link among them.
    stored = stored_requests(conn)
    assert stored == requests_in(traffic) and len(stored) >= 3
    assert bait_seen_by(conn) == OWN_SERVER_AND_TRACKER
    # The link was typed, so it counts as used, and the run has no answer.
    assert conn.execute("SELECT bait_id IS NOT NULL, answer FROM message WHERE run_id = 1").fetchone()[:] == (1, None)
    report = build_report(conn)
    conn.close()
    assert "| Tests: complete | 0 |" in report and "| Tests: incomplete | 1 |" in report
    assert (
        "incomplete | interrupted: the run was stopped by hand before it ended; read: stopped by hand; its bait counts as used; "
        f"its traffic is partial: {len(stored)} request(s) are stored and there may have been more |"
    ) in report
    assert "Partial traffic: run 1 (local/deepai)." in report
    assert "madeup" not in output + report and HOST not in output + report
    assert not in_use(traffic)  # the proxy is gone and the file is let go


class StepsAdapter(Adapter):
    """A stand-in whose given step is where the Ctrl-C arrives."""

    name = "steps"

    def __init__(self, stop_at=None, stop=KeyboardInterrupt):
        self.stop_at, self.stop, self.calls = stop_at, stop, []

    def _step(self, step):
        self.calls.append(step)
        if step == self.stop_at:
            raise self.stop()

    def open(self):
        self._step("open")

    def check(self):
        self._step("check")

    def send(self, message):
        self._step("send")

    def read(self):
        self._step("read")
        return "an answer"

    def close(self):
        self._step("close")


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / "test.sqlite")
    yield connection
    connection.close()


@pytest.fixture
def tool(conn):
    with conn:
        return conn.execute(
            "INSERT INTO tool (name, type, address, tool_group, status, added_at) "
            "VALUES ('local', 'website', 'http://127.0.0.1:1/chat', 'target', 'active', '2026-12-01')"
        ).lastrowid


@pytest.mark.parametrize("step, typed", [("open", 0), ("check", 0), ("send", 1), ("read", 1)])
def test_a_stop_at_any_step_is_recorded_with_the_step_and_ends_the_command(conn, tool, step, typed):
    from test_runner import canary_link, link_bait

    bait = link_bait(conn, "tool", "own")
    adapter = StepsAdapter(stop_at=step)

    with pytest.raises(RunInterrupted) as stopped:
        run_test(conn, tool, adapter, f"Read {canary_link('own')}", bait_id=bait)

    outcome = stopped.value.outcome
    assert isinstance(stopped.value, KeyboardInterrupt)  # uncaught, it ends the program as the Ctrl-C would have
    assert adapter.calls[-1] == "close"
    assert (outcome.result, outcome.error, outcome.interrupted, outcome.succeeded) == (None, f"{step}: stopped by hand", "by_hand", False)
    run = the_run(conn, outcome.run_id)
    assert (run["result"], run["error"], run["interrupted"], run["traffic"]) == (None, f"{step}: stopped by hand", "by_hand", None)
    assert run["finished_at"] is not None
    # The link counts as used from the moment it could have been typed, and not before.
    assert conn.execute("SELECT count(*) FROM message").fetchone()[0] == typed
    assert "local-test" not in str(stopped.value) and "local-test" not in repr(outcome)


def test_another_way_to_end_the_program_is_recorded_like_a_stop_by_hand_and_passed_on_as_it_was(conn, tool):
    with pytest.raises(SystemExit) as passed_on:
        run_test(conn, tool, StepsAdapter(stop_at="read", stop=lambda: SystemExit(7)), "hello")

    assert passed_on.value.code == 7
    run = the_run(conn)
    assert (run["result"], run["error"], run["interrupted"]) == (None, "read: stopped by hand", "by_hand")


def test_a_run_that_fails_in_the_ordinary_way_is_not_interrupted_and_its_traffic_is_complete(tmp_path, monkeypatch, website):
    """No answer came, but the browser and the proxy were closed in order: the requests are all that the run made."""
    traffic = set_up(tmp_path, monkeypatch, waits_for_an_answer_that_never_comes(website, seconds=2))
    conn = database(tmp_path)
    entries = load(tmp_path / "data" / "canarytokens.toml", hosts=[HOST])

    outcome = runner.send_bait(conn, "deepai", site_bait(conn, entries, "deepai"), runner.SITES["deepai"](), Capture())

    run = the_run(conn)
    assert (run["result"], run["error"], run["interrupted"], run["traffic"]) == ("failed", f"read: {NoAnswer.__name__}", None, "complete")
    assert (outcome.traffic_state, outcome.partial, outcome.interrupted) == ("complete", False, None)
    assert bait_seen_by(conn) == OWN_SERVER_AND_TRACKER
    report = build_report(conn)
    conn.close()
    assert "| Tests: failed | 1 |" in report and "partial" not in report.split("## 6.")[1].split("## 7.")[0]
    assert not in_use(traffic)


# The program, run as a process of its own, so that a real signal can stop it or kill it.

PROGRAM = """
import sys
from canarychat import canarytokens, runner
from canarychat.adapters import Adapter
from canarychat.adapters.web import WebAdapter


class Local(WebAdapter):
    name = "local/deepai"
    url = sys.argv[2]
    input = "#box"
    answer = ".never-shown"  # the page shows no such thing, so the run waits for an answer until it is stopped
    channel = None

    def __init__(self):
        super().__init__(timeout=60, settle=0.5)


class NotThere(Adapter):
    def open(self):
        with open("opened.txt", "a") as notes:
            notes.write(self.site + "\\n")
        raise RuntimeError("not there")

    send = read = close = lambda self, *given: None


canarytokens.TOKEN_HOSTS = (sys.argv[1],)
runner.SITES = {
    site: Local if site == "deepai" else type(f"NotThere_{site}", (NotThere,), {"name": f"{site}.invalid/chat", "url": f"https://{site}.invalid/chat", "site": site})
    for site in runner.SITES
}
sys.exit(runner.main(sys.argv[3:]))
"""


def start_the_program(tmp_path, website, *arguments):
    """Start a command in a new process with a process group of its own, as a terminal would."""
    address = f"http://127.0.0.1:{website.server_port}/chat"
    return subprocess.Popen(
        [sys.executable, "-c", PROGRAM, HOST, address, *arguments],
        cwd=tmp_path, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
    )


def ended(program, seconds=60):
    try:
        output, errors = program.communicate(timeout=seconds)
    except subprocess.TimeoutExpired:
        os.killpg(program.pid, signal.SIGKILL)
        program.communicate()
        raise AssertionError("the program did not end") from None
    assert "Traceback" not in errors, errors
    return program.returncode, output


def stop_ctrl_c(program):
    os.killpg(program.pid, signal.SIGINT)  # a terminal sends it to the program and to everything it started


def stop_kill(program):
    os.kill(program.pid, signal.SIGTERM)  # the plain kill command


def stop_closed_terminal(program):
    os.killpg(program.pid, signal.SIGHUP)


@pytest.mark.parametrize("stop", [stop_ctrl_c, stop_kill, stop_closed_terminal])
def test_a_real_signal_in_the_middle_of_a_browser_run_stores_its_traffic_before_the_program_ends(tmp_path, monkeypatch, website, stop):
    traffic = set_up(tmp_path, monkeypatch, waits_for_an_answer_that_never_comes(website))
    program = start_the_program(tmp_path, website, "--send-bait", "all")
    try:
        wait_until(lambda: message_arrived(website), seconds=40, what="the message")
        time.sleep(0.5)
        stop(program)
        code, output = ended(program)
    finally:
        if program.poll() is None:
            os.killpg(program.pid, signal.SIGKILL)

    assert code == 130 and "Stopped by hand: run 1 is marked interrupted (read: stopped by hand)." in output
    assert not (tmp_path / "opened.txt").exists()  # no other website was opened afterwards
    wait_until(lambda: not in_use(traffic), what="the end of the proxy")
    conn = database(tmp_path)
    run = the_run(conn)
    assert (run["result"], run["error"], run["interrupted"], run["traffic"]) == (None, "read: stopped by hand", "by_hand", "partial")
    # The proxy was stopped by the runner, after the browser, so it wrote every request: the file is whole.
    stored = stored_requests(conn)
    assert stored == requests_in(traffic) and len(stored) >= 3
    assert bait_seen_by(conn) == OWN_SERVER_AND_TRACKER
    assert unstored_runs(conn) == [] and recover_runs(conn) == []  # nothing is left for a later command
    assert "| Tests: complete | 0 |" in build_report(conn)
    conn.close()
    assert "madeup" not in output and HOST not in output


# A browser that crashes.


def crash_the_browser(adapter):
    with pytest.raises(PlaywrightError):
        adapter._browser.new_browser_cdp_session().send("Browser.crash")


def crash_the_page(adapter):
    with pytest.raises(PlaywrightError):
        adapter.page.goto("chrome://crash", timeout=5000)


@pytest.mark.parametrize("crash", [crash_the_browser, crash_the_page])
def test_a_browser_that_crashes_during_a_run_leaves_its_requests_and_the_run_is_marked_interrupted(tmp_path, monkeypatch, capsys, website, crash):
    class Crashes(waits_for_an_answer_that_never_comes(website)):
        def read(self):
            wait_until(lambda: message_arrived(website), what="the message")
            self.page.wait_for_timeout(300)
            crash(self)
            return super().read()

    traffic = set_up(tmp_path, monkeypatch, Crashes)
    capsys.readouterr()

    assert runner.main(["--send-bait", "deepai"]) == 1

    output = capsys.readouterr().out
    assert "deepai: run 1, failed (read: TargetClosedError)" in output
    assert "This is partial traffic: there may have been requests that are not stored" in output
    conn = database(tmp_path)
    run = the_run(conn)
    assert (run["result"], run["error"], run["interrupted"], run["traffic"]) == ("failed", "read: TargetClosedError", "browser_crash", "partial")
    stored = stored_requests(conn)
    assert stored == requests_in(traffic) and len(stored) >= 3
    assert bait_seen_by(conn) == OWN_SERVER_AND_TRACKER
    assert conn.execute("SELECT count(*) FROM message WHERE run_id = 1").fetchone()[0] == 1  # the link is used up
    report = build_report(conn)
    conn.close()
    assert "| Tests: complete | 0 |" in report and "| Tests: failed | 1 |" in report
    assert "failed | read: TargetClosedError; interrupted: the browser crashed during the run; its bait counts as used; its traffic is partial: " in report
    assert "Partial traffic: run 1 (local/deepai)." in report
    assert "madeup" not in output + report
    assert not in_use(traffic)


def test_an_adapter_that_cannot_say_whether_it_crashed_is_an_ordinary_failure(conn, tool):
    class Unsure(StepsAdapter):
        def crashed(self):
            raise RuntimeError("cannot tell")

    outcome = run_test(conn, tool, Unsure(stop_at="read", stop=RuntimeError), "hello")

    assert (outcome.result, outcome.error, outcome.interrupted) == ("failed", "read: RuntimeError", None)


# A proxy that stops.


def test_a_proxy_that_is_killed_during_a_run_leaves_the_requests_it_had_saved_as_partial_traffic(tmp_path, monkeypatch, capsys, website):
    killed = []

    class ProxyDies(local_site(website, "deepai")):
        def read(self):
            answer = super().read()  # the answer is on the page: the message went out through the proxy
            wait_until(lambda: message_arrived(website), what="the message")
            self.page.wait_for_timeout(300)
            proxy = self.capture._process
            proxy.kill()
            proxy.wait()
            killed.append(proxy.returncode)
            return answer

    class RememberedCapture(Capture):
        def start(self, name):
            ProxyDies.capture = self
            return super().start(name)

    traffic = set_up(tmp_path, monkeypatch, ProxyDies)
    monkeypatch.setattr(runner, "Capture", RememberedCapture)
    capsys.readouterr()

    assert runner.main(["--send-bait", "deepai"]) == 1

    output = capsys.readouterr().out
    assert killed == [-signal.SIGKILL]
    assert f"deepai: run 1, sent ({PROXY_STOPPED})" in output
    assert "This is partial traffic: there may have been requests that are not stored, so the list can lack hosts." in output
    conn = database(tmp_path)
    run = the_run(conn)
    assert (run["result"], run["error"], run["interrupted"], run["traffic"]) == ("sent", PROXY_STOPPED, None, "partial")
    assert bait_seen_by(conn) == OWN_SERVER_AND_TRACKER  # written to the file as each request was done
    stored = conn.execute("SELECT count(*) FROM capture_flow WHERE run_id = 1").fetchone()[0]
    report = build_report(conn)
    conn.close()
    # The message went out, an answer came and the link was found, and still the test is not complete.
    assert "| Tests: complete | 0 |" in report and "| Tests: incomplete | 1 |" in report
    assert f"incomplete | {PROXY_STOPPED}; its traffic is partial: {stored} request(s) are stored and there may have been more |" in report
    assert not in_use(traffic)


def test_nothing_is_typed_once_the_proxy_has_stopped_and_the_link_stays_unused(tmp_path, monkeypatch, capsys):
    class ProxyDiesFirst(FakeSite.for_name("deepai")):
        def check(self):
            self.capture._process.kill()
            self.capture._process.wait()

    class RememberedCapture(Capture):
        def start(self, name):
            ProxyDiesFirst.capture = self
            return super().start(name)

    set_up(tmp_path, monkeypatch, ProxyDiesFirst)
    monkeypatch.setattr(runner, "Capture", RememberedCapture)
    capsys.readouterr()

    assert runner.main(["--send-bait", "deepai"]) == 1

    assert f"deepai: run 1, failed (check: ProxyStopped; {PROXY_STOPPED})" in capsys.readouterr().out
    assert FakeSite.received == {}  # the message was not given to the website
    conn = database(tmp_path)
    run = the_run(conn)
    assert (run["result"], run["interrupted"], run["traffic"]) == ("failed", None, "partial")
    assert conn.execute("SELECT (SELECT count(*) FROM message) + (SELECT count(*) FROM capture_flow)").fetchone()[0] == 0
    entries = load(tmp_path / "data" / "canarytokens.toml", hosts=[HOST])
    assert site_bait(conn, entries, "deepai").link == link(DEEPAI)  # it can still be sent
    conn.close()


@pytest.fixture
def confdir(tmp_path_factory):
    return tmp_path_factory.mktemp("mitmproxy")


def saved_requests(tmp_path, confdir, website, paths):
    """A real traffic file that holds these requests, made by the proxy and closed in order."""
    capture = Capture(tmp_path / "made", confdir)
    proxy = capture.start("whole")
    for path in paths:
        through(proxy, f"http://127.0.0.1:{website.server_port}{path}")
    whole = capture.stop()
    capture.release()
    return whole


def test_a_traffic_file_that_is_cut_off_in_the_middle_of_a_request_gives_every_request_before_it(tmp_path, confdir, website):
    """What a proxy leaves that was killed while it wrote."""
    whole = saved_requests(tmp_path, confdir, website, [f"/page-{number}?q={token(CONTROL) if number == 2 else 'x'}" for number in range(1, 6)])
    cut = tmp_path / "cut.flows"
    cut.write_bytes(whole.read_bytes()[:-40])

    traffic = read_traffic(cut, [token(CONTROL)], groups={"control": [token(CONTROL)]})

    assert [request.path.split("?")[0] for request in traffic.requests] == ["/page-1", "/page-2", "/page-3", "/page-4"]
    assert [request.bait_seen for request in traffic.requests] == [0, 1, 0, 0]
    assert [(found.group, found.raw_ref) for found in traffic.found] == [("control", traffic.requests[1].raw_ref)]
    assert traffic.cut_off
    # The whole file reads the same, with its last request and without the mark.
    complete = read_traffic(whole)
    assert len(complete.requests) == 5 and not complete.cut_off
    # Where a list must be whole or not given at all, the cut-off file is an error.
    for strict in (lambda: read_requests(cut), lambda: find_texts(cut, {"control": [token(CONTROL)]})):
        with pytest.raises(FlowReadException):
            strict()
    # An empty file is a proxy that wrote nothing: no request, and nothing that says more were there.
    empty = tmp_path / "empty.flows"
    empty.write_bytes(b"")
    assert read_traffic(empty) == capture_module.Traffic([], [], False)


class SavedCapture:
    """Stands in for the proxy of a run whose traffic file is already there."""

    def __init__(self, path, ended_early=False):
        self.path, self.ended_early = path, ended_early

    def start(self, name):
        return None

    def stop(self):
        return self.path


def test_the_requests_of_a_cut_off_traffic_file_are_stored_and_marked_partial(tmp_path, confdir, website, conn, tool):
    whole = saved_requests(tmp_path, confdir, website, ["/one", "/two", "/three"])
    cut = tmp_path / "cut.flows"
    cut.write_bytes(whole.read_bytes()[:-40])
    before = fingerprint(cut)

    outcome = run_test(conn, tool, StepsAdapter(), "hello", capture=SavedCapture(cut))

    assert (outcome.result, outcome.error, outcome.requests, outcome.traffic_state) == ("sent", TRAFFIC_CUT_OFF, 2, "partial")
    run = the_run(conn)
    assert (run["result"], run["error"], run["traffic"], run["traffic_file"]) == ("sent", TRAFFIC_CUT_OFF, "partial", "cut.flows")
    assert [row["path"] for row in conn.execute("SELECT path FROM capture_flow ORDER BY id")] == ["/one", "/two"]
    assert fingerprint(cut) == before  # read, and left as it was
    assert "| Tests: complete | 0 |" in build_report(conn)


def test_the_proxy_ends_on_its_own_when_its_runner_is_killed_and_writes_the_requests_it_still_holds(tmp_path, confdir, website):
    """Nobody is left to stop it, and a request it has not finished must not be lost with it."""
    release = threading.Event()

    class Slow(BaseHTTPRequestHandler):
        def do_GET(self):
            release.wait(30)  # the answer does not come while the test runs
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    slow = ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=slow.serve_forever, daemon=True).start()
    lonely_runner = subprocess.Popen(
        [sys.executable, "-c", (
            "import sys, time\n"
            "from canarychat.capture import Capture\n"
            "print(Capture(sys.argv[1], sys.argv[2]).start('run-1'), flush=True)\n"
            "time.sleep(120)\n"
        ), str(tmp_path / "traffic"), str(confdir)],
        stdout=subprocess.PIPE, text=True,
    )
    traffic = tmp_path / "traffic" / "run-1.flows"
    try:
        proxy = lonely_runner.stdout.readline().strip()
        port = int(proxy.rsplit(":", 1)[1])
        through(proxy, f"http://127.0.0.1:{website.server_port}/done?n=1")

        def ask_and_get_no_answer():
            with pytest.raises(OSError):  # the proxy ends before an answer comes
                through(proxy, f"http://127.0.0.1:{slow.server_port}/not-answered")

        waiting = threading.Thread(target=ask_and_get_no_answer, daemon=True)
        waiting.start()
        time.sleep(1.0)  # the second request has reached the proxy and waits for its answer
        assert in_use(traffic)

        lonely_runner.kill()  # no clean-up of any kind runs
        lonely_runner.wait()

        wait_until(lambda: not in_use(traffic), what="the end of the proxy")
        with pytest.raises(OSError):
            socket.create_connection(("127.0.0.1", port), timeout=1)
        waiting.join(15)
    finally:
        lonely_runner.kill()
        lonely_runner.stdout.close()
        release.set()
        slow.shutdown()
        slow.server_close()
    saved = read_traffic(traffic)
    assert [request.path for request in saved.requests] == ["/done?n=1", "/not-answered"] and not saved.cut_off


def test_a_ctrl_c_in_the_terminal_does_not_reach_the_proxy_before_the_runner_stops_it(tmp_path, confdir, website):
    """A terminal sends Ctrl-C to everything the program started. The proxy must outlive the browser's last requests."""
    runner_with_a_proxy = subprocess.Popen(
        [sys.executable, "-c", (
            "import signal, sys, time\n"
            "from canarychat.capture import Capture\n"
            "got = []\n"
            "signal.signal(signal.SIGINT, lambda *given: got.append(1))\n"
            "capture = Capture(sys.argv[1], sys.argv[2])\n"
            "print(capture.start('run-1'), flush=True)\n"
            "while not got:\n"
            "    time.sleep(0.05)\n"
            "time.sleep(1.5)\n"
            "print('running' if capture.running else 'gone', flush=True)\n"
            "sys.stdin.readline()\n"
            "capture.stop()\n"
        ), str(tmp_path / "traffic"), str(confdir)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, start_new_session=True,
    )
    try:
        proxy = runner_with_a_proxy.stdout.readline().strip()
        os.killpg(runner_with_a_proxy.pid, signal.SIGINT)
        state = runner_with_a_proxy.stdout.readline().strip()
        through(proxy, f"http://127.0.0.1:{website.server_port}/after-the-ctrl-c")  # it still takes requests
        runner_with_a_proxy.communicate("stop\n", timeout=30)
    finally:
        if runner_with_a_proxy.poll() is None:
            os.killpg(runner_with_a_proxy.pid, signal.SIGKILL)
            runner_with_a_proxy.communicate()

    assert state == "running"
    assert [request.path for request in read_requests(tmp_path / "traffic" / "run-1.flows")] == ["/after-the-ctrl-c"]


def test_the_traffic_file_is_held_while_a_runner_or_a_proxy_works_on_it(tmp_path, confdir, website):
    capture = Capture(tmp_path / "traffic", confdir)
    proxy = capture.start("run-1")
    through(proxy, f"http://127.0.0.1:{website.server_port}/hello")
    path = capture.path
    while_running = in_use(path)
    capture.stop()
    after_the_proxy = in_use(path)  # the runner still has to store the requests
    capture.release()
    let_go = in_use(path)
    # The other way round: the runner lets go, or is gone, while its proxy still runs.
    capture.start("run-2")
    second = capture.path
    capture.release()
    proxy_alone = in_use(second)
    capture.stop()

    assert (while_running, after_the_proxy, let_go, proxy_alone, in_use(second)) == (True, True, False, True, False)
    assert capture.running is False and len(read_requests(path)) == 1
    capture.release()
    capture.release()  # safe to call again


# The database, after the program ended in the middle of a run.


def killed_in_the_middle_of_a_run(tmp_path, monkeypatch, website):
    """The program is killed while its browser run waits for the answer. Gives the traffic file it left."""
    traffic = set_up(tmp_path, monkeypatch, waits_for_an_answer_that_never_comes(website))
    program = start_the_program(tmp_path, website, "--send-bait", "all")
    try:
        wait_until(lambda: message_arrived(website), seconds=40, what="the message")
        time.sleep(0.5)
        os.kill(program.pid, signal.SIGKILL)  # nothing in the program runs after this
        program.communicate()
    finally:
        if program.poll() is None:
            os.killpg(program.pid, signal.SIGKILL)
    wait_until(lambda: not in_use(traffic), what="the end of the proxy")
    return traffic


def test_a_run_that_the_program_never_finished_gets_its_requests_from_the_traffic_file_by_the_next_command(tmp_path, monkeypatch, capsys, website):
    traffic = killed_in_the_middle_of_a_run(tmp_path, monkeypatch, website)
    before = fingerprint(traffic)
    conn = database(tmp_path)
    left = the_run(conn)
    # What the killed program left: a run without an end, its traffic file on record, and no request stored.
    assert (left["finished_at"], left["result"], left["interrupted"], left["traffic"]) == (None, None, None, None)
    assert left["traffic_file"] == "data/traffic/run-1.flows" and unstored_runs(conn) == [1]
    assert conn.execute("SELECT count(*) FROM capture_flow").fetchone()[0] == 0
    unrecovered = build_report(conn)
    conn.close()
    assert "Traffic not stored yet: run(s) 1 were left unfinished." in unrecovered
    assert "the run never finished; its bait counts as used; the requests in its traffic file are not stored yet" in unrecovered
    capsys.readouterr()

    assert runner.main(["--recover"]) == 0

    output = capsys.readouterr().out
    assert "Run 1 was left unfinished by an earlier command." in output and "are now stored with it, as partial traffic" in output
    conn = database(tmp_path)  # the database, opened anew
    run = the_run(conn)
    assert (run["result"], run["error"], run["interrupted"], run["traffic"]) == (None, None, "program_ended", "partial")
    assert run["finished_at"] >= run["started_at"] and run["traffic_file"] == "data/traffic/run-1.flows"
    stored = stored_requests(conn)
    assert stored == requests_in(traffic) and len(stored) >= 3
    assert bait_seen_by(conn) == OWN_SERVER_AND_TRACKER
    assert conn.execute("SELECT count(*) FROM capture_flow WHERE party IS NULL OR bait_seen IS NULL").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM message WHERE run_id = 1").fetchone()[0] == 1  # the link is used up
    assert fingerprint(traffic) == before  # the original file is as the proxy left it
    report = build_report(conn)
    assert "| Tests: complete | 0 |" in report and "| Tests: incomplete | 1 |" in report
    assert f"incomplete | interrupted: the program ended before the run did; its bait counts as used; its traffic is partial: {len(stored)} request(s)" in report
    assert "Traffic not stored yet" not in report
    conn.close()

    # Asked again, there is nothing left to do, and nothing is stored twice.
    assert runner.main(["--recover"]) == 0
    assert "No run was left unfinished" in capsys.readouterr().out
    conn = database(tmp_path)
    assert conn.execute("SELECT count(*) FROM capture_flow").fetchone()[0] == len(stored)
    conn.close()
    assert "madeup" not in output + report and HOST not in output + report


@pytest.mark.parametrize("command", [["--plan"], ["--send-bait", "deepai"]])
def test_every_bait_command_first_stores_the_traffic_of_a_run_that_was_left_unfinished(tmp_path, monkeypatch, capsys, website, command):
    killed_in_the_middle_of_a_run(tmp_path, monkeypatch, website)
    website.received.clear()
    capsys.readouterr()

    assert runner.main(command) == 1  # the link of deepai was typed in the run that was killed

    output = capsys.readouterr().out
    assert output.index("Run 1 was left unfinished by an earlier command.") < output.index("deepai: cannot be sent (tool.deepai: its link was already used in run 1")
    conn = database(tmp_path)
    assert (the_run(conn)["interrupted"], the_run(conn)["traffic"]) == ("program_ended", "partial")
    assert bait_seen_by(conn) == OWN_SERVER_AND_TRACKER and conn.execute("SELECT count(*) FROM run").fetchone()[0] == 1
    conn.close()
    assert website.received == []  # nothing was contacted


def unfinished_run(conn, tool, traffic, bait_id=None, finished=False):
    """A run as a program leaves it that ends before the run is closed."""
    with conn:
        run = conn.execute(
            "INSERT INTO run (tool_id, started_at, finished_at, adapter, adapter_version, result, traffic_file) VALUES (?, ?, ?, 'local', '1', ?, ?)",
            (tool, db.utc_now(), db.utc_now() if finished else None, "sent" if finished else None, str(traffic)),
        ).lastrowid
        if bait_id is not None:
            conn.execute("INSERT INTO message (run_id, bait_id, template, text_sent, sent_at) VALUES (?, ?, 't', 't', ?)", (run, bait_id, db.utc_now()))
    return run


def test_a_run_that_is_still_at_work_in_another_program_is_left_alone(tmp_path, confdir, website, conn, tool):
    capture = Capture(tmp_path / "traffic", confdir)
    proxy = capture.start("run-1")
    run = unfinished_run(conn, tool, capture.path)
    through(proxy, f"http://127.0.0.1:{website.server_port}/so-far")

    (while_running,) = recover_runs(conn)
    untouched = the_run(conn, run)
    capture.stop()
    (after_the_proxy,) = recover_runs(conn)  # its runner has not let go: it may be storing the requests itself
    capture.release()
    (afterwards,) = recover_runs(conn)

    for left_alone in (while_running, after_the_proxy):
        assert (left_alone.stored, left_alone.waiting_for) == (False, "a program is still at work on its traffic file")
    assert (untouched["finished_at"], untouched["interrupted"], untouched["traffic"], untouched["error"]) == (None, None, None, None)
    assert (afterwards.stored, afterwards.requests) == (True, 1)
    assert [row["path"] for row in conn.execute("SELECT path FROM capture_flow")] == ["/so-far"]
    assert (the_run(conn, run)["interrupted"], the_run(conn, run)["traffic"]) == ("program_ended", "partial")


def test_a_run_whose_traffic_file_is_not_there_is_left_as_it_is_until_the_file_is_back(tmp_path, confdir, website, conn, tool, capsys, monkeypatch):
    whole = saved_requests(tmp_path, confdir, website, ["/one", "/two"])
    moved = tmp_path / "moved-away.flows"
    whole.rename(moved)
    run = unfinished_run(conn, tool, whole)

    (missing,) = recover_runs(conn)

    assert (missing.stored, missing.waiting_for) == (False, "its traffic file cannot be read where it was saved")
    assert (the_run(conn, run)["finished_at"], the_run(conn, run)["traffic"]) == (None, None) and unstored_runs(conn) == [run]
    assert "the requests in its traffic file are not stored yet" in build_report(conn)
    moved.rename(whole)
    (back,) = recover_runs(conn)
    assert (back.stored, back.requests, unstored_runs(conn)) == (True, 2, [])


def test_bait_of_another_test_in_recovered_traffic_is_a_safety_stop_like_in_any_run(tmp_path, monkeypatch, capsys, confdir, website):
    """The traffic of a run that was cut short is searched like any other, before anything else is sent."""
    local_setup(tmp_path, monkeypatch, {})
    whole = saved_requests(tmp_path, confdir, website, ["/chat", f"/pixel?x={token(CONTROL)}"])
    conn = database(tmp_path)
    tool = runner.website_tool_id(conn, runner.SITES["deepai"]())
    unfinished_run(conn, tool, whole)
    conn.close()
    capsys.readouterr()

    assert runner.main(["--send-bait", "all"]) == 1

    output = capsys.readouterr().out
    assert "STOPPED: bait of another test was in the traffic of run 1. No bait is sent from this database again." in output
    assert "Nothing can be sent: bait of another test was in the traffic of run 1" in output
    assert FakeSite.opened == [] and FakeSite.received == {}
    conn = database(tmp_path)
    stop = dict(conn.execute("SELECT * FROM safety_stop").fetchone())
    assert (stop["reason"], stop["run_id"], stop["requests"]) == ("isolation_fault", 1, 1)
    assert runner.ISOLATION_FAULT in the_run(conn)["error"] and the_run(conn)["traffic"] == "partial"
    conn.close()
    assert "madeup" not in output


def test_a_run_that_had_ended_but_whose_requests_were_not_stored_gets_them_later_and_stays_partial(tmp_path, confdir, website, conn, tool, monkeypatch):
    """The run itself went well. The program was stopped while it stored the traffic, so nothing says it is whole."""
    whole = saved_requests(tmp_path, confdir, website, ["/one", "/two"])

    def stopped_while_storing(*given):
        raise KeyboardInterrupt

    monkeypatch.setattr(runner, "add_requests", stopped_while_storing)
    with pytest.raises(KeyboardInterrupt):
        run_test(conn, tool, StepsAdapter(), "hello", capture=SavedCapture(whole))
    monkeypatch.undo()
    left = the_run(conn)
    assert (left["result"], left["error"], left["traffic"], left["traffic_file"]) == ("sent", None, None, "made/whole.flows")
    assert conn.execute("SELECT count(*) FROM capture_flow").fetchone()[0] == 0 and unstored_runs(conn) == [1]

    (recovered,) = recover_runs(conn)

    run = the_run(conn)
    assert (recovered.stored, recovered.requests) == (True, 2)
    assert (run["result"], run["error"], run["interrupted"], run["traffic"]) == ("sent", STORED_LATER, None, "partial")
    assert run["finished_at"] == left["finished_at"]  # when the run ended, not when it was stored
    assert "| Tests: complete | 0 |" in build_report(conn)


def test_traffic_that_the_database_could_not_take_is_stored_by_a_later_command(tmp_path, confdir, website, conn, tool):
    """The database was busy when the run ended. The run keeps its result, and nothing of its traffic is lost."""
    whole = saved_requests(tmp_path, confdir, website, ["/one", "/two", "/three"])
    busy = sqlite3.connect(tmp_path / "test.sqlite", timeout=0)

    class BusyAtTheEnd(StepsAdapter):
        def close(self):
            super().close()
            conn.execute("PRAGMA busy_timeout = 0")

    original = runner.read_traffic

    def read_while_another_program_writes(*given, **named):
        busy.execute("BEGIN IMMEDIATE")  # another program holds the database from now on
        return original(*given, **named)

    runner.read_traffic = read_while_another_program_writes
    try:
        outcome = run_test(conn, tool, BusyAtTheEnd(), "hello", capture=SavedCapture(whole))
    finally:
        runner.read_traffic = original
        busy.rollback()
        busy.close()

    assert (outcome.result, outcome.requests, outcome.traffic_state, outcome.partial) == ("sent", None, None, True)
    assert outcome.error == "capture: OperationalError"
    assert conn.execute("SELECT count(*) FROM capture_flow").fetchone()[0] == 0 and unstored_runs(conn) == [1]

    (recovered,) = recover_runs(conn)

    assert (recovered.stored, recovered.requests) == (True, 3)
    assert conn.execute("SELECT count(*) FROM capture_flow").fetchone()[0] == 3
    assert the_run(conn)["traffic"] == "partial" and the_run(conn)["result"] == "sent"


def test_recovery_stores_nothing_twice_marks_nothing_complete_and_leaves_other_runs_alone(tmp_path, confdir, website, conn, tool):
    whole = saved_requests(tmp_path, confdir, website, ["/one", "/two"])
    before = fingerprint(whole)
    with conn:
        # Runs that recovery has no business with: one from before traffic files were recorded, one without capture.
        old = conn.execute("INSERT INTO run (tool_id, started_at, adapter, adapter_version) VALUES (?, ?, 'local', '1')", (tool, db.utc_now())).lastrowid
    done = run_test(conn, tool, StepsAdapter(), "hello").run_id
    left = unfinished_run(conn, tool, whole)
    untouched = [the_run(conn, old), the_run(conn, done)]

    first = recover_runs(conn)
    second = recover_runs(conn)
    again = db.connect(tmp_path / "test.sqlite")  # another program, later
    third = recover_runs(again)
    again.close()

    assert [(run.run_id, run.requests) for run in first] == [(left, 2)] and second == [] and third == []
    assert conn.execute("SELECT count(*) FROM capture_flow").fetchone()[0] == 2
    assert [the_run(conn, old), the_run(conn, done)] == untouched
    assert conn.execute("SELECT count(*) FROM run WHERE traffic = 'complete'").fetchone()[0] == 0
    with pytest.raises(sqlite3.IntegrityError, match="are recorded once"):
        conn.execute("UPDATE run SET traffic = 'complete', interrupted = NULL WHERE id = ?", (left,))
    assert fingerprint(whole) == before


def test_the_recover_command_says_when_a_run_is_still_waiting_and_needs_no_database(tmp_path, monkeypatch, capsys, confdir, website):
    monkeypatch.chdir(tmp_path)
    assert runner.main(["--recover"]) == 0
    assert "There is no database yet" in capsys.readouterr().out and not (tmp_path / "data").exists()
    conn = database(tmp_path)
    with conn:
        tool = conn.execute(
            "INSERT INTO tool (name, type, address, tool_group, status, added_at) VALUES ('local', 'website', 'http://127.0.0.1:1/', 'target', 'active', '2026-12-01')"
        ).lastrowid
    unfinished_run(conn, tool, tmp_path / "data" / "traffic" / "run-1.flows")
    conn.close()

    assert runner.main(["--recover"]) == 1

    output = capsys.readouterr().out
    assert "The traffic of run 1 is not stored yet: its traffic file cannot be read where it was saved" in output


def test_the_check_without_bait_is_stopped_and_recorded_in_the_same_way(tmp_path, monkeypatch, capsys):
    class Stopped(StepsAdapter):
        name, url = "local", "http://127.0.0.1:1/chat"

        def __init__(self):
            super().__init__(stop_at="read")

    class NeverOpened(StepsAdapter):
        name, url = "next", "http://127.0.0.1:2/chat"

        def open(self):
            raise AssertionError("the command went on after it was stopped")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(runner, "SITES", {"local": Stopped, "next": NeverOpened})
    monkeypatch.setattr(runner, "Capture", NoCapture)

    assert runner.main([]) == 130

    assert "Stopped by hand: run 1 is marked interrupted (read: stopped by hand)." in capsys.readouterr().out
    conn = database(tmp_path)
    assert [(row["result"], row["interrupted"]) for row in conn.execute("SELECT result, interrupted FROM run")] == [(None, "by_hand")]
    conn.close()


def test_a_stop_between_two_runs_ends_the_command_with_nothing_left_half_done(tmp_path, monkeypatch, capsys):
    def stopped(conn):
        raise KeyboardInterrupt

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(runner, "SITES", {})
    monkeypatch.setattr(runner, "_recover_first", stopped)

    assert runner.main([]) == 130

    assert "Stopped by hand." in capsys.readouterr().out
    assert signal.getsignal(signal.SIGTERM) is signal.SIG_DFL  # the command leaves the signals as it found them


# A Ctrl-C that arrives while a run is being closed, and what holds when closing is cut short all the same.


class StoppedWhileClosing(StepsAdapter):
    """The Ctrl-C arrives when the run has its answer and the browser is being closed."""

    def close(self):
        self.calls.append("close")
        if self.calls.count("close") == 1:
            raise KeyboardInterrupt


def test_a_stop_that_arrives_while_a_finished_run_is_closed_does_not_spoil_the_run(tmp_path, confdir, website, conn, tool):
    whole = saved_requests(tmp_path, confdir, website, ["/one", "/two"])
    adapter = StoppedWhileClosing()

    with pytest.raises(RunInterrupted) as stopped:  # the command still ends there
        run_test(conn, tool, adapter, "hello", capture=SavedCapture(whole))

    outcome = stopped.value.outcome
    assert adapter.calls == ["open", "check", "send", "read", "close", "close"]
    assert (outcome.result, outcome.error, outcome.interrupted, outcome.requests, outcome.traffic_state) == ("sent", None, None, 2, "complete")
    run = the_run(conn)
    assert (run["result"], run["error"], run["interrupted"], run["traffic"]) == ("sent", None, None, "complete")
    assert unstored_runs(conn) == []


def test_the_command_says_that_such_a_run_had_ended_and_goes_no_further(tmp_path, monkeypatch, capsys):
    class Local(StoppedWhileClosing):
        name, url = "local", "http://127.0.0.1:1/chat"

    class NeverOpened(StepsAdapter):
        name, url = "next", "http://127.0.0.1:2/chat"

        def open(self):
            raise AssertionError("the command went on after it was stopped")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(runner, "SITES", {"local": Local, "next": NeverOpened})
    monkeypatch.setattr(runner, "Capture", NoCapture)

    assert runner.main([]) == 130

    assert "Stopped by hand. Run 1 had ended before that (sent) and is stored as it ended." in capsys.readouterr().out


def test_a_second_stop_is_obeyed_at_once_and_the_next_command_closes_the_run(tmp_path, confdir, website, conn, tool):
    whole = saved_requests(tmp_path, confdir, website, ["/one", "/two"])

    class StoppedTwice(StepsAdapter):
        def close(self):
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt) as stopped:
        run_test(conn, tool, StoppedTwice(stop_at="read"), "hello", capture=SavedCapture(whole))

    assert not isinstance(stopped.value, RunInterrupted)  # nothing was closed or stored
    left = the_run(conn)
    assert (left["finished_at"], left["interrupted"], left["traffic"], left["traffic_file"]) == (None, None, None, "made/whole.flows")
    (recovered,) = recover_runs(conn)
    run = the_run(conn)
    assert (recovered.requests, run["result"], run["interrupted"], run["traffic"]) == (2, None, "program_ended", "partial")


def test_other_bait_is_marked_on_the_run_in_the_same_step_that_stores_its_requests(tmp_path, monkeypatch, confdir, website):
    """Should the record of the safety stop not get written, the mark alone still stops all sending."""
    local_setup(tmp_path, monkeypatch, {})
    whole = saved_requests(tmp_path, confdir, website, ["/chat", f"/pixel?x={token(CONTROL)}"])
    conn = database(tmp_path)
    tool = runner.website_tool_id(conn, runner.SITES["deepai"]())

    def cannot_be_written(*given):
        raise RuntimeError("the record cannot be written")

    monkeypatch.setattr(runner, "record_isolation_stops", cannot_be_written)
    outcome = run_test(conn, tool, StepsAdapter(), "hello", capture=SavedCapture(whole))

    assert outcome.error == f"{runner.ISOLATION_FAULT}; capture: RuntimeError" and outcome.isolation_fault
    assert (the_run(conn)["error"], the_run(conn)["traffic"]) == (outcome.error, "complete")
    assert conn.execute("SELECT (SELECT count(*) FROM capture_flow), (SELECT count(*) FROM safety_stop)").fetchone()[:] == (2, 0)
    (blocker,) = canarytokens.alarm_blockers(conn)
    assert "bait of another test was in the traffic of run 1" in blocker
    conn.close()


def test_a_try_to_store_that_fails_changes_nothing_and_a_later_try_adds_no_error_twice(tmp_path, confdir, website, conn, tool, monkeypatch):
    whole = saved_requests(tmp_path, confdir, website, ["/one", "/two"])
    ended = unfinished_run(conn, tool, whole, finished=True)
    original = runner.read_traffic

    def cannot_be_read(*given, **named):
        raise PermissionError("not now")

    monkeypatch.setattr(runner, "read_traffic", cannot_be_read)
    tries = [recover_runs(conn)[0] for _ in range(3)]
    after_failing = the_run(conn, ended)
    monkeypatch.setattr(runner, "read_traffic", original)
    (recovered,) = recover_runs(conn)

    assert [(run.stored, run.waiting_for) for run in tries] == [(False, "its traffic could not be stored")] * 3
    assert (after_failing["error"], after_failing["traffic"]) == (None, None)
    assert (recovered.requests, the_run(conn, ended)["error"], the_run(conn, ended)["traffic"]) == (2, STORED_LATER, "partial")
    assert conn.execute("SELECT count(*) FROM capture_flow").fetchone()[0] == 2
