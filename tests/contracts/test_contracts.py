"""The kernel shapes: what they refuse, and that a refusal never repeats what it refused."""

import traceback
from collections.abc import Callable
from datetime import date, time
from typing import Any

import pytest

from core import contracts as c
from core.llm.schemas import RequestReading

MONDAY = date(2030, 1, 7)
SECRET = "Planted private title"
SPAN = c.Span(source_id="NT-1", quote="90 minutes")
ENTRY = c.Entry(day=MONDAY, code="X-1", minutes=60)
TIMESHEET = c.TimesheetDraft(employee_id="E-1", week_start=MONDAY, entries=(ENTRY,))
NEW_TRIP = c.TravelDraft(
    employee_id="E-1", request_id="", option_id="O-1", estimate_usd=500, charge_code="X-1", exception=False
)
TICKET = c.ITDraft(
    employee_id="E-1",
    ticket_type="access_request",
    resource_id="R-1",
    access_level="read",
    queue="Q",
    existing_ticket="",
)
HASH = "a" * 64
NO_FACTS = c.ITFacts(resource_id="", access_level=None, ticket_type="none", queue="", existing_ticket="")


EVENT = c.About(type="event", id="EV-1")
ASK = c.FollowUp(field="charge_code", question="Which project is it for?")
TRIP_FACTS = c.TravelFacts(
    request_ref="",
    depart_date=None,
    return_date=None,
    option_id="",
    estimate_usd=None,
    exception_required=False,
    charge_code="",
)


def _trip(action: Any, missing: Any, questions: tuple[c.FollowUp, ...]) -> c.TravelOutcome:
    return c.TravelOutcome(
        task_id="T-1",
        action=action,
        facts=TRIP_FACTS,
        policy_ids=(),
        missing_information=missing,
        follow_up_questions=questions,
        receipt_ref="",
        workflow_state="draft",
        citations=(),
        employee_message="x" * 120,
    )


def _refusals() -> dict[str, Callable[[], Any]]:
    """Each entry builds one state that must not exist."""
    return {
        "bool as minutes": lambda: c.Entry.model_validate({"day": MONDAY, "code": "X", "minutes": True}),
        "zero minutes": lambda: c.Entry(day=MONDAY, code="X", minutes=0),
        "unknown field": lambda: c.Span.model_validate({"source_id": "N", "quote": "q", "extra": 1}),
        "draft field outside the API": lambda: c.TravelDraft.model_validate(
            {**NEW_TRIP.model_dump(), "summary": "text"}
        ),
        "week that starts on a Tuesday": lambda: c.TimesheetDraft(
            employee_id="E-1", week_start=date(2030, 1, 8), entries=()
        ),
        "entry outside the week": lambda: c.TimesheetDraft(
            employee_id="E-1", week_start=date(2030, 1, 14), entries=(ENTRY,)
        ),
        "same day and code twice": lambda: c.TimesheetDraft(
            employee_id="E-1", week_start=MONDAY, entries=(ENTRY, ENTRY)
        ),
        "total that is not the sum": lambda: c.TimesheetFacts(
            week_start=MONDAY, entries=(ENTRY,), confirmed_minutes=61, open_items=()
        ),
        "draft without a charge code": lambda: c.TravelDraft(
            employee_id="E-1",
            request_id="",
            option_id="O-1",
            estimate_usd=1,
            charge_code="",
            exception=False,
        ),
        "blocked clarify with nothing missing": lambda: c.RouteDecision(action="clarify", reason="blocked"),
        "submit with a missing item": lambda: c.RouteDecision(
            action="submit", reason="confirmed", missing=("charge_code",)
        ),
        "clarify for a success reason": lambda: c.RouteDecision(action="clarify", reason="confirmed"),
        "route change without its finding": lambda: c.RouteDecision(
            action="amend", reason="confirmed", changed_from="submit"
        ),
        "cancellation of no event": lambda: c.EventFact(msg_id="M-1", kind="cancellation", event_index=None),
        "work answer without minutes": lambda: c.AnswerFact(
            about=c.About(type="event", id="EV-1"), disposition="work", span=SPAN
        ),
        "answer of no work that names a project": lambda: c.AnswerFact(
            about=EVENT, disposition="no_work", project_mention="X", span=SPAN
        ),
        "choice answer without a choice": lambda: c.AnswerFact(
            about=EVENT, disposition="names_choice", span=SPAN
        ),
        "history answer without a history": lambda: c.AnswerFact(
            about=EVENT, disposition="states_history", span=SPAN
        ),
        "latest arrival without a time": lambda: c.PreferenceConstraint(
            kind="latest_arrival", time=None, span=SPAN
        ),
        "draft without its write extras": lambda: c.Proposal[c.ITFacts, c.ITDraft](
            facts=NO_FACTS, draft=TICKET
        ),
        "proposal with the extras of another write": lambda: c.Proposal[c.ITFacts, c.ITDraft](
            facts=NO_FACTS, draft=TICKET, write_extras=c.CommentExtras(text="Comment")
        ),
        "submit because it is already held": lambda: c.RouteDecision(action="submit", reason="already_held"),
        "submit because of an outage": lambda: c.RouteDecision(action="submit", reason="dependency_down"),
        "mismatch of two equal hashes": lambda: c.HashMismatch(
            sealed_id="S-1", confirmation_id="C-1", sealed_hash=HASH, service_hash=HASH
        ),
        "submit after a hash mismatch": lambda: c.RouteDecision(action="submit", reason="hash_mismatch"),
        "one slot twice": lambda: c.MessageBrief(
            workflow="it",
            action="submit",
            workflow_state="open",
            slots=(c.FactPhrase(slot="state", phrase="a"), c.FactPhrase(slot="state", phrase="b")),
            required_slots=(),
        ),
        "submitted outcome with a missing item": lambda: _trip("submit", ("charge_code",), (ASK,)),
        "clarify outcome that asks nothing": lambda: _trip("clarify", ("charge_code",), ()),
        "undecided answer with minutes": lambda: c.AnswerFact(
            about=c.About(type="event", id="EV-1"), disposition="undecided", minutes=60, span=SPAN
        ),
        "field_wrong that names no field": lambda: c.Declined(sealed_id="S-1", reading="field_wrong"),
        "uncertain write with a receipt": lambda: c.WriteResult(
            status="uncertain", record_id="T-1", state="open"
        ),
        "written without a receipt": lambda: c.WriteResult(status="written"),
        "new trip sealed as an amendment": lambda: c.SealedDraft(
            sealed_id="S-1",
            task_id="T-1",
            draft_attempt=1,
            material=NEW_TRIP,
            write_extras=c.AmendmentExtras(justification="Trip"),
            material_hash=HASH,
        ),
        "draft while a question is open": lambda: c.Proposal[c.ITFacts, c.ITDraft](
            facts=NO_FACTS,
            draft=TICKET,
            write_extras=c.TicketExtras(summary="Access"),
            needs=(
                c.QuestionNeed(about=c.About(type="task", id="T-1"), reason="history_unknown", field=None),
            ),
        ),
        "model message without its model": lambda: c.EmployeeMessage(
            text="x" * 120, source="model", attempts=1
        ),
        "message under 120 characters": lambda: c.EmployeeMessage(
            text="x" * 119, source="template", attempts=0
        ),
        "required slot that is absent": lambda: c.MessageBrief(
            workflow="it", action="submit", workflow_state="open", slots=(), required_slots=("receipt",)
        ),
        "quote of 14 characters": lambda: c.Citation(claim="c", source_id="N", quote="x" * 14),
        "negative budget policy": lambda: c.PolicyParams(
            limit_usd_by_tier=((1, -1),),
            same_day_departure_from=time(12),
            same_day_return_until=time(16),
            arrival_buffer_minutes=120,
            departure_buffer_minutes=90,
            service_desk_queue="Q",
        ),
    }


@pytest.mark.parametrize("build", _refusals().values(), ids=_refusals().keys())
def test_impossible_state_when_built_is_refused(build: Callable[[], Any]) -> None:
    with pytest.raises(c.ContractError):
        build()


# ---------- a refusal never repeats the input ----------
def _leaks() -> dict[str, Callable[[], Any]]:
    return {
        "wrong type": lambda: c.Entry.model_validate({"day": MONDAY, "code": "X", "minutes": SECRET}),
        "wrong type when constructed": lambda: c.Entry(day=MONDAY, code="X", minutes=SECRET),  # type: ignore[arg-type]
        "unknown key": lambda: c.Span.model_validate({"source_id": "N", "quote": "q", SECRET: 1}),
        "unknown tag": lambda: c.load(c.DRAFT, f'{{"workflow": "{SECRET}"}}'),
        "nested shape": lambda: c.WorkClaim.model_validate(
            {"day": MONDAY, "minutes": 1, "category": "project", "span": {"source_id": SECRET}}
        ),
        "malformed JSON": lambda: c.Span.model_validate_json(SECRET),
        "malformed JSON through load": lambda: c.load(c.DRAFT, SECRET),
        "wrong root": lambda: c.Span.model_validate(SECRET),
        "validator": lambda: c.TimesheetDraft.model_validate(
            {"employee_id": SECRET, "week_start": date(2030, 1, 8), "entries": ()}
        ),
    }


@pytest.mark.parametrize("build", _leaks().values(), ids=_leaks().keys())
def test_refusal_of_private_input_never_holds_the_input(build: Callable[[], Any]) -> None:
    with pytest.raises(c.ContractError) as caught:
        build()

    error = caught.value
    # An attached pydantic error would still carry the input in errors(), even when its text hides it.
    assert (error.__cause__, error.__context__) == (None, None)
    assert SECRET not in "".join(traceback.format_exception_only(error)) + str(error.args)


# ---------- shapes that must be possible ----------
def test_clarify_after_an_outage_with_nothing_missing_is_allowed() -> None:
    assert c.RouteDecision(action="clarify", reason="dependency_down").missing == ()


def test_task_with_a_hash_mismatch_ends_as_a_clarify() -> None:
    assert c.RouteDecision(action="clarify", reason="hash_mismatch").missing == ()


@pytest.mark.parametrize(
    "shape",
    [
        c.TimesheetDraft,
        c.TravelDraft,
        c.ITDraft,
        c.TripExtras,
        c.AmendmentExtras,
        c.TicketExtras,
        c.CommentExtras,
        c.TimesheetOutcome,
        c.TravelOutcome,
        c.ITOutcome,
    ],
    ids=lambda s: s.__name__,
)
def test_shape_we_send_refuses_unknown_fields(shape: type[c.Shape]) -> None:
    assert shape.model_config["extra"] == "forbid"


def test_shape_once_built_cannot_be_changed() -> None:
    with pytest.raises(Exception, match="frozen"):
        ENTRY.minutes = 5  # type: ignore[misc]


def test_entries_in_any_order_are_stored_in_day_and_code_order() -> None:
    later = c.Entry(day=date(2030, 1, 8), code="A", minutes=30)

    draft = c.TimesheetDraft(employee_id="E-1", week_start=MONDAY, entries=(later, ENTRY))

    assert draft.entries == (ENTRY, later)


def test_question_about_a_record_has_the_service_key() -> None:
    assert c.About(type="event", id="EV-1").key == "event:EV-1"


@pytest.mark.parametrize(
    "shape",
    [c.WorkClaim, c.EventFact, c.AnswerFact, c.HistoryClaim, c.Preferences, RequestReading],
    ids=lambda s: s.__name__,
)
def test_reader_result_has_no_author_or_employee_field(shape: type[c.Shape]) -> None:
    assert not {"author_role", "employee_id"} & set(shape.model_fields)
