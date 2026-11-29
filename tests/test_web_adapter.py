"""The web adapter against a small chat site served from this machine. No real site is contacted."""

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from canarychat import db
from canarychat.adapters import Blocked
from canarychat.adapters.sites import SITES
from canarychat.adapters.web import NoAnswer, OffSite, PlaywrightError, WebAdapter
from canarychat.bait import BaitValue, store_bait
from canarychat.runner import run_test

CHAT = """
<textarea id="box"></textarea> <button id="go">Send</button>
<form hidden><input type="password"></form>
<div id="visit"></div> <div id="log"></div>
<script>
  const mode = location.pathname.slice(1);
  const earlier = document.cookie.includes("seen=1") || localStorage.getItem("seen");
  document.getElementById("visit").textContent = earlier ? "seen before" : "first visit";
  document.cookie = "seen=1; max-age=3600";
  localStorage.setItem("seen", "1");

  function answer(text) {
    if (mode === "silent") return;
    if (mode === "login") { document.body.insertAdjacentHTML("beforeend", '<input type="password">'); return; }
    const bubble = document.createElement("div");
    bubble.className = "answer";
    document.getElementById("log").append(bubble);
    // The answer arrives in pieces, as it does on a real chat site.
    ["You said: ", text, " (" + document.getElementById("visit").textContent + ")"].forEach(
      (piece, index) => setTimeout(() => { bubble.textContent += piece; }, 200 * (index + 1)));
  }
  const box = document.getElementById("box");
  if (mode === "answer") answer(new URLSearchParams(location.search).get("m"));
  if (mode === "search") {
    // Like an AI search tool: the answer opens on a new page.
    box.onkeydown = (event) => {
      if (event.key === "Enter") setTimeout(() => { location.href = "/answer?m=" + encodeURIComponent(box.value); }, 300);
    };
  } else if (mode === "button") {
    document.getElementById("go").onclick = () => answer(box.value);
    // A cookie window that covers the page a moment after it loads.
    setTimeout(() => document.body.insertAdjacentHTML("beforeend",
      '<div id="cookies" style="position:fixed;inset:0;background:white"><button onclick="this.parentNode.remove()">Accept</button></div>'), 300);
  } else if (mode === "late") {
    // Like a page that connects to its server first: a message typed before that is lost.
    setTimeout(() => {
      box.onkeydown = (event) => { if (event.key === "Enter") answer(box.value); };
      document.body.className = "connected";
    }, 800);
  } else {
    box.onkeydown = (event) => { if (event.key === "Enter") { event.preventDefault(); answer(box.value); } };
  }
</script>
"""
BOT_CHECK = '<title>Just a moment...</title><iframe src="/challenges.cloudflare.com/turnstile" width="300" height="65"></iframe>'


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = BOT_CHECK if self.path == "/botcheck" else "" if "challenges" in self.path else CHAT
        if self.path == "/moved":
            # The website sends the browser on to another site, which has a chat box of its own.
            body = f'<script>setTimeout(() => location.replace("http://localhost:{self.server.server_port}/chat"), 300)</script>'
        if self.path.startswith("/answer"):
            time.sleep(0.4)  # the new page takes a moment to arrive
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def site():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def adapter_for(site, page, **fields):
    class Local(WebAdapter):
        name = f"local/{page}"
        url = f"{site}/{page}"
        input = "#box"
        answer = ".answer"
        # Starting the full browser again within 10 seconds of the last start is slow on this machine.
        channel = None

    for field, value in fields.items():
        setattr(Local, field, value)
    return Local(timeout=3, settle=0.7)


def test_a_message_is_sent_and_the_whole_answer_is_read(site):
    adapter = adapter_for(site, "chat", channel=WebAdapter.channel)
    adapter.open()
    try:
        adapter.send("hello there")
        assert adapter.read() == "You said: hello there (first visit)"
    finally:
        adapter.close()


def test_every_session_starts_fresh(site):
    for _ in range(2):
        adapter = adapter_for(site, "chat")
        adapter.open()
        try:
            # The page stores a cookie and local storage on every visit and reports whether it found them.
            assert adapter.page.locator("#visit").inner_text() == "first visit"
        finally:
            adapter.close()


def test_a_send_button_is_used_and_a_cookie_window_is_closed_first(site):
    adapter = adapter_for(site, "button", send_button="#go", dismiss=("#cookies button",))
    adapter.open()
    try:
        adapter.page.wait_for_function("document.getElementById('cookies')")
        adapter.send("hello")
        assert adapter.read().startswith("You said: hello")
        assert adapter.page.locator("#cookies").count() == 0
    finally:
        adapter.close()


def test_the_adapter_waits_until_the_page_can_take_a_message(site):
    adapter = adapter_for(site, "late", ready="body.connected")
    adapter.open()
    try:
        adapter.send("hello")
        assert adapter.read().startswith("You said: hello")
    finally:
        adapter.close()


def test_an_answer_that_opens_on_a_new_page_is_read(site):
    adapter = adapter_for(site, "search")
    adapter.open()
    try:
        adapter.send("hello")
        assert adapter.read() == "You said: hello (seen before)"
        assert "/answer" in adapter.page.url
    finally:
        adapter.close()


def test_reading_goes_on_after_a_moment_when_the_page_cannot_be_read(site, monkeypatch):
    adapter = adapter_for(site, "chat")
    adapter.open()
    try:
        locator_class = type(adapter.page.locator(".answer"))
        real, calls = locator_class.all_inner_texts, []

        def flaky(self):
            calls.append(1)
            if len(calls) <= 2:
                raise PlaywrightError("Execution context was destroyed, most likely because of a navigation")
            return real(self)

        monkeypatch.setattr(locator_class, "all_inner_texts", flaky)
        adapter.send("hello")
        assert adapter.read().startswith("You said: hello")
        assert len(calls) > 2
    finally:
        adapter.close()


def test_no_answer_is_an_error(site):
    adapter = adapter_for(site, "silent")
    adapter.open()
    try:
        adapter.send("hello")
        with pytest.raises(NoAnswer):
            adapter.read()
    finally:
        adapter.close()


def test_a_login_window_after_sending_means_blocked(site):
    adapter = adapter_for(site, "login")
    adapter.open()
    try:
        adapter.send("hello")
        with pytest.raises(Blocked, match="login"):
            adapter.read()
    finally:
        adapter.close()


def test_a_bot_check_instead_of_the_chat_means_blocked(site):
    adapter = adapter_for(site, "botcheck")
    adapter.open()
    try:
        with pytest.raises(Blocked, match="bot check"):
            adapter.send("hello")
    finally:
        adapter.close()


def test_close_is_safe_before_open_and_after_a_failed_open():
    adapter = adapter_for("http://127.0.0.1:1", "chat")
    adapter.close()
    with pytest.raises(PlaywrightError):
        adapter.open()
    adapter.close()
    assert adapter.page is None


@pytest.mark.parametrize(
    ("page", "result", "error"),
    [
        ("chat", "sent", None),
        ("silent", "failed", "read: NoAnswer"),
        ("login", "blocked", "read: login"),
        ("botcheck", "blocked", "check: bot check"),
    ],
)
def test_the_runner_records_whether_a_browser_test_succeeded(site, tmp_path, page, result, error):
    conn = db.connect(tmp_path / "test.sqlite")
    tool = conn.execute(
        "INSERT INTO tool (name, type, address, tool_group, status, added_at) "
        "VALUES ('local', 'website', ?, 'target', 'active', '2026-12-01')",
        (site,),
    ).lastrowid

    outcome = run_test(conn, tool, adapter_for(site, page), "hello")

    run = conn.execute("SELECT result, error, finished_at FROM run WHERE id = ?", (outcome.run_id,)).fetchone()
    assert (run["result"], run["error"]) == (result, error)
    assert run["finished_at"] is not None
    assert outcome.succeeded == (result == "sent")
    conn.close()


@pytest.mark.parametrize("key", SITES)
def test_every_listed_site_is_filled_in(key):
    site_class = SITES[key]
    assert issubclass(site_class, WebAdapter)
    assert site_class.url.startswith("https://")
    assert site_class.name and site_class.input and site_class.answer
    assert 1 <= site_class.daily_limit <= 10


def test_the_five_sites_of_the_one_day_test_are_listed():
    assert [site_class.name for site_class in SITES.values()] == [
        "deepai.org/chat",
        "toolbaz.com/writer/chat-gpt-alternative",
        "aichatting.net",
        "chatai.org",
        "iask.ai",
    ]


def test_a_message_is_not_typed_once_the_browser_has_left_the_website(site):
    adapter = adapter_for(site, "moved")
    try:
        adapter.open()
        with pytest.raises(OffSite):
            adapter.check()
        with pytest.raises(OffSite):
            adapter.send("a message for the first website only")
        # The other site has the same kind of box, and it stayed empty.
        assert adapter.page.url.startswith("http://localhost:")
        assert adapter.page.locator("#box").input_value() == ""
    finally:
        adapter.close()


def other_site(site):
    """The same server under its other name, which is another site with a box of the same name."""
    return site.replace("127.0.0.1", "localhost") + "/chat"


def test_a_page_that_leaves_right_after_the_site_was_checked_gets_no_message(site):
    """The page was on the website when it was looked at, and moved on before the first letter."""
    adapter = adapter_for(site, "chat")
    try:
        adapter.open()
        adapter.check()
        on_site = adapter._stay_on_site
        looked = []

        def then_the_page_moves(address=None):
            on_site(address)
            if not looked:
                looked.append(True)
                adapter.page.goto(other_site(site))

        adapter._stay_on_site = then_the_page_moves
        with pytest.raises(OffSite):
            adapter.send("a message for the first website only")

        assert adapter.page.url == other_site(site)
        assert adapter.page.locator("#box").input_value() == ""
    finally:
        adapter.close()


def test_the_box_belongs_to_the_page_it_was_found_on_and_cannot_type_into_the_next_page(site):
    """The page moves on at the last moment: after its box was found and shown to be on the website."""
    adapter = adapter_for(site, "chat")
    try:
        adapter.open()
        adapter.check()
        find_box = adapter._box

        def box_then_the_page_moves():
            box = find_box()
            adapter.page.goto(other_site(site))
            return box

        adapter._box = box_then_the_page_moves
        with pytest.raises((OffSite, PlaywrightError)):
            adapter.send("a message for the first website only")

        assert adapter.page.url == other_site(site)
        assert adapter.page.locator("#box").input_value() == ""
    finally:
        adapter.close()


def test_a_box_that_the_page_draws_again_is_still_typed_into(site):
    """Pages redraw their parts. A box that was replaced on the same website gets the message at the second try."""
    adapter = adapter_for(site, "chat")
    try:
        adapter.open()
        adapter.check()
        find_box = adapter._box
        redrawn = []

        def box_then_the_page_redraws_it():
            box = find_box()
            if not redrawn:
                redrawn.append(True)
                adapter.page.evaluate("document.getElementById('box').replaceWith(document.getElementById('box').cloneNode())")
            return box

        adapter._box = box_then_the_page_redraws_it
        adapter.send("typed at the second try")

        # The new box has no script behind it, so the Enter key that sends the message stays in it as a line break.
        assert adapter.page.locator("#box").input_value().strip() == "typed at the second try"
    finally:
        adapter.close()


@pytest.mark.parametrize("address, stays", [
    ("https://chat.example.com/chat", True),
    ("https://www.example.com/c/1", True),
    ("http://chat.example.com/chat", False),  # no longer encrypted: anyone on the way could read the message
    ("https://example.org/chat", False),
    ("about:blank", False),
])
def test_a_page_counts_as_the_website_only_on_its_site_and_still_encrypted(address, stays):
    class Secure(WebAdapter):
        url = "https://chat.example.com/chat"

    adapter = Secure()
    adapter.page = SimpleNamespace(url=address)

    if stays:
        adapter._stay_on_site()
    else:
        with pytest.raises(OffSite):
            adapter._stay_on_site()


def test_bait_is_not_spent_on_a_website_that_sends_the_browser_elsewhere(site, tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    tool = conn.execute(
        "INSERT INTO tool (name, type, address, tool_group, status, added_at) "
        "VALUES ('local', 'website', ?, 'target', 'active', '2026-12-01')",
        (site,),
    ).lastrowid
    link = "http://tokens.local-test.invalid/static/madeupxxxxxxxxxxxxxxxxxxx/index.html"
    bait = store_bait(conn, "tool", [BaitValue("link", link, "canarytokens")])

    outcome = run_test(conn, tool, adapter_for(site, "moved"), f"Read {link}", bait_id=bait)

    assert (outcome.result, outcome.error) == ("failed", "check: OffSite")
    assert conn.execute("SELECT count(*) FROM message").fetchone()[0] == 0  # the bait can still be used
    conn.close()
