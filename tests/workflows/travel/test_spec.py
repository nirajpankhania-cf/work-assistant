"""The Travel plug-in as the kernel loads it."""

from datetime import date
from typing import Any

from core import contracts as c
from core.router.decide import decide
from workflows.travel.declines import Declines
from workflows.travel.proposal import TravelProposal
from workflows.travel.rows import ROWS
from workflows.travel.spec import TEMPLATES, travel_spec

SPEC = travel_spec(("POL-NOW",), lambda _: None)
FACTS = c.TravelFacts(
    request_ref="TR-1",
    depart_date=date(2031, 3, 20),
    return_date=date(2031, 3, 21),
    option_id="OPT-1",
    estimate_usd=400,
    exception_required=False,
    charge_code="CODE-1",
)
UNKNOWN: dict[str, Any] = {"depart_date": None, "return_date": None, "option_id": "", "estimate_usd": None}


def _told(facts: c.TravelFacts, action: c.Action, state: str) -> str:
    """The template filled from the brief, as the Messenger will fill it."""
    route = c.RouteDecision(action="clarify", reason="declined")
    brief = SPEC.brief_builder(route, TravelProposal(facts=facts), state)
    return TEMPLATES[action, state].format(**{slot.slot: slot.phrase for slot in brief.slots})


# ---------- declines ----------
def test_decline_in_the_employees_own_words_leaves_the_request_as_it_is() -> None:
    finding = c.Finding(
        finding_id="F-1", agent="travel", kind="pending_trip_request", subject_id="TR-1", support=("TR-1",)
    )
    draft = c.TravelDraft(
        employee_id="E-7",
        request_id="TR-1",
        option_id="OPT-1",
        estimate_usd=4,
        charge_code="C",
        exception=False,
    )
    extras = c.AmendmentExtras(justification="Changed.")
    proposal = TravelProposal(facts=FACTS, draft=draft, write_extras=extras, findings=(finding,))
    reading = Declines().get("Any words of their own.")
    assert reading is not None

    route = decide(ROWS, proposal, reading("T-7/draft-1"))

    assert (route.action, route.reason) == ("no_action", "withheld")


def test_decline_that_says_what_is_wrong_names_the_field() -> None:
    read = Declines()["That is the wrong charge code."]("T-7/draft-1")

    assert (read.reading, read.fields) == ("field_wrong", ("charge_code",))
