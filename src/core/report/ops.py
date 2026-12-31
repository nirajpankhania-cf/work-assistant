"""What a run did, in numbers, from its journal and its traces (ARCHITECTURE.md §7.3, D-69).

It reads the files that a run leaves and nothing else. The result holds IDs, kinds and numbers. It never holds
a request, a draft, an answer or a message.
"""

from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from datetime import datetime
from math import ceil
from pathlib import Path
from statistics import median
from typing import Annotated, Literal

from pydantic import Field, JsonValue

from core.contracts import ContractError, Shape
from core.journal import JournalReader, only_reading
from core.telemetry.tracing import FOLDER, trace_file

A_MILLION = 1_000_000
# Too many model asks needed a fallback or failed when both of these are passed (D-91).
MOST_SHARE = 0.10  # of the asks. Exactly this much is not too many
LEAST_AFFECTED = 3  # asks, and this many is enough
TOO_MANY = "too many model asks needed a fallback or failed"
Usd = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class Price(Shape):
    """USD for a million tokens."""

    input: Usd
    output: Usd


class Spread(Shape):
    median: float
    p95: float


class ModelUse(Shape):
    role: str
    model: str  # empty for a call that no model answered
    calls: int
    failed: int
    input_tokens: int
    output_tokens: int
    cost_usd: float | None  # None: the model has no price


class Request(Shape):
    task_id: str
    workflow: str
    action: str
    reason: str
    state: str
    receipt: str
    starts: int
    seconds: float | None
    questions: int
    drafts: int
    first_draft_confirmed: bool
    declines: tuple[str, ...]
    write: Literal["none", "written", "recovered", "no receipt"]
    models: tuple[ModelUse, ...]
    cost_usd: float | None
    failed_calls: tuple[str, ...]
    alerts: tuple[str, ...]


class Asks(Shape):
    """One ask is one `model` line. One ask can leave several `fallback` lines, so those are never counted."""

    total: int
    affected: int  # needed a fallback or failed
    share: float  # of the asks that are affected
    too_many: bool

    def counted(self) -> str:
        return f"{self.affected} of {self.total} ({self.share:.1%})"


class RunTimes(Shape):
    started: datetime
    finished: datetime | None


class Metrics(Shape):
    runs: tuple[RunTimes, ...]
    started: int
    finished: int
    outcomes: dict[str, dict[str, int]]
    writes: dict[str, int]
    questions: int
    drafts: int
    first_draft_confirmed: float | None  # the share of the requests with a draft
    declines: dict[str, int]
    seconds: dict[str, Spread]  # for one request, by workflow and for all
    cost_usd: float | None
    cost_per_request: dict[str, Spread]
    no_price: tuple[str, ...]
    models: tuple[ModelUse, ...]
    failed_calls: dict[str, int]
    alerts: dict[str, int]  # of the requests
    asks: Asks  # of the whole run, so `too_many` is in no request's alerts
    requests: tuple[Request, ...]


# ---------- the traces ----------
class _Event(Shape):
    name: str
    attributes: dict[str, JsonValue]


class Line(Shape):
    """One line of a trace file, as core/telemetry/tracing.py writes it."""

    id: str
    parent: str | None
    attempt: int
    kind: str
    name: str
    started: str
    state: Literal["started", "ended"]
    ms: int = 0
    failed: bool = False
    attributes: dict[str, JsonValue]
    events: tuple[_Event, ...]
    dropped: int

    def text(self, attribute: str) -> str:
        return str(self.attributes.get(attribute, ""))

    def number(self, attribute: str) -> int:
        value = self.attributes.get(attribute)
        return value if isinstance(value, int) else 0


class Trace(Shape):
    lines: tuple[Line, ...]  # the spans that ended
    unread: int
    found: bool

    def of(self, kind: str) -> list[Line]:
        return [line for line in self.lines if line.kind == kind]


def trace_of(state_folder: Path, task_id: str) -> Trace:
    return _read(trace_file(state_folder, task_id))


def traces_in(state_folder: Path) -> Iterator[Trace]:
    """Each trace file in the folder, whatever the journal says. Raises OSError when it cannot list them."""
    for file in (state_folder / FOLDER).iterdir():
        if file.suffix == ".jsonl":
            yield _read(file)


def _read(file: Path) -> Trace:
    try:
        written = file.read_bytes().splitlines()
    except OSError:
        return Trace(lines=(), unread=0, found=False)
    lines, unread = [], 0
    for each in written:
        try:
            lines.append(Line.model_validate_json(each))
        except ContractError:  # a process that was killed may leave half a line
            unread += 1
    return Trace(lines=tuple(line for line in lines if line.state == "ended"), unread=unread, found=True)


# ---------- the model asks ----------
def asks_in(files: Iterable[Iterable[Line]], wanted: Callable[[Line], bool] = lambda _: True) -> Asks:
    """`files` holds the lines of each trace file, and `wanted` picks the asks that count."""
    total = affected = 0
    for file in files:
        lines = list(file)  # an ID names one line in its own file only
        fell_back = {line.parent for line in lines if line.kind == "fallback"}
        asked = {(line.id, line.started): line for line in lines if line.kind == "model"}  # a copy adds none
        asks = [line for line in asked.values() if wanted(line)]
        total += len(asks)
        affected += sum(ask.failed or ask.id in fell_back for ask in asks)
    share = affected / total if total else 0.0
    too_many = affected >= LEAST_AFFECTED and share > MOST_SHARE
    return Asks(total=total, affected=affected, share=share, too_many=too_many)


# ---------- one request ----------
def _model_uses(calls: Iterable[Line], prices: Mapping[str, Price]) -> tuple[ModelUse, ...]:
    return _together(
        ModelUse(
            role=call.text("assistant.role"),
            model=(model := call.text("llm.model_name")),
            calls=1,
            failed=int(call.failed),
            input_tokens=(read := call.number("llm.token_count.prompt")),
            output_tokens=(wrote := call.number("llm.token_count.completion")),
            cost_usd=_cost(prices.get(model), read, wrote) if model else 0.0,
        )
        for call in calls
    )


def _cost(price: Price | None, read: int, wrote: int) -> float | None:
    return (read * price.input + wrote * price.output) / A_MILLION if price else None


def _sum(costs: Iterable[float | None]) -> float | None:
    """None when one of them is unknown: a sum without it would look like the whole."""
    known = list(costs)
    return None if None in known else sum(cost for cost in known if cost is not None)


def _together(uses: Iterable[ModelUse]) -> tuple[ModelUse, ...]:
    groups: dict[tuple[str, str], list[ModelUse]] = {}
    for use in uses:
        groups.setdefault((use.role, use.model), []).append(use)
    return tuple(
        ModelUse(
            role=role,
            model=model,
            calls=sum(use.calls for use in group),
            failed=sum(use.failed for use in group),
            input_tokens=sum(use.input_tokens for use in group),
            output_tokens=sum(use.output_tokens for use in group),
            cost_usd=_sum(use.cost_usd for use in group),
        )
        for (role, model), group in sorted(groups.items())
    )


def _request(
    journal: JournalReader, task_id: str, starts: int, trace: Trace, prices: Mapping[str, Price]
) -> Request:
    stored, drafts = journal.outcome_for(task_id), journal.sealed_drafts(task_id)
    outcome = stored.outcome if stored else None
    intent, receipt = journal.write_intent_for(task_id), journal.receipt_for(task_id)
    hashes = {draft.sealed_id: draft.material_hash for draft in drafts}
    confirmed = {
        sealed_id
        for sealed_id, sealed_hash in hashes.items()
        if (yes := journal.confirmation_for(sealed_id)) and yes.service_hash == sealed_hash
    }
    declines = [no.reading for draft in drafts if (no := journal.decline_for(draft.sealed_id))]
    http, tasks, uses = trace.of("http"), trace.of("task"), _model_uses(trace.of("model"), prices)
    sends = sum(
        call.text("assistant.x_client") == "submitter" and call.text("http.request.method") == "POST"
        for call in http
    )
    bound = intent is not None and intent.sealed_id in confirmed
    alerts = {
        "no outcome": outcome is None,
        "sent with no confirmation": bool(sends or intent) and not bound,
        "sent more than once": sends > 1,
        "a write was started and has no receipt": intent is not None and receipt is None,
        "the service confirmed another draft": bool(journal.hash_mismatches(task_id)),
        "the service forbade a call": any(call.number("http.response.status_code") == 403 for call in http),
        "a value was withheld from the trace": any(
            event.name == "withheld" for line in trace.lines for event in line.events
        ),
        "no trace": not trace.found,
        "the trace has lines that cannot be read": trace.unread > 0,
    }
    return Request(
        task_id=task_id,
        workflow=outcome.workflow if outcome else "",
        action=outcome.action if outcome else "",
        reason=tasks[-1].text("assistant.reason") if tasks else "",
        state=outcome.workflow_state if outcome else "",
        receipt=outcome.receipt_ref if outcome else "",
        starts=starts,
        seconds=sum(task.ms for task in tasks) / 1000 if tasks else None,
        questions=journal.answer_count(task_id),
        drafts=len(drafts),
        first_draft_confirmed=bool(drafts) and drafts[0].sealed_id in confirmed,
        declines=tuple(declines),
        write=_write(intent is not None, receipt.status if receipt else None),
        models=uses,
        cost_usd=_sum(use.cost_usd for use in uses) if trace.found else None,
        failed_calls=tuple(
            f"{call.text('http.route')} {call.text('assistant.error_kind')}" for call in http if call.failed
        ),
        alerts=tuple(name for name, raised in alerts.items() if raised),
    )


def _write(started: bool, status: str | None) -> Literal["none", "written", "recovered", "no receipt"]:
    if status is None:
        return "no receipt" if started else "none"
    return "recovered" if status == "recovered" else "written"


# ---------- the run ----------
def spread(values: Sequence[float]) -> Spread | None:
    """The 95th percentile is the smallest value that at least 95% of them do not pass."""
    if not values:
        return None
    return Spread(median=median(values), p95=sorted(values)[ceil(0.95 * len(values)) - 1])


def _spreads(requests: Sequence[Request], value: Literal["seconds", "cost_usd"]) -> dict[str, Spread]:
    groups: dict[str, list[float]] = {}
    for request in requests:
        number = request.seconds if value == "seconds" else request.cost_usd
        if number is not None:
            for name in filter(None, ("all", request.workflow)):
                groups.setdefault(name, []).append(number)
    return {name: found for name, group in sorted(groups.items()) if (found := spread(group))}


def metrics_of(state_folder: Path, prices: Mapping[str, Price]) -> Metrics:
    """Raises JournalUnread when no run left a journal in the folder."""
    with only_reading(state_folder) as journal:
        runs, tasks = journal.runs(), journal.started_tasks()
        traces = {task_id: trace_of(state_folder, task_id) for task_id in tasks}
        requests = tuple(
            _request(journal, task_id, starts, traces[task_id], prices) for task_id, starts in tasks.items()
        )
    ended = [request for request in requests if request.action]
    asked = [request for request in requests if request.drafts]
    models = _together(use for request in requests for use in request.models)
    by_workflow = {request.workflow: Counter[str]() for request in ended}
    for request in ended:
        by_workflow[request.workflow][request.action] += 1
    return Metrics(
        runs=tuple(RunTimes(started=started, finished=finished) for started, finished in runs),
        started=len(requests),
        finished=len(ended),
        outcomes={workflow: dict(actions) for workflow, actions in sorted(by_workflow.items())},
        writes=dict(Counter(request.write for request in requests if request.write != "none")),
        questions=sum(request.questions for request in requests),
        drafts=sum(request.drafts for request in requests),
        first_draft_confirmed=(
            sum(request.first_draft_confirmed for request in asked) / len(asked) if asked else None
        ),
        declines=dict(Counter(reading for request in requests for reading in request.declines)),
        seconds=_spreads(requests, "seconds"),
        cost_usd=_sum(request.cost_usd for request in requests),
        cost_per_request=_spreads(requests, "cost_usd"),
        no_price=tuple(sorted({use.model for use in models if use.cost_usd is None})),
        models=models,
        failed_calls=dict(Counter(call for request in requests for call in request.failed_calls)),
        alerts=dict(Counter(alert for request in requests for alert in request.alerts)),
        asks=asks_in(trace.lines for trace in traces.values()),
        requests=requests,
    )
