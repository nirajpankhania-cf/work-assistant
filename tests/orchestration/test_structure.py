"""What the declared edges of the task graph allow (ARCHITECTURE.md §4.1 rules 6 and 7, §5.1).

Read from the compiled graph's builder. These tests prove what is declared, not what cannot run: the write
boundary is what refuses an unconfirmed write, however `submit` was reached.
"""

from langgraph.graph import END, START

from core.orchestration.graph import TaskGraphBuilder, task_graph
from tests.orchestration.graphs import Script

NODES = {
    "frame",
    "gather",
    "specialist",
    "ask",
    "route",
    "preflight",
    "confirm",
    "submit",
    "verify",
    "message",
    "report",
}


def _compiled() -> TaskGraphBuilder:
    """The builder as the compiled graph holds it: defaults set on the builder land on each node here."""
    builder: TaskGraphBuilder = task_graph(Script().bodies(), is_confirmed=lambda: True).compile().builder
    return builder


def _targets(graph: TaskGraphBuilder, source: str) -> set[str]:
    """Every node an edge from `source` can reach. An edge that declares no targets can reach them all."""
    found = {end for start, end in graph.edges if start == source}
    for branch in graph.branches.get(source, {}).values():
        found |= set(branch.ends.values()) if branch.ends is not None else {*graph.nodes, END}
    return found


def _predecessors(graph: TaskGraphBuilder, node: str) -> set[str]:
    return {source for source in [START, *graph.nodes] if node in _targets(graph, source)}


def test_task_graph_has_the_eleven_nodes_of_the_design() -> None:
    assert set(_compiled().nodes) == NODES


def test_task_graph_marks_exactly_one_node_as_the_write_boundary() -> None:
    graph = _compiled()

    marked = [name for name, spec in graph.nodes.items() if (spec.metadata or {}).get("boundary") == "write"]

    assert marked == ["submit"]


def test_task_graph_submit_has_confirm_as_its_only_declared_predecessor() -> None:
    assert _predecessors(_compiled(), "submit") == {"confirm"}


def test_task_graph_no_node_has_a_retry_policy() -> None:
    assert [name for name, spec in _compiled().nodes.items() if spec.retry_policy is not None] == []


def test_task_graph_every_conditional_edge_declares_its_targets() -> None:
    graph = _compiled()

    undeclared = [
        (source, name)
        for source, branches in graph.branches.items()
        for name, branch in branches.items()
        if branch.ends is None
    ]

    assert (undeclared, sorted(graph.branches)) == (
        [],
        ["ask", "confirm", "frame", "gather", "preflight", "route", "specialist"],
    )


def test_task_graph_no_node_declares_a_jump_of_its_own() -> None:
    # `destinations` on a node is how a Command's targets are declared. No node has any.
    assert [name for name, spec in _compiled().nodes.items() if spec.ends] == []
