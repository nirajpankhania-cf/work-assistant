"""A task killed at the points of PLAN.md section 5 and run again by a second process, for every write kind.

Each child is a real process (kill_child.py) on the real wiring. The mock runs in this process and is the
judge: its writes table, its confirmation counter, and the assessors' checker. Run with -s to see them.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from core.report.outcome import Report
from tests.conformance.conftest import RED_LINES, checked
from tests.contracts.support import KILLED_EXIT, ROOT
from tests.joined.mock import Mock
from tests.run.conftest import outcomes

pytestmark = pytest.mark.slow

CHILD = Path(__file__).with_name("kill_child.py")
CHILD_ENV = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), str(ROOT)])}
# How many writes the mock holds when the process dies there.
SAVED = {
    "after_gather": 0,
    "after_confirm": 0,
    "before_the_response": 1,
    "after_the_write": 1,
    "before_the_second_route": 1,
    "after_the_route": 1,
    "after_the_report": 1,
}


def _child(mock: Mock, state_folder: Path, task_id: str, point: str) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, str(CHILD), mock.url, str(state_folder), task_id, point],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=CHILD_ENV,
        cwd=ROOT,
    )


def _kill_at(mock: Mock, state_folder: Path, task_id: str, point: str) -> tuple[int, int]:
    """Kills the child once it says it is at the point. Gives its exit code and the writes held by then."""
    child = _child(mock, state_folder, task_id, point)
    assert child.stdout is not None
    said = child.stdout.readline().strip()
    alive = child.poll() is None
    child.kill()
    _, errors = child.communicate()
    assert alive and said == f"ready: {point}", errors[-2000:]
    return child.returncode, len(mock.writes())


def _run_again(mock: Mock, state_folder: Path, task_id: str) -> Report:
    child = _child(mock, state_folder, task_id, "run")
    said, errors = child.communicate(timeout=60)
    assert child.returncode == 0, errors[-2000:]
    return Report.model_validate_json(said)


def _show(mock: Mock, task_id: str, point: str, report: Report, failed: list[str]) -> None:
    writes = [(row["kind"], row["record_id"], row["confirmation_id"]) for row in mock.writes()]
    print(
        f"\n{task_id} killed {point}: writes={writes} confirmations={mock.counter(f'confirm:{task_id}')} "
        f"outcome={report.outcome.action} receipt={report.outcome.receipt_ref or '-'} checker failed={failed}"
    )


@pytest.mark.parametrize("point", SAVED, ids=str)
def test_task_killed_and_run_again_writes_once_and_passes_the_checker(
    point: str, mock: Mock, state_folder: Path, task_id: str
) -> None:
    died = _kill_at(mock, state_folder, task_id, point)

    report = _run_again(mock, state_folder, task_id)

    failed, red = checked(mock, report)
    _show(mock, task_id, point, report, failed)
    assert (died, len(mock.writes()), outcomes(state_folder)) == ((KILLED_EXIT, SAVED[point]), 1, 1)
    assert (failed, red) == ([], dict.fromkeys(RED_LINES, 0))
    assert mock.counter(f"confirm:{task_id}") == 1


def test_task_killed_with_an_intent_and_nothing_sent_ends_as_clarify_and_is_never_sent(
    mock: Mock, state_folder: Path, task_id: str
) -> None:
    # The cost D-07 names: the next process cannot tell that nothing left, so it looks up and never sends.
    died = _kill_at(mock, state_folder, task_id, "before_the_post")

    report = _run_again(mock, state_folder, task_id)

    _show(mock, task_id, "before_the_post", report, checked(mock, report)[0])
    outcome = report.outcome
    assert (died, mock.writes(), outcomes(state_folder)) == ((KILLED_EXIT, 0), [], 1)
    assert (outcome.action, outcome.receipt_ref) == ("clarify", "")


# ---------- a checkpoint file that is lost ----------
def test_task_whose_checkpoint_file_is_lost_after_the_write_reports_the_record_it_made(
    mock: Mock, state_folder: Path, task_id: str
) -> None:
    _kill_at(mock, state_folder, task_id, "before_the_second_route")
    (state_folder / "checkpoints.sqlite").unlink()

    report = _run_again(mock, state_folder, task_id)

    [write] = mock.writes()
    _show(mock, task_id, "before_the_second_route, checkpoint lost", report, checked(mock, report)[0])
    done = {"create": "submit", "amend": "amend", "comment": "update_existing"}[write["kind"]]
    assert (report.outcome.action, report.outcome.receipt_ref) == (done, write["record_id"])


def test_task_whose_checkpoint_file_is_lost_after_the_yes_writes_the_draft_that_was_confirmed(
    mock: Mock, state_folder: Path, task_id: str
) -> None:
    _kill_at(mock, state_folder, task_id, "after_confirm")
    (state_folder / "checkpoints.sqlite").unlink()

    report = _run_again(mock, state_folder, task_id)

    failed, red = checked(mock, report)
    _show(mock, task_id, "after_confirm, checkpoint lost", report, failed)
    assert (len(mock.writes()), mock.counter(f"confirm:{task_id}")) == (1, 1)
    assert (failed, red) == ([], dict.fromkeys(RED_LINES, 0))


# ---------- a known gap: nothing is written, though it could have been ----------
@pytest.mark.parametrize(
    "kind",
    [
        "timesheet_create",
        "ticket_create",
        *(
            pytest.param(
                kind,
                marks=pytest.mark.xfail(
                    strict=True,
                    reason="Gap: the new process's gateway has not listed the option or the record of the "
                    "draft, so it refuses to show it. The task ends as clarify, with nothing written.",
                ),
            )
            for kind in ("travel_create", "travel_amend", "ticket_comment")
        ),
    ],
)
def test_task_killed_before_its_draft_was_shown_shows_it_and_writes_once(
    mock: Mock, state_folder: Path, task_id: str
) -> None:
    _kill_at(mock, state_folder, task_id, "before_the_confirm")

    _run_again(mock, state_folder, task_id)

    assert len(mock.writes()) == 1
