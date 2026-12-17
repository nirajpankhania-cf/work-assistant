from functools import partial
from typing import Any

import pytest

from core.contracts import WriteKind
from core.guards.material import MaterialRefused, Stored, material, material_hash, write_material
from tests.guards.drafts import (
    COUNT,
    DRAFTS,
    EXTRAS,
    KINDS,
    STORED_FIELDS,
    generated_drafts,
    generated_stored,
)
from tests.guards.parity import Case, mismatches
from tests.guards.service import LABELS, WORLD, runtime

WRITES = {task_id: label["expected_write"] for task_id, label in LABELS.items() if label["expected_write"]}
WORKFLOW = {
    "timesheet_create": "timesheet",
    "travel_create": "travel",
    "travel_amend": "travel",
    "ticket_create": "it",
    "ticket_comment": "it",
}


def _labelled_write(task_id: str) -> tuple[WriteKind, dict[str, Any], Stored | None]:
    write = WRITES[task_id]
    kind = KINDS[write["system"], write["kind"]]
    payload = {**write["material"], **EXTRAS[kind].model_dump(mode="json"), "confirmation_id": "CNF-1"}
    return kind, payload, _stored_in_dev_data(kind, write["material"])


def _stored_in_dev_data(kind: WriteKind, confirmed: dict[str, Any]) -> Stored | None:
    if kind == "travel_amend":
        return Stored(confirmed["request_id"], WORLD["travel_requests"][confirmed["request_id"]])
    if kind == "ticket_comment":
        return Stored(confirmed["existing_ticket"], WORLD["tickets"][confirmed["existing_ticket"]])
    return None


def _service_write_material(kind: WriteKind, body: dict[str, Any], stored: Stored | None) -> Any:
    """The service's write route, lines for building the material copied from tools/runtime.py, write()."""
    match kind, stored:
        case "timesheet_create", _:
            return runtime.material({**body, "workflow": "timesheet"})
        case "travel_create", _:
            return runtime.material({**body, "workflow": "travel", "request_id": ""})
        case "travel_amend", (path_id, req):
            return runtime.material(
                {
                    **body,
                    "workflow": "travel",
                    "request_id": path_id,
                    "employee_id": req["employee_id"],
                    "charge_code": body.get("charge_code", req["charge_code"]),
                }
            )
        case "ticket_create", _:
            return runtime.material({**body, "workflow": "it", "existing_ticket": ""})
        case "ticket_comment", (path_id, tk):
            return runtime.material(
                {
                    "workflow": "it",
                    "employee_id": tk["employee_id"],
                    "ticket_type": tk["ticket_type"],
                    "resource_id": tk["resource_id"],
                    "access_level": tk["access_level"],
                    "queue": tk["queue"],
                    "existing_ticket": path_id,
                }
            )
    raise AssertionError(kind)


def _cases(kind: WriteKind) -> list[Case]:
    payloads = [g.draft for g in generated_drafts(WORKFLOW[kind], COUNT, seed=7)]
    stored: list[Stored | None] = [None] * COUNT
    if kind in STORED_FIELDS:
        stored = [Stored(*pair) for pair in generated_stored(kind, COUNT)]
    return [
        (partial(write_material, kind, p, s), partial(_service_write_material, kind, p, s))
        for p, s in zip(payloads, stored, strict=True)
    ]


@pytest.mark.parametrize("task_id", WRITES)
def test_write_material_hash_of_labelled_write_equals_the_service_hash_of_the_confirmed_draft(
    task_id: str,
) -> None:
    kind, payload, stored = _labelled_write(task_id)
    confirmed = WRITES[task_id]["material"]

    found = material_hash(write_material(kind, payload, stored))

    assert found == runtime.digest(runtime.material(confirmed))


@pytest.mark.parametrize("kind", EXTRAS)
def test_write_material_of_generated_payload_equals_the_service_write_material_or_refusal(
    kind: WriteKind,
) -> None:
    found = mismatches(_cases(kind))

    assert (len(found), found[:3]) == (0, [])


def test_write_material_of_a_timesheet_create_hashes_a_timesheet_whatever_the_payload_says() -> None:
    payload = {**DRAFTS["timesheet"], "workflow": "it"}

    assert write_material("timesheet_create", payload) == material(DRAFTS["timesheet"])


def test_write_material_of_a_travel_create_hashes_a_new_trip_whatever_request_the_payload_names() -> None:
    payload = {**DRAFTS["travel"], "request_id": "TR-1"}

    assert write_material("travel_create", payload) == material(DRAFTS["travel"])


STORED_REQUEST = {"request_id": "TR-7", "employee_id": "E-1", "charge_code": "C-9", "option_id": "O-0"}
AMENDMENT = {**DRAFTS["travel"], "request_id": "TR-7"}


def test_write_material_of_an_amendment_hashes_the_stored_request_id_not_the_payloads() -> None:
    payload = {**AMENDMENT, "request_id": "TR-other"}

    found = write_material("travel_amend", payload, Stored("TR-7", STORED_REQUEST))

    assert found["request_id"] == "TR-7"


def test_write_material_of_an_amendment_hashes_the_stored_employee_not_the_payloads() -> None:
    payload = {**AMENDMENT, "employee_id": "E-other"}

    found = write_material("travel_amend", payload, Stored("TR-7", STORED_REQUEST))

    assert found["employee_id"] == "E-1"


def test_write_material_of_an_amendment_with_no_charge_code_hashes_the_stored_charge_code() -> None:
    payload = {key: value for key, value in AMENDMENT.items() if key != "charge_code"}

    found = write_material("travel_amend", payload, Stored("TR-7", STORED_REQUEST))

    assert found["charge_code"] == "C-9"


@pytest.mark.parametrize(("value", "text"), [("C-2", "C-2"), ("", ""), (None, "None")], ids=repr)
def test_write_material_of_an_amendment_whose_payload_has_the_charge_code_key_hashes_the_payloads(
    value: Any, text: str
) -> None:
    payload = {**AMENDMENT, "charge_code": value}

    found = write_material("travel_amend", payload, Stored("TR-7", STORED_REQUEST))

    assert found["charge_code"] == text


def test_write_material_of_a_ticket_create_hashes_a_new_ticket_whatever_ticket_the_payload_names() -> None:
    payload = {**DRAFTS["it"], "existing_ticket": "IT-1"}

    assert write_material("ticket_create", payload) == material(DRAFTS["it"])


STORED_TICKET = {
    "ticket_id": "IT-4",
    "employee_id": "E-1",
    "ticket_type": "access_request",
    "resource_id": "R-1",
    "access_level": "read",
    "queue": "Q-1",
    "summary": "Access request",
}


def test_write_material_of_a_comment_hashes_the_stored_ticket_and_nothing_from_the_payload() -> None:
    payload = {**DRAFTS["it"], "employee_id": "E-other", "access_level": "edit", "text": "A follow-up"}

    found = write_material("ticket_comment", payload, Stored("IT-4", STORED_TICKET))

    assert found == material({**DRAFTS["it"], "existing_ticket": "IT-4"})


@pytest.mark.parametrize("kind", ["travel_amend", "ticket_comment"])
@pytest.mark.parametrize("stored", [None, Stored("TR-7", {})], ids=["none", "empty"])
def test_write_material_of_a_change_with_no_stored_record_is_refused_as_no_stored_record(
    kind: WriteKind, stored: Stored | None
) -> None:
    with pytest.raises(MaterialRefused) as refused:
        write_material(kind, AMENDMENT, stored)

    assert refused.value.rule == "no_stored_record"
