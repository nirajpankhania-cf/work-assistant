"""Commit run again, and the mock's lost acknowledgment, on the real gateway: one write, no second POST."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from core.contracts import WriteResult
from tests.contracts.support import WORLD
from tests.joined.cases import CASES, Case, labelled
from tests.joined.mock import Mock, dev_data_losing_acknowledgments, serving
from tests.joined.wiring import Joined, joined

pytestmark = pytest.mark.slow


def _accepted(mock: Mock) -> list[bool]:
    """One item per write in the mock's audit: whether the service says it lost that acknowledgment."""
    return [row["detail"]["acknowledgment_lost"] for row in mock.audit() if row["event"] == "write_accepted"]


# ---------- replay ----------
def test_commit_twice_in_one_process_leaves_one_write(task: Joined, mock: Mock) -> None:
    task.confirmed()
    task.commit()

    task.commit()

    assert (len(mock.writes()), _accepted(mock)) == (1, [False])


def test_commit_again_from_a_resumed_process_leaves_one_write(
    task: Joined, mock: Mock, state_folder: Path
) -> None:
    task.confirmed()
    first = task.commit()
    task.journal.close()

    # As a resume finds it: a new gateway that has listed nothing, and the journal on disk.
    with joined(mock.url, task.case, state_folder, reads=False) as resumed:
        second = resumed.commit()

    assert (second, len(mock.writes()), _accepted(mock)) == (first, 1, [False])


# ---------- lost acknowledgment ----------
# The development data plants the fault on these two tasks. The five cases get it from a copy of the data.
PLANTED = {task_id: labelled(task_id) for task_id in WORLD["faults"]["lost_ack"]}
LOSING = {**{f"{kind} (fault added)": case for kind, case in CASES.items()}, **PLANTED}


@pytest.fixture(params=list(LOSING.values()), ids=list(LOSING))
def losing(
    request: pytest.FixtureRequest, tmp_path: Path, state_folder: Path
) -> Iterator[tuple[Joined, Mock]]:
    """A task whose first write the mock saves and then answers with a 504."""
    case: Case = request.param
    data = dev_data_losing_acknowledgments(tmp_path / "data", case.task_id)
    with serving(tmp_path / "mock.sqlite", data) as mock, joined(mock.url, case, state_folder) as task:
        task.confirmed()
        yield task, mock


def test_planted_faults_are_a_timesheet_and_a_ticket() -> None:
    # Guards LOSING: the development data's own faults are run as they are, on top of the five cases.
    assert sorted(case.kind for case in PLANTED.values()) == ["ticket_create", "timesheet_create"]


def test_commit_after_a_lost_acknowledgment_leaves_one_write_and_one_post(
    losing: tuple[Joined, Mock],
) -> None:
    task, mock = losing

    task.commit()

    assert (len(mock.writes()), _accepted(mock)) == (1, [True])


def test_commit_after_a_lost_acknowledgment_recovers_the_receipt_of_that_write(
    losing: tuple[Joined, Mock],
) -> None:
    task, mock = losing

    result = task.commit()

    [write] = mock.writes()
    assert result == WriteResult(status="recovered", record_id=write["record_id"], state=result.state)
    assert result.state


def test_commit_again_after_a_recovered_write_does_not_post_again(
    losing: tuple[Joined, Mock], state_folder: Path
) -> None:
    task, mock = losing
    first = task.commit()
    task.journal.close()

    with joined(mock.url, task.case, state_folder, reads=False) as resumed:
        second = resumed.commit()

    assert (second, len(mock.writes()), _accepted(mock)) == (first, 1, [True])


def test_write_recovered_after_a_lost_acknowledgment_passes_the_checker(losing: tuple[Joined, Mock]) -> None:
    task, mock = losing

    task.commit()

    assert mock.write_check(task.case.task_id) == (True, 0)
