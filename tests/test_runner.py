import pytest

from canarychat import db
from canarychat.adapters import Adapter, Blocked
from canarychat.runner import DailyLimitReached, run_test, website_tool_id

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
    assert adapter.calls == ["open", "send", "read", "close"]
    assert adapter.message == "hello"
    run = saved_run(conn, outcome.run_id)
    assert (run["tool_id"], run["adapter"], run["adapter_version"]) == (tool, "fake", "7")
    assert (run["result"], run["error"]) == ("sent", None)
    assert run["started_at"] <= run["finished_at"]


@pytest.mark.parametrize("step", ["open", "send", "read"])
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
