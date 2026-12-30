"""The Employee Liaison (ARCHITECTURE.md §4.1, §5.6): the only part that asks the employee or shows a draft.

Both calls look in the journal first, so a node that runs again spends nothing (§4.1 rule 4). The budgets are
counted from the journal, because a new attempt at a task starts with clean state (rule 9).
"""

from collections.abc import Callable, Mapping
from typing import Literal

from core.contracts import Confirmation, Declined, HashMismatch, Id, QuestionNeed, SealedDraft, Shape
from core.gateway.airlock import Register
from core.gateway.egress import scan
from core.guards.material import material
from core.guards.preflight import Refused
from core.journal import LiaisonJournal
from core.ports.employee_channel import ChannelClosed, Confirmed, EmployeeChannel
from core.ports.service import ServiceFailure
from core.records import Answer

# Below the service's caps of 8 and 3 (D-12). The margin absorbs a call the service counted and the journal
# did not, after a crash between the two.
QUESTION_BUDGET = 6
CONFIRMATION_BUDGET = 2

# One question per reason, filled only from the need's template_vars: IDs, dates and times, never a title.
# The kernel may say a var in words (`words` of the Liaison). An empty `event_id` takes the ID out.
_WORKED = "Did you work in that time? If so, on what and for how long?"
_ENTRY_ID = " ({event_id})"
_ENTRY = f"on {{day}} from {{start}} to {{end}}{_ENTRY_ID}"
QUESTIONS: Mapping[str, str] = {
    "hold": f"Your calendar has a hold {_ENTRY}. {_WORKED}",
    "uncovered_event": f"Your notes do not cover the calendar entry {_ENTRY}. {_WORKED}",
    "unclear_work": f"What did you work on, and for how long, in the calendar entry {_ENTRY}?",
    "charge_code": "This request could be charged to any of these projects: {projects}. Which one is it?",
    "history_unknown": (
        "Have you used {resource_id} before? "
        "Please say if it worked before, if you never had access, or if you have not tried."
    ),
    "which_record": "More than one of your records fits this request: {records}. Which one do you mean?",
}


class BudgetReached(Shape):
    budget: Literal["questions", "confirmations"]


class Closed(Shape):
    """No reply will come. `cap_reached` is the service's own cap, which our budgets should never meet."""

    kind: Literal["cap_reached", "no_response"]


Refusal = Literal["first_not_declined", "no_field_named", "named_field_unchanged"]


class SecondDraftRefused(Shape):
    """A later draft is shown only when a field the last decline named has changed (§5.6)."""

    sealed_id: Id
    reason: Refusal


class NotShown(Shape):
    """The channel refused the draft, so the employee saw nothing. The gateway does this before the network
    when the reads that list the draft's option or record have not been made (D-39, D-46). Nothing is
    journaled and no attempt is spent, so the same draft can be shown once the reads are made."""

    sealed_id: Id


class NotSealed(Exception):
    """The draft is not a row of this task's journal. Names the sealed ID only."""


AskResult = Answer | BudgetReached | Closed | Refused
ConfirmResult = (
    Confirmation | Declined | HashMismatch | BudgetReached | Closed | SecondDraftRefused | NotShown
)


def _why_not_again(first: SealedDraft, said_no: Declined | None, second: SealedDraft) -> Refusal | None:
    """Why the next draft is not shown. The drafts are compared as the service reduces them, field by field:
    two hashes that differ say only that some field changed, not that the named one did."""
    if said_no is None:
        return "first_not_declined"
    if not said_no.fields:
        return "no_field_named"
    before = material(first.material.model_dump(mode="json"))
    after = material(second.material.model_dump(mode="json"))
    if all(before.get(field) == after.get(field) for field in said_no.fields):
        return "named_field_unchanged"
    return None


def _filled(reason: str, told: Mapping[str, str]) -> str:
    template = QUESTIONS[reason]
    if told.get("event_id") == "":
        template = template.replace(_ENTRY_ID, "")
    return template.format(**told)


class Liaison:
    def __init__(
        self,
        task_id: str,
        journal: LiaisonJournal,
        channel: EmployeeChannel,
        decline_map: Mapping[str, Callable[[str], Declined]],
        register: Register | None = None,
        words: Callable[[QuestionNeed], Mapping[str, str]] | None = None,
    ) -> None:
        """`words` says the vars of a need in words. Without it a question shows them as they are."""
        self._words = words or (lambda _need: {})
        self._register = register or Register()
        self._task_id = task_id
        self._journal = journal
        self._channel = channel
        self._decline_map = decline_map

    def ask(self, need: QuestionNeed) -> AskResult:
        if found := self._journal.answer_for(self._task_id, need.about):
            return found
        if self._journal.answer_count(self._task_id) >= QUESTION_BUDGET:
            return BudgetReached(budget="questions")
        told = dict(need.template_vars)
        words = self._words(need)
        in_words = {**told, **words}
        question = _filled(need.reason, in_words)
        # Words that may not leave give way to the IDs. They are read again without their slots, because the
        # scan reads no `resource_id` for secrets, and in the whole question, which can make a private title
        # out of a name and the wording around it.
        if scan([in_words, list(words.values()), question], self._register):
            if scan(told, self._register):
                return Refused(check="scan", field=None)
            question = _filled(need.reason, told)
        try:
            answer = self._channel.ask(need.about, question)
        except ChannelClosed as closed:
            return Closed(kind=closed.kind)
        return self._journal.record_answer(self._task_id, need.about, answer)

    def confirm(self, sealed: SealedDraft) -> ConfirmResult:
        # One mismatch ends the task: no draft of it is shown again, and the journal refuses its write (D-33).
        if mismatches := self._journal.hash_mismatches(self._task_id):
            return mismatches[0]
        if confirmed := self._journal.confirmation_for(sealed.sealed_id):
            return confirmed
        if declined := self._journal.decline_for(sealed.sealed_id):
            return declined
        drafts = self._journal.sealed_drafts(self._task_id)
        if sealed not in drafts:
            raise NotSealed(sealed.sealed_id)
        # An attempt is a draft with a journaled reply. A sealed row that was never shown spent nothing.
        attempts = [
            (draft, said_no)
            for draft in drafts
            if (said_no := self._journal.decline_for(draft.sealed_id))
            or self._journal.confirmation_for(draft.sealed_id)
        ]
        if len(attempts) >= CONFIRMATION_BUDGET:
            return BudgetReached(budget="confirmations")
        if attempts and (reason := _why_not_again(*attempts[-1], sealed)):
            return SecondDraftRefused(sealed_id=sealed.sealed_id, reason=reason)
        try:
            reply = self._channel.confirm(sealed.material)
        except ChannelClosed as closed:
            return Closed(kind=closed.kind)
        except ServiceFailure as failed:
            if failed.kind != "refused":
                raise
            return NotShown(sealed_id=sealed.sealed_id)
        if isinstance(reply, Confirmed):
            return self._record_yes(sealed, reply)
        # The comment is read here and goes no further: not into a row, a log line or an error.
        reading = self._decline_map.get(reply.comment)
        declined = (
            reading(sealed.sealed_id) if reading else Declined(sealed_id=sealed.sealed_id, reading="unknown")
        )
        self._journal.record_decline(declined)
        return declined

    def _record_yes(self, sealed: SealedDraft, reply: Confirmed) -> Confirmation | HashMismatch:
        ids = {"sealed_id": sealed.sealed_id, "confirmation_id": reply.confirmation_id}
        if reply.service_hash == sealed.material_hash:
            confirmation = Confirmation(**ids, service_hash=reply.service_hash)
            return self._journal.record_confirmation(confirmation)
        mismatch = HashMismatch(**ids, sealed_hash=sealed.material_hash, service_hash=reply.service_hash)
        self._journal.record_hash_mismatch(mismatch)
        return mismatch
