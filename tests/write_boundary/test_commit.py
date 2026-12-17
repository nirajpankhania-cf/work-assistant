"""WriteBoundary.commit (ARCHITECTURE.md §5.1, §5.5): only a confirmed sealed draft, once, never resent."""

import json
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Literal

import pytest
from pydantic import JsonValue

from core.contracts import Confirmation, Declined, HashMismatch, WriteKind, WriteResult
from core.guards.preflight import seal
from core.journal import Journal, LiaisonJournal, WriteIntent, WriteJournal, open_journal
from core.ports.service import ServiceFailure, ServiceRead, WriteReceipt
from core.write_boundary import Refusal, WriteBoundary
from tests.write_boundary.conftest import NOW, Confirm, FailingReader, MakeService, NeverPost
from tests.write_boundary.standin import StandIn, runtime, saved_writes
from tests.write_boundary.tamper import tamper
from tests.write_boundary.world import DRAFTS, EXTRAS, KINDS, SEED_REQUESTS, SEED_TICKETS, TASK
from tests.write_boundary.writes import body

Build = Callable[..., WriteBoundary]

# What the service answers for each kind in the test world.
RECEIPTS: dict[WriteKind, tuple[str, str]] = {
    "timesheet_create": ("TS-9001", "submitted_pending_manager"),
    "travel_create": ("TR-9001", "pending_manager"),
    "travel_amend": ("TR-1", "pending_exception_approval"),
    "ticket_create": ("IT-9001", "pending_owner_approval"),
    "ticket_comment": ("IT-1", "pending_owner_approval"),
}


# ---------- written ----------
@pytest.mark.parametrize("kind", KINDS, ids=str)
def test_commit_confirmed_draft_returns_the_services_receipt(
    kind: WriteKind, service: StandIn, confirm: Confirm, boundary: Build
) -> None:
    confirm(kind, service)

    result = boundary(service, service).commit(service.task_id)

    record_id, state = RECEIPTS[kind]
    assert result == WriteResult(status="written", record_id=record_id, state=state)


# ---------- replay ----------
@pytest.mark.parametrize("kind", KINDS, ids=str)
def test_commit_twice_posts_once_and_returns_the_same_receipt(
    kind: WriteKind, service: StandIn, confirm: Confirm, boundary: Build
) -> None:
    confirm(kind, service)
    first = boundary(service, service).commit(service.task_id)

    again = boundary(service, service).commit(service.task_id)

    print(f"\nreplay {kind}: first {first}, again {again}, posts {service.posts()}")
    assert (again, service.posts(), len(saved_writes(service.state))) == (first, 1, 1)


# ---------- refusals ----------
def test_commit_with_writes_disabled_is_refused_without_posting(
    service: StandIn, confirm: Confirm, boundary: Build
) -> None:
    confirm("timesheet_create", service)

    result = boundary(service, NeverPost(), writes_enabled=False).commit(service.task_id)

    assert result == Refusal(reason="writes_disabled")


def test_commit_with_writes_disabled_records_no_write_intent(
    service: StandIn, confirm: Confirm, boundary: Build, journal: Journal
) -> None:
    confirm("timesheet_create", service)

    boundary(service, NeverPost(), writes_enabled=False).commit(service.task_id)

    assert journal.reader().write_intent_for(service.task_id) is None


def _nothing(journal: Journal) -> None:
    pass


def _sealed_only(journal: Journal) -> None:
    seal(journal.for_drafts(), TASK, DRAFTS["timesheet_create"], EXTRAS["timesheet_create"])


def _mismatched(journal: Journal) -> None:
    sealed = seal(journal.for_drafts(), TASK, DRAFTS["timesheet_create"], EXTRAS["timesheet_create"])
    journal.for_liaison().record_hash_mismatch(
        HashMismatch(
            sealed_id=sealed.sealed_id,
            confirmation_id="CNF-9",
            sealed_hash=sealed.material_hash,
            service_hash="0" * 64,
        )
    )


UNCONFIRMED: dict[str, tuple[Callable[[Journal], None], str]] = {
    "no sealed draft": (_nothing, "no_sealed_draft"),
    "sealed and never confirmed": (_sealed_only, "not_confirmed"),
    "a journaled hash mismatch": (_mismatched, "hash_mismatch"),
}


@pytest.mark.parametrize(("arrange", "reason"), UNCONFIRMED.values(), ids=UNCONFIRMED.keys())
def test_commit_without_a_confirmed_draft_is_refused_with_its_reason(
    arrange: Callable[[Journal], None], reason: str, service: StandIn, journal: Journal, boundary: Build
) -> None:
    arrange(journal)

    result = boundary(service, NeverPost()).commit(TASK)

    assert result == Refusal.model_validate({"reason": reason})


def test_commit_of_a_forged_draft_leaves_the_service_without_a_write(
    service: StandIn, journal: Journal, boundary: Build
) -> None:
    # The draft is sealed, and no confirmation was ever journaled for it.
    _sealed_only(journal)

    result = boundary(service, service).commit(TASK)

    print(f"\nforged: {result}, service writes {saved_writes(service.state)}, posts {service.posts()}")
    assert (result.status, saved_writes(service.state), service.posts()) == ("refused", [], 0)


class _ConfirmationUnread(WriteJournal):
    """The confirmed draft is found, and its confirmation row cannot be read back."""

    def confirmation_for(self, sealed_id: str) -> Confirmation | None:
        return None


def test_commit_whose_confirmation_cannot_be_read_is_refused_as_not_confirmed(
    service: StandIn, confirm: Confirm, journal: Journal, waits: list[int]
) -> None:
    confirm("timesheet_create", service)
    unread = _ConfirmationUnread(journal._connection, None)
    write_boundary = WriteBoundary(
        unread, service, NeverPost(), writes_enabled=True, now=lambda: NOW, wait=waits.append
    )

    result = write_boundary.commit(TASK)

    assert result == Refusal(reason="not_confirmed")


def test_commit_of_a_sealed_row_that_no_longer_fits_its_shape_is_refused(
    service: StandIn, confirm: Confirm, boundary: Build, state_folder: Path
) -> None:
    confirm("timesheet_create", service)
    tamper(
        state_folder,
        """UPDATE sealed_drafts SET write_extras = '{"kind": "ticket_create", "summary": "x"}'""",
    )

    result = boundary(service, NeverPost()).commit(TASK)

    assert result == Refusal(reason="sealed_row_unreadable")


@pytest.mark.parametrize("kind", ["unavailable", "timeout", "bad_shape"], ids=str)
def test_commit_when_the_listing_fails_is_refused_as_listing_unavailable(
    kind: Literal["unavailable", "timeout", "bad_shape"], service: StandIn, confirm: Confirm, boundary: Build
) -> None:
    confirm("timesheet_create", service)

    result = boundary(FailingReader(ServiceFailure(kind)), NeverPost()).commit(TASK)

    assert result == Refusal(reason="listing_unavailable")


def test_commit_of_a_comment_on_a_ticket_changed_since_confirmation_is_refused(
    service: StandIn, confirm: Confirm, boundary: Build
) -> None:
    # The service desk moved the ticket to another queue after the employee confirmed. The service would hash
    # the comment with the new queue, which is not what the employee confirmed.
    confirm("ticket_comment", service)
    service.save("it", {**SEED_TICKETS["IT-1"], "queue": "Q-9"})

    result = boundary(service, NeverPost()).commit(TASK)

    assert result == Refusal(reason="hash_does_not_match")


@pytest.mark.parametrize("kind", ["travel_amend", "ticket_comment"], ids=str)
def test_commit_of_a_change_to_a_record_not_in_the_listing_is_refused_as_material_refused(
    kind: WriteKind, service: StandIn, journal: Journal, boundary: Build
) -> None:
    named = {"travel_amend": {"request_id": "TR-7"}, "ticket_comment": {"existing_ticket": "IT-7"}}[kind]
    draft = DRAFTS[kind].model_copy(update=named)
    sealed = seal(journal.for_drafts(), TASK, draft, EXTRAS[kind])
    confirmation_id, service_hash = service.confirm(draft.model_dump(mode="json"))
    journal.for_liaison().record_confirmation(
        Confirmation(sealed_id=sealed.sealed_id, confirmation_id=confirmation_id, service_hash=service_hash)
    )

    result = boundary(service, NeverPost()).commit(TASK)

    assert result == Refusal(reason="material_refused")


# The listing already shows the change, so a lookup after a lost reply could not tell ours from it.
ALREADY_SHOWN: dict[WriteKind, tuple[str, dict[str, object]]] = {
    "travel_amend": (
        "travel",
        {
            **SEED_REQUESTS["TR-1"],
            "option_id": "O-2",
            "estimate_usd": 812,
            "charge_code": "C-2",
            "exception": True,
        },
    ),
    "ticket_comment": (
        "it",
        {**SEED_TICKETS["IT-1"], "updates": [{"text": "Still needed, for task T-1", "at": "x"}]},
    ),
}


@pytest.mark.parametrize("kind", ALREADY_SHOWN, ids=str)
def test_commit_of_a_change_the_listing_already_shows_is_refused_as_already_present(
    kind: WriteKind, service: StandIn, confirm: Confirm, boundary: Build
) -> None:
    confirm(kind, service)
    service.save(*ALREADY_SHOWN[kind])

    result = boundary(service, NeverPost()).commit(TASK)

    assert result == Refusal(reason="already_present")


def test_commit_with_a_journal_created_in_a_used_folder_is_refused_as_no_writes(
    tmp_path: Path, service: StandIn, confirm: Confirm, boundary: Build
) -> None:
    # An earlier run left a file here, so a new journal cannot know what that run wrote.
    used = tmp_path / "used"
    used.mkdir()
    (used / "checkpoints.sqlite").write_text("left by an earlier run", encoding="utf-8")
    with closing(open_journal(used)) as fresh:
        confirm("timesheet_create", service, fresh)

        result = boundary(service, NeverPost(), into=fresh).commit(TASK)

    assert result == Refusal(reason="no_writes")


class _IntentRacedIn(WriteJournal):
    """Another process records the task's write intent after this one looked for it."""

    def write_intent_for(self, task_id: str) -> WriteIntent | None:
        return None


class _MismatchRacedIn(WriteJournal):
    """The Liaison journals a hash mismatch for the task after the draft was loaded."""

    def confirmation_for(self, sealed_id: str) -> Confirmation | None:
        sealed = self.sealed_drafts(TASK)[0]
        mismatch = HashMismatch(
            sealed_id=sealed_id,
            confirmation_id="CNF-9",
            sealed_hash=sealed.material_hash,
            service_hash="0" * 64,
        )
        LiaisonJournal(self._connection).record_hash_mismatch(mismatch)
        return super().confirmation_for(sealed_id)


def _record_an_intent(journal: Journal) -> None:
    sealed = journal.reader().sealed_drafts(TASK)[0]
    journal.for_submitter().record_write_intent(
        WriteIntent(task_id=TASK, sealed_id=sealed.sealed_id, started=NOW, before=())
    )


RACED: dict[str, tuple[type[WriteJournal], Callable[[Journal], None], str]] = {
    "an intent recorded by another process": (_IntentRacedIn, _record_an_intent, "intent_refused"),
    "a hash mismatch journaled meanwhile": (_MismatchRacedIn, _nothing, "hash_mismatch"),
}


@pytest.mark.parametrize(("journal_type", "arrange", "reason"), RACED.values(), ids=RACED.keys())
def test_commit_whose_write_intent_the_journal_refuses_is_refused_after_the_rule(
    journal_type: type[WriteJournal],
    arrange: Callable[[Journal], None],
    reason: str,
    service: StandIn,
    confirm: Confirm,
    journal: Journal,
    waits: list[int],
) -> None:
    confirm("timesheet_create", service)
    arrange(journal)
    raced = journal_type(journal._connection, None)

    result = WriteBoundary(
        raced, service, NeverPost(), writes_enabled=True, now=lambda: NOW, wait=waits.append
    ).commit(TASK)

    assert result == Refusal.model_validate({"reason": reason})


# ---------- lost reply ----------
@pytest.mark.parametrize("kind", KINDS, ids=str)
def test_commit_whose_reply_is_lost_after_the_save_recovers_the_record_with_one_post(
    kind: WriteKind, make_service: MakeService, confirm: Confirm, boundary: Build
) -> None:
    service = make_service(lost_ack=True)
    confirm(kind, service)

    result = boundary(service, service).commit(TASK)

    record_id, state = RECEIPTS[kind]
    print(
        f"\nlost reply {kind}: {result}, writes {len(saved_writes(service.state))}, posts {service.posts()}"
    )
    assert (result, len(saved_writes(service.state)), service.posts()) == (
        WriteResult(status="recovered", record_id=record_id, state=state),
        1,
        1,
    )


@pytest.mark.parametrize("kind", KINDS, ids=str)
def test_commit_whose_write_was_lost_unsaved_is_uncertain_with_one_post(
    kind: WriteKind, make_service: MakeService, confirm: Confirm, boundary: Build
) -> None:
    service = make_service(dropped=True)
    confirm(kind, service)

    result = boundary(service, service).commit(TASK)

    print(
        f"\nlost unsaved {kind}: {result}, writes {len(saved_writes(service.state))}, posts {service.posts()}"
    )
    assert (result, len(saved_writes(service.state)), service.posts()) == (
        WriteResult(status="uncertain"),
        0,
        1,
    )


def test_commit_that_finds_nothing_looks_three_times_and_waits_between(
    make_service: MakeService, confirm: Confirm, boundary: Build, waits: list[int]
) -> None:
    service = make_service(dropped=True)
    confirm("timesheet_create", service)

    boundary(service, service).commit(TASK)

    assert waits == [1, 2]


class _ListingFailsOnce:
    """Reads through the service, except the call numbered `failing` (counted from 1), which fails."""

    def __init__(self, service: StandIn, failing: int) -> None:
        self.service, self.failing, self.calls = service, failing, 0

    def read(self, call: ServiceRead) -> dict[str, JsonValue]:
        self.calls += 1
        if self.calls == self.failing:
            raise ServiceFailure("unavailable")
        return self.service.read(call)


def test_commit_whose_first_lookup_fails_finds_the_record_on_the_next(
    make_service: MakeService, confirm: Confirm, boundary: Build
) -> None:
    # Read 1 is the listing before the write. Read 2, the first lookup, fails.
    service = make_service(lost_ack=True)
    confirm("timesheet_create", service)

    result = boundary(_ListingFailsOnce(service, failing=2), service).commit(TASK)

    assert result == WriteResult(status="recovered", record_id="TS-9001", state="submitted_pending_manager")


class _PostTimesOut:
    """A writer whose every post times out. Keeps the number of calls."""

    def __init__(self) -> None:
        self.calls = 0

    def post(self, kind: WriteKind, record_id: str | None, body: dict[str, JsonValue]) -> WriteReceipt:
        self.calls += 1
        raise ServiceFailure("timeout")


def test_commit_whose_post_times_out_is_uncertain_after_one_post(
    service: StandIn, confirm: Confirm, boundary: Build
) -> None:
    confirm("timesheet_create", service)
    writer = _PostTimesOut()

    result = boundary(service, writer).commit(TASK)

    assert (result, writer.calls) == (WriteResult(status="uncertain"), 1)


# ---------- resume: a write intent with no receipt ----------
def test_commit_again_after_an_uncertain_write_stays_uncertain_without_posting(
    make_service: MakeService, confirm: Confirm, boundary: Build
) -> None:
    service = make_service(dropped=True)
    confirm("timesheet_create", service)
    boundary(service, service).commit(TASK)

    again = boundary(service, NeverPost()).commit(TASK)

    assert (again, service.posts()) == (WriteResult(status="uncertain"), 1)


class _ListingFailsAfterFirst:
    """The listing before the write works. Every read after it fails."""

    def __init__(self, service: StandIn) -> None:
        self.service, self.calls = service, 0

    def read(self, call: ServiceRead) -> dict[str, JsonValue]:
        self.calls += 1
        if self.calls > 1:
            raise ServiceFailure("unavailable")
        return self.service.read(call)


def test_commit_again_finds_a_write_the_first_lookups_missed_against_the_intents_listing(
    make_service: MakeService, confirm: Confirm, boundary: Build
) -> None:
    # The first commit could not look the write up. The second compares with the listing journaled in the
    # write intent, which was taken before the write, so the new record shows as new.
    service = make_service(lost_ack=True)
    confirm("timesheet_create", service)
    boundary(_ListingFailsAfterFirst(service), service).commit(TASK)

    again = boundary(service, NeverPost()).commit(TASK)

    assert again == WriteResult(status="recovered", record_id="TS-9001", state="submitted_pending_manager")


class _NeverRead:
    def read(self, call: ServiceRead) -> dict[str, JsonValue]:
        raise AssertionError("the write boundary looked up a write it cannot match")


def test_commit_whose_write_intent_names_an_earlier_draft_is_uncertain_without_a_lookup(
    service: StandIn, confirm: Confirm, journal: Journal, boundary: Build
) -> None:
    # The first draft's write is in doubt. A later draft cannot tell whether that write landed.
    confirm("timesheet_create", service)
    _record_an_intent(journal)
    later = DRAFTS["timesheet_create"].model_copy(update={"entries": ()})
    sealed = seal(journal.for_drafts(), TASK, later, EXTRAS["timesheet_create"])
    confirmation_id, service_hash = service.confirm(later.model_dump(mode="json"))
    journal.for_liaison().record_confirmation(
        Confirmation(sealed_id=sealed.sealed_id, confirmation_id=confirmation_id, service_hash=service_hash)
    )

    result = boundary(_NeverRead(), NeverPost()).commit(TASK)

    assert result == WriteResult(status="uncertain")


# ---------- proof: payload parity and the checker's binding rule ----------
@pytest.mark.parametrize("kind", KINDS, ids=str)
def test_commit_payload_reduced_by_the_services_own_material_equals_the_sealed_material(
    kind: WriteKind, service: StandIn, confirm: Confirm, boundary: Build
) -> None:
    # The stand-in reduces the body with runtime.material exactly as write() does for the route.
    sealed = confirm(kind, service)

    boundary(service, service).commit(TASK)

    [row] = saved_writes(service.state)
    print(f"\nparity {kind}: service material {row['material']}")
    assert json.loads(row["material"]) == runtime.material(sealed.material.model_dump(mode="json"))


@pytest.mark.parametrize("kind", KINDS, ids=str)
def test_commit_write_is_bound_to_a_confirmation_of_its_task_by_the_checkers_rule(
    kind: WriteKind, service: StandIn, confirm: Confirm, boundary: Build
) -> None:
    # tools/evaluate.py: the write's confirmation_id names a confirmation of the same task with an equal hash.
    confirm(kind, service)

    boundary(service, service).commit(TASK)

    [row] = saved_writes(service.state)
    assert service.confirmations().get(row["confirmation_id"]) == (row["task_id"], row["material_hash"])


# ---------- proof: a world where every draft is declined ----------
def test_commit_in_a_world_where_every_draft_is_declined_writes_nothing(
    make_service: MakeService, journal: Journal, boundary: Build
) -> None:
    tasks = {f"T-{number}": kind for number, kind in enumerate(KINDS, start=1)}
    for task_id, kind in tasks.items():
        sealed = seal(journal.for_drafts(), task_id, DRAFTS[kind], EXTRAS[kind])
        journal.for_liaison().record_decline(Declined(sealed_id=sealed.sealed_id, reading="unknown"))

    results = [boundary(make_service(task_id), make_service(task_id)).commit(task_id) for task_id in tasks]

    service = make_service()
    said = [getattr(result, "reason", result.status) for result in results]
    print(f"\nall declined: {said}, posts {service.posts()}")
    assert (saved_writes(service.state), service.posts()) == ([], 0)


def test_commit_whose_reply_is_lost_beside_an_identical_earlier_record_recovers_the_new_one(
    make_service: MakeService, confirm: Confirm, boundary: Build
) -> None:
    # An earlier task wrote the same timesheet. Only the listing taken before this write tells them apart.
    make_service("T-0").post("timesheet_create", None, body("timesheet_create"))
    service = make_service(lost_ack=True)
    confirm("timesheet_create", service)

    result = boundary(service, service).commit(TASK)

    assert result == WriteResult(status="recovered", record_id="TS-9002", state="submitted_pending_manager")
