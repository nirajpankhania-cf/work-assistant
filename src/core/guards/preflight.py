"""The checks before the first confirmation and the seal (ARCHITECTURE.md §5.1, §5.6, D-40)."""

import json
from collections.abc import Callable
from typing import Literal

from pydantic import TypeAdapter
from pydantic_core import PydanticSerializationError

from core.contracts import (
    DRAFT,
    ContractError,
    Draft,
    DraftField,
    SealedDraft,
    Shape,
    TimesheetDraft,
    TravelDraft,
    WriteExtras,
    load,
)
from core.gateway.airlock import Register
from core.gateway.egress import scan
from core.guards.material import material, material_hash
from core.journal import DraftJournal
from core.ports.graph_store import NodeType, TaskGraph, UnknownNode
from core.records import TravelOption

Check = Literal["schema", "code_exists", "option_quoted", "estimate", "scan"]

Estimate = Callable[[TravelOption], int]
_EXTRAS: TypeAdapter[WriteExtras] = TypeAdapter(WriteExtras)


class Refused(Shape):
    """Which check refused the draft, and the field it read. Never a value from the draft."""

    check: Check
    field: DraftField | None  # None: the draft as a whole


class Checked(Shape):
    sealed: SealedDraft
    not_run: tuple[Check, ...] = ()  # a check that could not run. The caller must not read this as a pass.


def check_and_seal(
    journal: DraftJournal,
    graph: TaskGraph,
    task_id: str,
    draft: Draft,
    write_extras: WriteExtras,
    estimate: Estimate | None,
    register: Register | None = None,
) -> Checked | Refused:
    """The only way a draft should reach the journal: nothing is sealed that a check refuses.

    With no register the egress scan (§5.4) knows the secret patterns only. src/ always gives it one.
    """
    try:
        # Read again through the contract: a draft or extras built around the validators stop here.
        draft = load(DRAFT, draft.model_dump_json())
        write_extras = load(_EXTRAS, write_extras.model_dump_json())
    except (ContractError, PydanticSerializationError):
        return Refused(check="schema", field=None)
    found = _refusal_or_checks_not_run(graph, draft, estimate)
    if isinstance(found, Refused):
        return found
    leaving = {**write_extras.model_dump(mode="json"), **draft.model_dump(mode="json")}
    if scan(leaving, register or Register()):
        return Refused(check="scan", field=None)
    try:
        return Checked(sealed=seal(journal, task_id, draft, write_extras), not_run=found)
    except ContractError:  # extras of another kind. SealedDraft refuses before a row is written.
        return Refused(check="schema", field=None)


def _refusal_or_checks_not_run(
    graph: TaskGraph, draft: Draft, estimate: Estimate | None
) -> Refused | tuple[Check, ...]:
    match draft:
        case TimesheetDraft():
            if not all(_holds(graph, entry.code, "Code") for entry in draft.entries):
                return Refused(check="code_exists", field="entries")
        case TravelDraft():
            option = _quoted_option(graph, draft.option_id)
            if option is None:
                return Refused(check="option_quoted", field="option_id")
            if not _holds(graph, draft.charge_code, "Code"):
                return Refused(check="code_exists", field="charge_code")
            if estimate is None:
                return ("estimate",)
            if estimate(option) != draft.estimate_usd:
                return Refused(check="estimate", field="estimate_usd")
    return ()


def _holds(graph: TaskGraph, node_id: str, node_type: NodeType) -> bool:
    try:
        return graph.node(node_id).type == node_type
    except UnknownNode:
        return False


def _quoted_option(graph: TaskGraph, option_id: str) -> TravelOption | None:
    """The Travel agent stores each quote it read as an Option node of its task, the record in the props."""
    if not _holds(graph, option_id, "Option"):
        return None
    try:
        option = TravelOption.model_validate_json(json.dumps(graph.node(option_id).props))
    except ContractError:
        return None
    return option if option.option_id == option_id else None


def seal(journal: DraftJournal, task_id: str, draft: Draft, write_extras: WriteExtras) -> SealedDraft:
    """Writes the draft as a new row. A later draft for the task is the next attempt, never an update.

    The ID is built from the task and the attempt only, with no clock and no randomness. SealedDraft refuses
    extras of another kind before anything is written.
    """
    attempt = len(journal.sealed_drafts(task_id)) + 1
    sealed = SealedDraft(
        sealed_id=f"{task_id}/draft-{attempt}",
        task_id=task_id,
        draft_attempt=attempt,
        material=draft,
        write_extras=write_extras,
        material_hash=material_hash(material(draft.model_dump(mode="json"))),
    )
    journal.record_sealed_draft(sealed)
    return sealed
