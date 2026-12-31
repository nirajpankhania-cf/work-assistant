"""The page of `assistant report`: one file that opens with no server and no network."""

import re
from pathlib import Path

from core.report.ops import Metrics, metrics_of
from core.report.page import page
from tests.report.asked import CLEAN, FAILED, FOUR_FALLBACKS, leave_asks
from tests.report.test_ops import PRICES, WRITTEN, _journal, _post, _reader, _trace


def _found(folder: Path, *steps: str, priced: bool = True) -> Metrics:
    _journal(folder, *steps)
    _trace(folder, _reader(), _post())
    return metrics_of(folder, PRICES if priced else {})


def test_page_has_a_row_for_the_request_that_links_to_its_trace(tmp_path: Path) -> None:
    shown = page(_found(tmp_path, *WRITTEN), "state/traces")

    assert '<a href="state/traces/WA-D003.jsonl">WA-D003</a>' in shown


def test_page_names_each_alert_beside_its_request(tmp_path: Path) -> None:
    shown = page(_found(tmp_path, "sealed", "ended"), "traces")

    assert shown.count("sent with no confirmation") == 2


def test_page_with_no_alert_says_so(tmp_path: Path) -> None:
    assert "No alerts" in page(_found(tmp_path, *WRITTEN), "traces")


def test_page_with_no_price_says_that_the_cost_is_unknown(tmp_path: Path) -> None:
    shown = page(_found(tmp_path, *WRITTEN, priced=False), "traces")

    assert "No price was given for small-1" in shown


def test_page_shows_text_as_text_and_never_as_markup(tmp_path: Path) -> None:
    found = _found(tmp_path, *WRITTEN)
    odd = found.requests[0].model_copy(update={"state": "<script>x</script>"})

    shown = page(found.model_copy(update={"requests": (odd,)}), "traces")

    assert ("<script>" in shown, "&lt;script&gt;" in shown) == (False, True)


def test_page_loads_nothing_from_anywhere(tmp_path: Path) -> None:
    shown = page(_found(tmp_path, *WRITTEN), "traces")

    assert re.findall(r"https?://|src=|<link|@import|url\(", shown) == []


def test_page_of_a_run_with_no_request_can_be_made(tmp_path: Path) -> None:
    empty = _found(tmp_path, "ended").model_copy(update={"requests": (), "seconds": {}, "outcomes": {}})

    assert "0 of 0" in page(empty.model_copy(update={"started": 0, "finished": 0}), "traces")


def test_page_gives_a_workflow_one_row_with_its_actions_time_and_cost(tmp_path: Path) -> None:
    shown = page(_found(tmp_path, *WRITTEN), "traces")

    [row] = [line for line in shown.splitlines() if line.startswith('<tr><td class="name">Timesheet')]
    assert [text in row for text in ("1 submit", "5.0 s", "$0.0020")] == [True, True, True]


def test_page_writes_codes_as_words(tmp_path: Path) -> None:
    found = _found(tmp_path, *WRITTEN)
    one = found.requests[0].model_copy(update={"workflow": "it", "state": "pending_owner_approval"})

    shown = page(found.model_copy(update={"requests": (one,)}), "traces")

    assert ("<td>IT</td>" in shown, "pending owner approval" in shown) == (True, True)


def test_page_with_an_alert_shows_how_many_requests_need_a_look(tmp_path: Path) -> None:
    assert "1 request needs a look" in page(_found(tmp_path, "sealed", "ended"), "traces")


def test_page_does_not_count_a_write_with_no_receipt_as_written(tmp_path: Path) -> None:
    shown = page(_found(tmp_path, "sealed", "confirmed", "sent", "ended"), "traces")

    assert '<span class="quiet">Writes</span><b>0</b><span class="quiet">1 no receipt</span>' in shown


# ---------- the model asks ----------
def _asked(folder: Path, *asks: tuple[int, bool]) -> str:
    _journal(folder, "ended")
    leave_asks(folder, *asks)
    return page(metrics_of(folder, PRICES), "traces")


def test_page_shows_the_asks_and_how_many_needed_a_fallback_or_failed(tmp_path: Path) -> None:
    shown = _asked(tmp_path, CLEAN, FOUR_FALLBACKS)

    tile = '<b>2</b><span class="quiet">1 of 2 (50.0%) needed a fallback or failed</span>'
    assert f'<span class="quiet">Model asks</span>{tile}' in shown


def test_page_with_too_many_asks_affected_says_that_the_alert_is_of_the_run(tmp_path: Path) -> None:
    shown = _asked(tmp_path, FAILED, FAILED, FAILED)

    alert = "Of the whole run: too many model asks needed a fallback or failed, 3 of 3 (100.0%)"
    assert f'<li class="alert">{alert}</li>' in shown
    assert ("No alerts" in shown, "The run needs a look" in shown) == (False, True)


def test_page_with_a_few_asks_affected_has_no_alert(tmp_path: Path) -> None:
    assert "No alerts" in _asked(tmp_path, FAILED, FAILED)


def test_page_of_a_run_with_no_ask_gives_no_share(tmp_path: Path) -> None:
    tile = '<span class="quiet">Model asks</span><b>0</b><span class="quiet"></span>'
    assert tile in _asked(tmp_path)
