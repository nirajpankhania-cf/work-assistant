"""How the employee message writes amounts, days and names (ARCHITECTURE.md §5.7). All of it is code."""

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from contextlib import suppress
from datetime import date, time

from pydantic import JsonValue

from core.contracts import ITFacts, QuestionNeed, Shape, TimesheetFacts
from core.ports.graph_store import Node, TaskGraph, UnknownNode


def duration(minutes: int) -> str:
    hours, rest = divmod(minutes, 60)
    parts = [_counted(hours, "hour"), _counted(rest, "minute")]
    return " ".join(part for part in parts if part) or "0 minutes"


def day(shown: date, *others: date) -> str:
    """As people write it. The year is added only when the days of the same range are in two years."""
    written = f"{shown:%A} {shown.day} {shown:%B}"
    return f"{written} {shown.year}" if any(o.year != shown.year for o in others) else written


def listed(parts: Sequence[str]) -> str:
    """One, "a and b", or "a, b and c"."""
    if len(parts) < 2:
        return "".join(parts)
    return f"{', '.join(parts[:-1])} and {parts[-1]}"


def _counted(count: int, unit: str) -> str:
    return f"{count} {unit}{'' if count == 1 else 's'}" if count else ""


# What a lookup raises when the graph cannot name an ID. The message then keeps the ID.
_UNNAMED = (UnknownNode, KeyError, ValueError)


def names(facts: Shape, graph: TaskGraph) -> dict[str, str]:
    """The words for the IDs of the facts that the task's graph can name. Any other ID stays as it is."""
    found: dict[str, str] = {}
    if isinstance(facts, ITFacts) and facts.resource_id:
        with suppress(*_UNNAMED):
            found[facts.resource_id] = str(graph.node(facts.resource_id).props["name"])
    if isinstance(facts, TimesheetFacts):
        for code in {entry.code for entry in facts.entries}:
            with suppress(*_UNNAMED):
                if name := _code_name(code, graph):
                    found[code] = name
        for event_id in facts.open_items:
            with suppress(*_UNNAMED):
                found[event_id] = _when(graph.node(event_id).props)
    return _told_apart(found)


# The slots of a question that hold the IDs of records, with a comma between two.
_LISTS = frozenset({"projects", "records", "resource_id"})

_TICKETS = {
    "access_request": "an access request for {level} access",
    "incident": "an incident with {level} access",
}


def asked(need: QuestionNeed, needs: Sequence[QuestionNeed], graph: TaskGraph) -> dict[str, str]:
    """The words for the slots of one question, out of all the questions of the task. A slot that is not
    here stays as the need has it. An empty `event_id` says that the day and times name the entry."""
    told, said = dict(need.template_vars), dict[str, str]()
    if "day" in told:
        with suppress(ValueError):
            said["day"] = day(date.fromisoformat(told["day"]))
        slots = [_slot(each) for each in needs]
        if slots.count(_slot(need)) == 1:
            said["event_id"] = ""
    for slot in _LISTS & told.keys():
        said[slot] = _in_words(told[slot].split(", "), graph)
    return said


def _in_words(ids: Sequence[str], graph: TaskGraph) -> str:
    found: dict[str, str] = {}
    for each in ids:
        with suppress(*_UNNAMED):
            if words := _record_words(graph.node(each)):
                found[each] = words
    names = _told_apart(found)
    return ", ".join(names.get(each, each) for each in ids)


def _record_words(node: Node) -> str | None:
    """A project or a resource by its name, and a ticket by its type and level. Nothing else has words here:
    a calendar entry has a title, and a ticket has a summary."""
    if node.type in ("Project", "Resource"):
        return str(node.props["name"])
    if node.type == "Ticket":
        return _TICKETS[str(node.props["ticket_type"])].format(level=node.props["access_level"])
    return None


def _slot(need: QuestionNeed) -> tuple[str | None, ...]:
    told = dict(need.template_vars)
    return tuple(told.get(part) for part in ("day", "start", "end"))


def _when(event: Mapping[str, JsonValue]) -> str:
    """A calendar entry by its day and times. Its title is never read."""
    on, start, end = (str(event[key]) for key in ("day", "start", "end"))
    times = (time.fromisoformat(each).strftime("%H:%M") for each in (start, end))
    return f"{day(date.fromisoformat(on))} from {' to '.join(times)}"


def _told_apart(found: Mapping[str, str]) -> dict[str, str]:
    """Words that stand for two IDs would make them look like one, so each keeps its ID beside it."""
    uses = Counter(found.values())
    return {key: f"{words} ({key})" if uses[words] > 1 else words for key, words in found.items()}


def _code_name(code: str, graph: TaskGraph) -> str | None:
    """The project the code funds, or for an internal code its own name. The Code shape drops that name,
    so it is read from the record as received."""
    node = graph.node(code)
    if project_id := node.props.get("project_id"):
        return str(graph.node(str(project_id)).props["name"])
    name = json.loads(node.raw or "{}").get("name")
    return name if isinstance(name, str) and name else None
