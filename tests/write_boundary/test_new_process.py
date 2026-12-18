"""WriteBoundary.commit on a new process (ARCHITECTURE.md §5.5, D-46): the write depends on the journal alone.

A new process's gateway has listed nothing, and it refuses a write that names an option or a record its own
reads have not produced (D-39). `NewProcess` puts that rule in front of the stand-in.
"""

from collections.abc import Callable

import pytest
from pydantic import JsonValue

from core.contracts import WriteKind, WriteResult
from core.journal import Journal
from core.ports.service import ServiceFailure, ServiceRead
from core.write_boundary import Refusal, WriteBoundary
from tests.write_boundary.conftest import Confirm, NeverPost
from tests.write_boundary.standin import NewProcess, StandIn, saved_writes
from tests.write_boundary.world import DRAFTS, KINDS, OTHER_EMPLOYEE, TASK

Build = Callable[..., WriteBoundary]
TRAVEL: tuple[WriteKind, ...] = ("travel_create", "travel_amend")
QUOTE_ROUTES = ("/v1/travel/quotes", "/v1/travel/requests/{id}/requote")


class FareEngineDown:
    """Reads through a new process, except its first `times` reads of quotes, which fail as the fare
    engine's 503 does."""

    def __init__(self, process: NewProcess, times: int) -> None:
        self.process, self.left = process, times

    def read(self, call: ServiceRead) -> dict[str, JsonValue]:
        if call.route in QUOTE_ROUTES and self.left:
            self.left -= 1
            raise ServiceFailure("unavailable", retry_after=1)
        return self.process.read(call)


# ---------- written ----------
@pytest.mark.parametrize("kind", KINDS, ids=str)
def test_commit_on_a_new_process_that_has_listed_nothing_writes_once(
    kind: WriteKind, service: StandIn, confirm: Confirm, boundary: Build
) -> None:
    confirm(kind, service)
    process = NewProcess(service)

    result = boundary(process, process).commit(TASK)

    assert (result.status, len(saved_writes(service.state)), service.posts()) == ("written", 1, 1)


class OptionWithdrawn:
    """Reads through a new process, but the quotes no longer offer the option named."""

    def __init__(self, process: NewProcess, option_id: str) -> None:
        self.process, self.option_id = process, option_id

    def read(self, call: ServiceRead) -> dict[str, JsonValue]:
        body = self.process.read(call)
        options = body.get("options")
        if isinstance(options, list):
            kept = [o for o in options if not (isinstance(o, dict) and o["option_id"] == self.option_id)]
            return {**body, "options": kept}
        return body


class QuotedForSomeoneElse:
    """Reads through a new process, but every option quoted names another employee as its owner."""

    def __init__(self, process: NewProcess) -> None:
        self.process = process

    def read(self, call: ServiceRead) -> dict[str, JsonValue]:
        body = self.process.read(call)
        options = body.get("options")
        if isinstance(options, list):
            theirs: list[JsonValue] = [
                {**option, "employee_id": OTHER_EMPLOYEE} for option in options if isinstance(option, dict)
            ]
            return {**body, "options": theirs}
        return body


# ---------- a read that fails ----------
@pytest.mark.parametrize("kind", TRAVEL, ids=str)
def test_commit_whose_quotes_cannot_be_read_is_refused_with_no_write_intent_and_no_post(
    kind: WriteKind, service: StandIn, confirm: Confirm, boundary: Build, journal: Journal
) -> None:
    confirm(kind, service)
    reader = FareEngineDown(NewProcess(service), times=1)

    result = boundary(reader, NeverPost()).commit(TASK)

    assert (result, journal.reader().write_intent_for(TASK)) == (Refusal(reason="quotes_unavailable"), None)


@pytest.mark.parametrize("kind", TRAVEL, ids=str)
def test_commit_again_once_the_quotes_can_be_read_writes_once(
    kind: WriteKind, service: StandIn, confirm: Confirm, boundary: Build
) -> None:
    confirm(kind, service)
    process = NewProcess(service)
    reader = FareEngineDown(process, times=1)
    boundary(reader, process).commit(TASK)

    again = boundary(reader, process).commit(TASK)

    assert (again.status, len(saved_writes(service.state)), service.posts()) == ("written", 1, 1)


# ---------- an option the fare engine no longer offers ----------
@pytest.mark.parametrize("kind", TRAVEL, ids=str)
def test_commit_of_an_option_no_longer_quoted_is_refused_with_no_write_intent_and_no_post(
    kind: WriteKind, service: StandIn, confirm: Confirm, boundary: Build, journal: Journal
) -> None:
    confirm(kind, service)
    reader = OptionWithdrawn(NewProcess(service), DRAFTS[kind].option_id)  # type: ignore[union-attr]

    result = boundary(reader, NeverPost()).commit(TASK)

    assert (result, journal.reader().write_intent_for(TASK)) == (Refusal(reason="option_not_quoted"), None)


@pytest.mark.parametrize("kind", TRAVEL, ids=str)
def test_commit_of_an_option_quoted_for_another_employee_is_refused_with_no_write_intent_and_no_post(
    kind: WriteKind, service: StandIn, confirm: Confirm, boundary: Build, journal: Journal
) -> None:
    # The gateway lists an option only from a row that names the task's employee (D-39).
    confirm(kind, service)
    reader = QuotedForSomeoneElse(NewProcess(service))

    result = boundary(reader, NeverPost()).commit(TASK)

    assert (result, journal.reader().write_intent_for(TASK)) == (Refusal(reason="option_not_quoted"), None)


# ---------- a write refused after the intent ----------
def test_commit_whose_post_is_refused_before_the_network_is_a_refusal_and_is_not_looked_up(
    service: StandIn, confirm: Confirm, boundary: Build, waits: list[int]
) -> None:
    # The reads went through one gateway and the write through another, which has listed nothing.
    confirm("travel_create", service)
    reader, writer = NewProcess(service), NewProcess(service)

    result = boundary(reader, writer).commit(TASK)

    assert (result, [call.route for call in reader.reads], waits) == (
        Refusal(reason="write_refused"),
        ["/v1/travel/requests", "/v1/travel/quotes"],
        [],
    )


def test_commit_again_after_a_refused_write_is_uncertain_and_posts_nothing(
    service: StandIn, confirm: Confirm, boundary: Build
) -> None:
    confirm("travel_create", service)
    boundary(NewProcess(service), NewProcess(service)).commit(TASK)

    again = boundary(NewProcess(service), NeverPost()).commit(TASK)

    print(f"\nafter a refused write, a later commit came to {again}")
    assert (again, service.posts()) == (WriteResult(status="uncertain"), 0)


@pytest.mark.xfail(
    strict=True,
    reason="Gap: the write intent stays after a refused write, and the journal has no way to mark it as "
    "never sent. So a later commit only looks up, finds nothing and ends uncertain, though nothing was "
    "written. Closing it needs a journal change, proposed with D-46.",
)
def test_commit_again_after_a_refused_write_writes_once(
    service: StandIn, confirm: Confirm, boundary: Build
) -> None:
    confirm("travel_create", service)
    boundary(NewProcess(service), NewProcess(service)).commit(TASK)
    process = NewProcess(service)

    again = boundary(process, process).commit(TASK)

    assert (again.status, len(saved_writes(service.state)), service.posts()) == ("written", 1, 1)
