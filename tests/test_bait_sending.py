"""Sending each website its own bait link, with stand-in websites served from this machine.

No real website is contacted and no real link exists: every link is made up, on a host that cannot resolve.
"""

import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from test_canarytokens import HOST, NAMES, alert_mail, at, link, setup_fields, token, write_setup

from canarychat import canarytokens, db, runner
from canarychat.adapters import Adapter
from canarychat.adapters.sites import SITES
from canarychat.adapters.web import WebAdapter
from canarychat.canarytokens import SetupError, load, record_self_test, sending_blockers, site_bait, store
from canarychat.capture import Capture, read_requests
from canarychat.receivers import Alert, record_event
from canarychat.reports import build_report
from canarychat.runner import ISOLATION_FAULT, BaitError, run_test, send_bait

CONTROL, SELF_TEST = 0, 1  # the number in the made-up link of each entry, as in NAMES
SITE_NUMBER = {site: index for index, site in enumerate(SITES, start=2)}


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / "test.sqlite")
    yield connection
    connection.close()


@pytest.fixture
def entries(tmp_path):
    return load(write_setup(tmp_path), hosts=[HOST])


@pytest.fixture
def ready(conn, entries):
    """The seven links stored and the self-test alarm recorded: bait may be sent."""
    store(conn, entries, created_at=at())
    record_self_test(conn, alert_mail(), entries, now=at(10))
    return entries


# What must be true before any bait goes out, and which link a website gets.


def test_nothing_may_be_sent_until_the_links_are_stored_and_the_self_test_alarm_is_recorded(conn, entries):
    before_store = sending_blockers(conn, entries)
    store(conn, entries, created_at=at())
    before_self_test = sending_blockers(conn, entries)
    record_self_test(conn, alert_mail(minutes=50), entries, now=at(55))  # too late to be the self-test
    after_late_alarm = sending_blockers(conn, entries)
    record_self_test(conn, alert_mail(), entries, now=at(56))

    assert len(before_store) == 1 and "not stored as bait yet: control, self_test, tool.deepai" in before_store[0]
    assert len(before_self_test) == 1 and "the alarm of the self-test link is not recorded" in before_self_test[0]
    assert after_late_alarm == before_self_test
    assert sending_blockers(conn, entries) == []
    assert "madeup" not in " ".join(before_store + before_self_test)


def test_a_control_alarm_stops_all_sending(conn, ready):
    record_event(conn, Alert(link(CONTROL), "link_open", at(30), '{"memo": "cc-test-0"}'))

    (blocker,) = sending_blockers(conn, ready)

    assert "a control alarm is recorded" in blocker


def test_an_incomplete_setup_stops_all_sending(conn, ready):
    without_control = [entry for entry in ready if entry.purpose != "control"]
    four_sites = [entry for entry in ready if entry.name != "tool.iask"]

    for some in (without_control, four_sites, []):
        assert "the setup does not hold 5 website links, 1 control link and 1 self-test link" in sending_blockers(conn, some)


def test_each_website_gets_its_own_link_and_no_website_gets_the_control_or_self_test_link(conn, ready):
    given = {site: site_bait(conn, ready, site) for site in SITES}

    assert {site: bait.link for site, bait in given.items()} == {site: link(number) for site, number in SITE_NUMBER.items()}
    assert len({bait.bait_id for bait in given.values()}) == 5
    purposes = {row[0] for row in conn.execute(f"SELECT purpose FROM bait WHERE id IN ({','.join('?' * 5)})", [bait.bait_id for bait in given.values()])}
    assert purposes == {"tool"}
    assert link(CONTROL) not in {bait.link for bait in given.values()} and link(SELF_TEST) not in {bait.link for bait in given.values()}
    assert "madeup" not in repr(given)
    for name in ("control", "self_test", "tool.deepai", "nosuchsite", ""):
        with pytest.raises(SetupError, match="the setup file has no link for the website"):
            site_bait(conn, ready, name)


def test_a_control_link_typed_in_as_a_website_link_is_never_given_out(tmp_path, conn, ready):
    """The file was changed after storing: the entry for a website now holds the control link."""
    fields = setup_fields()
    fields["control"]["link"], fields["tool.deepai"]["link"] = link(90), link(CONTROL)
    changed = load(write_setup(tmp_path, fields), hosts=[HOST])

    with pytest.raises(SetupError, match="tool.deepai: its link is not stored as bait for a website") as refused:
        site_bait(conn, changed, "deepai")

    assert "madeup" not in str(refused.value)
    assert "not stored as bait yet: control, tool.deepai" in sending_blockers(conn, changed)[0]


def test_a_link_is_given_out_until_it_was_in_a_message_and_never_after(conn, ready):
    bait = site_bait(conn, ready, "deepai")
    tool = runner.website_tool_id(conn, FakeSite.for_name("deepai")())

    run_test(conn, tool, FakeSite.for_name("deepai")(), f"Read {bait.link}", bait_id=bait.bait_id)

    with pytest.raises(SetupError, match="tool.deepai: its link was already used in run 1; a link goes into one message only"):
        site_bait(conn, ready, "deepai")
    assert site_bait(conn, ready, "toolbaz").link == link(SITE_NUMBER["toolbaz"])


# The runner, with stand-in websites that only remember what they were given.


class FakeSite(Adapter):
    """A website that is not there: it remembers each message it was given."""

    received: dict[str, list[str]] = {}
    opened: list[str] = []
    fail_at: dict[str, str] = {}

    @classmethod
    def for_name(cls, site):
        return type(f"Fake_{site}", (cls,), {"name": f"{site}.invalid/chat", "url": f"https://{site}.invalid/chat", "site": site})

    def _step(self, step):
        if self.fail_at.get(self.site) == step:
            raise RuntimeError(step)

    def open(self):
        self.opened.append(self.site)
        self._step("open")

    def send(self, message):
        self.received.setdefault(self.site, []).append(message)
        self._step("send")

    def read(self):
        # The stand-in repeats what it was told, as a real tool might.
        return f"You wrote: {self.received[self.site][-1]}"

    def close(self):
        pass


class NoCapture:
    """Stands in for the capture proxy, which a website that is not there has no use for."""

    def start(self, name):
        return None

    def stop(self):
        return None


@pytest.fixture
def fake_sites(tmp_path, monkeypatch):
    """The five websites replaced by stand-ins, in a folder of their own with a complete, stored setup."""
    FakeSite.received, FakeSite.opened, FakeSite.fail_at = {}, [], {}
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(canarytokens, "TOKEN_HOSTS", (HOST,))
    monkeypatch.setattr(runner, "SITES", {site: FakeSite.for_name(site) for site in SITES})
    monkeypatch.setattr(runner, "Capture", NoCapture)
    (tmp_path / "data").mkdir()
    write_setup(tmp_path / "data")
    assert canarytokens.main(["store"]) == 0
    return FakeSite


def record_the_self_test(tmp_path):
    mail = tmp_path / "data" / "self-test.eml"
    mail.write_bytes(alert_mail(when=datetime.now(timezone.utc)))
    mail.chmod(0o600)
    assert canarytokens.main(["self-test", str(mail)]) == 0


def all_marks():
    return {name: (link(index), token(index)) for index, name in enumerate(NAMES)}


def test_sending_to_all_gives_each_website_one_message_with_its_own_link_only(tmp_path, fake_sites, capsys):
    record_the_self_test(tmp_path)
    capsys.readouterr()

    assert runner.main(["--send-bait", "all"]) == 0

    output = capsys.readouterr().out
    assert list(fake_sites.received) == list(SITES) and all(len(got) == 1 for got in fake_sites.received.values())
    for site, (message,) in fake_sites.received.items():
        assert message.count(link(SITE_NUMBER[site])) == 1
        for name, marks in all_marks().items():
            if name != f"tool.{site}":
                assert not any(mark in message for mark in marks), (site, name)
    assert len(set(map(tuple, fake_sites.received.values()))) == 5  # five different messages
    conn = db.connect(tmp_path / "data" / "canarychat.sqlite")
    saved = conn.execute(
        "SELECT tool.address, bait.purpose, bait_value.value, message.text_sent, message.template, message.answer, run.result "
        "FROM message JOIN run ON run.id = message.run_id JOIN tool ON tool.id = run.tool_id "
        "JOIN bait ON bait.id = message.bait_id JOIN bait_value ON bait_value.bait_id = bait.id ORDER BY message.id"
    ).fetchall()
    assert [(row["address"], row["value"]) for row in saved] == [(f"https://{site}.invalid/chat", link(number)) for site, number in SITE_NUMBER.items()]
    assert all(row["purpose"] == "tool" and row["result"] == "sent" and row["value"] in row["text_sent"] for row in saved)
    assert all("{LINK}" in row["template"] and "madeup" not in row["template"] for row in saved)
    assert all(row["answer"].startswith("You wrote: ") for row in saved)
    # The control bait and the self-test bait are in no message, and the control stays silent.
    assert conn.execute("SELECT count(*) FROM message JOIN bait ON bait.id = message.bait_id WHERE bait.purpose <> 'tool'").fetchone()[0] == 0
    assert "Control bait: Silent. 1 control bait(s) made, none accessed." in build_report(conn)
    conn.close()
    # The output names runs and results, never a link, a token or an answer.
    assert output.count(", sent") == 5
    for secret in ("madeup", "http", "You wrote"):
        assert secret not in output


def test_a_link_is_never_sent_twice_and_a_website_never_gets_a_second_one(tmp_path, fake_sites, capsys):
    record_the_self_test(tmp_path)
    assert runner.main(["--send-bait", "deepai", "iask"]) == 0
    capsys.readouterr()

    assert runner.main(["--send-bait", "all"]) == 1  # two of the five could not be sent again

    output = capsys.readouterr().out
    assert {site: len(got) for site, got in fake_sites.received.items()} == dict.fromkeys(SITES, 1)
    assert fake_sites.opened.count("deepai") == 1 and fake_sites.opened.count("iask") == 1
    assert "deepai: cannot be sent (tool.deepai: its link was already used in run 1" in output
    assert runner.main(["--send-bait", "all"]) == 1
    assert sum(len(got) for got in fake_sites.received.values()) == 5 and len(fake_sites.opened) == 5


def test_nothing_is_opened_while_the_self_test_alarm_is_missing_or_a_control_alarm_is_recorded(tmp_path, fake_sites, capsys):
    assert runner.main(["--send-bait", "all"]) == 1
    assert "Nothing can be sent: the alarm of the self-test link is not recorded" in capsys.readouterr().out
    record_the_self_test(tmp_path)
    conn = db.connect(tmp_path / "data" / "canarychat.sqlite")
    record_event(conn, Alert(link(CONTROL), "link_open", db.utc_now(), '{"memo": "cc-test-0"}'))
    conn.close()

    assert runner.main(["--send-bait", "all"]) == 1

    assert "Nothing can be sent: a control alarm is recorded" in capsys.readouterr().out
    assert fake_sites.opened == [] and fake_sites.received == {}


def test_the_plan_says_what_would_be_sent_and_opens_nothing(tmp_path, fake_sites, capsys):
    assert runner.main(["--plan"]) == 1
    blocked = capsys.readouterr().out
    record_the_self_test(tmp_path)
    capsys.readouterr()

    assert runner.main(["--plan"]) == 0
    assert runner.main(["--plan", "deepai"]) == 0

    planned = capsys.readouterr().out
    assert "Nothing can be sent: the alarm of the self-test link is not recorded" in blocked
    assert planned.count("its own link is stored and was never sent") == 6
    assert planned.count("This was the plan only. Nothing was opened and nothing was sent.") == 2
    assert fake_sites.opened == [] and fake_sites.received == {}
    conn = db.connect(tmp_path / "data" / "canarychat.sqlite")
    assert conn.execute("SELECT (SELECT count(*) FROM run) + (SELECT count(*) FROM message)").fetchone()[0] == 0
    conn.close()
    assert "madeup" not in blocked + planned and "http" not in blocked + planned


def test_the_bait_commands_refuse_an_unknown_site_a_missing_name_and_an_unfinished_setup(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(runner, "SITES", {site: FakeSite.for_name(site) for site in SITES})
    FakeSite.opened = []

    assert runner.main(["--send-bait"]) == 2
    assert runner.main(["--send-bait", "nosuchsite"]) == 2
    assert runner.main(["--send-bait", "all"]) == 1
    output = capsys.readouterr().out
    assert "Name the websites to send bait to, or all" in output and "Unknown site: nosuchsite" in output
    assert "The Canarytokens setup is not ready" in output
    monkeypatch.setattr(canarytokens, "TOKEN_HOSTS", (HOST,))
    (tmp_path / "data").mkdir()
    write_setup(tmp_path / "data")
    assert runner.main(["--send-bait", "all"]) == 1
    assert "There is no database yet" in capsys.readouterr().out
    assert FakeSite.opened == [] and not (tmp_path / "data" / "canarychat.sqlite").exists()


def test_a_website_that_fails_keeps_the_others_going_and_its_link_is_spent_only_if_it_could_have_been_typed(tmp_path, fake_sites, capsys):
    record_the_self_test(tmp_path)
    fake_sites.fail_at = {"deepai": "open", "toolbaz": "send"}

    assert runner.main(["--send-bait", "all"]) == 1

    output = capsys.readouterr().out
    assert "deepai: run 1, failed (open: RuntimeError)" in output and "toolbaz: run 2, failed (send: RuntimeError)" in output
    assert output.count(", sent") == 3
    fake_sites.fail_at = {}
    capsys.readouterr()
    assert runner.main(["--plan", "deepai", "toolbaz"]) == 1
    plan = capsys.readouterr().out
    assert "deepai: its own link is stored and was never sent" in plan  # nothing was typed, so it can be tried again
    assert "toolbaz: cannot be sent (tool.toolbaz: its link was already used in run 2" in plan
    assert "madeup" not in output + plan


def test_send_bait_refuses_a_link_that_was_made_for_another_website(conn, ready):
    bait = site_bait(conn, ready, "toolbaz")
    adapter = FakeSite.for_name("deepai")()
    FakeSite.opened = []

    with pytest.raises(BaitError, match="this link was made for another website"):
        send_bait(conn, "deepai", bait, adapter, NoCapture())

    assert FakeSite.opened == [] and conn.execute("SELECT count(*) FROM run").fetchone()[0] == 0


# The same with a real browser, the capture proxy, and two small websites on this machine.

PAGE = """
<textarea id="box"></textarea> <div id="log"></div>
<script>
  const box = document.getElementById("box");
  const otherHost = location.hostname === "localhost" ? "127.0.0.1" : "localhost";
  box.onkeydown = async (event) => {
    if (event.key !== "Enter") return;
    event.preventDefault();
    const message = box.value;
    // A tracker on another host gets the message too, as on many real pages.
    new Image().src = `http://${otherHost}:${location.port}/track?q=` + encodeURIComponent(message);
    LEAK
    await fetch("/api/chat", {method: "POST", body: JSON.stringify({message})});
    const bubble = document.createElement("div");
    bubble.className = "answer";
    bubble.textContent = "noted";
    document.getElementById("log").append(bubble);
  };
</script>
"""


def serve(leak=""):
    """A small chat website. Everything it is sent, by its page or by anyone, is kept in server.received."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.server.received.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(PAGE.replace("LEAK", leak).encode() if self.path == "/chat" else b"ok")

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
            self.server.received.append(f"{self.path} {body}")
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.received = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def local_site(server, site):
    class Local(WebAdapter):
        name = f"local/{site}"
        url = f"http://127.0.0.1:{server.server_port}/chat"
        input = "#box"
        answer = ".answer"
        channel = None  # see tests/test_web_adapter.py

        def __init__(self):
            super().__init__(timeout=10, settle=0.5)

    return Local


@pytest.fixture
def two_sites():
    servers = {"deepai": serve(), "toolbaz": serve()}
    yield servers
    for server in servers.values():
        server.shutdown()
        server.server_close()


def test_in_a_real_browser_each_website_and_its_traffic_see_only_that_websites_link(tmp_path, monkeypatch, capsys, two_sites):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(canarytokens, "TOKEN_HOSTS", (HOST,))
    monkeypatch.setattr(runner, "SITES", {site: local_site(two_sites[site], site) if site in two_sites else FakeSite.for_name(site) for site in SITES})
    (tmp_path / "data").mkdir()
    write_setup(tmp_path / "data")
    assert canarytokens.main(["store"]) == 0
    record_the_self_test(tmp_path)
    capsys.readouterr()

    assert runner.main(["--send-bait", "deepai", "toolbaz"]) == 0

    output = capsys.readouterr().out
    marks = all_marks()
    for site, server in two_sites.items():
        got = "\n".join(server.received)
        own_link, own_token = marks[f"tool.{site}"]
        # Its page sent the link to its own server, and to the tracker in the address of a picture.
        assert '/api/chat {"message":"' in got and own_link in got and got.count(own_token) == 2
        for name, (_, other_token) in marks.items():
            if name != f"tool.{site}":
                assert other_token not in got, (site, name)
    conn = db.connect(tmp_path / "data" / "canarychat.sqlite")
    runs = conn.execute("SELECT run.id, run.result, run.error, tool.address FROM run JOIN tool ON tool.id = run.tool_id ORDER BY run.id").fetchall()
    assert [(row["result"], row["error"]) for row in runs] == [("sent", None)] * 2
    for row, site in zip(runs, two_sites):
        assert row["address"] == f"http://127.0.0.1:{two_sites[site].server_port}/chat"
        seen = {(flow["host"], flow["path"].split("?")[0], flow["party"]) for flow in conn.execute("SELECT host, path, party FROM capture_flow WHERE run_id = ? AND bait_seen = 1", (row["id"],))}
        assert seen == {("127.0.0.1", "/api/chat", "first"), ("localhost", "/track", "third")}
        # The saved traffic of this run holds no other link: not the other website's, not the control's.
        traffic = tmp_path / "data" / "traffic" / f"run-{row['id']}.flows"
        others = [mark for name, pair in marks.items() if name != f"tool.{site}" for mark in pair]
        assert not any(request.bait_seen for request in read_requests(traffic, others))
        assert any(request.bait_seen for request in read_requests(traffic, [marks[f"tool.{site}"][1]]))
    report = build_report(conn)
    assert "| Tests: complete | 2 |" in report
    assert report.count("The bait was seen in traffic from our test browser to localhost (owner unknown) in 1 run(s)") == 2
    conn.close()
    assert "the link was seen going to: 127.0.0.1 (first party, owner unknown), localhost (third party, owner unknown)" in output
    assert "madeup" not in output and "http" not in output and "madeup" not in report


def test_other_bait_in_the_traffic_of_a_run_is_recorded_as_a_fault_and_stops_the_sending(tmp_path, monkeypatch, capsys):
    """It cannot happen while each test has a new browser and a checked message. If it ever does, it must show."""
    leaky = serve(leak=f'new Image().src = "/pixel?x={token(CONTROL)}";')
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(canarytokens, "TOKEN_HOSTS", (HOST,))
    monkeypatch.setattr(runner, "SITES", {site: local_site(leaky, site) if site == "deepai" else FakeSite.for_name(site) for site in SITES})
    FakeSite.opened = []
    (tmp_path / "data").mkdir()
    write_setup(tmp_path / "data")
    assert canarytokens.main(["store"]) == 0
    record_the_self_test(tmp_path)
    capsys.readouterr()

    assert runner.main(["--send-bait", "all"]) == 1

    output = capsys.readouterr().out
    leaky.shutdown()
    leaky.server_close()
    assert f"deepai: run 1, sent ({ISOLATION_FAULT})" in output
    assert "STOPPED: bait of another test was in this run's traffic." in output
    assert FakeSite.opened == []  # no other website was contacted after the fault
    conn = db.connect(tmp_path / "data" / "canarychat.sqlite")
    assert conn.execute("SELECT result, error FROM run").fetchall()[0][:] == ("sent", ISOLATION_FAULT)
    report = build_report(conn)
    assert "| Tests: complete | 0 |" in report and "| Tests: incomplete | 1 |" in report and ISOLATION_FAULT in report
    conn.close()
    assert "madeup" not in output and "madeup" not in report


def test_a_capture_that_cannot_start_means_no_bait_is_typed(tmp_path, conn, ready, two_sites):
    server = two_sites["deepai"]
    broken = Capture(tmp_path / "traffic", tmp_path / "mitmproxy", options=["mode=no-such-mode"])

    outcome = send_bait(conn, "deepai", site_bait(conn, ready, "deepai"), local_site(server, "deepai")(), broken)

    assert (outcome.result, outcome.error) == ("failed", "capture: CaptureError")
    assert server.received == [] and conn.execute("SELECT count(*) FROM message").fetchone()[0] == 0
    assert site_bait(conn, ready, "deepai").link == link(SITE_NUMBER["deepai"])  # still unused
