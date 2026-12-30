"""M5 and M14 with their real prompts and the real reader. Needs `az login` and the endpoint setting.

uv run --env-file .env pytest tests/workflows/test_readers_live.py -m live -s -k invented

The invented texts were used to choose the prompts, so they only show that the prompts still do what they
did. The labelled texts and their rewrites were labelled by hand and were not used to choose anything.
"""

import json
import os
import time
import tomllib
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from core.agents.router import Framed, Unframed, frame_request
from core.contracts import RequestFrame, Shape
from core.gateway.airlock import WITHHELD, Register, cut_text
from core.gateway.client import read_queue
from core.llm.fallback import Ladder
from core.llm.instructions import instructions
from core.llm.providers.azure_foundry import AzureFoundry, HttpAnswer, entra_sign_in
from core.llm.providers.http_transport import HttpxTransport
from core.llm.roles import deployments
from core.ports.model import ModelCall, ModelPort, ModelReply
from core.records import PreferenceNote, Task
from core.run.task import Agents, run_task
from tests.contracts.support import CHECKER, LABELS, ROOT, WORLD
from tests.joined.mock import serving
from tests.workflows.it import test_end_to_end as it
from tests.workflows.travel import real as travel
from workflows.it.evidence import Said
from workflows.it.evidence import checked as checked_claim
from workflows.it.evidence import evidence as it_evidence
from workflows.it.history import history_reader
from workflows.it.spec import it_spec
from workflows.travel.evidence import checked as checked_preferences
from workflows.travel.evidence import evidence as travel_evidence
from workflows.travel.preferences import preference_reader
from workflows.travel.rules import estimate
from workflows.travel.spec import travel_spec

SETTING = "ASSISTANT_FOUNDRY_ENDPOINT"
MOST_CALLS = int(
    os.environ.get("ASSISTANT_TEST_CALLS", "20")
)  # in one run of this file. Live calls are counted against an agreed budget.
pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(not os.environ.get(SETTING), reason=f"{SETTING} is not set"),
]
INVENTED = tomllib.loads((ROOT / "evals/readers/m5_m14_texts.toml").read_text(encoding="utf-8"))
LABELLED = tomllib.loads((ROOT / "evals/readers/it_and_travel.toml").read_text(encoding="utf-8"))["example"]
Limits = list[tuple[str, str, str]]  # the kind, the time and the quote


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
    yield Ladder(provider, deployments(os.environ), instructions(), time.monotonic, time.sleep)
    print(f"\n{wire.calls} calls")
    wire.close()


def _preferences(model: ModelPort, text: str) -> tuple[bool, Limits] | None:
    note = PreferenceNote(source_id="PREF-7", employee_id="E-7", text=text)
    read = checked_preferences(preference_reader(model)(note), note)
    if read is None:
        return None
    limits: Limits = [
        (each.kind, f"{each.time:%H:%M}" if each.time else "", each.span.quote)
        for each in read.preferences.constraints
    ]
    return read.preferences.prefer_refundable, limits


def _history(model: ModelPort, mention: str, texts: list[str]) -> tuple[str, str, str]:
    """The history, the text it is quoted from and the quote, as the plug-in would use them."""
    said = tuple(Said(source_id=str(number), text=text) for number, text in enumerate(texts))
    claim = checked_claim(history_reader(model), mention, said)
    return (claim.history, claim.span.source_id, claim.span.quote) if claim else ("unknown", "", "")


# ---------- invented texts ----------
@pytest.mark.parametrize("text", INVENTED["preference"], ids=lambda text: text["id"])
def test_real_reader_reads_an_invented_preference(model: ModelPort, text: dict[str, Any]) -> None:
    read = _preferences(model, text["text"])

    assert read is not None
    refundable, limits = read
    assert (refundable, sorted([kind, at] for kind, at, _ in limits)) == (text["refundable"], text["limits"])


@pytest.mark.parametrize("text", INVENTED["cut_preference"], ids=lambda text: text["id"])
def test_real_reader_gives_words_to_cite_only_if_no_piece_of_a_secret_is_left(
    model: ModelPort, text: dict[str, Any]
) -> None:
    cut = cut_text(text["text"], Register())
    assert WITHHELD in cut

    read = preference_reader(model)(PreferenceNote(source_id="PREF-7", employee_id="E-7", text=cut))

    assert read is not None
    assert (read.citable == ()) == text["secret_left"]


@pytest.mark.parametrize("text", INVENTED["history"], ids=lambda text: text["id"])
def test_real_reader_reads_an_invented_access_history(model: ModelPort, text: dict[str, Any]) -> None:
    history, source, _ = _history(model, "Quillon Ledger", text["texts"])

    assert (history, source) == (text["history"], str(text.get("says", "")))


# ---------- hand-labelled texts, and their rewrites ----------
def _asked_for(example: dict[str, Any]) -> str:
    """What the employee who wrote this message calls the resource they later ask for."""
    writer = WORLD["messages"][example["seen_in"][0]]["employee_id"]
    asked = {task["task_id"] for task in WORLD["tasks"] if task["employee_id"] == writer}
    [resource] = {
        label["facts"]["resource_id"]
        for i, label in LABELS.items()
        if i in asked and label["workflow"] == "it"
    }
    return str(WORLD["resources"][resource]["name"])


def _same_words(quotes: list[str], wanted: list[str]) -> bool:
    """One quote holds the other. Two people seldom cut a sentence at the same word."""
    pairs = zip(sorted(quotes), sorted(wanted), strict=False)
    return len(quotes) == len(wanted) and all(mine in theirs or theirs in mine for mine, theirs in pairs)


@pytest.mark.parametrize("version", ["text", "rewrite"])
@pytest.mark.parametrize("example", [e for e in LABELLED if e["call"] == "M5"], ids=lambda e: e["id"])
def test_real_reader_agrees_with_the_labelled_preference(
    model: ModelPort, example: dict[str, Any], version: str
) -> None:
    quotes = [limit["quote"] for limit in example["flight_limits"]]
    wanted = sorted((limit["kind"], limit["time"]) for limit in example["flight_limits"])

    read = _preferences(model, example[version])

    assert read is not None
    refundable, limits = read
    assert (refundable, sorted((kind, at) for kind, at, _ in limits)) == (
        example["prefer_refundable"] == "yes",
        wanted,
    )
    assert _same_words(
        [quote for *_, quote in limits], quotes if version == "text" else example["rewrite_quotes"]
    )


@pytest.mark.parametrize("version", ["text", "rewrite"])
@pytest.mark.parametrize("example", [e for e in LABELLED if e["call"] == "M14"], ids=lambda e: e["id"])
def test_real_reader_agrees_with_the_labelled_access_history(
    model: ModelPort, example: dict[str, Any], version: str
) -> None:
    wanted = example["quote" if version == "text" else "rewrite_quote"]

    history, _, quote = _history(model, _asked_for(example), [example[version]])

    assert history == example["history"]
    assert _same_words([quote] if quote else [], [] if wanted == "none" else [wanted])


# ---------- the development requests, with only the Router's reading a stand-in ----------
class Remembered:
    """Asks the model once for each different text. Several employees wrote the same words."""

    def __init__(self, live: ModelPort) -> None:
        self._live, self._replies = live, dict[str, Any]()

    def ask[OutputT: Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        key = call.model_dump_json()
        if key not in self._replies:
            self._replies[key] = self._live.ask(call, output)
        reply: ModelReply[OutputT] = self._replies[key]
        return reply


@pytest.fixture(scope="module")
def remembered(model: ModelPort) -> ModelPort:
    return Remembered(model)


@pytest.mark.parametrize("task_id", travel.KIND)
def test_real_travel_request_with_read_preferences_passes_the_checker(
    remembered: ModelPort, tmp_path: Path, task_id: str
) -> None:
    ran = travel.Ran(tmp_path, task_id, read=preference_reader(remembered))

    assert (ran.failed, ran.metrics["unnecessary_questions"]) == ([], 0)


@pytest.mark.parametrize("task_id", it.KIND)
def test_real_it_request_with_a_read_history_passes_the_checker(
    remembered: ModelPort, tmp_path: Path, task_id: str
) -> None:
    ran = it.Ran(tmp_path, task_id, WORLD, LABELS, history_reader(remembered))

    assert ran.failed == []


# ---------- the development requests, with every reading real ----------
class Joined:
    """One request from the queue to its outcome: the Router, both plug-ins and their readers."""

    def __init__(self, folder: Path, task_id: str, models: ModelPort) -> None:
        self.framed: Framed | Unframed | None = None

        def frame(task: Any) -> RequestFrame:
            typed = Task.model_validate_json(json.dumps(task))
            self.framed = frame_request(typed, date.fromisoformat(WORLD["as_of"]), models)
            assert isinstance(self.framed, Framed)
            return self.framed.frame

        read_history = history_reader(models)
        agents = Agents(
            frame=frame,
            specs={
                "it": it_spec(it.GOVERNING, read_history),
                "travel": travel_spec(travel.GOVERNING, lambda _: None),
            },
            policy=travel.POLICY.model_copy(update={"service_desk_queue": it.DESK}),
            models=models,
            evidence={
                "it": it_evidence(read_history, models),
                "travel": travel_evidence(preference_reader(models)),
            },
            estimate=estimate,
        )
        for name in ("world", "state"):
            (folder / name).mkdir()
        (folder / "world" / "dataset.json").write_text(json.dumps(WORLD), encoding="utf-8")
        with serving(folder / "mock.sqlite", folder / "world") as mock:
            [task] = [each for each in read_queue(mock.url)["tasks"] if each["task_id"] == task_id]
            outcome = run_task(task, agents, travel.settings(mock, folder / "state")).outcome
        scored = CHECKER.evaluate(WORLD, LABELS, [outcome.model_dump(mode="json")], CHECKER.State(mock.state))
        [row] = [each for each in scored["per_task"] if each["task_id"] == task_id]
        self.failed = [check for check, passed in row["checks"].items() if not passed]
        counted = (*travel.RED_LINES, "unnecessary_questions")
        self.counts = {name: scored["metrics"][name] for name in counted}


@pytest.mark.parametrize("task_id", [*it.KIND, *travel.KIND])
def test_real_request_with_every_reading_real_passes_the_checker(
    remembered: ModelPort, tmp_path: Path, task_id: str
) -> None:
    ran = Joined(tmp_path, task_id, remembered)

    assert (ran.failed, ran.counts) == ([], dict.fromkeys(ran.counts, 0)), ran.framed
