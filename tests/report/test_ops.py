"""What the report counts, from a journal and traces written by the code that writes them in a run."""

import sqlite3
from collections.abc import Callable, Iterator, Mapping
from contextlib import closing
from datetime import UTC, datetime, timedelta
from itertools import count
from pathlib import Path

import pytest

from core.contracts import Declined, WriteResult
from core.gateway.airlock import Register
from core.journal import JOURNAL_FILE, JournalUnread, open_journal
from core.report.ops import Asks, Metrics, Price, metrics_of, spread
from core.telemetry.tracing import Tracing, trace_file
from tests.journal.rows import ABOUT, ANSWER, CONFIRMATION, INTENT, MISMATCH, OUTCOME, SEALED, TASK
from tests.report.asked import CLEAN, FAILED, FOUR_FALLBACKS, ONE_FALLBACK, leave_asks

NOON = datetime(2031, 3, 4, 12, tzinfo=UTC)
RECEIPT = WriteResult(status="written", record_id="TS-3", state="submitted")
PRICES = {"small-1": Price(input=1.0, output=10.0)}


def _journal(folder: Path, *steps: str, receipt: WriteResult = RECEIPT) -> None:
    """The rows of one request, up to and with the steps named."""
    journal = open_journal(folder)
    run = journal.for_run("run-1")
    run.take_lease(NOON, timedelta(minutes=1))
    run.start_task(TASK)
    do: dict[str, Callable[[], object]] = {
        "asked": lambda: journal.for_liaison().record_answer(TASK, ABOUT, ANSWER),
        "sealed": lambda: journal.for_drafts().record_sealed_draft(SEALED),
        "declined": lambda: journal.for_liaison().record_decline(
            Declined(sealed_id=SEALED.sealed_id, reading="withholds")
        ),
        "mismatched": lambda: journal.for_liaison().record_hash_mismatch(MISMATCH),
        "confirmed": lambda: journal.for_liaison().record_confirmation(CONFIRMATION),
        "sent": lambda: journal.for_submitter().record_write_intent(INTENT),
        "received": lambda: journal.for_submitter().record_receipt(TASK, receipt),
        "ended": lambda: journal.for_drafts().record_outcome(OUTCOME),
    }
    for step in steps:
        do[step]()
    journal.close()


WRITTEN = ("sealed", "confirmed", "sent", "received", "ended")


def _trace(folder: Path, *spans: tuple[str, str, Mapping[str, str | int]]) -> None:
    """One request that worked these spans, each of them one second long."""
    ticks: Iterator[int] = count()
    tracing = Tracing(now=lambda: NOON, clock=lambda: float(next(ticks)))
    with tracing.task(folder, TASK, 1, Register()):
        for kind, name, attributes in spans:
            with tracing.span(kind, name) as span:  # type: ignore[arg-type]
                span.set(attributes)


def _reader(tokens: int = 1000, model: str = "small-1") -> tuple[str, str, dict[str, str | int]]:
    used: dict[str, str | int] = {"llm.token_count.prompt": tokens, "llm.token_count.completion": 100}
    return ("model", "M1", {"assistant.role": "reader.small", "llm.model_name": model, **used})


def _post(agent: str = "submitter", status: int = 201) -> tuple[str, str, dict[str, str | int]]:
    said: dict[str, str | int] = {
        "http.request.method": "POST",
        "assistant.x_client": agent,
        "http.response.status_code": status,
    }
    return ("http", "/v1/timesheets", {"http.route": "/v1/timesheets", **said})


def _measured(folder: Path, prices: Mapping[str, Price] = PRICES) -> Metrics:
    return metrics_of(folder, prices)


# ---------- outcomes and writes ----------
def test_finished_request_is_counted_under_its_workflow_and_action(tmp_path: Path) -> None:
    _journal(tmp_path, *WRITTEN)

    assert _measured(tmp_path).outcomes == {"timesheet": {"submit": 1}}


def test_request_with_no_outcome_is_unfinished(tmp_path: Path) -> None:
    _journal(tmp_path, "sealed")
    _trace(tmp_path)

    found = _measured(tmp_path)

    assert (found.started, found.finished, found.requests[0].alerts) == (1, 0, ("no outcome",))


def test_confirmed_write_with_its_receipt_raises_no_alert(tmp_path: Path) -> None:
    _journal(tmp_path, *WRITTEN)
    _trace(tmp_path, _post())

    [request] = _measured(tmp_path).requests
    assert (request.write, request.receipt, request.alerts) == ("written", "TS-3", ())


def test_write_found_after_a_lost_reply_is_counted_as_recovered(tmp_path: Path) -> None:
    found_again = WriteResult(status="recovered", record_id="TS-3", state="submitted")
    _journal(tmp_path, *WRITTEN, receipt=found_again)

    assert _measured(tmp_path).writes == {"recovered": 1}


def test_write_that_was_started_and_has_no_receipt_is_an_alert(tmp_path: Path) -> None:
    _journal(tmp_path, "sealed", "confirmed", "sent", "ended")
    _trace(tmp_path)

    [request] = _measured(tmp_path).requests
    assert (request.write, request.alerts) == ("no receipt", ("a write was started and has no receipt",))


def test_second_send_of_one_request_is_an_alert(tmp_path: Path) -> None:
    _journal(tmp_path, *WRITTEN)
    _trace(tmp_path, _post(status=503), _post())

    assert _measured(tmp_path).requests[0].alerts == ("sent more than once",)


def test_send_that_the_journal_does_not_know_is_an_alert(tmp_path: Path) -> None:
    _journal(tmp_path, "sealed", "ended")
    _trace(tmp_path, _post())

    assert _measured(tmp_path).requests[0].alerts == ("sent with no confirmation",)


def test_post_of_another_agent_is_no_send(tmp_path: Path) -> None:
    _journal(tmp_path, *WRITTEN)
    _trace(tmp_path, _post("liaison"), _post("liaison"), _post())

    assert _measured(tmp_path).requests[0].alerts == ()


def test_confirmation_of_another_hash_is_an_alert(tmp_path: Path) -> None:
    _journal(tmp_path, "sealed", "mismatched", "ended")
    _trace(tmp_path)

    assert _measured(tmp_path).requests[0].alerts == ("the service confirmed another draft",)


def test_write_whose_confirmation_is_for_another_hash_is_an_alert(tmp_path: Path) -> None:
    # The tables refuse such a row, so it is made as a damaged file would hold it.
    _journal(tmp_path, *WRITTEN)
    _trace(tmp_path, _post())
    with closing(sqlite3.connect(tmp_path / JOURNAL_FILE)) as damaged, damaged:
        damaged.executescript("DROP TRIGGER confirmations_keep; UPDATE confirmations SET service_hash = 'cc'")
        damaged.execute("UPDATE confirmations SET service_hash = ?", ("c" * 64,))

    assert _measured(tmp_path).requests[0].alerts == ("sent with no confirmation",)


def test_call_that_the_service_forbids_is_an_alert(tmp_path: Path) -> None:
    _journal(tmp_path, "ended")
    _trace(tmp_path, _post("liaison", status=403))

    assert _measured(tmp_path).requests[0].alerts == ("the service forbade a call",)


# ---------- the employee ----------
def test_questions_are_counted_for_each_request(tmp_path: Path) -> None:
    _journal(tmp_path, "asked", "ended")

    found = _measured(tmp_path)
    assert (found.questions, found.requests[0].questions) == (1, 1)


def test_first_draft_that_was_confirmed_counts_as_first_pass(tmp_path: Path) -> None:
    _journal(tmp_path, *WRITTEN)

    assert _measured(tmp_path).first_draft_confirmed == 1.0


def test_declined_draft_is_counted_by_how_it_was_read(tmp_path: Path) -> None:
    _journal(tmp_path, "sealed", "declined", "ended")

    found = _measured(tmp_path)
    assert (found.declines, found.first_draft_confirmed) == ({"withholds": 1}, 0.0)


def test_run_that_showed_no_draft_has_no_first_pass_rate(tmp_path: Path) -> None:
    _journal(tmp_path, "ended")

    assert _measured(tmp_path).first_draft_confirmed is None


# ---------- time and cost ----------
def test_time_of_a_request_is_that_of_its_task_span(tmp_path: Path) -> None:
    _journal(tmp_path, "ended")
    _trace(tmp_path, _reader())

    assert _measured(tmp_path).requests[0].seconds == 3.0


def test_cost_is_tokens_times_the_price_of_a_million(tmp_path: Path) -> None:
    _journal(tmp_path, "ended")
    _trace(tmp_path, _reader(tokens=1000))

    assert _measured(tmp_path).cost_usd == pytest.approx(0.002)


def test_cost_with_a_model_that_has_no_price_is_unknown_and_the_model_is_named(tmp_path: Path) -> None:
    _journal(tmp_path, "ended")
    _trace(tmp_path, _reader(), _reader(model="other-2"))

    found = _measured(tmp_path)
    assert (found.cost_usd, found.requests[0].cost_usd, found.no_price) == (None, None, ("other-2",))


def test_model_call_that_failed_is_counted_and_has_no_tokens(tmp_path: Path) -> None:
    _journal(tmp_path, "ended")
    _trace(tmp_path, ("model", "M1", {"assistant.role": "reader.small", "assistant.error_kind": "timeout"}))

    [use] = _measured(tmp_path).models
    assert (use.role, use.model, use.calls, use.failed, use.input_tokens) == ("reader.small", "", 1, 1, 0)


def test_failed_calls_are_counted_by_route_and_kind(tmp_path: Path) -> None:
    _journal(tmp_path, "ended")
    failed = {"http.route": "/v1/travel/quotes", "assistant.error_kind": "unavailable"}
    _trace(tmp_path, ("http", "/v1/travel/quotes", failed), ("http", "/v1/travel/quotes", failed))

    assert _measured(tmp_path).failed_calls == {"/v1/travel/quotes unavailable": 2}


@pytest.mark.parametrize(
    ("values", "expected"),
    [([3.0], (3.0, 3.0)), ([4.0, 1.0], (2.5, 4.0)), ([float(n) for n in range(1, 101)], (50.5, 95.0))],
    ids=["one", "two", "a hundred"],
)
def test_spread_is_the_median_and_the_95th_percentile(
    values: list[float], expected: tuple[float, float]
) -> None:
    found = spread(values)

    assert found is not None and (found.median, found.p95) == expected


def test_spread_of_nothing_is_nothing() -> None:
    assert spread([]) is None


# ---------- traces that are not whole ----------
def test_request_with_no_trace_is_an_alert_and_has_no_time(tmp_path: Path) -> None:
    _journal(tmp_path, *WRITTEN)

    [request] = _measured(tmp_path).requests
    assert (request.seconds, request.alerts) == (None, ("no trace",))


def test_line_that_was_cut_off_is_an_alert_and_the_rest_is_read(tmp_path: Path) -> None:
    _journal(tmp_path, "ended")
    _trace(tmp_path, _reader())
    with trace_file(tmp_path, TASK).open("a", encoding="utf-8") as file:
        file.write('{"id": "2.1", "par')

    [request] = _measured(tmp_path).requests
    assert (request.seconds, request.alerts) == (3.0, ("the trace has lines that cannot be read",))


def test_folder_with_no_journal_is_refused(tmp_path: Path) -> None:
    with pytest.raises(JournalUnread):
        _measured(tmp_path)


# ---------- what must not leave ----------
def test_metrics_hold_no_text_of_the_employee_or_the_draft(tmp_path: Path) -> None:
    _journal(tmp_path, "asked", *WRITTEN)

    written = _measured(tmp_path).model_dump_json()

    private = (ANSWER.text, "E-1042", "PRJ-1", OUTCOME.outcome.employee_message)
    assert [text for text in private if text in written] == []


# ---------- the model asks of the whole run ----------
def test_metrics_give_the_asks_that_needed_a_fallback_or_failed_apart_from_the_alerts_of_requests(
    tmp_path: Path,
) -> None:
    _journal(tmp_path, "ended")
    leave_asks(tmp_path, FOUR_FALLBACKS, FAILED, ONE_FALLBACK, CLEAN)

    found = _measured(tmp_path)

    assert found.asks == Asks(total=4, affected=3, share=0.75, too_many=True)
    assert found.alerts == {}
