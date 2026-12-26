"""What the viewer tells about one request, from the files that a run left."""

import re
from pathlib import Path
from typing import Any

import pytest

from core.contracts import Entry, ITDraft
from core.graph.sqlite_store import SqliteGraphStore
from core.journal import JournalUnread
from core.ports.graph_store import Edge, Node
from core.report.story import Story, stories_of
from core.report.viewer import draft_rows, viewer
from tests.journal.rows import ABOUT, ANSWER, MONDAY, TASK
from tests.report.test_ops import WRITTEN, _journal, _post, _reader, _trace


def _graph(folder: Path, *, private: bool = False) -> None:
    store = SqliteGraphStore(folder / "graph.sqlite")
    graph = store.task(TASK, "E-1042")
    event: dict[str, Any] = {
        "day": "2026-07-14",
        "start": "15:15:00",
        "title": "Hold for <Alpha>",
        "private": private,
    }
    graph.put_node(Node(id=TASK, type="Task", props={"utterance": "Fill in <my> week"}))
    graph.put_node(Node(id=ABOUT.id, type="CalendarEvent", props=event))
    graph.put_node(Node(id=ANSWER.answer_id, type="Answer", props={"text": ANSWER.text}))
    graph.put_edge(Edge(src=ANSWER.answer_id, type="SETTLES", dst=ABOUT.id))
    store.close()


def _story(folder: Path, *steps: str) -> Story:
    _journal(folder, *steps)
    _graph(folder)
    [story] = stories_of(folder)
    return story


# ---------- what is told ----------
def test_story_has_the_words_of_the_request_and_the_message_to_the_employee(tmp_path: Path) -> None:
    story = _story(tmp_path, *WRITTEN)

    assert (story.asked, story.message[:14]) == ("Fill in <my> week", "Your timesheet")


def test_question_is_told_with_what_it_was_about_and_the_answer(tmp_path: Path) -> None:
    [question] = _story(tmp_path, "asked").questions

    assert (question.about, question.answer) == ("Calendar EV-1 2026-07-14: Hold for <Alpha>", ANSWER.text)


@pytest.mark.parametrize(
    ("steps", "reply"),
    [
        (("sealed", "confirmed"), "Confirmed by the employee. Reference C-1"),
        (("sealed", "declined"), "Declined by the employee: withholds"),
        (("sealed", "mismatched"), "The service confirmed another draft, so nothing may be sent"),
        (("sealed",), "No reply is recorded"),
    ],
    ids=["confirmed", "declined", "mismatched", "no reply"],
)
def test_draft_is_told_with_the_reply_of_the_employee(
    tmp_path: Path, steps: tuple[str, ...], reply: str
) -> None:
    [draft] = _story(tmp_path, *steps).drafts

    assert draft.reply == reply


def test_receipt_is_told_with_the_state_that_the_system_gave(tmp_path: Path) -> None:
    receipt = _story(tmp_path, *WRITTEN).receipt

    assert receipt is not None
    assert (receipt.record_id, receipt.state, receipt.status) == ("TS-3", "submitted", "written")


def test_request_that_wrote_nothing_has_no_receipt(tmp_path: Path) -> None:
    assert _story(tmp_path, "sealed", "declined", "ended").receipt is None


def test_trail_has_each_step_with_its_calls_below_it(tmp_path: Path) -> None:
    _journal(tmp_path, *WRITTEN)
    _trace(tmp_path, _reader(), _post())

    [story] = stories_of(tmp_path)

    assert [(line.kind, line.name) for line in story.trail] == [
        ("task", TASK),
        ("model", "M1"),
        ("http", "/v1/timesheets"),
    ]


def test_run_with_no_graph_still_tells_the_rest(tmp_path: Path) -> None:
    _journal(tmp_path, "asked", *WRITTEN)

    [story] = stories_of(tmp_path)

    assert (story.picture, story.asked, len(story.drafts)) == (None, "", 1)
    assert not (tmp_path / "graph.sqlite").exists()


def test_question_about_a_private_entry_never_has_its_title(tmp_path: Path) -> None:
    _journal(tmp_path, "asked")
    _graph(tmp_path, private=True)

    [story] = stories_of(tmp_path)

    assert story.questions[0].about == "Calendar EV-1 2026-07-14: a private entry"


def test_question_whose_record_is_not_known_is_counted_as_untold(tmp_path: Path) -> None:
    _journal(tmp_path, "asked")

    [story] = stories_of(tmp_path)

    assert (story.questions, story.untold) == ((), 1)


def test_folder_with_no_journal_is_refused(tmp_path: Path) -> None:
    with pytest.raises(JournalUnread):
        stories_of(tmp_path)


# ---------- the page ----------
def test_page_has_a_link_to_each_request_and_its_part(tmp_path: Path) -> None:
    shown = viewer([_story(tmp_path, *WRITTEN)])

    assert (f'href="#{TASK}"' in shown, f'<article id="{TASK}"' in shown) == (True, True)


def test_page_shows_text_as_text_and_loads_nothing(tmp_path: Path) -> None:
    shown = viewer([_story(tmp_path, "asked", *WRITTEN)])

    assert ("Fill in &lt;my&gt; week" in shown, "Hold for &lt;Alpha&gt;" in shown) == (True, True)
    assert re.findall(r"<my>|<Alpha>|https?://|src=|<link|@import|url\(", shown) == []


def test_same_call_made_again_and_again_is_one_line_of_the_trail(tmp_path: Path) -> None:
    _journal(tmp_path, *WRITTEN)
    _trace(tmp_path, _post("evidence"), _post("evidence"), _post("evidence"), _post())

    shown = viewer(stories_of(tmp_path))

    assert re.findall(r'<td class="call">([^<]*)</td>', shown) == [
        "POST /v1/timesheets, 3 times",
        "POST /v1/timesheets",
    ]


def test_page_says_that_the_wording_of_a_question_is_not_saved(tmp_path: Path) -> None:
    assert "wording of a question is not saved" in viewer([_story(tmp_path, "asked")])


def test_page_draws_the_evidence_of_the_request(tmp_path: Path) -> None:
    assert '<div class="map"' in viewer([_story(tmp_path, *WRITTEN)])


def test_page_of_a_run_with_no_request_can_be_made() -> None:
    assert "No request was started" in viewer([])


def test_timesheet_is_one_row_for_each_code_with_the_days_across(tmp_path: Path) -> None:
    [draft] = _story(tmp_path, "sealed").drafts
    entries = (
        Entry(day=MONDAY, code="PRJ-1", minutes=90),
        Entry(day=MONDAY, code="PRJ-2", minutes=60),
        Entry(day=MONDAY.replace(day=14), code="PRJ-1", minutes=30),
    )

    heads, rows = draft_rows(draft.draft.material.model_copy(update={"entries": entries}))

    assert heads == ("Code", "#Mon 13", "#Tue 14", "#Total")
    assert rows == [
        ("PRJ-1", "1 h 30 min", "30 min", "2 h"),
        ("PRJ-2", "1 h", "", "1 h"),
        ("Total", "2 h 30 min", "30 min", "3 h"),
    ]


def test_other_draft_is_one_row_for_each_value_it_has() -> None:
    ticket = ITDraft(
        employee_id="E-1",
        ticket_type="incident",
        resource_id="RES-1",
        access_level="read",
        queue="Desk",
        existing_ticket="",
    )

    _, rows = draft_rows(ticket)

    assert rows == [
        ("employee id", "E-1"),
        ("ticket type", "incident"),
        ("resource id", "RES-1"),
        ("access level", "read"),
        ("queue", "Desk"),
    ]
