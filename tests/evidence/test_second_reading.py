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
WHOLE_DAY = _changed(MORNING, quote="Pier audit at the yard for a morning and for an afternoon", minutes=360)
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


@pytest.mark.parametrize("project", ["Ferry slip", None], ids=["another", "none"])
def test_second_reading_that_joins_two_pieces_under_another_project_does_not_agree(
    world: World, project: str | None
) -> None:
    whole = _changed(WHOLE_DAY, project_mention=project)
    model = ScriptedModel(WorkReadings(claims=(MORNING, AFTERNOON)), WorkReadings(claims=(whole,)))

    assert world.read_week(SPLIT_NOTE, model).claim_ids == ()


def test_second_reading_that_joins_two_projects_under_both_names_does_not_agree(world: World) -> None:
    ferry = _changed(AFTERNOON, project_mention="Ferry slip")
    both = _changed(WHOLE_DAY, project_mention="Pier audit and Ferry slip")
    model = ScriptedModel(WorkReadings(claims=(MORNING, ferry)), WorkReadings(claims=(both,)))

    assert world.read_week(SPLIT_NOTE, model).claim_ids == ()


OVERLAPPING = _changed(AFTERNOON, quote="a morning and for an afternoon")


@pytest.mark.parametrize(
    ("first", "second"),
    [((MORNING, OVERLAPPING), (WHOLE_DAY,)), ((WHOLE_DAY,), (MORNING, OVERLAPPING))],
    ids=["the second reader joins them", "the first reader joins them"],
)
def test_second_reading_that_joins_two_pieces_whose_quotes_overlap_does_not_agree(
    world: World, first: tuple[WorkReading, ...], second: tuple[WorkReading, ...]
) -> None:
    model = ScriptedModel(WorkReadings(claims=first), WorkReadings(claims=second))

    assert world.read_week(SPLIT_NOTE, model).claim_ids == ()


def test_second_reading_that_joins_a_piece_quoted_from_before_the_whole_does_not_agree(world: World) -> None:
    before = _changed(MORNING, quote="Pier audit at the yard")
    whole = _changed(WHOLE_DAY, quote="for a morning and for an afternoon")
    model = ScriptedModel(WorkReadings(claims=(before, AFTERNOON)), WorkReadings(claims=(whole,)))

    assert world.read_week(SPLIT_NOTE, model).claim_ids == ()


def test_second_reading_that_joins_a_piece_with_no_amount_does_not_agree(world: World) -> None:
    morning, nothing = _changed(MORNING, minutes=360), _changed(AFTERNOON, minutes=0)
    model = ScriptedModel(WorkReadings(claims=(morning, nothing)), WorkReadings(claims=(WHOLE_DAY,)))

    assert world.read_week(SPLIT_NOTE, model).claim_ids == ()


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ((MORNING, AFTERNOON, WHOLE_DAY), (WHOLE_DAY,)),
        ((WHOLE_DAY,), (MORNING, AFTERNOON, WHOLE_DAY)),
        ((MORNING, AFTERNOON), (WHOLE_DAY, WHOLE_DAY)),
        ((WHOLE_DAY, WHOLE_DAY), (MORNING, AFTERNOON)),
    ],
    ids=["by the first", "by the second", "as two wholes by the second", "as two wholes by the first"],
)
def test_second_reading_does_not_agree_when_one_reader_counts_work_twice(
    world: World, first: tuple[WorkReading, ...], second: tuple[WorkReading, ...]
) -> None:
    model = ScriptedModel(WorkReadings(claims=first), WorkReadings(claims=second))

    assert world.read_week(SPLIT_NOTE, model).claim_ids == ()


@pytest.mark.parametrize("project", ["Ferry slip", "Pier"], ids=["another", "a shorter name"])
def test_second_reading_that_joins_does_not_agree_when_another_piece_changes_its_project(
    world: World, project: str
) -> None:
    visit = _changed(INVOICES, category="project", project_mention="Pier audit")
    first = WorkReadings(claims=(MORNING, AFTERNOON, visit))
    second = WorkReadings(claims=(WHOLE_DAY, _changed(visit, project_mention=project)))

    assert world.read_week(SPLIT_NOTE, ScriptedModel(first, second)).claim_ids == ()


@pytest.mark.xfail(strict=True, reason="D-75: as on main, work grouped alike is not compared by project")
def test_second_reading_of_one_piece_on_another_project_does_not_agree(world: World) -> None:
    second = WorkReadings(claims=(_changed(MORNING, project_mention="Ferry slip"),))

    assert world.read_week(SPLIT_NOTE, ScriptedModel(WorkReadings(claims=(MORNING,)), second)).claim_ids == ()


def test_second_reading_that_lists_the_same_work_in_another_order_agrees(world: World) -> None:
    second = WorkReadings(claims=(TRAINING, FILING, SURVEY))

    assert world.read_week(ONE_NOTE, ScriptedModel(FIRST, second)).unread == ()


def test_second_reading_that_reads_work_alike_agrees_when_two_quotes_start_at_one_place(
    world: World,
) -> None:
    visit = _piece("Pier audit", 60, "project")
    paperwork = _piece("Pier audit then the invoices", 90, "admin")
    week = Week(notes=[note("N-1", "2031-03-04", "Pier audit then the invoices, for most of the day.")])
    first = WorkReadings(claims=(visit, paperwork))
    second = WorkReadings(claims=(_changed(visit, quote="Pier audit then"), paperwork))

    assert world.read_week(week, ScriptedModel(first, second)).unread == ()


def test_second_reading_that_swaps_the_amounts_of_two_quotes_starting_at_one_place_does_not_agree(
    world: World,
) -> None:
    visit = _piece("Pier audit", 60, "project")
    longer = _piece("Pier audit then the drawings", 90, "project")
    week = Week(notes=[note("N-1", "2031-03-04", "Pier audit then the drawings, for most of the day.")])
    swapped = WorkReadings(claims=(_changed(visit, minutes=90), _changed(longer, minutes=60)))

    result = world.read_week(week, ScriptedModel(WorkReadings(claims=(visit, longer)), swapped))

    assert result.claim_ids == ()


def test_second_reading_never_saves_a_quote_that_is_not_in_the_source(world: World) -> None:
    invented = _changed(SURVEY, quote="Harbour survey 4h", minutes=240)
    model = ScriptedModel(WorkReadings(claims=(invented,)))

    result = world.read_week(ONE_NOTE, model)

    assert ([call.call_id for call in model.calls], result.claim_ids) == (["M2"], ())


def test_second_reading_is_kept_and_not_asked_for_again_after_a_restart(world: World) -> None:
    once = world.read_week(ONE_NOTE, ScriptedModel(FIRST, FIRST))
    again = ScriptedModel()

    assert (world.read_week(ONE_NOTE, again), again.calls) == (once, [])


# ---------- an answer ----------
ANSWER = Answer(answer_id="ANS-1", text="The same as Monday's on the pier audit, so all morning.")
PIER = AnswerReading(
    disposition="work",
    minutes=180,
    category="project",
    project_mention="pier audit",
    quote="The same as Monday's on the pier audit",
)


def _answered(world: World, second: Shape | ModelFailure, first: tuple[AnswerReading, ...] = (PIER,)) -> Any:
    world.read_week(Week(events=[event("EV-1", "2031-03-05", "sam.okoro@client.example")]), ScriptedModel())
    return read_answer(
        graph=world.store.task(TASK, EMPLOYEE),
        models=ScriptedModel(AnswerReadings(facts=first), second),
        answer=ANSWER,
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


def test_second_reading_of_an_answer_that_joins_a_part_with_no_amount_does_not_agree(world: World) -> None:
    morning = PIER.model_copy(update={"quote": "the pier audit"})
    nothing = PIER.model_copy(update={"quote": "so all morning", "minutes": None})
    whole = PIER.model_copy(update={"quote": "the pier audit, so all morning"})

    result = _answered(world, AnswerReadings(facts=(whole,)), first=(morning, nothing))

    assert result.claim_ids == ()


# ---------- the prompts ----------
def test_second_reader_of_an_answer_has_the_same_instructions_as_the_first() -> None:
    told = instructions()

    assert told["M11", "m11-answer-1"] == told["M4", "m4-1"]


def test_second_reader_of_a_note_is_also_told_about_an_amount_without_its_unit() -> None:
    told = instructions()

    first, second = told["M2", "m2-1"], told["M11", "m11-work-2"]

    assert second.startswith(first) and "leaves out its unit" in second.removeprefix(first)
