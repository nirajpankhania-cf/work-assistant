"""The Travel rows of the action table (ARCHITECTURE.md §4.1). The kernel's own rows run before them."""

from typing import Any

from core.contracts import Proposal
from core.orchestration.registry import ActionRow
from workflows.travel.match import PENDING


def _found(proposal: Proposal[Any, Any], *kinds: str) -> bool:
    return any(finding.kind in kinds for finding in proposal.findings)


def _drafted(proposal: Proposal[Any, Any]) -> bool:
    return proposal.draft is not None


ROWS: tuple[ActionRow, ...] = (
    ActionRow(lambda p: _drafted(p) and _found(p, "pending_trip_request"), "amend", "confirmed", PENDING),
    ActionRow(_drafted, "submit", "confirmed", PENDING),
    ActionRow(
        lambda p: _found(p, "no_business_event", "no_suitable_option"),
        "clarify",
        "record_unresolved",
        ("draft",),
    ),
    # No option and no record that explains it: the fare engine is down. Only this end is tried again.
    ActionRow(lambda _: True, "clarify", "dependency_down", ("draft",)),
)
