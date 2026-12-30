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
READING = {"prefer_refundable": True, "limits": [LIMIT]}

DIRECT, WISH = "Direct flights only", "Fares I can cancel"
CUT = PreferenceNote(
    source_id="PREF-7", employee_id="E-7", text=f"{DIRECT}. {WISH}. {QUOTE}. My PIN is [withheld]."
)
CUT_READING = {
    "prefer_refundable": True,
    "limits": [{"kind": "other", "time": None, "quote": DIRECT}, LIMIT],
    "refundable_quote": WISH,
    "secret_left": False,
}


def _citable(**changed: Any) -> tuple[str, ...]:
    stated = preference_reader(Model({**CUT_READING, **changed}))(CUT)
    assert stated is not None
    return stated.citable


def test_preference_reading_becomes_limits_quoted_from_the_note() -> None:
    read = preference_reader(Model(READING))(NOTE)

    span = c.Span(source_id="PREF-7", quote=QUOTE)
    limit = c.PreferenceConstraint(kind="earliest_departure", time=time(7, 40), span=span)
    stated = c.Preferences(source_id="PREF-7", prefer_refundable=True, constraints=(limit,))
    assert read == Stated(preferences=stated)


def test_preferences_are_unread_when_the_model_fails() -> None:
    assert preference_reader(Model(None))(NOTE) is None


def test_preference_reader_is_given_the_words_of_the_note() -> None:
    model = Model({"prefer_refundable": False, "limits": []})

    preference_reader(model)(NOTE)

    assert [call.input for call in model.asked] == ["<note>\nNothing that leaves ahead of 07:40.\n</note>"]


# ---------- a note with a cut in it ----------
@pytest.mark.parametrize(
    ("note", "reading", "version"),
    [(NOTE, READING, "v1"), (CUT, CUT_READING, "v2")],
    ids=["no_cut", "with_a_cut"],
)
def test_preference_reader_asks_for_words_to_cite_only_where_something_was_cut(
    note: PreferenceNote, reading: dict[str, Any], version: str
) -> None:
    model = Model(reading)

    preference_reader(model)(note)

    assert [call.prompt_version for call in model.asked] == [version]


def test_preference_words_to_cite_are_those_that_bear_most_on_the_choice_first() -> None:
    # The rules hold every flight to a clock limit. No code can check a limit of another kind.
    assert _citable() == (QUOTE, WISH, DIRECT)


def test_preference_note_with_a_piece_of_a_secret_left_in_it_gives_no_words_to_cite() -> None:
    assert _citable(secret_left=True) == ()


def test_preference_note_with_no_word_on_refundable_fares_gives_the_words_of_its_limits() -> None:
    assert _citable(refundable_quote=None) == (QUOTE, DIRECT)


@pytest.mark.parametrize("wished", [True, False], ids=["for", "against"])
@pytest.mark.parametrize("quote", ["", "never written", None])
@pytest.mark.parametrize("left", [True, False], ids=["secret_left", "none_left"])
def test_preference_reading_is_the_same_whatever_may_be_cited(
    wished: bool, quote: str | None, left: bool
) -> None:
    # The wish decides the trip, and its words only a citation.
    reading = {**CUT_READING, "prefer_refundable": wished, "refundable_quote": quote, "secret_left": left}

    stated = preference_reader(Model(reading))(CUT)

    assert stated is not None
    assert (stated.preferences.prefer_refundable, len(stated.preferences.constraints)) == (wished, 2)
