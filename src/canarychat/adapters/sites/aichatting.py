from canarychat.adapters.web import WebAdapter


class AIChatting(WebAdapter):
    """TARGETS.md section 2, site 4."""

    name = "aichatting.net"
    url = "https://www.aichatting.net/"
    input = 'textarea[placeholder="Type a message..."]'
    # The site's class names end in a generated code that changes when the site is rebuilt.
    # The second part leaves out the word "thinking" that the site shows while it waits.
    answer = '[class*="ChatBoxMessage_answerContent"] [class*="react-markdown"]'
