"""One small file per website (PRD R7). Add a site: write its file, then list it here."""

from canarychat.adapters.sites.aichatting import AIChatting
from canarychat.adapters.sites.chatai import ChatAI
from canarychat.adapters.sites.deepai import DeepAI
from canarychat.adapters.sites.iask import IAsk
from canarychat.adapters.sites.toolbaz import Toolbaz

SITES = {
    "deepai": DeepAI,
    "toolbaz": Toolbaz,
    "aichatting": AIChatting,
    "chatai": ChatAI,
    "iask": IAsk,
}
