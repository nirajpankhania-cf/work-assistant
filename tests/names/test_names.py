"""Which record's name holds the most of an employee's words. Every name is invented."""

import pytest

from core.names import Known, best_fit, holds_all

KILN = Known("R-KILN", ("Tallow Kiln Audit", "Ember count"))
GLAZE = Known("R-GLAZE", ("Tallow Glaze Study",))
STORE = Known("R-STORE", ("Orrery Code Repository",))
RECORDS = (KILN, GLAZE, STORE)


@pytest.mark.parametrize(
    ("words", "record_id"),
    [
        ("Tallow Audit", "R-KILN"),
        ("3h of drawings for the KILN project", "R-KILN"),
        ("the ember count", "R-KILN"),
        ("orrery repo", "R-STORE"),
        ("the glaze study, and not the kiln", "R-GLAZE"),
    ],
    ids=["a word left out", "in a sentence", "a former name", "the start of a word", "two words against one"],
)
def test_best_fit_is_the_record_with_the_most_of_the_words_in_one_name(words: str, record_id: str) -> None:
    assert best_fit(words, RECORDS) == record_id


@pytest.mark.parametrize(
    "words",
    ["Tallow", "kiln or glaze", "Tallowfield", "the orr files", "kiln count and glaze", "", "?"],
    ids=["in two", "one of each", "a longer word", "three letters", "words of two names", "none", "a mark"],
)
def test_best_fit_with_a_tie_or_no_word_in_a_name_is_none(words: str) -> None:
    assert best_fit(words, RECORDS) is None


@pytest.mark.parametrize(
    "words", ["the furnace", "Tallow's drawings"], ids=["no word", "a person's own thing"]
)
def test_best_fit_does_not_give_the_only_record_there_is_for_words_it_does_not_hold(words: str) -> None:
    assert best_fit(words, (KILN,)) is None


def test_best_fit_a_word_said_twice_counts_once() -> None:
    assert best_fit("kiln, kiln and glaze", RECORDS) is None


@pytest.mark.parametrize(
    ("words", "expected"),
    [("Tallow Audit", True), ("orrery repo", True), ("the kiln", False), ("kiln count", False), ("", False)],
    ids=["a word left out", "the start of a word", "a word of no name", "words of two names", "none"],
)
def test_holds_all_only_when_every_word_is_in_one_name(words: str, expected: bool) -> None:
    assert any(holds_all(words, each) for each in RECORDS) is expected
