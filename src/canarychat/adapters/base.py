"""The four actions every adapter offers (ARCHITECTURE.md section 4)."""

from abc import ABC, abstractmethod


class Blocked(Exception):
    """The tool stopped the test: login, CAPTCHA, payment or a bot block.

    The text is a short fixed reason. It is saved with the run, so it must never hold message text.
    """


class Adapter(ABC):
    name: str
    version: str = "1"
    # PRD R6. A tool that states a lower limit gets a lower number in its own file.
    daily_limit: int = 10

    @abstractmethod
    def open(self) -> None:
        """Reach the tool and get it ready for one message."""

    @abstractmethod
    def send(self, message: str) -> None:
        """Send one message to the tool."""

    @abstractmethod
    def read(self) -> str:
        """Wait for the tool's answer and return it."""

    @abstractmethod
    def close(self) -> None:
        """Leave the tool and release everything that was opened."""
