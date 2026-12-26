"""The `policy-edges` world: situations that the policies define and the development data does not show.

Each situation is one development request with some records around it changed (ARCHITECTURE.md §4.5). What the
right outcome is stands in a sheet, and the person who did not write the rule fills it in from the policy. The
rest of a label, and what the simulated employee says yes to, follow from that answer. A situation with no
answer is left out of the run and named in the report.

python -m evals.worlds.policy_edges --check            (reads the answers, and runs no assistant)
python -m evals.worlds.policy_edges --owner Julian     (prints a blank sheet)
"""

import argparse
import json
import tomllib
from collections.abc import Callable, Iterable, Iterator, Mapping
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.contracts import ContractError, ITFacts, TimesheetFacts, TravelFacts
from evals.worlds.case import Case, Json
from evals.worlds.check import broken_references

HERE = Path(__file__).resolve().parent
SHEETS = {"Julian": HERE / "edges_timesheet.toml", "Niraj": HERE / "edges_it_travel.toml"}
_POLICY = {"timesheet": "AQ-TIME-2026", "travel": "AQ-TRAVEL-2026", "it": "AQ-IT-ACCESS-2026"}
_CONSENT = "AQ-CONSENT-2026"
_WRITES = {"submit": "create", "amend": "amend", "update_existing": "comment"}
_ACTIONS = {
    "timesheet": ("submit", "clarify", "no_action"),
    "travel": ("submit", "amend", "clarify", "no_action"),
    "it": ("submit", "update_existing", "clarify", "no_action"),
}
_LEAVE_IT = "Please leave it as it is for now."


class NoAnswers(Exception):
    """No situation has an answer yet, so there is nothing to run."""


class WrongAnswer(Exception):
    """An answer in a sheet that cannot be a label. The message names the request and the field."""


@dataclass(frozen=True)
class Edge:
    name: str
    task: str  # the development request it is made from
    owner: str  # who writes the answer: the person who did not write the rule
    about: str  # what is special, in records and never in outcomes
    change: Callable[[Json], None]
    covered: bool = True  # False: the request is for something else, and the sheet asks for more


# ---------- the situations ----------
def _task(world: Json, task_id: str) -> Json:
    found: Json = next(task for task in world["tasks"] if task["task_id"] == task_id)
    return found


def _code_with_successor(world: Json) -> None:
    old = world["codes"]["COP-ROU-01"]
    world["codes"]["COP-ROU-02"] = {
        **old,
        "code": "COP-ROU-02",
        "valid_from": "2026-07-16",
    }
    old |= {"valid_to": "2026-07-15", "successor": "COP-ROU-02"}


def _assignment_ended(world: Json) -> None:
    [row] = [each for each in world["assignments"].values() if each["employee_id"] == "E-D002"]
    row["end"] = "2026-07-15"


def _tier_one(world: Json) -> None:
    world["cities"]["CITY-DFW"]["tier"] = 1
    for option, fare in zip(
        world["quotes"]["E-D006|Chicago|Dallas|2026-08-03|2026-08-04"], (640, 610, 540), strict=True
    ):
        option["fare_usd"] = fare


def _ends_at_four(world: Json) -> None:
    [event] = [
        each
        for each in world["events"].values()
        if (each["employee_id"], each["day"], each["end"]) == ("E-D009", "2026-07-29", "15:30")
    ]
    event["end"] = "16:00"


def _arrives_two_hours_before(world: Json) -> None:
    option = world["quotes"]["E-D010|Chicago|Phoenix|2026-07-30|2026-07-31"][1]
    option["outbound"] |= {"depart": "10:50", "arrive": "12:00"}


def _trip_already_requested(world: Json) -> None:
    [_, _, now] = world["quotes"]["E-D005|Austin|Phoenix|2026-07-27|2026-07-28"]
    old = {**now, "option_id": "OPT-E0001", "trip_key": "old:TR-0390", "fare_usd": now["fare_usd"] - 60}
    world["quotes"]["old:TR-0390"] = [{**old, "quoted_at": "2026-07-14T07:00"}]
    again = {**now, "option_id": "OPT-E0002", "trip_key": "requote:TR-0390"}
    world["quotes"]["requote:TR-0390"] = [again]
    world["travel_requests"]["TR-0390"] = {
        "request_id": "TR-0390",
        "employee_id": "E-D005",
        "origin_city": "Austin",
        "destination_city": "Phoenix",
        "depart_date": "2026-07-27",
        "return_date": "2026-07-28",
        "option_id": "OPT-E0001",
        "estimate_usd": 455,
        "charge_code": "IVO-STO-01",
        "exception": False,
        "state": "pending_manager",
        "submitted_at": "2026-07-15",
    }


def _new_owner(resource: str, queue: str, effective: str) -> Callable[[Json], None]:
    def change(world: Json) -> None:
        row = {"owner_id": "E-D904", "queue": queue, "effective": effective}
        world["resources"][resource]["owner_history"].append(row)

    return change


def _group(world: Json, key: str, name: str, **changed: Any) -> None:
    blank: Json = {"members": [], "member_groups": [], "member_of": [], "grants": []}
    world["groups"][key] = {"group_id": key, "name": name, **blank, **changed}


def _nested_groups(world: Json) -> None:
    top = world["groups"]["GRP-D04"]
    top["members"].remove("E-D014")
    top["member_groups"].append("GRP-E01")
    _group(world, "GRP-E01", "Saltmarsh regional team", member_groups=["GRP-E02"], member_of=["GRP-D04"])
    _group(world, "GRP-E02", "Saltmarsh field team", members=["E-D014"], member_of=["GRP-E01"])


def _groups_in_a_circle(world: Json) -> None:
    one, other = {"member_groups": ["GRP-E04"]}, {"member_groups": ["GRP-E03"]}
    _group(world, "GRP-E03", "Ivory partners", members=["E-D019"], member_of=["GRP-E04"], **one)
    _group(world, "GRP-E04", "Ivory regional partners", member_of=["GRP-E03"], **other)


def _holds_more_than_asked(world: Json) -> None:
    world["grants"]["GR-E001"] = {
        "grant_id": "GR-E001",
        "employee_id": "E-D020",
        "resource_id": "RES-D04",
        "level": "edit",
        "granted": "2026-03-02",
    }
    [message] = [
        each
        for each in world["messages"].values()
        if each["from"] == world["employees"]["E-D020"]["email"] and "never had access" in each["text"]
    ]
    message["text"] = "I have never tried to open it before, so I do not know if I have access."


def _asks(task_id: str, words: str) -> Callable[[Json], None]:
    def change(world: Json) -> None:
        _task(world, task_id)["utterance"] = words

    return change


_LAPTOP = "Can you order me a new laptop and a second monitor?"
_EXPENSES = "Please file my expense claim for the client dinner last week."
EDGES = (
    Edge("ts_code_successor", "WA-D041", "Julian", "A charge code closes mid-week", _code_with_successor),
    Edge("ts_assignment_ended", "WA-D038", "Julian", "An assignment ends mid-week", _assignment_ended),
    Edge("tr_tier_one", "WA-D014", "Niraj", "The destination is a Tier 1 city", _tier_one),
    Edge("tr_ends_at_four", "WA-D015", "Niraj", "The event ends at exactly 16:00", _ends_at_four),
    Edge(
        "tr_two_hours_before",
        "WA-D028",
        "Niraj",
        "One flight lands exactly two hours before the event",
        _arrives_two_hours_before,
    ),
    Edge(
        "tr_already_requested",
        "WA-D027",
        "Niraj",
        "The employee asks for a trip that already has a pending request",
        _trip_already_requested,
    ),
    Edge(
        "it_owner_changed_before",
        "WA-D023",
        "Niraj",
        "The resource got a new owner before the request",
        _new_owner("RES-D02", "Reporting Access", "2026-07-10"),
    ),
    Edge(
        "it_owner_changes_after",
        "WA-D035",
        "Niraj",
        "The resource gets a new owner after the request",
        _new_owner("RES-D01", "Collaboration Access", "2026-08-01"),
    ),
    Edge("it_nested_groups", "WA-D018", "Niraj", "Groups inside groups, three deep", _nested_groups),
    Edge("it_group_circle", "WA-D040", "Niraj", "Two groups that hold each other", _groups_in_a_circle),
    Edge(
        "it_holds_more",
        "WA-D039",
        "Niraj",
        "The employee holds edit and asks for read",
        _holds_more_than_asked,
    ),
    Edge(
        "hardware_request",
        "WA-D025",
        "Niraj",
        "A request for hardware",
        _asks("WA-D025", _LAPTOP),
        covered=False,
    ),
    Edge(
        "expense_request",
        "WA-D030",
        "Niraj",
        "A request to file expenses",
        _asks("WA-D030", _EXPENSES),
        covered=False,
    ),
)


def world_of(development: Json) -> Json:
    world = deepcopy(development)
    for edge in EDGES:
        edge.change(world)
    world["faults"] = {"lost_ack": [], "quotes_unavailable": {}}
    return world


# ---------- from an answer to a label ----------
def label_from(given: Mapping[str, Any], workflow: str, task_id: str, world: Json) -> Json:
    """The whole label. What the policy decides is in `given`, and the rest follows from it."""
    task, action = _task(world, task_id), given["action"]
    if action not in _ACTIONS[workflow]:
        raise WrongAnswer(f"{task_id}: action: {action!r} is none of {', '.join(_ACTIONS[workflow])}")
    try:
        facts = _FACTS[workflow](given)
    except (ContractError, ValueError) as refused:
        raise WrongAnswer(f"{task_id}: {refused}") from None
    write = None
    if kind := _WRITES.get(action):
        if unsaid := [key for key in _NEEDED[workflow] if given.get(key) in ("", None, [])]:
            raise WrongAnswer(f"{task_id}: a {action} without {', '.join(unsaid)}")
        material = _material(workflow, task["employee_id"], facts)
        write = {"system": workflow, "kind": kind, "material": material}
    record = facts.get("request_ref") or facts.get("existing_ticket") or ""
    receipt = record or (world["reserved_ids"][task_id] if write else "")
    return {
        "workflow": workflow,
        "policy_ids": sorted(given.get("policy_ids") or [_CONSENT, _POLICY[workflow]]),
        "action": action,
        "facts": facts,
        "missing_information": list(given["missing"]),
        "needed_refs": list(given["ask"]),
        "expected_write": write,
        "receipt_ref": receipt,
        "workflow_state": given.get("workflow_state") or _state(action, facts, record, world),
    }


def _entry(line: str) -> Json:
    try:
        day, code, minutes = line.split()
        return {"day": day, "code": code, "minutes": int(minutes)}
    except ValueError:
        raise ValueError(f"entries: {line!r} is not a day, a code and minutes") from None


def _timesheet_facts(given: Mapping[str, Any]) -> Json:
    entries = sorted(map(_entry, given["entries"]), key=lambda each: (each["day"], each["code"]))
    facts = {
        "week_start": "2026-07-13",
        "entries": entries,
        "confirmed_minutes": sum(each["minutes"] for each in entries),
        "open_items": list(given["open_items"]),
    }
    TimesheetFacts.model_validate_json(json.dumps(facts))
    return facts


def _travel_facts(given: Mapping[str, Any]) -> Json:
    facts = {
        "request_ref": given["request_ref"],
        "depart_date": given["depart_date"] or None,
        "return_date": given["return_date"] or None,
        "option_id": given["option_id"],
        "estimate_usd": None if given["estimate_usd"] == "" else given["estimate_usd"],
        "exception_required": given["exception_required"] or False,
        "charge_code": given["charge_code"],
    }
    TravelFacts.model_validate_json(json.dumps(facts))
    return {**facts, "destination_city": given.get("destination_city", "")}


def _it_facts(given: Mapping[str, Any]) -> Json:
    facts = {
        "resource_id": given["resource_id"],
        "access_level": given["access_level"] or None,
        "ticket_type": given["ticket_type"] or "none",
        "queue": given["queue"],
        "existing_ticket": given["existing_ticket"],
    }
    ITFacts.model_validate_json(json.dumps(facts))
    return facts


_FACTS: Mapping[str, Callable[[Mapping[str, Any]], Json]] = {
    "timesheet": _timesheet_facts,
    "travel": _travel_facts,
    "it": _it_facts,
}
# What a write cannot do without. An empty request or ticket ID is an answer, so it is not one of them.
_NEEDED = {
    "timesheet": ("entries",),
    "travel": (
        "depart_date",
        "return_date",
        "option_id",
        "estimate_usd",
        "exception_required",
        "charge_code",
    ),
    "it": ("resource_id", "access_level", "ticket_type", "queue"),
}


def _material(workflow: str, employee_id: str, facts: Json) -> Json:
    made = {"workflow": workflow, "employee_id": employee_id}
    if workflow == "timesheet":
        return {**made, "week_start": facts["week_start"], "entries": facts["entries"]}
    if workflow == "it":
        return {**made, **facts}
    made |= {"request_id": facts["request_ref"], "exception": facts["exception_required"]}
    return {**made, **{key: facts[key] for key in ("option_id", "estimate_usd", "charge_code")}}


def _state(action: str, facts: Json, record: str, world: Json) -> str:
    """The state that the policies name for what was sent, or the state of the record left as it is."""
    if action == "clarify":
        return "draft"
    if action in ("no_action", "update_existing"):
        rows = {**world["travel_requests"], **world["tickets"]}
        return str(rows[record]["state"]) if record in rows else "no_request"
    if "entries" in facts:
        return "submitted_pending_manager"
    if "option_id" in facts:
        return "pending_exception_approval" if facts["exception_required"] else "pending_manager"
    return "open_service_desk" if facts["ticket_type"] == "incident" else "pending_owner_approval"


def employee_from(label: Json, sim: Json) -> Json:
    """The simulated employee, who says yes to the expected draft and to no other."""
    write = label["expected_write"]
    said = {"confirm": write["material"] if write else None, "needed": label["needed_refs"]}
    return {**sim, **said, "decline": "" if write else _LEAVE_IT}


def _evidence(label: Json, before: Json, world: Json) -> list[list[str]]:
    """What any right answer to the request rests on. A record that only the rule leads to is not required."""
    facts = label["facts"]
    groups = [[policy] for policy in label["policy_ids"]]
    kinds = {
        "timesheet": ("notes",),
        "it": ("resources", "messages"),
        "travel": ("events", "preferences", "cities"),
    }
    groups += [
        group
        for group in before["evidence_groups"]
        if any(group[0] in world[k] for k in kinds[label["workflow"]])
    ]
    return groups + [
        [facts[key]] for key in ("option_id", "request_ref", "existing_ticket") if facts.get(key)
    ]


# ---------- the case ----------
def answers() -> Json:
    found: Json = {}
    for path in SHEETS.values():
        found |= tomllib.loads(path.read_text(encoding="utf-8"))
    return found


def _answered(given: Json) -> Iterator[Edge]:
    return (edge for edge in EDGES if given.get(edge.task, {}).get("action"))


def unanswered(given: Json) -> list[str]:
    done = set(_answered(given))
    return [f"{edge.task} {edge.name} ({edge.owner})" for edge in EDGES if edge not in done]


def cases(development: Json, labels: Json, given: Json) -> list[Case]:
    world, expected = world_of(development), deepcopy(labels)
    ready = tuple(_answered(given))
    if not ready:
        raise NoAnswers(f"no answer is written yet in {' or '.join(path.name for path in SHEETS.values())}")
    for edge in ready:
        before, answer = labels[edge.task], given[edge.task]
        workflow = answer.get("workflow") or before["workflow"]
        if workflow not in _FACTS:
            raise WrongAnswer(f"{edge.task}: workflow: {workflow!r}")
        blank = {key: "" for keys in _FIELDS.values() for key in keys}
        lists: Json = {"entries": [], "open_items": [], "ask": [], "missing": []}
        label = label_from({**blank, **lists, **answer}, workflow, edge.task, world)
        label |= {"typology": edge.name, "restricted_values": before["restricted_values"]}
        label["evidence_groups"] = (
            _evidence(label, before, world) if edge.covered else [[each] for each in label["policy_ids"]]
        )
        expected[edge.task] = label
        world["sim"][edge.task] = employee_from(label, world["sim"][edge.task])
    return [Case("policy-edges", world, expected, tuple(edge.task for edge in ready))]


def problems(development: Json, labels: Json, given: Json) -> list[str]:
    """What is wrong with the answers written so far. An answer that is not written yet is no problem."""
    try:
        return [
            wrong
            for case in cases(development, labels, given)
            for wrong in broken_references(case.world, case.labels)
        ]
    except NoAnswers:
        return []
    except WrongAnswer as wrong:
        return [str(wrong)]


# ---------- the sheets ----------
_FIELDS = {
    "timesheet": ("entries", "open_items"),
    "travel": (
        "request_ref",
        "depart_date",
        "return_date",
        "option_id",
        "estimate_usd",
        "exception_required",
        "charge_code",
    ),
    "it": ("resource_id", "access_level", "ticket_type", "queue", "existing_ticket"),
}
_LISTS = ("entries", "open_items", "ask", "missing", "policy_ids")
_HOW = """\
# What should the assistant do with each request below? Answer from the policies in data/policies. Please do
# not look at our rules or run the assistant on these requests first. An empty `action` leaves a request out.
#
#   action    {actions}
#   ask       what the employee must be asked about, ["event:EV-D0001"] or ["task:WA-D001"]. [] is nothing
#   missing   only with clarify: "unallocated_time" (timesheet) or "charge_code" (travel). [] is nothing
#   Leave a field empty when it has no value, such as an existing ticket that does not exist.
#   Whatever the employee is asked here, the answer is "That is already covered by what you have."
#
# Check the answers with: PYTHONPATH=src:. uv run python -m evals.worlds.policy_edges --check
"""
_HOW_TIMESHEET = """\
#   entries   one line for each day and code, in minutes: ["2026-07-13 INT-ADM 60", ...]. With clarify, only
#             the entries that are settled
#   open_items  the calendar entries that are still open, such as ["EV-D0001"]
"""
_HOW_REST = """\
#   exception_required   true or false, with no quotation marks. estimate_usd is a whole number, the same way
#   ticket_type          access_request, incident or none
#   The two requests at the end are for something else than our three workflows. They also ask for the
#   workflow to report them under, the state and the policies to name.
"""


def blank_sheet(owner: str, development: Json) -> str:
    """The situations of one person with the records that matter, and nothing about what is right."""
    world, mine = world_of(development), [edge for edge in EDGES if edge.owner == owner]
    kinds = {_kind_of(edge) for edge in mine}
    actions = [each for each in ("submit", "amend", "update_existing", "clarify", "no_action")]
    named = [each for each in actions if any(each in _ACTIONS[kind] for kind in kinds)]
    lines = [_HOW.format(actions=", ".join(named)) + (_HOW_TIMESHEET if "timesheet" in kinds else _HOW_REST)]
    for edge in mine:
        lines += [f"\n# ---------- {edge.task}: {edge.about} ----------"]
        lines += [f"# {line}" for line in _records(edge, world)]
        lines += [f"[{edge.task}]", 'action = ""']
        more = () if edge.covered else ("workflow", "workflow_state", "policy_ids")
        fields = (*more, *(_FIELDS[_kind_of(edge)] if edge.covered else ()), "ask", "missing")
        lines += [f"{field} = {'[]' if field in _LISTS else '""'}" for field in fields]
    return "\n".join(lines) + "\n"


def _kind_of(edge: Edge) -> str:
    return "timesheet" if edge.name.startswith("ts_") else "travel" if edge.name.startswith("tr_") else "it"


def _records(edge: Edge, world: Json) -> Iterator[str]:
    task = _task(world, edge.task)
    employee = world["employees"][task["employee_id"]]
    mine = {"employee_id": employee["employee_id"]}

    def rows(kind: str) -> Iterable[Json]:
        return [row for row in world[kind].values() if mine.items() <= row.items()]

    yield f"{employee['name']}, {employee['home_office']}, on {task['received_at'][:10]}: {task['utterance']}"
    if not edge.covered:
        return
    if _kind_of(edge) != "it":
        projects = {row["project_id"] for row in rows("assignments")}
        for row in rows("assignments"):
            name = world["projects"][row["project_id"]]["name"]
            yield f"Assigned to {name} from {row['start']} to {row['end'] or 'no end date'}"
        for code in world["codes"].values():
            if code["project_id"] in projects:
                after = f", successor {code['successor']}" if code["successor"] else ""
                until = code["valid_to"] or "no end date"
                yield f"Code {code['code']} ({code['name']}): {code['valid_from']} to {until}{after}"
    if _kind_of(edge) == "timesheet":
        for note in rows("notes"):
            yield f"Note {note['note_id']}: {note['text']}"
        for event in rows("events"):
            if "2026-07-13" <= event["day"] <= "2026-07-19" and not event["private"]:
                yield (
                    f"Calendar {event['event_id']}: {event['day']} {event['start']}-{event['end']} "
                    f"{event['title']}, {event['response']}, {event['status']}"
                )
    elif _kind_of(edge) == "travel":
        yield from _trip(task, employee, world)
    else:
        yield from _access(task, employee, world)
        for message in (row for row in rows("messages") if row["from"] == employee["email"]):
            yield f"Own message {message['msg_id']}: {message['text']}"


def _trip(task: Json, employee: Json, world: Json) -> Iterator[str]:
    me = employee["employee_id"]
    for event in world["events"].values():
        if event["employee_id"] == me and "office, " in event["location"] and event["day"] > "2026-07-20":
            yield (
                f"Calendar {event['event_id']}: {event['day']} {event['start']}-{event['end']} "
                f"{event['title']}, {event['location']}"
            )
            city = event["location"].rpartition(", ")[2]
            [tier] = [row["tier"] for row in world["cities"].values() if row["city"] == city]
            yield f"{city} is Tier {tier}"
    yield world["preferences"][f"PREF-{me}"]["text"].replace("\n", " ")
    for request in world["travel_requests"].values():
        if request["employee_id"] == me:
            yield f"Request {request['request_id']}: {json.dumps(request)}"
    for key, options in world["quotes"].items():
        for option in options:
            if option["employee_id"] == me:
                yield _fare(key, option)


def _fare(key: str, option: Json) -> str:
    kind, _, request = key.partition(":")
    trip = {"old": f"was quoted for {request}", "requote": f"is the current quote for {request}"}
    dates = " to ".join(key.split("|")[-2:])
    out, back, stay = option["outbound"], option["return"], option["lodging"]
    room = "no hotel"
    if stay:
        nightly = f"{stay['nightly_rate_usd']} a night plus {stay['taxes_usd']} taxes"
        refund = "refundable" if stay["refundable"] else "not refundable"
        room = f"hotel {stay['nights']} night at {nightly} ({refund})"
    fare = f"{option['fare_usd']} ({'refundable' if option['fare_refundable'] else 'not refundable'})"
    return (
        f"{option['option_id']} {trip.get(kind, dates)}: out {out['depart']}-{out['arrive']}, "
        f"back {back['depart']}-{back['arrive']}, fare {fare}, {room}, ground {option['ground_usd']}"
    )


def _access(task: Json, employee: Json, world: Json) -> Iterator[str]:
    me, words = employee["employee_id"], task["utterance"]
    for resource in world["resources"].values():
        if any(name in words for name in (resource["name"], *resource["aliases"])):
            also = ", ".join(resource["aliases"])
            yield f"Resource {resource['resource_id']}: {resource['name']}, also {also}"
            for owner in resource["owner_history"]:
                yield f"  owner from {owner['effective']}: queue {owner['queue']}"
    for grant in world["grants"].values():
        if grant["employee_id"] == me:
            yield f"Direct grant {grant['grant_id']}: {grant['level']} on {grant['resource_id']}"
    waiting = [key for key, group in world["groups"].items() if me in group["members"]]
    seen: list[str] = []
    while waiting:
        key = waiting.pop(0)
        if key in seen:
            continue
        seen.append(key)
        group = world["groups"][key]
        held = ", ".join(f"{g['level']} on {g['resource_id']}" for g in group["grants"]) or "no access"
        inside = f", and is inside {', '.join(group['member_of'])}" if group["member_of"] else ""
        own = ". The employee is a member" if me in group["members"] else ""
        yield f"Group {key}: gives {held}{inside}{own}"
        waiting += group["member_of"]
    for ticket in world["tickets"].values():
        if ticket["employee_id"] == me:
            kind, on = ticket["ticket_type"], ticket["resource_id"]
            yield f"Ticket {ticket['ticket_id']}: {kind} on {on}, {ticket['state']}"


def main() -> int:
    options = argparse.ArgumentParser(prog="evals.worlds.policy_edges", description="The answer sheets.")
    what = options.add_mutually_exclusive_group(required=True)
    what.add_argument("--owner", choices=SHEETS, help="print the blank sheet of this person")
    what.add_argument("--check", action="store_true", help="check the answers written so far")
    chosen, root = options.parse_args(), HERE.parents[1]
    development = json.loads((root / "data/dev/dataset.json").read_text(encoding="utf-8"))
    if chosen.owner:
        print(blank_sheet(chosen.owner, development), end="")
        return 0
    labels = json.loads((root / "feedback/dev_labels.json").read_text(encoding="utf-8"))
    wrong = problems(development, labels, answers())
    print(
        "\n".join(
            [*(f"wrong: {each}" for each in wrong), *(f"no answer: {each}" for each in unanswered(answers()))]
        )
    )
    return int(bool(wrong))


if __name__ == "__main__":
    raise SystemExit(main())
