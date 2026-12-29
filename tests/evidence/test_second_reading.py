"""M11: the larger reader reads a source again when code cannot find a stated amount in its quote (§2.2)."""

from typing import Any

import pytest

from core.agents.evidence import Unread, read_answer
from core.contracts import About, Shape
from core.llm.instructions import instructions
from core.llm.readings import AnswerReading, AnswerReadings, WorkReading, WorkReadings
from core.ports.model import ModelFailure
from core.records import Answer
from tests.evidence.world import EMPLOYEE, TASK, ScriptedModel, Week, World, event, note

TEXT = "Harbour survey 3h, and as long again on filing. Then 45 min of rope training."


def _piece(quote: str, minutes: int, category: Any, **more: Any) -> WorkReading:
    known: dict[str, Any] = {"project_mention": None, "destination_mention": None, "another_day": False}
    return WorkReading(quote=quote, minutes=minutes, category=category, **{**known, **more})


SURVEY = _piece("Harbour survey 3h", 180, "project", project_mention="Harbour survey")
FILING = _piece("as long again on filing", 180, "admin")
TRAINING = _piece("45 min of rope training", 45, "training")
FIRST = WorkReadings(claims=(SURVEY, FILING, TRAINING))
ONE_NOTE = Week(notes=[note("N-1", "2031-03-04", TEXT)])
REFUSED = (Unread(call_id="M2", source_id="N-1", reason="minutes_disagree"),)


def _changed(piece: WorkReading, **values: Any) -> WorkReading:
    return piece.model_copy(update=values)


# ---------- a note ----------
def test_second_reading_that_agrees_keeps_the_amount_that_code_could_not_find(world: World) -> None:
    result = world.read_week(ONE_NOTE, ScriptedModel(FIRST, FIRST))

    assert (result.claim_ids, result.unread) == (("claim:N-1:0", "claim:N-1:1", "claim:N-1:2"), ())


def test_second_reading_may_quote_other_words_for_the_same_work(world: World) -> None:
    second = WorkReadings(claims=(SURVEY, _changed(FILING, quote="on filing"), TRAINING))

    assert world.read_week(ONE_NOTE, ScriptedModel(FIRST, second)).unread == ()


def test_second_reading_is_the_same_text_put_to_the_larger_reader_once(world: World) -> None:
    unclear = _changed(TRAINING, minutes=50)
    model = ScriptedModel(WorkReadings(claims=(SURVEY, FILING, unclear)), FIRST)

    world.read_week(ONE_NOTE, model)

    first, second = model.calls
    assert (second.call_id, second.role, second.input) == ("M11", "reader.large", first.input)


def test_amounts_that_code_finds_need_no_second_reading(world: World) -> None:
    model = ScriptedModel(WorkReadings(claims=(SURVEY, TRAINING)))

    world.read_week(ONE_NOTE, model)

    assert [call.call_id for call in model.calls] == ["M2"]


@pytest.mark.parametrize(
    "second",
    [
        WorkReadings(claims=(SURVEY, _changed(FILING, minutes=120), TRAINING)),
        WorkReadings(claims=(SURVEY, _changed(FILING, category="project"), TRAINING)),
        WorkReadings(claims=(SURVEY, _changed(FILING, another_day=True), TRAINING)),
        WorkReadings(claims=(SURVEY, TRAINING)),
        WorkReadings(claims=(SURVEY, FILING, TRAINING, _piece("45 min", 45, "admin"))),
        WorkReadings(claims=(SURVEY, _changed(FILING, quote="as long again on the filing"), TRAINING)),
        ModelFailure("M11", "timeout"),
    ],
    ids=[
        "amount",
        "category",
        "day",
        "a piece fewer",
        "a piece more",
        "a quote not in the text",
        "no reading",
    ],
)
def test_second_reading_that_differs_anywhere_leaves_the_amount_unread(
    world: World, second: Shape | ModelFailure
) -> None:
    result = world.read_week(ONE_NOTE, ScriptedModel(FIRST, second))

    assert (result.claim_ids, result.unread) == (("claim:N-1:0", "claim:N-1:2"), REFUSED)


def test_second_reading_with_words_that_are_not_in_the_text_does_not_agree(world: World) -> None:
    alone = _piece("Survey most of the morning", 120, "admin")
    week = Week(notes=[note("N-1", "2031-03-04", "Survey most of the morning.")])
    second = _changed(alone, quote="Survey for most of the morning")

    model = ScriptedModel(WorkReadings(claims=(alone,)), WorkReadings(claims=(second,)))

    assert world.read_week(week, model).claim_ids == ()


def test_second_reading_with_two_amounts_the_other_way_round_does_not_agree(world: World) -> None:
    text = "Survey most of the morning, filing the rest."
    survey, filing = _piece("Survey most", 120, "admin"), _piece("filing the rest", 60, "admin")
    swapped = WorkReadings(claims=(_changed(survey, minutes=60), _changed(filing, minutes=120)))
    week = Week(notes=[note("N-1", "2031-03-04", text)])

    result = world.read_week(week, ScriptedModel(WorkReadings(claims=(survey, filing)), swapped))

    assert result.claim_ids == ()


SPLIT = "Pier audit at the yard for a morning and for an afternoon. Invoices till I left."
MORNING = _piece("Pier audit at the yard for a morning", 200, "project", project_mention="Pier audit")
AFTERNOON = _piece("for an afternoon", 160, "project", project_mention="Pier audit")
WHOLE_DAY = _piece("Pier audit at the yard for a morning and for an afternoon", 360, "project")
INVOICES = _piece("Invoices till I left", 70, "admin")
SPLIT_NOTE = Week(notes=[note("N-1", "2031-03-04", SPLIT)])


@pytest.mark.parametrize(
    ("first", "second"),
    [((MORNING, AFTERNOON), (WHOLE_DAY,)), ((WHOLE_DAY,), (MORNING, AFTERNOON))],
    ids=["the second reader joins them", "the first reader joins them"],
)
def test_second_reading_that_groups_one_piece_of_work_another_way_agrees(
    world: World, first: tuple[WorkReading, ...], second: tuple[WorkReading, ...]
) -> None:
    model = ScriptedModel(WorkReadings(claims=(*first, INVOICES)), WorkReadings(claims=(*second, INVOICES)))

    assert world.read_week(SPLIT_NOTE, model).unread == ()


@pytest.mark.parametrize(
    "afternoon",
    [
        _changed(AFTERNOON, minutes=170),
        _changed(AFTERNOON, category="training"),
        _changed(AFTERNOON, another_day=True),
        _changed(AFTERNOON, project_mention="Ferry slip"),
        _changed(AFTERNOON, quote="Invoices"),
    ],
    ids=["another sum", "another kind", "another day", "two projects", "a part from elsewhere"],
)
def test_second_reading_that_joins_what_is_not_one_piece_of_work_does_not_agree(
    world: World, afternoon: WorkReading
) -> None:
    model = ScriptedModel(WorkReadings(claims=(MORNING, afternoon)), WorkReadings(claims=(WHOLE_DAY,)))

    assert world.read_week(SPLIT_NOTE, model).claim_ids == ()


def test_second_reading_never_saves_a_quote_that_is_not_in_the_source(world: World) -> None:
    invented = _changed(SURVEY, quote="Harbour survey 4h", minutes=240)
    model = ScriptedModel(WorkReadings(claims=(invented,)))

    result = world.read_week(ONE_NOTE, model)

    assert ([call.call_id for call in model.calls], result.claim_ids) == (["M2"], ())


def test_second_reading_is_kept_and_not_asked_for_again_after_a_restart(world: World) -> None:
    once = world.read_week(ONE_NOTE, ScriptedModel(FIRST, FIRST))
    again = ScriptedModel()

    assert (world.read_week(ONE_NOTE, again), again.calls) == (once, [])


def test_a_clock_range_around_a_break_needs_no_second_reading(world: World) -> None:
    before = _piece("Pier audit from 8 to 11:30", 210, "project", project_mention="Pier audit")
    week = Week(notes=[note("N-1", "2031-03-04", "Pier audit from 8 to 11:30 and 12 to 3")])
    model = ScriptedModel(WorkReadings(claims=(before, _changed(before, quote="12 to 3", minutes=180))))

    result = world.read_week(week, model)

    assert ([call.call_id for call in model.calls], len(result.claim_ids)) == (["M2"], 2)


def test_a_clock_range_quoted_without_its_break_is_put_to_the_second_reader(world: World) -> None:
    whole = _piece("Pier audit 8:00-16:00", 480, "project", project_mention="Pier audit")
    week = Week(notes=[note("N-1", "2031-03-04", "Pier audit 8:00-16:00 with an hour for lunch")])
    second = WorkReadings(claims=(_changed(whole, minutes=420),))

    result = world.read_week(week, ScriptedModel(WorkReadings(claims=(whole,)), second))

    assert (result.claim_ids, result.unread) == ((), REFUSED)


# ---------- an answer ----------
ANSWER = Answer(answer_id="ANS-1", text="The same as Monday's on the pier audit, so all morning.")
PIER = AnswerReading(
    disposition="work",
    minutes=180,
    category="project",
    project_mention="pier audit",
    quote="The same as Monday's on the pier audit",
)


def _answered(
    world: World, second: Shape | ModelFailure, first: AnswerReading = PIER, answer: Answer = ANSWER
) -> Any:
    world.read_week(Week(events=[event("EV-1", "2031-03-05", "sam.okoro@client.example")]), ScriptedModel())
    return read_answer(
        graph=world.store.task(TASK, EMPLOYEE),
        models=ScriptedModel(AnswerReadings(facts=(first,)), second),
        answer=answer,
        about=About(type="event", id="EV-1"),
    )


def test_second_reading_of_an_answer_that_agrees_keeps_its_work(world: World) -> None:
    result = _answered(world, AnswerReadings(facts=(PIER,)))

    assert (result.claim_ids, result.unread) == (("claim:ANS-1:EV-1:0",), ())


@pytest.mark.parametrize(
    "second",
    [
        AnswerReadings(facts=(PIER.model_copy(update={"minutes": 120}),)),
        AnswerReadings(
            facts=(PIER.model_copy(update={"disposition": "undecided", "minutes": None, "category": None}),)
        ),
        ModelFailure("M11", "timeout"),
    ],
    ids=["amount", "disposition", "no reading"],
)
def test_second_reading_of_an_answer_that_differs_leaves_it_unread(
    world: World, second: Shape | ModelFailure
) -> None:
    result = _answered(world, second)

    assert (result.claim_ids, result.unread) == (
        (),
        (Unread(call_id="M4", source_id="ANS-1", reason="minutes_disagree"),),
    )


def test_a_clock_range_in_an_answer_quoted_without_its_break_is_put_to_the_second_reader(
    world: World,
) -> None:
    answer = Answer(answer_id="ANS-1", text="Pier audit 8:00-16:00 minus lunch")
    whole = PIER.model_copy(update={"quote": "Pier audit 8:00-16:00", "minutes": 480})
    second = AnswerReadings(facts=(whole.model_copy(update={"minutes": 420}),))

    assert _answered(world, second, whole, answer).claim_ids == ()


# ---------- the prompts ----------
def test_second_reader_of_an_answer_has_the_same_instructions_as_the_first() -> None:
    told = instructions()

    assert told["M11", "m11-answer-1"] == told["M4", "m4-1"]


def test_second_reader_of_a_note_is_also_told_about_an_amount_without_its_unit() -> None:
    told = instructions()

    first, second = told["M2", "m2-1"], told["M11", "m11-work-2"]

    assert second.startswith(first) and "leaves out its unit" in second.removeprefix(first)
