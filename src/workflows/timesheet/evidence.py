"""What gather reads for a timesheet, and where the specialist finds it (ARCHITECTURE.md §4.2)."""

import json
from collections.abc import Callable
from datetime import timedelta
from typing import Protocol, cast, runtime_checkable

from pydantic import JsonValue

from core.agents.evidence import read_week
from core.contracts import Id, RequestFrame, Shape, TimesheetIntent
from core.graph.build import GraphBuilder
from core.orchestration.handover import Evidence
from core.ports.graph_store import Node, TaskGraph
from core.ports.model import ModelPort
from core.ports.service import ServiceFailure, ServiceRead, ServiceReader
from workflows.timesheet.link import is_hold


class Found(Shape):
    """No named query lists these, so the specialist finds them here."""

    claim_ids: tuple[Id, ...] = ()
    event_ids: tuple[Id, ...] = ()  # every calendar entry of the week, by day and start
    project_ids: tuple[Id, ...] = ()
    unread: tuple[Id, ...] = ()  # sources that state work which is in no claim


@runtime_checkable
class _TellsOrganizerText(Protocol):
    """The Evidence agent's client offers this. The ServiceReader port does not (§5.3)."""

    def organizer_text(self, msg_id: str) -> str | None: ...


def evidence(models: ModelPort) -> Evidence:
    def gather(reader: ServiceReader, _builder: GraphBuilder, graph: TaskGraph, frame: RequestFrame) -> None:
        assert isinstance(frame.intent, TimesheetIntent)
        monday = frame.intent.week_start
        if monday is None:
            return _leave(graph, frame.task_id, Found())
        week = read_week(
            reader=reader,
            graph=graph,
            models=models,
            task_id=frame.task_id,
            employee_id=frame.employee_id,
            first=monday,
            last=monday + timedelta(days=4),  # C1: Monday to Friday
            organizer_text=_organizer_text(reader),
        )
        if week.failed is not None:
            raise ServiceFailure(week.failed.kind, week.failed.retry_after)
        for event_id in week.event_ids:
            _mark_hold(graph, event_id)
        body = reader.read(ServiceRead(route="/v1/projects"))
        projects = cast(list[dict[str, JsonValue]], body["projects"])
        found = Found(
            claim_ids=week.claim_ids,
            event_ids=week.event_ids,
            project_ids=tuple(str(row["project_id"]) for row in projects),
            # An unread message of an organizer leaves its entry open, so the employee is asked about it.
            unread=tuple(dict.fromkeys(each.source_id for each in week.unread if each.call_id == "M2")),
        )
        return _leave(graph, frame.task_id, found)

    return gather


def _organizer_text(reader: ServiceReader) -> Callable[[str], str | None]:
    if isinstance(reader, _TellsOrganizerText):
        return reader.organizer_text
    return lambda _msg_id: None  # withheld


def _mark_hold(graph: TaskGraph, event_id: Id) -> None:
    """M7, by code. Q2a reads the mark: no note closes a hold (C4)."""
    node = graph.node(event_id)
    if not node.props.get("private") and is_hold(str(node.props.get("title") or "")):
        graph.put_node(Node(id=node.id, type=node.type, props={**node.props, "is_hold": True}, raw=node.raw))


def _leave(graph: TaskGraph, task_id: Id, found: Found) -> None:
    graph.put_node(Node(id=_found_id(task_id), type="Finding", props=found.model_dump(mode="json")))


def found_for(graph: TaskGraph, task_id: Id) -> Found:
    return Found.model_validate_json(json.dumps(graph.node(_found_id(task_id)).props))


def _found_id(task_id: Id) -> Id:
    return f"{task_id}:week:found"
