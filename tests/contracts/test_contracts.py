"""The kernel shapes: what they refuse, and that a refusal never repeats what it refused."""

import traceback
from collections.abc import Callable
from datetime import date, time
from typing import Any

import pytest

from core import contracts as c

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
    held = "".join(str(x) for x in (error, error.args, repr(error.__cause__), repr(error.__context__)))
    shown = traceback.format_exception_only(error)
    assert SECRET not in held + "".join(shown)


# ---------- shapes that must be possible ----------
def test_clarify_after_an_outage_with_nothing_missing_is_allowed() -> None:
    assert c.RouteDecision(action="clarify", reason="dependency_down").missing == ()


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
    "shape", [c.WorkClaim, c.EventFact, c.AnswerFact, c.HistoryClaim, c.Preferences], ids=lambda s: s.__name__
)
def test_reader_result_has_no_author_or_employee_field(shape: type[c.Shape]) -> None:
    assert not {"author_role", "employee_id"} & set(shape.model_fields)
