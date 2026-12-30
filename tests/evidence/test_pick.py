"""M6: which entry of a closed list some words mean. An index, or none, and never a guess (§2.4)."""

from datetime import date, time

import pytest

from core.agents.evidence import pick_asked, pick_project, pick_resource, pick_session, pick_shortened
from core.llm.readings import ChoiceReading
from core.ports.model import ModelFailure
from tests.evidence.world import EMPLOYEE, TASK, ScriptedModel, World

PROJECTS = (("Harbour Survey", "Pier audit"), ("Canal Works",))
ENTRY = (date(2031, 3, 5), time(13), time(15), "Pier walk-through")
STATED = ("2h on the harbour with the crew", "45 min of filing")


def _project(world: World, model: ScriptedModel) -> int | None:
    return pick_project(world.store.task(TASK, EMPLOYEE), model, "the harbour job", PROJECTS)


def _session(world: World, model: ScriptedModel) -> int | None:
    return pick_session(world.store.task(TASK, EMPLOYEE), model, ENTRY, STATED)


def test_pick_project_gives_the_index_the_reader_chose(world: World) -> None:
    assert _project(world, ScriptedModel(ChoiceReading(index=1))) == 1


@pytest.mark.parametrize(
    "reply",
    [ChoiceReading(index=None), ChoiceReading(index=2), ModelFailure("M6", "timeout")],
    ids=["none of them", "outside the list", "no reading"],
)
def test_pick_project_with_no_valid_index_is_none(world: World, reply: ChoiceReading | ModelFailure) -> None:
    assert _project(world, ScriptedModel(reply)) is None


def test_pick_project_same_words_are_put_to_the_reader_once(world: World) -> None:
    _project(world, ScriptedModel(ChoiceReading(index=0)))

    assert _project(world, ScriptedModel()) == 0


def test_pick_project_reader_is_given_the_words_and_every_name(world: World) -> None:
    model = ScriptedModel(ChoiceReading(index=None))

    _project(world, model)

    assert [(call.call_id, call.role, call.input) for call in model.calls] == [
        (
            "M6",
            "reader.small",
            '<words>\nthe harbour job\n</words>\n<projects>\n0: "Harbour Survey", "Pier audit"\n'
            '1: "Canal Works"\n</projects>',
        )
    ]


# ---------- a project named in short ----------
def _shortened(world: World, model: ScriptedModel) -> int | None:
    week = (("Harbour Survey, drawings: 6h", 0),)
    return pick_shortened(
        world.store.task(TASK, EMPLOYEE), model, "Survey, soil tests: 7h", week=week, projects=PROJECTS
    )


def test_pick_shortened_gives_the_index_the_reader_chose(world: World) -> None:
    assert _shortened(world, ScriptedModel(ChoiceReading(index=0))) == 0


def test_pick_shortened_reader_is_given_the_sentence_the_week_and_every_name(world: World) -> None:
    model = ScriptedModel(ChoiceReading(index=None))

    _shortened(world, model)

    assert [(call.call_id, call.role, call.input) for call in model.calls] == [
        (
            "M6",
            "reader.small",
            "<work>\nSurvey, soil tests: 7h\n</work>\n"
            '<week>\n0: "Harbour Survey, drawings: 6h"\n</week>\n'
            '<projects>\n0: "Harbour Survey", "Pier audit"\n1: "Canal Works"\n</projects>',
        )
    ]


# ---------- the answer to "which project?" ----------
def _asked(world: World, model: ScriptedModel) -> int | None:
    return pick_asked(world.store.task(TASK, EMPLOYEE), model, "The canal one, please.", PROJECTS)


def test_pick_asked_gives_the_index_the_reader_chose(world: World) -> None:
    assert _asked(world, ScriptedModel(ChoiceReading(index=1))) == 1


def test_pick_asked_reader_is_given_the_answer_and_every_name(world: World) -> None:
    model = ScriptedModel(ChoiceReading(index=None))

    _asked(world, model)

    assert [(call.call_id, call.role, call.input) for call in model.calls] == [
        (
            "M6",
            "reader.small",
            "<answer>\nThe canal one, please.\n</answer>\n"
            '<projects>\n0: "Harbour Survey", "Pier audit"\n1: "Canal Works"\n</projects>',
        )
    ]


# ---------- a resource ----------
def _resource(world: World, model: ScriptedModel) -> int | None:
    asked, listed = (
        "Can I see the harbour files?",
        (("Harbour Project Files", "Pier files"), ("Canal Drive",)),
    )
    return pick_resource(
        world.store.task(TASK, EMPLOYEE), model, asked, words="harbour files", resources=listed
    )


def test_pick_resource_gives_the_index_the_reader_chose(world: World) -> None:
    assert _resource(world, ScriptedModel(ChoiceReading(index=0))) == 0


def test_pick_resource_reader_is_given_the_request_the_words_and_every_name(world: World) -> None:
    model = ScriptedModel(ChoiceReading(index=None))

    _resource(world, model)

    assert [(call.call_id, call.role, call.input) for call in model.calls] == [
        (
            "M6",
            "reader.small",
            "<request>\nCan I see the harbour files?\n</request>\n<words>harbour files</words>\n"
            '<resources>\n0: "Harbour Project Files", "Pier files"\n1: "Canal Drive"\n</resources>',
        )
    ]


# ---------- a session ----------
def test_pick_session_gives_the_index_the_reader_chose(world: World) -> None:
    assert _session(world, ScriptedModel(ChoiceReading(index=0))) == 0


def test_pick_session_reader_is_given_the_entry_and_the_stated_work(world: World) -> None:
    model = ScriptedModel(ChoiceReading(index=None))

    _session(world, model)

    assert [(call.role, call.input) for call in model.calls] == [
        (
            "reader.small",
            '<entry>2031-03-05 (Wednesday) 13:00-15:00 "Pier walk-through"</entry>\n'
            '<work>\n0: "2h on the harbour with the crew"\n1: "45 min of filing"\n</work>',
        )
    ]


def test_pick_session_with_no_stated_work_asks_no_reader(world: World) -> None:
    assert pick_session(world.store.task(TASK, EMPLOYEE), ScriptedModel(), ENTRY, ()) is None
