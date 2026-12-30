"""M5 with an invented model reply: what becomes of the reading. Every value is invented."""

from datetime import time
from typing import Any

import pytest

from core import contracts as c
from core.records import PreferenceNote
from tests.workflows.reader_model import Model
from workflows.travel.evidence import Stated
from workflows.travel.preferences import preference_reader

NOTE = PreferenceNote(source_id="PREF-7", employee_id="E-7", text="Nothing that leaves ahead of 07:40.")
QUOTE = "Nothing that leaves ahead of 07:40"
LIMIT = {"kind": "earliest_departure", "time": "07:40", "quote": QUOTE}


def test_preference_reading_becomes_limits_quoted_from_the_note() -> None:
    reply = {"prefer_refundable": True, "refundable_quote": None, "limits": [LIMIT]}

    read = preference_reader(Model(reply))(NOTE)

    span = c.Span(source_id="PREF-7", quote=QUOTE)
    limit = c.PreferenceConstraint(kind="earliest_departure", time=time(7, 40), span=span)
    stated = c.Preferences(source_id="PREF-7", prefer_refundable=True, constraints=(limit,))
    assert read == Stated(preferences=stated)


@pytest.mark.parametrize("wished", [True, False], ids=["for", "against"])
@pytest.mark.parametrize("quote", ["Nothing that leaves", "", "never written", None])
def test_preference_reading_keeps_the_wish_whatever_its_quote_is(wished: bool, quote: str | None) -> None:
    # The wish decides the trip and its quote only a citation, so the two are never held against each other.
    reply: dict[str, Any] = {"prefer_refundable": wished, "refundable_quote": quote, "limits": []}

    read = preference_reader(Model(reply))(NOTE)

    stated = c.Preferences(source_id="PREF-7", prefer_refundable=wished)
    assert read == Stated(preferences=stated, refundable_quote=quote)


def test_preferences_are_unread_when_the_model_fails() -> None:
    assert preference_reader(Model(None))(NOTE) is None


def test_preference_reader_is_given_the_words_of_the_note() -> None:
    model = Model({"prefer_refundable": False, "refundable_quote": None, "limits": []})

    preference_reader(model)(NOTE)

    assert [call.input for call in model.asked] == ["<note>\nNothing that leaves ahead of 07:40.\n</note>"]
