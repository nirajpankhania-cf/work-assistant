"""The sources a travel result rests on, left in the graph where Q7 finds them (ARCHITECTURE.md §6.2)."""

from collections.abc import Mapping

from core.contracts import Id
from core.ports.graph_store import Edge, Node, TaskGraph

CLAIMS = {
    "policies": "These policies govern the request.",
    "trip": "These records decide where and when the trip is.",
    "option": "This option was chosen for the trip.",
    "preferences": "The employee's travel preferences were applied.",
    "request": "This pending request is for the same trip.",
    "code": "The employee answered which project the trip is for.",
}


def cite(graph: TaskGraph, task_id: Id, sources: Mapping[str, tuple[Id, ...]]) -> tuple[Id, ...]:
    """Stores one Decision for each kind of source and returns their IDs. Each source is quoted whole."""
    made = []
    for kind, source_ids in sources.items():
        if not source_ids:
            continue
        decision = f"{task_id}:trip:{kind}"
        graph.put_node(Node(id=decision, type="Decision", props={"claim": CLAIMS[kind]}))
        for source_id in source_ids:
            graph.put_edge(Edge(src=decision, type="SUPPORTED_BY", dst=source_id))
        made.append(decision)
    return tuple(made)
