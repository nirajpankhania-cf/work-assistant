"""Proof: every named refusal posts nothing, and its result holds no value from the draft. Run with -s."""

from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from core.contracts import HashMismatch, WriteResult
from core.guards.preflight import seal
from core.journal import Journal, open_journal
from core.ports.service import ServiceFailure
from core.write_boundary import WriteBoundary
from tests.write_boundary.conftest import Confirm, FailingReader
from tests.write_boundary.standin import StandIn, saved_writes
from tests.write_boundary.world import DRAFTS, EXTRAS, KINDS, SEED_TICKETS, TASK


def _values(dumped: Any) -> set[Any]:
    if isinstance(dumped, dict):
        return set().union(*(_values(value) for value in dumped.values()))
    if isinstance(dumped, list):
        return set().union(*(_values(value) for value in dumped))
    return {dumped}


DRAFT_VALUES = set().union(
    *(
        _values(DRAFTS[kind].model_dump(mode="json")) | _values(EXTRAS[kind].model_dump(mode="json"))
        for kind in KINDS
    )
) - {"", True, False}


@dataclass(frozen=True)
class Case:
    service: StandIn
    journal: Journal
    confirm: Confirm
    boundary: Callable[..., WriteBoundary]
    tmp_path: Path


def _writes_disabled(case: Case) -> WriteResult:
    case.confirm("timesheet_create", case.service)
    return case.boundary(case.service, case.service, writes_enabled=False).commit(TASK)


def _no_sealed_draft(case: Case) -> WriteResult:
    return case.boundary(case.service, case.service).commit(TASK)


def _not_confirmed(case: Case) -> WriteResult:
    seal(case.journal.for_drafts(), TASK, DRAFTS["travel_create"], EXTRAS["travel_create"])
    return case.boundary(case.service, case.service).commit(TASK)


def _hash_mismatch(case: Case) -> WriteResult:
    sealed = seal(case.journal.for_drafts(), TASK, DRAFTS["ticket_create"], EXTRAS["ticket_create"])
    case.journal.for_liaison().record_hash_mismatch(
        HashMismatch(
            sealed_id=sealed.sealed_id,
            confirmation_id="CNF-9",
            sealed_hash=sealed.material_hash,
            service_hash="0" * 64,
        )
    )
    return case.boundary(case.service, case.service).commit(TASK)


def _hash_does_not_match(case: Case) -> WriteResult:
    case.confirm("ticket_comment", case.service)
    case.service.save("it", {**SEED_TICKETS["IT-1"], "access_level": "edit"})
    return case.boundary(case.service, case.service).commit(TASK)


def _no_writes(case: Case) -> WriteResult:
    used = case.tmp_path / "used"
    used.mkdir()
    (used / "left-by-an-earlier-run").write_text("x", encoding="utf-8")
    with closing(open_journal(used)) as fresh:
        case.confirm("travel_amend", case.service, fresh)
        return case.boundary(case.service, case.service, into=fresh).commit(TASK)


def _listing_unavailable(case: Case) -> WriteResult:
    case.confirm("travel_create", case.service)
    return case.boundary(FailingReader(ServiceFailure("unavailable")), case.service).commit(TASK)


def _already_present(case: Case) -> WriteResult:
    case.confirm("ticket_comment", case.service)
    case.service.save("it", {**SEED_TICKETS["IT-1"], "updates": [{"text": EXTRAS["ticket_comment"].text}]})  # type: ignore[union-attr]
    return case.boundary(case.service, case.service).commit(TASK)


REFUSALS: dict[str, Callable[[Case], WriteResult]] = {
    "writes_disabled": _writes_disabled,
    "no_sealed_draft": _no_sealed_draft,
    "not_confirmed": _not_confirmed,
    "hash_mismatch": _hash_mismatch,
    "hash_does_not_match": _hash_does_not_match,
    "no_writes": _no_writes,
    "listing_unavailable": _listing_unavailable,
    "already_present": _already_present,
}


@pytest.fixture
def case(
    service: StandIn,
    journal: Journal,
    confirm: Confirm,
    boundary: Callable[..., WriteBoundary],
    tmp_path: Path,
) -> Case:
    return Case(service, journal, confirm, boundary, tmp_path)


@pytest.mark.parametrize(("reason", "arrange"), REFUSALS.items(), ids=REFUSALS.keys())
def test_commit_refused_for_its_reason_posts_nothing(
    reason: str, arrange: Callable[[Case], WriteResult], case: Case
) -> None:
    result = arrange(case)

    writes = saved_writes(case.service.state)
    print(f"\n{reason}: {result!r}, posts {case.service.posts()}, writes {len(writes)}")
    assert (getattr(result, "reason", None), case.service.posts(), writes) == (
        reason,
        0,
        [],
    )


@pytest.mark.parametrize(("reason", "arrange"), REFUSALS.items(), ids=REFUSALS.keys())
def test_commit_refusal_holds_no_value_from_the_draft(
    reason: str, arrange: Callable[[Case], WriteResult], case: Case
) -> None:
    result = arrange(case)

    assert _values(result.model_dump(mode="json")) & DRAFT_VALUES == set()


def test_draft_value_check_finds_a_draft_value_in_a_result() -> None:
    # Sanity check of the test above: a result that carries a value from a draft is found.
    carrying = WriteResult(status="written", record_id="TR-1", state="pending_manager")

    assert _values(carrying.model_dump(mode="json")) & DRAFT_VALUES == {"TR-1"}
