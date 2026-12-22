"""M14 with an invented model reply: what becomes of the reading. Every value is invented."""

from core import contracts as c
from tests.workflows.reader_model import Model
from workflows.it.evidence import Said
from workflows.it.history import history_reader

LEDGER = "the Quillon Ledger folder"
SAID = (
    Said(source_id="MSG-1", text="Lunch on Friday?"),
    Said(source_id="MSG-2", text="The ledger opened fine until Monday."),
)
OPENED = {"history": "worked_before", "text": 1, "quote": "opened fine until Monday"}


def test_history_reading_becomes_a_claim_on_the_text_it_points_to() -> None:
    claim = history_reader(Model(OPENED))(LEDGER, SAID)

    span = c.Span(source_id="MSG-2", quote="opened fine until Monday")
    assert claim == c.HistoryClaim(history="worked_before", span=span)


def test_history_that_no_text_states_is_no_claim() -> None:
    nothing = {"history": "unknown", "text": None, "quote": None}

    assert history_reader(Model(nothing))(LEDGER, SAID) is None


def test_history_from_a_text_that_was_not_given_is_no_claim() -> None:
    assert history_reader(Model({**OPENED, "text": 2}))(LEDGER, SAID) is None


def test_history_is_no_claim_when_the_model_fails() -> None:
    assert history_reader(Model(None))(LEDGER, SAID) is None


def test_history_of_an_employee_who_wrote_nothing_asks_no_model() -> None:
    model = Model(OPENED)

    history_reader(model)(LEDGER, ())

    assert model.asked == []


def test_history_reader_is_given_the_resource_and_each_text_by_its_number() -> None:
    model = Model(OPENED)

    history_reader(model)(LEDGER, SAID)

    [call] = model.asked
    assert call.input == (
        "<resource>the Quillon Ledger folder</resource>\n"
        '<text number="0">\nLunch on Friday?\n</text>\n'
        '<text number="1">\nThe ledger opened fine until Monday.\n</text>'
    )
