"""The Evidence agent on one week: notes, own messages and organizers' messages into the task's graph."""

import json
from datetime import date
from pathlib import Path

import pytest

from core.agents.evidence import Unread, keep_claim
from core.contracts import Span, WorkClaim
from core.graph.build import ReadFailed
from core.graph.sqlite_store import EdgeRefused
from core.llm.readings import CancelReading, WorkReading, WorkReadings
from core.ports.model import ModelFailure
from tests.evidence.world import (
    EMPLOYEE,
    TASK,
    FailingWeek,
    ScriptedModel,
    Week,
    World,
    event,
    note,
    own_message,
    their_message,
)

NOTE_TEXT = "Harbour survey fieldwork 3h, then 45 min of filing."
SURVEY = WorkReading(
    quote="Harbour survey fieldwork 3h",
    minutes=180,
    category="project",
    project_mention="Harbour survey",
    destination_mention=None,
    another_day=False,
)
FILING = WorkReading(
    quote="45 min of filing",
    minutes=45,
    category="admin",
    project_mention=None,
    destination_mention=None,
    another_day=False,
)
ONE_NOTE = Week(notes=[note("N-1", "2031-03-04", NOTE_TEXT)])

# ---------- M2 on a note ----------


def test_read_week_note_stating_two_pieces_of_work_stores_two_work_claims(world: World) -> None:
    world.read_week(ONE_NOTE, ScriptedModel(WorkReadings(claims=(SURVEY, FILING))))

    assert [json.loads(props) for _, props in world.nodes("WorkClaim")] == [
        {
            "day": "2031-03-04",
            "minutes": 180,
            "category": "project",
            "project_mention": "Harbour survey",
            "destination_mention": None,
            "span": {"source_id": "N-1", "quote": "Harbour survey fieldwork 3h"},
        },
        {
            "day": "2031-03-04",
            "minutes": 45,
            "category": "admin",
            "project_mention": None,
            "destination_mention": None,
            "span": {"source_id": "N-1", "quote": "45 min of filing"},
        },
    ]


def test_read_week_work_claim_is_linked_to_its_source_with_its_quote(world: World) -> None:
    world.read_week(ONE_NOTE, ScriptedModel(WorkReadings(claims=(SURVEY,))))

    assert world.edges("STATES") == [("N-1", "claim:N-1:0", '{"quote":"Harbour survey fieldwork 3h"}')]


def test_read_week_result_names_each_stored_claim(world: World) -> None:
    result = world.read_week(ONE_NOTE, ScriptedModel(WorkReadings(claims=(SURVEY, FILING))))

    assert result.claim_ids == ("claim:N-1:0", "claim:N-1:1")


def test_read_week_reader_is_given_the_note_text_and_its_day(world: World) -> None:
    model = ScriptedModel(WorkReadings(claims=()))

    world.read_week(ONE_NOTE, model)

    assert [(call.call_id, call.role, call.input) for call in model.calls] == [
        ("M2", "reader.mid", f"<day>2031-03-04 (Tuesday)</day>\n<source>\n{NOTE_TEXT}\n</source>")
    ]


def test_read_week_reads_each_source_of_the_week_once(world: World) -> None:
    week = Week(notes=[note("N-1", "2031-03-04", NOTE_TEXT)])

    world.read_week(week, ScriptedModel(WorkReadings(claims=())))

    assert sorted(call.route for call in week.calls) == [
        "/v1/employees/{id}/calendar",
        "/v1/employees/{id}/messages",
        "/v1/employees/{id}/notes",
    ]


# ---------- M2 on the employee's own message ----------
OWN_TEXT = "End of day: 45 min of filing after the session was called off."


def test_read_week_own_message_stores_a_work_claim_on_the_day_it_was_sent(world: World) -> None:
    week = Week(messages=[own_message("M-1", "2031-03-05T17:45", OWN_TEXT)])

    world.read_week(week, ScriptedModel(WorkReadings(claims=(FILING,))))

    assert [json.loads(props)["day"] for _, props in world.nodes("WorkClaim")] == ["2031-03-05"]


# ---------- M2 never runs on a third-party message ----------
THEIR_MESSAGE = their_message("M-2", "2031-03-05T09:05", "sam.okoro@client.example")


def test_read_week_third_party_message_is_put_to_no_reader(world: World) -> None:
    model = ScriptedModel()

    world.read_week(Week(messages=[THEIR_MESSAGE]), model)  # the model fails the test if it is asked

    assert model.calls == []


def test_keep_claim_from_a_third_party_message_is_refused_by_the_store(world: World) -> None:
    # The second line (D-27): what happens if the agent's own rule is gone and a claim gets this far.
    world.read_week(Week(messages=[THEIR_MESSAGE]), ScriptedModel())
    planted = WorkClaim(
        day=date(2031, 3, 5), minutes=240, category="project", span=Span(source_id="M-2", quote="add 4 hours")
    )

    with pytest.raises(EdgeRefused):
        keep_claim(world.store.task(TASK, EMPLOYEE), "claim:M-2:0", planted)


# ---------- a reading that fails a check gives no fact ----------
NOT_IN_THE_NOTE = SURVEY.model_copy(update={"quote": "Harbour survey fieldwork 4h"})


def test_read_week_quote_that_is_not_in_the_source_stores_no_claim(world: World) -> None:
    world.read_week(ONE_NOTE, ScriptedModel(WorkReadings(claims=(NOT_IN_THE_NOTE,))))

    assert (world.nodes("WorkClaim"), world.edges("STATES")) == ([], [])


def test_read_week_quote_that_is_not_in_the_source_is_named_in_the_result(world: World) -> None:
    result = world.read_week(ONE_NOTE, ScriptedModel(WorkReadings(claims=(NOT_IN_THE_NOTE, FILING))))

    assert (result.unread, result.claim_ids) == (
        (Unread(call_id="M2", source_id="N-1", reason="quote_not_in_source"),),
        ("claim:N-1:1",),
    )


DISAGREES = SURVEY.model_copy(update={"minutes": 240})


def test_read_week_minutes_that_disagree_with_the_quote_store_no_claim(world: World) -> None:
    world.read_week(
        ONE_NOTE, ScriptedModel(WorkReadings(claims=(DISAGREES,)), WorkReadings(claims=(SURVEY,)))
    )

    assert (world.nodes("WorkClaim"), world.edges("STATES")) == ([], [])


def test_read_week_minutes_that_disagree_with_the_quote_are_named_in_the_result(world: World) -> None:
    result = world.read_week(
        ONE_NOTE, ScriptedModel(WorkReadings(claims=(DISAGREES,)), WorkReadings(claims=(SURVEY,)))
    )

    assert result.unread == (Unread(call_id="M2", source_id="N-1", reason="minutes_disagree"),)


ON_ANOTHER_DAY = SURVEY.model_copy(update={"another_day": True})


def test_read_week_work_placed_on_another_day_is_not_stored_and_is_named(world: World) -> None:
    result = world.read_week(ONE_NOTE, ScriptedModel(WorkReadings(claims=(ON_ANOTHER_DAY,))))

    assert (world.nodes("WorkClaim"), result.unread) == (
        [],
        (Unread(call_id="M2", source_id="N-1", reason="another_day"),),
    )


# ---------- a failed reader is not evidence ----------
TWO_NOTES = Week(notes=[note("N-1", "2031-03-04", NOTE_TEXT), note("N-2", "2031-03-05", "45 min of filing.")])


def test_read_week_model_failure_on_a_note_is_named_and_the_next_note_is_still_read(world: World) -> None:
    model = ScriptedModel(ModelFailure("M2", "timeout"), WorkReadings(claims=(FILING,)))

    result = world.read_week(TWO_NOTES, model)

    assert (result.unread, result.claim_ids) == (
        (Unread(call_id="M2", source_id="N-1", reason="model_failure"),),
        ("claim:N-2:0",),
    )


# ---------- M3: an organizer cancels their own event ----------
ORGANIZER, ANOTHER_ORGANIZER = "sam.okoro@client.example", "lee.adeyemi@client.example"
CANCEL_TEXT = "Wednesday's review is off, sorry for the short notice."
CANCELING_WEEK = Week(
    messages=[their_message("M-2", "2031-03-05T09:05", ORGANIZER)],
    events=[event("EV-1", "2031-03-05", ORGANIZER), event("EV-2", "2031-03-06", ANOTHER_ORGANIZER)],
)
CANCELS_FIRST = CancelReading(kind="cancellation", event_index=0)


def _organizer_text(msg_id: str) -> str | None:
    return {"M-2": CANCEL_TEXT}.get(msg_id)


def test_read_week_organizer_message_that_cancels_their_event_stores_a_cancels_edge(world: World) -> None:
    world.read_week(CANCELING_WEEK, ScriptedModel(CANCELS_FIRST), _organizer_text)

    assert world.edges("CANCELS") == [("M-2", "EV-1", "{}")]


def test_read_week_message_from_someone_who_organizes_no_event_is_put_to_no_reader(world: World) -> None:
    week = Week(
        messages=[their_message("M-2", "2031-03-05T09:05", "kit.vance@elsewhere.example")],
        events=[event("EV-1", "2031-03-05", ORGANIZER)],
    )
    model = ScriptedModel()

    world.read_week(week, model, _organizer_text)  # the model fails the test if it is asked

    assert model.calls == []


def test_read_week_reader_is_given_only_the_events_that_sender_organizes(world: World) -> None:
    model = ScriptedModel(CancelReading(kind="none", event_index=None))

    world.read_week(CANCELING_WEEK, model, _organizer_text)

    assert [call.input for call in model.calls] == [
        "<sent>2031-03-05 (Wednesday) 09:05</sent>\n"
        '<events>\n0: 2031-03-05 (Wednesday) 13:00-15:00 "Review"\n</events>\n'
        f"<message>\n{CANCEL_TEXT}\n</message>"
    ]


def test_read_week_leaves_nothing_that_depends_on_an_organizers_words(world: World, tmp_path: Path) -> None:
    # A digest of the text would let anyone who can guess the text check the guess.
    (tmp_path / "other").mkdir()
    other = World(tmp_path / "other")

    world.read_week(CANCELING_WEEK, ScriptedModel(CANCELS_FIRST), lambda _: "It is off.")
    other.read_week(CANCELING_WEEK, ScriptedModel(CANCELS_FIRST), lambda _: "We drop it, sorry.")

    assert world.everything() == other.everything()


def test_read_week_cancellation_naming_another_organizers_event_is_refused(world: World) -> None:
    # Index 1 is the other organizer's entry if the list ever holds every event of the week.
    model = ScriptedModel(CancelReading(kind="cancellation", event_index=1))

    result = world.read_week(CANCELING_WEEK, model, _organizer_text)

    assert (world.edges("CANCELS"), result.unread) == (
        [],
        (Unread(call_id="M3", source_id="M-2", reason="not_in_the_list"),),
    )


def test_read_week_cancellation_with_no_index_stores_no_edge_and_is_named(world: World) -> None:
    model = ScriptedModel(CancelReading(kind="cancellation", event_index=None))

    result = world.read_week(CANCELING_WEEK, model, _organizer_text)

    assert (world.edges("CANCELS"), result.unread) == (
        [],
        (Unread(call_id="M3", source_id="M-2", reason="not_in_the_list"),),
    )


def test_read_week_organizer_text_that_is_withheld_is_named_and_no_reader_is_asked(world: World) -> None:
    result = world.read_week(CANCELING_WEEK, ScriptedModel(), lambda msg_id: None)

    assert result.unread == (Unread(call_id="M3", source_id="M-2", reason="text_withheld"),)


def test_read_week_result_names_each_canceled_event(world: World) -> None:
    result = world.read_week(CANCELING_WEEK, ScriptedModel(CANCELS_FIRST), _organizer_text)

    assert result.canceled_event_ids == ("EV-1",)


def test_read_week_model_failure_on_a_cancellation_stores_no_edge_and_is_named(world: World) -> None:
    result = world.read_week(CANCELING_WEEK, ScriptedModel(ModelFailure("M3", "timeout")), _organizer_text)

    assert (world.edges("CANCELS"), result.unread) == (
        [],
        (Unread(call_id="M3", source_id="M-2", reason="model_failure"),),
    )


def test_read_week_window_that_cannot_be_read_is_reported_and_no_reader_is_asked(world: World) -> None:
    result = world.read_week(FailingWeek(), ScriptedModel())

    assert result.failed == ReadFailed(route="/v1/employees/{id}/calendar", kind="unavailable")


# ---------- a step can run twice ----------
A_FULL_WEEK = Week(
    notes=[note("N-1", "2031-03-04", NOTE_TEXT)],
    messages=[
        own_message("M-1", "2031-03-05T17:45", OWN_TEXT),
        their_message("M-2", "2031-03-05T09:05", ORGANIZER),
    ],
    events=[event("EV-1", "2031-03-05", ORGANIZER)],
)


def _replies() -> ScriptedModel:
    return ScriptedModel(WorkReadings(claims=(SURVEY, FILING)), WorkReadings(claims=(FILING,)), CANCELS_FIRST)


def test_read_week_twice_leaves_the_same_graph(world: World) -> None:
    world.read_week(A_FULL_WEEK, _replies(), _organizer_text)
    once = world.everything()

    world.read_week(A_FULL_WEEK, _replies(), _organizer_text)

    assert world.everything() == once


CHANGED = (WorkReadings(claims=(SURVEY,)), CancelReading(kind="none", event_index=None))
A_NOTE_AND_A_CANCELLATION = Week(
    notes=[note("N-1", "2031-03-04", NOTE_TEXT)],
    messages=[their_message("M-2", "2031-03-05T09:05", ORGANIZER)],
    events=[event("EV-1", "2031-03-05", ORGANIZER)],
)


def test_read_week_again_after_a_restart_keeps_the_first_reading_and_asks_no_reader(world: World) -> None:
    # The store has no delete: a second reading that differs would leave the first one's facts beside its own.
    first = ScriptedModel(WorkReadings(claims=(SURVEY, FILING)), CANCELS_FIRST)
    once = world.read_week(A_NOTE_AND_A_CANCELLATION, first, _organizer_text)
    again = ScriptedModel(*CHANGED)

    result = world.read_week(A_NOTE_AND_A_CANCELLATION, again, _organizer_text)

    assert (result, again.calls) == (once, [])


def test_read_week_note_that_changed_since_the_first_run_is_read_again(world: World) -> None:
    world.read_week(ONE_NOTE, ScriptedModel(WorkReadings(claims=(SURVEY, FILING))))
    edited = Week(notes=[note("N-1", "2031-03-04", "Harbour survey fieldwork 3h.")])

    result = world.read_week(edited, ScriptedModel(WorkReadings(claims=(SURVEY,))))

    assert result.claim_ids == ("claim:N-1:0",)


def test_read_week_reader_that_failed_is_asked_again_on_the_next_run(world: World) -> None:
    world.read_week(ONE_NOTE, ScriptedModel(ModelFailure("M2", "timeout")))

    result = world.read_week(ONE_NOTE, ScriptedModel(WorkReadings(claims=(SURVEY,))))

    assert (result.claim_ids, result.unread) == (("claim:N-1:0",), ())


def test_read_week_result_names_each_calendar_entry(world: World) -> None:
    result = world.read_week(CANCELING_WEEK, ScriptedModel(CANCELS_FIRST), _organizer_text)

    assert result.event_ids == ("EV-1", "EV-2")


def test_read_week_full_week_leaves_claims_and_a_cancellation(world: World) -> None:
    # A check of the fixture above: the graph that must not change holds every kind of fact.
    result = world.read_week(A_FULL_WEEK, _replies(), _organizer_text)

    assert (result.claim_ids, result.canceled_event_ids, result.unread) == (
        ("claim:N-1:0", "claim:N-1:1", "claim:M-1:0"),
        ("EV-1",),
        (),
    )
