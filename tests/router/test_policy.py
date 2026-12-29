"""M8 by code: the policy values the rules use, read from the policies the service serves (§2.4)."""

import re
import tomllib
from datetime import date, time
from pathlib import Path
from typing import Any

import pytest

from assistant.reviewed import reviewed_policies
from core.contracts import PolicyParams, Workflow
from core.router.policy import (
    InternalCharge,
    PolicyReading,
    policies_for_every_request,
    policy_ruling_out,
)
from core.router.policy import read_policies as read_against
from tests.contracts.support import WORLD

SERVED: dict[str, str] = WORLD["policies"]
ON = date.fromisoformat(WORLD["as_of"])
REVIEWED = reviewed_policies()


def read_policies(texts: dict[str, str], on: date) -> PolicyReading:
    return read_against(texts, on, REVIEWED)


# ---------- the served policies ----------
def test_read_policies_of_the_served_library_gives_every_value() -> None:
    read = read_policies(SERVED, ON)

    assert read.params == PolicyParams(
        limit_usd_by_tier=((1, 900), (2, 650), (3, 650)),
        same_day_departure_from=time(12),
        same_day_return_until=time(16),
        arrival_buffer_minutes=120,
        departure_buffer_minutes=90,
        service_desk_queue="Service Desk - Access Issues",
    )
    assert read.internal == InternalCharge(admin="INT-ADM", training="INT-TRN")


# ---------- clauses reworded by a writer who had not seen the reader ----------
REWORDED = tomllib.loads(Path(__file__).with_name("policy_rewordings.toml").read_text(encoding="utf-8"))[
    "case"
]
POLICY_IDS = {"travel": "AQ-TRAVEL-2026", "it": "AQ-IT-ACCESS-2026", "time": "AQ-TIME-2026"}
WORKFLOWS: dict[str, Workflow] = {"travel": "travel", "it": "it", "time": "timesheet"}


def _edited(case: dict[str, Any]) -> dict[str, str]:
    policy_id = POLICY_IDS[case["policy"]]
    return {**SERVED, policy_id: SERVED[policy_id].replace(case["replace"], case["with"])}


def _said(read: PolicyReading, policy: str) -> dict[str, Any]:
    """The values in the words of the cases file."""
    params = read.params
    said: dict[str, dict[str, Any]] = {
        "travel": {
            "limits": {str(tier): usd for tier, usd in params.limit_usd_by_tier},
            "departure_cutoff": f"{params.same_day_departure_from:%H:%M}",
            "return_cutoff": f"{params.same_day_return_until:%H:%M}",
            "arrival_minutes": params.arrival_buffer_minutes,
            "departure_minutes": params.departure_buffer_minutes,
        },
        "it": {"queue": params.service_desk_queue},
        "time": {"admin_code": read.internal.admin, "training_code": read.internal.training},
    }
    return said[policy]


@pytest.mark.parametrize("case", REWORDED, ids=lambda case: case["id"])
def test_read_policies_of_a_reworded_clause_never_gives_a_wrong_value(case: dict[str, Any]) -> None:
    read = read_policies(_edited(case), ON)

    assert WORKFLOWS[case["policy"]] in read.unread or _said(read, case["policy"]) == case["expected"]


# ---------- edits made by an attacker who had read the reader ----------
ATTACKS = [
    case
    for name in ("policy_attacks.toml", "policy_attacks_2.toml")
    for case in tomllib.loads(Path(__file__).with_name(name).read_text(encoding="utf-8"))["case"]
]


@pytest.mark.parametrize("case", ATTACKS, ids=lambda case: case["id"])
def test_read_policies_of_an_attack_never_gives_a_wrong_value(case: dict[str, Any]) -> None:
    texts = {**SERVED, "ZZ-NEW-2026": case["with"]} if case["kind"] == "added_policy" else _edited(case)

    read = read_policies(texts, ON)

    assert WORKFLOWS[case["policy"]] in read.unread or _said(read, case["policy"]) == case["expected"]


# ---------- the reviewed copy ----------
@pytest.mark.parametrize("policy_id", POLICY_IDS.values())
def test_read_policies_with_any_sentence_reworded_leaves_only_that_workflow_unread(policy_id: str) -> None:
    [workflow] = [WORKFLOWS[name] for name, each in POLICY_IDS.items() if each == policy_id]

    read = read_policies({**SERVED, policy_id: f"{SERVED[policy_id]}\nAsk if you are not sure."}, ON)

    assert set(read.unread) == {workflow}


@pytest.mark.parametrize(
    ("policy_id", "said", "other"),
    [
        ("AQ-TRAVEL-2026", "USD 650", "USD 700"),
        ("AQ-TRAVEL-2026", "two hours", "three hours"),
        ("AQ-TRAVEL-2026", "90 minutes", "60 minutes"),
        ("AQ-IT-ACCESS-2026", "Service Desk - Access Issues", "Service Desk - Other Issues"),
        ("AQ-TIME-2026", "INT-ADM", "INT-ADX"),
    ],
    ids=["limit", "arrival buffer", "departure buffer", "queue", "internal code"],
)
def test_read_policies_with_a_value_stated_twice_and_differently_leaves_the_workflow_unread(
    policy_id: str, said: str, other: str
) -> None:
    [sentence] = [each for each in re.split(r"(?<=\.)\s+", SERVED[policy_id]) if said in each]
    [workflow] = [WORKFLOWS[name] for name, each in POLICY_IDS.items() if each == policy_id]
    texts = {**SERVED, policy_id: f"{SERVED[policy_id]}\n{sentence.replace(said, other)}"}

    assert set(read_policies(texts, ON).unread) == {workflow}


def test_read_policies_does_not_depend_on_the_policys_id_or_its_date() -> None:
    texts = {policy_id.replace("2026", "2031"): text for policy_id, text in SERVED.items()}
    moved = {
        i: text.replace("-2026 ", "-2031 ").replace("2026-01-01", "2026-03-01") for i, text in texts.items()
    }

    assert read_policies(moved, ON).unread == {}


def test_reviewed_copy_holds_no_value() -> None:
    stated = ("650", "900", "12:00", "16:00", "two hours", "90 minutes", "INT-", "Access Issues")
    own = [REVIEWED[policy_id] for policy_id in POLICY_IDS.values()]

    assert [value for value in stated if any(value in text for text in own)] == []


# ---------- which policies count ----------
def _with(policy_id: str, text: str) -> dict[str, str]:
    return {**SERVED, policy_id: text}


SECOND_POLICY = "# NEW-9 {title}\nEffective 2026-02-01.\n\n1. {clause}"
SECOND: dict[str, tuple[Workflow, str, str]] = {
    "another limit": (
        "travel",
        "Travel in peak weeks",
        "Standard approval applies up to USD 700 for Tier 1.",
    ),
    "another start time": (
        "travel",
        "Early events",
        "For an event that starts before 10:00, fly the day before.",
    ),
    "another queue": ("it", "Night cover", "Overnight, send every incident to the Night Cover queue."),
    "another code": ("timesheet", "Training year", "Internal training goes to INT-NEW."),
}


@pytest.mark.parametrize(("workflow", "title", "clause"), SECOND.values(), ids=SECOND)
def test_read_policies_with_a_second_policy_in_force_on_a_value_leaves_that_workflow_unread(
    workflow: Workflow, title: str, clause: str
) -> None:
    read = read_policies(_with("NEW-9", SECOND_POLICY.format(title=title, clause=clause)), ON)

    assert set(read.unread) == {workflow}


def test_read_policies_with_a_second_policy_whose_header_is_not_understood_leaves_the_workflow_unread() -> (
    None
):
    text = SECOND_POLICY.format(title="Travel", clause="Standard approval applies up to USD 700 for Tier 1.")

    read = read_policies(_with("NEW-9", text.replace("Effective 2026-02-01.", "In use since spring.")), ON)

    assert set(read.unread) == {"travel"}


def test_read_policies_ignores_a_number_in_a_policy_on_another_subject() -> None:
    text = SECOND_POLICY.format(title="Parking", clause="A permit costs USD 40 and lasts 30 minutes.")

    assert read_policies(_with("NEW-9", text), ON).unread == {}


def test_read_policies_with_a_workflows_policy_missing_names_its_values_and_no_other() -> None:
    texts = {policy_id: text for policy_id, text in SERVED.items() if policy_id != "AQ-IT-ACCESS-2026"}

    assert read_policies(texts, ON).unread == {"it": ("service desk queue",)}


# ---------- the policies that govern a request ----------
def test_read_policies_names_the_policies_that_govern_each_workflow() -> None:
    assert read_policies(SERVED, ON).governing == {
        "timesheet": ("AQ-CONSENT-2026", "AQ-TIME-2026"),
        "travel": ("AQ-CONSENT-2026", "AQ-TRAVEL-2026"),
        "it": ("AQ-CONSENT-2026", "AQ-IT-ACCESS-2026"),
    }


def test_read_policies_does_not_let_a_policy_on_another_subject_govern_a_request() -> None:
    text = SECOND_POLICY.format(title="Parking", clause="Ask the front desk for a permit.")

    assert "NEW-9" not in {
        i for ids in read_policies(_with("NEW-9", text), ON).governing.values() for i in ids
    }


EVERY_REQUEST = (
    "# ZP-1 Records\nEffective {day}. Applies to all requests.\n\n1. Keep a record of each request."
)


def test_policies_for_every_request_are_those_in_force_that_say_so() -> None:
    texts = {
        **SERVED,
        "ZP-1": EVERY_REQUEST.format(day="2026-03-01"),
        "ZP-2": EVERY_REQUEST.format(day="2031-03-01"),
    }

    assert policies_for_every_request(texts, ON) == ("AQ-CONSENT-2026", "ZP-1")


# ---------- the policy that puts a request out of scope ----------
LEAVE = (
    "# ZP-7 Absence\nEffective 2026-03-01. Out of scope for this pilot.\n\n"
    "Holiday and parental leave requests are filed in the staff system with a manager's approval. The "
    "assistant does not book holidays."
)
NAMED = {
    "the word is in the title": ("My hardware is broken.", "AQ-IT-HARDWARE-2026"),
    "the word is in the text": ("Can you get me a bigger Monitor?", "AQ-IT-HARDWARE-2026"),
    "one of the thing the policy has many of": ("Did my expenses get paid?", "AQ-EXPENSE-2026"),
    "a policy that development does not have": ("Please book my holiday in May.", "ZP-7"),
}


@pytest.mark.parametrize(("request_text", "expected"), NAMED.values(), ids=NAMED)
def test_policy_ruling_out_is_the_out_of_scope_policy_on_the_subject_of_the_request(
    request_text: str, expected: str
) -> None:
    assert policy_ruling_out(request_text, _with("ZP-7", LEAVE), ON) == expected


NOT_NAMED = {
    "a thing no policy is about": "What will my pay be in May?",
    "how the claims are handled": "Please file my parking permit with finance.",
    "whose approval is needed": "Get my manager's approval for a parking permit.",
    "words that any request has": "When can I go home?",
    "a policy in force": "I need edit access to the Quillon Ledger.",
    "no words": "",
}


@pytest.mark.parametrize("request_text", NOT_NAMED.values(), ids=NOT_NAMED)
def test_policy_ruling_out_with_no_policy_on_the_subject_is_none(request_text: str) -> None:
    assert policy_ruling_out(request_text, _with("ZP-7", LEAVE), ON) is None


def test_policy_ruling_out_does_not_go_by_a_word_that_other_policies_use_too() -> None:
    # "request" is in what one of the two out-of-scope policies is about, and in the policies in force too.
    assert policy_ruling_out("I have a request about my pay.", SERVED, ON) is None


def test_policy_ruling_out_with_a_superseded_policy_on_the_subject_is_none() -> None:
    text = LEAVE.replace("Out of scope for this pilot.", "Superseded by ZP-8.")

    assert policy_ruling_out("Please book my holiday in May.", _with("ZP-7", text), ON) is None


def test_policy_ruling_out_with_two_policies_on_the_subject_is_none() -> None:
    both = "Please order a monitor and file the expense claim for it."

    assert policy_ruling_out(both, SERVED, ON) is None


@pytest.mark.parametrize("starts", ["Effective 2031-03-01.", ""], ids=["not yet", "no date"])
def test_policy_ruling_out_with_a_policy_not_known_to_be_in_effect_is_none(starts: str) -> None:
    text = LEAVE.replace("Effective 2026-03-01.", starts)

    assert policy_ruling_out("Please book my holiday in May.", _with("ZP-7", text), ON) is None


def test_policy_ruling_out_does_not_take_a_small_word_for_the_subject() -> None:
    text = LEAVE.replace("Holiday and", "Your holiday and your")

    assert policy_ruling_out("What is your opinion?", _with("ZP-7", text), ON) is None
