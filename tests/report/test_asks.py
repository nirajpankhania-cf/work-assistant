"""How many model asks needed a fallback or failed, and when that is too many (§8.3, D-91)."""

from datetime import timedelta
from pathlib import Path

import pytest

from core.report.ops import asks_in
from tests.report.asked import (
    CLEAN,
    FAILED,
    FAILED_AFTER_FALLBACKS,
    FOUR_FALLBACKS,
    NOON,
    ONE_FALLBACK,
    leave_asks,
)


# ---------- the count ----------
def test_asks_in_an_ask_with_four_fallback_lines_is_one_affected_ask(tmp_path: Path) -> None:
    found = asks_in([leave_asks(tmp_path, CLEAN, FOUR_FALLBACKS).lines])

    assert (found.total, found.affected) == (2, 1)


def test_asks_in_an_ask_that_failed_with_no_fallback_line_is_affected(tmp_path: Path) -> None:
    found = asks_in([leave_asks(tmp_path, CLEAN, FAILED).lines])

    assert (found.total, found.affected) == (2, 1)


def test_asks_in_a_failed_ask_with_fallback_lines_is_one_affected_ask(tmp_path: Path) -> None:
    assert asks_in([leave_asks(tmp_path, FAILED_AFTER_FALLBACKS).lines]).affected == 1


def test_asks_in_two_files_with_the_same_ids_keeps_their_fallbacks_apart(tmp_path: Path) -> None:
    one, other = leave_asks(tmp_path, CLEAN, task_id="T-1"), leave_asks(tmp_path, ONE_FALLBACK, task_id="T-2")

    found = asks_in([one.lines, other.lines])

    assert (found.total, found.affected) == (2, 1)


def test_asks_in_an_ask_whose_line_is_there_twice_is_one_ask(tmp_path: Path) -> None:
    lines = leave_asks(tmp_path, FAILED).lines

    found = asks_in([(*lines, *lines)])

    assert (found.total, found.affected) == (1, 1)


def test_asks_in_no_file_is_no_ask() -> None:
    found = asks_in([])

    assert (found.total, found.share, found.too_many) == (0, 0, False)


def test_asks_in_counts_only_the_asks_that_are_wanted(tmp_path: Path) -> None:
    first = leave_asks(tmp_path, ONE_FALLBACK, task_id="T-1")
    then = leave_asks(tmp_path, CLEAN, task_id="T-2", started=NOON + timedelta(seconds=1))

    found = asks_in([first.lines, then.lines], lambda ask: ask.started > NOON.isoformat())

    assert (found.total, found.affected) == (1, 0)


# ---------- when it is too many ----------
@pytest.mark.parametrize(
    ("affected", "total", "too_many"),
    [(2, 2, False), (3, 30, False), (3, 29, True), (4, 40, False), (3, 3, True), (5, 49, True)],
    ids=["2 of 2", "3 of 30", "3 of 29", "4 of 40", "3 of 3", "5 of 49"],
)
def test_asks_in_is_too_many_above_a_tenth_and_from_three(
    tmp_path: Path, affected: int, total: int, too_many: bool
) -> None:
    asks = leave_asks(tmp_path, *[ONE_FALLBACK] * affected, *[CLEAN] * (total - affected))

    assert asks_in([asks.lines]).too_many is too_many
