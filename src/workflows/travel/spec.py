"""The Travel plug-in, as the composition root registers it (ARCHITECTURE.md §2.5)."""

from collections.abc import Callable

from core.contracts import Id, TravelDraft, TravelFacts
from core.orchestration.registry import WorkflowSpec


def travel_spec(
    policies: tuple[Id, ...], wait: Callable[[int], None]
) -> WorkflowSpec[TravelFacts, TravelDraft]:
    raise NotImplementedError
