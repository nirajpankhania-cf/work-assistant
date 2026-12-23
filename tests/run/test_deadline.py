"""A time limit on the work the run does in its own process."""

import time

import pytest

from core.run.deadline import TimeUp, no_longer_than


def _never_answers(until: float) -> None:
    """A call that catches every error and tries again, as the reader's ladder does. Bounded for the test."""
    while time.monotonic() < until:
        try:
            time.sleep(0.5)
        except Exception:
            continue


def test_no_longer_than_ends_a_call_whose_errors_are_caught_inside_it() -> None:
    with pytest.raises(TimeUp), no_longer_than(0.05):
        _never_answers(until=time.monotonic() + 2)
