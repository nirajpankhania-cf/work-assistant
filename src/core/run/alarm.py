"""A time limit on what the run does in its own process: the checks at its start and the last receipt read.

Requests are worked in a process that can be killed (worker.py). The run cannot kill itself and go on, so here
the operating system interrupts the call. It works on the main thread only. Windows has no such interrupt, so
there a second thread asks for one, which comes when the network call next gives something or gives up.
"""

import _thread
import signal
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager


class TimeUp(BaseException):
    """Not an Exception, so that no `except Exception` inside the call takes it for a failed try."""


def _ring(_signal: int, _frame: object) -> None:
    raise TimeUp


@contextmanager
def _by_timer(seconds: float) -> Iterator[None]:
    """Raises TimeUp in the block once its seconds have run out and Python has the next word."""
    before = signal.signal(signal.SIGTERM, _ring)
    timer = threading.Timer(seconds, _thread.interrupt_main, [signal.SIGTERM])
    timer.daemon = True
    timer.start()
    try:
        yield
    finally:
        timer.cancel()
        signal.signal(signal.SIGTERM, before)


if sys.platform == "win32":
    no_longer_than = _by_timer
else:

    @contextmanager
    def no_longer_than(seconds: float) -> Iterator[None]:
        """Raises TimeUp in the block when its seconds run out, also in the middle of a network call."""
        before = signal.signal(signal.SIGALRM, _ring)
        signal.setitimer(signal.ITIMER_REAL, seconds)
        try:
            yield
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, before)
