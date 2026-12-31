"""The trace of a request whose route the evidence changed (§7.2, D-89).

Fast: the graph and the `frame`, `specialist`, `route` and `confirm` bodies are the real ones, and the service
is a function in this process. `gather`, `preflight` and `submit` only leave what `route` reads after them.
"""

import json
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import pytest

from core import contracts as c
from core.gateway.client import TaskGateway
from core.guards.material import material, material_hash
from core.guards.preflight import seal
from core.journal import WriteIntent, open_journal
from core.orchestration.graph import Update
from core.orchestration.registry import WorkflowSpec
from core.orchestration.state import TaskState
from core.run.task import Agents, Settings, in_state, task_run
from tests.router.rows import (
    IT_ROWS,
    TRAVEL_ROWS,
    AnyProposal,
    finding,
    framed,
    need,
    nothing_drafted,
    ticket,
    trip,
)
from tests.run.conftest import NOW, recorded_changes
from tests.run.standins import ON, POLICY, NoModel, spec

TASK, EMPLOYEE = "T-1", "E-1"
QUEUED = {"task_id": TASK, "employee_id": EMPLOYEE, "utterance": "Words of the employee."}
NO = "Words that say no."
PENDING_TRIP = trip("P-1", findings=(finding("pending_trip_request", "F-2"),))
BROKEN_ACCESS = ticket(ticket_type="incident", findings=(finding("holds_access", "F-2"),))
NEW_TRIP, CHANGED_TRIP = c.TravelIntent(kind="new"), c.TravelIntent(kind="change")
NEEDS_ACCESS = c.ITIntent(resource_mention=None, level="read", history="unknown")
LISTED: dict[str, Any] = {
    "/v1/travel/requests": {
        "requests": [{"request_id": "P-1", "employee_id": EMPLOYEE, "state": "pending_manager"}]
    },
    "/v1/travel/requests/P-1/requote": {"options": [{"option_id": "O-1", "employee_id": EMPLOYEE}]},
    "/v1/it/tickets": {"tickets": []},
}
Line = dict[str, Any]


def _service(request: httpx.Request, *, says_yes: bool) -> httpx.Response:
    if request.method == "GET":
        return httpx.Response(200, json=LISTED[request.url.path])
    if request.url.path.endswith("/questions"):
        return httpx.Response(200, json={"answer_id": "ANS-1", "text": "Words that settle nothing."})
    if not says_yes:
        return httpx.Response(409, json={"comment": NO})
    draft = json.loads(request.read())["draft"]
    given = {"confirmation_id": "CNF-1", "material_hash": material_hash(material(draft))}
    return httpx.Response(201, json=given)


def _spec(proposal: AnyProposal) -> WorkflowSpec[Any, Any]:
    trips = isinstance(proposal.facts, c.TravelFacts)
    given: Any = spec()
    made: WorkflowSpec[Any, Any] = replace(
        given,
        name="travel" if trips else "it",
        facts_schema=type(proposal.facts),
        draft_schema=c.TravelDraft if trips else c.ITDraft,
        specialist=lambda _: proposal,
        action_rows=TRAVEL_ROWS if trips else IT_ROWS,
        decline_map={NO: lambda sealed_id: c.Declined(sealed_id=sealed_id, reading="withholds")},
        required_evidence=(),
    )
    return made


def _run(folder: Path, intent: Any, proposal: AnyProposal, *, says_yes: bool = True) -> list[Line]:
    """Runs one request to its end, and returns the lines that say its route was changed."""
    given = _spec(proposal)
    agents = Agents(
        frame=lambda _: framed(intent), specs={given.name: given}, policy=POLICY, models=NoModel()
    )
    connect = partial(TaskGateway, transport=httpx.MockTransport(partial(_service, says_yes=says_yes)))
    settings = Settings("http://service.test", folder, ON, True, lambda: NOW, lambda _: None, connect=connect)
    with (
        task_run(QUEUED, agents, settings) as running,
        settings.tracing.task(folder, TASK, 1, running.register),
    ):
        around: dict[str, Callable[[TaskState], Update]] = {
            "gather": lambda _: {},
            "preflight": lambda _: _sealed(folder, proposal),
            "submit": lambda _: _landed(folder),
        }
        running.run(running.graph(replace(running.bodies(), **around)))
    text = (folder / "traces" / f"{TASK}.jsonl").read_text("utf-8")
    lines: list[Line] = [json.loads(line) for line in text.splitlines()]
    replies = [line["attributes"]["assistant.passed"] for line in lines if line["name"] == "confirmation"]
    assert replies == ([says_yes] if proposal.draft else [])  # the employee was really asked
    assert [line["name"] for line in lines].count("route") == len(replies) + 1
    return recorded_changes(folder, TASK)


def _sealed(folder: Path, proposal: AnyProposal) -> Update:
    assert proposal.draft is not None and proposal.write_extras is not None
    journal = open_journal(folder)
    try:
        sealed = seal(journal.for_drafts(), TASK, proposal.draft, proposal.write_extras)
    finally:
        journal.close()
    return {"sealed_id": in_state(sealed.sealed_id)}


def _landed(folder: Path) -> Update:
    journal = open_journal(folder)
    try:
        submitter = journal.for_submitter()
        intent = WriteIntent(task_id=TASK, sealed_id=f"{TASK}/draft-1", started=NOW, before=())
        submitter.record_write_intent(intent)
        receipt = c.WriteResult(status="written", record_id="K-1", state="pending_manager")
        submitter.record_receipt(TASK, receipt)
    finally:
        journal.close()
    return {}


# ---------- a finding that changed the action ----------
def test_confirmed_change_of_action_is_recorded_once_although_route_runs_twice(tmp_path: Path) -> None:
    [line] = _run(tmp_path, NEW_TRIP, PENDING_TRIP)

    assert line["attributes"] == {
        "assistant.node": "route",
        "assistant.route_before": "submit",
        "assistant.route_after": "amend",
        "assistant.finding_id": "F-2",
    }


def test_declined_change_that_the_employee_asked_for_leaves_no_recorded_change(tmp_path: Path) -> None:
    assert _run(tmp_path, CHANGED_TRIP, PENDING_TRIP, says_yes=False) == []


# ---------- a request for access that became the report of a fault ----------
@pytest.mark.parametrize("says_yes", [True, False], ids=["confirmed", "declined"])
def test_access_request_that_became_an_incident_is_recorded_once(tmp_path: Path, says_yes: bool) -> None:
    [line] = _run(tmp_path, NEEDS_ACCESS, BROKEN_ACCESS, says_yes=says_yes)

    assert (line["kind"], line["name"], line["attributes"], line["dropped"]) == (
        "decision",
        "ticket_type",
        {
            "assistant.route_before": "access_request",
            "assistant.route_after": "incident",
            "assistant.finding_id": "F-2",
        },
        0,
    )


REPORTS_A_FAULT = c.ITIntent(resource_mention=None, level="read", history="worked_before")
UNSETTLED = nothing_drafted(findings=BROKEN_ACCESS.findings, needs=(need("history_unknown"),))


@pytest.mark.parametrize(
    ("intent", "proposal"),
    [(REPORTS_A_FAULT, BROKEN_ACCESS), (NEEDS_ACCESS, ticket()), (NEEDS_ACCESS, UNSETTLED)],
    ids=["the request reports the fault", "an ordinary access request", "a question that settled nothing"],
)
def test_it_request_that_no_evidence_changed_leaves_no_recorded_change(
    tmp_path: Path, intent: c.ITIntent, proposal: AnyProposal
) -> None:
    assert _run(tmp_path, intent, proposal) == []
