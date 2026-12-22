"""The Travel rows of the action table (ARCHITECTURE.md §4.1). The kernel's own rows run before them."""

from typing import Any

from core.contracts import Proposal
from core.orchestration.registry import ActionRow
from workflows.travel.match import PENDING


def _drafted(proposal: Proposal[Any, Any]) -> bool:
    return proposal.draft is not None


ROWS: tuple[ActionRow, ...] = (ActionRow(_drafted, "submit", "confirmed", PENDING),)
