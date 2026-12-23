"""A clock the test moves, for the time limit of a task (ARCHITECTURE.md §8.3)."""

from core.run.deadline import Deadline

LIMIT = 240.0


class Clock:
    """Says the time it is told to say."""

    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def run_out(self) -> None:
        self.now += LIMIT

    def deadline(self) -> Deadline:
        return Deadline(self, LIMIT)
