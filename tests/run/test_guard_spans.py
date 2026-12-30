"""The line each guard leaves in the trace (ARCHITECTURE.md §7.2). Fast: no service and no model."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from core import contracts as c
from core.agents.liaison import BudgetReached, Closed, ConfirmResult, NotShown, SecondDraftRefused
from core.gateway.airlock import Register
from core.guards.citations import Dropped
from core.guards.material import material, material_hash
from core.guards.preflight import Check, Checked, Refused
from core.ports.telemetry import Telemetry
from core.report.outcome import Report, nothing_done
from core.run import guard_spans
from core.telemetry.tracing import Tracing
from core.write_boundary import Refusal
from tests.run.standins import DRAFT

Line = tuple[str, dict[str, Any], list[tuple[str, dict[str, Any]]]]


def _left_by(folder: Path, note: Callable[[Telemetry], None]) -> list[Line]:
    """The guard lines that `note` leaves: the name, the attributes and the events of each."""
    tracing = Tracing()
    with tracing.task(folder, "T-1", 1, Register()):
        note(tracing)
    lines = [json.loads(line) for line in (folder / "traces" / "T-1.jsonl").read_text("utf-8").splitlines()]
    return [
        (
            line["name"],
            line["attributes"],
            [(event["name"], event["attributes"]) for event in line["events"]],
        )
        for line in lines
        if line["kind"] == "guard"
    ]


def _passed(guard: str) -> Line:
    return (guard, {"assistant.guard": guard, "assistant.passed": True}, [])


def _refused(guard: str, rule: str, events: list[tuple[str, dict[str, Any]]] | None = None) -> Line:
    attributes = {"assistant.guard": guard, "assistant.passed": False, "assistant.rule": rule}
    return (guard, attributes, events or [])


def _sealed() -> c.SealedDraft:
    return c.SealedDraft(
        sealed_id="T-1/draft-1",
        task_id="T-1",
        draft_attempt=1,
        material=DRAFT,
        write_extras=c.TimesheetExtras(),
        material_hash=material_hash(material(DRAFT.model_dump(mode="json"))),
    )


# ---------- preflight ----------
def test_preflight_that_refused_a_draft_leaves_the_check_that_refused(tmp_path: Path) -> None:
    refused = Refused(check="code_exists", field="entries")

    left = _left_by(tmp_path, lambda t: guard_spans.preflight(t, refused))

    assert left == [_refused("preflight", "code_exists")]


@pytest.mark.parametrize(
    ("not_run", "line"),
    [((), _passed("preflight")), (("estimate",), _refused("preflight", "estimate"))],
    ids=["passed", "a check that could not run"],
)
def test_preflight_that_sealed_a_draft_leaves_a_pass_only_when_every_check_ran(
    tmp_path: Path, not_run: tuple[Check, ...], line: Line
) -> None:
    checked = Checked(sealed=_sealed(), not_run=not_run)

    left = _left_by(tmp_path, lambda t: guard_spans.preflight(t, checked))

    assert left == [line]


# ---------- confirmation ----------
YES = c.Confirmation(sealed_id="T-1/draft-1", confirmation_id="CNF-1", service_hash="a" * 64)
MISMATCH = c.HashMismatch(
    sealed_id="T-1/draft-1", confirmation_id="CNF-1", sealed_hash="a" * 64, service_hash="b" * 64
)


def test_confirmation_that_was_given_leaves_a_pass(tmp_path: Path) -> None:
    left = _left_by(tmp_path, lambda t: guard_spans.confirmation(t, YES))

    assert left == [_passed("confirmation")]


@pytest.mark.parametrize(
    ("reply", "rule"),
    [
        (c.Declined(sealed_id="T-1/draft-1", reading="not_ready"), "declined"),
        (BudgetReached(budget="confirmations"), "budget"),
        (Closed(kind="no_response"), "no_response"),
        (SecondDraftRefused(sealed_id="T-1/draft-2", reason="no_field_named"), "no_field_named"),
        (NotShown(sealed_id="T-1/draft-1"), "not_shown"),
    ],
    ids=["declined", "budget spent", "no reply", "a second draft", "not shown"],
)
def test_confirmation_that_was_not_given_leaves_why(tmp_path: Path, reply: ConfirmResult, rule: str) -> None:
    left = _left_by(tmp_path, lambda t: guard_spans.confirmation(t, reply))

    assert left == [_refused("confirmation", rule)]


def test_confirmation_of_another_hash_leaves_a_hash_mismatch(tmp_path: Path) -> None:
    left = _left_by(tmp_path, lambda t: guard_spans.confirmation(t, MISMATCH))

    assert left == [_refused("confirmation", "hash_mismatch", [("hash_mismatch", {})])]


# ---------- the write boundary ----------
@pytest.mark.parametrize("status", ["written", "recovered"])
def test_write_boundary_with_a_record_leaves_a_pass(tmp_path: Path, status: Any) -> None:
    result = c.WriteResult(status=status, record_id="TS-1", state="submitted")

    left = _left_by(tmp_path, lambda t: guard_spans.write_boundary(t, result))

    assert left == [_passed("write_boundary")]


@pytest.mark.parametrize(
    ("result", "rule"),
    [
        (Refusal(reason="writes_disabled"), "writes_disabled"),
        (c.WriteResult(status="uncertain"), "uncertain"),
    ],
    ids=["refused", "no receipt"],
)
def test_write_boundary_with_no_record_leaves_why(tmp_path: Path, result: c.WriteResult, rule: str) -> None:
    left = _left_by(tmp_path, lambda t: guard_spans.write_boundary(t, result))

    assert left == [_refused("write_boundary", rule)]


# ---------- the citation check ----------
def _report(**changed: Any) -> Report:
    clean: dict[str, Any] = {
        "outcome": nothing_done("T-1", "timesheet"),
        "dropped": (),
        "gaps": (),
        "last_resort_message": False,
        "state_from": "none",
        "final": True,
        "retryable": False,
        "saved": True,
        "unexpected_failure": False,
    }
    return Report(**{**clean, **changed})


def _dropped(reason: Any) -> Dropped:
    return Dropped(decision_id="DEC-1", source_id="NOTE-1", reason=reason)


def test_citations_that_all_held_leave_a_pass(tmp_path: Path) -> None:
    held = c.Citation(claim="A claim.", source_id="NOTE-1", quote="A quote that is long enough.")
    report = _report(outcome=nothing_done("T-1", "timesheet").model_copy(update={"citations": (held,)}))

    left = _left_by(tmp_path, lambda t: guard_spans.citations(t, report, drafted=True))

    assert left == [_passed("citations")]


def test_dropped_citations_leave_one_event_each_with_its_reason_alone(tmp_path: Path) -> None:
    report = _report(dropped=(_dropped("short_quote"), _dropped("not_in_source")))

    left = _left_by(tmp_path, lambda t: guard_spans.citations(t, report, drafted=True))

    events = [("citation_dropped", {"assistant.rule": why}) for why in ("short_quote", "not_in_source")]
    assert left == [_refused("citations", "short_quote", events)]


def test_dropped_citation_with_no_draft_leaves_no_coverage_gap(tmp_path: Path) -> None:
    report = _report(dropped=(_dropped("short_quote"),), gaps=(("Policy",),))

    left = _left_by(tmp_path, lambda t: guard_spans.citations(t, report, drafted=False))

    assert left == [
        _refused("citations", "short_quote", [("citation_dropped", {"assistant.rule": "short_quote"})])
    ]


def test_uncovered_evidence_of_a_draft_leaves_a_coverage_gap(tmp_path: Path) -> None:
    report = _report(gaps=(("Policy",),))

    left = _left_by(tmp_path, lambda t: guard_spans.citations(t, report, drafted=True))

    assert left == [_refused("citations", "coverage_gap", [("coverage_gap", {})])]


def test_citation_check_that_did_not_finish_is_not_a_pass(tmp_path: Path) -> None:
    report = _report(unexpected_failure=True)

    left = _left_by(tmp_path, lambda t: guard_spans.citations(t, report, drafted=True))

    assert left == [_refused("citations", "not_run")]
