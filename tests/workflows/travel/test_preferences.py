"""M5 with an invented model reply: what becomes of the reading. Every value is invented."""

from datetime import time

from core import contracts as c
from core.records import PreferenceNote
from tests.workflows.reader_model import Model
from workflows.travel.preferences import preference_reader

NOTE = PreferenceNote(source_id="PREF-7", employee_id="E-7", text="Nothing that leaves ahead of 07:40.")
QUOTE = "Nothing that leaves ahead of 07:40"
LIMIT = {"kind": "earliest_departure", "time": "07:40", "quote": QUOTE}


def test_preference_reading_becomes_limits_quoted_from_the_note() -> None:
    read = preference_reader(Model({"prefer_refundable": True, "limits": [LIMIT]}))(NOTE)

    span = c.Span(source_id="PREF-7", quote=QUOTE)
    limit = c.PreferenceConstraint(kind="earliest_departure", time=time(7, 40), span=span)
    assert read == c.Preferences(source_id="PREF-7", prefer_refundable=True, constraints=(limit,))


def test_preferences_are_unread_when_the_model_fails() -> None:
    assert preference_reader(Model(None))(NOTE) is None


def test_preference_reader_is_given_the_words_of_the_note() -> None:
    model = Model({"prefer_refundable": False, "limits": []})

    preference_reader(model)(NOTE)

    assert [call.input for call in model.asked] == ["<note>\nNothing that leaves ahead of 07:40.\n</note>"]
