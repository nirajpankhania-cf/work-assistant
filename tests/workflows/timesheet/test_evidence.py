"""What gather leaves for the Timesheet specialist, on an invented week."""

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import JsonValue

from core import contracts as c
from core.graph.build import GraphBuilder
from core.graph.sqlite_store import SqliteGraphStore
from core.llm.readings import WorkReading, WorkReadings
from core.ports.graph_store import TaskGraph
from core.ports.model import ModelFailure
from core.ports.service import ServiceFailure, ServiceRead
from tests.evidence.world import (
    EMPLOYEE,
    MONDAY,
    TASK,
    ScriptedModel,
    Week,
    event,
    note,
    their_message,
)
from workflows.timesheet.evidence import Found, evidence, found_for

PROJECTS = [{"project_id": "P-1", "name": "Harbour Survey", "aliases": [], "client_id": "C-1"}]
NOTE = note("N-1", "2031-03-03", "3h Harbour Survey")
WORK = WorkReadings(
    claims=(
        WorkReading(
            quote="3h Harbour Survey",
            minutes=180,
            category="project",
            project_mention="Harbour Survey",
            destination_mention=None,
            another_day=False,
        ),
    )
)
VISITOR = "lee@visitor.example"


class Company(Week):
    """The week, and the list of projects."""

    def read(self, call: ServiceRead) -> dict[str, JsonValue]:
        if call.route != "/v1/projects":
            return super().read(call)
        self.calls.append(call)
        return {"projects": json.loads(json.dumps(PROJECTS))}


class NoCalendar(Company):
    """Answers for the company and not for the employee."""

    def read(self, call: ServiceRead) -> dict[str, JsonValue]:
        if call.route.startswith("/v1/employees/"):
            raise ServiceFailure("unavailable")
        return super().read(call)


class WithText(Company):
    """Offers an organizer's text, as the Evidence agent's own client does."""

    def __init__(self, **week: Any) -> None:
        super().__init__(**week)
        self.asked: list[str] = []

    def organizer_text(self, msg_id: str) -> str | None:
        self.asked.append(msg_id)
        return "The visit is off."


def _frame(week_start: Any = MONDAY) -> c.RequestFrame:
    return c.RequestFrame.model_validate(
        {
            "task_id": TASK,
            "employee_id": EMPLOYEE,
            "received_at": "2031-03-07T09:00",
            "as_of": "2031-03-07",
            "intent": c.TimesheetIntent(week_start=week_start),
        },
        strict=False,
    )


def _gather(
    folder: Path, reader: Any, *replies: Any, frame: c.RequestFrame | None = None
) -> tuple[TaskGraph, Found]:
    store = SqliteGraphStore(folder / "graph.sqlite")
    graph = store.task(TASK, EMPLOYEE)
    builder = GraphBuilder(reader, store, TASK, EMPLOYEE)
    evidence(ScriptedModel(*replies))(reader, builder, graph, frame or _frame())
    return graph, found_for(graph, TASK)


def test_evidence_of_a_week_leaves_its_claims_entries_projects_for_the_specialist(tmp_path: Path) -> None:
    week = Company(notes=[NOTE], events=[event("E-1", "2031-03-04", VISITOR)])

    _, found = _gather(tmp_path, week, WORK)

    assert found == Found(claim_ids=("claim:N-1:0",), event_ids=("E-1",), project_ids=("P-1",))


def test_evidence_reads_each_source_once(tmp_path: Path) -> None:
    week = Company(notes=[NOTE])

    _gather(tmp_path, week, WORK)

    routes = [call.route for call in week.calls]
    assert sorted(routes) == sorted(set(routes))


def test_evidence_marks_an_entry_whose_title_is_a_hold(tmp_path: Path) -> None:
    held = event("E-1", "2031-03-04", VISITOR, title="Hold")
    week = Company(events=[held, event("E-2", "2031-03-04", VISITOR, title="Pier visit")])

    graph, _ = _gather(tmp_path, week)

    assert [bool(graph.node(each).props.get("is_hold")) for each in ("E-1", "E-2")] == [True, False]


def test_evidence_of_a_note_no_reader_could_read_names_the_note(tmp_path: Path) -> None:
    _, found = _gather(tmp_path, Company(notes=[NOTE]), ModelFailure("M2", "timeout"))

    assert found.unread == ("N-1",)


def test_evidence_with_no_way_to_an_organizers_text_asks_no_model_about_it(tmp_path: Path) -> None:
    week = Company(
        messages=[their_message("M-1", "2031-03-04T09:00", VISITOR)],
        events=[event("E-1", "2031-03-04", VISITOR)],
    )

    _, found = _gather(tmp_path, week)

    # The entry stays open and is asked about, so the message alone does not end the week.
    assert found.unread == ()


def test_evidence_passes_an_organizers_message_to_the_reader_of_cancellations(tmp_path: Path) -> None:
    week = WithText(
        messages=[their_message("M-1", "2031-03-04T09:00", VISITOR)],
        events=[event("E-1", "2031-03-04", VISITOR)],
    )

    _gather(tmp_path, week, ModelFailure("M3", "timeout"))

    assert week.asked == ["M-1"]


def test_evidence_of_a_request_with_no_week_reads_nothing(tmp_path: Path) -> None:
    week = Company()

    _, found = _gather(tmp_path, week, frame=_frame(None))

    assert (found, week.calls) == (Found(), [])


def test_evidence_of_a_week_the_service_does_not_answer_for_raises_the_failure(tmp_path: Path) -> None:
    with pytest.raises(ServiceFailure, match="unavailable"):
        _gather(tmp_path, NoCalendar())


def test_evidence_run_again_leaves_the_same(tmp_path: Path) -> None:
    _, first = _gather(tmp_path, Company(notes=[NOTE]), WORK)

    _, second = _gather(tmp_path, Company(notes=[NOTE]))

    assert second == first
