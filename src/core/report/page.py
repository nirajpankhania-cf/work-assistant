"""The numbers of a run as one HTML file. It needs no server and loads nothing (ARCHITECTURE.md §7.3)."""

from collections.abc import Iterable, Sequence
from html import escape

from core.report.ops import TOO_MANY, Metrics, Request

NOT_MEASURED = (
    "Unnecessary questions and forbidden attempts: only the service's own audit knows them.",
    "Guard trips, and which fallback was used: the trace records them, but this report does not count them.",
    "Tokens of a model call that was tried again: only the reply that was used is counted, so the real cost "
    "can be higher.",
    "The time of a start that was killed: its trace has no end.",
    "An answer or a confirmation that arrived just as the run was killed: the journal does not know it.",
)
_STYLE = """
:root {
  color-scheme: light dark;
  --page: light-dark(#f5f6f8, #101010); --card: light-dark(#ffffff, #191919);
  --ink: light-dark(#191919, #efefef); --quiet: light-dark(#666666, #9c9c9c);
  --line: light-dark(#e4e6ea, #303030); --bar: light-dark(#257de0, #338ced);
  --good: #0aac23; --bad: #dc3c3d;
}
* { box-sizing: border-box; }
body { font: 14px/1.5 system-ui, sans-serif; background: var(--page); color: var(--ink); margin: 0; }
main { max-width: 84rem; margin: 0 auto; padding: 2rem 1.25rem 3rem; }
header { display: flex; flex-wrap: wrap; gap: .5rem 1rem; align-items: center; margin-bottom: 1.25rem; }
h1 { font-size: 1.6rem; margin: 0; }
h2 { font-size: 1.05rem; margin: 0 0 .75rem; }
.quiet { color: var(--quiet); }
header .quiet { flex-basis: 100%; }
.status { padding: .15rem .75rem; border: 1px solid var(--line); border-radius: 99px; }
.status { background: var(--card); }
.status::before { font-weight: 700; margin-right: .4rem; }
.good::before { content: "\\2713"; color: var(--good); }
.bad::before { content: "!"; color: var(--bad); }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(11rem, 1fr)); gap: .75rem; }
.tile, section { background: var(--card); border: 1px solid var(--line); border-radius: 10px; }
.tile { padding: .9rem 1rem; }
.tile b { display: block; font-size: 1.7rem; font-weight: 600; line-height: 1.25; }
section { padding: 1.1rem 1.25rem; margin-top: 1rem; overflow-x: auto; }
section p, section ul { margin: 0; }
section table + p { margin-top: .75rem; }
.pair { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 26rem), 1fr)); gap: 0 1rem; }
table { border-collapse: collapse; width: 100%; }
th { color: var(--quiet); font-weight: 500; font-size: .85em; white-space: nowrap; }
th, td { text-align: left; vertical-align: top; padding: .45rem .9rem .45rem 0; }
th, tr:not(:last-child) td { border-bottom: 1px solid var(--line); }
tbody tr:hover td { background: color-mix(in srgb, var(--bar) 7%, transparent); }
.n { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.name { font-weight: 600; white-space: nowrap; }
.measure { min-width: 8rem; }
.bar { display: block; height: 6px; margin-top: .2rem; min-width: 2px; }
.bar { background: var(--bar); border-radius: 0 4px 4px 0; }
.alert { color: light-dark(#b3261e, #ff8a80); font-weight: 600; }
a { color: light-dark(#1b64be, #6aabf1); }
@media print { body { background: none; } section, .tile { break-inside: avoid; } }
"""


class _Markup(str):
    """A cell that is HTML already. Every other cell is escaped."""

    __slots__ = ()


def page(found: Metrics, traces: str) -> str:
    """`traces` is the trace folder as the page can reach it."""
    parts = [
        "<!doctype html>",
        '<html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width"><title>Run report</title>',
        f"<style>{_STYLE}</style></head><body><main>",
        *_top(found),
        *_tiles(found),
        *_alerts(found),
        "<section><h2>By workflow</h2>",
        _table(
            ("Workflow", "#Requests", "Outcomes", "Median time", "#95% within", "Median cost", "#95% within"),
            _workflows(found),
        ),
        "</section>",
        '<div class="pair"><section><h2>Models</h2>',
        _table(
            ("Model", "Role", "#Calls", "#Failed", "#Tokens in", "#Tokens out", "#Cost"),
            [
                (
                    use.model or "no answer", use.role, use.calls, use.failed,
                    f"{use.input_tokens:,}", f"{use.output_tokens:,}", _usd(use.cost_usd),
                )
                for use in found.models
            ],
        ),
        *([f"<p>No price was given for {escape(', '.join(found.no_price))}.</p>"] if found.no_price else []),
        "</section><section><h2>Calls to the service that failed</h2>",
        _table(("Call", "#Times"), found.failed_calls.items()),
        "</section></div>",
        "<section><h2>Requests</h2>",
        _table(
            (
                "Request", "Workflow", "Action", "Why", "State", "Receipt", "Write",
                "#Questions", "#Drafts", "#Starts", "#Time", "#Cost", "Alerts",
            ),
            [_row(request, traces) for request in found.requests],
        ),
        "</section>",
        "<section><h2>Not measured</h2>",
        '<ul class="quiet">', *(f"<li>{escape(each)}</li>" for each in NOT_MEASURED), "</ul></section>",
        "</main></body></html>",
    ]  # fmt: skip
    return "\n".join(parts) + "\n"


def _top(found: Metrics) -> Iterable[str]:
    flagged = sum(bool(request.alerts) for request in found.requests)
    look = "1 request needs a look" if flagged == 1 else f"{flagged} requests need a look"
    bad = [*([look] if flagged else []), *(["The run needs a look"] if found.asks.too_many else [])]
    yield "<header><h1>Run report</h1>"
    yield from (f'<span class="status bad">{each}</span>' for each in bad)
    if not bad:
        yield '<span class="status good">No alerts</span>'
    for run in found.runs:
        ended = f"to {run.finished:%H:%M:%S} UTC" if run.finished else "UTC, not finished"
        yield f'<span class="quiet">{run.started:%d %B %Y, %H:%M:%S} {ended}</span>'
    yield "</header>"


def _tiles(found: Metrics) -> Iterable[str]:
    first = "none" if found.first_draft_confirmed is None else f"{found.first_draft_confirmed:.0%}"
    declines = ", ".join(f"{number} {_words(reading)}" for reading, number in found.declines.items())
    time, cost = found.seconds.get("all"), found.cost_per_request.get("all")
    landed = sum(number for kind, number in found.writes.items() if kind != "no receipt")
    tiles = (
        ("Requests finished", f"{found.finished} of {found.started}", ""),
        ("Writes", landed, ", ".join(f"{n} {kind}" for kind, n in found.writes.items())),
        ("Questions to employees", found.questions, ""),
        (
            "Model asks",
            found.asks.total,
            f"{found.asks.counted()} needed a fallback or failed" if found.asks.total else "",
        ),
        ("First draft confirmed", first, f"declined: {declines}" if declines else "of requests with a draft"),
        ("Median time", _time(time.median) if time else "unknown", "for one request"),
        (
            "Model cost",
            "unknown" if found.cost_usd is None else f"${found.cost_usd:.2f}",
            f"median {_usd(cost.median)} for one request" if cost and found.cost_usd is not None else "",
        ),
    )
    yield '<div class="tiles">'
    for label, value, note in tiles:
        yield (
            f'<div class="tile"><span class="quiet">{escape(label)}</span><b>{escape(str(value))}</b>'
            f'<span class="quiet">{escape(note)}</span></div>'
        )
    yield "</div>"


def _alerts(found: Metrics) -> Iterable[str]:
    """Those of requests with how many have each, and that of the whole run by itself."""
    alerts = [f"{name}: {number}" for name, number in found.alerts.items()]
    if found.asks.too_many:
        alerts.append(f"Of the whole run: {TOO_MANY}, {found.asks.counted()}")
    if alerts:
        yield "<section><h2>Alerts</h2><ul>"
        yield from (f'<li class="alert">{escape(alert)}</li>' for alert in alerts)
        yield "</ul></section>"


def _workflows(found: Metrics) -> Iterable[Sequence[object]]:
    slowest = max((times.median for times in found.seconds.values()), default=0)
    dearest = max((costs.median for costs in found.cost_per_request.values()), default=0)
    for workflow, actions in found.outcomes.items():
        time, cost = found.seconds.get(workflow), found.cost_per_request.get(workflow)
        yield (
            _Markup(f'<td class="name">{escape(_words(workflow))}</td>'),
            sum(actions.values()),
            ", ".join(f"{number} {_words(action)}" for action, number in actions.items()),
            _bar(time.median, slowest, _time(time.median)) if time else "unknown",
            _time(time.p95) if time else "unknown",
            _bar(cost.median, dearest, _usd(cost.median)) if cost else "unknown",
            _usd(cost.p95 if cost else None),
        )


def _bar(value: float, most: float, text: str) -> _Markup:
    wide = 100 * value / most if most else 0
    return _Markup(
        f'<td class="measure">{escape(text)}<span class="bar" style="width:{wide:.0f}%"></span></td>'
    )


def _row(request: Request, traces: str) -> Sequence[object]:
    link = escape(f"{traces}/{request.task_id}.jsonl")
    return (
        _Markup(f'<td class="name"><a href="{link}">{escape(request.task_id)}</a></td>'),
        _words(request.workflow), _words(request.action), _words(request.reason), _words(request.state),
        request.receipt, request.write, request.questions, request.drafts, request.starts,
        "" if request.seconds is None else _time(request.seconds), _usd(request.cost_usd),
        _Markup(f'<td class="alert">{escape("; ".join(request.alerts))}</td>'),
    )  # fmt: skip


def _words(code: str) -> str:
    """A code of the contracts as a person writes it."""
    named = {"it": "IT", "timesheet": "Timesheet", "travel": "Travel"}
    return named.get(code, code.replace("_", " "))


def _time(seconds: float) -> str:
    return f"{seconds:.1f} s"


def _usd(cost: float | None) -> str:
    return "unknown" if cost is None else f"${cost:.4f}"


def _table(heads: Sequence[str], rows: Iterable[Sequence[object]]) -> str:
    """A head that starts with # is a column of numbers."""
    kinds = [' class="n"' if head.startswith("#") else "" for head in heads]
    lines = [
        "".join(
            cell if isinstance(cell, _Markup) else f"<td{kind}>{escape(str(cell))}</td>"
            for kind, cell in zip(kinds, row, strict=True)
        )
        for row in rows
    ]
    if not lines:
        return '<p class="quiet">None.</p>'
    head = "".join(
        f"<th{kind}>{escape(name.lstrip('#'))}</th>" for kind, name in zip(kinds, heads, strict=True)
    )
    body = "\n".join(f"<tr>{line}</tr>" for line in lines)
    return f"<table><thead><tr>{head}</tr></thead><tbody>\n{body}\n</tbody></table>"
