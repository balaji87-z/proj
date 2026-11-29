import importlib
import inspect

import pytest

from canarychat.adapters import Adapter

PARTS = [
    "runner",
    "bait",
    "canarytokens",
    "messages",
    "adapters.web",
    "adapters.telegram",
    "adapters.extension",
    "capture",
    "owners",
    "receivers",
    "db",
    "matcher",
    "classifier",
    "notifier",
    "summaries",
    "reports",
]


@pytest.mark.parametrize("part", PARTS)
def test_part_imports(part):
    importlib.import_module(f"canarychat.{part}")


def test_adapter_offers_the_four_actions():
    assert Adapter.__abstractmethods__ == {"open", "send", "read", "close"}
    assert inspect.isabstract(Adapter)
