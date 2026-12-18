"""Record live model replies and play them back, for repeatable evals. Never for the holdout (§9.1)."""

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path

from core.contracts import Shape
from core.llm.roles import chain
from core.llm.schemas import output_schema
from core.ports.model import CallId, ModelCall, ModelFailure, ModelPort, ModelReply, Role


class ReplayError(Exception):
    """A replay that cannot go on. Not a ModelFailure, so no fallback hides it."""


def _key(
    call: ModelCall,
    output: type[Shape],
    roles: Mapping[Role, str],
    prompts: Mapping[tuple[CallId, str], str],
) -> str:
    """Everything that decides the reply. A hash, so the file does not hold what the employee wrote."""
    parts = [
        call.model_dump(mode="json"),
        chain(call.role, roles),
        prompts.get((call.call_id, call.prompt_version)),
        output_schema(output),
    ]
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


class Recorder:
    """Passes each call to the live model and adds what came back to the file."""

    def __init__(
        self,
        live: ModelPort,
        path: Path,
        roles: Mapping[Role, str],
        prompts: Mapping[tuple[CallId, str], str],
    ) -> None:
        self._live, self._path, self._roles, self._prompts = live, path, roles, prompts

    def ask[OutputT: Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        row: dict[str, object] = {"key": _key(call, output, self._roles, self._prompts)}
        try:
            reply = self._live.ask(call, output)
        except ModelFailure as failure:
            self._add({**row, "failure": failure.kind})
            raise
        self._add({**row, **reply.model_dump(mode="json")})
        return reply

    def _add(self, row: dict[str, object]) -> None:
        with self._path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(row) + "\n")


class Replay:
    def __init__(
        self,
        path: Path,
        service_url: str,
        roles: Mapping[Role, str],
        prompts: Mapping[tuple[CallId, str], str],
    ) -> None:
        self._roles, self._prompts = roles, prompts

    def ask[OutputT: Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        raise NotImplementedError
