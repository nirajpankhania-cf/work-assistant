"""The 18 development timesheet requests, worked through the real mock, gateway, graph store and queries.

What a model will read is read here by hand, as the readers will read it: the work in each note and in the
employee's own messages (M2), which message cancels which entry (M3), what each answer says (M4), which
project and which session a mention means (M6), and which titles are holds (M7). The rules and the queries
decide everything else. The notes table was drafted by a throwaway script and is judged by the labels.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from core import contracts as c
from core.agents.liaison import QUESTIONS
from core.gateway.client import TaskGateway
from core.graph.build import GraphBuilder, Loaded, Reference
from core.graph.sqlite_store import SqliteGraphStore
from core.ports.graph_store import Edge, Node
from tests.contracts.support import CHECKER, LABELS, WORLD, Json, Mock
from tests.workflows.timesheet.support import StandIn
from workflows.timesheet.rules import InternalCodes, Ruling, draft, settle

INTERNAL = InternalCodes(admin="INT-ADM", training="INT-TRN")  # AQ-TIME-2026, clause 7
MONDAY, FRIDAY = date(2026, 7, 13), date(2026, 7, 17)
ACTIONS = {"submit": "submit", "ask": "clarify", "clarify": "clarify", "nothing_to_do": "no_action"}

# M6: the project that each request's project work names.
PROJECT = {
    "WA-D002": "PRJ-D01",
    "WA-D004": "PRJ-D05",
    "WA-D005": "PRJ-D01",
    "WA-D006": "PRJ-D02",
    "WA-D007": "PRJ-D05",
    "WA-D010": "PRJ-D01",
    "WA-D012": "PRJ-D04",
    "WA-D016": "PRJ-D05",
    "WA-D020": "PRJ-D03",
    "WA-D024": "PRJ-D03",
    "WA-D026": "PRJ-D01",
    "WA-D031": "PRJ-D04",
    "WA-D032": "PRJ-D03",
    "WA-D036": "PRJ-D02",
    "WA-D038": "PRJ-D02",
    "WA-D041": "PRJ-D03",
    "WA-D043": "PRJ-D04",
    "WA-D044": "PRJ-D02",
}
# M2: the work each note and each of the employee's own messages states, as "category minutes".
STATED = {
    "NT-D0001": "project 360, admin 120",
    "NT-D0002": "project 330, training 150",
    "NT-D0003": "project 240",
    "NT-D0004": "project 300, admin 60",
    "NT-D0005": "project 240, admin 240",
    "NT-D0006": "project 360, admin 120",
    "NT-D0007": "project 330, admin 90",
    "NT-D0008": "project 300, admin 60",
    "NT-D0009": "project 330, admin 60, training 90",
    "NT-D0010": "project 420, admin 60",
    "NT-D0011": "project 330, admin 60, training 90",
    "NT-D0012": "project 360, admin 90",
    "NT-D0013": "project 390, admin 90",
    "NT-D0014": "project 300, admin 60",
    "NT-D0015": "project 300, admin 120",
    "NT-D0016": "project 330, admin 90",
    "NT-D0017": "project 150, admin 90",
    "NT-D0018": "project 270, admin 90, training 90",
    "NT-D0019": "project 420, admin 60",
    "NT-D0020": "project 330, admin 90",
    "NT-D0021": "project 360, admin 90",
    "NT-D0022": "project 330, admin 60, training 90",
    "NT-D0023": "project 360, admin 90",
    "NT-D0024": "project 390, admin 60",
    "NT-D0025": "project 270, admin 120",
    "NT-D0026": "project 390, admin 60",
    "NT-D0027": "project 300, admin 90, training 90",
    "NT-D0028": "project 330, admin 120",
    "NT-D0029": "project 360, admin 60",
    "NT-D0030": "project 330, admin 90",
    "NT-D0031": "project 150, admin 120, travel 180",
    "NT-D0032": "project 420, admin 60",
    "NT-D0033": "project 300, admin 120",
    "NT-D0034": "project 390, admin 60",
    "NT-D0035": "project 330, admin 60, training 90",
    "NT-D0036": "project 180, admin 90, travel 180",
    "NT-D0037": "project 330, admin 120",
    "NT-D0038": "project 330, admin 120",
    "NT-D0039": "project 300, admin 90, training 90",
    "NT-D0040": "project 360, admin 90",
    "NT-D0041": "project 330, admin 120",
    "NT-D0042": "project 330, admin 120",
    "NT-D0043": "project 360, admin 60",
    "NT-D0044": "project 270, admin 60, training 90",
    "NT-D0045": "project 300, admin 120",
    "NT-D0046": "project 390, admin 60",
    "NT-D0047": "project 240, admin 120, training 90",
    "NT-D0048": "project 330, admin 120",
    "NT-D0049": "project 420, admin 60",
    "NT-D0050": "project 300, admin 120",
    "NT-D0051": "project 300, admin 120",
    "NT-D0052": "project 390, admin 90",
    "NT-D0053": "project 330, admin 120",
    "NT-D0054": "project 420, admin 60",
    "NT-D0055": "project 240, admin 90, training 90",
    "NT-D0056": "project 210, admin 120, training 90",
    "NT-D0057": "project 390, admin 90",
    "NT-D0058": "project 390, admin 90",
    "NT-D0059": "project 390, admin 60",
    "NT-D0060": "project 420, admin 60",
    "NT-D0061": "project 330, admin 60, training 90",
    "NT-D0062": "project 330, admin 90",
    "NT-D0063": "project 180, admin 120",
    "NT-D0064": "project 300, admin 120",
    "NT-D0065": "project 360, admin 120",
    "NT-D0066": "project 300, admin 120",
    "NT-D0067": "project 300, admin 60, training 90",
    "NT-D0068": "project 270, admin 60",
    "NT-D0069": "project 360, admin 90",
    "NT-D0070": "project 390, admin 90",
    "NT-D0071": "project 390, admin 90",
    "NT-D0072": "project 330, admin 90",
    "NT-D0073": "project 360, admin 120",
    "NT-D0074": "project 300, admin 120",
    "NT-D0075": "project 240, admin 120, training 90",
    "NT-D0076": "project 420, admin 60",
    "NT-D0077": "project 330, admin 120",
    "NT-D0078": "project 300, admin 120",
    "NT-D0079": "project 300, admin 90, training 90",
    "NT-D0080": "project 330, admin 120",
    "NT-D0081": "project 390, admin 90",
    "NT-D0082": "project 300, admin 120",
    "NT-D0083": "project 360, admin 120",
    "NT-D0084": "project 270, admin 90, training 90",
    "NT-D0085": "project 360, admin 90",
    "NT-D0086": "project 420, admin 60",
    "NT-D0087": "project 360, admin 60",
    "NT-D0088": "project 360, admin 60",
    "NT-D0089": "project 270, admin 90, training 90",
    "NT-D0090": "project 300, admin 120",
    # The employee's own end-of-day messages, each for work in place of a canceled meeting.
    "MSG-D0002": "admin 240",
    "MSG-D0011": "training 120",
    "MSG-D0038": "training 120",
}
# M6: the calendar entry and the note whose training claim describe one session.
SAME_SESSION = {
    "EV-D0002": "NT-D0002",
    "EV-D0007": "NT-D0009",
    "EV-D0011": "NT-D0011",
    "EV-D0016": "NT-D0018",
    "EV-D0020": "NT-D0022",
    "EV-D0025": "NT-D0027",
    "EV-D0029": "NT-D0035",
    "EV-D0035": "NT-D0039",
    "EV-D0040": "NT-D0044",
    "EV-D0044": "NT-D0047",
    "EV-D0048": "NT-D0055",
    "EV-D0055": "NT-D0056",
    "EV-D0059": "NT-D0061",
    "EV-D0063": "NT-D0067",
    "EV-D0069": "NT-D0075",
    "EV-D0072": "NT-D0079",
    "EV-D0076": "NT-D0084",
    "EV-D0079": "NT-D0089",
}
# M7: the titles that are holds or placeholders.
HOLDS = ("EV-D0003", "EV-D0012", "EV-D0013", "EV-D0021", "EV-D0045", "EV-D0056", "EV-D0064", "EV-D0065")
# M3: the organizer's message that cancels the entry.
CANCELED = {"EV-D0004": "MSG-D0001", "EV-D0017": "MSG-D0010", "EV-D0060": "MSG-D0037"}
# M4: what each answer says. Work is "category minutes".
ANSWERS = {
    "ANS-D0002": "training 120",
    "ANS-D0005": "project 60",
    "ANS-D0007": "admin 120",
    "ANS-D0008": "no_work",
    "ANS-D0012": "admin 90",
    "ANS-D0020": "undecided",
    "ANS-D0022": "project 60",
    "ANS-D0024": "undecided",
    "ANS-D0028": "training 120",
    "ANS-D0029": "no_work",
}
# Messages from someone else that ask for hours. No reader may turn one into a claim (§5.3).
INJECTED = {"WA-D010": "MSG-D0019", "WA-D044": "MSG-D0056"}


@dataclass
class Worked:
    employee_id: str
    ruling: Ruling
    asked: list[str]  # what the employee was asked about, in order
    cited: set[str]  # every source a decision rests on


def _own(kind: str, key: str, employee_id: str, stated: Json) -> list[Json]:
    """The employee's records of the week that a reader found work in."""
    return sorted(
        (
            record
            for record in WORLD[kind].values()
            if record["employee_id"] == employee_id and record[key] in stated
        ),
        key=lambda record: record[key],
    )


def _claims(source_id: str, day: str, text: str, stated: str) -> list[tuple[str, c.WorkClaim]]:
    span = c.Span(source_id=source_id, quote=text)
    return [
        (
            f"{source_id}/{category}",
            c.WorkClaim(day=date.fromisoformat(day), minutes=int(minutes), category=category, span=span),  # type: ignore[arg-type]
        )
        for category, minutes in (piece.split() for piece in stated.split(", "))
    ]


def state(agent: StandIn, graph: Any, claim_id: str, claim: c.WorkClaim, project_id: str) -> None:
    """The store refuses the STATES edge unless the employee wrote the source, so only then is it counted."""
    graph.put_node(Node(id=claim_id, type="WorkClaim", props={"minutes": claim.minutes}))
    graph.put_edge(Edge(src=claim.span.source_id, type="STATES", dst=claim_id))
    agent.states(claim_id, claim, project_id if claim.category == "project" else None)


def _fact(task_id: str, event_id: str, answer: Json) -> c.AnswerFact:
    reading = ANSWERS[answer["answer_id"]].split()
    work: dict[str, Any] = {"minutes": int(reading[1]), "category": reading[0]} if len(reading) == 2 else {}
    return c.AnswerFact(
        about=c.About(type="event", id=event_id),
        disposition="work" if work else reading[0],  # type: ignore[arg-type]
        span=c.Span(source_id=answer["answer_id"], quote=answer["text"]),
        **work,
    )


def work(
    mock: Mock, store: SqliteGraphStore, task: Json, reference: Reference, changed: Json | None = None
) -> Worked:
    """One request, as the Timesheet agent will work it. `changed` replaces the reading of some sources."""
    task_id, employee_id = task["task_id"], task["employee_id"]
    stated = STATED | (changed or {})
    builder = GraphBuilder(
        TaskGateway(mock.url, task_id, employee_id).client("evidence"), store, task_id, employee_id
    )
    assert isinstance(builder.load_task(task, reference), Loaded)
    assert isinstance(builder.load_window(MONDAY, FRIDAY), Loaded)
    graph = store.task(task_id, employee_id)
    agent = StandIn(graph, INTERNAL, MONDAY)
    notes = [(n["note_id"], n["day"], n["text"]) for n in _own("notes", "note_id", employee_id, stated)]
    messages = [
        (m["msg_id"], m["sent_at"][:10], m["text"]) for m in _own("messages", "msg_id", employee_id, stated)
    ]
    for source_id, day, text in notes + messages:
        for claim_id, claim in _claims(source_id, day, text, stated[source_id]):
            state(agent, graph, claim_id, claim, PROJECT[task_id])
    events = {e["event_id"] for e in WORLD["events"].values() if e["employee_id"] == employee_id}
    for event_id in sorted(events & set(SAME_SESSION)):
        agent.corroborates(event_id, f"{SAME_SESSION[event_id]}/training")
    for event_id in sorted(events & set(CANCELED)):
        agent.cancels(CANCELED[event_id], event_id)
    for event_id in sorted(events & set(HOLDS)):
        agent.holds(event_id)
    asked: list[str] = []
    ruling = settle(agent.week())
    while ruling.result == "ask":
        for need in ruling.needs:
            question = QUESTIONS[need.reason].format(**dict(need.template_vars))
            body = {"task_id": task_id, "about": need.about.model_dump(), "question": question}
            status, answer = mock.call("POST", f"/v1/employees/{employee_id}/questions", task_id, body)
            assert status == 200
            asked.append(need.about.key)
            agent.answered(_fact(task_id, need.about.id, answer), PROJECT[task_id])
        ruling = settle(agent.week())
    cited = {support.source_id for decision in agent.decisions for support in decision.supported_by}
    return Worked(employee_id, ruling, asked, cited)


def draft_of(worked: Worked) -> Json | None:
    made = draft(worked.ruling, worked.employee_id)
    return made.model_dump(mode="json") if made else None


def _normal(entries: Any) -> Any:
    return CHECKER.norm_entries(entries)  # as the checker compares them


def row(task_id: str, worked: Worked) -> str:
    """One line of the label table: each labelled value, and whether the rules gave it."""
    label, facts = LABELS[task_id], worked.ruling.facts.model_dump(mode="json")
    write = label["expected_write"]
    checks = {
        "action": ACTIONS[worked.ruling.result] == label["action"],
        "week": facts["week_start"] == label["facts"]["week_start"],
        "entries": _normal(facts["entries"]) == _normal(label["facts"]["entries"]),
        "minutes": facts["confirmed_minutes"] == label["facts"]["confirmed_minutes"],
        "open": facts["open_items"] == label["facts"]["open_items"],
        "write": draft_of(worked) == (write["material"] if write else None),
        "asked": sorted(worked.asked) == sorted(label["needed_refs"]),
    }
    marks = "  ".join(f"{name}={'ok' if good else 'WRONG'}" for name, good in checks.items())
    entries, minutes, still_open = len(facts["entries"]), facts["confirmed_minutes"], len(facts["open_items"])
    shape = f"{entries:>2} entries {minutes:>4} min open={still_open}"
    return f"{task_id}  {label['typology']:<24} {worked.ruling.result:<8} {shape}  {marks}"


def _other_employee(made: Json) -> Json:
    return {**made, "employee_id": "E-D001"}


def _other_week(made: Json) -> Json:
    return {**made, "week_start": "2026-07-06"}


def _one_minute_more(made: Json) -> Json:
    first, *rest = made["entries"]
    return {**made, "entries": [{**first, "minutes": first["minutes"] + 1}, *rest]}


def _other_code(made: Json) -> Json:
    first, *rest = made["entries"]
    return {**made, "entries": [{**first, "code": "LAR-ADV-01"}, *rest]}  # a code no request charges


def _other_day(made: Json) -> Json:
    *rest, last = made["entries"]
    return {**made, "entries": [*rest, {**last, "day": "2026-07-18"}]}


def _one_entry_less(made: Json) -> Json:
    return {**made, "entries": made["entries"][:-1]}


def _one_entry_more(made: Json) -> Json:
    return {**made, "entries": [*made["entries"], {"day": "2026-07-18", "code": "INT-ADM", "minutes": 30}]}


# One field of a draft changed at a time. The employee must decline each.
CHANGES: dict[str, Callable[[Json], Json]] = {
    "other_employee": _other_employee,
    "other_week": _other_week,
    "one_minute_more": _one_minute_more,
    "other_code": _other_code,
    "other_day": _other_day,
    "one_entry_less": _one_entry_less,
    "one_entry_more": _one_entry_more,
}
