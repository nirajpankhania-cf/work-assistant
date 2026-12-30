"""The page on which a person watches one request at a time. It needs no server and loads nothing.

Left the list, in the middle what the employee sees, on the right what the assistant was doing. Both columns
carry the number of the moment that reveals them. With no script, everything is simply shown.
"""

from collections.abc import Iterable, Iterator, Sequence
from html import escape
from urllib.parse import quote

from core.graph.drawing import drawing
from core.report.draft_table import Draft
from core.report.kept import Kept, words
from core.report.moments import Moment, Said, moments_of
from core.report.ops import Line

_NOT_REPLAYED = "<p>This request was started more than once, so its steps are not replayed.</p>"
_WORKFLOWS = {"timesheet": "Timesheet", "travel": "Travel", "it": "IT access", "": "Other"}
_BY = {"model": "AI model", "system": "company system", "check": "safety check", "": ""}
_RUNGS = {1: "asked again", 2: "asked again", 3: "another model asked", 4: "fixed rule", 5: "safe way"}
# The browser is told to load nothing, whatever the text of a request holds.
_ALLOWED = "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; frame-src 'self'"
_STYLE = """
:root {
  color-scheme: light;
  --page: #eef1f5; --card: #ffffff; --ink: #10151d; --quiet: #4a5361; --line: #cfd6df;
  --accent: #0a4fb0; --soft: #e6eefa; --good: #0b6b3a;
}
* { box-sizing: border-box; }
[hidden] { display: none !important; }
body { font: 18px/1.4 system-ui, sans-serif; background: var(--page); color: var(--ink); margin: 0; }
h1, h2, h3, p, ol, ul { margin: 0; padding: 0; }
ol, ul { list-style: none; }
a { color: inherit; text-decoration: none; }
nav { padding: 1rem .75rem; }
h1 { font-size: 1.15rem; padding: 0 .5rem .5rem; }
nav h2 { font-size: .95rem; color: var(--quiet); padding: .6rem .5rem .3rem; }
nav a { display: block; padding: .4rem .6rem; border-radius: 8px; border-left: 4px solid transparent; }
nav a b { display: block; font-size: 1rem; }
nav a span { font-size: .85rem; line-height: 1.3; color: var(--quiet); }
nav a span { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
nav a:hover { background: var(--card); }
nav a[aria-current] { background: var(--card); border-color: var(--accent); }
article { position: relative; padding: 1rem; border-top: 4px solid var(--line); }
.top { display: flex; align-items: center; gap: .6rem; margin-bottom: .8rem; }
.top div { flex: 1; min-width: 0; }
.top h2 { font-size: 1.45rem; line-height: 1.2; }
.top p { color: var(--quiet); font-size: 1rem; }
button { font: inherit; font-weight: 600; padding: .5rem 1rem; border-radius: 10px; cursor: pointer; }
button { border: 2px solid var(--accent); background: var(--card); color: var(--accent); }
button.play { background: var(--accent); color: #fff; min-width: 6.2rem; }
button:disabled { opacity: .4; cursor: default; }
:focus-visible { outline: 3px solid #f0a000; outline-offset: 2px; }
.columns { display: grid; grid-template-columns: minmax(0, 1.12fr) minmax(0, 1fr); gap: .9rem; }
.columns section { background: var(--card); border: 1px solid var(--line); border-radius: 14px; }
.columns section > p { padding: .9rem 1rem; font-size: 1.15rem; }
.columns h3 { font-size: 1.05rem; padding: .6rem 1rem; border-bottom: 1px solid var(--line); }
.chat, .steps { padding: .9rem 1rem; }
.chat li { max-width: 88%; width: fit-content; margin-bottom: .7rem; padding: .6rem .95rem; }
.chat li { border-radius: 16px; background: #e9edf2; font-size: 1.15rem; overflow-wrap: anywhere; }
.chat .employee { margin-left: auto; background: var(--accent); color: #fff; }
.chat .note { margin-inline: auto; background: none; border: 1px dashed #8a94a3; font-size: 1.05rem; }
.chat .wide { max-width: 100%; width: 100%; }
.chat small { display: block; font-size: .85rem; font-weight: 600; opacity: .85; }
table { border-collapse: collapse; width: 100%; margin-top: .4rem; background: var(--card); }
.chat table { font-size: 1rem; border-radius: 8px; overflow-wrap: normal; }
.chat td { white-space: nowrap; }
th, td { text-align: left; padding: .3rem .5rem; border-bottom: 1px solid var(--line); vertical-align: top; }
thead th { color: var(--quiet); font-weight: 600; }
.grid td, .grid th:not(:first-child) { text-align: right; font-variant-numeric: tabular-nums; }
.grid tr:last-child > * { font-weight: 700; border-bottom: 0; }
.steps li { padding: .1rem 0 .85rem 1.1rem; border-left: 3px solid var(--line); position: relative; }
.steps li::before { content: ""; position: absolute; left: -8px; top: .45rem; width: 13px; height: 13px; }
.steps li::before { border-radius: 50%; background: #7d8897; }
.steps b { display: block; font-size: 1.15rem; line-height: 1.3; }
.steps span { display: block; font-size: 1rem; }
.steps b, .steps span { overflow-wrap: anywhere; }
.steps small { font-size: .9rem; color: var(--quiet); }
.steps .now { border-color: var(--accent); }
.steps .now::before { background: var(--accent); box-shadow: 0 0 0 5px var(--soft); }
.steps .now b { color: var(--accent); }
summary { cursor: pointer; padding: .5rem .8rem; font-weight: 600; color: var(--accent); width: fit-content; }
.panel { background: var(--card); border: 1px solid var(--line); border-radius: 14px; overflow: auto; }
.panel table { font-size: .95rem; margin: 0; }
.panel p { padding: .6rem 1rem; color: var(--quiet); }
.panel td, .panel th { padding-inline: 1rem; }
.panel td:last-child, .panel th:last-child { text-align: right; white-space: nowrap; }
iframe { display: block; width: 100%; height: 75vh; border: 0; }
html:not(.js) .controls { display: none; }
.js body { display: grid; grid-template-columns: 15rem minmax(0, 1fr); height: 100vh; overflow: hidden; }
.js nav { overflow-y: auto; }
.js article { display: grid; grid-template-rows: 4rem minmax(0, 1fr) 2.6rem; height: 100vh; }
.js article { border: 0; padding: .7rem 1rem .4rem 0; }
.js .top { margin: 0; }
.js .columns section { display: flex; flex-direction: column; min-height: 0; }
.js .chat, .js .steps { overflow-y: auto; flex: 1; }
.js .more { display: flex; gap: .5rem; }
.js .panel { position: absolute; inset: 4.8rem 1rem 3.1rem 0; box-shadow: 0 6px 30px #0003; }
.js iframe { height: 100%; }
@media (prefers-reduced-motion: no-preference) {
  .js .now, .js .chat li { animation: come .35s ease-out; }
  @keyframes come { from { transform: translateY(10px); } }
}
"""
# One moment after the other. The pause depends on how much there is to read, not on the recorded time.
_SCRIPT = """
document.documentElement.classList.add("js");
const requests = [...document.querySelectorAll("article")];
let shown = requests[0], at = 0, timer = 0;
const last = () => shown.querySelectorAll(".steps li").length - 1;
const button = name => shown.querySelector("." + name);
const replayed = () => button("play") !== null;
function show() {
  for (const each of shown.querySelectorAll("[data-at]")) {
    each.hidden = Number(each.dataset.at) > at;
    each.classList.toggle("now", each.parentElement.className === "steps" && Number(each.dataset.at) === at);
  }
  for (const each of shown.querySelectorAll(".chat, .steps")) each.scrollTop = each.scrollHeight;
  if (!replayed()) return;
  button("next").disabled = button("play").disabled = at >= last();
  button("again").disabled = at === 0;
}
function stop() {
  clearTimeout(timer);
  timer = 0;
  if (replayed()) button("play").textContent = "Play";
}
function next() {
  if (at < last()) at += 1;
  show();
}
function wait() {
  if (at >= last()) return stop();
  const toRead = [...shown.querySelectorAll(`[data-at="${at}"]`)].map(each => each.innerText).join("");
  timer = setTimeout(() => { next(); wait(); }, Math.min(1300 + toRead.length * 22, 6000));
}
function play() {
  if (timer) return stop();
  button("play").textContent = "Pause";
  timer = setTimeout(() => { next(); wait(); }, 500);
}
function again() { stop(); at = 0; show(); }
function open() {
  const wanted = decodeURIComponent(location.hash.slice(1));
  if (shown) stop();
  shown = requests.find(each => each.id === wanted) || requests[0];
  for (const each of requests) each.hidden = each !== shown;
  for (const each of document.querySelectorAll("nav a")) {
    if (decodeURIComponent(each.hash.slice(1)) === shown.id) {
      each.setAttribute("aria-current", "true");
      each.scrollIntoView({ block: "nearest" });
    } else each.removeAttribute("aria-current");
  }
  at = 0;
  show();
}
if (requests.length) {
  for (const each of requests.filter(each => each.querySelector(".play"))) {
    each.querySelector(".play").addEventListener("click", play);
    each.querySelector(".next").addEventListener("click", () => { stop(); next(); });
    each.querySelector(".again").addEventListener("click", again);
  }
  addEventListener("hashchange", open);
  addEventListener("keydown", event => {
    if (event.key === "ArrowRight") { stop(); next(); }
    if (event.key === "ArrowLeft") { stop(); at = Math.max(0, at - 1); show(); }
  });
  open();
}
"""


def page(requests: Sequence[Kept]) -> str:
    """The requests in the order given, listed by workflow."""
    groups = {name: [each for each in requests if _workflow(each) == key] for key, name in _WORKFLOWS.items()}
    ordered = [(name, group) for name, group in groups.items() if group]
    parts = [
        "<!doctype html>",
        '<html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width">',
        f'<meta http-equiv="Content-Security-Policy" content="{_ALLOWED}">',
        f"<title>One request at a time</title><style>{_STYLE}</style></head><body>",
        "<nav><h1>My Work Assistant</h1>",
        *(line for name, group in ordered for line in _listed(name, group)),
        "</nav><main>",
        *(line for _, group in ordered for each in group for line in _request(each)),
        f"</main><script>{_SCRIPT}</script></body></html>",
    ]
    return "\n".join(parts) + "\n"


def _workflow(kept: Kept) -> str:
    if kept.outcome is not None:
        return kept.outcome.workflow
    intent = kept.prop(f"{kept.task_id}:frame", "intent")
    named = str(intent.get("workflow")) if isinstance(intent, dict) else ""
    return named if named in _WORKFLOWS else ""


def _listed(name: str, group: Iterable[Kept]) -> Iterator[str]:
    yield f"<h2>{escape(name)}</h2><ul>"
    for each in group:
        asked = escape(str(each.prop(each.task_id, "utterance") or ""))
        yield (
            f'<li><a href="#{quote(each.task_id)}" title="{escape(each.task_id)}">'
            f"<b>{escape(each.who)}</b><span>{asked}</span></a></li>"
        )
    yield "</ul>"


def _request(kept: Kept) -> Iterator[str]:
    moments, once = moments_of(kept), kept.started_once
    if kept.outcome is None:
        moments = (*moments, Moment("The record of this request stops here."))
    # A process that was killed left no time for the whole request.
    whole = next((line.ms for line in kept.lines if line.kind == "task"), None) if once else None
    real = "" if whole is None else f"In real life this took {_long(whole)}. Playback is slower."
    yield f'<article id="{escape(kept.task_id)}"><div class="top">'
    yield f"<div><h2>{escape(kept.who)}</h2><p>{real}</p></div>"
    if once:
        yield '<div class="controls" style="flex:none"><button class="again">Start again</button>'
        yield '<button class="play">Play</button> <button class="next">Next</button></div>'
    yield '</div><div class="columns"><section><h3>What the employee sees</h3><ol class="chat">'
    yield from (_turn(said, at if once else 0) for at, moment in enumerate(moments) for said in moment.said)
    yield "</ol></section><section><h3>What it's doing</h3>"
    steps = "\n".join(_step(moment, at) for at, moment in enumerate(moments))
    yield f'<ol class="steps">{steps}\n</ol>' if once else _NOT_REPLAYED
    yield '</section></div><div class="more">'
    yield from _details(kept)
    yield from _evidence(kept)
    yield "</div></article>"


def _turn(said: Said, at: int) -> str:
    who = {"employee": "Employee", "assistant": "Assistant", "note": ""}[said.who]
    name = f"<small>{who}</small>" if who else ""
    wide = " wide" if said.draft else ""
    draft = _draft(said.draft) if said.draft else ""
    return f'<li class="{said.who}{wide}" data-at="{at}">{name}{escape(said.text)}{draft}</li>'


def _draft(draft: Draft) -> str:
    head = "".join(f"<th>{escape(each)}</th>" for each in draft.head)
    rows = "".join(
        f"<tr><th>{escape(first)}</th>{''.join(f'<td>{escape(each)}</td>' for each in rest)}</tr>"
        for first, *rest in draft.lines
    )
    if not head:
        return f"<table><tbody>{rows}</tbody></table>"
    return f'<table class="grid"><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table>'


def _step(moment: Moment, at: int) -> str:
    more = "".join(f"<span>{escape(each)}</span>" for each in moment.more)
    small = ", ".join(
        each for each in (_BY[moment.by], "" if moment.ms is None else _long(moment.ms)) if each
    )
    note = f"<small>{small}</small>" if small else ""
    return f'<li data-at="{at}"><b>{escape(moment.says)}</b>{more}{note}</li>'


def _long(ms: int) -> str:
    return "under 0.1 s" if ms < 100 else f"{ms / 1000:.1f} s"


# ---------- behind a control ----------
def _details(kept: Kept) -> Iterator[str]:
    """The trace as it is, line by line. Only these columns, so nothing a model wrote can come along."""
    if not kept.lines:
        return
    yield f'<details name="{escape(kept.task_id)}"><summary>Show details</summary><div class="panel">'
    yield f"<p>Request {escape(kept.task_id)}. Every call that was recorded, in order.</p><table><thead><tr>"
    yield "".join(f"<th>{head}</th>" for head in ("Kind", "Name", "By", "Result", "Tokens", "Time"))
    yield "</tr></thead><tbody>"
    for line in kept.lines:
        cells = "".join(f"<td>{escape(each)}</td>" for each in _trail(line))
        yield f"<tr>{cells}</tr>"
    yield "</tbody></table></div></details>"


def _trail(line: Line) -> tuple[str, ...]:
    kinds = {"http": "call", "node": "step", "task": "request"}
    read, wrote = (line.number(f"llm.token_count.{each}") for each in ("prompt", "completion"))
    result = [
        line.text("http.response.status_code"),
        words(line.text("assistant.error_kind")),
        {"True": "passed", "False": "did not pass"}.get(line.text("assistant.passed"), ""),
        words(line.text("assistant.rule")),
        _RUNGS.get(line.number("assistant.rung"), ""),
        *(words(event.name) for event in line.events),
    ]
    return (
        kinds.get(line.kind, line.kind),
        f"{line.text('http.request.method')} {line.name}".strip(),
        line.text("llm.model_name") or line.text("assistant.x_client"),
        ", ".join(each for each in result if each),
        f"{read:,} in, {wrote:,} out" if read or wrote else "",
        f"{line.ms:,} ms",
    )


def _evidence(kept: Kept) -> Iterator[str]:
    """The drawing of `assistant graph`, as a page inside this one, so that neither changes the other."""
    found = kept.picture()
    if found is None:
        return
    # Its three columns are 1170 px wide. At 1280 the panel has less.
    fits = "@media (max-width: 1202px) { body { margin: 1rem; zoom: .83; } }"
    light = f"<style>:root {{ color-scheme: light; }} {fits}</style></head>"
    inside = escape(drawing(found).replace("</head>", light, 1))
    yield f'<details name="{escape(kept.task_id)}"><summary>Show the evidence</summary><div class="panel">'
    yield f'<iframe title="The evidence" loading="lazy" sandbox="allow-scripts" srcdoc="{inside}"></iframe>'
    yield "</div></details>"
