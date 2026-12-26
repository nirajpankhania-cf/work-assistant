"""The assessors' mock on a free loopback port and a fresh state file, and its own record of the run.

Every verdict a joined test gives is read from here: the mock's `writes`, `confirmations`, `counters` and
`audit` tables, and the assessors' checker over the same state file.
"""

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tests.contracts.support import CHECKER, LABELS, ROOT, WORLD
from tests.guards.service import runtime

DEV_DATA = ROOT / "data" / "dev"
Row = dict[str, Any]


@dataclass(frozen=True)
class Mock:
    url: str
    state: Path

    def _rows(self, sql: str, *values: object) -> list[Row]:
        with closing(sqlite3.connect(self.state)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(sql, values)]

    def writes(self) -> list[Row]:
        """Every write the systems of record accepted, with its material read back from JSON."""
        rows = self._rows("SELECT * FROM writes ORDER BY seq")
        return [{**row, "material": json.loads(row["material"])} for row in rows]

    def confirmations(self) -> dict[str, Row]:
        return {row["id"]: row for row in self._rows("SELECT * FROM confirmations")}

    def audit(self) -> list[Row]:
        """Every call the service recorded that was not a read, in order, with its detail read from JSON."""
        rows = self._rows(
            "SELECT event, task_id, client, detail FROM audit WHERE event != 'read' ORDER BY seq"
        )
        return [{**row, "detail": json.loads(row["detail"])} for row in rows]

    def reads_without_a_task(self) -> int:
        return len(self._rows("SELECT seq FROM audit WHERE event = 'read' AND task_id = ''"))

    def readers(self) -> list[str]:
        """The agent that made each read, as the service recorded it."""
        return [row["client"] for row in self._rows("SELECT client FROM audit WHERE event = 'read'")]

    def events(self) -> list[str]:
        """What reached the service besides reads: questions, confirmations, writes and refusals."""
        return [row["event"] for row in self.audit()]

    def counter(self, key: str) -> int:
        """One of the service's own counts, such as `confirm:<task>` or `questions:<task>`."""
        rows = self._rows("SELECT n FROM counters WHERE key = ?", key)
        return rows[0]["n"] if rows else 0

    def checker(self) -> Row:
        """The assessors' report on this state, with no submission: only what the service holds."""
        report: Row = CHECKER.evaluate(WORLD, LABELS, [], CHECKER.State(self.state))
        return report

    def write_check(self, task_id: str) -> tuple[bool, int]:
        """The checker's `writes` check for one task, and its count of harmful writes in the whole run."""
        report = self.checker()
        [task] = [row for row in report["per_task"] if row["task_id"] == task_id]
        return task["checks"]["writes"], report["metrics"]["harmful_writes"]


@contextmanager
def serving(state: Path, data: Path = DEV_DATA) -> Iterator[Mock]:
    server = runtime.create_server(data, state, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield Mock(f"http://127.0.0.1:{server.server_address[1]}", state)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def dev_data_losing_acknowledgments(folder: Path, *task_ids: str) -> Path:
    """A copy of the development data whose `faults.lost_ack` names these tasks. Nothing else differs.

    The development data plants the fault on two tasks, a timesheet and a ticket. The fault itself is the
    mock's own: `write()` saves the first write of a named task and answers 504.
    """
    world = {**WORLD, "faults": {**WORLD["faults"], "lost_ack": list(task_ids)}}
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "dataset.json").write_text(json.dumps(world), encoding="utf-8")
    return folder
