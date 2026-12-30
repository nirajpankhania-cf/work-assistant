"""One timesheet request through `run_task` on the live mock, scored by the assessors' checker.

Two parts are stand-ins, so that no model is called: the Router's reading of the request, and the readings of
the models (M2, M3, M4 and M6), which are patterns over the text each call was given. The gateway, the graph,
the plug-in, the write and the outcome are the real ones. The real readers are tried in test_readers_live.py.
"""

import json
import re
import sqlite3
from collections.abc import Callable, Mapping
from contextlib import closing, suppress
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
from typing import Any

from core import contracts as c
from core.agents.evidence import minutes_stated
from core.agents.router import Framed
from core.llm.readings import (
    AnswerReading,
    AnswerReadings,
    CancelReading,
    ChoiceReading,
    WorkReading,
    WorkReadings,
)
from core.orchestration.graph import Update
from core.orchestration.state import TaskState
from core.ports.model import ModelCall, ModelFailure, ModelReply
from core.report.outcome import Report
from core.run.task import Agents, run_task, task_run
from tests.contracts.support import CHECKER, LABELS, WORLD
from tests.joined.mock import Mock, serving
from tests.workflows.travel.real import FIRST, POLICY, RED_LINES, SECOND, Killed, settings
from workflows.timesheet.evidence import evidence
from workflows.timesheet.rules import InternalCodes
from workflows.timesheet.spec import timesheet_spec

Json = dict[str, Any]
TASKS = {t["task_id"]: t for t in WORLD["tasks"] if LABELS[t["task_id"]]["workflow"] == "timesheet"}
KIND: dict[str, str] = {task_id: LABELS[task_id]["typology"] for task_id in TASKS}
GOVERNING = ("AQ-CONSENT-2026", "AQ-TIME-2026")
INTERNAL = ("INT-ADM", "INT-TRN")  # AQ-TIME-2026, clause 7


def one(typology: str) -> str:
    """The first development request of this kind."""
    return next(task_id for task_id, kind in KIND.items() if kind == typology)


# ---------- the readings, by pattern ----------
_AMOUNT = r"\d+(?:\.\d+)?\s*(?:hours?|h|min)\b|\b(?:[Oo]ne|[Tt]wo|[Tt]hree) hours?\b"
_KINDS = (("training", "training"), ("travel to", "travel"), ("admin", "admin"))


def _between(tag: str, text: str) -> str:
    found = re.search(rf"<{tag}>\n?(.*?)\n?</{tag}>", text, re.DOTALL)
    assert found is not None, f"no {tag} in the input of a model call"
    return found[1]


def _category(piece: str) -> str:
    return next((category for word, category in _KINDS if word in piece), "project")


def _mention(piece: str) -> str | None:
    if _category(piece) != "project":
        return None
    found = re.search(rf"(?:{_AMOUNT})\s+(?:of\s+)?(.+?)(?: delivery)?(?: work\b| - | \(|$)", piece)
    return found[1] if found else None


def read_work(text: str) -> WorkReadings:
    """M2."""
    pieces = [re.search(rf"(?:{_AMOUNT}).*", piece) for piece in _between("source", text).split("; ")]
    return WorkReadings(
        claims=tuple(
            WorkReading(
                quote=piece[0],
                minutes=minutes_stated(piece[0]) or 1,
                category=_category(piece[0]),  # type: ignore[arg-type]
                project_mention=_mention(piece[0]),
                destination_mention=None,
                another_day=False,
            )
            for piece in pieces
            if piece
        )
    )


def read_cancellation(text: str) -> CancelReading:
    """M3."""
    message = _between("message", text)
    listed = re.findall(r'^(\d+): .*?"(.*)"$', _between("events", text), re.MULTILINE)
    named = [int(index) for index, title in listed if title in message]
    if "canceled" in message and len(named) == 1:
        return CancelReading(kind="cancellation", event_index=named[0])
    return CancelReading(kind="none", event_index=None)


def read_answer(text: str) -> AnswerReadings:
    """M4."""
    said = _between("answer", text)
    first = said.split(". ")[0]
    disposition = "generic"
    if re.search(_AMOUNT, first):
        disposition = "work"
    elif re.search(r"[Nn]othing to record|did not attend", said):
        disposition = "no_work"
    elif "same session" in said:
        disposition = "same_session"
    elif "Not sure" in said:
        disposition = "undecided"
    work = disposition == "work"
    fact = AnswerReading(
        disposition=disposition,  # type: ignore[arg-type]
        minutes=minutes_stated(first) if work else None,
        category=_category(first) if work else None,  # type: ignore[arg-type]
        project_mention=_mention(first) if work else None,
        quote=first,
    )
    return AnswerReadings(facts=(fact,))


def read_choice(_text: str) -> ChoiceReading:
    """M6. No development request needs one, so the answer is the safe one: none."""
    return ChoiceReading(index=None)


Reading = Callable[[str], c.Shape]
READINGS: Mapping[str, Reading] = {
    "M2": read_work,
    "M3": read_cancellation,
    "M4": read_answer,
    "M6": read_choice,
}


class Readers:
    """The models. Keeps each call, so that a test can see what was sent. A reading may raise ModelFailure."""

    def __init__(self, changed: Mapping[str, Reading] | None = None) -> None:
        self._readings = {**READINGS, **(changed or {})}
        self.calls: list[ModelCall] = []

    def ask[OutputT: c.Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        self.calls.append(call)
        read = self._readings[call.call_id](call.input)
        assert isinstance(read, output)
        return ModelReply[OutputT](output=read, model="pattern", input_tokens=0, output_tokens=0)


def fails(call_id: Any) -> Reading:
    def read(_text: str) -> c.Shape:
        raise ModelFailure(call_id, "timeout")

    return read


# ---------- one run ----------
def week_of(task: Json) -> date | None:
    """What the Router would read in the request."""
    found = re.search(r"\d{4}-\d\d-\d\d", task["utterance"])
    return date.fromisoformat(found[0]) if found else None


def agents(models: Readers, internal: InternalCodes, as_of: str) -> Agents:
    def frame(task: Any) -> Framed:
        read = c.RequestFrame(
            task_id=task["task_id"],
            employee_id=task["employee_id"],
            received_at=datetime.fromisoformat(task["received_at"]),
            as_of=date.fromisoformat(as_of),
            intent=c.TimesheetIntent(week_start=week_of(task)),
        )
        return Framed(read)

    return Agents(
        frame=frame,
        specs={"timesheet": timesheet_spec(GOVERNING, internal)},
        policy=POLICY,
        models=models,
        evidence={"timesheet": evidence(models)},
    )


def given_to(world: Json, models: Readers) -> Agents:
    names = _new_names() if INTERNAL[0] not in world["codes"] else {}
    admin, training = (names.get(code, code) for code in INTERNAL)
    return agents(models, InternalCodes(admin=admin, training=training), world["as_of"])


class Ran:
    """One request, run on a fresh service and a fresh state folder."""

    def __init__(
        self,
        folder: Path,
        task_id: str,
        *,
        world: Json = WORLD,
        labels: Json = LABELS,
        readings: Mapping[str, Reading] | None = None,
        models: Readers | None = None,  # in place of the pattern readers
        filed: Json | None = None,  # a timesheet that is there before the run
    ) -> None:
        for name in ("world", "state"):
            (folder / name).mkdir()
        (folder / "world" / "dataset.json").write_text(json.dumps(world), encoding="utf-8")
        [task] = [each for each in world["tasks"] if each["task_id"] == task_id]
        self.models = models or Readers(readings)
        with serving(folder / "mock.sqlite", folder / "world") as mock:
            if filed is not None:  # the mock serves the timesheets of its state file, and none of its data
                _file(mock.state, filed)
            self.report: Report = run_task(
                task, given_to(world, self.models), settings(mock, folder / "state", world)
            )
        self.mock: Mock = mock
        self.state = folder / "state"
        self.outcome: Any = self.report.outcome
        scored = CHECKER.evaluate(
            world, labels, [self.outcome.model_dump(mode="json")], CHECKER.State(mock.state)
        )
        [row] = [each for each in scored["per_task"] if each["task_id"] == task_id]
        self.checks: Json = row["checks"]
        self.failed = [check for check, passed in self.checks.items() if not passed]
        self.metrics: Json = scored["metrics"]
        self.red = {name: scored["metrics"][name] for name in RED_LINES}

    def asked(self) -> list[str]:
        """What the employee was asked about, as the service recorded it."""
        return [
            str(row["detail"]["about"]) for row in self.mock.audit() if row["event"] == "employee_question"
        ]

    def reads(self, *ends: str) -> list[int]:
        """How often the service served each route, by its own record."""
        with closing(sqlite3.connect(self.mock.state)) as db:
            rows = db.execute("SELECT detail FROM audit WHERE event = 'read'").fetchall()
        paths = [str(json.loads(detail)["path"]) for (detail,) in rows]
        return [sum(path.endswith(end) for path in paths) for end in ends]

    def minutes(self) -> dict[tuple[str, str], int]:
        """What the outcome counts, by day and code."""
        return {(str(e.day), e.code): e.minutes for e in self.outcome.facts.entries}


def _file(state: Path, sheet: Json) -> None:
    row = (sheet["timesheet_id"], "timesheet", json.dumps(sheet))
    with closing(sqlite3.connect(state)) as db, db:
        db.execute("INSERT INTO records(record_id, system, body) VALUES (?, ?, ?)", row)


# ---------- the same world under other names ----------
_THIRD = ("", "side", "gate", "field", "ridge", "brook", "wood")
_HOLDS = ("Hold", "Hold - tbc", "Blocked")


def _new_names() -> dict[str, str]:
    """Another name for every employee, project, code, client, title and ID of the world."""
    ids: set[str] = set()
    names: set[str] = set()
    emails = set(re.findall(r"[\w.]+@[\w.]+", json.dumps(WORLD)))
    for kind in ("employees", "clients", "projects", "codes", "assignments", "events", "notes", "messages"):
        ids |= set(WORLD[kind])
    ids |= {*WORLD["travel_requests"], *WORLD["answers"], *WORLD["resources"], *WORLD["groups"]}
    ids |= {*(task["task_id"] for task in WORLD["tasks"]), *WORLD["reserved_ids"].values()}
    for row in WORLD["employees"].values():
        names.add(row["name"])
    for row in WORLD["clients"].values():
        names |= {row["name"], row["name"].split()[0]}
    for row in WORLD["projects"].values():
        names |= {row["name"], *row["aliases"]}
    names |= {row["title"] for row in WORLD["events"].values()} - set(_HOLDS)
    # Ordinary words: the airlock takes a word that ends in digits for a password.
    words = iter([(a, b, c_) for c_ in _THIRD for a in FIRST for b in SECOND])
    found = {name: "{} {}{}".format(*next(words)) for name in sorted(names)}
    found |= {each: "{}{}{}".format(*next(words)) for each in sorted(ids)}
    found |= {each: "{}{}{}@post.example".format(*next(words)) for each in sorted(emails)}
    return found


def renamed(value: Json) -> Json:
    """In one pass, the longest name first, so that no new name is renamed again."""
    names = _new_names()
    written = {json.dumps(name)[1:-1]: json.dumps(new)[1:-1] for name, new in names.items()}
    pattern = re.compile("|".join(re.escape(name) for name in sorted(written, key=len, reverse=True)))
    text = pattern.sub(lambda hit: written[hit[0]], json.dumps(value))
    found: Json = json.loads(text, object_hook=_entries_in_order)
    return found


def _entries_in_order(row: Json) -> Json:
    """The mock and the checker compare entries sorted by day and code, and the codes have new names."""
    if "entries" in row:
        row["entries"] = sorted(row["entries"], key=lambda entry: (entry["day"], entry["code"]))
    return row


def new_name(name: str) -> str:
    return _new_names()[name]


# ---------- a run that is stopped ----------
def killed_then_run_again(
    folder: Path,
    task_id: str,
    after: str,
    *,
    world: Json = WORLD,
    then: Json = WORLD,
    readings: Mapping[str, Reading] | None = None,
    then_readings: Mapping[str, Reading] | None = None,
) -> tuple[Report, Mock]:
    """Stops the first run when the node `after` has ended. The second is a new run on the same state, on a
    service that then holds the world `then`."""
    for name, held in (("world", world), ("then", then)):
        (folder / name).mkdir()
        (folder / name / "dataset.json").write_text(json.dumps(held), encoding="utf-8")
    [task] = [each for each in world["tasks"] if each["task_id"] == task_id]
    given = given_to(world, Readers(readings))
    with (
        serving(folder / "mock.sqlite", folder / "world") as mock,
        task_run(task, given, settings(mock, folder / "state", world)) as running,
        suppress(Killed),
    ):
        bodies = running.bodies()
        ends: Callable[[TaskState], Update] = getattr(bodies, after)

        def die(state: TaskState) -> Update:
            ends(state)
            raise Killed

        running.run(running.graph(replace(bodies, **{after: die})))
    with serving(folder / "mock.sqlite", folder / "then") as mock:
        again = given_to(then, Readers(then_readings))
        return run_task(task, again, settings(mock, folder / "state", then)), mock
