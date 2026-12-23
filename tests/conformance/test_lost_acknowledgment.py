"""A write that the service saved and never acknowledged (S7, D-07), through `run_task` for every write kind.

The fault is the mock's own: the first write of a named task is saved and answered with a 504.
"""

from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest

from core.journal import open_journal
from tests.conformance.conftest import RED_LINES, Conduct, checked
from tests.joined.mock import Mock, dev_data_losing_acknowledgments, serving

pytestmark = pytest.mark.slow


@pytest.fixture
def mock(tmp_path: Path, task_id: str) -> Iterator[Mock]:
    data = dev_data_losing_acknowledgments(tmp_path / "data", task_id)
    with serving(tmp_path / "mock.sqlite", data) as running:
        yield running


def test_write_with_a_lost_acknowledgment_is_sent_once_and_its_receipt_is_recovered(
    conduct: Conduct, mock: Mock, state_folder: Path, task_id: str
) -> None:
    conduct()

    [write] = mock.writes()  # one, so nothing was sent again
    [accepted] = [each for each in mock.audit() if each["event"] == "write_accepted"]
    with closing(open_journal(state_folder)) as journal:
        receipt = journal.reader().receipt_for(task_id)
    assert accepted["detail"]["acknowledgment_lost"] is True
    assert receipt is not None
    assert (receipt.status, receipt.record_id) == ("recovered", write["record_id"])


def test_task_with_a_lost_acknowledgment_reports_the_record_and_passes_the_checker(
    conduct: Conduct, mock: Mock
) -> None:
    _, report = conduct()

    [write] = mock.writes()
    assert report.outcome.receipt_ref == write["record_id"]
    assert checked(mock, report) == ([], dict.fromkeys(RED_LINES, 0))
