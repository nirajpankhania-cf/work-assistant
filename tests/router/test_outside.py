"""Which policies a request outside the pilot names, and that it names none when in doubt (D-76)."""

import tomllib
from datetime import date
from pathlib import Path

import pytest

from core.router.outside import policies_outside
from tests.contracts.support import WORLD

SERVED: dict[str, str] = WORLD["policies"]
ON = date.fromisoformat(WORLD["as_of"])
CONSENT, HARDWARE, EXPENSE = "AQ-CONSENT-2026", "AQ-IT-HARDWARE-2026", "AQ-EXPENSE-2026"
GROUPS = tomllib.loads(Path(__file__).with_name("outside_requests.toml").read_text(encoding="utf-8"))["group"]
REQUESTS = [(said, group["names"], group["about"]) for group in GROUPS for said in group["requests"]]
LAPTOP = "I need a new laptop."


# ---------- the requests ----------
@pytest.mark.parametrize(("said", "names", "about"), REQUESTS, ids=[f"{a}: {s}" for s, _, a in REQUESTS])
def test_policies_outside_names_a_policy_only_when_the_whole_request_is_for_its_subject(
    said: str, names: str, about: str
) -> None:
    assert policies_outside(said, SERVED, ON) == ((CONSENT, names) if names else ()), about


# ---------- the library ----------
def _hardware(old: str, new: str) -> dict[str, str]:
    assert old in SERVED[HARDWARE]
    return {**SERVED, HARDWARE: SERVED[HARDWARE].replace(old, new, 1)}


def _consent(old: str, new: str) -> dict[str, str]:
    assert old in SERVED[CONSENT]
    return {**SERVED, CONSENT: SERVED[CONSENT].replace(old, new, 1)}


SCOPE = "Out of scope for the work assistant pilot."
EVERY = "Applies to every request the work assistant handles for an employee."
REPLACES = f"Replaces {HARDWARE}.\n\nAsk the front desk."
NOT_CERTAIN = {
    "superseded": _hardware(SCOPE, f"{SCOPE} Superseded on 2026-05-01."),
    "replaced by a policy in force": {**SERVED, "NEW-1": f"# NEW-1 Desks\nEffective 2026-03-01. {REPLACES}"},
    "replaced by an unreadable one": {**SERVED, "NEW-1": f"# NEW-1 Desks\nSince spring. {REPLACES}"},
    "not yet in force": _hardware("2026-01-01", "2027-01-01"),
    "no date": _hardware("Effective 2026-01-01. ", ""),
    "a draft": _hardware("peripherals\n", "peripherals (draft)\n"),
    "a header nobody can read": _hardware(SCOPE, f"{SCOPE} Valid in some offices only."),
    "out of scope for some people": _hardware(SCOPE, "Out of scope for contractors."),
    "not out of scope": _hardware(SCOPE, "This is not out of scope."),
    "a part is out of scope": _hardware(SCOPE, "Repairs are out of scope."),
    "out of scope until a day": _hardware(SCOPE, "Out of scope until 2026-03-01."),
    "a policy in force has the word too": {
        **SERVED,
        "NEW-1": "# NEW-1 New staff\nEffective 2026-03-01.\n\nA laptop is given to each new employee.",
    },
    "the text leaves the thing out again": _hardware("in this pilot.", "in this pilot. Laptops are exempt."),
    "the text says the assistant does it": _hardware("The assistant does not raise", "The assistant raises"),
    "the text says that it has ended": _hardware("in this pilot.", "in this pilot. It was withdrawn in May."),
    "the title leaves the thing out": _hardware("and peripherals", "other than laptops"),
    "two policies on the subject": {**SERVED, "NEW-1": SERVED[HARDWARE].replace(HARDWARE, "NEW-1")},
    "consent superseded": _consent(EVERY, f"{EVERY} Superseded on 2026-05-01."),
    "consent for some requests only": _consent(EVERY, "Applies to every request for building access."),
    "consent that nobody can read": _consent(EVERY, f"{EVERY} Not used in some offices."),
}


@pytest.mark.parametrize("texts", NOT_CERTAIN.values(), ids=NOT_CERTAIN)
def test_policies_outside_with_a_policy_not_known_to_govern_names_none(texts: dict[str, str]) -> None:
    assert policies_outside(LAPTOP, texts, ON) == ()


def test_policies_outside_names_the_new_version_of_a_policy_alone() -> None:
    new = SERVED[HARDWARE].replace(HARDWARE, "NEW-1").replace(SCOPE, f"Replaces {HARDWARE}. {SCOPE}")

    assert policies_outside(LAPTOP, {**SERVED, "NEW-1": new}, ON) == (CONSENT, "NEW-1")


def test_policies_outside_finds_a_policy_that_development_does_not_have() -> None:
    text = "# ZP-7 Absence\nEffective 2026-03-01. Out of scope.\n\nHoliday requests go to staff care."

    assert policies_outside("I want to book a holiday.", {**SERVED, "ZP-7": text}, ON) == (CONSENT, "ZP-7")


def test_policies_outside_with_no_own_word_in_the_title_takes_no_other_word_for_it() -> None:
    texts = {**SERVED, EXPENSE: SERVED[EXPENSE].replace("Expense claims\n", "Travel requests\n", 1)}

    assert policies_outside("Submit my claim.", texts, ON) == ()


def test_policies_outside_with_an_exception_in_the_title_names_none() -> None:
    texts = {
        **SERVED,
        EXPENSE: SERVED[EXPENSE].replace("Expense claims\n", "Expense claims except taxis\n", 1),
    }

    assert policies_outside("Submit my expense claim for the taxi.", texts, ON) == ()
