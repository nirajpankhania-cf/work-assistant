"""The sources an IT result rests on, left in the graph where Q7 finds them (ARCHITECTURE.md §6.2)."""

from core.contracts import Id, Span
from core.ports.graph_store import Edge, Node, TaskGraph

CLAIMS = {
    "records": "These records decide the result.",
    "policies": "These policies govern the request.",
}


def cite(
    graph: TaskGraph, task_id: Id, *, records: tuple[Id, ...], policies: tuple[Id, ...], said: Span | None
) -> tuple[Id, ...]:
    """Stores one Decision for each kind of source and returns their IDs."""
    made: list[Id] = []
    for kind, sources in (("records", records), ("policies", policies)):
        decision = f"{task_id}:access:{kind}"
        graph.put_node(Node(id=decision, type="Decision", props={"claim": CLAIMS[kind]}))
        for source_id in sources:
            graph.put_edge(Edge(src=decision, type="SUPPORTED_BY", dst=source_id))
        made.append(decision)
    return tuple(made)
