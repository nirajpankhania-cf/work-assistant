"""What a workflow plug-in declares, and what the kernel refuses at load (ARCHITECTURE.md §2.5).

`load_specs` takes the specs as an argument. The kernel never imports a plug-in, and it does not matter here
whether the caller found them through entry points or an explicit list.
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal, get_args

from core.contracts import (
    Action,
    Declined,
    MessageBrief,
    PolicyParams,
    Proposal,
    RequestFrame,
    RouteDecision,
    RouteReason,
    Shape,
    Workflow,
    WriteKind,
)
from core.ports.graph_store import NodeType, TaskGraph
from core.ports.model import ModelPort
from core.ports.service import GET_ROUTES, GetRoute, ServiceReader


class SpecRefused(Exception):
    """The spec cannot be loaded. Lists every reason."""


@dataclass(frozen=True, slots=True)
class EvidenceRead:
    """One read the Evidence agent makes for this workflow, in windows of at most 14 days."""

    route: GetRoute
    window: Literal["none", "request_week", "before_request", "from_service_date"] = "none"
    max_windows: int = 1


@dataclass(frozen=True, slots=True)
class SpecialistInput:
    """All that a specialist may touch. TaskState holds IDs only, so the kernel resolves them first."""

    frame: RequestFrame
    policy: PolicyParams
    graph: TaskGraph
    service: ServiceReader  # bound to this plug-in's get_allowlist
    models: ModelPort


@dataclass(frozen=True, slots=True)
class ActionRow:
    """First match wins. `states` are the states the system may then show, and each needs a template."""

    when: Callable[[Proposal[Any, Any]], bool]
    action: Action
    reason: RouteReason
    states: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class WorkflowSpec[FactsT: Shape, DraftT: Shape]:
    name: Workflow
    intent_schema: type[Shape]
    facts_schema: type[FactsT]
    draft_schema: type[DraftT]
    material_fields: frozenset[str]
    evidence_plan: tuple[EvidenceRead, ...]
    get_allowlist: frozenset[GetRoute]
    specialist: Callable[[SpecialistInput], Proposal[FactsT, DraftT]]
    write_kinds: frozenset[WriteKind]
    action_rows: tuple[ActionRow, ...]
    decline_map: Mapping[str, Callable[[str], Declined]]  # a fixed comment: the sealed ID to its reading
    brief_builder: Callable[[RouteDecision, Proposal[FactsT, DraftT], str], MessageBrief]
    message_templates: Mapping[tuple[Action, str], str]
    required_evidence: tuple[frozenset[NodeType], ...]  # one cited source from each group


def _reasons(spec: WorkflowSpec[Any, Any]) -> list[str]:
    reasons = [f"{route} is not a GET route" for route in sorted(spec.get_allowlist - GET_ROUTES)]
    outside = spec.material_fields - set(spec.draft_schema.model_fields)
    reasons += [f"material field {field} is not in the draft" for field in sorted(outside)]
    for row in spec.action_rows:
        if row.action not in get_args(Action):
            reasons.append(f"{row.action} is not an action")
        untold = [state for state in row.states if (row.action, state) not in spec.message_templates]
        reasons += [f"no template for {row.action} and {state}" for state in untold]
    return reasons


def load_specs(specs: Iterable[WorkflowSpec[Any, Any]]) -> dict[Workflow, WorkflowSpec[Any, Any]]:
    loaded: dict[Workflow, WorkflowSpec[Any, Any]] = {}
    refused: list[str] = []
    for spec in specs:
        reasons = _reasons(spec)
        if spec.name in loaded:
            reasons.append("registered twice")
        refused += [f"{spec.name}: {reason}" for reason in reasons]
        loaded[spec.name] = spec
    if refused:
        raise SpecRefused("; ".join(refused))
    return loaded
