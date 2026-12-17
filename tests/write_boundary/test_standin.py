"""What only the stand-in does: the fault that loses a write unsaved, and the count of post calls."""

from contextlib import suppress
from pathlib import Path

import pytest

from core.ports.service import AcknowledgmentLost, ServiceFailure
from tests.write_boundary.standin import StandIn, runtime, saved_writes, world
from tests.write_boundary.world import DRAFTS, EMPLOYEE, TASK
from tests.write_boundary.writes import body

DROPPED = frozenset({TASK})


def test_standin_dropped_write_raises_acknowledgment_lost(tmp_path: Path) -> None:
    writer = StandIn(tmp_path / "service.sqlite", world(dropped=DROPPED), TASK, EMPLOYEE)

    with pytest.raises(AcknowledgmentLost):
        writer.post("timesheet_create", None, body("timesheet_create"))


def test_standin_dropped_write_saves_nothing(tmp_path: Path) -> None:
    writer = StandIn(tmp_path / "service.sqlite", world(dropped=DROPPED), TASK, EMPLOYEE)

    with suppress(AcknowledgmentLost):
        writer.post("timesheet_create", None, body("timesheet_create"))

    assert saved_writes(writer.state) == []


def test_standin_post_count_holds_every_call_and_is_read_back_from_the_file(tmp_path: Path) -> None:
    state = tmp_path / "service.sqlite"
    writer = StandIn(state, world(dropped=DROPPED), TASK, EMPLOYEE)
    with suppress(AcknowledgmentLost):
        writer.post("timesheet_create", None, body("timesheet_create"))
    with suppress(ServiceFailure):
        writer.post("ticket_comment", "UNKNOWN-1", body("ticket_comment"))
    writer.post("timesheet_create", None, body("timesheet_create"))

    counted = StandIn(state, world(), TASK, EMPLOYEE).posts()

    assert counted == 3


def test_standin_confirm_answers_the_services_hash_of_the_material(tmp_path: Path) -> None:
    service = StandIn(tmp_path / "service.sqlite", world(), TASK, EMPLOYEE)
    draft = DRAFTS["travel_amend"].model_dump(mode="json")

    _, service_hash = service.confirm(draft)

    assert service_hash == runtime.digest(runtime.material(draft))


def test_standin_confirm_keeps_the_confirmation_for_the_task(tmp_path: Path) -> None:
    service = StandIn(tmp_path / "service.sqlite", world(), TASK, EMPLOYEE)

    confirmation_id, service_hash = service.confirm(DRAFTS["travel_amend"].model_dump(mode="json"))

    assert service.confirmations()[confirmation_id] == (TASK, service_hash)
