"""The Travel plug-in as the kernel loads it."""

from datetime import date
from typing import Any

import pytest

from core import contracts as c
from core.router.decide import decide
from workflows.travel.declines import Declines
from workflows.travel.match import PENDING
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


# ---------- messages ----------
@pytest.mark.parametrize("key", TEMPLATES, ids=["/".join(key) for key in TEMPLATES])
def test_template_filled_from_its_brief_is_long_enough_for_the_output_contract(
    key: tuple[c.Action, str],
) -> None:
    assert len(_told(FACTS, *key)) >= 120


def test_clarify_message_names_the_itinerary() -> None:
    assert "leaving on Thursday 20 March and returning on Friday 21 March" in _told(FACTS, "clarify", "draft")


def test_clarify_message_with_no_itinerary_is_still_a_sentence() -> None:
    assert "for your trip yet" in _told(FACTS.model_copy(update=UNKNOWN), "clarify", "draft")


def test_message_about_a_trip_out_and_back_on_one_day_names_that_day_once() -> None:
    one_day = FACTS.model_copy(update={"return_date": date(2031, 3, 20)})

    text = _told(one_day, "clarify", "draft")

    assert "for your day trip on Thursday 20 March yet" in text


def test_message_about_a_trip_across_two_years_gives_both_years() -> None:
    new_year = FACTS.model_copy(update={"depart_date": date(2031, 12, 31), "return_date": date(2032, 1, 2)})

    text = _told(new_year, "clarify", "draft")

    assert "Wednesday 31 December 2031 and returning on Friday 2 January 2032" in text


def test_submitted_message_writes_a_large_estimate_with_a_comma() -> None:
    dear = FACTS.model_copy(update={"estimate_usd": 1240})

    assert "an estimate of USD 1,240" in _told(dear, "submit", "pending_manager")


def test_message_about_refused_terms_dates_the_wait_for_the_manager() -> None:
    text = _told(FACTS, "no_action", "pending_manager")

    assert "When I last checked, it was still waiting for your manager to decide" in text


def test_message_about_refused_terms_dates_the_wait_for_exception_approval() -> None:
    text = _told(FACTS, "no_action", "pending_exception_approval")

    assert "When I last checked, it was still waiting for exception approval" in text


@pytest.mark.parametrize("state", PENDING)
def test_message_about_refused_terms_says_in_the_dated_sentence_that_nothing_was_approved(state: str) -> None:
    dated = _told(FACTS, "no_action", state).partition("When I last checked, ")[2]

    assert dated.endswith(", and nothing was approved or booked.")


@pytest.mark.parametrize("state", PENDING)
def test_message_about_refused_terms_does_not_give_the_refused_estimate(state: str) -> None:
    assert "USD" not in _told(FACTS, "no_action", state)
