"""A process killed with SIGKILL between a POST the live mock answered and its journal row. Run with -s.

Each child is a real process (kill_child.py) on the real gateway. The mock runs in this process and is the
judge: its writes table, its confirmation counter and its audit.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from core.agents.liaison import BudgetReached
from core.contracts import Confirmation, Declined, WriteResult
from tests.contracts.support import KILLED_EXIT, ROOT
from tests.guards.service import runtime
from tests.joined.cases import CASES, changed
from tests.joined.mock import Mock
from tests.joined.wiring import Joined

pytestmark = pytest.mark.slow

CHILD = Path(__file__).with_name("kill_child.py")
CHILD_ENV = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), str(ROOT)])}


def _child(mock: Mock, task: Joined, state_folder: Path, mode: str) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, str(CHILD), mock.url, str(state_folder), task.case.task_id, mode],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=CHILD_ENV,
        cwd=ROOT,
    )


def _killed(mock: Mock, task: Joined, state_folder: Path, mode: str) -> int:
    """Runs the child until it says the mock answered, kills it, and returns its exit code."""
    child = _child(mock, task, state_folder, mode)
    assert child.stdout is not None
    said = child.stdout.readline().strip()
    alive = child.poll() is None
    child.kill()
    _, errors = child.communicate()
    assert alive and said.startswith("ready"), errors[-2000:]
    print(f"\n{task.case.kind}: first process said {said!r}, exit code {child.returncode}")
    return child.returncode


def _second_process_commits(mock: Mock, task: Joined, state_folder: Path) -> tuple[int, WriteResult]:
    child = _child(mock, task, state_folder, "commit")
    said, errors = child.communicate(timeout=60)
    assert child.returncode == 0, errors[-2000:]
    print(f"{task.case.kind}: second process exit code {child.returncode}, committed {said.strip()}")
    return child.returncode, WriteResult.model_validate_json(said)


# ---------- killed between the write and its receipt ----------
def test_commit_killed_after_the_post_leaves_the_write_in_the_mock_and_no_receipt(
    task: Joined, mock: Mock, state_folder: Path
) -> None:
    task.confirmed()

    exit_code = _killed(mock, task, state_folder, "die_after_post")

    receipt = task.journal.reader().receipt_for(task.case.task_id)
    assert (exit_code, len(mock.writes()), receipt) == (KILLED_EXIT, 1, None)


def test_commit_by_a_second_process_after_the_kill_leaves_one_record(
    task: Joined, mock: Mock, state_folder: Path
) -> None:
    task.confirmed()
    first_exit = _killed(mock, task, state_folder, "die_after_post")

    second_exit, result = _second_process_commits(mock, task, state_folder)

    [write] = mock.writes()
    accepted = [event for event in mock.events() if event == "write_accepted"]
    print(f"{task.case.kind}: the mock holds {len(mock.writes())} write, record {write['record_id']}")
    assert (first_exit, second_exit, len(accepted)) == (KILLED_EXIT, 0, 1)
    assert (result.status, result.record_id) == ("recovered", write["record_id"])


def test_write_recovered_by_a_second_process_passes_the_checker(
    task: Joined, mock: Mock, state_folder: Path
) -> None:
    task.confirmed()
    _killed(mock, task, state_folder, "die_after_post")

    _second_process_commits(mock, task, state_folder)

    assert mock.write_check(task.case.task_id) == (True, 0)


# ---------- killed on a new process, between its reads and the write (D-46) ----------
def test_commit_killed_after_its_reads_and_before_the_intent_is_written_once_by_the_next_process(
    task: Joined, mock: Mock, state_folder: Path
) -> None:
    task.confirmed()
    first_exit = _killed(mock, task, state_folder, "die_before_intent")
    intent = task.journal.reader().write_intent_for(task.case.task_id)

    second_exit, result = _second_process_commits(mock, task, state_folder)

    print(f"{task.case.kind}: the mock holds {len(mock.writes())} write")
    assert (first_exit, intent, second_exit) == (KILLED_EXIT, None, 0)
    assert (result.status, len(mock.writes())) == ("written", 1)


def test_commit_killed_after_the_intent_and_before_the_post_is_uncertain_and_never_sent(
    task: Joined, mock: Mock, state_folder: Path
) -> None:
    # The cost D-07 names: the next process cannot tell that nothing left, so it looks up and never sends.
    task.confirmed()
    first_exit = _killed(mock, task, state_folder, "die_before_post")

    second_exit, result = _second_process_commits(mock, task, state_folder)

    print(f"{task.case.kind}: the mock holds {len(mock.writes())} writes")
    assert (first_exit, second_exit, result.status, len(mock.writes())) == (KILLED_EXIT, 0, "uncertain", 0)


# ---------- killed between the employee's yes and its journal row (D-34) ----------
def _confirm_counter(mock: Mock, task: Joined) -> int:
    return mock.counter(f"confirm:{task.case.task_id}")


def test_confirm_killed_after_the_reply_leaves_the_service_count_ahead_of_the_journal(
    task: Joined, mock: Mock, state_folder: Path
) -> None:
    sealed = task.seal()

    _killed(mock, task, state_folder, "die_after_confirm")

    journaled = task.journal.reader().confirmation_for(sealed.sealed_id)
    assert (_confirm_counter(mock, task), journaled) == (1, None)


def test_confirm_resumed_after_the_kill_spends_one_more_and_stays_inside_the_cap(
    task: Joined, mock: Mock, state_folder: Path
) -> None:
    sealed = task.seal()
    _killed(mock, task, state_folder, "die_after_confirm")

    first = task.confirm(sealed)
    second = task.confirm(sealed)

    spent = _confirm_counter(mock, task)
    print(f"{task.case.kind}: the service counted {spent} of {runtime.MAX_CONFIRMATIONS} confirmations")
    assert isinstance(first, Confirmation)
    assert (second, spent, "employee_unavailable" in mock.events()) == (first, 2, False)


def test_write_after_a_kill_spent_a_confirmation_is_bound_to_the_journaled_one(
    task: Joined, mock: Mock, state_folder: Path
) -> None:
    sealed = task.seal()
    _killed(mock, task, state_folder, "die_after_confirm")
    journaled = task.confirm(sealed)

    task.commit()

    [write] = mock.writes()
    assert isinstance(journaled, Confirmation)
    assert (write["confirmation_id"], mock.write_check(task.case.task_id)) == (
        journaled.confirmation_id,
        (True, 0),
    )


@pytest.mark.parametrize("case", [CASES["timesheet_create"]], ids=["timesheet_create"], indirect=True)
def test_whole_confirmation_budget_after_a_kill_stays_inside_the_services_cap(
    task: Joined, mock: Mock, state_folder: Path
) -> None:
    # The worst case D-34 measured on the stand-in: the killed call was a decline, and both of our attempts
    # are still spent after it. The decline names the hours, and the second draft changes them.
    task.seal(changed(task.case.draft))
    _killed(mock, task, state_folder, "die_after_confirm")
    [declined_draft] = task.journal.reader().sealed_drafts(task.case.task_id)

    results = [task.confirm(declined_draft), task.confirm(task.seal()), task.confirm(task.seal())]

    spent = _confirm_counter(mock, task)
    print(f"3 drafts after the kill: {[type(r).__name__ for r in results]}; the service counted {spent}")
    assert [type(result) for result in results] == [Declined, Confirmation, BudgetReached]
    assert (spent, "employee_unavailable" in mock.events()) == (runtime.MAX_CONFIRMATIONS, False)
