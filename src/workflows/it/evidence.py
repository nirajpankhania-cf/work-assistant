"""What gather reads for an IT request, and where the specialist finds it (ARCHITECTURE.md §4.4 step 2).

No model is called here. Who reads the history of the access (M14) is an argument.
"""

import json
from collections.abc import Callable

from core.contracts import HistoryClaim, Id, RequestFrame, Shape
from core.graph.build import GraphBuilder
from core.orchestration.handover import Evidence
from core.ports.graph_store import TaskGraph
from core.ports.service import ServiceReader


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
        raise NotImplementedError

    return gather


def found_for(graph: TaskGraph, task_id: Id) -> Found:
    return Found.model_validate_json(json.dumps(graph.node(_found_id(task_id)).props))


def _found_id(task_id: Id) -> Id:
    return f"{task_id}:access:found"
