"""The Access agent (ARCHITECTURE.md §4.4 step 3): what gather found, put to the rules."""

from collections.abc import Callable

from core.contracts import Id
from core.orchestration.registry import SpecialistInput
from workflows.it.evidence import HistoryReader
from workflows.it.proposal import ITProposal


def specialist(
    policies: tuple[Id, ...], read_history: HistoryReader
) -> Callable[[SpecialistInput], ITProposal]:
    """`policies` are the IDs of the policies that govern an access request, as the caller read them."""

    def propose_access(given: SpecialistInput) -> ITProposal:
        raise NotImplementedError

    return propose_access
