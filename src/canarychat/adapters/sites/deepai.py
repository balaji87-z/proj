from canarychat.adapters.web import WebAdapter


class DeepAI(WebAdapter):
    """TARGETS.md section 2, site 1."""

    name = "deepai.org/chat"
    url = "https://deepai.org/chat"
    input = "#persistentChatbox"
    send_button = "#chatSubmitButton"
    answer = ".outputBox > .markdownContainer"
