"""`assistant report`: the numbers of a finished run, from the files it left (ARCHITECTURE.md §7.3, D-69)."""

import json
import os
from collections.abc import Mapping
from pathlib import Path

from core.contracts import ContractError
from core.journal import JournalUnread
from core.report.ops import TOO_MANY, Price, metrics_of
from core.report.page import page
from core.run.worker import RunStopped
from core.telemetry.tracing import FOLDER

METRICS, PAGE = "metrics.json", "report.html"


def report(out: Path, state_folder: Path, prices: Path | None) -> str:
    """Writes both files to `out` and returns the line to show. Raises RunStopped."""
    given = _prices(prices) if prices else {}
    try:
        found = metrics_of(state_folder, given)
    except JournalUnread:
        raise RunStopped("there is no journal of a run to read there") from None
    (out / METRICS).write_text(found.model_dump_json(indent=1) + "\n", encoding="utf-8")
    traces = Path(os.path.relpath(state_folder / FOLDER, out)).as_posix()
    (out / PAGE).write_text(page(found, traces), encoding="utf-8")
    alerts = sum(found.alerts.values())
    of_the_run = f"Of the whole run: {TOO_MANY}, {found.asks.counted()}. " if found.asks.too_many else ""
    return (
        f"{found.finished} of {found.started} requests, {alerts} alerts. {of_the_run}The page is {out / PAGE}"
    )


def _prices(path: Path) -> Mapping[str, Price]:
    """{"<model>": {"input": 1.0, "output": 5.0}}, in USD for a million tokens."""
    try:
        given = json.loads(path.read_text(encoding="utf-8"))
        return {model: Price.model_validate(price) for model, price in given.items()}
    except (OSError, ValueError, AttributeError, ContractError):
        raise RunStopped("the prices cannot be read: give input and output for each model") from None
