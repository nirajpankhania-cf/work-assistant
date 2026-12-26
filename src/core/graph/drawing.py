"""The picture of one request's evidence as one HTML file, which loads nothing (D-70)."""

from html import escape
from itertools import pairwise

from core.graph.export import COLUMNS, Box, Picture

_WIDE, _HIGH, _ACROSS, DOWN, _TOP = 320, 64, 380, 76, 40  # a box, the step to the next one, the headings
MAP_STYLE = """
.map { position: relative; font: 13px/1.4 system-ui, sans-serif; --link: light-dark(#9aa1ac, #666c75); }
.map { --edge: light-dark(#d5d8de, #383838); --accent: light-dark(#257de0, #338ced); }
.map svg { position: absolute; inset: 0; overflow: visible; }
.map path { fill: none; stroke: var(--link); stroke-width: 1.5; }
.map h2 { position: absolute; top: 0; margin: 0; font-size: 1rem; }
.box { position: absolute; padding: .4rem .65rem; border: 1px solid var(--edge); border-radius: 8px; }
.box { background: var(--card); overflow: hidden; }
.box b { display: block; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.box span { color: var(--quiet); display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
.box:focus { outline: none; }
.picked .box:not(.on) { opacity: .25; }
.picked path:not(.on) { opacity: .15; }
.box.on { border-color: var(--accent); }
.map path.on { stroke: var(--accent); stroke-width: 2; }
"""
_STYLE = """
:root {
  color-scheme: light dark;
  --page: light-dark(#f5f6f8, #101010); --card: light-dark(#ffffff, #191919);
  --ink: light-dark(#191919, #efefef); --quiet: light-dark(#666666, #9c9c9c);
}
* { box-sizing: border-box; }
body { font: 13px/1.4 system-ui, sans-serif; background: var(--page); color: var(--ink); margin: 2rem; }
h1 { font-size: 1.5rem; margin: 0; }
p { margin: .3rem 0 1.25rem; color: var(--quiet); }
"""
# Pointing at a box marks everything that led to it and everything it led to.
MAP_SCRIPT = """
for (const map of document.querySelectorAll(".map")) {
  const boxes = [...map.querySelectorAll(".box")], paths = [...map.querySelectorAll("path")];
  function follow(start, from, to) {
    const seen = new Set([start]), waiting = [start];
    while (waiting.length) {
      const at = waiting.pop();
      for (const path of paths) if (path.dataset[from] === at) {
        path.classList.add("on");
        if (!seen.has(path.dataset[to])) { seen.add(path.dataset[to]); waiting.push(path.dataset[to]); }
      }
    }
    return seen;
  }
  function clear() {
    map.classList.remove("picked");
    for (const each of [...boxes, ...paths]) each.classList.remove("on");
  }
  function pick(box) {
    clear();
    map.classList.add("picked");
    const on = new Set([...follow(box.dataset.at, "from", "to"), ...follow(box.dataset.at, "to", "from")]);
    for (const each of boxes) each.classList.toggle("on", on.has(each.dataset.at));
  }
  for (const box of boxes) {
    box.addEventListener("mouseenter", () => pick(box));
    box.addEventListener("focus", () => pick(box));
    box.addEventListener("mouseleave", clear);
    box.addEventListener("blur", clear);
  }
}
"""


def drawing(found: Picture) -> str:
    parts = [
        "<!doctype html>",
        f'<html lang="en"><head><meta charset="utf-8"><title>Evidence for {escape(found.task_id)}</title>',
        f"<style>{_STYLE}{MAP_STYLE}</style></head><body>",
        f"<h1>Evidence for {escape(found.task_id)}</h1>",
        f"<p>The employee asked: {escape(found.asked)}</p>",
        figure(found),
        f"<script>{MAP_SCRIPT}</script>",
        "</body></html>",
    ]
    return "\n".join(parts) + "\n"


def figure(found: Picture) -> str:
    """The boxes and the lines, for a page that has MAP_STYLE, MAP_SCRIPT and the four colours of `_STYLE`."""
    places = _places(found)
    at = {box.id: number for number, box in enumerate(found.boxes)}
    columns = [column for column in range(len(COLUMNS)) if any(box.column == column for box in found.boxes)]
    left = {column: place * _ACROSS for place, column in enumerate(columns)}
    wide = max(len(columns) - 1, 0) * _ACROSS + _WIDE
    high = max(places.values(), default=0) + _HIGH
    parts = [
        f'<div class="map" style="width:{wide}px;height:{high:.0f}px">',
        f'<svg width="{wide}" height="{high:.0f}" aria-hidden="true">',
    ]
    column_of = {box.id: box.column for box in found.boxes}
    for link in found.links:
        x1, y1 = left[column_of[link.src]], places[link.src] + _HIGH / 2
        x2, y2 = left[column_of[link.dst]], places[link.dst] + _HIGH / 2
        same = x1 == x2  # two records: the line leaves and comes back on the left
        x1, bend1 = (x1, x1 - 40) if same else (x1 + _WIDE, x1 + _WIDE + 40)
        bend2 = x2 - 40
        parts.append(
            f'<path data-from="{at[link.src]}" data-to="{at[link.dst]}" '
            f'd="M{x1} {y1:.0f} C{bend1} {y1:.0f} {bend2} {y2:.0f} {x2} {y2:.0f}"/>'
        )
    parts.append("</svg>")
    parts += [f'<h2 style="left:{left[column]}px">{COLUMNS[column]}</h2>' for column in columns]
    parts += [_card(box, at[box.id], left[box.column], places[box.id]) for box in found.boxes]
    parts.append("</div>")
    return "\n".join(parts)


def _card(box: Box, at: int, left: int, top: float) -> str:
    head, text = escape(box.head), escape(box.text)
    return (
        f'<div class="box" tabindex="0" data-at="{at}" title="{head}: {text}" '
        f'style="left:{left}px;top:{top:.0f}px;width:{_WIDE}px;height:{_HIGH}px"><b>{head}</b><span>{text}</span></div>'
    )


def _places(found: Picture) -> dict[str, float]:
    """The top of each box. The middle column is stacked in order, and each other box goes as near as it
    can to the boxes it is joined to."""
    columns = [[box for box in found.boxes if box.column == column] for column in range(len(COLUMNS))]
    order = [1, 2, 0]
    places: dict[str, float] = {}
    for column in order:
        boxes = columns[column]
        wanted = {box.id: _middle(box.id, found, places) for box in boxes}
        follows = {box_id: (box_id, "") for box_id in wanted}
        for link in found.links:  # a record that leads only to another record goes with it
            if link.src in wanted and wanted.get(link.dst, 0.0) is None:
                wanted[link.dst], follows[link.dst] = wanted[link.src], (link.src, link.dst)
        last = max((place for place in wanted.values() if place is not None), default=0.0)
        tops = {box.id: last + DOWN if (place := wanted[box.id]) is None else place for box in boxes}
        ranked = sorted(boxes, key=lambda box: (tops[box.id], follows[box.id]))
        if not places:  # nothing to be near yet: by day, as the heading gives it
            ranked = sorted(
                boxes, key=lambda box: (box.head.startswith("Decision"), box.head.split(",")[0], box.id)
            )
            tops = {box.id: float(_TOP + place * DOWN) for place, box in enumerate(ranked)}
        if ranked:
            places[ranked[0].id] = max(tops[ranked[0].id], float(_TOP))
        for above, box in pairwise(ranked):
            places[box.id] = max(tops[box.id], places[above.id] + DOWN)
    return places


def _middle(box_id: str, found: Picture, places: dict[str, float]) -> float | None:
    near = [places[link.dst] for link in found.links if link.src == box_id and link.dst in places]
    near += [places[link.src] for link in found.links if link.dst == box_id and link.src in places]
    return sum(near) / len(near) if near else None
