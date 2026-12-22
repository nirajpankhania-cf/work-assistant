"""The IT rows of the action table (ARCHITECTURE.md §4.1). The kernel's own rows run before them."""

from typing import Any

from core.contracts import Proposal
from core.orchestration.registry import ActionRow

OPEN_STATES = ("pending_owner_approval", "open_service_desk")


def _drafted(proposal: Proposal[Any, Any]) -> bool:
    return proposal.draft is not None


ROWS: tuple[ActionRow, ...] = (ActionRow(_drafted, "submit", "confirmed", OPEN_STATES),)
