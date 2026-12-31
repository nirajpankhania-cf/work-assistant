"""The local copy of the checker's citation rule (§6.2). A failing row is dropped and reported, never raised.

Stricter than the checker in three places, by design: a private event and a third-party message are never
quoted (§5.4), nor is a record with a text that M9 could not read (D-92), and a record written during the run
is quoted as the graph holds it, not as any stored version.

Where the airlock cut something from a source, only words that a reader picked are cited (D-73). The whole
record holds the marker, so a row with no quote falls to the same rule. No other words are ever put in place.
"""

import json
import re
from collections.abc import Iterable, Mapping
from typing import Literal

from core.contracts import Citation, Id, Shape
from core.gateway.airlock import WITHHELD, Register, texts_in
from core.gateway.egress import scan
from core.ports.graph_store import CitationRow, Node, NodeType

Reason = Literal["unreachable", "never_quoted", "not_read", "empty_claim", "short_quote", "not_in_source"]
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
# A marker with the space around it. The JSON text of a record writes a line break as \n.
_SPACE = r"(?:\s|\\(?:[bfnrt]|u00[01][0-9a-f]))*"
_CUT = re.compile(_SPACE + re.escape(WITHHELD) + _SPACE)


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
    if _is_unread(node, raw, register):
        return "not_read"
    quote = raw if row.quote is None else row.quote
    if not row.claim.strip():
        return "empty_claim"
    if len(quote.strip()) < MIN_QUOTE:
        return "short_quote"
    if not any(stands_clear(quote, text) for text in _texts(node, raw)):
        return "not_in_source"
    if scan(quote, register, company=node.type in _COMPANY_TYPES) or scan(row.claim, register):
        return "never_quoted"
    return Citation(claim=row.claim, source_id=row.source_id, quote=quote)


def stands_clear(quote: str, text: str) -> bool:
    """Whether the text holds the quote, with no part of a marker in it and no marker right beside it."""
    cuts = [cut.span() for cut in _CUT.finditer(text)]
    if not cuts:
        return quote in text
    return any(
        all(found.end() < start or end < found.start() for start, end in cuts)
        for found in re.finditer(re.escape(quote), text)
    )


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


def _is_unread(node: Node, raw: str, register: Register) -> bool:
    """Whether M9 could not read a text of this record. Then nothing of it is quoted: a quote can cross from
    one text to the next. The raw JSON holds a text escaped, so each is looked up as M9 was given it."""
    return any(register.is_unread(text) for text in (*_texts(node, raw), *texts_in(_owner(raw))))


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
