"""The IT rows of the action table (ARCHITECTURE.md §4.1). The kernel's own rows run before them."""

from typing import Any

from core.contracts import Proposal
from core.orchestration.registry import ActionRow

OPEN_STATES = ("pending_owner_approval", "open_service_desk")


def _drafted(proposal: Proposal[Any, Any]) -> bool:
    return proposal.draft is not None


def _found(proposal: Proposal[Any, Any], kind: str) -> bool:
    return any(finding.kind == kind for finding in proposal.findings)


ROWS: tuple[ActionRow, ...] = (
    ActionRow(
        lambda p: _drafted(p) and _found(p, "open_ticket"), "update_existing", "confirmed", OPEN_STATES
    ),
    ActionRow(_drafted, "submit", "confirmed", OPEN_STATES),
    ActionRow(lambda p: _found(p, "holds_access"), "no_action", "already_held", ("no_request",)),
    ActionRow(lambda p: _found(p, "resource_unresolved"), "clarify", "record_unresolved", ("draft",)),
)
