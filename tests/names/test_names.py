"""Which record's name holds the most of an employee's words. Every name is invented."""

import pytest

from core.names import Known, agreed, best_fit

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


# ---------- a client's name ----------
# Two projects for one client. Only the first carries the client's name.
PIPES = Known("P-PIPES", ("Wrenfield Pipe Survey",), client="Wrenfield Water")
PUMPS = Known("P-PUMPS", ("Pump Data Rebuild", "Ember count"), client="Wrenfield Water")


@pytest.mark.parametrize(
    "words",
    ["Wrenfield", "more Wrenfield work", "Wrenfield follow-up", "Wrenfield Water"],
    ids=["alone", "with an ordinary word", "with a word in two parts", "whole"],
)
def test_best_fit_clients_name_is_a_tie_between_that_clients_projects(words: str) -> None:
    assert best_fit(words, (PIPES, PUMPS)) is None


@pytest.mark.parametrize(
    ("words", "record_id"),
    [
        ("the Wrenfield survey", "P-PIPES"),
        ("the pump one for Wrenfield", "P-PUMPS"),
        ("Ember, Wrenfield Water", "P-PUMPS"),
    ],
    ids=["its name", "its name and the client's", "a former name and the client's"],
)
def test_best_fit_word_beside_the_clients_name_tells_its_projects_apart(words: str, record_id: str) -> None:
    assert best_fit(words, (PIPES, PUMPS)) == record_id


@pytest.mark.parametrize("only", [PIPES, PUMPS], ids=["in the project's name too", "not in its name"])
def test_best_fit_clients_name_does_not_choose_the_only_project_of_that_client(only: Known) -> None:
    assert best_fit("a new Wrenfield app", (only, GLAZE)) is None


# ---------- the pick of a model ----------
@pytest.mark.parametrize(
    ("words", "index", "record_id"),
    [("Tallow Audit", 0, "R-KILN"), ("Tallow Audit", 1, None), ("Tallow Audit", None, None)],
    ids=["the one that fits best", "another one", "no pick"],
)
def test_agreed_is_the_pick_only_when_no_other_record_fits_as_well(
    words: str, index: int | None, record_id: str | None
) -> None:
    assert agreed(words, RECORDS, lambda: index) == record_id


@pytest.mark.parametrize("words", ["Tallow", "the furnace"], ids=["a tie", "no word in a name"])
def test_agreed_does_not_ask_the_model_for_a_pick_it_could_not_take(words: str) -> None:
    def never() -> int:
        raise AssertionError("no pick can be taken here")

    assert agreed(words, RECORDS, never) is None
