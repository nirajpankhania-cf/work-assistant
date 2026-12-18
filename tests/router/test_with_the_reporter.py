"""The table's decisions through the real Reporter, and scored by the assessors' mock and checker.

tests/report/proof.py runs the 44 development requests. Here its stand-in route and proposal are replaced: the
proposal carries the findings and the draft, and the table decides from them and from what happened.
"""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from core import contracts as c
from core.journal import open_journal
from core.ports.graph_store import TaskCitations
from core.report.outcome import Ended, Reporter
from core.router.decide import Event, WriteEnded, decide
from tests.contracts.support import LABELS, Json
from tests.fakes import InMemoryTaskGraph
from tests.report import proof
from tests.router.events import WITHHOLDS
from tests.router.rows import (
    IT_ROWS,
    TIMESHEET_ROWS,
    TRAVEL_ROWS,
    AnyProposal,
    finding,
    ticket,
    trip,
)

ROWS = {"it": IT_ROWS, "travel": TRAVEL_ROWS, "timesheet": TIMESHEET_ROWS}


class _NoService:
    def read(self, call: Any) -> Any:
        raise AssertionError("nothing was written, so there is no record to read")


# ---------- before the employee has confirmed ----------
@pytest.mark.parametrize(
    ("workflow", "proposal", "planned"),
    [
        ("it", ticket(), "submit"),
        ("it", ticket("K-1", findings=(finding("open_ticket"),)), "update_existing"),
        ("travel", trip("P-1", findings=(finding("pending_trip_request"),)), "amend"),
    ],
    ids=["submit", "update_existing", "amend"],
)
def test_a_planned_write_nobody_confirmed_is_reported_as_clarify_by_default(
    tmp_path: Path, workflow: Any, proposal: AnyProposal, planned: str
) -> None:
    # A default for Julian and Niraj to confirm: before the confirmation the table gives the planned action
    # with the reason "confirmed", because the contract has no other. The Reporter holds it back.
    journal = open_journal(tmp_path / "state")
    reporter = Reporter(InMemoryTaskGraph({}, {TaskCitations(): ()}), journal.for_drafts(), _NoService())
    route = decide(ROWS[workflow], proposal)

    report = reporter.report(
        Ended("T-1", "E-1", workflow, required_evidence=(), route=route, proposal=proposal)
    )
    journal.close()

    assert (route.action, report.outcome.action) == (planned, "clarify")


# ---------- the assessors' checker ----------
def _proposal(label: Json) -> AnyProposal:
    """What the specialist would propose: the label's facts, with the findings and the draft they imply."""
    fact, write = label["facts"], label["expected_write"]
    records = {
        "open_ticket": fact.get("existing_ticket"),
        "pending_trip_request": fact.get("request_ref"),
        "holds_access": fact.get("ticket_type") in ("none", "incident") and fact["resource_id"],
    }
    extras: Any = proof._extras(label) if write else None
    draft = c.load(c.DRAFT, json.dumps(write["material"])) if write else None
    if label["workflow"] == "travel" and not write and not label["missing_information"]:
        # The declined change was drafted first. No label holds it, so it is built from the facts.
        draft = c.TravelDraft(
            employee_id="E-1",
            request_id=fact["request_ref"],
            option_id=fact["option_id"],
            estimate_usd=fact["estimate_usd"],
            charge_code=fact["charge_code"],
            exception=fact["exception_required"],
        )
        extras = c.AmendmentExtras(justification="New price")
    return c.Proposal[Any, Any](
        facts=proof.facts(label),
        draft=draft,
        write_extras=extras,
        blockers=tuple(label["missing_information"]),
        findings=tuple(finding(kind, f"F-{kind}", subject) for kind, subject in records.items() if subject),
    )


def _run(folder: Path) -> tuple[Json, dict[str, c.RouteDecision]]:
    writes: dict[str, c.WriteResult] = {}
    routes: dict[str, c.RouteDecision] = {}
    task_of = {id(label): task_id for task_id, label in LABELS.items()}

    def route(label: Json) -> c.RouteDecision:
        task_id, proposal = task_of[id(label)], _proposal(label)
        event: Event = None
        if task_id in writes and proposal.write_extras is not None:
            event = WriteEnded(proposal.write_extras.kind, writes[task_id])
        elif proposal.draft is not None:  # drafted and not written: the employee declined the new terms
            event = WITHHOLDS
        routes[task_id] = decide(ROWS[label["workflow"]], proposal, event, first="submit")
        return routes[task_id]

    with pytest.MonkeyPatch.context() as stand_ins, proof.in_process(folder) as (url, state):
        stand_ins.setattr(proof, "route", route)
        stand_ins.setattr(proof, "proposal", _proposal)
        result = proof.run(url, state, folder, after_write=writes.__setitem__)
        return proof.score(result), routes


@pytest.fixture(scope="module")
def scored(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Json, dict[str, c.RouteDecision]]]:
    yield _run(tmp_path_factory.mktemp("router"))


@pytest.mark.slow
@pytest.mark.parametrize("workflow", ROWS)
def test_decided_routes_pass_the_checkers_route_check(scored: Any, workflow: str) -> None:
    report, _ = scored
    tasks = {t for t, label in LABELS.items() if label["workflow"] == workflow}
    assert tasks

    passed = {p["task_id"] for p in report["per_task"] if p["checks"]["route"] and p["checks"]["status"]}

    assert tasks - passed == set()


@pytest.mark.slow
def test_decided_routes_name_a_finding_wherever_the_action_is_not_a_submit(scored: Any) -> None:
    _, routes = scored

    changed = {t for t, route in routes.items() if route.changed_by_finding}

    assert changed == {t for t in routes if LABELS[t]["action"] not in ("submit", "clarify")}
