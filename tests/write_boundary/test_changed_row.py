"""Experiment (b): a sealed row changed behind the journal's back. Run with -s to see the tables.

Each row seals and confirms a draft, then changes one material field in the journal file with raw SQL
(triggers dropped, foreign keys off), and runs commit against the stand-in. The columns say which defence
notices on its own, and what commit did:

  shape       the row no longer fits SealedDraft (ContractError when it is read)
  self-check  the row's own material no longer hashes to its sealed hash
  listing     the listing cannot be read for the row's employee
  recheck     the payload, hashed as the service would hash it, differs from the sealed hash
"""

import json
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NamedTuple

import pytest

from core.agents.submitter import list_records, target_of
from core.contracts import Confirmation, ContractError, SealedDraft, WriteKind
from core.guards.material import MaterialRefused, Stored, material, material_hash, write_material
from core.guards.preflight import seal
from core.journal import Journal, NotConfirmed, open_journal
from core.ports.service import ServiceFailure
from core.write_boundary import WriteBoundary, payload
from tests.write_boundary.standin import StandIn, saved_writes, world
from tests.write_boundary.tamper import tamper
from tests.write_boundary.world import DRAFTS, EMPLOYEE, EXTRAS, TASK

NOW = datetime(2031, 3, 7, 9, 0, tzinfo=UTC)

# Each material field of each kind, and a changed value that a sloppy or hostile edit could write.
CHANGES: dict[WriteKind, dict[str, tuple[str, Any]]] = {
    "timesheet_create": {
        "employee_id": ("$.employee_id", "E-2"),
        "week_start": ("$.week_start", "2031-03-10"),
        "entry day": ("$.entries[0].day", "2031-03-05"),
        "entry code": ("$.entries[0].code", "C-2"),
        "entry minutes": ("$.entries[0].minutes", 300),
    },
    "travel_create": {
        "employee_id": ("$.employee_id", "E-2"),
        "request_id": ("$.request_id", "TR-1"),
        "option_id": ("$.option_id", "O-1"),
        "estimate_usd": ("$.estimate_usd", 999),
        "charge_code": ("$.charge_code", "C-2"),
        "exception": ("$.exception", True),
    },
    "travel_amend": {
        "employee_id": ("$.employee_id", "E-2"),
        "request_id": ("$.request_id", "TR-2"),
        "option_id": ("$.option_id", "O-1"),
        "estimate_usd": ("$.estimate_usd", 999),
        "charge_code": ("$.charge_code", "C-1"),
        "exception": ("$.exception", False),
    },
    "ticket_create": {
        "employee_id": ("$.employee_id", "E-2"),
        "ticket_type": ("$.ticket_type", "incident"),
        "resource_id": ("$.resource_id", "R-1"),
        "access_level": ("$.access_level", "read"),
        "queue": ("$.queue", "Q-9"),
        "existing_ticket": ("$.existing_ticket", "IT-1"),
    },
    "ticket_comment": {
        "employee_id": ("$.employee_id", "E-2"),
        "ticket_type": ("$.ticket_type", "incident"),
        "resource_id": ("$.resource_id", "R-2"),
        "access_level": ("$.access_level", "edit"),
        "queue": ("$.queue", "Q-9"),
        "existing_ticket": ("$.existing_ticket", "IT-2"),
    },
}
# An extras field of each kind that has one. Extras are not hashed.
EXTRA_CHANGES: dict[WriteKind, tuple[str, str]] = {
    "travel_create": ("$.justification", "Changed by hand"),
    "travel_amend": ("$.justification", "Changed by hand"),
    "ticket_create": ("$.summary", "Changed by hand"),
    "ticket_comment": ("$.text", "Changed by hand"),
}
ATTACKS = ("material only", "material and its hash", "material, its hash and the service hash", "extras only")


class Row(NamedTuple):
    kind: WriteKind
    field: str
    attack: str
    shape: str
    self_check: str
    listing: str
    recheck: str
    commit: str
    writes: int


def _confirmed(journal: Journal, service: StandIn, kind: WriteKind) -> SealedDraft:
    sealed = seal(journal.for_drafts(), TASK, DRAFTS[kind], EXTRAS[kind])
    confirmation_id, service_hash = service.confirm(sealed.material.model_dump(mode="json"))
    journal.for_liaison().record_confirmation(
        Confirmation(sealed_id=sealed.sealed_id, confirmation_id=confirmation_id, service_hash=service_hash)
    )
    return sealed


def _attack(folder: Path, attack: str, path: str, value: Any) -> None:
    column = "write_extras" if attack == "extras only" else "material"
    tamper(
        folder, f"UPDATE sealed_drafts SET {column} = json_set({column}, ?, json(?))", path, json.dumps(value)
    )
    if attack in ("material and its hash", "material, its hash and the service hash"):
        with closing(open_journal(folder)) as journal:
            (raw,) = journal._connection.execute("SELECT material FROM sealed_drafts").fetchone()
        new_hash = material_hash(material(json.loads(raw)))
        tamper(folder, "UPDATE sealed_drafts SET material_hash = ?", new_hash)
        if attack == "material, its hash and the service hash":
            tamper(folder, "UPDATE confirmations SET service_hash = ?", new_hash)


def _yes(caught: bool) -> str:
    return "caught" if caught else "no"


def _defences(journal: Journal, service: StandIn) -> tuple[str, str, str, str]:
    """What each defence alone says about the row as it now is."""
    try:
        sealed = journal.reader().confirmed_draft(TASK)
    except ContractError:
        return "caught", "-", "-", "-"
    except NotConfirmed as unconfirmed:
        return f"no (journal: {unconfirmed.reason})", "-", "-", "-"
    self_check = material_hash(material(sealed.material.model_dump(mode="json"))) != sealed.material_hash
    try:
        listing = list_records(service, sealed.material)
    except ServiceFailure:
        return "no", _yes(self_check), "caught", "-"
    confirmation = journal.reader().confirmation_for(sealed.sealed_id)
    assert confirmation is not None
    target = target_of(sealed.material)
    stored = Stored(target, listing[target]) if target in listing else None
    try:
        sent = material_hash(write_material(sealed.write_extras.kind, payload(sealed, "CNF-1"), stored))
    except MaterialRefused:
        return "no", _yes(self_check), "no", "caught (no stored record)"
    return "no", _yes(self_check), "no", _yes(sent != sealed.material_hash)


def _run(root: Path, kind: WriteKind, field: str, attack: str, path: str, value: Any) -> Row:
    folder = root / f"{kind}-{field}-{ATTACKS.index(attack)}".replace(" ", "-")
    service = StandIn(folder / "service.sqlite", world(), TASK, EMPLOYEE)
    with closing(open_journal(folder / "state")) as journal:
        _confirmed(journal, service, kind)
    _attack(folder / "state", attack, path, value)
    with closing(open_journal(folder / "state")) as journal:
        defences = _defences(journal, service)
        boundary = WriteBoundary(
            journal.for_submitter(),
            service,
            service,
            writes_enabled=True,
            now=lambda: NOW,
            wait=lambda _: None,
        )
        result = boundary.commit(TASK)
    said = getattr(result, "reason", result.status)
    return Row(kind, field, attack, *defences, said, len(saved_writes(service.state)))


def _table(root: Path, attack: str) -> list[Row]:
    if attack == "extras only":
        return [_run(root, kind, path, attack, path, value) for kind, (path, value) in EXTRA_CHANGES.items()]
    return [
        _run(root, kind, field, attack, path, value)
        for kind, fields in CHANGES.items()
        for field, (path, value) in fields.items()
    ]


def _print(attack: str, rows: list[Row]) -> None:
    print(f"\n{attack}\nkind | field | shape | self-check | listing | recheck | commit | writes")
    for row in rows:
        print(" | ".join(str(cell) for cell in (row[:2] + row[3:])))


@pytest.fixture(scope="module")
def tables(tmp_path_factory: pytest.TempPathFactory) -> dict[str, list[Row]]:
    root = tmp_path_factory.mktemp("changed-rows")
    found = {attack: _table(root, attack) for attack in ATTACKS}
    for attack, rows in found.items():
        _print(attack, rows)
    return found


# ---------- one material field changed ----------
def test_commit_of_a_row_with_one_material_field_changed_writes_nothing(tables: dict[str, list[Row]]) -> None:
    written = [
        (row.kind, row.field, row.commit)
        for row in tables["material only"]
        if row.writes or row.commit in ("written", "recovered")
    ]

    assert written == []


def test_commit_of_a_row_with_one_material_field_changed_is_refused(tables: dict[str, list[Row]]) -> None:
    not_refused = [
        (row.kind, row.field, row.commit)
        for row in tables["material only"]
        if row.commit in ("written", "recovered", "uncertain")
    ]

    assert not_refused == []


def test_self_check_alone_catches_every_changed_field_that_still_fits_the_shape(
    tables: dict[str, list[Row]],
) -> None:
    missed = [
        (row.kind, row.field)
        for row in tables["material only"]
        if row.shape == "no" and row.self_check != "caught"
    ]

    assert missed == []


# ---------- stronger attacks ----------
def test_commit_of_a_row_whose_material_and_hash_changed_together_is_refused_as_not_confirmed(
    tables: dict[str, list[Row]],
) -> None:
    said = {
        row.commit for row in tables["material and its hash"] if row.shape == "no (journal: not_confirmed)"
    }

    assert said == {"not_confirmed"}


@pytest.mark.xfail(
    strict=True,
    reason="Gap: a row whose material, sealed hash and confirmation hash are all changed is consistent. The "
    "journal alone cannot tell; only the service's own confirmation record could, and it has no read route.",
)
def test_commit_of_a_row_with_material_and_both_hashes_changed_writes_nothing(
    tables: dict[str, list[Row]],
) -> None:
    written = [
        (row.kind, row.field) for row in tables["material, its hash and the service hash"] if row.writes
    ]

    assert written == []


@pytest.mark.xfail(
    strict=True,
    reason="Gap: the extras are not hashed, in the journal or by the service, so a changed "
    "justification, summary or comment text is sent as it now reads. Closing it needs a hash of the extras "
    "in the sealed row.",
)
def test_commit_of_a_row_with_its_extras_changed_writes_nothing(tables: dict[str, list[Row]]) -> None:
    written = [row.kind for row in tables["extras only"] if row.writes]

    assert written == []
