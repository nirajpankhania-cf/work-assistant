"""The Evidence agent on one answer (M4): what Q2a then reads for the entry the question was about."""

import json

import pytest

from core.agents.evidence import AnswerEvidence, Unread, read_answer
from core.contracts import About, AnswerFact, Span
from core.llm.readings import AnswerReading, AnswerReadings
from core.ports.graph_store import OpenEntries, TaskGraph
from core.ports.model import ModelFailure
from core.records import Answer
from tests.evidence.world import EMPLOYEE, MONDAY, TASK, ScriptedModel, Week, World, event

ABOUT = About(type="event", id="EV-1")
A_WEEK_WITH_ONE_OPEN_ENTRY = Week(events=[event("EV-1", "2031-03-05", "sam.okoro@client.example")])


def _answer(text: str) -> Answer:
    return Answer(answer_id="ANS-1", text=text)


def _says(disposition: str, quote: str) -> AnswerReadings:
    fact = {"disposition": disposition, "minutes": None, "category": None, "project_mention": None}
    return AnswerReadings(facts=(AnswerReading.model_validate({**fact, "quote": quote}),))


def _graph_with_the_open_entry(world: World) -> TaskGraph:
    world.read_week(A_WEEK_WITH_ONE_OPEN_ENTRY, ScriptedModel())
    return world.store.task(TASK, EMPLOYEE)


def _open_entries(graph: TaskGraph) -> list[str]:
    return [row.event_id for row in graph.query(OpenEntries(week_start=MONDAY))]


# ---------- what Q2a reads after an answer ----------


def test_open_entry_before_any_answer_is_listed_by_q2a(world: World) -> None:
    # A check of the fixture: this is the entry the answers below close or leave open.
    assert _open_entries(_graph_with_the_open_entry(world)) == ["EV-1"]


@pytest.mark.parametrize(
    ("disposition", "text"),
    [("same_session", "It is in my notes already."), ("no_work", "I did not go.")],
    ids=["same_session", "no_work"],
)
def test_read_answer_that_settles_the_entry_closes_it_for_q2a(
    world: World, disposition: str, text: str
) -> None:
    graph = _graph_with_the_open_entry(world)

    read_answer(
        graph=graph, models=ScriptedModel(_says(disposition, text)), answer=_answer(text), about=ABOUT
    )

    assert _open_entries(graph) == []


@pytest.mark.parametrize(
    ("disposition", "text"),
    [("undecided", "Let me check my diary."), ("generic", "Thanks.")],
    ids=["undecided", "generic"],
)
def test_read_answer_that_settles_nothing_leaves_the_entry_open_for_q2a(
    world: World, disposition: str, text: str
) -> None:
    graph = _graph_with_the_open_entry(world)

    read_answer(
        graph=graph, models=ScriptedModel(_says(disposition, text)), answer=_answer(text), about=ABOUT
    )

    assert (_open_entries(graph), world.edges("SETTLES")) == (
        ["EV-1"],
        [("ANS-1", "EV-1", json.dumps({"disposition": disposition}, separators=(",", ":")))],
    )


WORK_TEXT = "An hour on the pier audit pack. It is not in my notes."
PIER_HOUR = AnswerReading(
    disposition="work",
    minutes=60,
    category="project",
    project_mention="pier audit",
    quote="An hour on the pier audit pack",
)


def test_read_answer_stating_work_stores_a_work_claim_on_the_day_of_the_entry(world: World) -> None:
    graph = _graph_with_the_open_entry(world)

    read_answer(
        graph=graph,
        models=ScriptedModel(AnswerReadings(facts=(PIER_HOUR,))),
        answer=_answer(WORK_TEXT),
        about=ABOUT,
    )

    assert [(node_id, json.loads(props)) for node_id, props in world.nodes("WorkClaim")] == [
        (
            "claim:ANS-1:EV-1:0",
            {
                "day": "2031-03-05",
                "minutes": 60,
                "category": "project",
                "project_mention": "pier audit",
                "destination_mention": None,
                "span": {"source_id": "ANS-1", "quote": "An hour on the pier audit pack"},
            },
        )
    ]


def _read(
    world: World, text: str, *facts: AnswerReading, about: About = ABOUT
) -> tuple[TaskGraph, AnswerEvidence]:
    graph = _graph_with_the_open_entry(world)
    model = ScriptedModel(AnswerReadings(facts=facts))
    return graph, read_answer(graph=graph, models=model, answer=_answer(text), about=about)


def test_read_answer_stating_work_closes_the_entry_and_links_the_claim_to_the_answer(world: World) -> None:
    graph, _ = _read(world, WORK_TEXT, PIER_HOUR)

    assert (_open_entries(graph), world.edges("STATES")) == (
        [],
        [("ANS-1", "claim:ANS-1:EV-1:0", '{"quote":"An hour on the pier audit pack"}')],
    )


def test_read_answer_whose_quote_is_not_in_the_answer_stores_nothing_and_is_named(world: World) -> None:
    _, result = _read(world, WORK_TEXT, PIER_HOUR.model_copy(update={"quote": "Two hours on the pier audit"}))

    assert (world.nodes("WorkClaim"), world.edges("SETTLES"), result.unread) == (
        [],
        [],
        (Unread(call_id="M4", source_id="ANS-1", reason="quote_not_in_source"),),
    )


def test_read_answer_whose_minutes_disagree_with_its_quote_stores_nothing_and_is_named(world: World) -> None:
    graph = _graph_with_the_open_entry(world)
    misread = PIER_HOUR.model_copy(update={"minutes": 120})
    model = ScriptedModel(AnswerReadings(facts=(misread,)), AnswerReadings(facts=(PIER_HOUR,)))

    result = read_answer(graph=graph, models=model, answer=_answer(WORK_TEXT), about=ABOUT)

    assert (world.nodes("WorkClaim"), world.edges("SETTLES"), result.unread) == (
        [],
        [],
        (Unread(call_id="M4", source_id="ANS-1", reason="minutes_disagree"),),
    )


def test_read_answer_work_with_no_minutes_stores_nothing_and_is_named(world: World) -> None:
    _, result = _read(world, WORK_TEXT, PIER_HOUR.model_copy(update={"minutes": None}))

    assert (world.nodes("WorkClaim"), world.edges("SETTLES"), result.unread) == (
        [],
        [],
        (Unread(call_id="M4", source_id="ANS-1", reason="contradicts_itself"),),
    )


MIXED_TEXT = "I did not go. Actually let me check."


def test_read_answer_that_says_two_different_things_leaves_the_entry_open(world: World) -> None:
    said = (*_says("no_work", "I did not go").facts, *_says("undecided", "let me check").facts)

    graph, result = _read(world, MIXED_TEXT, *said)

    assert (_open_entries(graph), result.disposition) == (["EV-1"], "undecided")


def test_read_answer_about_the_request_stores_no_settles_edge(world: World) -> None:
    about_the_request = About(type="task", id=TASK)

    _, result = _read(
        world, "Let me check.", *_says("undecided", "Let me check").facts, about=about_the_request
    )

    assert (world.edges("SETTLES"), result.disposition) == ([], "undecided")


def test_read_answer_model_failure_stores_no_fact_and_is_named(world: World) -> None:
    graph = _graph_with_the_open_entry(world)
    model = ScriptedModel(ModelFailure("M4", "timeout"))

    result = read_answer(graph=graph, models=model, answer=_answer(WORK_TEXT), about=ABOUT)

    assert (world.nodes("WorkClaim"), world.edges("SETTLES"), result.unread) == (
        [],
        [],
        (Unread(call_id="M4", source_id="ANS-1", reason="model_failure"),),
    )


def test_read_answer_stating_two_pieces_of_work_stores_two_claims(world: World) -> None:
    text = "An hour on the pier audit pack and then 30 min of filing."
    filing = AnswerReading(
        disposition="work", minutes=30, category="admin", project_mention=None, quote="30 min of filing"
    )

    _, result = _read(world, text, PIER_HOUR, filing)

    assert (result.claim_ids, result.disposition) == (("claim:ANS-1:EV-1:0", "claim:ANS-1:EV-1:1"), "work")


def test_read_answer_reader_is_given_the_answer_and_the_slot_and_never_the_title(world: World) -> None:
    graph = _graph_with_the_open_entry(world)
    model = ScriptedModel(AnswerReadings(facts=()))

    read_answer(graph=graph, models=model, answer=_answer("Thanks."), about=ABOUT)

    assert [call.input for call in model.calls] == [
        "<about>a calendar entry on 2031-03-05 (Wednesday), 13:00-15:00</about>\n<answer>\nThanks.\n</answer>"
    ]


def test_read_answer_stores_the_answer_as_the_employees_own(world: World) -> None:
    _read(world, "Thanks.")

    assert [json.loads(props) for _, props in world.nodes("Answer")] == [
        {"answer_id": "ANS-1", "text": "Thanks.", "author_role": "employee"}
    ]


def test_read_answer_keeps_the_text_that_a_citation_quotes(world: World) -> None:
    graph, _ = _read(world, "Thanks.")

    assert graph.node("ANS-1").raw == "Thanks."


def test_read_answer_result_gives_each_fact_with_its_span(world: World) -> None:
    _, result = _read(world, "I did not go.", *_says("no_work", "I did not go").facts)

    assert result.facts == (
        AnswerFact(about=ABOUT, disposition="no_work", span=Span(source_id="ANS-1", quote="I did not go")),
    )


def test_read_answer_again_asks_no_reader_and_gives_the_same(world: World) -> None:
    graph, once = _read(world, WORK_TEXT, PIER_HOUR)

    again = read_answer(graph=graph, models=ScriptedModel(), answer=_answer(WORK_TEXT), about=ABOUT)

    assert again == once


def test_read_answer_twice_leaves_the_same_graph(world: World) -> None:
    graph, _ = _read(world, WORK_TEXT, PIER_HOUR)
    once = world.everything()

    read_answer(
        graph=graph,
        models=ScriptedModel(AnswerReadings(facts=(PIER_HOUR,))),
        answer=_answer(WORK_TEXT),
        about=ABOUT,
    )

    assert world.everything() == once
