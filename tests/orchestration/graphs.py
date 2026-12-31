"""Scripted node bodies for the task graph, and what its checkpoint file holds afterwards.

A script gives each node its replies in order and fails loudly when a node is called once more than it has
replies. So the list of nodes that ran, and how many times each, is the whole verdict of a path test.
"""

import sqlite3
from collections.abc import Callable, Mapping, Sequence
from contextlib import closing
from pathlib import Path

from core.orchestration.graph import Bodies, Body, Update, run_to_end, task_graph
from core.orchestration.state import TaskState
from core.ports.telemetry import Telemetry

START = TaskState(task_id="T-1", employee_id="E-1", run_attempt=1)
Reply = Update | BaseException
# A clean task: one planned write, sealed, confirmed and written.
PLANNED: Update = {"action": "submit", "reason": "confirmed"}
WRITTEN: Update = {"write_status": "written", "receipt_ref": "R-1"}
CLEAN: Mapping[str, Sequence[Reply]] = {
    "frame": [{"workflow": "timesheet", "frame_id": "frame-1"}],
    "gather": [{}],
    "specialist": [{"proposal_id": "proposal-1"}],
    "ask": [],
    "route": [PLANNED, {**PLANNED, **WRITTEN}],
    "preflight": [{"sealed_id": "draft-1"}],
    "confirm": [{}],
    "submit": [WRITTEN],
    "verify": [{}],
    "message": [{}],
    "report": [{}],
}


class CalledOnceTooOften(AssertionError):
    """A node ran more times than the test prepared for."""


class Script:
    def __init__(self, **replies: Sequence[Reply]) -> None:
        self._replies = {name: list(given) for name, given in {**CLEAN, **replies}.items()}
        self.ran: list[str] = []

    def _body(self, name: str) -> Body:
        def body(_state: TaskState) -> Update:
            self.ran.append(name)
            if not self._replies[name]:
                raise CalledOnceTooOften(name)
            reply = self._replies[name].pop(0)
            if isinstance(reply, BaseException):
                raise reply
            return reply

        return body

    def bodies(self) -> Bodies:
        return Bodies(**{name: self._body(name) for name in self._replies})


def run(
    script: Script,
    checkpoints: Path,
    *,
    confirmed: bool = True,
    is_late: Callable[[], bool] = lambda: False,
    telemetry: Telemetry | None = None,
) -> TaskState:
    graph = task_graph(script.bodies(), is_confirmed=lambda: confirmed, is_late=is_late, telemetry=telemetry)
    return run_to_end(graph, checkpoints, START)


def every_table(checkpoints: Path) -> bytes:
    """Every value of every row of every table in the checkpoint file, as the bytes on disk."""
    found = b""
    with closing(sqlite3.connect(checkpoints)) as db:
        for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
            for row in db.execute(f"SELECT * FROM {table}"):  # a table name from the file itself
                found += b"|".join(v if isinstance(v, bytes) else str(v).encode() for v in row) + b"\n"
    return found
