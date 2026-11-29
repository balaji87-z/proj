from canarychat.adapters.web import GOOGLE_CONSENT, WebAdapter


class ChatAI(WebAdapter):
    """TARGETS.md section 2, site 6."""

    name = "chatai.org"
    url = "https://chatai.org/chat"
    input = 'textarea[placeholder="Send a message..."]'
    send_button = ".send-btn"
    answer = ".msg-assistant .prose"
    dismiss = (GOOGLE_CONSENT,)
