"""The two stubs of Step 0. Both fail loudly on a call they were given no answer for."""

from collections.abc import Mapping
from typing import Any

from core.contracts import ContractError, Shape
from core.ports.graph_store import Edge, Node, Query, UnknownNode
from core.ports.model import ModelCall, ModelFailure, ModelReply


class NoRecordedAnswer(AssertionError):
    """The test asked for something it did not prepare."""


class InMemoryTaskGraph:
    def __init__(self, reference: dict[str, Node], answers: Mapping[Any, tuple[Any, ...]]) -> None:
        self._reference, self._answers = reference, answers
        self._nodes: dict[str, Node] = {}
        self.edges: list[Edge] = []

    def node(self, node_id: str) -> Node:
        found = self._nodes.get(node_id) or self._reference.get(node_id)
        if found is None:
            raise UnknownNode(node_id)
        return found

    def query[RowT: Shape](self, query: Query[RowT]) -> tuple[RowT, ...]:
        if query not in self._answers:
            raise NoRecordedAnswer(f"no rows prepared for {query.name}")
        return self._answers[query]

    def put_node(self, node: Node) -> None:
        self._nodes[node.id] = node

    def put_edge(self, edge: Edge) -> None:
        if edge not in self.edges:
            self.edges.append(edge)


class InMemoryGraphStore:
    """Nodes are kept as given. Query rows are prepared by the test: the SQL is not imitated."""

    def __init__(self, answers: Mapping[Any, tuple[Any, ...]] | None = None) -> None:
        self._answers = answers or {}
        self._reference: dict[str, Node] = {}
        self._tasks: dict[str, InMemoryTaskGraph] = {}

    def put_reference(self, item: Node | Edge) -> None:
        if isinstance(item, Node):
            self._reference[item.id] = item

    def task(self, task_id: str, employee_id: str) -> InMemoryTaskGraph:
        return self._tasks.setdefault(task_id, InMemoryTaskGraph(self._reference, self._answers))

    def export(self, task_id: str) -> str:
        raise NoRecordedAnswer("the stub draws no graph")


class ReplayModel:
    """Replays recorded reply texts, validated exactly as a live reply would be."""

    def __init__(self, recorded: Mapping[ModelCall, str]) -> None:
        self._recorded = recorded

    def ask[OutputT: Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        if call not in self._recorded:
            raise NoRecordedAnswer(f"no reply recorded for {call.call_id}")
        try:
            reading = output.model_validate_json(self._recorded[call])
        except ContractError:
            raise ModelFailure(call.call_id, "bad_schema") from None
        return ModelReply[OutputT](output=reading, model="replay", input_tokens=0, output_tokens=0)
