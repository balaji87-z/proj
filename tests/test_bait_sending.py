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
    assert sending_blockers(conn, entries, now=at(57)) == []
    assert "madeup" not in " ".join(before_store + before_self_test)


def test_a_control_alarm_stops_all_sending(conn, ready):
    record_event(conn, Alert(link(CONTROL), "link_open", at(30), '{"memo": "cc-test-0"}'))

    (blocker,) = sending_blockers(conn, ready, now=at(40))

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


def test_send_bait_refuses_an_adapter_that_is_not_the_one_of_the_links_website(conn, ready, monkeypatch):
    """The link of deepai with the adapter of toolbaz would give toolbaz a link that was made for deepai."""
    monkeypatch.setattr(runner, "SITES", {site: FakeSite.for_name(site) for site in SITES})
    FakeSite.opened = []
    bait = site_bait(conn, ready, "deepai")

    for adapter in (runner.SITES["toolbaz"](), FakeSite.for_name("deepai")()):  # another website's, and a look-alike
        with pytest.raises(BaitError, match="this adapter is not the adapter of the website the link was made for"):
            send_bait(conn, "deepai", bait, adapter, NoCapture())

    assert FakeSite.opened == [] and conn.execute("SELECT count(*) FROM run").fetchone()[0] == 0
    assert send_bait(conn, "deepai", bait, runner.SITES["deepai"](), NoCapture(), now=at(20)).succeeded


def test_send_bait_itself_refuses_while_a_control_alarm_or_an_isolation_fault_is_on_record(conn, ready, monkeypatch):
    """Not only the command checks this: whoever calls send_bait gets the same refusal."""
    monkeypatch.setattr(runner, "SITES", {site: FakeSite.for_name(site) for site in SITES})
    FakeSite.opened = []
    tool = runner.website_tool_id(conn, runner.SITES["iask"]())
    with conn:
        conn.execute(
            "INSERT INTO run (tool_id, started_at, finished_at, adapter, adapter_version, result, error) VALUES (?, ?, ?, 'x', '1', 'failed', ?)",
            (tool, at(20), at(21), f"read: NoAnswer; {ISOLATION_FAULT}"),
        )

    with pytest.raises(BaitError, match="bait of another test was in the traffic of run 1"):
        send_bait(conn, "deepai", site_bait(conn, ready, "deepai"), runner.SITES["deepai"](), NoCapture())
    record_event(conn, Alert(link(CONTROL), "link_open", at(30), '{"memo": "cc-test-0"}'))
    with pytest.raises(BaitError, match="a control alarm is recorded"):
        send_bait(conn, "deepai", site_bait(conn, ready, "deepai"), runner.SITES["deepai"](), NoCapture())

    assert FakeSite.opened == [] and conn.execute("SELECT count(*) FROM message").fetchone()[0] == 0
    blockers = sending_blockers(conn, ready, now=at(40))
    assert len(blockers) == 2 and "a control alarm is recorded" in blockers[0] and "in the traffic of run 1" in blockers[1]


def test_a_link_that_was_opened_before_it_was_sent_is_not_given_out(conn, ready):
    """An alarm on it could no longer be put down to the website: something else had the link first."""
    record_event(conn, Alert(link(SITE_NUMBER["deepai"]), "link_open", at(20), '{"memo": "cc-test-2"}'))

    with pytest.raises(SetupError, match="tool.deepai: its link was opened before it was sent") as refused:
        site_bait(conn, ready, "deepai")

    assert "madeup" not in str(refused.value)
    assert site_bait(conn, ready, "toolbaz").link == link(SITE_NUMBER["toolbaz"])
    blockers, sites = runner.bait_plan(conn, ready, ["deepai", "toolbaz"], now=at(30))
    assert blockers == [] and "opened before it was sent" in sites["deepai"] and sites["toolbaz"].site == "toolbaz"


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


# The same page, but it scrambles the message before sending it and has no tracker: nothing in its
# traffic can be recognised as the message.
SCRAMBLING_PAGE = PAGE.replace(
    "new Image().src = `http://${otherHost}:${location.port}/track?q=` + encodeURIComponent(message);", ""
).replace("JSON.stringify({message})", "JSON.stringify({message: [...message].map((letter) => letter.charCodeAt(0) ^ 7)})")
assert SCRAMBLING_PAGE.count("otherHost") == 1 and "charCodeAt" in SCRAMBLING_PAGE


def serve(leak="", page=PAGE):
    """A small chat website. Everything it is sent, by its page or by anyone, is kept in server.received."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.server.received.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(page.replace("LEAK", leak).encode() if self.path == "/chat" else b"ok")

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


def local_site(server, site, answer=".answer", timeout=10):
    class Local(WebAdapter):
        name = f"local/{site}"
        url = f"http://127.0.0.1:{server.server_port}/chat"
        input = "#box"
        channel = None  # see tests/test_web_adapter.py

        def __init__(self):
            super().__init__(timeout=timeout, settle=0.5)

    Local.answer = answer
    return Local


def local_setup(tmp_path, monkeypatch, sites):
    """A folder with a complete, stored setup and a recorded self-test, where these websites are served from this machine."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(canarytokens, "TOKEN_HOSTS", (HOST,))
    monkeypatch.setattr(runner, "SITES", {site: sites.get(site) or FakeSite.for_name(site) for site in SITES})
    FakeSite.received, FakeSite.opened, FakeSite.fail_at = {}, [], {}
    (tmp_path / "data").mkdir()
    write_setup(tmp_path / "data")
    assert canarytokens.main(["store"]) == 0
    record_the_self_test(tmp_path)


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


def test_a_capture_that_cannot_start_means_no_bait_is_typed(tmp_path, monkeypatch, conn, ready, two_sites):
    server = two_sites["deepai"]
    monkeypatch.setattr(runner, "SITES", {"deepai": local_site(server, "deepai")})
    broken = Capture(tmp_path / "traffic", tmp_path / "mitmproxy", options=["mode=no-such-mode"])

    outcome = send_bait(conn, "deepai", site_bait(conn, ready, "deepai"), runner.SITES["deepai"](), broken, now=at(20))

    assert (outcome.result, outcome.error) == ("failed", "capture: CaptureError")
    assert server.received == [] and conn.execute("SELECT count(*) FROM message").fetchone()[0] == 0
    assert site_bait(conn, ready, "deepai").link == link(SITE_NUMBER["deepai"])  # still unused


def test_other_bait_in_the_traffic_is_recorded_even_when_the_run_failed_and_no_bait_is_sent_afterwards(tmp_path, monkeypatch, capsys):
    """The website never answers, so the run fails. That must not hide the control link in its traffic."""
    leaky = serve(leak=f'new Image().src = "/pixel?x={token(CONTROL)}";')
    local_setup(tmp_path, monkeypatch, {"deepai": local_site(leaky, "deepai", answer=".never-shown", timeout=2)})
    capsys.readouterr()

    assert runner.main(["--send-bait", "all"]) == 1
    first = capsys.readouterr().out
    assert runner.main(["--send-bait", "toolbaz"]) == 1
    assert runner.main(["--plan"]) == 1
    later = capsys.readouterr().out

    leaky.shutdown()
    leaky.server_close()
    assert f"deepai: run 1, failed (read: NoAnswer; {ISOLATION_FAULT})" in first
    assert "STOPPED: bait of another test was in this run's traffic." in first
    assert later.count("Nothing can be sent: bait of another test was in the traffic of run 1") == 2
    assert FakeSite.opened == []  # no other website was contacted, neither in that command nor in a later one
    conn = db.connect(tmp_path / "data" / "canarychat.sqlite")
    assert conn.execute("SELECT count(*) FROM run").fetchone()[0] == 1
    report = build_report(conn)
    assert "Stop on all sending: ON since " in report
    assert "bait of another test was in the traffic of run 1 (local/deepai): the control bait (bait 1), which is sent to nobody, in 1 request(s)" in report
    assert f"failed | read: NoAnswer; {ISOLATION_FAULT}; its bait counts as used |" in report
    conn.close()
    assert "madeup" not in first + later + report


def test_bait_in_the_traffic_of_a_check_that_carries_none_stops_the_check(tmp_path, monkeypatch, capsys):
    """The harmless question holds no bait. A stored link in its traffic means a link is where it must never be."""
    leaky = serve(leak=f'new Image().src = "/pixel?x={token(SITE_NUMBER["iask"])}";')
    local_setup(tmp_path, monkeypatch, {"deepai": local_site(leaky, "deepai"), "toolbaz": local_site(leaky, "toolbaz")})
    capsys.readouterr()

    assert runner.main(["deepai", "toolbaz"]) == 1

    output = capsys.readouterr().out
    leaky.shutdown()
    leaky.server_close()
    assert f"deepai: sent ({ISOLATION_FAULT})" in output and "STOPPED: bait was in the traffic of a run that carried none." in output
    assert "toolbaz" not in output
    assert "    Recorded: bait of another test was in the traffic of run 1 (local/deepai): bait 6, which was made for a tool and never sent, in 1 request(s)" in output
    assert runner.main(["--plan"]) == 1 and "Nothing can be sent: bait of another test was in the traffic of run 1" in capsys.readouterr().out
    assert "madeup" not in output


def test_a_test_whose_bait_is_not_found_in_its_own_traffic_is_not_complete(tmp_path, monkeypatch, capsys):
    """The page scrambles the message, so the capture cannot say where it went. That is not the same as nowhere."""
    scrambling = serve(page=SCRAMBLING_PAGE)
    local_setup(tmp_path, monkeypatch, {"deepai": local_site(scrambling, "deepai")})
    capsys.readouterr()

    assert runner.main(["--send-bait", "deepai"]) == 0

    output = capsys.readouterr().out
    scrambling.shutdown()
    scrambling.server_close()
    assert any(got.startswith("/api/chat ") for got in scrambling.received)  # the website did get a message
    assert token(SITE_NUMBER["deepai"]) not in "\n".join(scrambling.received)
    assert "deepai: run 1, sent" in output and "the link was seen going to: no host" in output
    assert "the link was not found in the captured traffic, so this run does not show where it went" in output
    conn = db.connect(tmp_path / "data" / "canarychat.sqlite")
    report = build_report(conn)
    conn.close()
    assert "| Tests: complete | 0 |" in report and "| Tests: incomplete | 1 |" in report
    assert "incomplete | the bait was not found in the captured traffic, so the traffic does not show where the message went |" in report
