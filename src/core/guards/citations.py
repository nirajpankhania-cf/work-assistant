"""The local copy of the checker's citation rule (§6.2). A failing row is dropped and reported, never raised.

Stricter than the checker in two places, by design: a private event and a third-party message are never quoted
(§5.4), and a record written during the run is quoted as the graph holds it, not as any stored version.

A quote that touches a cut of the airlock's is replaced by whole sentences from further away (D-71).
"""

import json
import re
from collections.abc import Iterable, Iterator, Mapping
from itertools import groupby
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
# Between two sentences, paragraphs or items of a list. Any other line break is inside one: a secret can run
# on over it.
_BREAK = re.compile(r"(?<=[.!?])\s+|\n\s*\n|\n(?=\s*(?:[-*+\u2022\u2013\u2014]|\d{1,2}[.)])\s)")
_WORDS = re.compile(
    r"[^\W\d_],? [^\W\d_]"
)  # two words in a row, and not an ID, an address or a list of codes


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
    texts = _texts(node, raw)
    if _touches_cut(quote, texts):
        clean = next((part for part in _clean_parts(row.quote, node, raw) if not scan(part, register)), None)
        if clean is None:
            return "not_in_source"
        quote = clean
    if not row.claim.strip():
        return "empty_claim"
    if len(quote.strip()) < MIN_QUOTE:
        return "short_quote"
    if not any(quote in text for text in texts):
        return "not_in_source"
    if scan(quote, register, company=node.type in _COMPANY_TYPES) or scan(row.claim, register):
        return "never_quoted"
    return Citation(claim=row.claim, source_id=row.source_id, quote=quote)


def _touches_cut(quote: str, texts: tuple[str, ...]) -> bool:
    """Whether the quote is in the source only with a marker, or a piece of one, in it."""
    return any(quote in text for text in texts) and not any(
        quote in piece for text in texts for piece in text.split(WITHHELD)
    )


def _clean_parts(quote: str | None, node: Node, raw: str) -> Iterator[str]:
    """The sentences clear of every cut, in the quote and then in its source, the longest run first.

    A record is quoted from its JSON text, so its escapes stay.
    """
    is_text = node.type in _TEXT_TYPES
    source = _texts(node, raw)[:1] if is_text else tuple(_strings(_owner(raw)))
    runs = [(text, start, end) for text in source for start, end in _clear_of_cuts(text)]
    own = [
        text[max(start, at) : min(end, at + len(quote))]
        for text, start, end in runs
        if quote and (at := text.find(quote)) >= 0
    ]
    for parts in (own, [text[start:end] for text, start, end in runs]):
        for part in sorted(map(str.strip, parts), key=len, reverse=True):
            if _says_something(part):
                yield part if is_text else json.dumps(part, ensure_ascii=False)[1:-1]


def _clear_of_cuts(text: str) -> list[tuple[int, int]]:
    """Each run of whole sentences that is not beside a cut.

    The airlock often cuts one piece of a secret, or the first of two. So the sentence with the cut is out,
    and on each side all that follows, up to and with the nearest sentence that says something.
    """
    breaks = [found.span() for found in _BREAK.finditer(text)]
    starts, ends = [0, *(end for _, end in breaks)], [*(start for start, _ in breaks), len(text)]
    sentences = [text[start:end] for start, end in zip(starts, ends, strict=True)]
    beside: set[int] = set()
    for cut in (at for at, sentence in enumerate(sentences) if WITHHELD in sentence):
        beside.add(cut)
        for side in (range(cut - 1, -1, -1), range(cut + 1, len(sentences))):
            for at in side:
                beside.add(at)
                if _says_something(sentences[at]):
                    break
    runs = [
        list(run) for is_beside, run in groupby(range(len(sentences)), beside.__contains__) if not is_beside
    ]
    return [(starts[run[0]], ends[run[-1]]) for run in runs]


def _says_something(text: str) -> bool:
    return len(text.strip()) >= MIN_QUOTE and _WORDS.search(text) is not None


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
