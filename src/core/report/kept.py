"""All that a finished run kept about one request: its journal, its graph and its trace.

Also how a person says what a record holds: a day and a time in place of an ID. A private title and the text
of somebody else are never said.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from core.contracts import Confirmation, Declined, HashMismatch, Outcome, SealedDraft, WriteResult
from core.graph.export import Picture, UnknownTask, picture
from core.graph.sqlite_store import saved_graph, saved_order
from core.journal import JournalReader, WriteIntent
from core.ports.graph_store import Edge, Node
from core.report.ops import Line, trace_of

Reply = Confirmation | Declined | HashMismatch
FROM_SOMEBODY_ELSE = "from somebody else, so the text is not shown"


@dataclass(frozen=True, slots=True)
class Kept:
    task_id: str
    starts: int  # as the journal counted them, each before its first piece of work
    lines: tuple[Line, ...] = ()  # the spans that ended, in the order they started
    nodes: Mapping[str, Node] = field(default_factory=dict)
    edges: tuple[Edge, ...] = ()
    order: tuple[str, ...] = ()  # the request's own records, as they were first saved
    drafts: tuple[SealedDraft, ...] = ()
    replies: Mapping[str, Reply] = field(default_factory=dict)  # by the draft's ID
    intent: WriteIntent | None = None
    receipt: WriteResult | None = None
    outcome: Outcome | None = None

    @property
    def started_once(self) -> bool:
        """The journal counts the starts, also of a process that was killed or left no trace. When the trace
        has more of them, nobody can tell."""
        return self.starts == 1 and all(place(line.id)[0] == 1 for line in self.lines)

    def of(self, kind: str) -> list[Node]:
        return [node for node in self.nodes.values() if node.type == kind]

    def prop(self, node_id: str, name: str) -> Any:
        """None when the record or the value was not kept."""
        node = self.nodes.get(node_id)
        return node.props.get(name) if node else None

    @property
    def who(self) -> str:
        return str(self.prop(str(self.prop(self.task_id, "employee_id")), "name") or "The employee")

    # ---------- names in place of IDs ----------
    def entry(self, event_id: str) -> str:
        """A calendar entry by its day and its time."""
        props: Mapping[str, Any] = self.nodes[event_id].props if event_id in self.nodes else {}
        first = "a private entry" if props.get("private") else "the entry"
        if not all(props.get(name) for name in ("day", "start", "end")):
            return f"{first if props.get('private') else 'an entry'} in the calendar"
        return f"{first} on {day(props['day'])}, {clock(props['start'])} to {clock(props['end'])}"

    def charge(self, code: str) -> str:
        """A charge code by the name of its project, or by the name the service gives the code."""
        project = self.prop(str(self.prop(code, "project_id")), "name")
        return str(project or self._as_received(code).get("name") or code)

    def resource(self, resource_id: str) -> str:
        return str(self.prop(resource_id, "name") or resource_id)

    def _as_received(self, node_id: str) -> Mapping[str, Any]:
        node = self.nodes.get(node_id)
        found = json.loads(node.raw) if node and node.raw else {}
        return found if isinstance(found, dict) else {}

    # ---------- the evidence ----------
    def picture(self) -> Picture | None:
        """The drawing of `assistant graph`, without a word that somebody else wrote."""
        if self.task_id not in self.nodes:
            return None
        return picture(self.task_id, [self._shareable(node) for node in self.nodes.values()], self.edges)

    def _shareable(self, node: Node) -> Node:
        props = dict(node.props)
        if node.type == "WorkClaim" and self._is_theirs(str(_mapping(props.get("span")).get("source_id"))):
            props["span"] = {"quote": FROM_SOMEBODY_ELSE}
        elif self._is_theirs(node.id):
            props |= {name: None for name in ("text", "title", "name") if name in props}
            props["text"] = FROM_SOMEBODY_ELSE
        return Node(id=node.id, type=node.type, props=props)

    def _is_theirs(self, node_id: str) -> bool:
        """Written by somebody else, or not known to be the employee's own."""
        node = self.nodes.get(node_id)
        if node is None or node.props.get("private"):
            return False
        if node.type == "CalendarEvent":
            own = self.prop(str(self.prop(self.task_id, "employee_id")), "email")
            return own is None or node.props.get("organizer") != own
        return node.props.get("author_role") == "third_party"


def kept_about(
    state_folder: Path, graph_file: Path, journal: JournalReader, task_id: str, starts: int
) -> Kept:
    """What is missing is left out. A run that was stopped leaves less."""
    try:
        nodes, edges = saved_graph(graph_file, task_id)
        order = saved_order(graph_file, task_id)
    except UnknownTask:
        nodes, edges, order = (), (), ()
    drafts = journal.sealed_drafts(task_id)
    replies: dict[str, Reply] = {each.sealed_id: each for each in journal.hash_mismatches(task_id)}
    for draft in drafts:
        if reply := journal.confirmation_for(draft.sealed_id) or journal.decline_for(draft.sealed_id):
            replies[draft.sealed_id] = reply
    stored = journal.outcome_for(task_id)
    return Kept(
        task_id=task_id,
        starts=starts,
        lines=tuple(sorted(trace_of(state_folder, task_id).lines, key=lambda line: place(line.id))),
        nodes={node.id: node for node in nodes},
        edges=edges,
        order=order,
        drafts=drafts,
        replies=replies,
        intent=journal.write_intent_for(task_id),
        receipt=journal.receipt_for(task_id),
        outcome=stored.outcome if stored else None,
    )


def place(line_id: str) -> tuple[int, ...]:
    """The start and the number of a span: `1.12` comes after `1.2`."""
    return tuple(int(part) for part in line_id.split("."))


# ---------- how a value is said ----------
def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def day(given: str | date) -> str:
    on = date.fromisoformat(given) if isinstance(given, str) else given
    return f"{on:%A} {on.day} {on:%B}"


def clock(given: str) -> str:
    return given[:5]


def long(minutes: int) -> str:
    hours, rest = divmod(minutes, 60)
    return (
        " ".join(part for part in (f"{hours} h" if hours else "", f"{rest} min" if rest else "") if part)
        or "0 h"
    )


def words(code: str) -> str:
    return code.replace("_", " ")


def count(number: int, one: str, many: str = "") -> str:
    return f"{number} {one if number == 1 else many or f'{one}s'}"
