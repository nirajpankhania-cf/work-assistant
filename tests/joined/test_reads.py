"""Which reads the gateway must have made before a confirm and before a write (D-39). Run with -s.

Measured on the live mock. `reads_before` in cases.py is the smallest set per write kind: each read is
taken away in turn and the draft can no longer be shown. A resumed process has a new gateway, which has
listed nothing.
"""

from contextlib import suppress
from pathlib import Path

import pytest

from core.contracts import Confirmation, WriteKind
from core.gateway.client import GatewayError, ScopeRefused, TaskGateway
from tests.joined.cases import CASES, Case, reads_before
from tests.joined.mock import Mock
from tests.joined.wiring import Joined, joined

pytestmark = pytest.mark.slow

NEEDS_READS = {kind: case for kind, case in CASES.items() if reads_before(case.draft)}
NEEDS_NONE = {kind: case for kind, case in CASES.items() if not reads_before(case.draft)}
ONE_READ_REMOVED = [
    pytest.param(case, removed, id=f"{kind} without {reads_before(case.draft)[removed][1].route}")
    for kind, case in NEEDS_READS.items()
    for removed in range(len(reads_before(case.draft)))
]
# The gateway checks a travel write's option, which the write boundary's own listing does not produce.
RESUME_NEEDS_READS = {kind: case for kind, case in CASES.items() if kind.startswith("travel")}
RESUME_NEEDS_NONE = {kind: case for kind, case in CASES.items() if not kind.startswith("travel")}


def _cases(cases: dict[WriteKind, Case]) -> pytest.MarkDecorator:
    return pytest.mark.parametrize("case", list(cases.values()), ids=list(cases), indirect=True)


def test_reads_are_needed_by_the_kinds_that_name_a_listed_record() -> None:
    print("\nreads before a confirm, per write kind:")
    for kind, case in CASES.items():
        print(f"  {kind}: {[f'{agent} {call.route}' for agent, call in reads_before(case.draft)] or 'none'}")

    assert (sorted(NEEDS_NONE), sorted(NEEDS_READS)) == (
        ["ticket_create", "timesheet_create"],
        ["ticket_comment", "travel_amend", "travel_create"],
    )


# ---------- before a confirm ----------
@_cases(NEEDS_NONE)
def test_confirm_with_no_reads_is_given_for_a_draft_that_names_no_listed_record(
    mock: Mock, case: Case, state_folder: Path
) -> None:
    with joined(mock.url, case, state_folder, reads=False) as task:
        assert isinstance(task.confirm(task.seal()), Confirmation)


@_cases(NEEDS_READS)
def test_confirm_with_no_reads_is_refused_before_it_reaches_the_service(
    mock: Mock, case: Case, state_folder: Path
) -> None:
    with joined(mock.url, case, state_folder, reads=False) as task, pytest.raises(ScopeRefused):
        task.confirm(task.seal())

    assert mock.events() == []


@pytest.mark.parametrize(("case", "removed"), ONE_READ_REMOVED, indirect=["case"])
def test_confirm_with_one_of_its_reads_removed_is_refused(
    mock: Mock, case: Case, state_folder: Path, removed: int
) -> None:
    gateway = TaskGateway(mock.url, case.task_id, case.employee_id)
    for index, (agent, call) in enumerate(reads_before(case.draft)):
        if index != removed:
            with suppress(GatewayError):  # a later read may itself need the one removed
                gateway.client(agent).read(call)

    with joined(mock.url, case, state_folder, reads=False) as task, pytest.raises(ScopeRefused):
        task.gateway = gateway
        task.confirm(task.seal())

    assert mock.events() == []


# ---------- before a write, on a resumed process ----------
def _confirmed_then_resumed(mock: Mock, task: Joined, state_folder: Path, *, reads: bool) -> str:
    """Confirms in one process, commits in the next. Returns what the commit came to."""
    task.confirmed()
    task.journal.close()
    with joined(mock.url, task.case, state_folder, reads=reads) as resumed:
        result = resumed.commit()
    return str(getattr(result, "reason", result.status))


def test_commit_on_a_resumed_gateway_after_its_reads_writes_once(
    task: Joined, mock: Mock, state_folder: Path
) -> None:
    came_to = _confirmed_then_resumed(mock, task, state_folder, reads=True)

    assert (came_to, len(mock.writes())) == ("written", 1)


@_cases(RESUME_NEEDS_NONE)
def test_commit_on_a_resumed_gateway_with_no_reads_writes_once(
    task: Joined, mock: Mock, state_folder: Path
) -> None:
    came_to = _confirmed_then_resumed(mock, task, state_folder, reads=False)

    assert (came_to, len(mock.writes())) == ("written", 1)


@_cases(RESUME_NEEDS_READS)
def test_commit_of_a_travel_write_on_a_resumed_gateway_with_no_reads_sends_nothing(
    task: Joined, mock: Mock, state_folder: Path
) -> None:
    came_to = _confirmed_then_resumed(mock, task, state_folder, reads=False)

    print(f"\n{task.case.kind}: a resumed commit with no reads came to {came_to!r}")
    assert (mock.writes(), mock.events()) == ([], ["confirmation_given"])


@pytest.mark.xfail(
    strict=True,
    reason="Gap: the gateway refuses the post before the network, because its option was never listed, and "
    "the write boundary reads that as a lost reply. It has journaled a write intent by then, so every later "
    "commit only looks up and the task can never write. A refusal before the network should leave no intent, "
    "or the resume should redo the reads before it commits.",
)
@_cases(RESUME_NEEDS_READS)
def test_commit_of_a_travel_write_refused_for_its_reads_writes_once_after_the_reads_are_redone(
    task: Joined, mock: Mock, state_folder: Path
) -> None:
    _confirmed_then_resumed(mock, task, state_folder, reads=False)

    with joined(mock.url, task.case, state_folder, reads=True) as again:
        result = again.commit()

    assert (result.status, len(mock.writes())) == ("written", 1)
