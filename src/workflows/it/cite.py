"""The sources an IT result rests on, left in the graph where Q7 finds them (ARCHITECTURE.md §6.2)."""

from pydantic import JsonValue

from core.contracts import Id, Span
from core.ports.graph_store import Edge, Node, TaskGraph

CLAIMS = {
    "records": "These records decide the result.",
    "policies": "These policies govern the request.",
    "said": "The employee said this about the access.",
}


def cite(
    graph: TaskGraph,
    task_id: Id,
    *,
    records: tuple[Id, ...],
    policies: tuple[Id, ...],
    said: tuple[Span, ...],
) -> tuple[Id, ...]:
    """Stores one Decision for each kind of source and returns their IDs."""
    made: list[Id] = []
    whole: dict[str, JsonValue] = {}  # no quote: Q7 gives none, and the Reporter quotes the whole record
    cited: dict[str, list[tuple[Id, dict[str, JsonValue]]]] = {
        "records": [(source_id, whole) for source_id in records],
        "policies": [(source_id, whole) for source_id in policies],
        "said": [(span.source_id, {"quote": span.quote}) for span in said[:1]],
    }
    for kind, sources in cited.items():
        if not sources:
            continue
        decision = f"{task_id}:access:{kind}"
        graph.put_node(Node(id=decision, type="Decision", props={"claim": CLAIMS[kind]}))
        for source_id, props in sources:
            graph.put_edge(Edge(src=decision, type="SUPPORTED_BY", dst=source_id, props=props))
        made.append(decision)
    return tuple(made)
