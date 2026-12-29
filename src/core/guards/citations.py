"""The local copy of the checker's citation rule (§6.2). A failing row is dropped and reported, never raised.

Stricter than the checker in two places, by design: a private event and a third-party message are never quoted
(§5.4), and a record written during the run is quoted as the graph holds it, not as any stored version.

A quote across a cut of the airlock's is not the source's own text, so a clean part of it is quoted (D-71).
"""

import json
import re
from collections.abc import Iterable, Iterator, Mapping
from typing import Literal

from core.contracts import Citation, Id, Shape
from core.gateway.airlock import WITHHELD, Register
from core.gateway.egress import scan
from core.ports.graph_store import CitationRow, Node, NodeType

Reason = Literal["unreachable", "never_quoted", "empty_claim", "short_quote", "not_in_source"]
MIN_QUOTE = 15  # the checker's MIN_QUOTE
_TEXT_TYPES: frozenset[NodeType] = frozenset({"Note", "Message", "Answer"})
# The record types the checker offers as sources. Not a task, an alias, or a node we derived.
_SOURCE_TYPES: frozenset[NodeType] = _TEXT_TYPES | {
    "Employee",
    "Client",
    "Project",
    "Code",
    "City",
    "Policy",
    "Resource",
    "Group",
    "Assignment",
    "Grant",
    "CalendarEvent",
    "Preference",
    "TravelRequest",
    "Ticket",
    "Timesheet",
    "Option",
}
# Written by the company and by nobody's hand on this task. A policy may say "password" (§5.4).
_COMPANY_TYPES: frozenset[NodeType] = frozenset(
    {"Client", "Project", "Code", "City", "Policy", "Resource", "Group", "Option"}
)
_SENTENCE_END = re.compile(r"((?<=[.!?])\s+|\n)")  # a group, so that a split loses no character


class Dropped(Shape):
    """Never holds the quote or the claim: either can be private text."""

    decision_id: Id
    source_id: Id
    reason: Reason


class Checked(Shape):
    citations: tuple[Citation, ...]
    dropped: tuple[Dropped, ...]
    gaps: tuple[tuple[NodeType, ...], ...]  # each uncovered required group, its types sorted


def check(
    rows: Iterable[CitationRow],
    sources: Mapping[str, Node],
    *,
    task_id: str,
    employee_id: str,
    required: tuple[frozenset[NodeType], ...],
    register: Register | None = None,
) -> Checked:
    citations: list[Citation] = []
    dropped: list[Dropped] = []
    for row in rows:
        verdict = _verdict(row, sources.get(row.source_id), task_id, employee_id, register or Register())
        if isinstance(verdict, Citation):
            citations.append(verdict)
        else:
            dropped.append(Dropped(decision_id=row.decision_id, source_id=row.source_id, reason=verdict))
    covered = {sources[c.source_id].type for c in citations}
    gaps = tuple(tuple(sorted(group)) for group in required if not group & covered)
    return Checked(citations=tuple(citations), dropped=tuple(dropped), gaps=gaps)


def _verdict(
    row: CitationRow, node: Node | None, task_id: str, employee_id: str, register: Register
) -> Citation | Reason:
    """The citation, or the first rule it breaks, in the checker's order."""
    if node is None or not _reachable(node, task_id, employee_id):
        return "unreachable"
    raw = node.raw
    if raw is None or _never_quoted(node):
        return "never_quoted"
    quote = raw if row.quote is None else row.quote
    if WITHHELD in quote:
        clean = next((part for part in _clean_parts(row.quote, node, raw) if not scan(part, register)), None)
        if clean is None:
            return "not_in_source"
        quote = clean
    if not row.claim.strip():
        return "empty_claim"
    if len(quote.strip()) < MIN_QUOTE:
        return "short_quote"
    if not any(quote in text for text in _texts(node, raw)):
        return "not_in_source"
    if scan(quote, register, company=node.type in _COMPANY_TYPES) or scan(row.claim, register):
        return "never_quoted"
    return Citation(claim=row.claim, source_id=row.source_id, quote=quote)


def _clean_parts(quote: str | None, node: Node, raw: str) -> Iterator[str]:
    """What a quote with a cut in it still offers, and then what its source does, the longest first.

    A record is quoted from its JSON text, so its escapes stay.
    """
    is_text = node.type in _TEXT_TYPES
    own = [quote] if quote else []
    source = _texts(node, raw)[:1] if is_text else tuple(_strings(_owner(raw)))
    for texts in (map(_without_cut_sentences, own), own, map(_without_cut_sentences, source), source):
        parts = [part.strip() for text in texts for part in text.split(WITHHELD)]
        for part in sorted(parts, key=len, reverse=True):
            if len(part) >= MIN_QUOTE and " " in part:  # words, and not an ID or an address
                yield part if is_text else json.dumps(part, ensure_ascii=False)[1:-1]


def _without_cut_sentences(text: str) -> str:
    """The marker in place of each sentence or line that holds one. A piece of the secret that the airlock
    missed would stand there, so the words beside a cut are only the second choice."""
    return "".join(WITHHELD if WITHHELD in piece else piece for piece in _SENTENCE_END.split(text))


def _strings(value: object) -> Iterator[str]:
    """Each text in a record, and none of its field names."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict | list):
        for item in value.values() if isinstance(value, dict) else value:
            yield from _strings(item)


def _reachable(node: Node, task_id: str, employee_id: str) -> bool:
    if node.type not in _SOURCE_TYPES:
        return False
    if node.type == "Employee" and node.id != employee_id:
        return False
    owner = _owner(node.raw)
    return owner.get("employee_id", employee_id) == employee_id and owner.get("task_id", task_id) == task_id


def _never_quoted(node: Node) -> bool:
    """From the node's type and properties, so a raw text that slipped through changes nothing (§5.4)."""
    if node.type == "Message":
        return node.props.get("author_role") != "employee"  # fails closed when the author is not marked
    return node.type == "CalendarEvent" and bool(node.props.get("private"))


def _owner(raw: str | None) -> dict[str, object]:
    """The record the raw text holds. Text that is not a JSON object, such as a policy, has no owner."""
    try:
        record = json.loads(raw or "null")
    except json.JSONDecodeError:
        return {}
    return record if isinstance(record, dict) else {}


def _texts(node: Node, raw: str) -> tuple[str, ...]:
    """A note, message or answer offers its text and its raw. Any other record offers its raw only."""
    text = node.props.get("text")
    if node.type in _TEXT_TYPES and isinstance(text, str):
        return (text, raw)
    return (raw,)
