"""The picture of one request's evidence: which records led to each part of the draft."""

import re
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from core.graph.drawing import DOWN, _places, drawing
from core.graph.export import Picture, UnknownTask, picture
from core.graph.sqlite_store import SqliteGraphStore, saved_graph, saved_order
from core.ports.graph_store import Edge, Node

TASK, EMPLOYEE = "T-1", "E-9"
MONDAY = date(2031, 3, 3).isoformat()
SAID = "3h Alpha work"


def _timesheet(folder: Path, **facts: Any) -> Path:
    """A graph as a run leaves it: one note, one calendar entry that agrees, one that was answered."""
    path = folder / "graph.sqlite"
    store = SqliteGraphStore(path)
    store.put_reference(Node(id="POL-1", type="Policy", props={"title": "Time policy"}))
    graph = store.task(TASK, EMPLOYEE)
    entries: list[Any] = [{"day": MONDAY, "code": "ALP-1", "minutes": 180}]
    result: dict[str, Any] = {"entries": entries, "open_items": [], **facts}
    for node in (
        Node(id=TASK, type="Task", props={"utterance": "Fill in <my> week"}),
        Node(id=f"{TASK}:frame", type="RequestFrame", props={"intent": {"workflow": "timesheet"}}),
        Node(id="NT-1", type="Note", props={"author_role": "employee", "day": MONDAY, "text": SAID}),
        Node(id="AN-1", type="Answer", props={"author_role": "employee", "text": "I was not there"}),
        Node(id="EV-1", type="CalendarEvent", props={"day": MONDAY, "title": "Alpha call", "private": False}),
        Node(id="EV-2", type="CalendarEvent", props={"day": MONDAY, "title": "Hold", "private": False}),
        Node(id="EV-3", type="CalendarEvent", props={"day": MONDAY, "title": None, "private": True}),
        Node(id="claim:1", type="WorkClaim", props={"day": MONDAY, "minutes": 180, "span": {"quote": SAID}}),
        Node(id="session:claim:1", type="Session", props={"day": MONDAY, "minutes": 180, "code": "ALP-1"}),
        Node(id="counted:claim:1", type="Decision", props={"claim": "Counted once"}),
        Node(id="answered:EV-2", type="Decision", props={"claim": "Not work"}),
        Node(id="week:policies", type="Decision", props={"claim": "These policies apply"}),
        Node(id=f"{TASK}:proposal", type="Proposal", props={"facts": result, "decisions": [], "draft": None}),
    ):
        graph.put_node(node)
    for src, kind, dst in (
        ("NT-1", "STATES", "claim:1"),
        ("counted:claim:1", "SUPPORTED_BY", "NT-1"),
        ("EV-1", "CORROBORATES", "session:claim:1"),
        ("AN-1", "SETTLES", "EV-2"),
        ("answered:EV-2", "SUPPORTED_BY", "AN-1"),
        ("week:policies", "SUPPORTED_BY", "POL-1"),
    ):
        graph.put_edge(Edge.model_validate({"src": src, "type": kind, "dst": dst}))
    store.close()
    return path


def _picture(path: Path) -> Picture:
    return picture(TASK, *saved_graph(path, TASK))


def _links(found: Picture) -> set[tuple[str, str]]:
    return {(link.src, link.dst) for link in found.links}


# ---------- the order it was saved in ----------
def test_saved_order_gives_the_records_as_they_were_first_saved(tmp_path: Path) -> None:
    path = _timesheet(tmp_path)

    order = saved_order(path, TASK)

    assert order[:4] == (TASK, f"{TASK}:frame", "NT-1", "AN-1")


def test_saved_order_leaves_out_the_shared_records(tmp_path: Path) -> None:
    assert "POL-1" not in saved_order(_timesheet(tmp_path), TASK)


# ---------- what is drawn ----------
def test_line_of_the_timesheet_leads_back_to_the_note_it_came_from(tmp_path: Path) -> None:
    line = f"{MONDAY} ALP-1"

    links = _links(_picture(_timesheet(tmp_path)))

    assert {("NT-1", "claim:1"), ("claim:1", line)} <= links


def test_calendar_entry_that_agrees_leads_to_the_same_work(tmp_path: Path) -> None:
    assert ("EV-1", "claim:1") in _links(_picture(_timesheet(tmp_path)))


def test_answer_leads_to_the_entry_it_is_about_and_to_what_was_decided(tmp_path: Path) -> None:
    assert {("AN-1", "EV-2"), ("AN-1", "answered:EV-2")} <= _links(_picture(_timesheet(tmp_path)))


def test_work_is_one_box_with_its_time_and_its_code(tmp_path: Path) -> None:
    boxes = _picture(_timesheet(tmp_path)).boxes

    assert [(box.head, box.text) for box in boxes if "claim:1" in box.id] == [
        (f"Work {MONDAY}, 3 h on ALP-1", SAID)
    ]


def test_record_that_led_to_nothing_is_left_out(tmp_path: Path) -> None:
    assert "EV-3" not in {box.id for box in _picture(_timesheet(tmp_path)).boxes}


def test_entry_that_is_still_open_is_drawn_and_says_so(tmp_path: Path) -> None:
    found = _picture(_timesheet(tmp_path, open_items=["EV-3"]))

    assert ("EV-3", "open EV-3") in _links(found)
    assert [box.text for box in found.boxes if box.id in ("EV-3", "open EV-3")] == [
        "a private entry",
        "not settled",
    ]


def test_every_link_joins_two_boxes_that_are_drawn(tmp_path: Path) -> None:
    found = _picture(_timesheet(tmp_path, open_items=["EV-3"]))

    ends = {end for link in found.links for end in (link.src, link.dst)}
    assert ends <= {box.id for box in found.boxes}


def test_request_that_is_no_timesheet_leads_from_its_records_to_the_draft(tmp_path: Path) -> None:
    store = SqliteGraphStore(tmp_path / "graph.sqlite")
    store.put_reference(Node(id="RES-1", type="Resource", props={"name": "Shared drive"}))
    graph = store.task(TASK, EMPLOYEE)
    draft: dict[str, Any] = {"workflow": "it", "resource_id": "RES-1", "access_level": "read"}
    graph.put_node(Node(id=TASK, type="Task", props={"utterance": "I need access"}))
    graph.put_node(Node(id="T-1:records", type="Decision", props={"claim": "These records decide"}))
    proposal: dict[str, Any] = {"facts": {}, "decisions": ["T-1:records"], "draft": draft}
    graph.put_node(Node(id="T-1:proposal", type="Proposal", props=proposal))
    graph.put_edge(Edge(src="T-1:records", type="SUPPORTED_BY", dst="RES-1"))
    store.close()

    found = _picture(tmp_path / "graph.sqlite")

    assert _links(found) == {("RES-1", "T-1:records"), ("T-1:records", "draft")}


# ---------- reading the file ----------
def test_reading_a_saved_graph_leaves_the_file_as_it_was(tmp_path: Path) -> None:
    path = _timesheet(tmp_path)
    before = path.read_bytes()

    saved_graph(path, TASK)

    assert [(p.name, p.read_bytes()) for p in tmp_path.iterdir()] == [("graph.sqlite", before)]


@pytest.mark.parametrize("task_id", ["T-2", "ref"], ids=["another", "the shared scope"])
def test_request_that_the_graph_does_not_hold_is_refused(tmp_path: Path, task_id: str) -> None:
    with pytest.raises(UnknownTask):
        saved_graph(_timesheet(tmp_path), task_id)


@pytest.mark.parametrize(
    "text", [None, "no database at all, and long enough to be read"], ids=["none", "other"]
)
def test_folder_with_no_graph_is_refused_and_none_is_made(tmp_path: Path, text: str | None) -> None:
    if text:
        (tmp_path / "graph.sqlite").write_text(text, "utf-8")

    with pytest.raises(UnknownTask):
        saved_graph(tmp_path / "graph.sqlite", TASK)

    assert (tmp_path / "graph.sqlite").exists() == bool(text)


def test_picture_shows_no_record_of_another_request(tmp_path: Path) -> None:
    path = _timesheet(tmp_path)
    store = SqliteGraphStore(path)
    store.task("T-2", "E-8").put_node(Node(id="NT-1", type="Note", props={"text": "someone else's note"}))
    store.close()

    assert "someone else" not in drawing(_picture(path))


# ---------- the two forms ----------
def test_export_of_the_store_is_mermaid(tmp_path: Path) -> None:
    store = SqliteGraphStore(_timesheet(tmp_path))

    drawn = store.export(TASK)

    store.close()
    assert (drawn.startswith("flowchart LR\n"), SAID in drawn, len(re.findall(r" --> ", drawn))) == (
        True,
        True,
        6,
    )


def test_mermaid_text_cannot_end_its_own_label(tmp_path: Path) -> None:
    path = _timesheet(tmp_path)
    store = SqliteGraphStore(path)
    store.task(TASK, EMPLOYEE).put_node(Node(id="NT-1", type="Note", props={"text": 'x"] --> y\nz'}))

    drawn = store.export(TASK)

    store.close()
    assert "x&quot;] --&gt; y z" in drawn


def test_drawing_shows_each_box_once_and_each_link(tmp_path: Path) -> None:
    found = _picture(_timesheet(tmp_path))

    shown = drawing(found)

    assert (shown.count('class="box'), shown.count("<path")) == (len(found.boxes), len(found.links))


def test_drawing_places_a_settled_entry_right_below_its_answer(tmp_path: Path) -> None:
    places = _places(_picture(_timesheet(tmp_path)))

    assert places["EV-2"] - places["AN-1"] == DOWN


def test_drawing_shows_text_as_text_and_loads_nothing(tmp_path: Path) -> None:
    shown = drawing(_picture(_timesheet(tmp_path)))

    assert ("Fill in &lt;my&gt; week" in shown, re.findall(r"https?://|src=|<link|@import|url\(", shown)) == (
        True,
        [],
    )
