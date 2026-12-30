"""The page a person watches: what it shows, and what it can never reach or show."""

import re
from html.parser import HTMLParser
from typing import Any

import pytest

from core.ports.graph_store import Edge
from core.report.kept import Kept
from core.report.show_page import page
from tests.report.kept_records import (
    ASKED,
    CONFIRMED,
    OPEN_ENTRY,
    OUTCOME,
    PERSON,
    PRIVATE_ENTRY,
    REQUEST,
    SECRET_TITLE,
    TASK,
    THEIR_MESSAGE,
    THEIR_WORDS,
    ended,
    got,
    kept,
    line,
    node,
    sealed,
)

USED = {"model": "small-1", "read": 1200, "wrote": 34}


def _worked(**more: Any) -> Kept:
    """One timesheet from its request to its message."""
    return kept(
        ended(ms=9100, reason="confirmed"),
        line("1.2", "node", "gather", ms=1500),
        got("1.3", "/v1/employees/{id}/calendar", ms=20, status=200),
        line(
            "1.4",
            "model",
            "M2",
            parent="1.2",
            ms=1400,
            model="small-1",
            read=1200,
            wrote=34,
            output="THOUGHT",
        ),
        line("1.5", "node", "confirm"),
        got("1.6", "/v1/confirmations", client="liaison", method="POST", parent="1.5"),
        line("1.7", "node", "report"),
        nodes=(
            PERSON,
            REQUEST,
            OPEN_ENTRY,
            PRIVATE_ENTRY,
            THEIR_MESSAGE,
            node(f"{TASK}:week", "Decision", claim="Counted"),
        ),
        edges=tuple(
            Edge(src=f"{TASK}:week", type="SUPPORTED_BY", dst=each) for each in ("EV-1", "EV-2", "MSG-1")
        ),
        drafts=(sealed(),),
        replies={"S-1": CONFIRMED},
        outcome=OUTCOME,
        **more,
    )


class _Page(HTMLParser):
    """The tags of a page with what they hold, and the text of each."""

    def __init__(self, text: str) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.feed(text)

    def held(self, name: str) -> list[str]:
        return [str(held[name]) for _, held in self.tags if name in held]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, dict(attrs)))


# ---------- nothing from outside ----------
def test_page_points_only_to_places_in_itself() -> None:
    read = _Page(page([_worked()]))

    assert [each for each in read.held("href") if not each.startswith("#")] == []
    assert [name for name in ("src", "action", "data", "poster", "srcset") if read.held(name)] == []


def test_page_forbids_the_browser_to_load_anything() -> None:
    assert "default-src 'none'" in _Page(page([_worked()])).held("content")[1]


@pytest.mark.parametrize("fetches", ["@import", "url(", "fetch(", "XMLHttpRequest", "import(", "<link"])
def test_page_has_no_other_way_to_load(fetches: str) -> None:
    assert fetches not in page([_worked()])


# ---------- what is private ----------
@pytest.mark.parametrize("words", [SECRET_TITLE, THEIR_WORDS, "THOUGHT"])
def test_page_and_its_evidence_and_details_never_hold(words: str) -> None:
    assert words not in page([_worked()])


# ---------- the conversation and the steps ----------
def _at(text: str, column: str) -> list[int]:
    """The moment of each thing in one column."""
    inside = text.split(f'<ol class="{column}"')[1].split("</ol>")[0]
    return [int(each) for each in re.findall(r'data-at="(\d+)"', inside)]


def test_both_columns_are_revealed_by_the_same_moments() -> None:
    text = page([_worked()])

    said, steps = _at(text, "chat"), _at(text, "steps")

    assert (steps, set(said) <= set(steps)) == (sorted(set(steps)), True)


def test_first_moment_is_the_request() -> None:
    assert _at(page([_worked()]), "chat")[0] == 0


def test_words_of_the_employee_are_text_and_never_markup() -> None:
    text = page([_worked()])

    assert (ASKED in text, "Fill in my week &lt;please&gt;" in text) == (False, True)


def test_without_a_script_everything_is_shown() -> None:
    assert not [tag for tag, held in _Page(page([_worked()])).tags if "hidden" in held]


def test_time_of_a_step_is_the_recorded_one() -> None:
    assert "AI model, 1.4 s" in page([_worked()])


def test_time_that_is_too_short_to_see_is_not_shown_as_none() -> None:
    assert "company system, under 0.1 s" in page([_worked()])


def test_page_says_how_long_the_request_really_took() -> None:
    assert "In real life this took 9.1 s. Playback is slower." in page([_worked()])


def test_request_without_a_trace_does_not_say_how_long_it_took() -> None:
    assert "In real life" not in page([kept(outcome=OUTCOME)])


def test_request_that_was_killed_does_not_say_how_long_it_took() -> None:
    """The killed process left no time of its own, so the whole time is not known."""
    assert "In real life" not in page([kept(line("1.2", "node", "frame"))])


@pytest.mark.parametrize(
    "stopped", [kept(got("1.3", "/v1/timesheets", parent="1.2")), kept(nodes=())], ids=["killed", "nothing"]
)
def test_request_with_no_end_says_that_its_record_stops(stopped: Kept) -> None:
    text = page([stopped])

    assert (
        text.split('<ol class="steps">')[1]
        .split("</ol>")[0]
        .endswith("<b>The record of this request stops here.</b></li>\n")
    )


def test_request_that_ended_does_not_say_that_its_record_stops() -> None:
    assert "stops here" not in page([_worked()])


# ---------- a request that was started more than once ----------
NOT_REPLAYED = "This request was started more than once, so its steps are not replayed."
AGAIN = {"starts": 2}


def _article(found: Kept) -> str:
    return page([found]).split("<main>")[1].split("</main>")[0]


def test_request_that_was_started_again_says_why_it_has_no_steps() -> None:
    text = _article(_worked(**AGAIN))

    assert (NOT_REPLAYED in text, '<ol class="steps">' in text) == (True, False)


def test_request_that_was_started_again_has_nothing_to_press_for_a_replay() -> None:
    assert "<button" not in _article(_worked(**AGAIN))


def test_request_that_was_started_again_does_not_say_how_long_it_took() -> None:
    assert "In real life" not in _article(_worked(**AGAIN))


def test_request_that_was_started_again_shows_only_what_was_asked_and_the_last_message() -> None:
    chat = _article(_worked(**AGAIN)).split('<ol class="chat">')[1].split("</ol>")[0]

    assert re.findall(r'<li class="(\w+)" data-at="0"', chat) == ["employee", "assistant"]


def test_request_that_was_started_again_and_never_ended_shows_only_what_was_asked() -> None:
    chat = _article(kept(starts=2)).split('<ol class="chat">')[1].split("</ol>")[0]

    assert re.findall(r'<li class="(\w+)"', chat) == ["employee"]


def test_request_that_was_started_again_keeps_its_details_and_its_evidence() -> None:
    assert _article(_worked(**AGAIN)).count("<details") == 2


def test_request_that_was_started_once_is_replayed() -> None:
    text = _article(_worked())

    assert (NOT_REPLAYED in text, '<ol class="steps">' in text, "<button" in text) == (False, True, True)


# ---------- the details ----------
def test_details_say_in_words_what_a_fallback_did() -> None:
    asked_again = line("1.4", "fallback", "M1", parent="1.2", fallback_id="M1", rung=3)

    text = page([kept(asked_again)])

    assert ("<td>another model asked</td>" in text, "rung" in text) == (True, False)


def test_details_of_a_check_that_did_not_pass_do_not_say_that_it_refused() -> None:
    gap = line("1.4", "guard", "citations", parent="1.2", passed=False, rule="coverage_gap")

    assert "<td>did not pass, coverage gap</td>" in page([kept(gap)])


def test_details_hold_the_model_and_its_tokens() -> None:
    text = page([_worked()])

    assert all(each in text for each in ("small-1", "1,200 in, 34 out"))


def test_details_and_evidence_are_closed_at_the_start() -> None:
    read = _Page(page([_worked()]))

    assert [("open" in held) for tag, held in read.tags if tag == "details"] == [False, False]


def test_request_with_no_saved_records_has_no_evidence_to_open() -> None:
    assert "<iframe" not in page([kept(outcome=OUTCOME, nodes=())])


# ---------- the list ----------
def test_list_has_each_request_under_its_workflow() -> None:
    trip = node(f"{TASK}:frame", "RequestFrame", intent={"workflow": "travel", "kind": "new"})

    listed = page([_worked(), kept(nodes=(REQUEST, trip))]).split("</nav>")[0]

    assert re.findall(r"<h2>(.*?)</h2>", listed) == ["Timesheet", "Travel"]


def test_request_with_no_known_workflow_is_still_in_the_list() -> None:
    assert "<h2>Other</h2>" in page([kept()])
