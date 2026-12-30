"""The Reporter (ARCHITECTURE.md §6.1, §6.2). It is code, and every task ends with exactly one outcome.

The receipt and the state come from a fresh read of the record, the citations from Q7 after the local citation
guard, and the outcome is saved to the journal when the task ends.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any, Literal, NamedTuple

from core.contracts import (
    Action,
    Citation,
    ContractError,
    FollowUp,
    ITFacts,
    ITOutcome,
    MissingItem,
    NodeError,
    Outcome,
    Proposal,
    RouteDecision,
    Shape,
    TimesheetFacts,
    TimesheetOutcome,
    TravelFacts,
    TravelOutcome,
    Workflow,
    WriteResult,
)
from core.gateway.airlock import Register
from core.gateway.egress import scan
from core.guards.citations import Checked, Dropped, check
from core.journal import DraftJournal, StoredOutcome
from core.ports.graph_store import CitationRow, Node, NodeType, TaskCitations, TaskGraph, UnknownNode
from core.ports.service import GetRoute, ServiceFailure, ServiceRead, ServiceReader

# The two states docs/OUTPUT_CONTRACT.md names for an outcome with no record.
CLARIFYING = "draft"
NO_REQUEST = "no_request"
# One question per missing item. Fixed text: no value, name or ID.
FOLLOW_UPS: dict[MissingItem, str] = {
    "unallocated_time": "Some of your time this week has no charge code yet. What should it go against?",
    "charge_code": "Which charge code should this trip be recorded against?",
}
# A Policy node's `status` when the policy governs requests now.
IN_FORCE = "in_force"
# When it governs a request by ruling it out. Only a request the pilot does not cover is one (D-74).
OUT_OF_SCOPE = "out_of_scope"
MIN_MESSAGE = 120  # docs/OUTPUT_CONTRACT.md
# Sent when the Messenger gave no usable message. Kernel text: no value, name, ID or state.
LAST_RESORT_MESSAGE = (
    "I worked on your request, but I could not prepare the full message about it. Please look at the request "
    "in the system it belongs to, and ask the service desk if anything there looks wrong."
)
# Added after any finished message (§5.7). Fixed text: not the secret, its length or where it stood. The scan
# can be wrong, so it does not say that there was one.
CUT_SECRET_NOTICE = (
    "Something that looks like a password or a code was removed before I read what you wrote, so please "
    "change it if it was a real one."
)
# The one record a Reporter may read (§2.3): by ID, on its own workflow's route.
_RECORD_ROUTES: dict[Workflow, GetRoute] = {
    "timesheet": "/v1/timesheets/{id}",
    "travel": "/v1/travel/requests/{id}",
    "it": "/v1/it/tickets/{id}",
}
# The finding that names the record a no_action outcome refers to. Another workflow's record is not it.
_RECORD_FINDING: dict[Workflow, str] = {
    "timesheet": "existing_timesheet",
    "travel": "pending_trip_request",
    "it": "open_ticket",
}
_OUTCOMES: dict[Workflow, type[TimesheetOutcome] | type[TravelOutcome] | type[ITOutcome]] = {
    "timesheet": TimesheetOutcome,
    "travel": TravelOutcome,
    "it": ITOutcome,
}
# What a task that proposed nothing reports: every point unsettled.
_EMPTY_FACTS: dict[Workflow, Shape] = {
    "timesheet": TimesheetFacts(week_start=None, entries=(), confirmed_minutes=0, open_items=()),
    "travel": TravelFacts(
        request_ref="",
        depart_date=None,
        return_date=None,
        option_id="",
        estimate_usd=None,
        exception_required=False,
        charge_code="",
    ),
    "it": ITFacts(resource_id="", access_level=None, ticket_type="none", queue="", existing_ticket=""),
}


def read_state(service: ServiceReader, workflow: Workflow, record_id: str) -> str | None:
    """The state the system of record shows now, by one GET of the record by ID. None when the read fails or
    the body has no state string. The final pass before the file is written calls this again (§6.1)."""
    try:
        body = service.read(ServiceRead(route=_RECORD_ROUTES[workflow], id=record_id))
    except ServiceFailure:  # the gateway's refusals are ServiceFailures too
        return None
    state = body.get("state")
    return state if isinstance(state, str) and state else None


@dataclass(frozen=True, slots=True)
class Ended:
    """What the kernel knows when a task ends."""

    task_id: str
    employee_id: str
    workflow: Workflow
    required_evidence: tuple[frozenset[NodeType], ...]  # WorkflowSpec.required_evidence
    route: RouteDecision | None = None
    proposal: Proposal[Any, Any] | None = None
    write: WriteResult | None = None
    message: str | None = None  # a finished employee message. A writer model would give it (§5.7).
    tell: Callable[[Outcome], str | None] | None = None  # the message of an outcome, when none is finished
    error: NodeError | None = None


StateFrom = Literal["fresh_read", "write_response", "graph", "none"]


class _Receipt(NamedTuple):
    record_id: str
    state: str
    came_from: StateFrom


# Of the outcome. The message and the citations are scanned one by one, so that one hit loses only itself. The
# rest is fixed wording, or the ID and the state the service gave its own record.
_SCANNED = {"facts", "policy_ids"}
_NO_RECEIPT = _Receipt("", CLARIFYING, "none")
_UNCHECKED = Checked(citations=(), dropped=(), gaps=())


class _Built(NamedTuple):
    outcome: Outcome
    state_from: StateFrom
    checked: Checked = _UNCHECKED
    unexpected_failure: bool = False


class Report(Shape):
    outcome: Outcome
    dropped: tuple[Dropped, ...]
    gaps: tuple[tuple[NodeType, ...], ...]
    last_resort_message: bool
    state_from: StateFrom  # "none": no record to read
    final: bool
    retryable: bool
    saved: bool  # False when the journal refused the row or could not write it
    unexpected_failure: bool  # a port failed in a way its contract does not name. The outcome is still one.


class Reporter:
    def __init__(
        self,
        graph: TaskGraph,
        journal: DraftJournal,
        service: ServiceReader,
        register: Register | None = None,
        *,
        request_was_cut: bool = False,
    ) -> None:
        self._request_was_cut = request_was_cut
        self._register = register or Register()
        self._graph = graph
        self._journal = journal
        self._service = service

    def report(self, ended: Ended) -> Report:
        """Total: whatever failed before or inside the Reporter, the task ends with one outcome (§6.1)."""
        try:
            built = self._build(ended, LAST_RESORT_MESSAGE)
        # The Reporter is the last node, so nothing after it can turn a failure into an outcome. Whatever
        # a port raises that its contract did not name, the task still ends with one.
        except Exception:
            built = _Built(*_unread(ended, LAST_RESORT_MESSAGE), unexpected_failure=True)
        if scan(built.outcome.model_dump(mode="json", include=_SCANNED), self._register):
            # Nothing of the proposal leaves. A record that was written is still reported.
            ended = replace(ended, route=None, proposal=None, tell=None)
            outcome, state_from = _unread(ended, LAST_RESORT_MESSAGE)
            built = _Built(outcome, state_from, built.checked, built.unexpected_failure)
        # Last, because it says what the outcome says: the action taken and the state of the record.
        message, last_resort = _message(_words_for(ended, built.outcome), self._register)
        is_secret_cut = self._request_was_cut or self._register.own_secret_was_cut
        message = with_notice(message, is_secret_cut=is_secret_cut)
        built = built._replace(outcome=built.outcome.model_copy(update={"employee_message": message}))
        return self._finish(ended, built, last_resort)

    def _build(self, ended: Ended, message: str) -> _Built:
        unexpected = False
        try:
            rows = self._graph.query(TaskCitations())
        # The graph port names no failure for a query, and a store can fail in many ways.
        except Exception:
            if not _landed(ended.write):
                raise
            # A record was written. The outcome loses its citations and keeps the fresh read of the record.
            rows, unexpected = (), True
        sources = self._sources(rows)
        checked = check(
            rows,
            sources,
            task_id=ended.task_id,
            employee_id=ended.employee_id,
            required=ended.required_evidence,
            register=self._register,
        )
        action = _action(ended)
        missing = _missing(ended, action)
        receipt = self._receipt(ended, action)
        policy_ids = _governing(sources, ended.route)
        try:
            outcome = _outcome(
                ended,
                action=action,
                facts=ended.proposal.facts if ended.proposal is not None else _EMPTY_FACTS[ended.workflow],
                policy_ids=policy_ids,
                missing=missing,
                receipt=receipt,
                citations=checked.citations,
                message=message,
            )
        except ContractError:  # the route or the facts do not fit this workflow's outcome
            # A record that was written exists whatever else is wrong, so the outcome still names it.
            receipt = receipt if _landed(ended.write) else _NO_RECEIPT
            outcome = _fallback(ended, policy_ids, checked.citations, message, receipt)
        return _Built(outcome, receipt.came_from, checked, unexpected)

    def _finish(self, ended: Ended, built: _Built, last_resort: bool) -> Report:
        outcome, checked = built.outcome, built.checked
        # §8.3: only an outage before any confirmation is tried again. Anything else is final.
        retryable = (
            outcome.action == "clarify" and _dependency_down(ended) and not self._confirmed(ended.task_id)
        )
        try:
            self._journal.record_outcome(
                StoredOutcome(outcome=outcome, final=not retryable, retryable=retryable)
            )
            saved = True
        # JournalRefused: the outcomes table takes one row per task. Anything else: the file could not be
        # written. Either way the caller still gets the outcome, marked as not saved.
        except Exception:
            saved = False
        return Report(
            outcome=outcome,
            dropped=checked.dropped,
            gaps=checked.gaps,
            last_resort_message=last_resort,
            state_from=built.state_from,
            final=not retryable,
            retryable=retryable,
            saved=saved,
            unexpected_failure=built.unexpected_failure,
        )

    def _receipt(self, ended: Ended, action: Action) -> _Receipt:
        write = ended.write
        if write is not None and write.record_id is not None and write.state is not None:  # it landed
            state = read_state(self._service, ended.workflow, write.record_id)
            if state is not None:
                return _Receipt(write.record_id, state, "fresh_read")
            return _Receipt(write.record_id, write.state, "write_response")
        record_id = _existing_record(ended) if action == "no_action" else None
        if record_id is not None:
            state = read_state(self._service, ended.workflow, record_id)
            if state is not None:
                return _Receipt(record_id, state, "fresh_read")
            state = self._graph_state(record_id)
            if state is not None:
                return _Receipt(record_id, state, "graph")
        if action == "no_action":
            return _Receipt("", NO_REQUEST, "none")
        return _Receipt("", CLARIFYING, "none")

    def _confirmed(self, task_id: str) -> bool:
        """True also when the journal cannot say: only a task known to be unconfirmed is tried again."""
        try:
            drafts = self._journal.sealed_drafts(task_id)
            return any(self._journal.confirmation_for(d.sealed_id) is not None for d in drafts)
        except Exception:
            return True

    def _sources(self, rows: tuple[CitationRow, ...]) -> dict[str, Node]:
        """The node behind each cited source. An unknown one is left out, so the guard drops its row."""
        sources: dict[str, Node] = {}
        for row in rows:
            try:
                sources[row.source_id] = self._graph.node(row.source_id)
            except UnknownNode:
                continue
        return sources

    def _graph_state(self, record_id: str) -> str | None:
        """The state the record had when the evidence was read. Older than a fresh read, so second choice."""
        try:
            state = self._graph.node(record_id).props.get("state")
        except UnknownNode:
            return None
        return state if isinstance(state, str) and state else None


def _outcome(
    ended: Ended,
    *,
    action: Action,
    facts: Shape,
    policy_ids: tuple[str, ...],
    missing: tuple[MissingItem, ...],
    receipt: _Receipt,
    citations: tuple[Citation, ...],
    message: str,
) -> Outcome:
    """Raises ContractError when the action, the facts or a missing item do not fit the workflow's outcome."""
    fields = {
        "task_id": ended.task_id,
        "action": action,
        "facts": facts,
        "policy_ids": policy_ids,
        "missing_information": missing,
        "follow_up_questions": tuple(FollowUp(field=item, question=FOLLOW_UPS[item]) for item in missing),
        "receipt_ref": receipt.record_id,
        "workflow_state": receipt.state,
        "citations": citations,
        "employee_message": message,
    }
    return _OUTCOMES[ended.workflow].model_validate(fields)


def _fallback(
    ended: Ended,
    policy_ids: tuple[str, ...],
    citations: tuple[Citation, ...],
    message: str,
    receipt: _Receipt = _NO_RECEIPT,
) -> Outcome:
    """Clarify with the facts so far and no missing item. Every value here fits every workflow."""
    empty = _EMPTY_FACTS[ended.workflow]
    proposed = ended.proposal.facts if ended.proposal is not None else None
    return _outcome(
        ended,
        action="clarify",
        facts=proposed if isinstance(proposed, type(empty)) else empty,
        policy_ids=policy_ids,
        missing=(),
        receipt=receipt,
        citations=citations,
        message=message,
    )


def _unread(ended: Ended, message: str) -> tuple[Outcome, StateFrom]:
    """The outcome from what the kernel holds alone, with nothing read. A landed write is still reported, with
    the state its response gave, because the record exists."""
    write = ended.write
    if write is None or write.record_id is None or write.state is None:
        return _fallback(ended, (), (), message), "none"
    receipt = _Receipt(write.record_id, write.state, "write_response")
    try:
        outcome = _outcome(
            ended,
            action=_action(ended),
            facts=ended.proposal.facts if ended.proposal is not None else _EMPTY_FACTS[ended.workflow],
            policy_ids=(),
            missing=(),
            receipt=receipt,
            citations=(),
            message=message,
        )
    except ContractError:
        outcome = _fallback(ended, (), (), message, receipt)
    return outcome, receipt.came_from


def nothing_done(task_id: str, workflow: Workflow, *, is_secret_cut: bool = False) -> Outcome:
    """The outcome of a request that no run finished. Fixed words only: it claims nothing."""
    message = with_notice(LAST_RESORT_MESSAGE, is_secret_cut=is_secret_cut)
    return _unread(Ended(task_id, "", workflow, ()), message)[0]


def _governing(sources: dict[str, Node], route: RouteDecision | None) -> tuple[str, ...]:
    """The cited policies that govern the request. Any other policy is never listed, even when cited."""
    not_covered = route is not None and route.reason == "unsupported"
    holds = {IN_FORCE, OUT_OF_SCOPE} if not_covered else {IN_FORCE}
    return tuple(
        sorted(i for i, n in sources.items() if n.type == "Policy" and n.props.get("status") in holds)
    )


def _words_for(ended: Ended, outcome: Outcome) -> str | None:
    if ended.message is not None or ended.tell is None:
        return ended.message
    try:
        return ended.tell(outcome)
    except Exception:  # a plug-in's brief or template broke. The outcome is right all the same.
        return None


def _message(given: str | None, register: Register) -> tuple[str, bool]:
    """The Messenger's message, or the last resort and True. The checker strips before it counts."""
    if given is not None and scan(given, register):
        return LAST_RESORT_MESSAGE, True
    if given is not None and len(given.strip()) >= MIN_MESSAGE:
        return given, False
    return LAST_RESORT_MESSAGE, True


def with_notice(message: str, *, is_secret_cut: bool) -> str:
    """The finished message, and the notice after it when a secret was cut from the employee's own words. It
    comes last, so it never decides which message is sent."""
    return f"{message} {CUT_SECRET_NOTICE}" if is_secret_cut else message


def _existing_record(ended: Ended) -> str | None:
    """The record a no_action outcome refers to: the one a finding says is already there."""
    findings = ended.proposal.findings if ended.proposal is not None else ()
    return next((f.subject_id for f in findings if f.kind == _RECORD_FINDING[ended.workflow]), None)


def _missing(ended: Ended, action: Action) -> tuple[MissingItem, ...]:
    """The route's missing items, only when the outcome is the route's own action. Only a clarify has any."""
    route = ended.route
    if route is None or ended.error is not None or action != route.action:
        return ()
    return route.missing


def _dependency_down(ended: Ended) -> bool:
    by_route = ended.route is not None and ended.route.reason == "dependency_down"
    return by_route or (ended.error is not None and ended.error.kind == "dependency_down")


def _landed(write: WriteResult | None) -> bool:
    return write is not None and write.status in ("written", "recovered")


def _action(ended: Ended) -> Action:
    """Nothing is claimed as written unless it landed: an uncertain or refused write is a clarify (§5.5)."""
    route = ended.route
    if route is not None and route.reason == "confirmed":
        return route.action if _landed(ended.write) else "clarify"
    if route is None or ended.error is not None:
        return "clarify"
    return route.action
