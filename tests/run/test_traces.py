"""The trace of the worked request, on the live mock (§7.2, D-67)."""

import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from core.journal import open_journal
from core.report.outcome import Report
from tests.joined.mock import Mock
from tests.run.conftest import Run
from tests.run.standins import TASK, WORKED

pytestmark = pytest.mark.slow
TASK_ID = TASK["task_id"]


def _lines(state_folder: Path) -> list[dict[str, Any]]:
    text = (state_folder / "traces" / f"{TASK_ID}.jsonl").read_text("utf-8")
    return [json.loads(line) for line in text.splitlines()]


def test_worked_request_ends_its_trace_with_its_outcome(run: Run, state_folder: Path) -> None:
    outcome = run().outcome

    assert _lines(state_folder)[-1]["attributes"] == {
        "assistant.workflow": "timesheet",
        "assistant.action": outcome.action,
        "assistant.reason": "confirmed",
        "assistant.workflow_state": outcome.workflow_state,
        "assistant.receipt_ref": outcome.receipt_ref,
        "assistant.run_attempt": 1,
    }


def test_every_call_that_the_service_counted_is_in_the_trace(
    mock: Mock, run: Run, state_folder: Path
) -> None:
    run()

    calls = [line["attributes"] for line in _lines(state_folder) if line["kind"] == "http"]
    traced = Counter(call["assistant.x_client"] for call in calls if call["http.request.method"] == "GET")
    assert traced == Counter(mock.readers())


def test_trace_holds_no_word_of_the_request_or_of_the_answer(run: Run, state_folder: Path) -> None:
    run()

    text = (state_folder / "traces" / f"{TASK_ID}.jsonl").read_text("utf-8")
    private = (TASK["utterance"], WORKED["steps"][2]["questions"][0]["answer"]["text"])
    assert [words for words in private if words[:20] in text] == []


def test_trace_that_cannot_be_written_changes_nothing_in_the_outcome(
    mock: Mock, run: Run, state_folder: Path
) -> None:
    open_journal(state_folder).close()  # first, or the file below would look like the trace of a lost journal
    (state_folder / "traces").write_text("a file where the folder should be", "utf-8")

    report: Report = run()

    assert (report.outcome.action, len(mock.writes())) == ("submit", 1)
