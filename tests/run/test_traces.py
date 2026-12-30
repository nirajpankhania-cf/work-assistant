"""The trace of the worked request, on the live mock (§7.2, D-67)."""

import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from core.contracts import TimesheetExtras
from core.journal import open_journal
from core.orchestration.registry import SpecialistInput
from core.ports.graph_store import Edge, Node
from core.report.outcome import Report
from core.run.task import run_task
from tests.joined.cases import changed
from tests.joined.mock import Mock, dev_data_losing_acknowledgments, serving
from tests.run.conftest import Run, settings
from tests.run.standins import ANSWER_ID, DRAFT, FACTS, TASK, WORKED, Timesheet, agents, worked_proposal
from tests.run.test_stops import _another_draft, _on, _unknown_code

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


# ---------- the guards ----------
def _guards(state_folder: Path) -> list[tuple[str, str | None]]:
    """Each guard line: its name, and what refused. None: it passed."""
    return [
        (
            line["name"],
            None if line["attributes"]["assistant.passed"] else line["attributes"]["assistant.rule"],
        )
        for line in _lines(state_folder)
        if line["kind"] == "guard"
    ]


CLEAN = [("preflight", None), ("confirmation", None), ("write_boundary", None), ("citations", None)]


def test_clean_request_leaves_only_passes(run: Run, state_folder: Path) -> None:
    run()

    assert _guards(state_folder) == CLEAN


def _cites_too_little(given: SpecialistInput) -> Timesheet:
    """The worked proposal with one more decision, whose quote is too short to cite."""
    proposal = worked_proposal(given)
    if proposal.draft is None:
        return proposal
    given.graph.put_node(Node(id="DEC-SHORT", type="Decision", props={"claim": "A claim."}))
    edge = Edge(src="DEC-SHORT", type="SUPPORTED_BY", dst=ANSWER_ID, props={"quote": "of"})
    given.graph.put_edge(edge)
    return proposal.model_copy(update={"decisions": (*proposal.decisions, "DEC-SHORT")})


def _cites_nothing(_given: SpecialistInput) -> Timesheet:
    """The worked draft, with no question asked and no quote to prove it."""
    return Timesheet(facts=FACTS, draft=DRAFT, write_extras=TimesheetExtras())


DECLINED = agents(_another_draft(**changed(DRAFT).model_dump()))
NOT_CLEAN: dict[str, tuple[dict[str, Any], list[tuple[str, str | None]]]] = {
    "a refused draft": (
        {"given": agents(_unknown_code())},
        [("preflight", "code_exists"), ("citations", None)],
    ),
    "a declined draft": (
        {"given": DECLINED},
        [("preflight", None), ("confirmation", "declined"), ("citations", None)],
    ),
    "a lost acknowledgment with no record found": (
        _on(("POST", "/v1/timesheets"), ("GET", "/v1/timesheets")),
        [("preflight", None), ("confirmation", None), ("write_boundary", "uncertain"), ("citations", None)],
    ),
    "a dropped citation": (
        {"given": agents(_cites_too_little)},
        [*CLEAN[:3], ("citations", "short_quote")],
    ),
    "a draft with no quote": (
        {"given": agents(_cites_nothing)},
        [*CLEAN[:3], ("citations", "coverage_gap")],
    ),
}


@pytest.mark.parametrize("case", NOT_CLEAN, ids=str)
def test_request_that_a_guard_stopped_leaves_that_line(case: str, run: Run, state_folder: Path) -> None:
    given, expected = NOT_CLEAN[case]

    run(**given)

    assert _guards(state_folder) == expected


def test_dropped_citation_leaves_its_reason_and_neither_quote_nor_claim(run: Run, state_folder: Path) -> None:
    run(agents(_cites_too_little))

    [line] = [line for line in _lines(state_folder) if line["name"] == "citations"]
    assert line["events"] == [{"name": "citation_dropped", "attributes": {"assistant.rule": "short_quote"}}]


def test_write_recovered_after_a_lost_acknowledgment_leaves_only_passes(
    tmp_path: Path, state_folder: Path
) -> None:
    data = dev_data_losing_acknowledgments(tmp_path / "data", TASK_ID)
    with serving(tmp_path / "lossy.sqlite", data) as lossy:
        run_task(TASK, agents(), settings(lossy, state_folder))

    assert _guards(state_folder) == CLEAN


def _raises(_given: object) -> Any:
    raise RuntimeError("broken")


ENDS_EARLY: dict[str, dict[str, Any]] = {
    "the framer raised": {"given": agents(framer=_raises)},
    "the specialist raised": {"given": agents(_raises)},
    "the service was down": _on(("GET", "/calendar")),
    "no answer came to the question": _on(("POST", "/questions")),
}


@pytest.mark.parametrize("case", ENDS_EARLY, ids=str)
def test_request_that_ends_with_no_draft_and_no_quote_leaves_no_guard_line(
    case: str, run: Run, state_folder: Path
) -> None:
    run(**ENDS_EARLY[case])

    assert _guards(state_folder) == []


def test_task_whose_graph_broke_leaves_no_guard_line(run: Run, state_folder: Path) -> None:
    open_journal(state_folder).close()  # first, or the folder below would look like a lost journal
    (state_folder / "checkpoints.sqlite").mkdir()  # the framework cannot open a folder as its file

    run()

    assert _guards(state_folder) == []
