"""How the register recognises a private string in outgoing text (§5.4). Every string here is invented."""

import pytest

from core.gateway.airlock import Register

PLACE = "Quillfern Lattice"


def _holding(*private: str) -> Register:
    register = Register()
    for text in private:
        register.add(text)
    return register


@pytest.mark.parametrize(
    "written",
    [
        "QUILLFERN LATTICE",
        "Quillfern\nLattice",
        "Quillfern   Lattice",
        "Quillfern_Lattice",
        "Quillf\u0435rn Lattice",
        "Quill\u200bfern Lattice",
    ],
    ids=["capitals", "line_break", "spaces", "underscore", "look_alike_letter", "invisible_character"],
)
def test_found_in_same_words_written_another_way_is_found(written: str) -> None:
    assert _holding(PLACE).found_in(f"Please book {written} today.")


def test_found_in_one_word_title_in_lower_case_is_not_found() -> None:
    # Measured on the development data: matched in any capitals, a one-word subject blocked honest quotes.
    assert not _holding("Review").found_in("Access to review tools")


def test_found_in_one_word_secret_in_other_capitals_is_found() -> None:
    register = Register()
    register.add_secret("Heron42lake")

    assert register.found_in("the word is HERON42LAKE")


def test_found_in_number_that_is_part_of_a_date_is_not_found() -> None:
    assert not _holding("2031").found_in("Out on 2031-03-20")


def test_found_in_number_on_its_own_is_found() -> None:
    assert _holding("2031").found_in("The code is 2031.")


@pytest.mark.parametrize("kept", ["2031-03-20", "09:30", "2031-03-20T09:30:00Z"], ids=str)
def test_found_in_day_of_a_withheld_row_is_not_found(kept: str) -> None:
    # The airlock lets the day and the times of a private event out, so they are not private.
    assert not _holding(kept).found_in(f"Week entry {kept}")


MESSAGE = "Bring the blue folder to Marrow Lane before the hearing on Friday"


def test_found_in_part_of_a_long_message_is_found() -> None:
    assert _holding(MESSAGE).found_in("Note: blue folder to Marrow Lane before noon")


def test_found_in_five_common_words_of_a_long_message_is_not_found() -> None:
    assert not _holding("Can you send me the plan for Marrow Lane").found_in("Can you send me the hours")


@pytest.mark.parametrize(
    "escaped", [r"Quillfern\nLattice", r"Quillf\u0065rn Lattice"], ids=["line_break", "letter"]
)
def test_found_in_words_behind_json_escapes_is_found(escaped: str) -> None:
    # A citation quotes a whole record as JSON text.
    assert _holding(PLACE).found_in(f'{{"text": "{escaped}"}}')


@pytest.mark.parametrize("outbound", ["see \U0001f9b7", "see nothing"], ids=["there", "not_there"])
def test_found_in_title_of_symbols_is_found(outbound: str) -> None:
    assert _holding("\U0001f9b7").found_in(outbound) == ("\U0001f9b7" in outbound)
