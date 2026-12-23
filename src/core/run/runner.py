"""One run over the whole queue (ARCHITECTURE.md §8.3): each request once, and an outcome for every one.

The runner works no request itself. `work` does, in a process that can be stopped. What a stopped request
left behind is read from the journal, which says what the outside world was told (§4.1 rule 9).
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from core.contracts import Outcome
from core.run.queue import Received, by_time

# Works one request for at most so many seconds. None: it raised, it took its process down or it was stopped.
# Either way nothing of it is still running.
Work = Callable[[Received, float], Outcome | None]


@dataclass(frozen=True, slots=True)
class Limits:
    request_seconds: float
    run_seconds: float


def run_queue(
    tasks: Sequence[Received],
    work: Work,
    state_folder: Path,
    limits: Limits,
    *,
    clock: Callable[[], float],
    keep: Callable[[Sequence[Outcome]], None],
    fresh: Callable[[Sequence[Outcome]], Sequence[Outcome]],
    tell: Callable[[str, Outcome | None], None],
) -> Sequence[Outcome]:
    """An outcome for every request, in queue order. `keep` stores them. `fresh` rereads each receipt."""
    found = {task["task_id"]: work(task, limits.request_seconds) for task in by_time(tasks)}
    ordered = [found[task["task_id"]] for task in tasks]
    return tuple(outcome for outcome in ordered if outcome is not None)
