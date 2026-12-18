"""The write boundary (ARCHITECTURE.md §5.1, §5.5): the one place a record is written to a company system.

The only module that holds a RecordWriter. It writes the confirmed sealed draft in the journal, and nothing
else: never the graph state, never a resend.
"""

from collections.abc import Callable
from datetime import datetime
from typing import Literal, Protocol

from pydantic import JsonValue

from core.agents.submitter import find_change, list_records, still_quoted, target_of
from core.contracts import Agent, ContractError, SealedDraft, WriteKind, WriteResult
from core.guards.material import MaterialRefused, Stored, material, material_hash, write_material
from core.journal import Journal, JournalRefused, NotConfirmed, WriteIntent, WriteJournal
from core.ports.service import AcknowledgmentLost, RecordWriter, ServiceFailure, ServiceReader

LOOKUPS = 3  # how many times a lost write is looked for before it is reported as uncertain

# The material fields each route reads from its body. The rest it takes from the path or the stored record.
_SENT: dict[WriteKind, tuple[str, ...]] = {
    "timesheet_create": ("employee_id", "week_start", "entries"),
    "travel_create": ("employee_id", "option_id", "estimate_usd", "charge_code", "exception"),
    "travel_amend": ("option_id", "estimate_usd", "charge_code", "exception"),
    "ticket_create": ("employee_id", "ticket_type", "resource_id", "access_level", "queue"),
    "ticket_comment": (),
}


Reason = Literal[
    "writes_disabled",
    "no_sealed_draft",
    "hash_mismatch",
    "not_confirmed",
    "sealed_row_unreadable",
    "listing_unavailable",
    "quotes_unavailable",
    "hash_does_not_match",
    "material_refused",
    "already_present",
    "option_not_quoted",
    "no_writes",
    "intent_refused",
    "write_refused",
]


_INTENT_REFUSALS: dict[str, Reason] = {"no_writes": "no_writes", "hash_mismatch": "hash_mismatch"}


class Refusal(WriteResult):
    """Nothing was sent. The reason is a fixed word, never a value from the draft."""

    status: Literal["refused"] = "refused"
    reason: Reason


def payload(sealed: SealedDraft, confirmation_id: str) -> dict[str, JsonValue]:
    """The body, built from the sealed row and the confirmation ID alone."""
    draft = sealed.material.model_dump(mode="json")
    extras = sealed.write_extras.model_dump(mode="json", exclude={"kind"})
    return {
        **{name: draft[name] for name in _SENT[sealed.write_extras.kind]},
        **extras,
        "confirmation_id": confirmation_id,
    }


class WriteBoundary:
    def __init__(
        self,
        journal: WriteJournal,
        reader: ServiceReader,
        writer: RecordWriter,
        *,
        writes_enabled: bool,
        now: Callable[[], datetime],
        wait: Callable[[int], None],
    ) -> None:
        self._journal, self._reader, self._writer = journal, reader, writer
        self._writes_enabled, self._now, self._wait = writes_enabled, now, wait

    def commit(self, task_id: str) -> WriteResult:
        if not self._writes_enabled:
            return Refusal(reason="writes_disabled")
        done = self._journal.receipt_for(task_id)
        if done is not None:
            return done
        try:
            sealed = self._journal.confirmed_draft(task_id)
        except NotConfirmed as unconfirmed:
            return Refusal(reason=unconfirmed.reason)
        except ContractError:
            return Refusal(reason="sealed_row_unreadable")
        # The row must still hash to its own sealed hash. The recheck of the payload below cannot see a
        # comment's material fields, which the service copies from the ticket (experiment (b)).
        if material_hash(material(sealed.material.model_dump(mode="json"))) != sealed.material_hash:
            return Refusal(reason="hash_does_not_match")
        confirmation = self._journal.confirmation_for(sealed.sealed_id)
        if confirmation is None:
            return Refusal(reason="not_confirmed")
        # An intent with no receipt: the write may have landed. Look for it, never post again.
        started = self._journal.write_intent_for(task_id)
        if started is not None:
            if started.sealed_id != sealed.sealed_id:
                return WriteResult(status="uncertain")  # a later draft cannot tell whether that write landed
            return self._look_up(sealed, started.before)
        try:
            listing = list_records(self._reader, sealed.material)
        except ServiceFailure:
            return Refusal(reason="listing_unavailable")
        body = payload(sealed, confirmation.confirmation_id)
        # Hashed as the service will hash it, with the stored record it will read for a change.
        target = target_of(sealed.material)
        stored = Stored(target, listing[target]) if target in listing else None
        try:
            sent = material_hash(write_material(sealed.write_extras.kind, body, stored))
        except MaterialRefused:
            return Refusal(reason="material_refused")
        if sent != sealed.material_hash or sent != confirmation.service_hash:
            return Refusal(reason="hash_does_not_match")
        # Only a change can already be shown. Refusing it keeps a later lookup able to tell ours from it.
        if find_change(sealed, listing, before=listing.keys()) is not None:
            return Refusal(reason="already_present")
        # Before the intent: once it is journaled, a later commit only looks up (D-46).
        try:
            if not still_quoted(self._reader, sealed):
                return Refusal(reason="option_not_quoted")
        except ServiceFailure:
            return Refusal(reason="quotes_unavailable")
        before = tuple(sorted(listing))
        intent = WriteIntent(task_id=task_id, sealed_id=sealed.sealed_id, started=self._now(), before=before)
        try:
            self._journal.record_write_intent(intent)
        except JournalRefused as refused:
            return Refusal(reason=_INTENT_REFUSALS.get(refused.rule, "intent_refused"))
        try:
            receipt = self._writer.post(sealed.write_extras.kind, target or None, body)
        except (AcknowledgmentLost, ServiceFailure) as failed:
            # A refusal is an answer, from the gateway before the network or from the service before it
            # saves: nothing landed, so there is nothing to look up. Any other failure may follow a save.
            if isinstance(failed, ServiceFailure) and failed.kind == "refused":
                return Refusal(reason="write_refused")
            return self._look_up(sealed, before)
        written = WriteResult(status="written", record_id=receipt.record_id, state=receipt.state)
        self._journal.record_receipt(task_id, written)
        return written

    def _look_up(self, sealed: SealedDraft, before: tuple[str, ...]) -> WriteResult:
        """After a lost reply: find the change in the listing. Never send it again (D-07)."""
        for attempt in range(LOOKUPS):
            if attempt:
                self._wait(attempt)
            try:
                found = find_change(sealed, list_records(self._reader, sealed.material), before)
            except ServiceFailure:
                continue  # a lookup that could not read the listing found nothing
            if found is not None:
                recovered = WriteResult(status="recovered", record_id=found.record_id, state=found.state)
                self._journal.record_receipt(sealed.task_id, recovered)
                return recovered
        return WriteResult(status="uncertain")


class _TaskGateway(Protocol):
    """What one task's gateway hands the boundary: the Submitter's reader and the writer."""

    def client(self, agent: Agent) -> ServiceReader: ...

    def record_writer(self) -> RecordWriter: ...


def boundary_for(
    gateway: _TaskGateway,
    journal: Journal,
    *,
    writes_enabled: bool,
    now: Callable[[], datetime],
    wait: Callable[[int], None],
) -> WriteBoundary:
    """One task's boundary, built here so that no other module names the writer (§5.1)."""
    return WriteBoundary(
        journal.for_submitter(),
        gateway.client("submitter"),
        gateway.record_writer(),
        writes_enabled=writes_enabled,
        now=now,
        wait=wait,
    )
