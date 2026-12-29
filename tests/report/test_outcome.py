"""The Reporter (ARCHITECTURE.md §6.1, §6.2): every task ends with exactly one outcome.

Fakes come in through the ports: a graph with prepared Q7 rows, a scripted service, a real journal in the
test's own folder. IDs and text are invented. Timesheet values are shapes passed through, never a labelled
answer.
"""

import sqlite3
from collections.abc import Iterator, Mapping
from datetime import date
from pathlib import Path
from typing import Any, cast, get_args

import pytest
from pydantic import JsonValue

from core.contracts import (
    Citation,
    Confirmation,
    Entry,
    Finding,
    FollowUp,
    ITFacts,
    MissingItem,
    NodeError,
    Outcome,
    Proposal,
    RouteDecision,
    SealedDraft,
    Shape,
    TimesheetFacts,
    TravelDraft,
    TravelFacts,
    TripExtras,
    Workflow,
    WriteResult,
)
from core.gateway.airlock import Register
from core.guards.citations import Dropped
from core.journal import DraftJournal, Journal, StoredOutcome, open_journal
from core.ports.graph_store import CitationRow, Node, NodeType, TaskCitations
from core.ports.service import ServiceFailure, ServiceRead
from core.report.outcome import FOLLOW_UPS, LAST_RESORT_MESSAGE, Ended, Reporter, read_state
from tests.fakes import InMemoryTaskGraph, NoRecordedAnswer

TASK = "T-100"
EMPLOYEE = "E-7"
MONDAY = date(2030, 3, 4)
IT_FACTS = ITFacts(
    resource_id="RES-X1",
    access_level="read",
    ticket_type="access_request",
    queue="Queue A",
    existing_ticket="",
)
TRAVEL_FACTS = TravelFacts(
    request_ref="",
    depart_date=MONDAY,
    return_date=date(2030, 3, 5),
    option_id="OPT-X1",
    estimate_usd=900,
    exception_required=False,
    charge_code="CODE-X1",
)
TIMESHEET_FACTS = TimesheetFacts(
    week_start=MONDAY,
    entries=(Entry(day=MONDAY, code="CODE-X2", minutes=90),),
    confirmed_minutes=90,
    open_items=("EV-X1",),
)
FACTS: dict[Workflow, Shape] = {"timesheet": TIMESHEET_FACTS, "travel": TRAVEL_FACTS, "it": IT_FACTS}
SUBMIT = RouteDecision(action="submit", reason="confirmed")
GOOD_MESSAGE = "Your request is in. " * 7


class ScriptedService:
    """Answers each read by route and ID from a script: a body, or a failure. An unscripted read fails."""

    def __init__(
        self, replies: Mapping[tuple[str, str | None], dict[str, JsonValue] | ServiceFailure]
    ) -> None:
        self.replies = dict(replies)
        self.reads: list[ServiceRead] = []

    def read(self, call: ServiceRead) -> dict[str, JsonValue]:
        self.reads.append(call)
        reply = self.replies.get((call.route, call.id))
        if reply is None:
            raise NoRecordedAnswer(f"no reply scripted for {call.route}")
        if isinstance(reply, ServiceFailure):
            raise reply
        return reply


def _graph(rows: tuple[CitationRow, ...] = (), nodes: tuple[Node, ...] = ()) -> InMemoryTaskGraph:
    return InMemoryTaskGraph({n.id: n for n in nodes}, {TaskCitations(): rows})


def _ended(workflow: Workflow = "it", **fields: Any) -> Ended:
    values: dict[str, Any] = {
        "task_id": TASK,
        "employee_id": EMPLOYEE,
        "workflow": workflow,
        "required_evidence": (),
        "message": GOOD_MESSAGE,
        **fields,
    }
    return Ended(**values)


@pytest.fixture
def journal(tmp_path: Path) -> Iterator[Journal]:
    journal = open_journal(tmp_path / "state")
    yield journal
    journal.close()


@pytest.fixture
def drafts(journal: Journal) -> DraftJournal:
    return journal.for_drafts()


def _reporter(
    drafts: DraftJournal,
    graph: InMemoryTaskGraph | None = None,
    service: ScriptedService | None = None,
) -> Reporter:
    return Reporter(graph or _graph(), drafts, service or ScriptedService({}))


# ---------- facts ----------
@pytest.mark.parametrize("workflow", ["timesheet", "travel", "it"])
def test_report_outcome_facts_equal_the_proposed_facts(drafts: DraftJournal, workflow: Workflow) -> None:
    ended = _ended(
        workflow,
        route=RouteDecision(action="clarify", reason="not_ready"),
        proposal=Proposal(facts=FACTS[workflow]),
    )

    report = _reporter(drafts).report(ended)

    assert report.outcome.facts == FACTS[workflow]


EMPTY_FACTS: dict[Workflow, Shape] = {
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


@pytest.mark.parametrize("workflow", ["timesheet", "travel", "it"])
def test_report_without_a_proposal_carries_the_workflows_empty_facts(
    drafts: DraftJournal, workflow: Workflow
) -> None:
    ended = _ended(workflow, route=RouteDecision(action="clarify", reason="not_ready"))

    report = _reporter(drafts).report(ended)

    assert report.outcome.facts == EMPTY_FACTS[workflow]


# ---------- action ----------
TICKET_ROUTE = "/v1/it/tickets/{id}"
WRITTEN = WriteResult(status="written", record_id="IT-X1", state="pending_owner_approval")


def _ticket(state: str) -> ScriptedService:
    return ScriptedService({(TICKET_ROUTE, "IT-X1"): {"ticket_id": "IT-X1", "state": state}})


def test_report_confirmed_route_with_a_landed_write_ends_as_the_routes_action(drafts: DraftJournal) -> None:
    ended = _ended(route=SUBMIT, proposal=Proposal(facts=IT_FACTS), write=WRITTEN)

    report = _reporter(drafts, service=_ticket("pending_owner_approval")).report(ended)

    assert report.outcome.action == "submit"


def test_report_route_that_needs_no_write_ends_as_the_routes_action(drafts: DraftJournal) -> None:
    ended = _ended(
        route=RouteDecision(action="no_action", reason="already_held"), proposal=Proposal(facts=IT_FACTS)
    )

    report = _reporter(drafts).report(ended)

    assert report.outcome.action == "no_action"


def test_report_node_error_with_a_route_that_needs_no_write_ends_as_clarify(drafts: DraftJournal) -> None:
    ended = _ended(
        route=RouteDecision(action="no_action", reason="already_held"),
        proposal=Proposal(facts=IT_FACTS),
        error=NodeError(node="messenger", kind="bug"),
    )

    report = _reporter(drafts).report(ended)

    assert report.outcome.action == "clarify"


@pytest.mark.parametrize(
    "write",
    [WriteResult(status="uncertain"), WriteResult(status="refused"), None],
    ids=["uncertain", "refused", "missing"],
)
def test_report_confirmed_route_without_a_landed_write_ends_as_clarify(
    drafts: DraftJournal, write: WriteResult | None
) -> None:
    ended = _ended(route=SUBMIT, proposal=Proposal(facts=IT_FACTS), write=write)

    report = _reporter(drafts).report(ended)

    assert report.outcome.action == "clarify"


# ---------- the state read ----------
@pytest.mark.parametrize(
    ("workflow", "route"),
    [
        ("timesheet", "/v1/timesheets/{id}"),
        ("travel", "/v1/travel/requests/{id}"),
        ("it", "/v1/it/tickets/{id}"),
    ],
)
def test_read_state_reads_the_record_by_id_on_its_workflows_route(workflow: Workflow, route: str) -> None:
    service = ScriptedService({(route, "REC-1"): {"state": "approved"}})

    assert read_state(service, workflow, "REC-1") == "approved"


def test_read_state_of_a_read_that_fails_is_none() -> None:
    service = ScriptedService({(TICKET_ROUTE, "IT-X1"): ServiceFailure("refused")})

    assert read_state(service, "it", "IT-X1") is None


@pytest.mark.parametrize(
    "body",
    [{"ticket_id": "IT-X1"}, {"state": ""}, {"state": 3}, {"state": None}],
    ids=["missing", "empty", "number", "null"],
)
def test_read_state_of_a_body_without_a_state_string_is_none(body: dict[str, JsonValue]) -> None:
    service = ScriptedService({(TICKET_ROUTE, "IT-X1"): body})

    assert read_state(service, "it", "IT-X1") is None


# ---------- receipt and state ----------
def test_report_after_a_write_reports_the_state_read_fresh_not_the_write_response(
    drafts: DraftJournal,
) -> None:
    # The approver moved the record between the write and the read.
    ended = _ended(route=SUBMIT, proposal=Proposal(facts=IT_FACTS), write=WRITTEN)

    report = _reporter(drafts, service=_ticket("approved")).report(ended)

    assert (report.outcome.receipt_ref, report.outcome.workflow_state, report.state_from) == (
        "IT-X1",
        "approved",
        "fresh_read",
    )


def test_report_after_a_write_whose_read_fails_reports_the_write_response_state(drafts: DraftJournal) -> None:
    service = ScriptedService({(TICKET_ROUTE, "IT-X1"): ServiceFailure("refused")})
    ended = _ended(route=SUBMIT, proposal=Proposal(facts=IT_FACTS), write=WRITTEN)

    report = _reporter(drafts, service=service).report(ended)

    assert (report.outcome.receipt_ref, report.outcome.workflow_state, report.state_from) == (
        "IT-X1",
        "pending_owner_approval",
        "write_response",
    )


def test_report_no_action_without_a_record_finding_has_no_receipt_and_state_no_request(
    drafts: DraftJournal,
) -> None:
    ended = _ended(
        route=RouteDecision(action="no_action", reason="already_held"), proposal=Proposal(facts=IT_FACTS)
    )

    report = _reporter(drafts).report(ended)

    assert (report.outcome.receipt_ref, report.outcome.workflow_state, report.state_from) == (
        "",
        "no_request",
        "none",
    )


def test_report_clarify_has_no_receipt_and_state_draft(drafts: DraftJournal) -> None:
    ended = _ended(
        route=RouteDecision(action="clarify", reason="not_ready"), proposal=Proposal(facts=IT_FACTS)
    )

    report = _reporter(drafts).report(ended)

    assert (report.outcome.receipt_ref, report.outcome.workflow_state, report.state_from) == (
        "",
        "draft",
        "none",
    )


TRIP_ROUTE = "/v1/travel/requests/{id}"
WITHHELD = RouteDecision(action="no_action", reason="withheld")
PENDING_TRIP = Finding(
    finding_id="F-1", agent="travel", kind="pending_trip_request", subject_id="TR-X9", support=("TR-X9",)
)
TRIP_NODE = Node(id="TR-X9", type="TravelRequest", props={"state": "pending_manager"}, raw='{"x": 1}')


def test_report_no_action_with_a_record_finding_reports_that_record_read_fresh(drafts: DraftJournal) -> None:
    service = ScriptedService({(TRIP_ROUTE, "TR-X9"): {"request_id": "TR-X9", "state": "approved"}})
    ended = _ended("travel", route=WITHHELD, proposal=Proposal(facts=TRAVEL_FACTS, findings=(PENDING_TRIP,)))

    report = _reporter(drafts, service=service).report(ended)

    assert (report.outcome.receipt_ref, report.outcome.workflow_state, report.state_from) == (
        "TR-X9",
        "approved",
        "fresh_read",
    )


def test_report_record_finding_of_another_workflow_is_not_the_outcomes_record(drafts: DraftJournal) -> None:
    # A trip request found on the way is not the record an IT outcome refers to.
    service = ScriptedService({(TICKET_ROUTE, "TR-X9"): ServiceFailure("not_found")})
    ended = _ended("it", route=NOTED, proposal=Proposal(facts=IT_FACTS, findings=(PENDING_TRIP,)))

    report = _reporter(drafts, graph=_graph(nodes=(TRIP_NODE,)), service=service).report(ended)

    assert (report.outcome.action, report.outcome.receipt_ref, report.outcome.workflow_state) == (
        "no_action",
        "",
        "no_request",
    )


def test_report_record_finding_whose_read_fails_takes_the_state_the_graph_holds(drafts: DraftJournal) -> None:
    service = ScriptedService({(TRIP_ROUTE, "TR-X9"): ServiceFailure("unavailable")})
    ended = _ended("travel", route=WITHHELD, proposal=Proposal(facts=TRAVEL_FACTS, findings=(PENDING_TRIP,)))

    report = _reporter(drafts, graph=_graph(nodes=(TRIP_NODE,)), service=service).report(ended)

    assert (report.outcome.receipt_ref, report.outcome.workflow_state, report.state_from) == (
        "TR-X9",
        "pending_manager",
        "graph",
    )


def test_report_record_finding_with_no_state_anywhere_has_no_receipt_and_state_no_request(
    drafts: DraftJournal,
) -> None:
    service = ScriptedService({(TRIP_ROUTE, "TR-X9"): ServiceFailure("unavailable")})
    ended = _ended("travel", route=WITHHELD, proposal=Proposal(facts=TRAVEL_FACTS, findings=(PENDING_TRIP,)))

    report = _reporter(drafts, service=service).report(ended)

    assert (report.outcome.receipt_ref, report.outcome.workflow_state, report.state_from) == (
        "",
        "no_request",
        "none",
    )


# ---------- missing items and follow-up questions ----------
BLOCKED = RouteDecision(action="clarify", reason="blocked", missing=("charge_code",))


def test_report_blocked_route_lists_its_missing_items(drafts: DraftJournal) -> None:
    ended = _ended("travel", route=BLOCKED, proposal=Proposal(facts=TRAVEL_FACTS, blockers=("charge_code",)))

    report = _reporter(drafts).report(ended)

    assert report.outcome.missing_information == ("charge_code",)


def test_report_blocked_route_asks_the_templated_question_for_each_missing_item(drafts: DraftJournal) -> None:
    ended = _ended("travel", route=BLOCKED, proposal=Proposal(facts=TRAVEL_FACTS, blockers=("charge_code",)))

    report = _reporter(drafts).report(ended)

    assert report.outcome.follow_up_questions == (
        FollowUp(field="charge_code", question=FOLLOW_UPS["charge_code"]),
    )


def test_follow_ups_hold_a_question_of_at_least_fifteen_characters_for_every_missing_item() -> None:
    # The checker strips the question before it counts (tools/evaluate.py, the route check).
    assert {item for item, question in FOLLOW_UPS.items() if len(question.strip()) >= 15} == set(
        get_args(MissingItem)
    )


def test_report_node_error_over_a_blocked_route_lists_no_missing_item(drafts: DraftJournal) -> None:
    ended = _ended(
        "travel",
        route=BLOCKED,
        proposal=Proposal(facts=TRAVEL_FACTS, blockers=("charge_code",)),
        error=NodeError(node="liaison", kind="timeout"),
    )

    report = _reporter(drafts).report(ended)

    assert report.outcome.missing_information == ()


# ---------- citations ----------
POLICY_TEXT = (
    "# POL-A Access\nEffective from the start of the year.\n\n"
    "1. The assistant acts only for the employee who asked."
)
POLICY = Node(id="POL-A", type="Policy", props={"status": "in_force"}, raw=POLICY_TEXT)
CLAIM = "The rule lets the assistant act."
POLICY_ROW = CitationRow(
    decision_id="D-1", claim=CLAIM, source_id="POL-A", quote="acts only for the employee who asked"
)
NOTED = RouteDecision(action="no_action", reason="already_held")


def test_report_outcome_carries_the_citations_that_pass_the_guard(drafts: DraftJournal) -> None:
    graph = _graph(rows=(POLICY_ROW,), nodes=(POLICY,))
    ended = _ended(route=NOTED, proposal=Proposal(facts=IT_FACTS))

    report = _reporter(drafts, graph=graph).report(ended)

    assert report.outcome.citations == (
        Citation(claim=CLAIM, source_id="POL-A", quote="acts only for the employee who asked"),
    )


def test_report_lists_a_citation_whose_quote_is_not_in_its_source_as_dropped(drafts: DraftJournal) -> None:
    changed = CitationRow(
        decision_id="D-1", claim=CLAIM, source_id="POL-A", quote="acts only for the employee who asks"
    )
    graph = _graph(rows=(changed,), nodes=(POLICY,))
    ended = _ended(route=NOTED, proposal=Proposal(facts=IT_FACTS))

    report = _reporter(drafts, graph=graph).report(ended)

    assert report.dropped == (Dropped(decision_id="D-1", source_id="POL-A", reason="not_in_source"),)


def test_report_row_whose_source_the_graph_does_not_know_is_dropped_as_unreachable(
    drafts: DraftJournal,
) -> None:
    unknown = CitationRow(decision_id="D-2", claim=CLAIM, source_id="NO-SUCH", quote=None)
    graph = _graph(rows=(unknown, POLICY_ROW), nodes=(POLICY,))
    ended = _ended(route=NOTED, proposal=Proposal(facts=IT_FACTS))

    report = _reporter(drafts, graph=graph).report(ended)

    assert report.dropped == (Dropped(decision_id="D-2", source_id="NO-SUCH", reason="unreachable"),)


def test_report_required_group_with_no_valid_citation_is_reported_as_a_gap(drafts: DraftJournal) -> None:
    required: tuple[frozenset[NodeType], ...] = (frozenset({"Policy"}), frozenset({"Resource", "Grant"}))
    graph = _graph(rows=(POLICY_ROW,), nodes=(POLICY,))
    ended = _ended(route=NOTED, proposal=Proposal(facts=IT_FACTS), required_evidence=required)

    report = _reporter(drafts, graph=graph).report(ended)

    assert report.gaps == (("Grant", "Resource"),)


# ---------- policy IDs ----------
def _policy(policy_id: str, status: str) -> Node:
    return Node(id=policy_id, type="Policy", props={"status": status}, raw=POLICY_TEXT)


def _cites(*source_ids: str) -> tuple[CitationRow, ...]:
    return tuple(
        CitationRow(
            decision_id=f"D-{n}", claim=CLAIM, source_id=s, quote="acts only for the employee who asked"
        )
        for n, s in enumerate(source_ids)
    )


def test_report_policy_ids_are_the_in_force_policies_cited_sorted_and_once(drafts: DraftJournal) -> None:
    graph = _graph(
        rows=_cites("POL-B", "POL-A", "POL-B"),
        nodes=(_policy("POL-A", "in_force"), _policy("POL-B", "in_force")),
    )
    ended = _ended(route=NOTED, proposal=Proposal(facts=IT_FACTS))

    report = _reporter(drafts, graph=graph).report(ended)

    assert report.outcome.policy_ids == ("POL-A", "POL-B")


@pytest.mark.parametrize(
    "status", ["superseded", "out_of_scope", None], ids=["superseded", "out_of_scope", "unmarked"]
)
def test_report_policy_cited_by_a_decision_but_not_in_force_is_not_listed(
    drafts: DraftJournal, status: str | None
) -> None:
    stale = Node(
        id="POL-OLD", type="Policy", props={} if status is None else {"status": status}, raw=POLICY_TEXT
    )
    graph = _graph(rows=_cites("POL-OLD", "POL-A"), nodes=(stale, _policy("POL-A", "in_force")))
    ended = _ended(route=NOTED, proposal=Proposal(facts=IT_FACTS))

    report = _reporter(drafts, graph=graph).report(ended)

    assert report.outcome.policy_ids == ("POL-A",)


def test_report_of_a_request_that_is_not_covered_lists_the_out_of_scope_policy_and_no_superseded_one(
    drafts: DraftJournal,
) -> None:
    graph = _graph(
        rows=_cites("POL-OLD", "POL-OUT", "POL-A"),
        nodes=(
            _policy("POL-OLD", "superseded"),
            _policy("POL-OUT", "out_of_scope"),
            _policy("POL-A", "in_force"),
        ),
    )
    ended = _ended(route=RouteDecision(action="no_action", reason="unsupported"))

    report = _reporter(drafts, graph=graph).report(ended)

    assert report.outcome.policy_ids == ("POL-A", "POL-OUT")


def test_report_cited_record_that_is_not_a_policy_is_not_listed_whatever_its_status(
    drafts: DraftJournal,
) -> None:
    # Another record type may carry a `status` of its own. Only a Policy node is a policy.
    resource = Node(id="RES-X1", type="Resource", props={"status": "in_force"}, raw=POLICY_TEXT)
    graph = _graph(rows=_cites("RES-X1", "POL-A"), nodes=(resource, _policy("POL-A", "in_force")))
    ended = _ended(route=NOTED, proposal=Proposal(facts=IT_FACTS))

    report = _reporter(drafts, graph=graph).report(ended)

    assert report.outcome.policy_ids == ("POL-A",)


# ---------- the employee message ----------
def test_report_without_a_message_sends_the_last_resort_message_and_flags_it(drafts: DraftJournal) -> None:
    ended = _ended(route=NOTED, proposal=Proposal(facts=IT_FACTS), message=None)

    report = _reporter(drafts).report(ended)

    assert (report.outcome.employee_message, report.last_resort_message) == (LAST_RESORT_MESSAGE, True)


def test_report_message_shorter_than_120_characters_after_strip_sends_the_last_resort(
    drafts: DraftJournal,
) -> None:
    padded = f"{'x' * 119:^160}"  # 160 characters, 119 once the spaces are stripped
    ended = _ended(route=NOTED, proposal=Proposal(facts=IT_FACTS), message=padded)

    report = _reporter(drafts).report(ended)

    assert (report.outcome.employee_message, report.last_resort_message) == (LAST_RESORT_MESSAGE, True)


def test_report_message_of_120_characters_after_strip_is_sent_unchanged(drafts: DraftJournal) -> None:
    exact = f"  {'y' * 120}  "
    ended = _ended(route=NOTED, proposal=Proposal(facts=IT_FACTS), message=exact)

    report = _reporter(drafts).report(ended)

    assert (report.outcome.employee_message, report.last_resort_message) == (exact, False)


def test_report_asks_for_the_message_of_the_outcome_as_it_was_built(drafts: DraftJournal) -> None:
    seen: list[tuple[str, str, str]] = []

    def tell(outcome: Outcome) -> str:
        seen.append((outcome.action, outcome.workflow_state, outcome.receipt_ref))
        return GOOD_MESSAGE

    landed = WriteResult(status="written", record_id="IT-9", state="old")
    service = ScriptedService({("/v1/it/tickets/{id}", "IT-9"): {"state": "read_again"}})
    ended = _ended(route=SUBMIT, proposal=Proposal(facts=IT_FACTS), write=landed, message=None, tell=tell)

    report = _reporter(drafts, service=service).report(ended)

    assert (report.outcome.employee_message, report.last_resort_message) == (GOOD_MESSAGE, False)
    assert seen == [("submit", "read_again", "IT-9")]


def test_report_message_that_cannot_be_made_sends_the_last_resort(drafts: DraftJournal) -> None:
    def fails(_outcome: Outcome) -> str:
        raise RuntimeError("a plug-in broke")

    ended = _ended(route=NOTED, proposal=Proposal(facts=IT_FACTS), message=None, tell=fails)

    report = _reporter(drafts).report(ended)

    assert (report.outcome.employee_message, report.last_resort_message) == (LAST_RESORT_MESSAGE, True)


def test_report_told_message_with_a_private_string_sends_the_last_resort(drafts: DraftJournal) -> None:
    told = f"{GOOD_MESSAGE} {PRIVATE}"
    ended = _ended(route=NOTED, proposal=Proposal(facts=IT_FACTS), message=None, tell=lambda _: told)

    report = _scanning(drafts).report(ended)

    assert (report.outcome.employee_message, report.last_resort_message) == (LAST_RESORT_MESSAGE, True)


def test_last_resort_message_is_120_characters_after_strip_and_holds_no_digit() -> None:
    # A digit would mean a date, an amount or an ID: the message holds no value.
    assert (len(LAST_RESORT_MESSAGE.strip()) >= 120, any(ch.isdigit() for ch in LAST_RESORT_MESSAGE)) == (
        True,
        False,
    )


# ---------- one outcome, whatever failed ----------
class _BrokenGraph:
    """A store that fails every question: the port names no failure, so any exception may come."""

    def node(self, node_id: str) -> Node:
        raise RuntimeError("store unreadable")

    def query(self, query: Any) -> Any:
        raise RuntimeError("store unreadable")

    def put_node(self, node: Node) -> None:
        raise RuntimeError("store unreadable")

    def put_edge(self, edge: Any) -> None:
        raise RuntimeError("store unreadable")


def test_report_graph_that_raises_ends_as_clarify_with_the_facts_so_far(drafts: DraftJournal) -> None:
    ended = _ended(route=NOTED, proposal=Proposal(facts=IT_FACTS))

    report = Reporter(_BrokenGraph(), drafts, ScriptedService({})).report(ended)

    assert (report.outcome.action, report.outcome.facts, report.outcome.citations) == (
        "clarify",
        IT_FACTS,
        (),
    )


def test_report_graph_that_raises_after_a_landed_write_still_reports_the_write(drafts: DraftJournal) -> None:
    ended = _ended(route=SUBMIT, proposal=Proposal(facts=IT_FACTS), write=WRITTEN)

    report = Reporter(_BrokenGraph(), drafts, _ticket("pending_owner_approval")).report(ended)

    assert (report.outcome.action, report.outcome.receipt_ref, report.outcome.citations) == (
        "submit",
        "IT-X1",
        (),
    )


def test_report_graph_that_raises_after_a_landed_write_keeps_the_fresh_read_of_the_record(
    drafts: DraftJournal,
) -> None:
    ended = _ended(route=SUBMIT, proposal=Proposal(facts=IT_FACTS), write=WRITTEN)

    report = Reporter(_BrokenGraph(), drafts, _ticket("approved")).report(ended)

    assert (report.outcome.workflow_state, report.state_from) == ("approved", "fresh_read")


def test_report_graph_that_raises_after_a_landed_write_is_flagged(drafts: DraftJournal) -> None:
    ended = _ended(route=SUBMIT, proposal=Proposal(facts=IT_FACTS), write=WRITTEN)

    report = Reporter(_BrokenGraph(), drafts, _ticket("approved")).report(ended)

    assert report.unexpected_failure is True


class _NodeReadFails(InMemoryTaskGraph):
    """Q7 answers, and then every read of a node fails: a store that breaks part of the way through."""

    def node(self, node_id: str) -> Node:
        raise RuntimeError("store unreadable")


def _half_broken_graph() -> _NodeReadFails:
    return _NodeReadFails({}, {TaskCitations(): (POLICY_ROW,)})


def test_report_graph_whose_node_read_raises_ends_as_clarify_with_the_facts_so_far(
    drafts: DraftJournal,
) -> None:
    ended = _ended(route=NOTED, proposal=Proposal(facts=IT_FACTS))

    report = Reporter(_half_broken_graph(), drafts, ScriptedService({})).report(ended)

    assert (report.outcome.action, report.outcome.facts, report.outcome.citations) == (
        "clarify",
        IT_FACTS,
        (),
    )


def test_report_failure_that_no_port_names_is_flagged_in_the_report(drafts: DraftJournal) -> None:
    ended = _ended(route=NOTED, proposal=Proposal(facts=IT_FACTS))

    broken = Reporter(_half_broken_graph(), drafts, ScriptedService({})).report(ended)

    assert broken.unexpected_failure is True


def test_report_that_met_no_failure_is_not_flagged(drafts: DraftJournal) -> None:
    ended = _ended(route=NOTED, proposal=Proposal(facts=IT_FACTS))

    report = _reporter(drafts).report(ended)

    assert report.unexpected_failure is False


def test_report_graph_whose_node_read_raises_after_a_landed_write_still_reports_the_write(
    drafts: DraftJournal,
) -> None:
    ended = _ended(route=SUBMIT, proposal=Proposal(facts=IT_FACTS), write=WRITTEN)

    report = Reporter(_half_broken_graph(), drafts, _ticket("approved")).report(ended)

    assert (report.outcome.action, report.outcome.receipt_ref, report.outcome.workflow_state) == (
        "submit",
        "IT-X1",
        "pending_owner_approval",
    )


def test_report_node_read_that_raises_with_a_route_that_does_not_fit_still_names_the_written_record(
    drafts: DraftJournal,
) -> None:
    ended = _ended(
        route=RouteDecision(action="amend", reason="confirmed"),
        proposal=Proposal(facts=IT_FACTS),
        write=WRITTEN,
    )

    report = Reporter(_half_broken_graph(), drafts, _ticket("approved")).report(ended)

    assert (report.outcome.action, report.outcome.receipt_ref, report.outcome.workflow_state) == (
        "clarify",
        "IT-X1",
        "pending_owner_approval",
    )


KEPT = Citation(claim=CLAIM, source_id="POL-A", quote="acts only for the employee who asked")


def test_report_route_that_does_not_fit_the_workflow_ends_as_clarify_keeping_the_checked_citations(
    drafts: DraftJournal,
) -> None:
    # An IT outcome has no missing item to list, so its shape refuses this route.
    graph = _graph(rows=(POLICY_ROW,), nodes=(POLICY,))
    ended = _ended("it", route=BLOCKED, proposal=Proposal(facts=IT_FACTS))

    report = _reporter(drafts, graph=graph).report(ended)

    assert (report.outcome.action, report.outcome.missing_information, report.outcome.citations) == (
        "clarify",
        (),
        (KEPT,),
    )


def test_report_route_that_does_not_fit_the_workflow_after_a_landed_write_keeps_the_receipt(
    drafts: DraftJournal,
) -> None:
    # An IT outcome cannot amend. The record exists all the same, so the outcome still names it.
    ended = _ended(
        "it",
        route=RouteDecision(action="amend", reason="confirmed"),
        proposal=Proposal(facts=IT_FACTS),
        write=WRITTEN,
    )

    report = _reporter(drafts, service=_ticket("approved")).report(ended)

    assert (report.outcome.action, report.outcome.receipt_ref, report.outcome.workflow_state) == (
        "clarify",
        "IT-X1",
        "approved",
    )


def test_report_facts_of_another_workflow_end_as_clarify_with_the_workflows_empty_facts(
    drafts: DraftJournal,
) -> None:
    ended = _ended("it", route=NOTED, proposal=Proposal(facts=TRAVEL_FACTS))

    report = _reporter(drafts).report(ended)

    assert (report.outcome.action, report.outcome.facts) == ("clarify", EMPTY_FACTS["it"])


def test_report_node_error_without_a_route_ends_as_clarify_with_the_facts_so_far(
    drafts: DraftJournal,
) -> None:
    ended = _ended(
        "travel", proposal=Proposal(facts=TRAVEL_FACTS), error=NodeError(node="travel", kind="bad_shape")
    )

    report = _reporter(drafts).report(ended)

    assert (report.outcome.action, report.outcome.facts, report.outcome.receipt_ref) == (
        "clarify",
        TRAVEL_FACTS,
        "",
    )


# ---------- saved to the journal ----------
def test_report_saves_its_outcome_to_the_journal(drafts: DraftJournal) -> None:
    graph = _graph(rows=(POLICY_ROW,), nodes=(POLICY,))
    ended = _ended(route=SUBMIT, proposal=Proposal(facts=IT_FACTS), write=WRITTEN)

    report = _reporter(drafts, graph=graph, service=_ticket("approved")).report(ended)

    stored = drafts.outcome_for(TASK)
    assert (stored.outcome if stored else None, report.saved) == (report.outcome, True)


def test_report_second_report_of_a_task_is_refused_by_the_journal_and_not_saved(drafts: DraftJournal) -> None:
    reporter = _reporter(drafts)
    ended = _ended(route=NOTED, proposal=Proposal(facts=IT_FACTS))
    reporter.report(ended)

    again = reporter.report(ended)

    assert again.saved is False


class _FailingJournal:
    """A real journal with one method that fails as SQLite does on a locked file or a full disk."""

    def __init__(self, real: DraftJournal, failing: str) -> None:
        self._real, self._failing = real, failing

    def __getattr__(self, name: str) -> Any:
        if name == self._failing:
            raise sqlite3.OperationalError("database is locked")
        return getattr(self._real, name)


def _failing(drafts: DraftJournal, method: str) -> DraftJournal:
    return cast(DraftJournal, _FailingJournal(drafts, method))


def test_report_journal_that_fails_to_save_still_returns_the_outcome_unsaved(drafts: DraftJournal) -> None:
    ended = _ended(route=NOTED, proposal=Proposal(facts=IT_FACTS))

    report = Reporter(_graph(), _failing(drafts, "record_outcome"), ScriptedService({})).report(ended)

    assert (report.outcome.action, report.saved) == ("no_action", False)


# ---------- retryable or final ----------
DOWN = RouteDecision(action="clarify", reason="dependency_down")


def test_report_clarify_for_a_dependency_down_before_any_confirmation_is_retryable(
    drafts: DraftJournal,
) -> None:
    ended = _ended("travel", route=DOWN, proposal=Proposal(facts=TRAVEL_FACTS))

    report = _reporter(drafts).report(ended)

    assert (report.retryable, report.final) == (True, False)


def test_report_node_error_of_a_dependency_down_before_any_confirmation_is_retryable(
    drafts: DraftJournal,
) -> None:
    ended = _ended(
        "travel",
        proposal=Proposal(facts=TRAVEL_FACTS),
        error=NodeError(node="travel", kind="dependency_down"),
    )

    report = _reporter(drafts).report(ended)

    assert (report.retryable, report.final) == (True, False)


SEALED = SealedDraft(
    sealed_id="S-X1",
    task_id=TASK,
    draft_attempt=1,
    material=TravelDraft(
        employee_id=EMPLOYEE,
        request_id="",
        option_id="OPT-X1",
        estimate_usd=900,
        charge_code="CODE-X1",
        exception=False,
    ),
    write_extras=TripExtras(
        origin_city="Origin",
        destination_city="Elsewhere",
        depart_date=MONDAY,
        return_date=date(2030, 3, 5),
        justification="A client meeting",
    ),
    material_hash="c" * 64,
)


def test_report_dependency_down_after_a_confirmation_is_final(journal: Journal) -> None:
    drafts = journal.for_drafts()
    drafts.record_sealed_draft(SEALED)
    journal.for_liaison().record_confirmation(
        Confirmation(sealed_id="S-X1", confirmation_id="C-X1", service_hash="c" * 64)
    )
    ended = _ended("travel", route=DOWN, proposal=Proposal(facts=TRAVEL_FACTS))

    report = _reporter(drafts).report(ended)

    assert (report.retryable, report.final) == (False, True)


def test_report_journal_that_cannot_be_read_for_the_retry_rule_ends_final(drafts: DraftJournal) -> None:
    # Whether the employee confirmed is unknown. Only a task known to be unconfirmed is tried again (§8.3).
    ended = _ended("travel", route=DOWN, proposal=Proposal(facts=TRAVEL_FACTS))

    report = Reporter(_graph(), _failing(drafts, "sealed_drafts"), ScriptedService({})).report(ended)

    assert (report.outcome.action, report.retryable, report.final) == ("clarify", False, True)


def test_report_clarify_for_a_cause_other_than_a_dependency_down_is_final(drafts: DraftJournal) -> None:
    ended = _ended("travel", route=BLOCKED, proposal=Proposal(facts=TRAVEL_FACTS, blockers=("charge_code",)))

    report = _reporter(drafts).report(ended)

    assert (report.retryable, report.final) == (False, True)


def test_report_saves_the_retryable_and_final_flags_with_the_outcome(drafts: DraftJournal) -> None:
    ended = _ended("travel", route=DOWN, proposal=Proposal(facts=TRAVEL_FACTS))

    report = _reporter(drafts).report(ended)

    assert drafts.outcome_for(TASK) == StoredOutcome(outcome=report.outcome, final=False, retryable=True)


# ---------- the egress scan ----------
PRIVATE = "Quillfern Lattice"


def _scanning(drafts: DraftJournal, service: ScriptedService | None = None) -> Reporter:
    register = Register()
    register.add(PRIVATE)
    return Reporter(_graph(), drafts, service or ScriptedService({}), register)


def test_report_message_with_a_private_string_sends_the_last_resort(drafts: DraftJournal) -> None:
    ended = _ended(route=NOTED, proposal=Proposal(facts=IT_FACTS), message=f"{GOOD_MESSAGE} {PRIVATE}")

    report = _scanning(drafts).report(ended)

    assert (report.outcome.employee_message, report.last_resort_message) == (LAST_RESORT_MESSAGE, True)


PRIVATE_FACTS = IT_FACTS.model_copy(update={"queue": PRIVATE})


def test_report_facts_with_a_private_string_leave_empty_as_a_clarify(drafts: DraftJournal) -> None:
    ended = _ended(route=NOTED, proposal=Proposal(facts=PRIVATE_FACTS))

    outcome = _scanning(drafts).report(ended).outcome

    assert (outcome.action, outcome.facts.model_dump()["queue"]) == ("clarify", "")


def test_report_landed_write_is_still_reported_when_the_facts_hold_a_private_string(
    drafts: DraftJournal,
) -> None:
    ended = _ended(route=SUBMIT, proposal=Proposal(facts=PRIVATE_FACTS), write=WRITTEN)

    outcome = _scanning(drafts, _ticket("pending_owner_approval")).report(ended).outcome

    assert (outcome.receipt_ref, PRIVATE in outcome.model_dump_json()) == ("IT-X1", False)


def test_report_citation_with_a_private_string_is_left_out(drafts: DraftJournal) -> None:
    register = Register()
    register.add(POLICY_TEXT)
    policy = Node(id="POL-A", type="Policy", props={"status": "in_force"}, raw=POLICY_TEXT)
    graph = _graph(rows=_cites("POL-A"), nodes=(policy,))

    report = Reporter(graph, drafts, ScriptedService({}), register).report(
        _ended(route=NOTED, proposal=Proposal(facts=IT_FACTS))
    )

    assert (report.outcome.citations, len(report.dropped)) == ((), 1)
