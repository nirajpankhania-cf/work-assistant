"""Talking to the employee (ARCHITECTURE.md §2.5). Only the Liaison holds a channel, bound to one task.

Budgets and the journal are in the Liaison, not here.
"""

from typing import Literal, Protocol

from core.contracts import About, Draft, Id, Sha256, Shape
from core.records import Answer


class Confirmed(Shape):
    confirmation_id: Id
    service_hash: Sha256


class DeclineReply(Shape):
    """The employee's own words. Read once into a Declined and then dropped."""

    comment: str


class ChannelClosed(Exception):
    """No answer will come: the service's cap was reached, or it did not respond."""

    def __init__(self, kind: Literal["cap_reached", "no_response"]) -> None:
        super().__init__(kind)
        self.kind = kind


class EmployeeChannel(Protocol):
    def ask(self, about: About, question: str) -> Answer:
        """`question` comes from a template. Raises ChannelClosed."""

    def confirm(self, draft: Draft) -> Confirmed | DeclineReply:
        """Shows exactly this draft. Raises ChannelClosed."""
