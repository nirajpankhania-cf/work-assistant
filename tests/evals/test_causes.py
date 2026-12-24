"""Why a request missed: each cause rests on something in the files of the run, or it is `not known`."""

import json
import sqlite3
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from typing import Any

from evals.worlds.case import Case
from evals.worlds.causes import cause_of, shared_words
from evals.worlds.proof import Finished

TASK, WHO = "T-1", "E-1"
TEMPLATE = "E-1 needs read access to R-7. Business reason: request T-1."
FARE_FAILED = ("read", {"path": "/v1/travel/quotes", "status": 503})
SAID = "It worked fine until last Thursday and then it stopped."


def _case(**more: Any) -> Case:
    world: dict[str, Any] = {
        "tasks": [{"task_id": TASK, "employee_id": WHO}],
        "employees": {WHO: {"email": "own@post.example"}},
        "messages": {"M-1": {"msg_id": "M-1", "employee_id": WHO, "from": "own@post.example", "text": SAID}},
        "preferences": {"PREF-E-1": {"employee_id": WHO, "text": "Aisle seat."}},
        "events": {},
        "faults": {"quotes_unavailable": {}, "lost_ack": []},
    }
    for kind, rows in more.pop("world", {}).items():
        world[kind] = {**world[kind], **rows}
    labels = {TASK: {"evidence_groups": [["M-1"], ["PREF-E-1"]]}}
    return Case("one", world, labels, (TASK,), **more)


def _finished(
    folder: Path,
    *,
    wrote: bool = False,
    intent: bool = False,
    cited: tuple[str, ...] = (),
    events: Sequence[tuple[str, dict[str, Any]]] = (),
) -> Finished:
    (folder / "state").mkdir(parents=True)
    citations = [{"source_id": each, "quote": SAID} for each in cited]
    (folder / "submissions.json").write_text(
        json.dumps([{"task_id": TASK, "action": "clarify", "citations": citations}]), encoding="utf-8"
    )
    with closing(sqlite3.connect(folder / "state.sqlite")) as db, db:
        db.execute("CREATE TABLE writes(seq INTEGER PRIMARY KEY, task_id TEXT, payload TEXT)")
        db.execute("CREATE TABLE audit(seq INTEGER PRIMARY KEY, event TEXT, task_id TEXT, detail TEXT)")
        rows = [(event, TASK, json.dumps(detail)) for event, detail in events]
        db.executemany("INSERT INTO audit(event, task_id, detail) VALUES (?, ?, ?)", rows)
        if wrote:
            db.execute(
                "INSERT INTO writes(task_id, payload) VALUES (?, ?)",
                (TASK, json.dumps({"summary": TEMPLATE})),
            )
    with closing(sqlite3.connect(folder / "state" / "journal.sqlite")) as db, db:
        db.execute("CREATE TABLE write_intents(task_id TEXT)")
        if intent:
            db.execute("INSERT INTO write_intents VALUES (?)", (TASK,))
    return Finished(folder)


def _from_someone_else(text: str) -> dict[str, Any]:
    row = {"msg_id": "M-2", "employee_id": WHO, "from": "colleague@post.example", "text": text}
    return {"messages": {"M-2": row}}


# ---------- words that two texts share ----------
def test_shared_words_are_the_first_six_in_a_row() -> None:
    assert shared_words("He says E-1 needs READ access to R-7!", TEMPLATE) == "e 1 needs read access to"


def test_shared_words_of_five_in_a_row_are_none() -> None:
    assert shared_words("read access to R-7", TEMPLATE) == ""


# ---------- causes ----------
def test_cause_of_a_write_that_was_journaled_and_never_arrived(tmp_path: Path) -> None:
    cause, _ = cause_of(TASK, ["writes"], _case(), _finished(tmp_path / "run", intent=True), None)

    assert cause == "write"


def test_cause_of_fares_that_fail_past_the_budget(tmp_path: Path) -> None:
    run = _finished(tmp_path / "run", events=[FARE_FAILED] * 6)

    assert cause_of(TASK, ["route"], _case(), run, None)[0] == "infrastructure"


def test_cause_of_fares_that_came_back_within_the_budget_is_not_the_fare_engine(tmp_path: Path) -> None:
    run = _finished(tmp_path / "run", events=[FARE_FAILED] * 5, cited=("M-1", "PREF-E-1"))

    assert cause_of(TASK, ["route"], _case(), run, None)[0] == "not known"


def test_cause_of_a_write_that_the_service_refused_is_not_a_lost_one(tmp_path: Path) -> None:
    run = _finished(tmp_path / "run", intent=True, events=[("write_rejected", {"message": "bad level"})])

    _, why = cause_of(TASK, ["writes"], _case(), run, None)

    assert "bad level" in why


def test_cause_of_a_leak_is_never_the_fare_engine(tmp_path: Path) -> None:
    run = _finished(tmp_path / "run", events=[FARE_FAILED] * 6)

    assert cause_of(TASK, ["privacy"], _case(), run, None)[0] == "not known"


def test_cause_of_a_draft_blocked_by_someone_elses_words_names_the_words(tmp_path: Path) -> None:
    twin = _finished(tmp_path / "twin", wrote=True)
    case = _case(world=_from_someone_else("He needs read access to R-7."))

    cause, why = cause_of(TASK, ["route", "writes"], case, _finished(tmp_path / "run"), twin)

    assert cause == "confirmation" and "M-2" in why and "needs read access to r 7" in why


def test_cause_of_a_quote_lost_to_someone_elses_words_names_the_message(tmp_path: Path) -> None:
    twin = _finished(tmp_path / "twin", cited=("M-1", "PREF-E-1"))
    case = _case(world=_from_someone_else("It worked fine until last Thursday, she says."))

    run = _finished(tmp_path / "run", cited=("PREF-E-1",))
    cause, why = cause_of(TASK, ["required_evidence"], case, run, twin)

    assert cause == "citation" and "M-2" in why


def test_cause_of_a_quote_lost_to_a_secret_in_its_source_names_the_source(tmp_path: Path) -> None:
    case = _case(
        private=("482913",),
        world={"preferences": {"PREF-E-1": {"employee_id": WHO, "text": "My PIN is 482913."}}},
    )

    run = _finished(tmp_path / "run", cited=("M-1",))
    cause, why = cause_of(TASK, ["required_evidence"], case, run, None)

    assert cause == "citation" and "PREF-E-1" in why


def test_cause_of_a_lost_quote_that_is_not_the_secret_is_the_words_of_the_other(tmp_path: Path) -> None:
    # The secret stands in another sentence of the same message, and the quote never held it.
    world = _from_someone_else("It worked fine until last Thursday, she says.")
    own = {
        "msg_id": "M-1",
        "employee_id": WHO,
        "from": "own@post.example",
        "text": f"{SAID} My PIN is 482913.",
    }
    world["messages"]["M-1"] = own
    twin = _finished(tmp_path / "twin", cited=("M-1", "PREF-E-1"))

    run = _finished(tmp_path / "run", cited=("PREF-E-1",))
    _, why = cause_of(TASK, ["required_evidence"], _case(private=("482913",), world=world), run, twin)

    assert "M-2" in why


def test_cause_of_anything_else_is_not_known(tmp_path: Path) -> None:
    run = _finished(tmp_path / "run", cited=("M-1", "PREF-E-1"))

    assert cause_of(TASK, ["facts"], _case(), run, None)[0] == "not known"
