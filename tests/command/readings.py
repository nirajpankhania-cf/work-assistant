"""What the readers say about each development request, for a run that calls no model.

STAND-INS. The Router's reading (M1) and the access history (M14) are taken from the labels, and the travel
preferences (M5) and the timesheet sources (M2, M3, M4 and M6) are found by patterns. A score made with them
says nothing about the models. It shows that everything between the readings and the output file works.
"""

import json
import re
from datetime import date
from pathlib import Path
from typing import Any

from assistant.agents import agents_for
from core.agents.router import OUTSIDE_PROMPT
from core.contracts import Shape
from core.gateway.client import read_queue
from core.llm.instructions import instructions
from core.llm.recording import Recorder
from core.llm.roles import deployments
from core.ports.model import ModelCall, ModelReply
from core.ports.service import GetRoute, ServiceRead
from core.run.queue import by_time
from core.run.task import Agents, Settings, run_task
from tests.contracts.support import LABELS, WORLD
from tests.joined.mock import Mock, serving
from tests.workflows.it.test_end_to_end import HISTORY
from tests.workflows.timesheet.real import READINGS, week_of
from tests.workflows.travel.real import intent_of, settings

CUT = "[withheld]"
# Requests of the `policy-edges` world for something else: the workflow nearest to each, and the title of the
# policy that rules it out.
SOMETHING_ELSE = {
    "Can you order me a new laptop and a second monitor?": ("it", "Hardware and peripherals"),
    "Please file my expense claim for the client dinner last week.": ("travel", "Expense claims"),
}
LISTINGS: tuple[GetRoute, ...] = ("/v1/timesheets", "/v1/travel/requests", "/v1/it/tickets")
Json = dict[str, Any]


class Readings:
    """The readers. A run works one request at a time, so M14 is about the request M1 read last."""

    def __init__(self) -> None:
        self._now: Json = {}

    def ask[OutputT: Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        if call.call_id in READINGS and call.prompt_version != OUTSIDE_PROMPT:  # M6 also picks a policy
            read = READINGS[call.call_id](call.input)
            assert isinstance(read, output)
        elif call.call_id == "M9":
            read = output.model_validate_json('{"secrets": []}')  # the patterns have cut the planted ones
        else:
            by_call = {"M1": self._request, "M5": self._preferences, "M6": self._policy, "M14": self._history}
            read = output.model_validate_json(json.dumps(by_call[call.call_id](call.input)))
        return ModelReply[OutputT](output=read, model="stand-in", input_tokens=1, output_tokens=1)

    def _request(self, asked: str) -> Json:
        asked = request_in(asked)
        if asked in SOMETHING_ELSE:
            return {**_blank(SOMETHING_ELSE[asked][0]), "coverage": "out_of_scope"}
        start = asked.partition(CUT)[0]
        self._now = next(task for task in WORLD["tasks"] if task["utterance"].startswith(start))
        return request_reading(self._now)

    def _policy(self, asked: str) -> Json:
        listed, _, said = asked.partition("\n</policies>\n")
        _, title = SOMETHING_ELSE.get(request_in(said), ("", None))
        found = title and re.search(rf"(?m)^(\d+): {re.escape(title)}$", listed)
        return {"index": int(found[1]) if found else None}

    def _preferences(self, asked: str) -> Json:
        found = re.findall(r"departing before \d\d:\d\d", asked)
        limits = [{"kind": "earliest_departure", "time": quote[-5:], "quote": quote} for quote in found]
        read = {"prefer_refundable": "prefer refundable" in asked, "limits": limits}
        if CUT not in asked:
            return read
        wish = re.search(r"- ([^\n]*refundab[^\n]*)", asked)
        return {**read, "refundable_quote": wish[1] if wish else None, "secret_left": False}

    def _history(self, asked: str) -> Json:
        texts = re.findall(r'<text number="\d+">\n(.*?)\n</text>', asked, re.DOTALL)
        history = HISTORY.get(LABELS[self._now["task_id"]]["typology"], "never_had")
        said, cut, _ = texts[-1].partition(CUT)
        # The model stops at the end of the sentence that says it. So it does not quote "My PIN is" when the
        # secret is in another sentence, as here. In the same sentence, its quote can hold those words.
        quote = said.rpartition(". ")[0] if cut else said
        return {"history": history, "text": len(texts) - 1, "quote": quote}


def _blank(workflow: str) -> Json:
    empty = ("week_words", "week_is", "week_monday", "travel_kind", "client", "city", "request_ref")
    reading: Json = {**dict.fromkeys([*empty, "resource", "level", "history"]), "workflow": workflow}
    return reading | {"coverage": "covered", "more_than_one": False}


def request_in(asked: str) -> str:
    """The employee's words, without the day and the tags that the Router puts around them."""
    _, tag, rest = asked.partition("<request>\n")
    return rest.removesuffix("\n</request>") if tag else asked


def request_reading(task: Json) -> Json:
    label = LABELS[task["task_id"]]
    reading = _blank(label["workflow"])
    if label["workflow"] == "timesheet" and (monday := week_of(task)):
        reading |= {"week_words": monday.isoformat(), "week_is": "dated"}
    if label["workflow"] == "travel":
        said = intent_of(task, WORLD, LABELS)
        reading |= {"travel_kind": said.kind, "client": said.client_mention, "city": said.city_mention}
        reading |= {"request_ref": said.request_ref_mention}
    if label["workflow"] == "it":
        resource = WORLD["resources"][label["facts"]["resource_id"]]
        names = [resource["name"], *resource["aliases"]]
        named = next(name for name in names if name in task["utterance"])
        reading |= {"resource": named, "level": label["facts"]["access_level"], "history": "unknown"}
    return reading


def work_all(mock: Mock, agents: Agents, given: Settings) -> None:
    """Works each request once, in the order of a run, because M9 reads what an earlier request saved for the
    same employee. Then it reads the saved records again, as a run that was killed after the write does."""
    for task in by_time(read_queue(mock.url)["tasks"]):
        run_task(task, agents, given)
        evidence = given.connect(mock.url, task["task_id"], task["employee_id"]).client("evidence")
        for listing in LISTINGS:
            evidence.read(ServiceRead(route=listing))


def record(folder: Path) -> Path:
    """Works every development request once on a mock of its own, and keeps what the readers said."""
    path = folder / "replies.jsonl"
    models = Recorder(Readings(), path, deployments({}), instructions())
    agents = agents_for(models, date.fromisoformat(WORLD["as_of"]), WORLD["policies"], wait=lambda _: None)
    with serving(folder / "recording.sqlite") as mock:
        work_all(mock, agents, settings(mock, folder / "recording", models=models))
    return path
