"""Each request of a run on one screen, as one HTML file. It needs no server and loads nothing (D-71)."""

from collections.abc import Iterable, Sequence
from html import escape
from itertools import groupby

from core.contracts import Shape, TimesheetDraft
from core.graph.drawing import MAP_SCRIPT, MAP_STYLE, figure
from core.graph.export import hours
from core.report.ops import Line
from core.report.page import STYLE, Markup, table, took, words
from core.report.story import Shown, Story

STEPS = {
    "frame": "Read the request",
    "gather": "Gathered the records",
    "specialist": "Worked out the answer",
    "ask": "Asked the employee",
    "route": "Decided what to do",
    "preflight": "Checked the draft",
    "confirm": "Showed the draft to the employee",
    "submit": "Sent what was confirmed",
    "report": "Wrote the outcome",
}
_STYLE = """
body { display: grid; grid-template-columns: 14rem minmax(0, 1fr); min-height: 100vh; }
nav { border-right: 1px solid var(--line); background: var(--card); padding: 1.25rem .75rem; }
nav { position: sticky; top: 0; height: 100vh; overflow-y: auto; }
nav h2 { margin: 1.1rem .6rem .3rem; font-size: .85rem; color: var(--quiet); font-weight: 500; }
nav a { display: flex; justify-content: space-between; gap: .5rem; padding: .3rem .6rem; border-radius: 6px; }
nav a { color: var(--ink); text-decoration: none; }
nav a:hover { background: color-mix(in srgb, var(--bar) 9%, transparent); }
nav a.here { background: color-mix(in srgb, var(--bar) 18%, transparent); }
nav a span { color: var(--quiet); }
main { margin: 0; max-width: none; padding: 1.5rem 1.75rem 3rem; }
article { scroll-margin-top: 100vh; }
article header { margin: 0; }
.js article:not(.here) { display: none; }
blockquote { margin: .75rem 0 0; font-size: 1.1rem; }
dl { display: grid; grid-template-columns: max-content 1fr; gap: .4rem 1rem; margin: 0; }
dt { color: var(--quiet); }
dd { margin: 0; }
section h3 { font-size: .95rem; margin: 0 0 .5rem; }
section p + table, section table + dl { margin-top: .75rem; }
td.call { padding-left: 1.5rem; color: var(--quiet); }
.figure { padding: .5rem 0 .5rem 2.25rem; }
@media (max-width: 50rem) { body { display: block; } nav { position: static; height: auto; } }
"""
# With no script, every request is shown, one below the other.
_SCRIPT = """
document.body.classList.add("js");
function show() {
  const wanted = document.getElementById(location.hash.slice(1)) ?? document.querySelector("article");
  if (!wanted) return;
  for (const each of document.querySelectorAll("article")) each.classList.toggle("here", each === wanted);
  for (const link of document.querySelectorAll("nav a")) {
    link.classList.toggle("here", link.hash === "#" + wanted.id);
  }
  scrollTo(0, 0);
}
addEventListener("hashchange", show);
show();
"""


def viewer(stories: Sequence[Story]) -> str:
    parts = [
        "<!doctype html>",
        '<html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width"><title>Run viewer</title>',
        f"<style>{STYLE}{MAP_STYLE}{_STYLE}</style></head><body>",
        "<nav><h1>Requests</h1>",
        *_links(stories),
        "</nav><main>",
        *(["<p>No request was started in this run.</p>"] if not stories else []),
        *(line for story in stories for line in _article(story)),
        "</main>",
        f"<script>{MAP_SCRIPT}{_SCRIPT}</script>",
        "</body></html>",
    ]
    return "\n".join(parts) + "\n"


def _links(stories: Sequence[Story]) -> Iterable[str]:
    for workflow in dict.fromkeys(sorted(story.request.workflow for story in stories)):
        yield f"<h2>{escape(words(workflow) or 'No outcome')}</h2>"
        for request in (story.request for story in stories if story.request.workflow == workflow):
            task, action = escape(request.task_id), escape(words(request.action))
            yield f'<a href="#{task}">{task}<span>{action}</span></a>'


def _article(story: Story) -> Iterable[str]:
    request = story.request
    look = "bad" if request.alerts else "good"
    status = "; ".join(request.alerts) or "No alerts"
    yield f'<article id="{escape(request.task_id)}">'
    yield f"<header><h1>{escape(request.task_id)}</h1>"
    yield f'<span class="status {look}">{escape(status)}</span></header>'
    if story.asked:
        yield f"<blockquote>{escape(story.asked)}</blockquote>"
    yield '<div class="pair"><section><h2>Outcome</h2>'
    yield _pairs(
        ("Action", words(request.action) or "none: the request is not finished"),
        ("Why", words(request.reason)),
        ("Message to the employee", story.message),
        ("Time", "" if request.seconds is None else took(request.seconds)),
    )
    yield "</section><section><h2>Receipt</h2>"
    yield _receipt(story)
    yield "</section></div>"
    yield "<section><h2>Questions to the employee</h2>"
    yield table(("About", "Answer"), [(each.about, each.answer) for each in story.questions])
    if story.untold:
        yield f'<p class="quiet">{story.untold} more, with no record of what it was about.</p>'
    if story.questions:
        yield '<p class="quiet">The wording of a question is not saved.</p>'
    yield "</section><section><h2>Draft for the employee</h2>"
    yield from (line for shown in story.drafts for line in _draft(shown))
    if not story.drafts:
        yield '<p class="quiet">None.</p>'
    yield "</section><section><h2>Evidence</h2>"
    if story.picture and story.picture.boxes:
        yield '<p class="quiet">Point at a box to see what led to it.</p>'
        yield f'<div class="figure">{figure(story.picture)}</div>'
    else:
        yield '<p class="quiet">There is no saved evidence for this request.</p>'
    yield "</section><section><h2>Audit trail</h2>"
    yield table(("Step", "By", "Result", "#Time"), _trail(story.trail))
    yield "</section></article>"


def _pairs(*pairs: tuple[str, str]) -> str:
    shown = (f"<dt>{escape(name)}</dt><dd>{escape(value)}</dd>" for name, value in pairs if value)
    return f"<dl>{''.join(shown)}</dl>"


def _receipt(story: Story) -> str:
    receipt = story.receipt
    if receipt is None or receipt.record_id is None:
        sent = story.request.write == "no receipt"
        return f'<p class="quiet">{"Sent, with no receipt." if sent else "Nothing was written."}</p>'
    how = "The reply was lost, and a lookup found the record" if receipt.status == "recovered" else ""
    return _pairs(
        ("Record", receipt.record_id), ("State in the system", words(receipt.state or "")), ("Note", how)
    )


def _draft(shown: Shown) -> Iterable[str]:
    yield f"<h3>Draft {shown.draft.draft_attempt}. {escape(shown.reply)}</h3>"
    yield table(*draft_rows(shown.draft.material))
    extras = shown.draft.write_extras.model_dump(mode="json", exclude={"kind"})
    if extras:
        yield _pairs(*((words(name), str(value)) for name, value in extras.items()))


def draft_rows(draft: Shape) -> tuple[tuple[str, ...], list[tuple[str, ...]]]:
    """The heads and the rows. A timesheet has a row for each code and a column for each day."""
    if not isinstance(draft, TimesheetDraft):
        values = draft.model_dump(mode="json", exclude={"workflow"}).items()
        return ("Field", "Value"), [(words(name), str(value)) for name, value in values if value != ""]
    days = sorted({entry.day for entry in draft.entries})
    codes = sorted({entry.code for entry in draft.entries})
    heads = ("Code", *(f"#{day:%a %d}" for day in days), "#Total")

    def row(name: str, wanted: Sequence[str]) -> tuple[str, ...]:
        by_day = [
            sum(entry.minutes for entry in draft.entries if entry.day == day and entry.code in wanted)
            for day in days
        ]
        return (name, *(hours(minutes) if minutes else "" for minutes in by_day), hours(sum(by_day)))

    return heads, [*(row(code, [code]) for code in codes), row("Total", codes)]


def _trail(trail: Sequence[Line]) -> Iterable[Sequence[object]]:
    """A row for each step and, below it, its calls. The same call made again and again is one row."""
    for (kind, name, by, result), group in groupby(filter(_did_something, trail), key=_told):
        lines = list(group)
        times = f", {len(lines)} times" if len(lines) > 1 else ""
        look = "name" if kind == "node" else "call"
        ms = sum(line.ms for line in lines)
        cell = Markup(f'<td class="{look}">{escape(name)}{times}</td>')
        yield cell, by, result, took(ms / 1000) if ms >= 1000 else f"{ms} ms"


def _did_something(line: Line) -> bool:
    """The steps that do nothing yet are left out, unless one of them failed."""
    return line.kind != "task" and (line.kind != "node" or line.name in STEPS or line.failed)


def _told(line: Line) -> tuple[str, str, str, str]:
    """The kind of the line, what was done, by whom, and the result."""
    failed = line.text("assistant.error_kind")
    if line.kind == "node":
        before, after = line.text("assistant.route_before"), line.text("assistant.route_after")
        changed = f"changed from {words(before)} to {words(after)}" if before else ""
        return line.kind, STEPS.get(line.name, line.name), "", failed or changed
    if line.kind == "model":
        tokens = line.number("llm.token_count.prompt") + line.number("llm.token_count.completion")
        by = line.text("llm.model_name") or "no answer"
        return line.kind, f"Model call {line.name}", by, failed or f"{tokens:,} tokens"
    call = f"{line.text('http.request.method')} {line.text('http.route') or line.name}"
    return line.kind, call, line.text("assistant.x_client"), failed or line.text("http.response.status_code")
