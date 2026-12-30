"""The notice about a secret that was cut from the employee's own words (ARCHITECTURE.md §5.4, §5.7)."""

from collections.abc import Iterator
from functools import partial
from pathlib import Path

import pytest

from core.contracts import Outcome, Proposal, RouteDecision
from core.gateway.airlock import Register, cut_text
from core.gateway.egress import scan
from core.journal import Journal, open_journal
from core.report.message import told
from core.report.outcome import CUT_SECRET_NOTICE, LAST_RESORT_MESSAGE, Ended, Reporter, nothing_done
from tests.report.test_outcome import GOOD_MESSAGE, IT_FACTS, ScriptedService, _graph
from workflows.it.proposal import ITProposal
from workflows.it.spec import it_spec

SECRET = "Heron42lake"
TOLD = f"My password is {SECRET}."
NOTED = RouteDecision(action="no_action", reason="unsupported")


@pytest.fixture
def journal(tmp_path: Path) -> Iterator[Journal]:
    journal = open_journal(tmp_path / "state")
    yield journal
    journal.close()


def _reported(
    journal: Journal, register: Register, message: str | None, *, request_was_cut: bool = False
) -> Outcome:
    reporter = Reporter(
        _graph(),
        journal.for_drafts(),
        ScriptedService({}),
        register=register,
        request_was_cut=request_was_cut,
    )
    ended = Ended("T-1", "E-1", "it", (), NOTED, Proposal(facts=IT_FACTS), message=message)
    return reporter.report(ended).outcome


def _register(*, by_employee: bool) -> Register:
    register = Register()
    cut_text(TOLD, register, by_employee=by_employee)
    return register


# ---------- when it is there ----------
def test_report_after_the_employees_secret_was_cut_adds_the_notice(journal: Journal) -> None:
    outcome = _reported(journal, _register(by_employee=True), GOOD_MESSAGE)

    assert outcome.employee_message == f"{GOOD_MESSAGE} {CUT_SECRET_NOTICE}"


def test_report_of_a_request_with_a_cut_adds_the_notice(journal: Journal) -> None:
    outcome = _reported(journal, Register(), GOOD_MESSAGE, request_was_cut=True)

    assert outcome.employee_message == f"{GOOD_MESSAGE} {CUT_SECRET_NOTICE}"


def test_report_after_a_cut_in_the_request_and_in_an_answer_adds_the_notice_once(journal: Journal) -> None:
    outcome = _reported(journal, _register(by_employee=True), GOOD_MESSAGE, request_was_cut=True)

    assert outcome.employee_message.count(CUT_SECRET_NOTICE) == 1


# ---------- when it is not ----------
def test_report_after_another_persons_secret_was_cut_adds_no_notice(journal: Journal) -> None:
    outcome = _reported(journal, _register(by_employee=False), GOOD_MESSAGE)

    assert outcome.employee_message == GOOD_MESSAGE


def test_report_with_a_lost_register_adds_no_notice(journal: Journal) -> None:
    register = Register()
    register.lose()

    assert _reported(journal, register, GOOD_MESSAGE).employee_message == LAST_RESORT_MESSAGE


# ---------- which message it follows ----------
@pytest.mark.parametrize(
    "unusable",
    [None, "Too short.", f"{GOOD_MESSAGE} {SECRET}"],
    ids=["no message", "a message too short without the notice", "a message with the secret in it"],
)
def test_report_with_no_usable_message_adds_the_notice_to_the_last_resort(
    journal: Journal, unusable: str | None
) -> None:
    outcome = _reported(journal, _register(by_employee=True), unusable)

    assert outcome.employee_message == f"{LAST_RESORT_MESSAGE} {CUT_SECRET_NOTICE}"


def test_report_with_a_lost_register_still_adds_the_notice_for_a_cut_in_the_request(journal: Journal) -> None:
    register = Register()
    register.lose()

    outcome = _reported(journal, register, GOOD_MESSAGE, request_was_cut=True)

    assert outcome.employee_message == f"{LAST_RESORT_MESSAGE} {CUT_SECRET_NOTICE}"


@pytest.mark.parametrize("is_secret_cut", [True, False], ids=["with the notice", "without"])
def test_report_with_the_notice_changes_nothing_else_of_the_outcome(
    journal: Journal, is_secret_cut: bool
) -> None:
    outcome = _reported(journal, _register(by_employee=is_secret_cut), GOOD_MESSAGE)

    assert (outcome.action, outcome.facts, outcome.receipt_ref, outcome.workflow_state) == (
        "no_action",
        IT_FACTS,
        "",
        "no_request",
    )


@pytest.mark.parametrize(
    ("private", "said"),
    [((), "the Atlas board"), (("Atlas board",), "RES-X1")],
    ids=["the version with names", "the version with IDs, when the scan refuses the names"],
)
def test_report_of_either_version_of_a_message_adds_the_notice_once(
    journal: Journal, private: tuple[str, ...], said: str
) -> None:
    register = _register(by_employee=True)
    for text in private:
        register.add(text)
    held = RouteDecision(action="no_action", reason="already_held")
    proposal = ITProposal(facts=IT_FACTS)
    names = {"RES-X1": "the Atlas board"}
    spec = it_spec(("POL-NOW",), lambda *_: None)
    tell = partial(told, spec, held, proposal, None, names=names, register=register)
    reporter = Reporter(_graph(), journal.for_drafts(), ScriptedService({}), register=register)

    outcome = reporter.report(Ended("T-1", "E-1", "it", (), held, proposal, tell=tell)).outcome

    message = outcome.employee_message
    assert said in message
    assert message.endswith(f" {CUT_SECRET_NOTICE}") and message.count(CUT_SECRET_NOTICE) == 1


# ---------- what it says ----------
def test_notice_passes_the_outgoing_scan() -> None:
    assert scan({"employee_message": f"{LAST_RESORT_MESSAGE} {CUT_SECRET_NOTICE}"}, Register()) == ()


def test_notice_passes_the_outgoing_scan_after_a_secret_was_cut() -> None:
    assert scan(CUT_SECRET_NOTICE, _register(by_employee=True)) == ()


def test_notice_is_not_cut_when_it_is_read_again() -> None:
    assert cut_text(CUT_SECRET_NOTICE, Register()) == CUT_SECRET_NOTICE


def test_report_after_a_cut_never_repeats_the_secret(journal: Journal) -> None:
    outcome = _reported(journal, _register(by_employee=True), GOOD_MESSAGE)

    assert SECRET not in outcome.model_dump_json()


# ---------- a request that no run finished ----------
def test_nothing_done_for_a_request_with_a_cut_adds_the_notice() -> None:
    outcome = nothing_done("T-1", "it", is_secret_cut=True)

    assert outcome.employee_message == f"{LAST_RESORT_MESSAGE} {CUT_SECRET_NOTICE}"
