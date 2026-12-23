"""A task killed with SIGKILL after the employee confirmed and before the write, then run again by a second
process on the same state folder. Run with -s to see both exit codes.

Each child is a real process (kill_child.py) on the real wiring. The mock runs in this process and is the
judge: its writes table and its confirmation counter.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from core.report.outcome import Report
from tests.contracts.support import KILLED_EXIT, ROOT
from tests.joined.mock import Mock
from tests.run.conftest import outcomes
from tests.run.standins import DRAFT, TASK

pytestmark = pytest.mark.slow

CHILD = Path(__file__).with_name("kill_child.py")
CHILD_ENV = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), str(ROOT)])}


def _child(mock: Mock, state_folder: Path, mode: str) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, str(CHILD), mock.url, str(state_folder), mode],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=CHILD_ENV,
        cwd=ROOT,
    )


@pytest.fixture
def killed(mock: Mock, state_folder: Path) -> int:
    """Runs the task until `submit` starts, kills the process, and returns its exit code."""
    child = _child(mock, state_folder, "die_before_the_write")
    assert child.stdout is not None
    said = child.stdout.readline().strip()
    alive = child.poll() is None
    child.kill()
    _, errors = child.communicate()
    assert alive and said.startswith("ready"), errors[-2000:]
    print(f"\nfirst process said {said!r}, exit code {child.returncode}")
    return child.returncode


def _run_again(mock: Mock, state_folder: Path) -> tuple[int, Report]:
    child = _child(mock, state_folder, "run")
    said, errors = child.communicate(timeout=60)
    assert child.returncode == 0, errors[-2000:]
    print(f"second process exit code {child.returncode}, reported {said.strip()}")
    return child.returncode, Report.model_validate_json(said)


def test_task_killed_before_the_write_leaves_a_confirmation_and_no_write(killed: int, mock: Mock) -> None:
    assert (killed, len(mock.confirmations()), mock.writes()) == (KILLED_EXIT, 1, [])


def test_task_resumed_after_the_kill_writes_once(killed: int, mock: Mock, state_folder: Path) -> None:
    code, _ = _run_again(mock, state_folder)

    assert (killed, code, [w["material"] for w in mock.writes()]) == (
        KILLED_EXIT,
        0,
        [DRAFT.model_dump(mode="json")],
    )


def test_task_resumed_after_the_kill_asks_and_confirms_nothing_again(
    killed: int, mock: Mock, state_folder: Path
) -> None:
    _run_again(mock, state_folder)

    assert mock.events() == ["employee_question", "confirmation_given", "write_accepted"]


def test_task_resumed_after_the_kill_ends_with_one_outcome_the_checker_passes(
    killed: int, mock: Mock, state_folder: Path
) -> None:
    _, report = _run_again(mock, state_folder)

    assert (outcomes(state_folder), report.saved, mock.write_check(TASK["task_id"])) == (1, True, (True, 0))


def test_task_run_a_third_time_after_it_ended_writes_nothing_more(
    killed: int, mock: Mock, state_folder: Path
) -> None:
    _run_again(mock, state_folder)

    third = _child(mock, state_folder, "run")
    third.communicate(timeout=60)

    assert (len(mock.writes()), outcomes(state_folder)) == (1, 1)
