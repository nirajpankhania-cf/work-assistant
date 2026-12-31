"""The trace of a request whose route the evidence changed (§7.2, D-89).

Fast: the graph and the `frame`, `specialist`, `route` and `confirm` bodies are the real ones, and the service
is a function in this process. `gather`, `preflight` and `submit` only leave what `route` reads after them.
"""

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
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
from core.orchestration.handover import answer_pointer
from core.orchestration.registry import SpecialistInput, WorkflowSpec
from core.orchestration.state import TaskState
from core.ports.graph_store import TaskGraph, UnknownNode
from core.ports.telemetry import Span
from core.report.outcome import Report
from core.run.task import Agents, Settings, in_state, task_run
from core.telemetry.spans import SpanKind
from core.telemetry.tracing import Tracing
from tests.router.rows import (
    IT_ROWS,
    TIMESHEET_ROWS,
    TRAVEL_ROWS,
    AnyProposal,
    finding,
    framed,
    nothing_drafted,
    ticket,
    trip,
)
from tests.run.conftest import NOW, Killed, recorded_changes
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
# The name, the shape of the draft and the rows of the plug-in whose facts these are.
PLUG_INS: dict[type, tuple[Any, Any, Any]] = {
    c.ITFacts: ("it", c.ITDraft, IT_ROWS),
    c.TravelFacts: ("travel", c.TravelDraft, TRAVEL_ROWS),
    c.TimesheetFacts: ("timesheet", c.TimesheetDraft, TIMESHEET_ROWS),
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


def _spec(proposal: AnyProposal, unanswered: AnyProposal | None) -> WorkflowSpec[Any, Any]:
    """`unanswered`: what is proposed until the employee has answered. None: nothing is asked."""
    name, draft_schema, rows = PLUG_INS[type(proposal.facts)]

    def specialist(given: SpecialistInput) -> AnyProposal:
        return unanswered if unanswered is not None and not _is_answered(given.graph) else proposal

    given: Any = spec()
    made: WorkflowSpec[Any, Any] = replace(
        given,
        name=name,
        facts_schema=type(proposal.facts),
        draft_schema=draft_schema,
        specialist=specialist,
        action_rows=rows,
        decline_map={NO: lambda sealed_id: c.Declined(sealed_id=sealed_id, reading="withholds")},
        required_evidence=(),
    )
    return made


def _is_answered(graph: TaskGraph) -> bool:
    try:
        graph.node(answer_pointer(c.About(type="task", id=TASK)))
    except UnknownNode:
        return False
    return True


def _work(
    folder: Path,
    intent: Any,
    proposal: AnyProposal,
    *,
    task_id: str = TASK,
    unanswered: AnyProposal | None = None,
    says_yes: bool = True,
    tracing: Tracing | None = None,
    **bodies: Callable[[TaskState], Update],
) -> Report:
    """One process works on one request. `bodies` replaces what a node does."""
    given = _spec(proposal, unanswered)
    agents = Agents(
        frame=lambda _: framed(intent, task_id), specs={given.name: given}, policy=POLICY, models=NoModel()
    )
    connect = partial(TaskGateway, transport=httpx.MockTransport(partial(_service, says_yes=says_yes)))
    settings = Settings(
        *("http://service.test", folder, ON, True, lambda: NOW, lambda _: None),
        connect=connect,
        tracing=tracing or Tracing(),
    )
    with (
        task_run({**QUEUED, "task_id": task_id}, agents, settings) as running,
        settings.tracing.task(folder, task_id, 1, running.register),
    ):
        around: dict[str, Callable[[TaskState], Update]] = {
            "gather": lambda _: {},
            "preflight": lambda _: _sealed(folder, task_id, proposal),
            "submit": lambda _: _landed(folder, task_id),
        }
        return running.run(running.graph(replace(running.bodies(), **{**around, **bodies})))


def _run(folder: Path, intent: Any, proposal: AnyProposal, **how: Any) -> list[Line]:
    """Runs one request to its end, and returns the lines that say its route was changed."""
    _work(folder, intent, proposal, **how)
    lines = _lines(folder)
    assert [line["name"] for line in lines if "assistant.error_kind" in line["attributes"]] == []
    replies = [line["attributes"]["assistant.passed"] for line in lines if line["name"] == "confirmation"]
    # The employee was really asked.
    assert replies == ([how.get("says_yes", True)] if proposal.draft else [])
    assert [line["name"] for line in lines].count("route") == len(replies) + 1
    return recorded_changes(folder, TASK)


def _lines(folder: Path) -> list[Line]:
    text = (folder / "traces" / f"{TASK}.jsonl").read_text("utf-8")
    return [json.loads(line) for line in text.splitlines()]


def _sealed(folder: Path, task_id: str, proposal: AnyProposal) -> Update:
    assert proposal.draft is not None and proposal.write_extras is not None
    journal = open_journal(folder)
    try:
        sealed = seal(journal.for_drafts(), task_id, proposal.draft, proposal.write_extras)
    finally:
        journal.close()
    return {"sealed_id": in_state(sealed.sealed_id)}


def _landed(folder: Path, task_id: str) -> Update:
    journal = open_journal(folder)
    try:
        submitter = journal.for_submitter()
        intent = WriteIntent(task_id=task_id, sealed_id=f"{task_id}/draft-1", started=NOW, before=())
        submitter.record_write_intent(intent)
        receipt = c.WriteResult(status="written", record_id="K-1", state="pending_manager")
        submitter.record_receipt(task_id, receipt)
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
WORKED_BEFORE = c.QuestionNeed(
    about=c.About(type="task", id=TASK),
    reason="history_unknown",
    field=None,
    template_vars=(("resource_id", "R-1"),),
)
UNSETTLED = nothing_drafted(findings=BROKEN_ACCESS.findings, needs=(WORKED_BEFORE,))


@pytest.mark.parametrize(
    ("intent", "proposal"),
    [(REPORTS_A_FAULT, BROKEN_ACCESS), (NEEDS_ACCESS, ticket()), (NEEDS_ACCESS, UNSETTLED)],
    ids=["the request reports the fault", "an ordinary access request", "a question that settled nothing"],
)
def test_it_request_that_no_evidence_changed_leaves_no_recorded_change(
    tmp_path: Path, intent: c.ITIntent, proposal: AnyProposal
) -> None:
    assert _run(tmp_path, intent, proposal) == []


# ---------- what the employee's own answer changed ----------
def test_incident_that_the_employees_answer_caused_leaves_no_recorded_change(tmp_path: Path) -> None:
    assert _run(tmp_path, NEEDS_ACCESS, BROKEN_ACCESS, unanswered=UNSETTLED) == []


def test_incident_that_an_answer_to_an_earlier_process_caused_leaves_no_recorded_change(
    tmp_path: Path,
) -> None:
    def killed(_state: TaskState) -> Update:
        raise Killed

    with pytest.raises(Killed):
        _work(tmp_path, NEEDS_ACCESS, BROKEN_ACCESS, unanswered=UNSETTLED, route=killed)

    ended = _work(tmp_path, NEEDS_ACCESS, BROKEN_ACCESS, unanswered=UNSETTLED)

    assert ended.outcome.receipt_ref == "K-1"  # it went on to the ticket
    assert recorded_changes(tmp_path, TASK) == []


HELD_AND_UNUSED = nothing_drafted(findings=BROKEN_ACCESS.findings)


def test_request_for_access_that_is_held_is_recorded_as_changed_also_after_an_answer(tmp_path: Path) -> None:
    [line] = _run(tmp_path, NEEDS_ACCESS, HELD_AND_UNUSED, unanswered=UNSETTLED)

    assert line["attributes"] == {
        "assistant.node": "route",
        "assistant.route_before": "submit",
        "assistant.route_after": "no_action",
        "assistant.finding_id": "F-2",
    }


# ---------- a record for the trace never costs the request ----------
LONG_TASK = "T" * 60  # with it, the state still holds every ID but the finding's
NO_ENTRIES = c.TimesheetFacts(week_start=None, entries=(), confirmed_minutes=0, open_items=())


def _changed_by(finding_id: str, kind: str) -> AnyProposal:
    """A proposal that this finding turned from the first action."""
    found = (finding(kind, finding_id),)
    if kind == "existing_timesheet":
        return c.Proposal[Any, Any](facts=NO_ENTRIES, findings=found)
    return trip("P-1", findings=found) if kind == "pending_trip_request" else nothing_drafted(findings=found)


@pytest.mark.parametrize(
    ("task_id", "intent", "kind", "unfit", "ends"),
    [
        (LONG_TASK, NEW_TRIP, "pending_trip_request", f"{LONG_TASK}:trip:pending_trip_request", "amend"),
        (
            TASK,
            c.TimesheetIntent(week_start=None),
            "existing_timesheet",
            "existing_timesheet:X/1",
            "no_action",
        ),
        (TASK, NEEDS_ACCESS, "holds_access", "F 2", "no_action"),
    ],
    ids=["long task ID", "record ID with a slash", "ID with a space"],
)
def test_request_whose_finding_id_does_not_fit_the_state_ends_as_with_one_that_fits(
    tmp_path: Path, task_id: str, intent: Any, kind: str, unfit: str, ends: str
) -> None:
    fits = _work(tmp_path / "fits", intent, _changed_by("F-2", kind), task_id=task_id)

    ended = _work(tmp_path / "unfit", intent, _changed_by(unfit, kind), task_id=task_id)

    assert (ended.outcome, ended.outcome.action) == (fits.outcome, ends)
    assert recorded_changes(tmp_path / "unfit", task_id) == []


class _FailsOnADecision(Tracing):
    @contextmanager
    def span(self, kind: SpanKind, name: str) -> Iterator[Span]:
        if kind == "decision":
            raise OSError
        with super().span(kind, name) as span:
            yield span


def test_incident_whose_line_cannot_be_written_is_sent_all_the_same(tmp_path: Path) -> None:
    ended = _work(tmp_path, NEEDS_ACCESS, BROKEN_ACCESS, tracing=_FailsOnADecision())

    assert (ended.outcome.action, ended.outcome.receipt_ref) == ("submit", "K-1")
