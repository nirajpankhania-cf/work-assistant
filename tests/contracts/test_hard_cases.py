"""Six situations from ARCHITECTURE.md §4.5 written out by hand. Names and dates are invented.

Each builds every record the case needs. A case that cannot be written down is a defect in the shapes.
"""

from datetime import date, datetime, time

import pytest

from core import contracts as c
from core import records as r
from core.ports.graph_store import Edge

MONDAY = date(2030, 1, 7)
WEDNESDAY = date(2030, 1, 9)
EVENT = c.About(type="event", id="EV-1")
TASK = c.About(type="task", id="T-1")


def _span(source_id: str, quote: str) -> c.Span:
    return c.Span(source_id=source_id, quote=quote)


# ---------- 1. ts_hold_unresolved: the answer settles nothing ----------
def test_hold_that_stays_open_becomes_a_clarify_with_its_question() -> None:
    answer = c.AnswerFact(about=EVENT, disposition="undecided", span=_span("ANS-1", "Not sure yet"))
    entry = c.Entry(day=MONDAY, code="X-1", minutes=60)
    facts = c.TimesheetFacts(week_start=MONDAY, entries=(entry,), confirmed_minutes=60, open_items=("EV-1",))
    proposal = c.Proposal[c.TimesheetFacts, c.TimesheetDraft](facts=facts, blockers=("unallocated_time",))
    route = c.RouteDecision(action="clarify", reason="blocked", missing=proposal.blockers)

    outcome = c.TimesheetOutcome(
        task_id="T-1",
        action="clarify",
        facts=proposal.facts,
        policy_ids=("P-1",),
        missing_information=("unallocated_time",),
        follow_up_questions=(c.FollowUp(field="unallocated_time", question="What was the hold for?"),),
        receipt_ref="",
        workflow_state="draft",
        citations=(c.Citation(claim="Open", source_id=answer.span.source_id, quote="Not sure yet. Let me"),),
        employee_message="x" * 120,
    )

    assert (outcome.missing_information, outcome.facts.open_items) == (route.missing, ("EV-1",))


# ---------- 2. ts_canceled_replacement: an organizer cancels, the employee replaces ----------
def test_canceled_event_and_its_replacement_come_from_two_authors() -> None:
    organizer = r.Message(
        msg_id="M-1",
        sent_at=datetime(2030, 1, 9, 8),
        sender="o@client.example",
        author_role="third_party",
        text=None,
    )
    reading = c.EventFact(msg_id=organizer.msg_id, kind="cancellation", event_index=0)
    cancels = Edge(src=reading.msg_id, type="CANCELS", dst="EV-1")
    replacement = c.WorkClaim(
        day=WEDNESDAY,
        minutes=120,
        category="training",
        span=_span("M-2", "2 hours of internal training"),
    )

    assert cancels.src != replacement.span.source_id


# ---------- 3. ts_travel_day: travel time is charged to the trip ----------
def test_travel_claim_keeps_its_destination_for_the_trip_lookup() -> None:
    claim = c.WorkClaim(
        day=MONDAY,
        minutes=180,
        category="travel",
        destination_mention="Northtown",
        span=_span("N-1", "3 hours travel to Northtown"),
    )

    assert (claim.destination_mention, claim.project_mention) == ("Northtown", None)


# ---------- 4. tr_amend_decline: new terms offered and refused ----------
def test_declined_amendment_keeps_the_existing_request_as_the_receipt() -> None:
    draft = c.TravelDraft(
        employee_id="E-1",
        request_id="TR-1",
        option_id="O-2",
        estimate_usd=700,
        charge_code="X-1",
        exception=True,
    )
    facts = c.TravelFacts(
        request_ref="TR-1",
        depart_date=MONDAY,
        return_date=MONDAY,
        option_id="O-2",
        estimate_usd=700,
        exception_required=True,
        charge_code="X-1",
    )
    proposal = c.Proposal[c.TravelFacts, c.TravelDraft](
        facts=facts, draft=draft, write_extras=c.AmendmentExtras(justification="New price")
    )
    declined = c.Declined(sealed_id="S-1", reading="withholds")
    route = c.RouteDecision(
        action="no_action", reason="withheld", changed_from="submit", changed_by_finding="F-1"
    )

    outcome = c.TravelOutcome(
        task_id="T-1",
        action="no_action",
        facts=proposal.facts,
        policy_ids=("P-1",),
        follow_up_questions=(),
        receipt_ref=proposal.facts.request_ref,
        workflow_state="pending_manager",
        citations=(),
        employee_message="x" * 120,
    )

    assert (declined.fields, outcome.action, outcome.receipt_ref) == ((), route.action, "TR-1")


# ---------- 5. it_broken_group: access held through a group, and it stopped working ----------
def test_broken_access_is_an_incident_supported_by_the_group() -> None:
    history = c.HistoryClaim(history="worked_before", span=_span("M-1", "It worked fine until last Thursday"))
    finding = c.Finding(
        finding_id="F-1",
        agent="access",
        kind="holds_access",
        subject_id="R-1",
        support=("G-1", history.span.source_id),
    )
    draft = c.ITDraft(
        employee_id="E-1",
        ticket_type="incident",
        resource_id="R-1",
        access_level="read",
        queue="Service Desk",
        existing_ticket="",
    )
    facts = c.ITFacts(
        resource_id="R-1",
        access_level="read",
        ticket_type="incident",
        queue="Service Desk",
        existing_ticket="",
    )

    proposal = c.Proposal[c.ITFacts, c.ITDraft](
        facts=facts, draft=draft, write_extras=c.TicketExtras(summary="Access problem"), findings=(finding,)
    )

    assert proposal.findings[0].support == ("G-1", "M-1")


# ---------- 6. it_lost_ack: the write may or may not have been saved ----------
@pytest.mark.parametrize(
    ("result", "route"),
    [
        (
            c.WriteResult(status="recovered", record_id="IT-1", state="pending_owner_approval"),
            c.RouteDecision(action="submit", reason="confirmed"),
        ),
        (c.WriteResult(status="uncertain"), c.RouteDecision(action="clarify", reason="write_uncertain")),
    ],
    ids=["lookup finds the record", "lookup finds nothing"],
)
def test_lost_acknowledgment_has_a_result_and_a_route(result: c.WriteResult, route: c.RouteDecision) -> None:
    assert (result.record_id is None) == (route.action == "clarify")


# ---------- the consumer example for the rules: a Travel rule on records built by hand ----------
def _estimate(option: r.TravelOption) -> int:
    """Only to show that a rule can be written against the record. The real rule is written on Day 4."""
    stay = option.lodging
    lodging = stay.nights * stay.nightly_rate_usd + stay.taxes_usd if stay else 0
    return option.fare_usd + lodging + option.ground_usd


def test_travel_rule_reads_an_option_and_the_policy_without_a_kernel() -> None:
    leg = r.Leg(depart=time(8), arrive=time(9))
    stay = r.Lodging(nights=2, nightly_rate_usd=100, taxes_usd=20, refundable=True)
    option = r.TravelOption(
        option_id="O-1",
        outbound=leg,
        inbound=leg,
        fare_usd=300,
        fare_refundable=True,
        lodging=stay,
        ground_usd=50,
    )
    policy = c.PolicyParams(
        limit_usd_by_tier=((2, 600),),
        same_day_departure_from=time(12),
        same_day_return_until=time(16),
        arrival_buffer_minutes=120,
        departure_buffer_minutes=90,
        service_desk_queue="Desk",
    )

    assert _estimate(option) <= dict(policy.limit_usd_by_tier)[2]


def test_question_about_the_whole_request_needs_no_missing_item() -> None:
    need = c.QuestionNeed(about=TASK, reason="history_unknown", field=None)

    assert need.about.key == "task:T-1"
