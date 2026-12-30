"""What the served policies say about a request outside the pilot (D-74). Every policy here is invented."""

from datetime import date

import pytest

from core.router.outside import OutsidePolicy, outside_policies

ON = date(2031, 3, 14)
HOLIDAYS = (
    "# ZP-7 Holidays\nEffective 2031-01-01. Out of scope for the work assistant pilot.\n\n"
    "Holidays are booked by post,\nwith a stamp."
)
EVERY = "# ZP-1 Records\nEffective 2031-01-01. Applies to every request.\n\n1. Keep a record of each."
TEXTS = {"ZP-1": EVERY, "ZP-7": HOLIDAYS}


def test_outside_policies_lists_a_policy_that_says_it_is_out_of_scope_with_what_it_says() -> None:
    listed = outside_policies(TEXTS, ON).ruling

    assert listed == (OutsidePolicy("ZP-7", "Holidays", "Holidays are booked by post, with a stamp."),)


NOT_LISTED = {
    "says it of some people only": "Effective 2031-01-01. Out of scope for contractors.",
    "superseded": "Superseded by ZP-8. Out of scope for this pilot.",
    "not yet in force": "Effective 2032-01-01. Out of scope for this pilot.",
    "no date": "Out of scope for this pilot.",
    "a header not understood": "Effective 2031-01-01. Out of scope for this pilot. Perhaps.",
    "in scope": "Effective 2031-01-01.",
}


@pytest.mark.parametrize("header", NOT_LISTED.values(), ids=NOT_LISTED)
def test_outside_policies_lists_no_policy_that_is_not_surely_out_of_scope_today(header: str) -> None:
    text = f"# ZP-7 Holidays\n{header}\n\nHolidays are booked by post."

    assert outside_policies({"ZP-1": EVERY, "ZP-7": text}, ON).ruling == ()


def test_outside_policies_gives_the_policies_in_force_that_apply_to_every_request() -> None:
    texts = {
        **TEXTS,
        "ZP-2": EVERY.replace("ZP-1", "ZP-2").replace("2031-01-01", "2032-01-01"),
        "ZP-3": EVERY.replace("ZP-1", "ZP-3").replace("every request", "every request for a room"),
    }

    assert outside_policies(texts, ON).for_every_request == ("ZP-1",)


def test_outside_policies_does_not_take_a_policy_that_is_out_of_scope_for_one_for_every_request() -> None:
    both = HOLIDAYS.replace("Out of scope", "Applies to every request. Out of scope")

    assert outside_policies({"ZP-7": both}, ON).for_every_request == ()
