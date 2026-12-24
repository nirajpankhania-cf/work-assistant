"""What code can match without a model: a project by name, a session by its title, a hold by its title."""

import pytest

from core.records import Project
from workflows.timesheet.link import is_hold, named_project, names_entry, shortened_project

HARBOUR = Project(project_id="P-H", name="Harbour Survey", aliases=("Pier audit",), client_id="C-1")
CANAL = Project(project_id="P-C", name="Canal Works", aliases=(), client_id="C-1")
CANAL_PLAN = Project(project_id="P-CP", name="Canal Works Planning", aliases=(), client_id="C-2")
PROJECTS = (HARBOUR, CANAL, CANAL_PLAN)


# ---------- projects ----------
@pytest.mark.parametrize(
    ("words", "project_id"),
    [
        ("Harbour Survey", "P-H"),
        ("harbour survey", "P-H"),
        ("Pier audit", "P-H"),
        ("3h Harbour Survey work (drawings)", "P-H"),
        ("Canal Works", "P-C"),
        ("Canal Works Planning", "P-CP"),
        ("2h Canal Works Planning - slides", "P-CP"),
    ],
    ids=["name", "capitals", "alias", "name in words", "shorter name", "longer name", "longer name in words"],
)
def test_named_project_exact_name_or_alias_gives_that_project(words: str, project_id: str) -> None:
    assert named_project(words, PROJECTS) == project_id


@pytest.mark.parametrize(
    "words",
    ["the harbour job", "Canal", "Harbour Surveys", "Harbour Survey and Canal Works", ""],
    ids=["paraphrase", "part of a name", "longer word", "two projects", "no words"],
)
def test_named_project_words_that_name_no_single_project_give_none(words: str) -> None:
    assert named_project(words, PROJECTS) is None


def test_named_project_alias_shared_by_two_projects_gives_none() -> None:
    twin = CANAL.model_copy(update={"aliases": ("Pier audit",)})

    assert named_project("Pier audit", (HARBOUR, twin)) is None


DREDGING = Project(
    project_id="P-D", name="Port Office Dredging Study", aliases=("Silt plan two",), client_id="C-1"
)


@pytest.mark.parametrize(
    "words",
    ["Dredging Study", "dredging study", "Office Dredging", " Silt plan "],
    ids=["last words", "capitals", "middle words", "part of an alias"],
)
def test_shortened_project_words_inside_one_projects_name_give_that_project(words: str) -> None:
    assert shortened_project(words, (*PROJECTS, DREDGING), ()) == "P-D"


@pytest.mark.parametrize(
    "words",
    ["Canal Works", "Dredging", "Dredging Stud", "Study Dredging", "Port Office", ""],
    ids=["two projects", "one word", "part of a word", "other order", "the client", "no words"],
)
def test_shortened_project_words_that_fit_no_single_project_give_none(words: str) -> None:
    assert shortened_project(words, (*PROJECTS, DREDGING), ("Port Office",)) is None


@pytest.mark.parametrize(
    "words", ["Port Office", "port office", "Office Dredging"], ids=["first", "capitals", "last"]
)
def test_shortened_project_words_inside_a_clients_name_give_none(words: str) -> None:
    assert shortened_project(words, (*PROJECTS, DREDGING), ("Port Office Dredging Company",)) is None


# ---------- sessions ----------
@pytest.mark.parametrize(
    ("words", "title"),
    [
        ("90 min training: Rope Handling", "Rope Handling"),
        ("90 min of rope handling", "Rope Handling"),
        ("1h Standup", "Standup"),
    ],
    ids=["title", "capitals", "one word"],
)
def test_names_entry_words_that_hold_the_whole_title_match(words: str, title: str) -> None:
    assert names_entry(words, title)


@pytest.mark.parametrize(
    ("words", "title"),
    [
        ("90 min of rope work", "Rope Handling"),
        ("2h review of the drawings", "Review"),
        ("2h of planning", "Plan"),
        ("2h of planning", ""),
    ],
    ids=["part of the title", "a common word", "a longer word", "no title"],
)
def test_names_entry_words_without_the_title_do_not_match(words: str, title: str) -> None:
    assert not names_entry(words, title)


@pytest.mark.parametrize(
    "words",
    [
        "2h prep for the Rope Handling course",
        "2h Rope Handling preparation",
        "1h follow-up to Rope Handling",
        "4h of admin in place of Rope Handling",
        "4h of admin instead of Rope Handling",
        "1h of admin after Rope Handling",
    ],
    ids=["prep", "preparation", "follow-up", "in place of", "instead of", "after"],
)
def test_names_entry_work_around_a_session_is_not_the_session(words: str) -> None:
    assert not names_entry(words, "Rope Handling")


# ---------- holds ----------
@pytest.mark.parametrize(
    "title",
    ["Hold", "HOLD: vendor call", "Placeholder", "Pier visit (TBC)", "tbd", "Tentative - audit", "Busy", " "],
)
def test_is_hold_title_that_marks_a_hold_or_placeholder_is_one(title: str) -> None:
    assert is_hold(title)


@pytest.mark.parametrize(
    "title",
    ["Pier visit", "Household budget", "Blocked drains review", "Shareholder call", "Busy season plan"],
)
def test_is_hold_title_of_a_meeting_is_not_one(title: str) -> None:
    assert not is_hold(title)
