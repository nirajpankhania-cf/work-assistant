"""The trace file of a request that asked models, written by the code that writes it in a run."""

from datetime import UTC, datetime
from pathlib import Path

from core.gateway.airlock import Register
from core.report.ops import Trace, trace_of
from core.telemetry.tracing import Tracing, note_fallback
from tests.journal.rows import TASK

NOON = datetime(2031, 3, 4, 12, tzinfo=UTC)

# One ask: how many fallback lines it left, and if it failed.
CLEAN, ONE_FALLBACK, FOUR_FALLBACKS = (0, False), (1, False), (4, False)
FAILED, FAILED_AFTER_FALLBACKS = (0, True), (4, True)


def leave_asks(folder: Path, *asks: tuple[int, bool], task_id: str = TASK, started: datetime = NOON) -> Trace:
    tracing = Tracing(now=lambda: started)
    with tracing.task(folder, task_id, 1, Register()):
        for fallbacks, failed in asks:
            with tracing.span("model", "M1") as ask:
                for _ in range(fallbacks):
                    note_fallback(tracing, "M1", 2)
                if failed:
                    ask.set({"assistant.error_kind": "timeout"})
    return trace_of(folder, task_id)
