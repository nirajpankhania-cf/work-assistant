"""Which reads the gateway must have made before a confirm and before a write (D-39). Run with -s.

Measured on the live mock. `reads_before` in cases.py is the smallest set per write kind: each read is
taken away in turn and the draft can no longer be shown. A resumed process has a new gateway, which has
listed nothing. The Liaison reports a draft it could not show for that reason, and the write boundary makes
the reads a write needs itself (D-46).
"""

from contextlib import suppress
from pathlib import Path

import httpx
import pytest

from core.agents.liaison import NotShown
from core.contracts import Confirmation, WriteKind
from core.gateway.client import GatewayError, TaskGateway
from tests.joined.cases import CASES, Case, reads_before
from tests.joined.mock import Mock
from tests.joined.wiring import Joined, joined, read_first

pytestmark = pytest.mark.slow

NEEDS_READS = {kind: case for kind, case in CASES.items() if reads_before(case.draft)}
NEEDS_NONE = {kind: case for kind, case in CASES.items() if not reads_before(case.draft)}
ONE_READ_REMOVED = [
    pytest.param(case, removed, id=f"{kind} without {reads_before(case.draft)[removed][1].route}")
    for kind, case in NEEDS_READS.items()
    for removed in range(len(reads_before(case.draft)))
]
TRAVEL = {kind: case for kind, case in CASES.items() if kind.startswith("travel")}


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
def test_confirm_with_no_reads_is_not_shown_and_never_reaches_the_service(
    mock: Mock, case: Case, state_folder: Path
) -> None:
    with joined(mock.url, case, state_folder, reads=False) as task:
        sealed = task.seal()
        result = task.confirm(sealed)

    assert (result, mock.events()) == (NotShown(sealed_id=sealed.sealed_id), [])


@_cases(NEEDS_READS)
def test_confirm_not_shown_for_its_reads_is_given_once_the_reads_are_made(
    mock: Mock, case: Case, state_folder: Path
) -> None:
    # The refusal journaled nothing and spent no attempt, so the same sealed draft can be shown.
    with joined(mock.url, case, state_folder, reads=False) as task:
        sealed = task.seal()
        task.confirm(sealed)
        read_first(task.gateway, case.draft)

        result = task.confirm(sealed)

    assert (isinstance(result, Confirmation), mock.events()) == (True, ["confirmation_given"])


@pytest.mark.parametrize(("case", "removed"), ONE_READ_REMOVED, indirect=["case"])
def test_confirm_with_one_of_its_reads_removed_is_not_shown(
    mock: Mock, case: Case, state_folder: Path, removed: int
) -> None:
    gateway = TaskGateway(mock.url, case.task_id, case.employee_id)
    for index, (agent, call) in enumerate(reads_before(case.draft)):
        if index != removed:
            with suppress(GatewayError):  # a later read may itself need the one removed
                gateway.client(agent).read(call)

    with joined(mock.url, case, state_folder, reads=False) as task:
        task.gateway = gateway
        sealed = task.seal()
        result = task.confirm(sealed)

    assert (result, mock.events()) == (NotShown(sealed_id=sealed.sealed_id), [])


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


def test_commit_on_a_resumed_gateway_with_no_reads_writes_once(
    task: Joined, mock: Mock, state_folder: Path
) -> None:
    # The write boundary makes the reads the gateway needs itself, from the sealed row alone (D-46).
    came_to = _confirmed_then_resumed(mock, task, state_folder, reads=False)

    print(f"\n{task.case.kind}: a resumed commit with no reads came to {came_to!r}")
    assert (came_to, len(mock.writes())) == ("written", 1)


@_cases(TRAVEL)
def test_commit_of_a_travel_write_refused_for_its_reads_writes_once_after_the_reads_are_redone(
    task: Joined, mock: Mock, state_folder: Path
) -> None:
    _confirmed_then_resumed(mock, task, state_folder, reads=False)

    with joined(mock.url, task.case, state_folder, reads=True) as again:
        result = again.commit()

    assert (result.status, len(mock.writes())) == ("written", 1)


# ---------- a read the write boundary redoes fails ----------
class _FareEngineDownOnce(httpx.BaseTransport):
    """Passes every call to the mock, but answers the first read of quotes as the fare engine's fault does.
    The mock's own planted fault has run out by the time a draft is confirmed, so it is made here."""

    def __init__(self) -> None:
        self._wire = httpx.HTTPTransport()
        self.failed: list[str] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        quoted = request.url.path.endswith(("/quotes", "/requote"))
        if quoted and not self.failed:
            self.failed.append(request.url.path)
            return httpx.Response(503, json={"error": "fare_engine_unavailable", "retry_after_seconds": 1})
        return self._wire.handle_request(request)


@_cases(TRAVEL)
def test_commit_whose_quotes_answer_503_is_refused_with_no_intent_and_written_once_by_the_next_commit(
    task: Joined, mock: Mock, state_folder: Path
) -> None:
    task.confirmed()
    task.journal.close()
    fault = _FareEngineDownOnce()
    with joined(mock.url, task.case, state_folder, reads=False, transport=fault) as resumed:
        refused = resumed.commit()
        intent = resumed.journal.reader().write_intent_for(task.case.task_id)
        writes_then = len(mock.writes())

        again = resumed.commit()

    print(f"\n{task.case.kind}: {fault.failed} answered 503, commit came to {refused}, then {again.status}")
    assert (getattr(refused, "reason", None), intent, writes_then) == ("quotes_unavailable", None, 0)
    assert (again.status, len(mock.writes())) == ("written", 1)
