"""The page of `assistant report`: one file that opens with no server and no network."""

import re
from pathlib import Path

from core.report.ops import Metrics, metrics_of
from core.report.page import page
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
