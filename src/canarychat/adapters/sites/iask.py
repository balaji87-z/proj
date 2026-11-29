from canarychat.adapters.web import WebAdapter


class IAsk(WebAdapter):
    """TARGETS.md section 2, site 18. An AI search tool: the answer opens on a new page."""

    name = "iask.ai"
    url = "https://iask.ai/"
    # The send button stays off for text typed before the page has connected to its server.
    ready = "[data-phx-main].phx-connected"
    input = "#q-main"
    send_button = "#main-ask-button"
    answer = "#output #text"
    dismiss = ('#cookie-consent button[value="accept-all"]',)
