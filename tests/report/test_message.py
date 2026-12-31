"""The employee message from the plug-in's template, or from the kernel when the workflow is not the cause."""

from dataclasses import replace
from datetime import date
from typing import Any, get_args

import pytest

from core import contracts as c
from core.gateway.airlock import Register
from core.report.message import BY_REASON, UNCLEAR_REQUEST, told
from core.report.outcome import MIN_MESSAGE
from tests.workflows.travel.test_spec import SPEC
from workflows.it.proposal import ITProposal
from workflows.it.spec import it_spec
from workflows.travel.proposal import TravelProposal

FACTS = c.TravelFacts(
    request_ref="",
    depart_date=date(2031, 3, 20),
    return_date=date(2031, 3, 21),
    option_id="OPT-1",
    estimate_usd=400,
    exception_required=False,
    charge_code="CODE-1",
)
PROPOSAL = TravelProposal(facts=FACTS)
SUBMIT = c.RouteDecision(action="submit", reason="confirmed")
OF_THE_WORKFLOW = {
    "confirmed",
    "already_held",
    "already_recorded",
    "withheld",
    "blocked",
    "record_unresolved",
}
UNCLEAR = {"internal_failure"}


def _outcome(action: str = "submit", state: str = "pending_manager", receipt: str = "TR-9") -> c.Outcome:
    return c.TravelOutcome(
        task_id="T-1",
        action=action,  # type: ignore[arg-type]
        policy_ids=(),
        missing_information=(),
        follow_up_questions=(),
        receipt_ref=receipt,
        workflow_state=state,
        citations=(),
        employee_message="x" * MIN_MESSAGE,
        facts=FACTS,
    )


def _told(route: c.RouteDecision | None, outcome: c.Outcome, **changed: Any) -> str | None:
    given: dict[str, Any] = {"proposal": PROPOSAL, "error": None, **changed}
    return told(SPEC, route, given["proposal"], given["error"], outcome)


def _clarify(reason: Any) -> c.RouteDecision:
    return c.RouteDecision(action="clarify", reason=reason)


CLARIFIED = _outcome("clarify", "draft", "")


# ---------- the workflow's own template ----------
def test_told_written_request_gives_the_filled_template_of_its_state_and_the_reference() -> None:
    assert _told(SUBMIT, _outcome()) == (
        "I sent the travel request you confirmed for your trip leaving on Thursday 20 March and returning on "
        "Friday 21 March, with an estimate of USD 400. It is with your manager now. Nothing is approved or "
        "booked yet. The reference is TR-9."
    )


@pytest.mark.parametrize("state", ["approved", "rejected", "canceled", "booked", "draft", "no_request"])
def test_told_refused_change_to_a_request_that_no_longer_waits_gives_none(state: str) -> None:
    withheld = c.RouteDecision(action="no_action", reason="withheld")

    assert _told(withheld, _outcome("no_action", state)) is None


def test_told_outcome_without_a_record_names_no_reference() -> None:
    assert "reference" not in str(_told(_clarify("record_unresolved"), CLARIFIED))


@pytest.mark.parametrize(
    ("route", "outcome", "changed"),
    [
        (SUBMIT, _outcome(state="a_new_state"), {}),
        (SUBMIT, CLARIFIED, {}),
        (None, CLARIFIED, {}),
        (SUBMIT, _outcome(), {"proposal": None}),
        (
            SUBMIT,
            _outcome(),
            {"proposal": TravelProposal(facts=FACTS.model_copy(update={"estimate_usd": None}))},
        ),
    ],
    ids=["unknown state", "another action than the route", "no route", "no proposal", "a slot with no value"],
)
def test_told_what_no_template_fits_gives_none(
    route: c.RouteDecision | None, outcome: c.Outcome, changed: dict[str, Any]
) -> None:
    assert _told(route, outcome, **changed) is None


# ---------- the kernel's words ----------
def test_told_uncertain_write_never_says_that_nothing_was_sent() -> None:
    text = str(_told(_clarify("write_uncertain"), CLARIFIED))

    assert ("I tried to send" in text, "othing was" in text) == (True, False)


def test_told_reason_of_the_kernel_needs_no_proposal() -> None:
    assert _told(_clarify("time_limit"), CLARIFIED, proposal=None) == BY_REASON["time_limit"]


def test_told_failure_while_sending_claims_nothing() -> None:
    lost = c.NodeError(node="submit", kind="dependency_down")

    assert _told(_clarify("dependency_down"), CLARIFIED, error=lost) is None


def test_told_request_that_cannot_be_told_asks_the_employee_to_say_it_again() -> None:
    assert _told(_clarify("record_unresolved"), CLARIFIED, proposal=None) == UNCLEAR_REQUEST


def test_every_reason_is_told_by_the_workflow_or_by_the_kernel_or_is_unclear() -> None:
    assert set(get_args(c.RouteReason)) - OF_THE_WORKFLOW - UNCLEAR == set(BY_REASON)


@pytest.mark.parametrize("text", [*BY_REASON.values(), UNCLEAR_REQUEST], ids=[*BY_REASON, "unclear"])
def test_kernel_message_fits_the_contract_and_holds_no_value(text: str) -> None:
    assert (MIN_MESSAGE <= len(text) <= 900, any(ch.isdigit() or ch in "{}" for ch in text)) == (True, False)


# ---------- names in place of IDs ----------
def _access(register: Register | None = None, **names: str) -> str:
    """The message of a held access, with these names looked up for its IDs."""
    facts = c.ITFacts(
        resource_id="RES-L", access_level="edit", ticket_type="none", queue="", existing_ticket=""
    )
    outcome = c.ITOutcome(
        task_id="T-1",
        action="no_action",
        policy_ids=(),
        missing_information=(),
        follow_up_questions=(),
        receipt_ref="",
        workflow_state="no_request",
        citations=(),
        employee_message="x" * MIN_MESSAGE,
        facts=facts,
    )
    route = c.RouteDecision(action="no_action", reason="already_held")
    found = {key.replace("_", "-"): name for key, name in names.items()}
    spec = it_spec(("POL-NOW",), lambda *_: None)
    return str(told(spec, route, ITProposal(facts=facts), None, outcome, found, register))


def test_told_id_with_a_name_is_named_by_it() -> None:
    assert "access you asked for to the Atlas board, so" in _access(RES_L="the Atlas board")


def test_told_id_with_no_name_stays_as_it_is() -> None:
    assert "access you asked for to RES-L, so" in _access()


def test_told_name_that_is_private_text_of_the_task_gives_the_message_with_ids() -> None:
    register = Register()
    register.add("Atlas board")

    assert "access you asked for to RES-L, so" in _access(register, RES_L="the Atlas board")


def test_told_names_that_leave_the_message_too_short_give_the_message_with_ids() -> None:
    spec = replace(
        it_spec(("POL-NOW",), lambda *_: None),
        message_templates={("no_action", "no_request"): "x" * (MIN_MESSAGE - 5) + " {resource}"},
    )
    held = c.ITFacts(
        resource_id="RES-LONG-ID", access_level="edit", ticket_type="none", queue="", existing_ticket=""
    )
    route = c.RouteDecision(action="no_action", reason="already_held")
    outcome = _outcome("no_action", "no_request", "")

    text = told(spec, route, ITProposal(facts=held), None, outcome, {"RES-LONG-ID": "a"})

    assert str(text).endswith("RES-LONG-ID")
