"""What gather reads for an IT request, and where the specialist finds it (ARCHITECTURE.md §4.4 step 2).

Who reads the history of the access (M14) is an argument.
"""

import json
from collections.abc import Callable
from datetime import timedelta
from typing import cast

from pydantic import JsonValue

from core.agents.evidence import is_quoted_from, pick_resource
from core.contracts import HistoryClaim, Id, ITIntent, RequestFrame, Shape
from core.graph.build import GraphBuilder, ReadFailed
from core.names import Known, agreed
from core.orchestration.handover import Evidence
from core.ports.graph_store import Node, TaskGraph
from core.ports.model import ModelPort
from core.ports.service import GetRoute, ServiceFailure, ServiceRead, ServiceReader
from core.records import Message, Resource
from workflows.it.resource import named, search_terms, unseen

WINDOW_DAYS = 14  # the most the service gives in one read
_MESSAGES: GetRoute = "/v1/employees/{id}/messages"


class Said(Shape):
    """A text the employee wrote: a message, or an answer."""

    source_id: Id
    text: str


# M14. None when the texts say nothing about it, or no reading is valid. The history is then unknown.
# The first argument is what the request calls the resource: a text about another one says nothing.
HistoryReader = Callable[[str, tuple[Said, ...]], HistoryClaim | None]


class Found(Shape):
    resource_id: Id | None  # None: the words fit no resource, or more than one
    claim: HistoryClaim | None = None


def evidence(read_history: HistoryReader, models: ModelPort) -> Evidence:
    def gather(reader: ServiceReader, builder: GraphBuilder, graph: TaskGraph, frame: RequestFrame) -> None:
        assert isinstance(frame.intent, ITIntent)
        mention = frame.intent.resource_mention or ""
        rows: dict[str, dict[str, JsonValue]] = {}
        for term in search_terms(mention):
            body = reader.read(ServiceRead(route="/v1/resources", query=(("q", term),)))
            for row in cast(list[dict[str, JsonValue]], body["resources"]):
                rows[str(row["resource_id"])] = row
        for row in rows.values():
            builder.store_resource(row)
        typed = [Resource.model_validate_json(json.dumps(row)) for row in rows.values()]
        claim = checked(read_history, mention, _messages(reader, builder, frame))
        resource_id = named(mention, typed) or _picked(graph, models, frame.task_id, mention, typed)
        found = Found(resource_id=resource_id, claim=claim)
        leave(graph, frame.task_id, found)

    return gather


def _picked(
    graph: TaskGraph, models: ModelPort, task_id: Id, mention: str, listed: list[Resource]
) -> Id | None:
    """M6, for a name in short. It reads the whole request, and code checks its pick against `listed`."""

    def read() -> int | None:
        request = str(graph.node(task_id).props["utterance"])
        names = [(each.name, *each.aliases) for each in listed]
        return pick_resource(graph, models, request, words=mention, resources=names)

    known = [Known(each.resource_id, (each.name, *each.aliases)) for each in listed]
    return agreed(mention, (*known, unseen(mention)), read)


def checked(read_history: HistoryReader, mention: str, texts: tuple[Said, ...]) -> HistoryClaim | None:
    """The span rule (§2.2): a claim stands only on words that are in the text it names."""
    claim = read_history(mention, texts)
    if claim is None:
        return None
    source = next((said.text for said in texts if said.source_id == claim.span.source_id), "")
    return claim if is_quoted_from(claim.span.quote, source) else None


def _messages(reader: ServiceReader, builder: GraphBuilder, frame: RequestFrame) -> tuple[Said, ...]:
    """Stored first, so that a quote from one can be cited."""
    last = frame.received_at.date()
    first = last - timedelta(days=WINDOW_DAYS - 1)
    loaded = builder.load_window(first, last, ("messages",))
    if isinstance(loaded, ReadFailed):
        raise ServiceFailure(loaded.kind, loaded.retry_after)
    window = (("from", first.isoformat()), ("to", last.isoformat()))
    body = reader.read(ServiceRead(route=_MESSAGES, id=frame.employee_id, query=window))
    rows = [Message.model_validate_json(json.dumps(row)) for row in cast(list[JsonValue], body["messages"])]
    # The gateway set the author, and holds back the text of anyone else (D-20).
    own = [row for row in rows if row.author_role == "employee"]
    return tuple(Said(source_id=row.msg_id, text=row.text or "") for row in own)


def leave(graph: TaskGraph, task_id: Id, found: Found) -> None:
    graph.put_node(Node(id=_found_id(task_id), type="Finding", props=found.model_dump(mode="json")))


def found_for(graph: TaskGraph, task_id: Id) -> Found:
    return Found.model_validate_json(json.dumps(graph.node(_found_id(task_id)).props))


def _found_id(task_id: Id) -> Id:
    return f"{task_id}:access:found"
