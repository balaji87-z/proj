"""Adapters: each one knows how to talk to one kind of tool (PRD R1 to R4, R7)."""

from canarychat.adapters.base import Adapter, Blocked

__all__ = ["Adapter", "Blocked"]
