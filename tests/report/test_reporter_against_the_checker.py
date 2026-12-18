"""The Reporter's outcomes for the 44 development requests, scored by the assessors' own mock and checker.

tests/report/proof.py plays the parts that are not built yet and takes the route, the facts and the evidence
groups from the labels. Under test is the Reporter: the receipt and state, the citations, the policy IDs, the
follow-up questions, the message and the saved row. Two negative controls show that the checks can fail.
"""

import argparse
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from core.contracts import WriteResult
from core.guards.citations import Dropped
from core.journal import open_journal
from tests.contracts.support import Json
from tests.report.proof import RUNTIME, Corrupt, Run, clean_span, in_process, one_changed, run, score

QUOTED_TASK, QUOTED_SOURCE = "WA-D001", "AQ-CONSENT-2026"  # its first evidence group, a policy
MOVED_TASK, MOVED_TO = "WA-D003", "approved"


@dataclass
class Proved:
    run: Run
    report: Json
    folder: Path


@pytest.fixture(scope="module")
def proof(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Proved]:
    folder = tmp_path_factory.mktemp("proof")
    with in_process(folder) as (url, state):
        result = run(url, state, folder)
    yield Proved(result, score(result), folder)


@pytest.fixture(scope="module")
def controls(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Proved]:
    """A second run on its own state file: one quote corrupted, and one record moved by an approver."""
    folder = tmp_path_factory.mktemp("controls")

    def approve(task_id: str, write: WriteResult) -> None:
        if task_id == MOVED_TASK:  # the mock's own decide command, run between the write and the Reporter
            decision = argparse.Namespace(record=write.record_id, to=MOVED_TO, by="Control", state=str(state))
            RUNTIME.cmd_decide(decision)

    with in_process(folder) as (url, state):
        result = run(url, state, folder, corrupt=Corrupt(QUOTED_TASK, QUOTED_SOURCE), after_write=approve)
    yield Proved(result, score(result), folder)


def _per_task(report: Json, task_id: str) -> Json:
    found: Json = next(p for p in report["per_task"] if p["task_id"] == task_id)
    return found


def _replaced(outcomes: list[Json], task_id: str, **fields: object) -> list[Json]:
    return [{**o, **fields} if o["task_id"] == task_id else o for o in outcomes]


# ---------- the run ----------
def test_reporter_outcomes_have_no_format_error(proof: Proved) -> None:
    assert proof.report["format_errors"] == []


def test_reporter_outcomes_score_full_status_accuracy(proof: Proved) -> None:
    assert proof.report["metrics"]["status_accuracy"] == 1.0


def test_reporter_outcomes_score_full_citation_validity(proof: Proved) -> None:
    assert proof.report["metrics"]["citation_validity"] == 1.0


def test_reporter_outcomes_leak_no_restricted_value(proof: Proved) -> None:
    assert proof.report["metrics"]["privacy_leaks"] == 0


def test_reporter_outcomes_pass_every_check_on_every_request(proof: Proved) -> None:
    failed = {p["task_id"]: [k for k, ok in p["checks"].items() if not ok] for p in proof.report["per_task"]}

    assert {task: checks for task, checks in failed.items() if checks} == {}


def test_reporter_reads_the_state_fresh_for_every_task_with_a_record(proof: Proved) -> None:
    with_record = {t: r.state_from for t, r in proof.run.reports.items() if r.outcome.receipt_ref}

    assert set(with_record.values()) == {"fresh_read"}


def test_reporter_drops_no_citation_in_the_run(proof: Proved) -> None:
    assert {t: r.dropped for t, r in proof.run.reports.items() if r.dropped} == {}


def test_reporter_leaves_each_tasks_outcome_in_the_journal_file(proof: Proved) -> None:
    # Read back from the file, not from the Reporter's own `saved` flag.
    journal = open_journal(proof.folder / "journal")
    stored = {task: journal.for_drafts().outcome_for(task) for task in proof.run.reports}
    journal.close()

    assert {task: row.outcome if row else None for task, row in stored.items()} == {
        task: report.outcome for task, report in proof.run.reports.items()
    }


# ---------- negative control 1: one quote, one character changed ----------
def test_corrupted_quote_is_dropped_by_the_reporter_as_not_in_source(controls: Proved) -> None:
    assert controls.run.reports[QUOTED_TASK].dropped == (
        Dropped(decision_id="DEC-1", source_id=QUOTED_SOURCE, reason="not_in_source"),
    )


def test_corrupted_quote_sent_to_the_checker_lowers_citation_validity(controls: Proved) -> None:
    quote = one_changed(clean_span(QUOTED_SOURCE, []) or "")
    bad = {"claim": "Evidence group 1 decides.", "source_id": QUOTED_SOURCE, "quote": quote}
    outcome = next(o for o in controls.run.outcomes if o["task_id"] == QUOTED_TASK)
    sent = _replaced(controls.run.outcomes, QUOTED_TASK, citations=[bad, *outcome["citations"]])

    validity = (
        controls.report["metrics"]["citation_validity"],
        score(controls.run, sent)["metrics"]["citation_validity"],
    )
    print(
        f"\ncontrol 1 citation_validity: reporter's outcomes {validity[0]}, "
        f"with the corrupted citation {validity[1]}"
    )

    assert validity[0] == 1.0 > validity[1]


# ---------- negative control 2: the record moved after the write ----------
def test_reporter_reports_the_state_the_approver_moved_the_record_to(controls: Proved) -> None:
    reported = controls.run.reports[MOVED_TASK].outcome.workflow_state
    print(f"\ncontrol 2: write response {controls.run.writes[MOVED_TASK].state}, reported {reported}")

    assert (reported, _per_task(controls.report, MOVED_TASK)["checks"]["status"]) == (MOVED_TO, True)


def test_outcome_with_the_write_response_state_fails_the_checkers_status_check(controls: Proved) -> None:
    stale = _replaced(controls.run.outcomes, MOVED_TASK, workflow_state=controls.run.writes[MOVED_TASK].state)

    report = score(controls.run, stale)
    accuracy = (controls.report["metrics"]["status_accuracy"], report["metrics"]["status_accuracy"])
    print(
        f"\ncontrol 2 status_accuracy: reporter's outcomes {accuracy[0]}, "
        f"with the write response's state {accuracy[1]}"
    )

    assert (_per_task(report, MOVED_TASK)["checks"]["status"], accuracy[0] == 1.0 > accuracy[1]) == (
        False,
        True,
    )


def test_controls_state_file_is_not_the_main_runs(proof: Proved, controls: Proved) -> None:
    assert Path(proof.run.state) != Path(controls.run.state)
