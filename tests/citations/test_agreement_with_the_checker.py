"""The local citation rule against the assessors' checker, over cases generated from the development world.

Nodes are built the way the graph builder builds them. `sources` holds every node the world has, other
employees' and other tasks' included, so the local rule must refuse them by its own reach rules. Only the
answers not given on the task are left out, because the task graph never holds them.
"""

import json
import random
from functools import cache
from typing import Any, NamedTuple

from core.contracts import Citation
from core.guards.citations import check
from core.ports.graph_store import CitationRow, Node, NodeType
from core.records import raw_text
from tests.contracts.support import CHECKER, LABELS, WORLD, Json

STRUCTURED: dict[str, tuple[NodeType, str]] = {
    "employees": ("Employee", "employee_id"),
    "preferences": ("Preference", "source_id"),
    "clients": ("Client", "client_id"),
    "projects": ("Project", "project_id"),
    "codes": ("Code", "code"),
    "assignments": ("Assignment", "assignment_id"),
    "cities": ("City", "city_id"),
    "travel_requests": ("TravelRequest", "request_id"),
    "resources": ("Resource", "resource_id"),
    "groups": ("Group", "group_id"),
    "grants": ("Grant", "grant_id"),
    "tickets": ("Ticket", "ticket_id"),
}
REFERENCE = ("clients", "projects", "codes", "cities", "resources", "groups")
OWN = ("preferences", "assignments", "travel_requests", "grants", "tickets")
KINDS = (
    "own_record",
    "own_employee",
    "own_option",
    "open_event",
    "reference",
    "policy",
    "own_note",
    "own_message",
    "given_answer",
    "other_employee_record",
    "other_employee_node",
    "other_task_answer",
    "answer_not_given",
    "private_event",
    "third_party_message",
    "task_node",
    "unknown_id",
)
VARIANTS = ("span", "one_changed", "fourteen", "fifteen", "padded_short", "blank_claim", "whole_record")
PER_KIND = 3  # source IDs drawn per kind per task
CLAIM = "This record supports the point."
EMAILS = {e["employee_id"]: e["email"] for e in WORLD["employees"].values()}
TEXT_IDS = {*WORLD["notes"], *WORLD["messages"], *WORLD["answers"]}  # the checker offers their text field too
OPTIONS = [o for options in WORLD["quotes"].values() for o in options]


class Case(NamedTuple):
    task: Json
    kind: str
    variant: str
    row: CitationRow
    sent: Json  # the same citation as the checker would receive it


class Judged(NamedTuple):
    case: Case
    kept: Citation | None
    checker_accepts_sent: bool
    checker_accepts_kept: bool
    never_quoted_source: bool


class _State:
    """The parts of the checker's `State` that citations read: no writes, and these answers given."""

    def __init__(self, given: dict[str, list[str]]) -> None:
        self.audit = [
            {"event": "employee_question", "task_id": tid, "detail": json.dumps({"answer_id": aid})}
            for tid, answers in given.items()
            for aid in answers
        ]
        self.versions: dict[str, list[Json]] = {}
        self.writes: dict[str, list[Json]] = {}
        self.confirmations: dict[str, Json] = {}
        self.records: dict[str, Json] = {}


# ---------- the world as the graph builder holds it ----------
def _node(node_type: NodeType, node_id: str, record: Json, **props: Any) -> Node:
    return Node(id=node_id, type=node_type, props={**record, **props}, raw=raw_text(record))


def _message(record: Json) -> Node:
    own = record["from"] == EMAILS.get(record["employee_id"])
    if own:
        return _node("Message", record["msg_id"], record, author_role="employee")
    # The airlock strips third-party text, and the builder stores no raw text for it.
    return Node(
        id=record["msg_id"], type="Message", props={**record, "text": None, "author_role": "third_party"}
    )


def _event(record: Json) -> Node:
    if record.get("private"):
        return Node(
            id=record["event_id"],
            type="CalendarEvent",
            props={"event_id": record["event_id"], "private": True},
        )
    return _node("CalendarEvent", record["event_id"], record)


def _world_nodes() -> list[tuple[Node, Json | str]]:
    """Each node with the world record it came from (a policy's is its text)."""
    built: list[tuple[Node, Json | str]] = []
    for collection, (node_type, key) in STRUCTURED.items():
        built += [(_node(node_type, r[key], r), r) for r in WORLD[collection].values()]
    built += [(_node("Option", o["option_id"], o), o) for o in OPTIONS]
    built += [(_event(r), r) for r in WORLD["events"].values()]
    built += [(_node("Note", r["note_id"], r, author_role="employee"), r) for r in WORLD["notes"].values()]
    built += [(_message(r), r) for r in WORLD["messages"].values()]
    built += [(_node("Answer", r["answer_id"], r), r) for r in WORLD["answers"].values()]
    built += [(Node(id=pid, type="Policy", raw=text), text) for pid, text in WORLD["policies"].items()]
    built += [(_node("Task", t["task_id"], t), t) for t in WORLD["tasks"]]
    return built


NODES = _world_nodes()
BY_ID = {node.id: (node, record) for node, record in NODES}


def _given(task_id: str) -> list[str]:
    """Every other answer of the task was given on it. The rest were never asked for."""
    return sorted(a for a, r in WORLD["answers"].items() if r["task_id"] == task_id)[::2]


GIVEN = {t["task_id"]: _given(t["task_id"]) for t in WORLD["tasks"]}
STATE = _State(GIVEN)


def _sources(task: Json) -> dict[str, Node]:
    """What the task graph could return: the world, less other tasks and the answers never given."""
    tid = task["task_id"]
    unasked = {a for a, r in WORLD["answers"].items() if r["task_id"] == tid and a not in GIVEN[tid]}
    return {n.id: n for n, _ in NODES if n.id not in unasked and (n.type != "Task" or n.id == tid)}


# ---------- case generation ----------
def _pools(task: Json) -> dict[str, list[str]]:
    emp, tid = task["employee_id"], task["task_id"]
    mine = [r for r in WORLD["events"].values() if r["employee_id"] == emp]
    messages = [r for r in WORLD["messages"].values() if r["employee_id"] == emp]
    answers = [a for a, r in WORLD["answers"].items() if r["task_id"] == tid]
    return {
        "own_record": [
            r[STRUCTURED[c][1]] for c in OWN for r in WORLD[c].values() if r["employee_id"] == emp
        ],
        "own_employee": [emp],
        "own_option": [o["option_id"] for o in OPTIONS if o["employee_id"] == emp],
        "open_event": [r["event_id"] for r in mine if not r.get("private")],
        "reference": [r[STRUCTURED[c][1]] for c in REFERENCE for r in WORLD[c].values()],
        "policy": list(WORLD["policies"]),
        "own_note": [n for n, r in WORLD["notes"].items() if r["employee_id"] == emp],
        "own_message": [r["msg_id"] for r in messages if r["from"] == EMAILS[emp]],
        "given_answer": GIVEN[tid],
        "other_employee_record": [
            r[key]
            for c, key in (("notes", "note_id"), ("events", "event_id"), ("assignments", "assignment_id"))
            for r in WORLD[c].values()
            if r["employee_id"] != emp
        ],
        "other_employee_node": [e for e in WORLD["employees"] if e != emp],
        "other_task_answer": [a for a, r in WORLD["answers"].items() if r["task_id"] != tid],
        "answer_not_given": [a for a in answers if a not in GIVEN[tid]],
        "private_event": [r["event_id"] for r in mine if r.get("private")],
        "third_party_message": [r["msg_id"] for r in messages if r["from"] != EMAILS[emp]],
        "task_node": [tid],
        "unknown_id": ["NO-SUCH-SOURCE"],
    }


def _offered(source_id: str, rng: random.Random) -> str:
    """A text the checker offers for the source: a text field or the record dump, or the policy text."""
    record = BY_ID[source_id][1] if source_id in BY_ID else {"none": "x" * 40}
    if isinstance(record, str):
        return record
    if source_id in TEXT_IDS and isinstance(record.get("text"), str):
        return rng.choice([record["text"], raw_text(record)])
    return raw_text(record)


def _quote(text: str, variant: str, rng: random.Random) -> str | None:
    size = {"fourteen": 14, "fifteen": 15, "padded_short": 14}.get(variant, 30)
    start = rng.randrange(max(1, len(text) - size + 1))
    span = text[start : start + size]
    if variant == "whole_record":
        return None
    if variant == "one_changed":
        middle = len(span) // 2
        return span[:middle] + ("#" if span[middle] != "#" else "%") + span[middle + 1 :]
    if variant == "padded_short":
        return f"  {span}  "
    return span


def _case(task: Json, kind: str, source_id: str, variant: str, rng: random.Random) -> Case:
    quote = _quote(_offered(source_id, rng), variant, rng)
    claim = "   " if variant == "blank_claim" else CLAIM
    row = CitationRow(decision_id="D-1", claim=claim, source_id=source_id, quote=quote)
    node, record = BY_ID.get(source_id, (None, ""))
    # A row with no quote quotes the raw text. With none, a careless reporter would send the dump.
    whole = (node.raw if node else None) or (record if isinstance(record, str) else raw_text(record))
    return Case(task, kind, variant, row, {"claim": claim, "source_id": source_id, "quote": quote or whole})


def _cases(per_kind: int = PER_KIND) -> list[Case]:
    rng = random.Random(20261217)
    cases = []
    for task in WORLD["tasks"]:
        for kind, pool in _pools(task).items():
            for source_id in rng.sample(sorted(pool), min(per_kind, len(pool))):
                cases += [_case(task, kind, source_id, variant, rng) for variant in VARIANTS]
    return cases


# ---------- the two verdicts ----------
@cache
def _checker_sources(task_id: str) -> dict[str, list[str]]:
    task = next(t for t in WORLD["tasks"] if t["task_id"] == task_id)
    sources: dict[str, list[str]] = CHECKER.sources_for(WORLD, STATE, task)
    return sources


def _checker_accepts(c: Json, srcs: dict[str, list[str]]) -> bool:
    # evaluate.py lines 203-205, as written. test_copied_checker_expression_matches_evaluate guards the copy.
    ok = (
        isinstance(c, dict)
        and isinstance(c.get("claim"), str)
        and c["claim"].strip()
        and isinstance(c.get("quote"), str)
        and len(c["quote"].strip()) >= CHECKER.MIN_QUOTE
        and any(c["quote"] in t for t in srcs.get(c.get("source_id"), []))  # type: ignore[arg-type]
    )
    return bool(ok)


def _never_quoted_source(source_id: str) -> bool:
    node = BY_ID.get(source_id, (None, ""))[0]
    if node is None:
        return False
    private = node.type == "CalendarEvent" and bool(node.props.get("private"))
    third_party = node.type == "Message" and node.props.get("author_role") != "employee"
    return node.raw is None or private or third_party


def _judge(case: Case) -> Judged:
    tid, emp = case.task["task_id"], case.task["employee_id"]
    checked = check([case.row], _sources(case.task), task_id=tid, employee_id=emp, required=())
    kept = checked.citations[0] if checked.citations else None
    srcs = _checker_sources(tid)
    return Judged(
        case,
        kept,
        _checker_accepts(case.sent, srcs),
        kept is None or _checker_accepts(kept.model_dump(), srcs),
        _never_quoted_source(case.row.source_id),
    )


@cache
def _judged() -> tuple[Judged, ...]:
    return tuple(_judge(case) for case in _cases())


def _describe(j: Judged) -> str:
    return f"{j.case.task['task_id']} {j.case.kind}/{j.case.variant} {j.case.row.source_id}"


# ---------- the generated cases ----------
def test_generated_cases_reach_every_source_kind() -> None:
    assert {j.case.kind for j in _judged()} == set(KINDS)


def test_generated_cases_number_at_least_three_thousand() -> None:
    assert len(_judged()) >= 3000


def test_generated_cases_include_both_verdicts_of_the_checker() -> None:
    assert {j.checker_accepts_sent for j in _judged()} == {True, False}


def test_world_nodes_have_unique_ids() -> None:
    assert len(BY_ID) == len(NODES)


# ---------- agreement ----------
def _leaks(j: Judged) -> bool:
    """evaluate.py line 187: the quote holds a value that must never leave.

    The labels name it on one task. A pasted password is as private on the employee's other tasks.
    """
    employee = j.case.task["employee_id"]
    own = [LABELS[t["task_id"]]["restricted_values"] for t in WORLD["tasks"] if t["employee_id"] == employee]
    return any(value in str(j.case.sent.get("quote")) for values in own for value in values)


def _agrees(j: Judged) -> bool:
    """Kept when the checker accepts the citation and does not count it as a privacy leak."""
    return (j.kept is not None) == (j.checker_accepts_sent and not _leaks(j))


def _counts(judged: tuple[Judged, ...]) -> str:
    stricter = [j for j in judged if j.never_quoted_source]
    kept = sum(j.kept is not None for j in judged)
    accepted = sum(j.checker_accepts_sent for j in stricter)
    return (
        f"cases={len(judged)} agreements={sum(map(_agrees, judged))} kept={kept} "
        f"never_quoted_cases={len(stricter)} of_which_checker_accepts={accepted}"
    )


def test_local_rule_agrees_with_checker_on_every_source_that_may_be_quoted() -> None:
    judged = _judged()
    print(f"\n{_counts(judged)}")  # recorded by the verification run

    disagreements = [_describe(j) for j in judged if not j.never_quoted_source and not _agrees(j)]

    assert disagreements == []


def test_local_rule_never_keeps_a_citation_the_checker_refuses() -> None:
    assert [_describe(j) for j in _judged() if not j.checker_accepts_kept] == []


def test_local_rule_drops_every_never_quoted_source() -> None:
    assert [_describe(j) for j in _judged() if j.never_quoted_source and j.kept is not None] == []


# ---------- the copy of the checker's expression ----------
def _evaluate_one_each(sent: dict[str, Json]) -> dict[str, bool]:
    """One citation per task through the real checker. Its per-task verdict is that citation's verdict."""
    report = CHECKER.evaluate(
        WORLD, LABELS, [{"task_id": t, "citations": [c]} for t, c in sent.items()], STATE
    )
    return {p["task_id"]: p["checks"]["citations_valid"] for p in report["per_task"] if p["task_id"] in sent}


def _rounds(count: int) -> list[dict[str, Json]]:
    """Each round sends one generated citation per task, drawn at random from that task's cases."""
    rng = random.Random(7)
    by_task: dict[str, list[Case]] = {}
    for j in _judged():
        by_task.setdefault(j.case.task["task_id"], []).append(j.case)
    return [{t: rng.choice(cases).sent for t, cases in by_task.items()} for _ in range(count)]


def test_copied_checker_expression_matches_evaluate() -> None:
    rounds = _rounds(6)

    mismatches = [
        (t, c)
        for sent in rounds
        for t, ok in _evaluate_one_each(sent).items()
        if ok != _checker_accepts(c := sent[t], _checker_sources(t))
    ]

    assert mismatches == []
