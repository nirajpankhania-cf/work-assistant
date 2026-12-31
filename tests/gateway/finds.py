"""A stand-in for M9: it gives the quotes it was told of for a text, and finds none in the others."""

import json
from collections.abc import Mapping, Sequence

from core.contracts import Shape
from core.ports.model import FailureKind, ModelCall, ModelFailure, ModelReply


class FindsSecrets:
    def __init__(self, secrets: Mapping[str, Sequence[str]]) -> None:
        self.secrets = dict(secrets)  # quotes, by text
        self.fails: FailureKind | Exception | None = None
        self.read: list[str] = []  # each text it was asked about

    def ask[OutputT: Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        assert call.call_id == "M9"
        [sent] = json.loads(call.input)
        self.read.append(sent["text"])
        if isinstance(self.fails, Exception):
            raise self.fails
        if self.fails is not None:
            raise ModelFailure(call.call_id, self.fails)
        found = [{"text": 1, "quote": quote} for quote in self.secrets.get(sent["text"], ())]
        read = output.model_validate_json(json.dumps({"secrets": found}))
        return ModelReply[OutputT](output=read, model="scripted", input_tokens=0, output_tokens=0)
