"""The four actions every adapter offers (ARCHITECTURE.md section 4)."""

from abc import ABC, abstractmethod


class Adapter(ABC):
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
