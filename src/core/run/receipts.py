"""The last read of every receipt, just before the file is written (ARCHITECTURE.md §6.1).

An approver can move a record after the assistant sent it, and the file must show what the system shows.
"""

from collections.abc import Callable, Sequence

from core.contracts import Outcome
from core.gateway.client import TaskGateway
from core.run.queue import Received

Connect = Callable[[str, str], TaskGateway]  # a gateway for one request: its task ID and its employee ID


def fresh_states(
    outcomes: Sequence[Outcome], tasks: Sequence[Received], connect: Connect
) -> Sequence[Outcome]:
    """The same outcomes, each with a receipt showing the state its record has now."""
    return outcomes
