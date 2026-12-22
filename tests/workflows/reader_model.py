"""A model that answers with what the test gives it, and keeps what it was asked."""

import json
from typing import Any

from core.contracts import Shape
from core.ports.model import ModelCall, ModelFailure, ModelReply


class Model:
    def __init__(self, answer: dict[str, Any] | None) -> None:
        self._answer, self.asked = answer, list[ModelCall]()

    def ask[OutputT: Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        self.asked.append(call)
        if self._answer is None:
            raise ModelFailure(call.call_id, "timeout")
        read = output.model_validate_json(json.dumps(self._answer))
        return ModelReply[OutputT](output=read, model="fake", input_tokens=1, output_tokens=1)
