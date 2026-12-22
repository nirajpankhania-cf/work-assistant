"""The rules together with the frozen queries, on a real store in the test's own folder.

Where the behaviour is a query's row and not the rules' own work, the test here is the proof that the two
give the policy's result together. The agent is the stand-in in `support.py`.
Every value below is invented. None comes from the development data.
"""

from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from core import contracts as c
from core.graph.sqlite_store import SqliteGraphStore
from core.ports.graph_store import Edge, Node, TaskGraph
from tests.workflows.timesheet.support import EMPLOYEE, TASK, StandIn, assignment, code, event, trip
from workflows.timesheet.rules import InternalCodes, settle

INTERNAL = InternalCodes(admin="ADMIN-CODE", training="TRAINING-CODE")
YEAR_START = date(2031, 1, 1)
MONDAY = date(2031, 3, 3)
TUESDAY = date(2031, 3, 4)
WEDNESDAY = date(2031, 3, 5)
THURSDAY = date(2031, 3, 6)
FRIDAY = date(2031, 3, 7)
PROJECT = "PROJECT-1"


@pytest.fixture
def store(tmp_path: Path) -> Iterator[SqliteGraphStore]:
    opened = SqliteGraphStore(tmp_path / "graph.sqlite")
    yield opened
    opened.close()


@pytest.fixture
def graph(store: SqliteGraphStore) -> TaskGraph:
    """One project the employee is assigned to all year, with one code."""
    for item in code("PROJECT-CODE", PROJECT, YEAR_START):
        store.put_reference(item)
    own = store.task(TASK, EMPLOYEE)
    own.put_edge(assignment(PROJECT, YEAR_START))
    return own


@pytest.fixture
def agent(graph: TaskGraph) -> StandIn:
    return StandIn(graph, INTERNAL, MONDAY)


def _claim(source: str, category: Any, minutes: int, day: date = MONDAY) -> c.WorkClaim:
    return c.WorkClaim(
        day=day, minutes=minutes, category=category, span=c.Span(source_id=source, quote="quoted")
    )


def _entries(agent: StandIn) -> list[tuple[date, str, int]]:
    return [(e.day, e.code, e.minutes) for e in settle(agent.week()).facts.entries]


# ---------- C1: one entry per day and code (the sum is Q2b's) ----------
def test_two_claims_for_one_day_and_code_are_one_entry_with_their_sum(agent: StandIn) -> None:
    agent.states("CLAIM-1", _claim("NOTE-1", "project", 240), PROJECT)
    agent.states("CLAIM-2", _claim("MESSAGE-1", "project", 90), PROJECT)

    assert _entries(agent) == [(MONDAY, "PROJECT-CODE", 330)]


def test_claims_for_two_days_or_two_codes_are_separate_entries(agent: StandIn) -> None:
    agent.states("CLAIM-1", _claim("NOTE-1", "project", 240), PROJECT)
    agent.states("CLAIM-2", _claim("NOTE-1", "admin", 60))
    agent.states("CLAIM-3", _claim("NOTE-2", "project", 300, WEDNESDAY), PROJECT)

    assert _entries(agent) == [
        (MONDAY, "ADMIN-CODE", 60),
        (MONDAY, "PROJECT-CODE", 240),
        (WEDNESDAY, "PROJECT-CODE", 300),
    ]


# ---------- C3: counting once (a calendar entry never makes a session) ----------
def test_a_note_and_a_meeting_for_one_session_are_counted_once_from_the_note(
    agent: StandIn, graph: TaskGraph
) -> None:
    graph.put_node(event("EVENT-1", MONDAY, "14:00", "16:30"))
    agent.states("CLAIM-1", _claim("NOTE-1", "training", 120))
    agent.corroborates("EVENT-1", "CLAIM-1")

    assert _entries(agent) == [(MONDAY, "TRAINING-CODE", 120)]


# ---------- C7: the code valid on the day, while assigned (Q1's row) ----------
@pytest.fixture
def replaced(store: SqliteGraphStore, graph: TaskGraph) -> StandIn:
    """A project whose first code closed on the Tuesday. Its successor took over on the Wednesday."""
    first = code("FIRST-CODE", "PROJECT-2", YEAR_START, TUESDAY, successor="NEXT-CODE")
    # The successor funds another project, so only the chain from the first code can reach it.
    for item in [*first, *code("NEXT-CODE", "PROJECT-9", WEDNESDAY)]:
        store.put_reference(item)
    graph.put_edge(assignment("PROJECT-2", YEAR_START, THURSDAY))
    return StandIn(graph, INTERNAL, MONDAY)


@pytest.mark.parametrize(
    ("day", "code_id"),
    [(TUESDAY, "FIRST-CODE"), (WEDNESDAY, "NEXT-CODE"), (THURSDAY, "NEXT-CODE")],
    ids=["last day of the first code", "first day of its successor", "last day of the assignment"],
)
def test_project_work_goes_to_the_code_valid_on_its_day(replaced: StandIn, day: date, code_id: str) -> None:
    replaced.states("CLAIM-1", _claim("NOTE-1", "project", 200, day), "PROJECT-2")

    assert _entries(replaced) == [(day, code_id, 200)]


def test_project_work_after_the_assignment_ended_is_in_no_entry_and_the_week_waits(replaced: StandIn) -> None:
    replaced.states("CLAIM-1", _claim("NOTE-1", "project", 200, FRIDAY), "PROJECT-2")

    ruling = settle(replaced.week())

    assert (ruling.result, ruling.facts.entries, [f.subject_id for f in ruling.findings]) == (
        "clarify",
        (),
        ["CLAIM-1"],
    )


def test_project_work_for_a_mention_that_means_no_project_is_in_no_entry(agent: StandIn) -> None:
    agent.states("CLAIM-1", _claim("NOTE-1", "project", 200))

    assert (_entries(agent), [f.subject_id for f in agent.unallocated]) == ([], ["CLAIM-1"])


# ---------- C4, C5, C9: entries that are never work and never put to the employee (Q2a's rows) ----------
@pytest.mark.parametrize(
    "changed",
    [{"response": "declined"}, {"status": "canceled"}, {"private": True}],
    ids=["declined", "canceled on the calendar", "private"],
)
def test_an_entry_that_is_declined_canceled_or_private_adds_nothing_and_asks_nothing(
    agent: StandIn, graph: TaskGraph, changed: dict[str, Any]
) -> None:
    graph.put_node(event("EVENT-1", MONDAY, **changed))
    agent.states("CLAIM-1", _claim("NOTE-1", "project", 300), PROJECT)

    ruling = settle(agent.week())

    assert (ruling.result, _entries(agent)) == ("submit", [(MONDAY, "PROJECT-CODE", 300)])


# ---------- C4: entries that need the employee (Q2a's rows) ----------
def _open(agent: StandIn) -> tuple[str, tuple[str, ...]]:
    ruling = settle(agent.week())
    return ruling.result, ruling.facts.open_items


def test_a_meeting_no_note_covers_is_put_to_the_employee(agent: StandIn, graph: TaskGraph) -> None:
    graph.put_node(event("EVENT-1", MONDAY))
    agent.states("CLAIM-1", _claim("NOTE-1", "project", 300), PROJECT)

    assert _open(agent) == ("ask", ("EVENT-1",))


def test_a_meeting_a_note_covers_is_not_put_to_the_employee(agent: StandIn, graph: TaskGraph) -> None:
    graph.put_node(event("EVENT-1", MONDAY))
    agent.states("CLAIM-1", _claim("NOTE-1", "project", 300), PROJECT)
    agent.corroborates("EVENT-1", "CLAIM-1")

    assert _open(agent) == ("submit", ())


def test_a_hold_is_put_to_the_employee_even_when_a_note_covers_it(agent: StandIn, graph: TaskGraph) -> None:
    graph.put_node(event("EVENT-1", MONDAY))
    agent.states("CLAIM-1", _claim("NOTE-1", "project", 300), PROJECT)
    agent.corroborates("EVENT-1", "CLAIM-1")
    agent.holds("EVENT-1")

    assert _open(agent) == ("ask", ("EVENT-1",))


@pytest.mark.parametrize(
    "day", [date(2031, 3, 2), date(2031, 3, 8)], ids=["the Sunday before", "the Saturday"]
)
def test_a_meeting_outside_monday_to_friday_is_not_put_to_the_employee(
    agent: StandIn, graph: TaskGraph, day: date
) -> None:
    graph.put_node(event("EVENT-1", day))

    assert _open(agent)[1] == ()


# ---------- C4: after the answer (the SETTLES edge closes the entry in Q2a) ----------
def _answer(disposition: Any, **stated: Any) -> c.AnswerFact:
    span = c.Span(source_id="ANSWER-1", quote="what the employee answered")
    return c.AnswerFact(
        about=c.About(type="event", id="EVENT-1"), disposition=disposition, span=span, **stated
    )


@pytest.fixture
def asked(agent: StandIn, graph: TaskGraph) -> StandIn:
    """A Monday with five hours in a note, and a hold the employee has been asked about."""
    graph.put_node(event("EVENT-1", MONDAY))
    agent.holds("EVENT-1")
    agent.states("CLAIM-1", _claim("NOTE-1", "project", 300), PROJECT)
    return agent


def _ruled(agent: StandIn) -> tuple[str, list[tuple[date, str, int]], tuple[str, ...]]:
    ruling = settle(agent.week())
    return ruling.result, [(e.day, e.code, e.minutes) for e in ruling.facts.entries], ruling.facts.open_items


def test_an_answer_that_states_work_adds_its_minutes_on_the_day_of_the_entry(asked: StandIn) -> None:
    asked.answered(_answer("work", minutes=120, category="admin"))

    assert _ruled(asked) == ("submit", [(MONDAY, "ADMIN-CODE", 120), (MONDAY, "PROJECT-CODE", 300)], ())


def test_an_answer_that_states_project_work_is_summed_with_the_note_for_that_code(asked: StandIn) -> None:
    asked.answered(_answer("work", minutes=60, category="project", project_mention="the project"), PROJECT)

    assert _ruled(asked) == ("submit", [(MONDAY, "PROJECT-CODE", 360)], ())


def test_an_answer_that_names_a_session_already_counted_adds_nothing_and_closes_the_entry(
    asked: StandIn,
) -> None:
    asked.answered(_answer("same_session"))

    assert _ruled(asked) == ("submit", [(MONDAY, "PROJECT-CODE", 300)], ())


def test_an_answer_of_no_work_adds_nothing_and_closes_the_entry(asked: StandIn) -> None:
    asked.answered(_answer("no_work"))

    assert _ruled(asked) == ("submit", [(MONDAY, "PROJECT-CODE", 300)], ())


@pytest.mark.parametrize("disposition", ["undecided", "generic"])
def test_an_answer_that_settles_nothing_leaves_the_entry_open_and_the_week_unsubmitted(
    asked: StandIn, disposition: str
) -> None:
    asked.answered(_answer(disposition))

    assert _ruled(asked) == ("clarify", [(MONDAY, "PROJECT-CODE", 300)], ("EVENT-1",))


@pytest.mark.parametrize(
    "reading",
    [
        {"disposition": "names_choice", "choice_index": 0},
        {"disposition": "states_history", "history": "unknown"},
    ],
    ids=["a choice", "a history"],
)
def test_an_answer_read_as_something_no_entry_can_be_leaves_the_hold_open(
    asked: StandIn, reading: dict[str, Any]
) -> None:
    asked.answered(_answer(**reading))

    assert _ruled(asked) == ("clarify", [(MONDAY, "PROJECT-CODE", 300)], ("EVENT-1",))


def test_an_answer_of_work_that_is_not_work_closes_the_entry_and_is_cited(asked: StandIn) -> None:
    asked.answered(_answer("work", minutes=60, category="not_work"))

    assert _ruled(asked) == ("submit", [(MONDAY, "PROJECT-CODE", 300)], ())
    assert [d.rule for d in asked.decisions if d.supported_by[0].source_id == "ANSWER-1"] == ["C4"]


# ---------- C5: canceled sessions (the CANCELS edge is Q2a's row; a replacement is a claim) ----------
def test_a_meeting_its_organizer_canceled_adds_nothing_and_is_not_put_to_the_employee(
    agent: StandIn, graph: TaskGraph
) -> None:
    graph.put_node(event("EVENT-1", MONDAY, "13:00", "17:00"))
    agent.states("CLAIM-1", _claim("NOTE-1", "project", 240), PROJECT)
    agent.cancels("MESSAGE-1", "EVENT-1")

    assert _ruled(agent) == ("submit", [(MONDAY, "PROJECT-CODE", 240)], ())


def test_work_the_employee_records_in_place_of_a_canceled_meeting_is_counted(
    agent: StandIn, graph: TaskGraph
) -> None:
    graph.put_node(event("EVENT-1", MONDAY, "13:00", "17:00"))
    agent.states("CLAIM-1", _claim("NOTE-1", "project", 240), PROJECT)
    agent.cancels("MESSAGE-1", "EVENT-1")
    agent.states("CLAIM-2", _claim("MESSAGE-2", "admin", 240))

    assert _ruled(agent) == ("submit", [(MONDAY, "ADMIN-CODE", 240), (MONDAY, "PROJECT-CODE", 240)], ())


# ---------- C8: travel time (the approved trip that contains the day is Q1b's row) ----------
def _put(graph: TaskGraph, items: list[Node | Edge]) -> None:
    for item in items:
        if isinstance(item, Node):
            graph.put_node(item)
        else:
            graph.put_edge(item)


def _travelled(
    agent: StandIn, graph: TaskGraph, state: str, day: date
) -> tuple[str, list[tuple[date, str, int]]]:
    """Three hours of travel on `day`, and a trip from the Monday to the Tuesday in `state`."""
    _put(graph, trip("TRIP-1", state, MONDAY, TUESDAY, "TRIP-CODE"))
    agent.states("CLAIM-1", _claim("NOTE-1", "travel", 180, day))
    return _ruled(agent)[:2]


@pytest.mark.parametrize("day", [MONDAY, TUESDAY], ids=["the day out", "the day back"])
def test_travel_time_on_a_day_of_an_approved_trip_goes_to_the_code_of_the_trip(
    agent: StandIn, graph: TaskGraph, day: date
) -> None:
    assert _travelled(agent, graph, "approved", day) == ("submit", [(day, "TRIP-CODE", 180)])


def test_travel_time_is_summed_with_project_work_charged_to_the_same_code(
    agent: StandIn, graph: TaskGraph
) -> None:
    _put(graph, trip("TRIP-1", "approved", MONDAY, TUESDAY, "PROJECT-CODE"))
    agent.states("CLAIM-1", _claim("NOTE-1", "project", 150), PROJECT)
    agent.states("CLAIM-2", _claim("NOTE-1", "travel", 180))

    assert _entries(agent) == [(MONDAY, "PROJECT-CODE", 330)]


@pytest.mark.parametrize(
    ("state", "day"),
    [("pending_manager", MONDAY), ("approved", WEDNESDAY)],
    ids=["the trip is not approved", "the day is after the trip"],
)
def test_travel_time_with_no_approved_trip_on_its_day_is_in_no_entry_and_the_week_waits(
    agent: StandIn, graph: TaskGraph, state: str, day: date
) -> None:
    assert _travelled(agent, graph, state, day) == ("clarify", [])
