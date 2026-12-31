"""One line in the trace for each check that ran on a request, and one for a ticket whose type a finding
changed (ARCHITECTURE.md §7.2).

Each function but `became_incident` takes what a guard returned and says what it decided. A guard that did
not run has no line, and a check that could not run is not a pass. A line holds fixed words and IDs only,
never a value the guard read.
"""

from collections.abc import Mapping, Sequence

from core.agents.liaison import BudgetReached, Closed, ConfirmResult, NotShown, SecondDraftRefused
from core.contracts import Confirmation, Declined, HashMismatch, WriteResult
from core.guards.preflight import Checked, Refused
from core.ports.telemetry import Telemetry, Value
from core.report.outcome import Report
from core.telemetry.spans import EventName
from core.write_boundary import Refusal

Event = tuple[EventName, Mapping[str, Value]]


def preflight(telemetry: Telemetry, checked: Checked | Refused) -> None:
    refused_by = (checked.check,) if isinstance(checked, Refused) else checked.not_run
    _note(telemetry, "preflight", refused_by[0] if refused_by else None)


def confirmation(telemetry: Telemetry, reply: ConfirmResult) -> None:
    """Only the employee's yes to the sealed material is a pass."""
    events: list[Event] = []
    match reply:
        case Confirmation():
            rule = None
        case HashMismatch():
            rule, events = "hash_mismatch", [("hash_mismatch", {})]
        case Declined():
            rule = "declined"
        case BudgetReached():
            rule = "budget"
        case Closed():
            rule = reply.kind
        case SecondDraftRefused():
            rule = reply.reason
        case NotShown():
            rule = "not_shown"
    _note(telemetry, "confirmation", rule, events)


def write_boundary(telemetry: Telemetry, result: WriteResult) -> None:
    """A pass is a record with a receipt, sent now or found after a lost reply."""
    refused_by = result.reason if isinstance(result, Refusal) else result.status
    _note(telemetry, "write_boundary", None if result.status in ("written", "recovered") else refused_by)


def citations(telemetry: Telemetry, report: Report, *, drafted: bool) -> None:
    """The Reporter runs the check. A report it could not build holds nothing the check found.

    `drafted`: a draft was proposed. The evidence that a workflow requires is what its draft must rest on, so
    with no draft none is missing. With no quote and nothing missing there was nothing to check, so no line.
    """
    if report.unexpected_failure:
        _note(telemetry, "citations", "not_run")
        return
    gaps = report.gaps if drafted else ()
    if not (report.outcome.citations or report.dropped or gaps):
        return
    events: list[Event] = [("citation_dropped", {"assistant.rule": each.reason}) for each in report.dropped]
    events += [("coverage_gap", {})] * len(gaps)
    rule = report.dropped[0].reason if report.dropped else "coverage_gap" if gaps else None
    _note(telemetry, "citations", rule, events)


def became_incident(telemetry: Telemetry, finding_id: str) -> None:
    """The one line here that no guard caused: a finding turned a request for access into the report of a
    fault. The action stays `submit`, so the span of `route` cannot show it."""
    with telemetry.span("decision", "ticket_type") as span:
        span.set(
            {
                "assistant.route_before": "access_request",
                "assistant.route_after": "incident",
                "assistant.finding_id": finding_id,
            }
        )
        span.event("route_changed", {})


def _note(telemetry: Telemetry, guard: str, rule: str | None, events: Sequence[Event] = ()) -> None:
    """`rule` names what refused. None: the guard passed."""
    with telemetry.span("guard", guard) as span:
        said: dict[str, Value] = {"assistant.guard": guard, "assistant.passed": rule is None}
        span.set(said if rule is None else {**said, "assistant.rule": rule})
        for name, attributes in events:
            span.event(name, attributes)
