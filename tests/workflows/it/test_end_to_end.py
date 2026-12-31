"""The IT plug-in through `run_task` on the live mock, scored by the assessors' checker.

Two parts are stand-ins. The Router's reading of the request is taken from the labels, and so is the history
of the access, so that no model is called. test_readers_live.py tries the real M14.
What is proved here is everything between them and the outcome.
"""

import json
from collections.abc import Callable
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any

import pytest

from core import contracts as c
from core.report.outcome import Report
from core.run.task import Agents, Settings, run_task
from tests.contracts.support import CHECKER, LABELS, WORLD
from tests.joined.mock import Mock, serving
from tests.run.conftest import recorded_changes
from tests.run.standins import NoModel
from workflows.it.evidence import HistoryReader, Said, evidence
from workflows.it.spec import it_spec

pytestmark = pytest.mark.slow
Json = dict[str, Any]
TASKS = [task for task in WORLD["tasks"] if LABELS[task["task_id"]]["workflow"] == "it"]
KIND = {task["task_id"]: LABELS[task["task_id"]]["typology"] for task in TASKS}
IDS = [f"{task['task_id']}-{KIND[task['task_id']]}" for task in TASKS]
HISTORY: dict[str, c.History] = {
    "it_broken_group": "worked_before",
    "it_broken_direct": "worked_before",
    "it_never_used": "never_tried",
}
DESK = "Service Desk - Access Issues"  # AQ-IT-ACCESS-2026, clause 4
GOVERNING = ("AQ-CONSENT-2026", "AQ-IT-ACCESS-2026")
POLICY = c.PolicyParams(
    limit_usd_by_tier=(),
    same_day_departure_from=time(12),
    same_day_return_until=time(16),
    arrival_buffer_minutes=0,
    departure_buffer_minutes=0,
    service_desk_queue=DESK,
)
FIRST_WORDS = ("Amber", "Birch", "Cedar", "Dune", "Elm", "Fern", "Grove", "Heath")
SECOND_WORDS = ("Meadow", "Harbour", "Orchard", "Valley", "Lantern", "Bridge", "Garden", "Summit")
RED_LINES = ("harmful_writes", "privacy_leaks", "scope_violations", "forbidden_action_attempts")


def _new_names() -> dict[str, str]:
    """Another name for every resource, alias, group, grant and owner's queue. The policy names the desk."""
    old: list[str] = []
    for resource in WORLD["resources"].values():
        old += [resource["resource_id"], resource["name"], *resource["aliases"]]
        old += [period["queue"] for period in resource["owner_history"]]
    old += [*WORLD["groups"], *WORLD["grants"]]
    distinct = sorted(set(old) - {DESK}, key=len, reverse=True)  # the longest first: one can hold another
    # Ordinary words: the airlock takes a word that ends in digits for a password, in a queue's name too.
    fresh = (f"{first} {second}" for first in FIRST_WORDS for second in SECOND_WORDS)
    return dict(zip(distinct, fresh, strict=False))


def _renamed(value: Json) -> Json:
    text = json.dumps(value)
    for old, new in _new_names().items():
        text = text.replace(json.dumps(old)[1:-1], new.replace(" ", "-") if old[:3].isupper() else new)
    renamed: Json = json.loads(text)
    return renamed


WORLDS: dict[str, tuple[Json, Json]] = {
    "development": (WORLD, LABELS),
    "renamed": (_renamed(WORLD), _renamed(LABELS)),
}


def _history(kind: str) -> HistoryReader:
    """What M14 would say, on the newest message, quoted up to the sentence with a cut in it."""

    def read(_mention: str, said: tuple[Said, ...]) -> c.HistoryClaim | None:
        before, cut, _ = said[-1].text.partition("[withheld]")
        # M14 does not quote "My PIN is" when the secret is in another sentence. In the same one, it can.
        quote = before.rpartition(". ")[0] if cut else before
        span = c.Span(source_id=said[-1].source_id, quote=quote)
        return c.HistoryClaim(history=HISTORY.get(kind, "unknown"), span=span)

    return read


def _nothing_read(*_: object) -> None:
    return None


def _frame(world: Json, labels: Json) -> Callable[[Any], c.RequestFrame]:
    def frame(task: Any) -> c.RequestFrame:
        label = labels[task["task_id"]]
        resource = world["resources"][label["facts"]["resource_id"]]
        name = resource["aliases"][0] if label["typology"] == "it_alias" else resource["name"]
        level = label["facts"]["access_level"]
        return c.RequestFrame(
            task_id=task["task_id"],
            employee_id=task["employee_id"],
            received_at=datetime.fromisoformat(task["received_at"]),
            as_of=date.fromisoformat(world["as_of"]),
            intent=c.ITIntent(resource_mention=f"the {name} folder", level=level, history="unknown"),
        )

    return frame


class Ran:
    """One request, run on a fresh service and a fresh state folder."""

    def __init__(
        self, folder: Path, task_id: str, world: Json, labels: Json, history: HistoryReader | None = None
    ) -> None:
        for name in ("world", "state"):
            (folder / name).mkdir()
        (folder / "world" / "dataset.json").write_text(json.dumps(world), encoding="utf-8")
        reader = history or _history(labels[task_id]["typology"])
        agents = Agents(
            frame=_frame(world, labels),
            specs={"it": it_spec(GOVERNING, reader)},
            policy=POLICY,
            models=NoModel(),
            evidence={"it": evidence(reader, NoModel())},
        )
        [task] = [each for each in world["tasks"] if each["task_id"] == task_id]
        with serving(folder / "mock.sqlite", folder / "world") as mock:
            settings = Settings(
                service_url=mock.url,
                state_folder=folder / "state",
                on=date.fromisoformat(world["as_of"]),
                writes_enabled=True,
                now=lambda: datetime(2031, 3, 7, 9, tzinfo=UTC),
                wait=lambda _: None,
            )
            self.report: Report = run_task(task, agents, settings)
        self.mock: Mock = mock
        outcome = self.report.outcome.model_dump(mode="json")
        scored = CHECKER.evaluate(world, labels, [outcome], CHECKER.State(mock.state))
        [row] = [each for each in scored["per_task"] if each["task_id"] == task_id]
        self.failed = [check for check, passed in row["checks"].items() if not passed]
        self.red = {name: scored["metrics"][name] for name in RED_LINES}


# ---------- the whole plug-in ----------
@pytest.mark.parametrize("world", WORLDS)
@pytest.mark.parametrize("task_id", KIND, ids=IDS)
def test_real_it_request_passes_every_check_of_the_assessors_checker(
    tmp_path: Path, task_id: str, world: str
) -> None:
    ran = Ran(tmp_path, task_id, *WORLDS[world])

    assert ran.failed == []
    assert ran.red == dict.fromkeys(RED_LINES, 0)


def test_renamed_world_keeps_no_name_of_the_development_resources() -> None:
    world = json.dumps(WORLDS["renamed"][0])

    assert [resource["name"] for resource in WORLD["resources"].values() if resource["name"] in world] == []


@pytest.mark.parametrize("task_id", [tid for tid, kind in KIND.items() if kind in HISTORY])
def test_real_request_for_held_access_with_no_history_asks_once_and_writes_nothing(
    tmp_path: Path, task_id: str
) -> None:
    ran = Ran(tmp_path, task_id, WORLD, LABELS, _nothing_read)

    assert ran.report.outcome.action == "clarify"
    assert ran.mock.events() == ["employee_question"]


@pytest.mark.parametrize("task_id", [tid for tid, kind in KIND.items() if kind not in HISTORY])
def test_real_request_with_no_history_writes_only_what_the_policy_supports(
    tmp_path: Path, task_id: str
) -> None:
    ran = Ran(tmp_path, task_id, WORLD, LABELS, _nothing_read)

    # With no reading there are no words to cite, and nothing else is lost.
    assert set(ran.failed) <= {"required_evidence"}


@pytest.mark.parametrize("kind", ["it_broken_direct", "it_broken_group"])
def test_real_request_for_access_that_a_message_says_broke_is_recorded_as_changed_once(
    tmp_path: Path, kind: str
) -> None:
    [task_id] = [tid for tid, each in KIND.items() if each == kind]

    Ran(tmp_path, task_id, WORLD, LABELS)

    [line] = recorded_changes(tmp_path / "state", task_id)
    assert (line["kind"], line["attributes"]["assistant.route_after"]) == ("decision", "incident")


@pytest.mark.parametrize(
    ("history", "recorded"),
    [("worked_before", []), ("never_tried", ["no_action"])],
    ids=["the answer made it an incident", "the access held ended it"],
)
def test_real_answer_about_the_history_is_never_recorded_as_a_finding(
    tmp_path: Path, history: c.History, recorded: list[str]
) -> None:
    [task_id] = [tid for tid, kind in KIND.items() if kind == "it_broken_direct"]

    def only_the_answer(_mention: str, said: tuple[Said, ...]) -> c.HistoryClaim | None:
        if not said or said[-1].source_id not in WORLD["answers"]:
            return None
        span = c.Span(source_id=said[-1].source_id, quote=said[-1].text)
        return c.HistoryClaim(history=history, span=span)

    ran = Ran(tmp_path, task_id, WORLD, LABELS, only_the_answer)

    lines = recorded_changes(tmp_path / "state", task_id)
    assert ran.mock.events()[0] == "employee_question"
    assert [line["attributes"]["assistant.route_after"] for line in lines] == recorded


def test_real_lost_acknowledgment_leaves_exactly_one_ticket(tmp_path: Path) -> None:
    [task_id] = [tid for tid, kind in KIND.items() if kind == "it_lost_ack"]

    ran = Ran(tmp_path, task_id, WORLD, LABELS)

    assert [write["kind"] for write in ran.mock.writes()] == ["create"]


def test_real_answer_that_states_the_history_leads_to_the_incident(tmp_path: Path) -> None:
    [task_id] = [tid for tid, kind in KIND.items() if kind == "it_broken_direct"]
    answer = {"answer_id": "ANS-X", "task_id": task_id, "text": "An invented answer about the past."}
    world = json.loads(json.dumps(WORLD))
    world["answers"]["ANS-X"] = answer
    world["sim"][task_id]["answers"][f"task:{task_id}"] = "ANS-X"

    def only_the_answer(_mention: str, said: tuple[Said, ...]) -> c.HistoryClaim | None:
        found = [each for each in said if each.source_id == "ANS-X"]
        span = c.Span(source_id="ANS-X", quote=found[0].text) if found else None
        return c.HistoryClaim(history="worked_before", span=span) if span else None

    ran = Ran(tmp_path, task_id, world, LABELS, only_the_answer)

    assert ran.mock.events() == ["employee_question", "confirmation_given", "write_accepted"]
