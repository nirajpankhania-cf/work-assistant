"""The Timesheet plug-in, as the composition root registers it (ARCHITECTURE.md §2.5)."""

from collections.abc import Mapping
from typing import Any

from core.contracts import (
    Action,
    FactPhrase,
    Id,
    MessageBrief,
    Proposal,
    RouteDecision,
    TimesheetDraft,
    TimesheetFacts,
    TimesheetIntent,
)
from core.orchestration.registry import ActionRow, WorkflowSpec
from workflows.timesheet.rules import InternalCodes
from workflows.timesheet.specialist import TimesheetProposal, specialist

PENDING, APPROVED = "submitted_pending_manager", "approved"
_FILED = "You already have a timesheet for {week}, so I did not send another one. "
TEMPLATES: Mapping[tuple[Action, str], str] = {
    ("submit", PENDING): (
        "I sent the timesheet you confirmed for {week}, with {total} of work. It is waiting for your "
        "manager's review. Nothing is approved yet."
    ),
    ("no_action", PENDING): _FILED + "It is waiting for your manager's review, and I changed nothing on it.",
    ("no_action", APPROVED): _FILED + "Your manager has approved it, and I changed nothing on it.",
    ("clarify", "draft"): (
        "I have not sent a timesheet for {week}, because I could not settle everything it needs. Nothing was "
        "sent or changed. {next}"
    ),
}


def _filed(proposal: Proposal[Any, Any]) -> bool:
    return any(finding.kind == "existing_timesheet" for finding in proposal.findings)


# The kernel's own rows run before these (§4.1). They end a week with an open entry or uncharged time.
ROWS: tuple[ActionRow, ...] = (
    ActionRow(lambda p: p.draft is not None, "submit", "confirmed", (PENDING,)),
    ActionRow(_filed, "no_action", "already_recorded", (PENDING, APPROVED)),
    ActionRow(lambda _: True, "clarify", "record_unresolved", ("draft",)),  # the request names no week
)


def timesheet_spec(
    policies: tuple[Id, ...], internal: InternalCodes
) -> WorkflowSpec[TimesheetFacts, TimesheetDraft]:
    return WorkflowSpec(
        name="timesheet",
        intent_schema=TimesheetIntent,
        facts_schema=TimesheetFacts,
        draft_schema=TimesheetDraft,
        material_fields=frozenset(TimesheetDraft.model_fields),
        evidence_plan=(),  # `evidence` reads the week itself, so that each source is read once
        get_allowlist=frozenset(),
        specialist=specialist(policies, internal),
        write_kinds=frozenset({"timesheet_create"}),
        action_rows=ROWS,
        decline_map={},  # no second draft is made, so why a draft was declined changes nothing
        brief_builder=_brief,
        message_templates=TEMPLATES,
        required_evidence=(frozenset({"Policy"}), frozenset({"Note", "Message", "Answer"})),
    )


def _brief(route: RouteDecision, proposal: TimesheetProposal, state: str) -> MessageBrief:
    facts = proposal.facts
    week = f"the week starting {facts.week_start}" if facts.week_start else "you"
    slots = (
        FactPhrase(slot="week", phrase=week),
        FactPhrase(slot="total", phrase=f"{facts.confirmed_minutes} minutes"),
        FactPhrase(slot="next", phrase=_next(facts)),
    )
    return MessageBrief(
        workflow="timesheet",
        action=route.action,
        workflow_state=state,
        slots=slots,
        required_slots=("next",) if route.action == "clarify" else ("week",),
    )


def _next(facts: TimesheetFacts) -> str:
    """What the employee can tell us. An open entry is named by its ID, never by its title."""
    if facts.week_start is None:
        return "Please tell me which week you mean, by the date of its Monday."
    if facts.open_items:
        return f"Please tell me what you did in calendar entry {', '.join(facts.open_items)}."
    return "Please check that your notes give a project and an amount of time for each piece of work."
