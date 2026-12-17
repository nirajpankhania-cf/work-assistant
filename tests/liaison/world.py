"""One made-up task, shared by the Liaison's tests and by the child process in test_kill.py."""

from collections.abc import Callable
from datetime import date

from core.contracts import About, Declined, Draft, Entry, QuestionNeed, SealedDraft, TravelDraft, TripExtras
from core.guards.preflight import seal
from core.journal import Journal
from core.records import Answer

TASK = "T-1"
ABOUT = About(type="event", id="EV-1")
ANSWER = Answer(answer_id="ANS-1", text="Yes, two hours on the audit")
DRAFT = TravelDraft(
    employee_id="E-1",
    request_id="",
    option_id="O-1",
    estimate_usd=700,
    charge_code="C-1",
    exception=False,
)
EXTRAS = TripExtras.model_validate_json(
    '{"origin_city": "A", "destination_city": "B", "depart_date": "2031-03-03",'
    ' "return_date": "2031-03-04", "justification": "Client meeting"}'
)

NEED = QuestionNeed(
    about=ABOUT,
    reason="uncovered_event",
    field="unallocated_time",
    template_vars=(("event_id", "EV-1"), ("day", "2031-03-03"), ("start", "09:00"), ("end", "11:00")),
)
WRONG_CODE = "That is the wrong charge code."
WRONG_HOURS = "Some of the hours are not right."
PRIVATE = "Please leave my private details out of this."
# A test map. Three of the mock's fixed comments are in it, and every other comment is read as "unknown".
DECLINE_MAP: dict[str, Callable[[str], Declined]] = {
    WRONG_CODE: lambda sealed_id: Declined(
        sealed_id=sealed_id, reading="field_wrong", fields=("charge_code",)
    ),
    WRONG_HOURS: lambda sealed_id: Declined(sealed_id=sealed_id, reading="field_wrong", fields=("entries",)),
    PRIVATE: lambda sealed_id: Declined(sealed_id=sealed_id, reading="private_detail"),
}
MONDAY, TUESDAY = date(2031, 3, 3), date(2031, 3, 4)
ENTRIES = (Entry(day=MONDAY, code="C-1", minutes=60), Entry(day=TUESDAY, code="C-1", minutes=90))


def changed(**fields: object) -> TravelDraft:
    """DRAFT with these fields replaced, validated again."""
    return TravelDraft.model_validate({**DRAFT.model_dump(), **fields})


def sealed(journal: Journal, draft: Draft = DRAFT) -> SealedDraft:
    """The next sealed draft of TASK, written to the journal by the real seal."""
    return seal(journal.for_drafts(), TASK, draft, EXTRAS)
