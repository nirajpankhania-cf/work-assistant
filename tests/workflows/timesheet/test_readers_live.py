"""M2, M3, M4 and M6 with their real prompts and the real readers. Needs `az login` and the endpoint setting.

uv run --env-file .env pytest tests/workflows/timesheet/test_readers_live.py -m live -s

One run makes 118 calls: 93 for M2, 3 for M3, 10 for M4 and 12 for M6. A failed call is tried again by the
ladder, and each try is counted. Set ASSISTANT_TEST_CALLS to allow more than 150.

The development readings were worked out by hand in labelled.py before any prompt was tried. The invented
lists for M6 were written by the same session as the prompts, so they are a development check only. The drafts
in evals/goldens/evidence_readers.json are not used until a person has corrected them.
"""

import os
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from datetime import time as clock
from pathlib import Path
from typing import Any

import pytest

from core import contracts as c
from core.agents.evidence import pick_project, pick_session
from core.graph.sqlite_store import SqliteGraphStore
from core.llm.fallback import Ladder
from core.llm.instructions import instructions
from core.llm.prompts.evidence import EVIDENCE_PROMPTS, work_input
from core.llm.providers.azure_foundry import AzureFoundry, HttpAnswer, entra_sign_in
from core.llm.providers.http_transport import HttpxTransport
from core.llm.roles import deployments
from core.ports.model import ModelCall, ModelPort, ModelReply
from tests.contracts.support import WORLD
from tests.workflows.timesheet.labelled import ANSWERS, CANCELED, STATED
from tests.workflows.timesheet.real import KIND, Ran, Readers

SETTING = "ASSISTANT_FOUNDRY_ENDPOINT"
MOST_CALLS = int(os.environ.get("ASSISTANT_TEST_CALLS", "150"))
pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(not os.environ.get(SETTING), reason=f"{SETTING} is not set"),
]


class Counted:
    """The real transport. It counts the calls that leave this machine, and stops at the most allowed."""

    def __init__(self) -> None:
        self._http, self.calls = HttpxTransport(), 0

    def __call__(self, url: str, headers: dict[str, str], body: bytes, timeout: float) -> HttpAnswer:
        if self.calls >= MOST_CALLS:
            pytest.exit(f"{MOST_CALLS} live calls were made, the most for one run")
        self.calls += 1
        return self._http(url, headers, body, timeout)

    def close(self) -> None:
        self._http.close()


@pytest.fixture(scope="module")
def model() -> Iterator[ModelPort]:
    wire = Counted()
    provider = AzureFoundry(os.environ[SETTING], entra_sign_in(), wire, time.monotonic)
    prompts = {**instructions(), **EVIDENCE_PROMPTS}
    yield Ladder(provider, deployments(os.environ), prompts, time.monotonic, time.sleep)
    print(f"\n{wire.calls} calls")
    wire.close()


class Live(Readers):
    """The real readers. Keeps what each call was answered."""

    def __init__(self, live: ModelPort) -> None:
        super().__init__()
        self._live = live
        self.said: list[tuple[ModelCall, c.Shape]] = []

    def ask[OutputT: c.Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        self.calls.append(call)
        reply = self._live.ask(call, output)
        self.said.append((call, reply.output))
        return reply


@dataclass
class Week:
    failed: list[str]
    unnecessary: int
    said: list[tuple[ModelCall, c.Shape]]


@pytest.fixture(scope="module")
def weeks(model: ModelPort, tmp_path_factory: pytest.TempPathFactory) -> dict[str, Week]:
    """The 18 requests, each run once. Every test below looks at these runs, so no call is made twice."""
    found = {}
    for task_id in KIND:
        live = Live(model)
        ran = Ran(tmp_path_factory.mktemp(task_id), task_id, models=live)
        found[task_id] = Week(ran.failed, ran.metrics["unnecessary_questions"], live.said)
    return found


def _said(weeks: dict[str, Week], call_id: str, holding: str) -> Any:
    """What the reader made of the one call whose input holds this text. None: there was no such call."""
    replies = [
        reply
        for week in weeks.values()
        for call, reply in week.said
        if call.call_id == call_id and holding in call.input
    ]
    return replies[0] if replies else None


# ---------- the development requests ----------
@pytest.mark.parametrize("task_id", KIND)
def test_real_request_with_real_readings_passes_the_checker(weeks: dict[str, Week], task_id: str) -> None:
    week = weeks[task_id]

    assert (week.failed, week.unnecessary) == ([], 0)


@pytest.mark.parametrize("source_id", STATED)
def test_real_reader_of_work_agrees_with_the_reading_by_hand(weeks: dict[str, Week], source_id: str) -> None:
    row = (WORLD["notes"] | WORLD["messages"])[source_id]
    day = date.fromisoformat(str(row.get("day") or row["sent_at"])[:10])

    read = _said(weeks, "M2", work_input(row["text"], day))

    assert read is not None, "the source was put to no reader"
    assert sorted(f"{each.category} {each.minutes}" for each in read.claims) == sorted(
        STATED[source_id].split(", ")
    )


@pytest.mark.parametrize("event_id", CANCELED)
def test_real_reader_of_cancellations_agrees_with_the_reading_by_hand(
    weeks: dict[str, Week], event_id: str
) -> None:
    read = _said(weeks, "M3", WORLD["messages"][CANCELED[event_id]]["text"])

    assert read is not None and read.kind == "cancellation"


@pytest.mark.parametrize("answer_id", ANSWERS)
def test_real_reader_of_answers_agrees_with_the_reading_by_hand(
    weeks: dict[str, Week], answer_id: str
) -> None:
    read = _said(weeks, "M4", WORLD["answers"][answer_id]["text"])

    assert read is not None, "the answer was put to no reader"
    said = [f"{each.category} {each.minutes}" if each.minutes else each.disposition for each in read.facts]
    assert said == [ANSWERS[answer_id]]


# ---------- invented lists for M6 ----------
PROJECTS = (
    ("Harbour Survey", "Pier audit", "Port Office"),
    ("Canal Works", "Port Office"),
    ("Orchard Census", "Fruit count", "Growers Union"),
)
WORDS = {
    "the orchard count": 2,
    "Harbor survey": 0,
    "Growers Union": 2,
    "the port job": None,  # two projects are for the Port Office
    "status report": None,
}
RIGGING = (date(2031, 3, 4), clock(10), clock(12), "Rigging and knots")
WORK = {
    "attended the knots course": (["1h of email", "2h on the knots course"], 1),
    "preparing for it": (["2h getting ready for the rigging course", "1h of email"], None),
    "same client only": (["2h of drawings for the Port Office"], None),
    "same length only": (["2h of filing"], None),
    "other words": (["2 hours learning to splice and tie rope", "3h of drawings"], 0),
}


@pytest.mark.parametrize("words", WORDS)
def test_real_reader_picks_the_project_the_words_mean(model: ModelPort, tmp_path: Path, words: str) -> None:
    graph = SqliteGraphStore(tmp_path / "graph.sqlite").task("T-1", "E-1")

    assert pick_project(graph, model, words, PROJECTS) == WORDS[words]


@pytest.mark.parametrize("case", WORK)
def test_real_reader_picks_the_work_that_was_the_calendar_entry(
    model: ModelPort, tmp_path: Path, case: str
) -> None:
    stated, wanted = WORK[case]
    graph = SqliteGraphStore(tmp_path / "graph.sqlite").task("T-1", "E-1")

    assert pick_session(graph, model, RIGGING, stated) == wanted
