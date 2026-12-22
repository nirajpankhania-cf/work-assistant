"""What gather reads for an IT request, and where the specialist finds it (ARCHITECTURE.md §4.4 step 2).

No model is called here. Who reads the history of the access (M14) is an argument.
"""

import json
from collections.abc import Callable
from typing import cast

from pydantic import JsonValue

from core.contracts import HistoryClaim, Id, ITIntent, RequestFrame, Shape
from core.graph.build import GraphBuilder
from core.orchestration.handover import Evidence
from core.ports.graph_store import Node, TaskGraph
from core.ports.service import ServiceRead, ServiceReader
from core.records import Resource
from workflows.it.resource import named, search_terms


class Said(Shape):
    """A text the employee wrote: a message, or an answer."""

    source_id: Id
    text: str


# M14. None when the texts say nothing about it, or no reading is valid. The history is then unknown.
HistoryReader = Callable[[tuple[Said, ...]], HistoryClaim | None]


class Found(Shape):
    resource_id: Id | None  # None: the words fit no resource, or more than one
    claim: HistoryClaim | None = None


def evidence(read_history: HistoryReader) -> Evidence:
    def gather(reader: ServiceReader, builder: GraphBuilder, graph: TaskGraph, frame: RequestFrame) -> None:
        assert isinstance(frame.intent, ITIntent)
        rows: dict[str, dict[str, JsonValue]] = {}
        for term in search_terms(frame.intent.resource_mention or ""):
            body = reader.read(ServiceRead(route="/v1/resources", query=(("q", term),)))
            for row in cast(list[dict[str, JsonValue]], body["resources"]):
                rows[str(row["resource_id"])] = row
        for row in rows.values():
            builder.store_resource(row)
        typed = [Resource.model_validate_json(json.dumps(row)) for row in rows.values()]
        found = Found(resource_id=named(frame.intent.resource_mention or "", typed))
        props = found.model_dump(mode="json")
        graph.put_node(Node(id=_found_id(frame.task_id), type="Finding", props=props))

    return gather


def found_for(graph: TaskGraph, task_id: Id) -> Found:
    return Found.model_validate_json(json.dumps(graph.node(_found_id(task_id)).props))


def _found_id(task_id: Id) -> Id:
    return f"{task_id}:access:found"
