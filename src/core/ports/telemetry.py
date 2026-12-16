"""Spans (ARCHITECTURE.md §7.2). The allowlist is in core/telemetry/spans.py."""

from collections.abc import Mapping
from contextlib import AbstractContextManager
from typing import Protocol

from core.telemetry.spans import EventName, SpanKind

Value = str | int | float | bool | tuple[str, ...]


class Span(Protocol):
    def set(self, attributes: Mapping[str, Value]) -> None:
        """An attribute outside the allowlist of this span's kind is dropped and counted."""

    def event(self, name: EventName, attributes: Mapping[str, Value]) -> None: ...


class Telemetry(Protocol):
    def span(self, kind: SpanKind, name: str) -> AbstractContextManager[Span]:
        """An exception passing through is not recorded: its text could be private."""
