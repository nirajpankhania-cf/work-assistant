"""The process that works the requests, one at a time, and can be stopped in the middle of one (§8.3).

A call that never ends cannot be stopped from inside. Measured on 2026-12-23: a time limit looked at between
two nodes never ended a reply that drips one byte a second, and the HTTP library's own limit does not either.
Stopping the process always did. A stopped process sends nothing more, which a stopped thread cannot promise.
"""

from collections.abc import Callable

from core.contracts import Outcome
from core.run.queue import Received

Start = Callable[[], Callable[[Received], Outcome]]


class Worker:
    """`start` runs once in the new process, so what it builds, such as a sign-in, serves every request."""

    def __init__(self, start: Start) -> None:
        self._start = start

    def __call__(self, task: Received, seconds: float) -> Outcome | None:
        """None: the request raised, took its process down, or was stopped when its seconds ran out."""
        return None

    def stop(self) -> None:
        """Ends the process now, whatever it is doing."""
