"""A process killed with SIGKILL in the middle of a write. After a restart, commit never posts again and the
service holds at most one write. Each child is a real process (kill_child.py). Run with -s."""

import os
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from core.contracts import WriteResult
from core.journal import open_journal
from core.write_boundary import WriteBoundary
from tests.write_boundary.conftest import NOW, Confirm
from tests.write_boundary.standin import StandIn, saved_writes, world
from tests.write_boundary.world import EMPLOYEE, TASK

ROOT = Path(__file__).resolve().parents[2]
CHILD = Path(__file__).with_name("kill_child.py")
CHILD_ENV = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), str(ROOT)])}

# kill point -> (result after the restart, writes in the service, posts the service saw)
KILLS = {
    "after the write intent, before the post": (
        "before_post",
        (WriteResult(status="uncertain"), 0, 0),
    ),
    "after the service saved, before the receipt": (
        "after_save",
        (WriteResult(status="recovered", record_id="TR-9001", state="pending_manager"), 1, 1),
    ),
}


def _killed_child(folder: Path, point: str) -> str:
    child = subprocess.Popen(
        [sys.executable, str(CHILD), str(folder), point],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=CHILD_ENV,
        cwd=ROOT,
    )
    assert child.stdout is not None
    said = child.stdout.readline().strip()
    child.kill()
    _, err = child.communicate()
    return f"{said or err.strip()[-300:]} (exit {child.returncode})"


@pytest.mark.slow
@pytest.mark.parametrize(("point", "expected"), KILLS.values(), ids=KILLS.keys())
def test_commit_after_a_kill_mid_write_never_posts_again(
    tmp_path: Path, confirm: Confirm, point: str, expected: tuple[WriteResult, int, int]
) -> None:
    # The confirm fixture seals into the journal in tmp_path/state, which the child then opens.
    service = StandIn(tmp_path / "service.sqlite", world(), TASK, EMPLOYEE)
    confirm("travel_create", service)
    said = _killed_child(tmp_path, point)

    with closing(open_journal(tmp_path / "state")) as journal:
        boundary = WriteBoundary(
            journal.for_submitter(),
            service,
            service,
            writes_enabled=True,
            now=lambda: NOW,
            wait=lambda _: None,
        )
        result = boundary.commit(TASK)

    seen = (result, len(saved_writes(service.state)), service.posts())
    print(f"\nkill {point}: child said {said!r}; after the restart {seen}")
    assert seen == expected
