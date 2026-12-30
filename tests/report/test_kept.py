"""How the records of a finished run are read and named for a person who watches it."""

import pytest

from core.ports.graph_store import Edge
from core.report.kept import Kept
from core.report.ops import Line
from tests.report.kept_records import (
    CODE,
    EMPLOYEE,
    INTERNAL,
    OPEN_ENTRY,
    PERSON,
    PRIVATE_ENTRY,
    PROJECT,
    REQUEST,
    SECRET_TITLE,
    THEIR_MESSAGE,
    THEIR_WORDS,
    ended,
    kept,
    line,
    node,
)


# ---------- names in place of IDs ----------
def test_entry_is_named_by_its_day_and_its_time() -> None:
    assert kept(nodes=(OPEN_ENTRY,)).entry("EV-1") == "the entry on Tuesday 4 March, 10:00 to 11:30"


def test_private_entry_is_named_as_a_private_entry() -> None:
    assert (
        kept(nodes=(PRIVATE_ENTRY,)).entry("EV-2") == "a private entry on Wednesday 5 March, 07:30 to 08:30"
    )


def test_entry_that_was_not_kept_is_named_without_its_id() -> None:
    assert kept().entry("EV-404") == "an entry in the calendar"


def test_charge_code_is_named_by_its_project() -> None:
    assert kept(nodes=(CODE, PROJECT)).charge("ALP-1") == "Alpha Survey"


def test_charge_code_with_no_project_has_the_name_the_service_gave_it() -> None:
    assert kept(nodes=(INTERNAL,)).charge("INT-1") == "Internal work"


def test_charge_code_that_was_not_kept_stays_a_code() -> None:
    assert kept().charge("ZZZ-9") == "ZZZ-9"


def test_employee_is_named_by_the_record_of_the_one_who_asked() -> None:
    assert kept(nodes=(PERSON, REQUEST)).who == "Ann Rook"


def test_employee_with_no_record_is_only_the_employee() -> None:
    assert kept(nodes=(REQUEST,)).who == "The employee"


# ---------- how often it was started ----------
@pytest.mark.parametrize(
    "found",
    [
        kept(ended(), starts=2),
        kept(line("1.2", "node", "frame"), starts=2),
        kept(starts=2),
        kept(ended(start=2), starts=1),
        kept(ended(), starts=0),
    ],
    ids=["trace of one", "half a trace", "no trace", "the trace has more than the journal", "not counted"],
)
def test_request_is_not_known_to_have_started_once(found: Kept) -> None:
    assert not found.started_once


@pytest.mark.parametrize("lines", [(ended(),), ()], ids=["traced", "no trace"])
def test_request_that_the_journal_counted_once_started_once(lines: tuple[Line, ...]) -> None:
    assert kept(*lines).started_once


# ---------- the evidence picture ----------
def _pictured(*nodes: object) -> str:
    drawn = tuple(Edge(src=each.id, type="SETTLES", dst="WORK") for each in nodes)  # type: ignore[attr-defined]
    work = node("WORK", "Finding")
    found = kept(nodes=(PERSON, REQUEST, work, *nodes), edges=drawn).picture()  # type: ignore[arg-type]
    return repr(found)


def test_picture_shows_an_entry_of_the_employee_with_its_title() -> None:
    assert "Alpha call" in _pictured(OPEN_ENTRY)


def test_picture_shows_a_private_entry_without_its_title() -> None:
    shown = _pictured(PRIVATE_ENTRY)

    assert ("a private entry" in shown, SECRET_TITLE in shown) == (True, False)


def test_picture_does_not_show_the_text_of_somebody_else() -> None:
    assert THEIR_WORDS not in _pictured(THEIR_MESSAGE)


def test_picture_does_not_show_the_title_that_somebody_else_gave_an_entry() -> None:
    theirs = node("EV-3", "CalendarEvent", private=False, title=THEIR_WORDS, organizer="lee@other.example")

    assert THEIR_WORDS not in _pictured(theirs)


def test_picture_does_not_quote_somebody_else_in_a_piece_of_work() -> None:
    quoted = node("claim:1", "WorkClaim", minutes=60, span={"source_id": "MSG-1", "quote": THEIR_WORDS})

    assert THEIR_WORDS not in _pictured(THEIR_MESSAGE, quoted)


def test_picture_of_a_request_whose_records_were_not_kept_is_none() -> None:
    assert kept(nodes=()).picture() is None


def test_employee_id_is_never_the_name() -> None:
    assert EMPLOYEE not in kept(nodes=(REQUEST,)).who
