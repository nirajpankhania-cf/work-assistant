"""What the Timesheet agent leaves in the graph: the sessions Q2b sums, the links Q2a reads and the points Q7
cites (ARCHITECTURE.md §3.4, §6.2)."""

import json

from pydantic import JsonValue

from core.contracts import Decision, Id, Shape
from core.gateway.airlock import WITHHELD
from core.guards.citations import MIN_QUOTE
from core.ports.graph_store import Edge, Node, TaskGraph, UnknownNode


class _Made(Shape):
    """What the specialist has stored for the week, over every run of it."""

    ids: tuple[Id, ...] = ()  # its sessions and decisions
    linked: tuple[Id, ...] = ()  # the calendar entries it ever linked to a session


class Kept:
    """The specialist's own nodes. The store has no delete and Q2b sums every session, so a run that comes to
    another result than the run before it takes the old nodes out by making them a type no query reads."""

    def __init__(self, graph: TaskGraph, task_id: Id) -> None:
        self.graph, self._id = graph, f"{task_id}:week:made"
        self.decided: list[Id] = []
        self._now: set[Id] = set()
        try:
            self._made = _Made.model_validate_json(json.dumps(graph.node(self._id).props))
        except UnknownNode:
            self._made = _Made()

    @property
    def ever_linked(self) -> tuple[Id, ...]:
        return self._made.linked

    def put(self, node: Node) -> None:
        self._now.add(node.id)
        self._note(_Made(ids=_with(self._made.ids, node.id), linked=self._made.linked))
        self.graph.put_node(node)

    def link(self, event_id: Id, session_id: Id) -> None:
        self._note(_Made(ids=self._made.ids, linked=_with(self._made.linked, event_id)))
        self.graph.put_edge(Edge(src=event_id, type="CORROBORATES", dst=session_id))

    def _note(self, made: _Made) -> None:
        """Before the store, so that a run killed between the two leaves nothing unlisted."""
        if made != self._made:
            self._made = made
            self.graph.put_node(Node(id=self._id, type="Finding", props=made.model_dump(mode="json")))

    def withdraw_the_rest(self) -> None:
        for old in self._made.ids:
            if old not in self._now:
                self.graph.put_node(Node(id=old, type="Finding"))

    def decide(self, decision: Decision) -> None:
        """The point and its sources, where Q7 finds them (§6.2)."""
        props: dict[str, JsonValue] = {"claim": decision.claim, "rule": decision.rule}
        self.put(Node(id=decision.decision_id, type="Decision", props=props))
        for support in decision.supported_by:
            quote = support.quote
            if quote is not None and len(quote.strip()) < MIN_QUOTE:
                quote = self.text(support.source_id)  # the checker takes no quote of a few words
            if quote is not None and WITHHELD in quote:
                continue  # the source holds other words there
            cited: dict[str, JsonValue] = {} if quote is None else {"quote": quote}
            edge = Edge(src=decision.decision_id, type="SUPPORTED_BY", dst=support.source_id, props=cited)
            self.graph.put_edge(edge)
        self.decided.append(decision.decision_id)

    def text(self, source_id: Id) -> str:
        return str(self.graph.node(source_id).props["text"])


def _with(ids: tuple[Id, ...], new: Id) -> tuple[Id, ...]:
    return ids if new in ids else (*ids, new)
