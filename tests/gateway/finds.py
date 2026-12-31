"""A stand-in for M9: it quotes the one secret of each text it was told of, and finds none elsewhere."""

import json
from collections.abc import Mapping

from core.contracts import Shape
from core.ports.model import FailureKind, ModelCall, ModelFailure, ModelReply


class FindsSecrets:
    def __init__(self, secrets: Mapping[str, str]) -> None:
        self._secrets = secrets  # by text
        self.fails: FailureKind | None = None
        self.read: list[str] = []  # each text it was asked about

    def ask[OutputT: Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        assert call.call_id == "M9"
        [sent] = json.loads(call.input)
        self.read.append(sent["text"])
        if self.fails is not None:
            raise ModelFailure(call.call_id, self.fails)
        quote = self._secrets.get(sent["text"])
        found = [{"text": 1, "quote": quote}] if quote else []
        read = output.model_validate_json(json.dumps({"secrets": found}))
        return ModelReply[OutputT](output=read, model="scripted", input_tokens=0, output_tokens=0)
