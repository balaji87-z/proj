"""Web adapter: a real browser driven by Playwright, fresh profile each run.

A site file in `sites/` sets the fields below. It overrides a method only when the site needs a special step.
"""

import time
from contextlib import contextmanager, suppress
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

from canarychat.adapters.base import Adapter, Blocked
from canarychat.capture import site_of

# The cookie window of Google's consent tool, which many advert-funded sites show.
GOOGLE_CONSENT = "button.fc-cta-consent"


class NoAnswer(Exception):
    """The message was sent and no answer came back in time."""


class OffSite(Exception):
    """The browser is no longer on the website being tested, so the message was not typed."""


class WebAdapter(Adapter):
    url: str
    input: str  # the box the message is typed into
    send_button: str | None = None  # None: the message is sent with the Enter key
    ready: str | None = None  # shown once the page can take a message; typing earlier would be lost
    answer: str  # the tool's answer; the last match on the page is read
    dismiss: tuple[str, ...] = ()  # cookie windows and the like, clicked away when they show
    # The full Chromium browser. None gives Playwright's cut-down headless browser, which starts faster.
    channel: str | None = "chromium"

    # Looked for only after a step has failed, to tell "blocked" from "broken".
    block_signs: dict[str, str] = {
        'iframe[src*="challenges.cloudflare.com"]': "bot check",
        'iframe[src*="recaptcha/api2/bframe"]': "bot check",
        'iframe[src*="hcaptcha.com"]': "bot check",
        'input[type="password"]': "login",
    }

    def __init__(self, headless: bool = True, timeout: float = 60.0, settle: float = 3.0):
        self.headless = headless
        self.timeout = timeout  # seconds allowed for each step
        self.settle = settle  # the answer is complete once it has not changed for this long
        self.proxy: str | None = None  # the address of the capture proxy, set before open()
        self.page = None
        self._browser = None
        self._playwright = None
        self._page_crashed = False

    def open(self) -> None:
        self._playwright = sync_playwright().start()
        # A new browser and a new context: no cookies, storage, accounts or extensions from any earlier run.
        self._browser = self._playwright.chromium.launch(
            headless=self.headless, channel=self.channel, proxy={"server": self.proxy} if self.proxy else None
        )
        # The capture proxy signs every site with its own certificate, which the browser would refuse.
        # The proxy itself still checks the real certificate of every site.
        self.page = self._browser.new_context(ignore_https_errors=bool(self.proxy)).new_page()
        self.page.set_default_timeout(self.timeout * 1000)
        self._page_crashed = False
        self.page.on("crash", self._note_page_crash)
        for selector in self.dismiss:
            self.page.add_locator_handler(self.page.locator(selector).first, lambda window: window.click())
        with self._blocked_or_broken():
            self.page.goto(self.url, wait_until="domcontentloaded")
            # The page's scripts get time to start. Adverts can keep a page loading for ever, so this wait is short.
            with suppress(PlaywrightTimeout):
                self.page.wait_for_load_state("load", timeout=10_000)
            if self.ready:
                self.page.locator(self.ready).first.wait_for()

    def check(self) -> None:
        """The page is still on the tested website and shows the box for the message."""
        with self._blocked_or_broken():
            self._stay_on_site()
            self.page.locator(self.input).first.wait_for()
            # A page can move on while the box is awaited, so the site is looked at again.
            self._stay_on_site()

    def _stay_on_site(self, address: str | None = None) -> None:
        # A site can send the browser elsewhere: a login service, a parked name, a new owner.
        # A message typed there would give this website's bait to another site.
        address = self.page.url if address is None else address
        if site_of(address) != site_of(self.url):
            raise OffSite()
        # A page that was https and no longer is would send the message where anyone on the way can read it.
        if urlsplit(self.url).scheme == "https" and urlsplit(address).scheme != "https":
            raise OffSite()

    def _box(self):
        """The box for the message, as an element of a document that is on the tested website.

        The element belongs to that one document. If the page moves on after this, typing into it fails;
        it cannot reach a box of the same name on the new page.
        """
        box = self.page.locator(self.input).first.element_handle()
        self._stay_on_site(box.evaluate("box => box.ownerDocument.location.href"))
        return box

    def send(self, message: str) -> None:
        with self._blocked_or_broken():
            for last_try in (False, False, True):
                self._stay_on_site()
                try:
                    self._box().fill(message)
                    break
                except PlaywrightTimeout:
                    raise
                except PlaywrightError:
                    # The page redrew the box or moved on. On the tested website the new box is tried;
                    # anywhere else the check above ends the sending.
                    if last_try:
                        raise
            if self.send_button:
                self.page.locator(self.send_button).first.click()
            else:
                self.page.locator(self.input).first.press("Enter")

    def read(self) -> str:
        answers = self.page.locator(self.answer)
        deadline = time.monotonic() + self.timeout
        text, unchanged_since = "", time.monotonic()
        while time.monotonic() < deadline:
            self.page.wait_for_timeout(250)
            try:
                texts = [found.strip() for found in answers.all_inner_texts()]
            except PlaywrightError:
                continue  # the page was moving to a new address at that moment
            latest = texts[-1] if texts else ""
            if latest != text:
                text, unchanged_since = latest, time.monotonic()
            elif text and time.monotonic() - unchanged_since >= self.settle:
                return text
        if reason := self._block_reason():
            raise Blocked(reason)
        raise NoAnswer()

    def _note_page_crash(self, _page) -> None:
        self._page_crashed = True

    def crashed(self) -> bool:
        """The browser is gone, or its page is, and close() was not what ended it."""
        if self._browser is None:
            return False
        try:
            return self._page_crashed or not self._browser.is_connected() or self.page.is_closed()
        except Exception:
            return True

    def close(self) -> None:
        browser, playwright = self._browser, self._playwright
        self.page = self._browser = self._playwright = None
        try:
            if browser:
                browser.close()
        finally:
            if playwright:
                playwright.stop()

    def _block_reason(self) -> str | None:
        for selector, reason in self.block_signs.items():
            # Sites keep hidden login forms in the page, so only a sign that is shown counts.
            if self.page.locator(f"{selector}:visible").count():
                return reason
        return None

    @contextmanager
    def _blocked_or_broken(self):
        """Turns a failed browser step into Blocked when the page shows a login or a bot check."""
        try:
            yield
        except PlaywrightError:
            if reason := self._block_reason():
                raise Blocked(reason) from None
            raise
