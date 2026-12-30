"""Stand-in readers for a generated world, for a machine with no model access.

A SCORE MADE WITH THEM SAYS NOTHING ABOUT THE MODELS. They are the patterns and labels of
tests/command/readings.py, which know the development world only. So a renamed text is translated back, read
there, and the reading is translated forward. It shows that the code between the readings and the output file
works in a world that it has not seen.

`assistant run` plays back a recording. A recording is keyed by the exact input, so one pass over the new
world makes it.
"""

import json
from datetime import date
from pathlib import Path

from assistant.agents import agents_for
from core.contracts import Shape
from core.gateway.client import read_queue
from core.llm.instructions import instructions
from core.llm.recording import Recorder
from core.llm.roles import deployments
from core.ports.model import ModelCall, ModelReply
from core.run.task import run_task
from evals.worlds.names import Json, Names
from tests.command.readings import Readings, request_in
from tests.contracts.support import WORLD
from tests.joined.mock import serving
from tests.workflows.travel.real import settings


class StandIn:
    def __init__(self, names: Names) -> None:
        self._names, self._back, self._readings = names, names.back(), Readings()
        self.sent: list[str] = []  # what the product gave to a model, as it gave it

    def ask[OutputT: Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        self.sent.append(call.input)
        said = self._back.rename(call.input)
        if call.call_id == "M1":
            said = _request_in(request_in(said))
        reply = self._readings.ask(call.model_copy(update={"input": said}), output)
        read = json.dumps(self._names.rename(reply.output.model_dump(mode="json")))
        return reply.model_copy(update={"output": output.model_validate_json(read)})


def _request_in(said: str) -> str:
    """The development request that the text starts with. The adversarial world adds to the end of some."""
    requests = [task["utterance"] for task in WORLD["tasks"] if said.startswith(task["utterance"])]
    return max(requests, key=len, default=said)


def record(world: Json, data: Path, names: Names, folder: Path) -> Path:
    """Works each request once on a mock of its own, and keeps what the readers said and were sent."""
    folder.mkdir()
    path, reader = folder / "replies.jsonl", StandIn(names)
    path.touch()
    models = Recorder(reader, path, deployments({}), instructions())
    agents = agents_for(models, date.fromisoformat(world["as_of"]), world["policies"], wait=lambda _: None)
    with serving(folder / "mock.sqlite", data) as mock:
        for task in read_queue(mock.url)["tasks"]:
            run_task(task, agents, settings(mock, folder / "state", world))
    (folder / "sent.json").write_text(json.dumps(reader.sent, ensure_ascii=False), encoding="utf-8")
    return path
