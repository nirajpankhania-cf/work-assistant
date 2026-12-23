"""A time limit on what the run does in its own process: the checks at its start and the last receipt read.

Requests are worked in a process that can be killed (worker.py). The run cannot kill itself and go on, so here
the operating system interrupts the call. It works on the main thread only, and not on Windows.
"""

import signal
from collections.abc import Iterator
from contextlib import contextmanager


class TimeUp(BaseException):
    """Not an Exception, so that no `except Exception` inside the call takes it for a failed try."""


@contextmanager
def no_longer_than(seconds: float) -> Iterator[None]:
    """Raises TimeUp in the block when its seconds run out, also in the middle of a network call."""

    def ring(_signal: int, _frame: object) -> None:
        raise TimeUp

    before = signal.signal(signal.SIGALRM, ring)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)
