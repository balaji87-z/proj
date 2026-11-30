"""The whole one-day test of release 1, from the empty setup file to the report, as a person would run it.

Every step is the real command. The five websites are small chat pages served from this machine, each with
a tracker on another host, opened in a real browser through the real capture proxy. The seven links are made
up, on a host that cannot resolve, and the alert email of the self-test is written here. Nothing leaves this machine.
"""

import re
import stat
from datetime import datetime, timezone

import pytest
from test_bait_sending import local_site, serve
from test_canarytokens import HOST, alert_mail, link, token

from canarychat import canarytokens, db, reports, runner
from canarychat.adapters.sites import SITES

CONTROL, SELF_TEST = 0, 1
SITE_NUMBER = {site: index for index, site in enumerate(SITES, start=2)}


@pytest.fixture
def websites(tmp_path, monkeypatch):
    servers = {site: serve() for site in SITES}
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(canarytokens, "TOKEN_HOSTS", (HOST,))
    monkeypatch.setattr(runner, "SITES", {site: local_site(server, site) for site, server in servers.items()})
    yield servers
    for server in servers.values():
        server.shutdown()
        server.server_close()


def fill_in(path):
    """Paste one made-up link into each entry of the file that init wrote, from top to bottom, as the guide says."""
    numbers = iter(range(7))
    text = re.sub(r'^link = ""$', lambda _: f'link = "{link(next(numbers))}"', path.read_text(), flags=re.MULTILINE)
    assert next(numbers, None) is None  # the file had exactly seven places for a link
    path.write_text(text)


def got(servers):
    return {site: "\n".join(server.received) for site, server in servers.items()}


def test_the_one_day_test_from_the_empty_file_to_the_report(tmp_path, websites, capsys):
    data = tmp_path / "data"
    printed = []

    def run(command, arguments, expected):
        assert command(arguments) == expected, (arguments, capsys.readouterr().out)
        printed.append(capsys.readouterr().out)
        return printed[-1]

    # Step 1: the links. Nothing can be sent while the file is empty, while nothing is stored,
    # and while the alarm of the self-test is not recorded.
    run(canarytokens.main, ["init"], 0)
    assert "Not ready: 7 thing(s) to put right" in run(canarytokens.main, ["check"], 1)
    assert "The Canarytokens setup is not ready" in run(runner.main, ["--send-bait", "all"], 1)
    fill_in(data / "canarytokens.toml")
    assert "Ready: 5 website links, 1 control link and 1 self-test link." in run(canarytokens.main, ["check"], 0)
    assert "There is no database yet" in run(runner.main, ["--send-bait", "all"], 1)
    assert "open the self-test link yourself, once, before" in run(canarytokens.main, ["store"], 0)
    assert "the alarm of the self-test link is not recorded" in run(runner.main, ["--plan"], 1)
    assert "the alarm of the self-test link is not recorded" in run(runner.main, ["--send-bait", "all"], 1)
    assert got(websites) == dict.fromkeys(SITES, "")  # no website has been contacted so far

    # Step 2: the self-test. The alert email quotes the memo that the file gives the self-test entry.
    mail = data / "alerts" / "self-test.eml"
    mail.parent.mkdir()
    mail.write_bytes(alert_mail(memo="cc-r1-self-test", when=datetime.now(timezone.utc)))
    mail.chmod(0o600)
    assert f"Receiver self-test of {db.utc_now()[:10]}: passed." in run(canarytokens.main, ["self-test", str(mail)], 0)

    # Step 3: one message to each website, with traffic capture on.
    plan = run(runner.main, ["--plan"], 0)
    assert plan.count("its own link is stored and was never sent") == 5 and got(websites) == dict.fromkeys(SITES, "")
    sent = run(runner.main, ["--send-bait", "all"], 0)
    assert sent.count(", sent") == 5
    assert sent.count("the link was seen going to: 127.0.0.1 (first party, owner unknown), localhost (third party, owner unknown)") == 5
    for site, received in got(websites).items():
        # Each website got one message with its own link, also at its tracker, and no part of any other link.
        assert received.count(link(SITE_NUMBER[site])) == 1 and received.count(token(SITE_NUMBER[site])) == 2
        assert [number for number in range(7) if token(number) in received] == [SITE_NUMBER[site]]
    # A second try sends nothing: every link is spent.
    again = run(runner.main, ["--send-bait", "all"], 1)
    assert again.count("its link was already used in run") == 5
    assert all(received.count("/api/chat ") == 1 for received in got(websites).values())

    # Steps 4 and 5: the saved traffic and the report.
    conn = db.connect(data / "canarychat.sqlite")
    report_file = reports.write_report(conn)
    report = report_file.read_text()
    saved = conn.execute(
        "SELECT run.id, run.result, run.error, message.text_sent, message.answer, bait.purpose, "
        "(SELECT count(*) FROM capture_flow WHERE run_id = run.id AND bait_seen = 1 AND party = 'third') AS third "
        "FROM run JOIN message ON message.run_id = run.id JOIN bait ON bait.id = message.bait_id ORDER BY run.id"
    ).fetchall()
    assert [(row["result"], row["error"], row["answer"], row["purpose"], row["third"]) for row in saved] == [("sent", None, "noted", "tool", 1)] * 5
    assert [link(number) in row["text_sent"] for row, number in zip(saved, SITE_NUMBER.values())] == [True] * 5
    assert conn.execute("SELECT count(*) FROM canary_event WHERE class IS NOT 'self_test'").fetchone()[0] == 0
    conn.close()
    for line in (
        "| Tests: complete | 5 |",
        "| Tests: incomplete | 0 |",
        "| Verified evidence | 0 |",
        "| Observations that are not evidence yet | 5 |",
        "Control bait: Silent. 1 control bait(s) made, none accessed.",
        "Receiver self-test: Passed on 1 of 1 day(s) it was run",
        "Bait sent to tools: 5 message(s).",
        "Stop on all sending: none on record.",
    ):
        assert line in report, line
    assert report.count("The bait was seen in traffic from our test browser to localhost (owner unknown) in 1 run(s)") == 5

    # Step 5: the one-page result, with the time of the look at the control link. The stand-in tracker has no
    # verified owner, so the list of companies is not whole yet and the check is not passed.
    now = datetime.now(timezone.utc)
    result = run(reports.main, ["result", f"{now:%Y-%m-%d}", f"{now:%H:%M}"], 1)
    result_file = data / "reports" / f"release-1-result-{db.utc_now()[:10]}.md"
    assert result.startswith(result_file.read_text()) and "Not passed: 2 of 3 parts hold." in result
    assert result.count(": complete | ") == 5 and result.count("| its own site (127.0.0.1); owner unknown (localhost) | none on record |") == 5
    assert "| The self-test alarm arrived | Passed |" in result and "| The control link stayed silent | Passed | Silent up to " in result
    assert "The owner of a host that got the message is not verified for: local/deepai, local/toolbaz" in result

    # Nothing that was printed or reported holds a link, a token or an answer, and everything saved is private.
    for text in (*printed, report):
        assert "madeup" not in text and HOST not in text and "noted" not in text
    private = [data / "canarytokens.toml", data / "canarychat.sqlite", report_file, result_file, *(data / "traffic").iterdir()]
    assert len(private) == 9 and all(stat.S_IMODE(path.stat().st_mode) == 0o600 for path in private)
