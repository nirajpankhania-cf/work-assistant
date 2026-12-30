"""Every combination of event, proposal, rows and first reading gives one valid decision."""

import ast
from collections.abc import Iterator
from itertools import product
from pathlib import Path
from typing import Any, get_args

import pytest

from core.contracts import Finding, Proposal, RouteDecision, RouteReason
from core.orchestration.registry import ActionRow
from core.router import decide as module
from core.router.decide import WRITES, NotCovered, WriteEnded, decide
from tests.router.events import EVENTS, LANDED, MISMATCH, NOT_LANDED, WITHHOLDS
from tests.router.rows import (
    IT_ROWS,
    TIMESHEET_ROWS,
    TRAVEL_ROWS,
    AnyProposal,
    finding,
    need,
    nothing_drafted,
    ticket,
    trip,
)

WRITING = ("submit", "amend", "update_existing")


def _raises(_: AnyProposal) -> bool:
    raise ValueError("a plug-in's bug")


ROWS: dict[str, tuple[ActionRow, ...]] = {
    "it": IT_ROWS,
    "travel": TRAVEL_ROWS,
    "timesheet": TIMESHEET_ROWS,
    "no_rows": (),
    "broken": (ActionRow(_raises, "submit", "confirmed", ()),),
}
ALL_EVENTS: list[Any] = [
    None,
    NotCovered(),
    NotCovered(unclear=True),
    MISMATCH,
    WITHHOLDS,
    *(event for event, _ in EVENTS.values()),
    *(WriteEnded(kind, result) for kind, result in product(WRITES, LANDED)),
    *(WriteEnded("travel_amend", result) for result, _ in NOT_LANDED.values()),
]
FINDINGS = [
    (),
    *((finding(kind),) for kind in get_args(Finding.model_fields["kind"].annotation)),
    (finding("holds_access"), finding("open_ticket", "F-2")),
]
BLOCKERS: list[Any] = [(), ("charge_code",), ("unallocated_time",), ("charge_code", "unallocated_time")]
NEEDS = [
    (),
    (need("hold", "unallocated_time"),),
    (need("charge_code", "charge_code"),),
    (need("history_unknown"),),
    (need("which_record"),),
]


def _proposals() -> list[AnyProposal | None]:
    drafted = [
        make(record, findings=found) for make, record, found in product((ticket, trip), ("", "X-1"), FINDINGS)
    ]
    open_ = [
        nothing_drafted(findings=found, blockers=blockers, needs=needs)
        for found, blockers, needs in product(FINDINGS, BLOCKERS, NEEDS)
    ]
    return [None, *drafted, *open_]


PROPOSALS = _proposals()


def _broken(event: Any, proposal: Proposal[Any, Any] | None, decided: RouteDecision) -> Iterator[str]:
    """The rules that hold whatever else is true. Written from the event, not from the table's code."""
    landed = isinstance(event, WriteEnded) and event.result.status in ("written", "recovered")
    journaled = event == MISMATCH or (
        isinstance(event, WriteEnded)
        and (event.result.status == "uncertain" or getattr(event.result, "reason", "") == "hash_mismatch")
    )
    if event is not None and not landed and decided.action in WRITING:
        yield "a write is reported that did not happen"
    if landed and (decided.action, decided.reason) != (WRITES[event.kind], "confirmed"):
        yield "a write that landed is not reported as it was written"
    if decided.action == "no_action" and event not in (None, NotCovered(), WITHHOLDS):
        yield "a failure is reported as nothing to do"
    if isinstance(event, NotCovered) and decided.action != ("clarify" if event.unclear else "no_action"):
        yield "an unsupported request is acted on, or an unclear one is not asked about"
    blockers = proposal.blockers if proposal is not None else ()
    if not (landed or journaled or isinstance(event, NotCovered)) and not set(blockers) <= set(
        decided.missing
    ):
        yield "a blocker is not reported"
    if decided.action in WRITING and not landed and (proposal is None or proposal.draft is None):
        yield "a write is planned with no draft"


@pytest.mark.parametrize("rows", ROWS.values(), ids=ROWS.keys())
def test_decide_on_every_combination_gives_one_valid_decision_that_breaks_no_rule(rows: Any) -> None:
    broken = [
        (why, event, proposal)
        for event, proposal, first in product(ALL_EVENTS, PROPOSALS, (None, "submit"))
        for decided in [decide(rows, proposal, event, first)]
        for why in _broken(event, proposal, RouteDecision.model_validate(decided.model_dump()))
    ]

    assert broken[:3] == []


def test_every_route_reason_can_be_produced() -> None:
    produced = {
        decide(rows, proposal, event).reason
        for rows, event, proposal in product(ROWS.values(), ALL_EVENTS, PROPOSALS)
    }

    assert produced == set(get_args(RouteReason))


def test_decide_imports_only_shapes_and_the_types_of_its_events() -> None:
    # Pure by its imports: no HTTP, model port, clock, file, journal or plug-in.
    tree = ast.parse(Path(str(module.__file__)).read_text(encoding="utf-8"))
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    imported |= {alias.name for n in ast.walk(tree) if isinstance(n, ast.Import) for alias in n.names}

    assert imported == {
        "collections.abc",
        "dataclasses",
        "typing",
        "core.agents.liaison",
        "core.contracts",
        "core.guards.preflight",
        "core.orchestration.registry",
        "core.write_boundary",
    }
