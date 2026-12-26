"""The numbers of a run as one HTML file. It needs no server and loads nothing (ARCHITECTURE.md §7.3)."""

from collections.abc import Iterable, Mapping, Sequence
from html import escape

from core.report.ops import Metrics, Request, Spread

NOT_MEASURED = (
    "Unnecessary questions and forbidden attempts: only the service's own audit knows them.",
    "Guard trips and fallbacks: the run does not record them yet.",
    "Tokens of a model call that was tried again: only the reply that was used is counted, so the real cost "
    "can be higher.",
    "The time of a start that was killed: its trace has no end.",
    "An answer or a confirmation that arrived just as the run was killed: the journal does not know it.",
)
_STYLE = """
:root { color-scheme: light dark; }
body { font: 15px/1.5 system-ui, sans-serif; max-width: 75rem; margin: 2rem auto; padding: 0 1rem; }
h1 { font-size: 1.5rem; } h2 { font-size: 1.1rem; margin-top: 2rem; }
.wide { overflow-x: auto; }
table { border-collapse: collapse; }
th, td { text-align: left; vertical-align: top; }
th, td { padding: .3rem .8rem .3rem 0; border-bottom: 1px solid #8884; }
td.n, th.n { text-align: right; font-variant-numeric: tabular-nums; }
td.alert, li.alert { color: light-dark(#a11, #f88); font-weight: 600; }
"""


def page(found: Metrics, traces: str) -> str:
    """`traces` is the trace folder as the page can reach it."""
    parts = [
        "<!doctype html>",
        '<html lang="en"><head><meta charset="utf-8"><title>Run report</title>',
        f"<style>{_STYLE}</style></head><body>",
        "<h1>Run report</h1>",
        *_summary(found),
        *_alerts(found.alerts),
        "<h2>Outcomes</h2>",
        _table(
            ("Workflow", "Action", "#Requests"),
            [(flow, action, n) for flow, actions in found.outcomes.items() for action, n in actions.items()],
        ),
        "<h2>Time and cost of one request</h2>",
        _table(("Workflow", "#Median", "#95th percentile"), _spreads(found)),
        "<h2>Models</h2>",
        _table(
            ("Role", "Model", "#Calls", "#Failed", "#Tokens in", "#Tokens out", "#Cost"),
            [
                (
                    use.role, use.model or "no answer", use.calls, use.failed,
                    use.input_tokens, use.output_tokens, _usd(use.cost_usd),
                )
                for use in found.models
            ],
        ),
        *([f"<p>No price was given for {escape(', '.join(found.no_price))}.</p>"] if found.no_price else []),
        "<h2>Failed calls to the service</h2>",
        _table(("Call", "#Times"), found.failed_calls.items()),
        "<h2>Requests</h2>",
        _table(
            (
                "Request", "Workflow", "Action", "Why", "State", "Receipt", "Write",
                "#Questions", "#Drafts", "#Starts", "#Seconds", "#Cost", "Alerts",
            ),
            [_row(request) for request in found.requests],
            links=[f"{traces}/{request.task_id}.jsonl" for request in found.requests],
        ),
        "<h2>Not measured</h2>",
        "<ul>", *(f"<li>{escape(each)}</li>" for each in NOT_MEASURED), "</ul>",
        "</body></html>",
    ]  # fmt: skip
    return "\n".join(parts) + "\n"


def _summary(found: Metrics) -> Iterable[str]:
    writes = ", ".join(f"{number} {kind}" for kind, number in found.writes.items()) or "none"
    declines = ", ".join(f"{number} {reading}" for reading, number in found.declines.items()) or "none"
    first = "no draft" if found.first_draft_confirmed is None else f"{found.first_draft_confirmed:.0%}"
    rows: list[tuple[str, object]] = [
        ("Requests with an outcome", f"{found.finished} of {found.started}"),
        ("Writes", writes),
        ("Questions to employees", found.questions),
        ("Requests whose first draft was confirmed, of those with a draft", first),
        ("Declined drafts", declines),
        ("Model cost", _usd(found.cost_usd)),
    ]
    for run in found.runs:
        ended = f"{run.finished:%Y-%m-%d %H:%M:%S}" if run.finished else "not finished"
        rows.append(("Run", f"{run.started:%Y-%m-%d %H:%M:%S} to {ended} UTC"))
    yield _table(("", ""), rows)


def _alerts(alerts: Mapping[str, int]) -> Iterable[str]:
    yield "<h2>Alerts</h2>"
    if not alerts:
        yield "<p>No alerts.</p>"
        return
    yield "<ul>"
    yield from (f'<li class="alert">{escape(name)}: {number}</li>' for name, number in alerts.items())
    yield "</ul>"


def _spreads(found: Metrics) -> Iterable[Sequence[object]]:
    for name, seconds in found.seconds.items():
        yield f"{name}, seconds", *_both(seconds, "{:.1f}")
    for name, cost in found.cost_per_request.items():
        yield f"{name}, cost", *_both(cost, "${:.4f}")


def _both(values: Spread, form: str) -> tuple[str, str]:
    return form.format(values.median), form.format(values.p95)


def _row(request: Request) -> Sequence[object]:
    seconds = "" if request.seconds is None else f"{request.seconds:.1f}"
    return (
        request.task_id, request.workflow, request.action, request.reason, request.state, request.receipt,
        request.write, request.questions, request.drafts, request.starts, seconds, _usd(request.cost_usd),
        "; ".join(request.alerts),
    )  # fmt: skip


def _usd(cost: float | None) -> str:
    return "unknown" if cost is None else f"${cost:.4f}"


def _table(heads: Sequence[str], rows: Iterable[Sequence[object]], links: Sequence[str] = ()) -> str:
    """A head that starts with # is a column of numbers. `links`: where the first cell of each row leads."""
    kinds = [' class="n"' if head.startswith("#") else "" for head in heads]
    kinds = [' class="alert"' if head == "Alerts" else kind for head, kind in zip(heads, kinds, strict=True)]
    lines = [
        "".join(f"<td{kind}>{escape(str(cell))}</td>" for kind, cell in zip(kinds, row, strict=True))
        for row in rows
    ]
    for at, link in enumerate(links):
        first, rest = lines[at].removeprefix("<td>").split("</td>", 1)
        lines[at] = f'<td><a href="{escape(link)}">{first}</a></td>{rest}'
    if not lines:
        return "<p>None.</p>"
    head = "".join(
        f"<th{kind}>{escape(name.lstrip('#'))}</th>" for kind, name in zip(kinds, heads, strict=True)
    )
    body = "\n".join(f"<tr>{line}</tr>" for line in lines)
    top = f"<thead><tr>{head}</tr></thead>" if any(heads) else ""
    return f'<div class="wide"><table>{top}<tbody>\n{body}\n</tbody></table></div>'
