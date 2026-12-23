"""The egress scan on values built by hand. Every name, place and secret here is invented."""

import pytest

from core.gateway.airlock import Register
from core.gateway.egress import cleaned, scan
from core.ports.telemetry import Value

PRIVATE = "Quillfern Lattice"


def _register() -> Register:
    register = Register()
    register.add(PRIVATE)
    return register


# ---------- what the register holds ----------
def test_scan_draft_with_a_private_string_names_its_field() -> None:
    draft = {"week": "2031-03-03", "entries": [{"code": "C-1", "minutes": 60}, {"code": f"see {PRIVATE}"}]}

    assert scan(draft, _register()) == ("entries.1.code",)


def test_scan_draft_with_nothing_private_finds_nothing() -> None:
    assert scan({"entries": [{"code": "C-1", "minutes": 60}], "note": None}, _register()) == ()


def test_scan_text_on_its_own_with_a_private_string_is_a_hit() -> None:
    assert scan(f"About {PRIVATE}.", _register()) == ("text",)


# ---------- what looks like a secret ----------
def test_scan_text_with_an_unregistered_password_is_a_hit() -> None:
    assert scan({"summary": "The password is Heron42lake."}, Register()) == ("summary",)


@pytest.mark.parametrize("field", ["option_id", "charge_code", "queue", "existing_ticket", "request_ref"])
def test_scan_id_that_looks_like_a_password_is_not_a_hit(field: str) -> None:
    assert scan({field: "Harbour9Desk"}, Register()) == ()


def test_scan_id_in_a_list_that_looks_like_a_password_is_not_a_hit() -> None:
    assert scan({"open_items": ["Harbour9Desk"]}, Register()) == ()


def test_scan_id_field_that_holds_a_sentence_is_read_as_text() -> None:
    assert scan({"queue": "the password is Heron42lake"}, Register()) == ("queue",)


def test_scan_id_that_the_register_holds_is_a_hit() -> None:
    register = Register()
    register.add("Marrowgate")

    assert scan({"queue": "Marrowgate"}, register) == ("queue",)


CLAUSE = "The password is Heron42lake in every example of this policy."


def test_scan_company_text_about_passwords_is_not_a_hit() -> None:
    # Measured: the patterns took a clause of the IT policy for a secret in all 12 IT development requests.
    assert scan(CLAUSE, Register(), company=True) == ()


def test_scan_company_text_with_a_private_string_is_a_hit() -> None:
    assert scan(f"{CLAUSE} {PRIVATE}", _register(), company=True) == ("text",)


# ---------- what a span may show ----------
def test_cleaned_span_attributes_show_the_marker_in_place_of_a_private_value() -> None:
    attributes: dict[str, Value] = {
        "assistant.rule": "hold",
        "assistant.output": f"at {PRIVATE}",
        "assistant.attempts": 2,
    }

    assert cleaned(attributes, _register()) == {**attributes, "assistant.output": "[withheld]"}


def test_cleaned_list_attribute_loses_only_its_private_item() -> None:
    assert cleaned({"ids": ("N-1", PRIVATE)}, _register()) == {"ids": ("N-1", "[withheld]")}
