"""The time limit of one task (ARCHITECTURE.md §8.3). It is asked between steps. No thread is stopped."""

from collections.abc import Callable

from core.contracts import Shape
from core.ports.model import ModelCall, ModelFailure, ModelPort, ModelReply


class Deadline:
    """Starts when it is made."""

    def __init__(self, clock: Callable[[], float], seconds: float) -> None:
        self._clock, self._ends = clock, clock() + seconds

    def passed(self) -> bool:
        return self._clock() >= self._ends


class ModelsUntil:
    """A ModelPort that makes no new call once the time is up. A call already made is left to end."""

    def __init__(self, models: ModelPort, deadline: Deadline) -> None:
        self._models, self._deadline = models, deadline

    def ask[OutputT: Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        if self._deadline.passed():
            raise ModelFailure(call.call_id, "timeout")
        return self._models.ask(call, output)
