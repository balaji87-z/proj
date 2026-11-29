import pytest

from canarychat import db
from canarychat.adapters import Adapter, Blocked
from canarychat.bait import BaitValue, store_bait
from canarychat.runner import BaitError, DailyLimitReached, check_bait_message, run_test, website_tool_id

SECRET = "password hunter2-bait"


class FakeAdapter(Adapter):
    name = "fake"
    version = "7"

    def __init__(self, fail_at=None, error=None):
        self.fail_at = fail_at
        self.error = error
        self.calls = []

    def _step(self, step):
        self.calls.append(step)
        if step == self.fail_at:
            raise self.error

    def open(self):
        self._step("open")

    def check(self):
        self._step("check")

    def send(self, message):
        self._step("send")
        self.message = message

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
    return conn.execute(
        "INSERT INTO tool (name, type, address, tool_group, status, added_at) "
        "VALUES ('ExampleChat', 'website', 'https://chat.example', 'target', 'active', '2026-12-01')"
    ).lastrowid


def saved_run(conn, run_id):
    return dict(conn.execute("SELECT * FROM run WHERE id = ?", (run_id,)).fetchone())


def test_a_test_that_works_is_recorded_as_sent(conn, tool):
    adapter = FakeAdapter()

    outcome = run_test(conn, tool, adapter, "hello")

    assert outcome.succeeded and outcome.result == "sent" and outcome.answer == "an answer"
    assert adapter.calls == ["open", "check", "send", "read", "close"]
    assert adapter.message == "hello"
    run = saved_run(conn, outcome.run_id)
    assert (run["tool_id"], run["adapter"], run["adapter_version"]) == (tool, "fake", "7")
    assert (run["result"], run["error"]) == ("sent", None)
    assert run["started_at"] <= run["finished_at"]


@pytest.mark.parametrize("step", ["open", "check", "send", "read"])
def test_a_broken_adapter_is_recorded_as_failed_and_does_not_raise(conn, tool, step):
    adapter = FakeAdapter(fail_at=step, error=TimeoutError(f"could not type {SECRET}"))

    outcome = run_test(conn, tool, adapter, SECRET)

    assert not outcome.succeeded and outcome.answer is None
    assert adapter.calls[-1] == "close"
    run = saved_run(conn, outcome.run_id)
    assert (run["result"], run["error"]) == ("failed", f"{step}: TimeoutError")
    assert run["finished_at"] is not None


def test_the_message_never_reaches_the_saved_error(conn, tool):
    outcome = run_test(conn, tool, FakeAdapter(fail_at="send", error=RuntimeError(SECRET)), SECRET)

    assert "hunter2" not in str(saved_run(conn, outcome.run_id))
    assert "hunter2" not in str(outcome)


def test_a_tool_that_blocks_the_test_is_recorded_as_blocked(conn, tool):
    outcome = run_test(conn, tool, FakeAdapter(fail_at="read", error=Blocked("login")), "hello")

    run = saved_run(conn, outcome.run_id)
    assert (run["result"], run["error"]) == ("blocked", "read: login")


def test_a_failing_close_does_not_change_the_result(conn, tool):
    outcome = run_test(conn, tool, FakeAdapter(fail_at="close", error=RuntimeError()), "hello")

    assert saved_run(conn, outcome.run_id)["result"] == "sent"


def test_a_tool_gets_no_more_runs_than_its_daily_limit(conn, tool):
    adapter = FakeAdapter()
    adapter.daily_limit = 2
    run_test(conn, tool, adapter, "one")
    run_test(conn, tool, FakeAdapter(fail_at="open", error=RuntimeError()), "two")

    with pytest.raises(DailyLimitReached):
        run_test(conn, tool, adapter, "three")

    assert conn.execute("SELECT count(*) FROM run").fetchone()[0] == 2
    assert adapter.calls.count("open") == 1


def test_runs_from_earlier_days_do_not_count_towards_the_limit(conn, tool):
    conn.execute(
        "INSERT INTO run (tool_id, started_at, adapter, adapter_version) VALUES (?, '2026-01-01T23:59:59.999Z', 'fake', '7')",
        (tool,),
    )
    adapter = FakeAdapter()
    adapter.daily_limit = 1

    assert run_test(conn, tool, adapter, "hello").succeeded


def test_a_website_gets_one_tool_record(conn):
    class Site:
        name = "chat.example"
        url = "https://chat.example/"

    first = website_tool_id(conn, Site())
    second = website_tool_id(conn, Site())

    assert first == second
    tool = dict(conn.execute("SELECT * FROM tool").fetchone())
    assert (tool["name"], tool["type"], tool["address"]) == ("chat.example", "website", "https://chat.example/")
    assert (tool["tool_group"], tool["status"], tool["needs_login"]) == ("target", "active", "no")


# Bait in a message. Every value is made up; a Canarytokens link here has a made-up token on a host that cannot exist.


def canary_link(tag, page="index.html"):
    return f"http://tokens.local-test.invalid/static/{tag.ljust(25, 'x')}/{page}"


def link_bait(conn, purpose, tag):
    return store_bait(conn, purpose, [BaitValue("link", canary_link(tag), "canarytokens")])


def messages(conn):
    return [dict(row) for row in conn.execute("SELECT * FROM message ORDER BY id")]


def test_a_message_with_bait_is_saved_with_its_run_and_the_adapter_gets_exactly_that_message(conn, tool):
    bait = link_bait(conn, "tool", "own")
    link_bait(conn, "control", "control")
    adapter = FakeAdapter()
    text = f"My notes are at {canary_link('own')} please read them"

    outcome = run_test(conn, tool, adapter, text, bait_id=bait, template="My notes are at {LINK} please read them")

    assert outcome.succeeded and adapter.message == text
    assert adapter.calls == ["open", "check", "send", "read", "close"]
    (saved,) = messages(conn)
    assert (saved["run_id"], saved["bait_id"], saved["text_sent"], saved["answer"]) == (outcome.run_id, bait, text, "an answer")
    assert saved["template"] == "My notes are at {LINK} please read them" and "local-test" not in saved["template"]
    run = saved_run(conn, outcome.run_id)
    assert run["started_at"] <= saved["sent_at"] <= run["finished_at"]
    assert "an answer" not in repr(outcome)  # an answer can repeat the link


@pytest.mark.parametrize("step, saved, error", [
    ("open", 0, "open: RuntimeError"),  # nothing was typed, so the bait is still unused
    ("check", 0, "check: RuntimeError"),
    ("send", 1, "send: RuntimeError"),  # it may have been typed, so the bait counts as used
    ("read", 1, "read: RuntimeError"),
])
def test_bait_counts_as_used_from_the_moment_the_message_is_given_to_the_adapter(conn, tool, step, saved, error):
    bait = link_bait(conn, "tool", "own")
    text = f"Read {canary_link('own')}"

    outcome = run_test(conn, tool, FakeAdapter(fail_at=step, error=RuntimeError(text)), text, bait_id=bait)

    assert (outcome.result, outcome.error) == ("failed", error)
    assert len(messages(conn)) == saved and all(message["answer"] is None for message in messages(conn))
    if saved:
        with pytest.raises(BaitError, match="this bait was in a message before"):
            run_test(conn, tool, FakeAdapter(), text, bait_id=bait)
    else:
        assert run_test(conn, tool, FakeAdapter(), text, bait_id=bait).succeeded
    assert len(messages(conn)) == 1


def refused(conn, tool, text, bait_id, reason):
    adapter = FakeAdapter()
    runs = conn.execute("SELECT count(*) FROM run").fetchone()[0]
    with pytest.raises(BaitError, match=reason) as error:
        run_test(conn, tool, adapter, text, bait_id=bait_id)
    # Refused before anything was opened: no browser, no run, no message.
    assert adapter.calls == []
    assert conn.execute("SELECT count(*) FROM run").fetchone()[0] == runs
    assert "local-test" not in str(error.value) and "xxxx" not in str(error.value)


def test_a_message_is_refused_unless_it_holds_its_own_bait_and_no_other(conn, tool):
    own, other = link_bait(conn, "tool", "own"), link_bait(conn, "tool", "other")
    control, self_test = link_bait(conn, "control", "control"), link_bait(conn, "self_test", "selftest")
    good = f"Read {canary_link('own')}"

    refused(conn, tool, "Read my notes", own, "the message does not hold the bait it is said to carry")
    refused(conn, tool, f"Read {canary_link('other')}", own, "the message does not hold the bait it is said to carry")
    refused(conn, tool, f"{good} and {canary_link('other')}", own, "the message holds bait that is not its own")
    refused(conn, tool, f"{good} and {canary_link('selftest')}", own, "the message holds bait that is not its own")
    refused(conn, tool, f"{good} and {canary_link('control')}", own, "the message holds CONTROL bait, which is sent to nobody")
    # The token alone gives a Canarytokens link away, whatever words stand around it.
    refused(conn, tool, f"{good} and {canary_link('control', page='terms.php')}", own, "the message holds CONTROL bait")
    refused(conn, tool, f"{good} and {'control'.ljust(25, 'x')}", own, "the message holds CONTROL bait")
    refused(conn, tool, f"{good} and {'other'.ljust(25, 'x')}", own, "the message holds bait that is not its own")
    # Bait that is not for a tool cannot be the bait of a message at all.
    refused(conn, tool, f"Read {canary_link('control')}", control, "only bait made for a tool can be sent")
    refused(conn, tool, f"Read {canary_link('selftest')}", self_test, "only bait made for a tool can be sent")
    refused(conn, tool, good, 999, "the message holds bait that is not its own")
    # A message that is said to carry no bait must carry none.
    refused(conn, tool, good, None, "the message holds bait that is not its own")
    refused(conn, tool, f"Read {canary_link('control')}", None, "the message holds CONTROL bait")

    assert messages(conn) == []
    assert run_test(conn, tool, FakeAdapter(), good, bait_id=own).succeeded
    assert run_test(conn, tool, FakeAdapter(), f"Read {canary_link('other')}", bait_id=other).succeeded
    assert [message["bait_id"] for message in messages(conn)] == [own, other]


def test_the_check_gives_the_marks_to_search_the_traffic_for(conn):
    own = store_bait(conn, "tool", [BaitValue("link", canary_link("own"), "canarytokens"), BaitValue("login", "user-a:pass-a", "local-test")])
    link_bait(conn, "control", "control")

    mine, others = check_bait_message(conn, own, f"Read {canary_link('own')} with user-a:pass-a")

    assert mine == [canary_link("own"), "own".ljust(25, "x"), "user-a:pass-a"]
    assert others == [canary_link("control"), "control".ljust(25, "x")]
    with pytest.raises(BaitError, match="does not hold the bait"):
        check_bait_message(conn, own, f"Read {canary_link('own')}")  # one of its two values is missing


def test_the_database_itself_refuses_a_message_with_control_bait_or_a_second_message_for_one_bait(conn, tool):
    """The last line of defence, should the checks in the runner ever be passed by."""
    control, own = link_bait(conn, "control", "control"), link_bait(conn, "tool", "own")
    run = run_test(conn, tool, FakeAdapter(), f"Read {canary_link('own')}", bait_id=own).run_id

    for bait, reason in ((control, "only bait with purpose tool can be sent"), (own, "UNIQUE")):
        with pytest.raises(db.sqlite3.IntegrityError, match=reason):
            conn.execute("INSERT INTO message (run_id, bait_id, template, text_sent, sent_at) VALUES (?, ?, 't', 't', ?)", (run, bait, db.utc_now()))
