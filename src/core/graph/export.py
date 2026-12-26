"""One request's evidence as a picture: which records led to each part of the draft (§3.3, D-70).

It draws what a run saved and works nothing out again. Two links are read from names and values, because no
edge holds them: a node named `<kind>:<id>` was made from the node with that ID, and a session belongs to the
line with its day and its code. A claim, its session and the decision that counted it are one box.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from html import escape
from typing import Any

from core.ports.graph_store import Edge, Node

COLUMNS = ("Records", "What was read or decided", "What was proposed")
_RECORDS, _READ, _PROPOSED = range(3)
# How the edges that are evidence are drawn. True: from the record to what it led to, against the edge.
_EVIDENCE = {"STATES": False, "SETTLES": False, "CANCELS": False, "CORROBORATES": False, "SUPPORTED_BY": True}
_KINDS = {"CalendarEvent": "Calendar", "WorkClaim": "Work", "TravelRequest": "Travel request"}
_DRAFT = "draft"


class UnknownTask(Exception):
    """There is no saved graph for this request."""


@dataclass(frozen=True, slots=True)
class Box:
    id: str
    column: int  # its place in COLUMNS
    head: str
    text: str


@dataclass(frozen=True, slots=True)
class Link:
    src: str
    dst: str


@dataclass(frozen=True, slots=True)
class Picture:
    task_id: str
    asked: str
    boxes: tuple[Box, ...]
    links: tuple[Link, ...]


def picture(task_id: str, nodes: Sequence[Node], edges: Sequence[Edge]) -> Picture:
    known = {node.id: node for node in nodes}
    folded = {
        node.id: made_from
        for node in nodes
        if node.type in ("Decision", "Session")
        and (made_from := _made_from(node)) in known
        and known[made_from].type == "WorkClaim"
    }
    codes = {folded.get(node.id): node.props.get("code") for node in nodes if node.type == "Session"}
    pairs = [
        (edge.dst, edge.src) if _EVIDENCE[edge.type] else (edge.src, edge.dst)
        for edge in edges
        if edge.type in _EVIDENCE
    ]
    results, last = _results(nodes)
    drawn = {
        **{node.id: _box(node, codes.get(node.id)) for node in nodes if node.id not in folded},
        **{box.id: box for box in results},
    }
    links = dict.fromkeys(
        Link(src, dst)
        for src, dst in ((folded.get(src, src), folded.get(dst, dst)) for src, dst in [*pairs, *last])
        if src in drawn and dst in drawn
    )
    used = {end for link in links for end in (link.src, link.dst)} | {box.id for box in results}
    asked = str(known[task_id].props.get("utterance", ""))
    return Picture(task_id, asked, tuple(box for key, box in drawn.items() if key in used), tuple(links))


def _made_from(node: Node) -> str:
    return node.id.partition(":")[2]


def _results(nodes: Sequence[Node]) -> tuple[list[Box], list[tuple[str, str]]]:
    """The lines of a timesheet and the entries still open, or the one draft of another workflow."""
    boxes: list[Box] = []
    links: list[tuple[str, str]] = []
    for proposal in (node for node in nodes if node.type == "Proposal"):
        facts: Mapping[str, Any] = _mapping(proposal.props.get("facts"))
        for line in facts.get("entries") or ():
            boxes.append(Box(_line(line), _PROPOSED, _line(line), _long(line["minutes"])))
        for entry in facts.get("open_items") or ():
            boxes.append(Box(f"open {entry}", _PROPOSED, str(entry), "not settled"))
            links.append((entry, f"open {entry}"))
        draft = _mapping(proposal.props.get("draft"))
        if draft and "entries" not in facts:
            shown = [f"{_words(key)}: {value}" for key, value in draft.items() if value not in ("", None)]
            boxes.append(Box(_DRAFT, _PROPOSED, "Draft", ", ".join(shown)))
            links += [(str(decision), _DRAFT) for decision in _listed(proposal.props.get("decisions"))]
    links += [(node.id, _line(node.props)) for node in nodes if node.type == "Session"]
    return boxes, links


def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _listed(value: object) -> Iterable[object]:
    return value if isinstance(value, list | tuple) else ()


def _line(of: Mapping[str, Any]) -> str:
    return f"{of.get('day')} {of.get('code')}"


def _long(minutes: Any) -> str:
    hours, rest = divmod(int(minutes), 60)
    return (
        " ".join(part for part in (f"{hours} h" if hours else "", f"{rest} min" if rest else "") if part)
        or "0 h"
    )


def _words(name: str) -> str:
    return name.replace("_", " ")


def _box(node: Node, code: object = None) -> Box:
    props = node.props
    day = f" {props['day']}" if props.get("day") else ""
    match node.type:
        case "WorkClaim":
            head = f"Work{day}, {_long(props.get('minutes') or 0)}{f' on {code}' if code else ''}"
            return Box(node.id, _READ, head, str(_mapping(props.get("span")).get("quote", "")))
        case "Decision":
            return Box(node.id, _READ, "Decision", str(props.get("claim", "")))
    head = f"{_KINDS.get(node.type, node.type)} {node.id}{day}"
    if props.get("private"):
        return Box(node.id, _RECORDS, head, "a private entry")
    if props.get("author_role") == "third_party":
        head = f"{head}, from someone else"
    names = ("text", "title", "name", "city", "destination_city", "state")
    return Box(node.id, _RECORDS, head, next((str(props[name]) for name in names if props.get(name)), ""))


def mermaid(found: Picture) -> str:
    """The same picture as Mermaid text, for a Markdown page."""
    names = {box.id: f"b{at}" for at, box in enumerate(found.boxes)}
    lines = ["flowchart LR"]
    for column, title in enumerate(COLUMNS):
        inside = [box for box in found.boxes if box.column == column]
        if inside:
            lines.append(f'  subgraph c{column}["{title}"]')
            lines += [f'    {names[box.id]}["{_label(box.head)}<br>{_label(box.text)}"]' for box in inside]
            lines.append("  end")
    lines += [f"  {names[link.src]} --> {names[link.dst]}" for link in found.links]
    return "\n".join(lines) + "\n"


def _label(text: str) -> str:
    return escape(" ".join(text.split()))
