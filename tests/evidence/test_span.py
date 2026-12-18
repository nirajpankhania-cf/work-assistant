"""The span check: a fact is kept only when its quote is in the source it was read from (§2.2)."""

from core.agents.evidence import is_quoted_from

SOURCE = "An hour and a half on the harbour survey, then some filing."

# ---------- is_quoted_from ----------


def test_is_quoted_from_exact_substring_passes() -> None:
    assert is_quoted_from("An hour and a half on the harbour survey", SOURCE)


def test_is_quoted_from_one_character_off_fails() -> None:
    assert not is_quoted_from("An hour and a half on the harbor survey", SOURCE)


def test_is_quoted_from_text_of_another_source_fails() -> None:
    assert not is_quoted_from("Two hours of filing for the pier audit", SOURCE)


def test_is_quoted_from_empty_quote_fails() -> None:
    assert not is_quoted_from("", SOURCE)
