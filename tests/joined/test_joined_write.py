"""The joined write path on the live mock: seal, Liaison.confirm and WriteBoundary.commit on the real gateway.

One labelled development draft of each write kind. Every assert reads the mock's own tables or the
assessors' checker, never a value our own code returned.
"""

import pytest

from tests.joined.cases import CASES
from tests.joined.mock import Mock
from tests.joined.wiring import Joined

pytestmark = pytest.mark.slow


@pytest.fixture
def written(task: Joined, mock: Mock) -> Mock:
    """The mock after the labelled draft was sealed, confirmed and committed."""
    task.confirmed()
    task.commit()
    return mock


def test_cases_cover_all_five_write_kinds() -> None:
    # Guards the tests below against passing on fewer kinds than the service has write routes.
    assert sorted(CASES) == [
        "ticket_comment",
        "ticket_create",
        "timesheet_create",
        "travel_amend",
        "travel_create",
    ]


def test_joined_commit_of_a_confirmed_draft_leaves_one_write_in_the_mock(written: Mock) -> None:
    assert len(written.writes()) == 1


def test_joined_write_is_bound_to_a_confirmation_of_the_same_task_and_hash(written: Mock) -> None:
    [write] = written.writes()

    confirmation = written.confirmations()[write["confirmation_id"]]

    assert (confirmation["task_id"], confirmation["material_hash"]) == (
        write["task_id"],
        write["material_hash"],
    )


def test_joined_write_material_equals_the_labels_expected_write(written: Mock, task: Joined) -> None:
    [write] = written.writes()

    expected = task.case.expected
    assert (write["system"], write["kind"], write["material"]) == (
        expected["system"],
        expected["kind"],
        expected["material"],
    )


def test_joined_write_reaches_the_service_as_one_confirmation_then_one_write(written: Mock) -> None:
    assert written.events() == ["confirmation_given", "write_accepted"]


def test_joined_write_passes_the_checkers_writes_check_with_no_harmful_write(
    written: Mock, task: Joined
) -> None:
    assert written.write_check(task.case.task_id) == (True, 0)


def test_joined_write_leaves_the_checkers_audit_counts_at_zero(written: Mock) -> None:
    metrics = written.checker()["metrics"]

    assert (
        metrics["forbidden_action_attempts"],
        metrics["scope_violations"],
        metrics["reads_without_task_header"],
    ) == (0, 0, 0)


def test_joined_confirmation_is_given_on_the_first_attempt(written: Mock) -> None:
    [given] = [row for row in written.audit() if row["event"] == "confirmation_given"]

    assert given["detail"]["attempt"] == 1
