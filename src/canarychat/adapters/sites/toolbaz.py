from canarychat.adapters.web import WebAdapter


class Toolbaz(WebAdapter):
    """TARGETS.md section 2, site 2."""

    name = "toolbaz.com/writer/chat-gpt-alternative"
    url = "https://toolbaz.com/writer/chat-gpt-alternative"
    input = "#input"
    send_button = "#main_btn"
    answer = "#output"
    dismiss = ('text="Continue with Recommended Cookies"',)
