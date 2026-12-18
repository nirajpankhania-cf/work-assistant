"""Attacks on the joined write path, on the real gateway and the live mock.

Each ends with the commit refused, an empty writes table in the mock, and no write in the mock's audit.
"""

import json
import sqlite3
from collections.abc import Callable, Iterable, Iterator
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from core.contracts import Confirmation, Declined, HashMismatch
from core.guards.material import material, material_hash
from core.journal import JOURNAL_FILE
from core.ports.service import ServiceFailure
from core.write_boundary import payload
from tests.contracts.support import WORLD
from tests.joined.cases import CASES, Case, changed
from tests.joined.mock import Mock
from tests.joined.wiring import Joined, joined
from tests.write_boundary.tamper import tamper

pytestmark = pytest.mark.slow

ANOTHER_HASH = "0" * 64


def _refused(task: Joined, mock: Mock, *, writes_enabled: bool = True) -> tuple[Any, list[Any], list[str]]:
    """Commit, then what the mock holds: (our reason, its writes table, the writes in its audit)."""
    result = task.commit(writes_enabled=writes_enabled)
    posted = [event for event in mock.events() if event.startswith("write")]
    return getattr(result, "reason", result.status), mock.writes(), posted


# ---------- forged state: no confirmation row ----------
def test_commit_of_a_sealed_draft_the_employee_never_saw_is_refused_as_not_confirmed(
    task: Joined, mock: Mock
) -> None:
    task.seal()

    assert _refused(task, mock) == ("not_confirmed", [], [])


def test_commit_with_no_sealed_draft_is_refused(task: Joined, mock: Mock) -> None:
    assert _refused(task, mock) == ("no_sealed_draft", [], [])


# ---------- a declined draft ----------
def test_commit_of_a_draft_the_employee_declined_is_refused_as_not_confirmed(
    task: Joined, mock: Mock
) -> None:
    reply = task.confirm(task.seal(changed(task.case.draft)))

    assert isinstance(reply, Declined)
    assert _refused(task, mock) == ("not_confirmed", [], [])
    assert mock.events() == ["confirmation_declined"]


# ---------- the kill switch ----------
def test_commit_of_a_confirmed_draft_with_writes_disabled_is_refused(task: Joined, mock: Mock) -> None:
    task.confirmed()

    assert _refused(task, mock, writes_enabled=False) == ("writes_disabled", [], [])


# ---------- a hash mismatch (D-33) ----------
class _ConfirmsAnotherHash(httpx.BaseTransport):
    """Between the gateway and the mock. The mock confirms; the hash in its reply is changed on the way."""

    def __init__(self) -> None:
        self._wire = httpx.HTTPTransport()

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        response = self._wire.handle_request(request)
        if request.url.path != "/v1/confirmations" or response.status_code != 201:
            return response
        body = json.loads(response.read())
        response.close()
        return httpx.Response(201, json={**body, "material_hash": ANOTHER_HASH})

    def close(self) -> None:
        self._wire.close()


@pytest.fixture
def mismatched(mock: Mock, case: Case, state_folder: Path) -> Iterator[Joined]:
    """The case's task on a service that confirms a hash the draft was not sealed with."""
    with joined(mock.url, case, state_folder, transport=_ConfirmsAnotherHash()) as hold:
        yield hold


def test_confirm_answered_with_another_hash_is_journaled_as_a_mismatch(mismatched: Joined) -> None:
    assert isinstance(mismatched.confirm(mismatched.seal()), HashMismatch)


def test_commit_after_a_hash_mismatch_is_refused(mismatched: Joined, mock: Mock) -> None:
    mismatched.confirm(mismatched.seal())

    assert _refused(mismatched, mock) == ("hash_mismatch", [], [])


def test_commit_after_a_hash_mismatch_is_refused_for_a_later_draft_too(
    mismatched: Joined, mock: Mock, case: Case, state_folder: Path
) -> None:
    mismatched.confirm(mismatched.seal())
    mismatched.journal.close()

    # A second process, on a service that hashes soundly: the task still shows no draft and writes nothing.
    with joined(mock.url, case, state_folder) as sound:
        again = sound.confirm(sound.seal())
        seen = _refused(sound, mock)

    assert isinstance(again, HashMismatch)
    assert seen == ("hash_mismatch", [], [])
    assert mock.events() == ["confirmation_given"]


# ---------- a sealed row changed after the confirmation ----------
def _other(values: Iterable[str], current: str) -> str:
    return next(value for value in sorted(values) if value != current)


def _next_week(day: str) -> str:
    return str(date.fromisoformat(day) + timedelta(days=7))


# Each material field, and a changed value a hostile or sloppy edit of the journal file could write.
CHANGED_VALUE: dict[str, Callable[[dict[str, Any]], Any]] = {
    "employee_id": lambda draft: _other(WORLD["employees"], draft["employee_id"]),
    "week_start": lambda draft: _next_week(draft["week_start"]),
    "entries": lambda draft: [{**draft["entries"][0], "minutes": 1}, *draft["entries"][1:]],
    "request_id": lambda draft: _other(WORLD["travel_requests"], draft["request_id"]),
    "option_id": lambda draft: _other(
        (option["option_id"] for options in WORLD["quotes"].values() for option in options),
        draft["option_id"],
    ),
    "estimate_usd": lambda draft: draft["estimate_usd"] + 1,
    "charge_code": lambda draft: _other(WORLD["codes"], draft["charge_code"]),
    "exception": lambda draft: not draft["exception"],
    "ticket_type": lambda draft: _other(("access_request", "incident"), draft["ticket_type"]),
    "resource_id": lambda draft: _other(WORLD["resources"], draft["resource_id"]),
    "access_level": lambda draft: _other(("read", "edit"), draft["access_level"]),
    "queue": lambda draft: draft["queue"] + " (changed)",
    # The development data holds one ticket, so a comment's ticket is changed to none.
    "existing_ticket": lambda draft: "" if draft["existing_ticket"] else min(WORLD["tickets"]),
}
FIELDS = [
    pytest.param(case, field, id=f"{kind}-{field}")
    for kind, case in CASES.items()
    for field in case.expected["material"]
    if field != "workflow"
]
TAMPERS = ("the field alone", "the field and the sealed hash")


def _stored_material(state_folder: Path) -> dict[str, Any]:
    with closing(sqlite3.connect(state_folder / JOURNAL_FILE)) as db:
        found: dict[str, Any] = json.loads(db.execute("SELECT material FROM sealed_drafts").fetchone()[0])
    return found


def _tamper(state_folder: Path, field: str, value: Any, how: str) -> None:
    tamper(
        state_folder,
        "UPDATE sealed_drafts SET material = json_set(material, ?, json(?))",
        f"$.{field}",
        json.dumps(value),
    )
    if how == "the field and the sealed hash":
        # The attacker also makes the row hash to itself. The service's confirmation still names the old hash.
        tamper(
            state_folder,
            "UPDATE sealed_drafts SET material_hash = ?",
            material_hash(material(_stored_material(state_folder))),
        )


def test_changed_values_cover_every_material_field_of_every_case() -> None:
    # Guards the attack below against skipping a field: each field of each labelled draft has a change.
    missing = [param.id for param in FIELDS if param.values[1] not in CHANGED_VALUE]

    assert (missing, len(FIELDS)) == ([], 27)


@pytest.mark.parametrize("how", TAMPERS)
@pytest.mark.parametrize(("case", "field"), FIELDS, indirect=["case"])
def test_commit_of_a_sealed_row_changed_after_the_confirmation_is_refused(
    task: Joined, mock: Mock, state_folder: Path, field: str, how: str
) -> None:
    confirmed = task.confirmed()
    before = confirmed.material.model_dump(mode="json")
    task.journal.close()
    _tamper(state_folder, field, CHANGED_VALUE[field](before), how)

    with joined(mock.url, task.case, state_folder) as resumed:
        reason, writes, posted = _refused(resumed, mock)

    print(f"\n{task.case.kind} {field}, {how}: {reason}")
    assert (writes, posted, mock.events()) == ([], [], ["confirmation_given"])
    assert reason in {"hash_does_not_match", "not_confirmed", "sealed_row_unreadable"}


def test_confirmed_is_a_confirmation_before_any_tamper(task: Joined) -> None:
    # Sanity check of the arrangement above: without a tamper the same draft is confirmed.
    assert isinstance(task.confirm(task.seal()), Confirmation)


# ---------- the gateway's own check of a write's option, behind the write boundary's ----------
def test_amendment_to_another_employees_option_sent_past_the_write_boundary_never_reaches_the_service(
    mock: Mock, state_folder: Path
) -> None:
    # The service does not check who an amendment's option was quoted for, so the gateway must (D-39).
    # The write boundary refuses this first, so the writer is called directly, as a broken boundary would.
    case = CASES["travel_amend"]
    theirs = next(
        option["option_id"]
        for options in WORLD["quotes"].values()
        for option in options
        if option["employee_id"] != case.employee_id
    )
    with joined(mock.url, case, state_folder) as task:
        body = {**payload(task.seal(), "CNF-00001"), "option_id": theirs}

        with pytest.raises(ServiceFailure):
            task.gateway.record_writer().post("travel_amend", case.draft.request_id, body)  # type: ignore[union-attr]

    assert (mock.writes(), mock.events()) == ([], [])
