"""Run by test_kill.py in a process of its own, so that the test can kill it with SIGKILL.

usage: kill_child.py <folder> <before_post|after_save>

Opens the journal in <folder>/state and the stand-in in <folder>/service.sqlite, where the test has sealed
and confirmed the task's draft, and runs the real commit. Its writer stops inside post, says "ready" on
stdout and waits to be killed: before_post stops before the stand-in sees the post, after_save stops after
the stand-in saved the write and before the receipt can be journaled.
"""

import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from pydantic import JsonValue

from core.contracts import WriteKind
from core.journal import open_journal
from core.ports.service import WriteReceipt
from core.write_boundary import WriteBoundary
from tests.write_boundary.standin import StandIn, world
from tests.write_boundary.world import EMPLOYEE, TASK

LONGER_THAN_ANY_TEST = 60


class _StopsInPost:
    def __init__(self, service: StandIn, point: str) -> None:
        self.service, self.point = service, point

    def post(self, kind: WriteKind, record_id: str | None, body: dict[str, JsonValue]) -> WriteReceipt:
        if self.point == "after_save":
            self.service.post(kind, record_id, body)
        print(f"ready: {self.point}, posts seen by the service {self.service.posts()}", flush=True)
        time.sleep(LONGER_THAN_ANY_TEST)
        raise AssertionError("the child was not killed")


def main(folder: Path, point: str) -> None:
    service = StandIn(folder / "service.sqlite", world(), TASK, EMPLOYEE)
    journal = open_journal(folder / "state")
    boundary = WriteBoundary(
        journal.for_submitter(),
        service,
        _StopsInPost(service, point),
        writes_enabled=True,
        now=lambda: datetime(2031, 3, 7, 9, 0, tzinfo=UTC),
        wait=lambda _: None,
    )
    boundary.commit(TASK)


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])
