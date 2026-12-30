"""The sources a travel result rests on, left in the graph where Q7 finds them (ARCHITECTURE.md §6.2)."""

import json
from collections.abc import Iterable, Mapping

from pydantic import JsonValue

from core.contracts import Id
from core.gateway.airlock import WITHHELD
from core.guards.citations import MIN_QUOTE, stands_clear
from core.ports.graph_store import Edge, Node, TaskGraph

CLAIMS = {
    "policies": "These policies govern the request.",
    "trip": "These records decide where and when the trip is.",
    "option": "This option was chosen for the trip.",
    "preferences": "The employee's travel preferences were applied.",
    "request": "This pending request is for the same trip.",
    "code": "The employee answered which project the trip is for.",
}


def cite(
    graph: TaskGraph,
    task_id: Id,
    sources: Mapping[str, tuple[Id, ...]],
    picked: Mapping[Id, tuple[str, ...]],
) -> tuple[Id, ...]:
    """Stores one Decision for each kind of source and returns their IDs.

    A source is quoted whole. Where the airlock cut something from it, the quote is the first of the words a
    reader `picked` in it, in their order, that are long enough and clear of the cut. With none, it is left
    whole and the citation check drops it (D-73).
    """
    made = []
    for kind, source_ids in sources.items():
        if not source_ids:
            continue
        decision = f"{task_id}:trip:{kind}"
        graph.put_node(Node(id=decision, type="Decision", props={"claim": CLAIMS[kind]}))
        for source_id in source_ids:
            quote = _quote(graph.node(source_id).raw or "", picked.get(source_id, ()))
            props: dict[str, JsonValue] = {} if quote is None else {"quote": quote}
            graph.put_edge(Edge(src=decision, type="SUPPORTED_BY", dst=source_id, props=props))
        made.append(decision)
    return tuple(made)


def _quote(raw: str, picked: Iterable[str]) -> str | None:
    """None: the whole record. The citation check drops a whole record with a cut in it."""
    if WITHHELD not in raw:
        return None
    # A record is quoted from its JSON text, which writes a line break or a quote mark with an escape.
    written = [form for each in picked for form in (each, json.dumps(each, ensure_ascii=False)[1:-1])]
    fit = (each for each in written if len(each.strip()) >= MIN_QUOTE and stands_clear(each, raw))
    return next(fit, None)
