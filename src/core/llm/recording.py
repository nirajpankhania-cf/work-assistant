"""Record live model replies and play them back, for repeatable evals. Never for the holdout (§9.1)."""

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, get_args
from urllib.parse import urlsplit

from core.contracts import ContractError, Shape
from core.llm.roles import chain
from core.llm.schemas import output_schema
from core.ports.model import CallId, FailureKind, ModelCall, ModelFailure, ModelPort, ModelReply, Role

_THIS_MACHINE = ("127.0.0.1", "localhost", "::1")


class ReplayError(Exception):
    """A replay that cannot go on. Not a ModelFailure, so no fallback hides it."""


def _key(
    call: ModelCall,
    output: type[Shape],
    roles: Mapping[Role, str],
    prompts: Mapping[tuple[CallId, str], str],
) -> str:
    """Everything that decides the reply. A hash, so the file does not hold what the employee wrote."""
    prompt = prompts.get((call.call_id, call.prompt_version))
    if prompt is None:  # a live model would fail here, and a stand-in would hide it
        raise ReplayError(f"no prompt for {call.call_id} {call.prompt_version}")
    parts = [
        call.model_dump(mode="json"),
        chain(call.role, roles),
        prompt,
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
    """Plays a recording back and never calls a model. `service_url` is the service the run reads."""

    def __init__(
        self,
        path: Path,
        service_url: str,
        roles: Mapping[Role, str],
        prompts: Mapping[tuple[CallId, str], str],
    ) -> None:
        # The holdout is the assessors' service. A recording made for another world has no place there.
        if urlsplit(service_url).hostname not in _THIS_MACHINE:
            raise ReplayError("a recording is played back only against a service on this machine")
        self._roles, self._prompts = roles, prompts
        self._rows = load_recording(path)

    def ask[OutputT: Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        """Raises ReplayError when the call was not recorded exactly as it is now."""
        row = self._rows.get(_key(call, output, self._roles, self._prompts))
        if row is None:
            raise ReplayError(f"no reply recorded for {call.call_id}")
        if "failure" in row:
            raise ModelFailure(call.call_id, row["failure"])
        reply = _reply(row, output)
        if reply is None:
            raise ReplayError(f"the reply recorded for {call.call_id} does not fit its shape")
        return reply


def load_recording(path: Path) -> dict[str, dict[str, Any]]:
    """The rows by key. A call recorded twice keeps its later reply."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        lines = None
    if lines is None:
        raise ReplayError(f"cannot read the recording {path.name}")
    rows: dict[str, dict[str, Any]] = {}
    for number, line in enumerate(lines, start=1):
        row = _row(line)
        if row is None:
            raise ReplayError(f"line {number} of the recording is damaged")
        rows[row["key"]] = row
    return rows


def _row(line: str) -> dict[str, Any] | None:
    try:
        row = json.loads(line)
    except (ValueError, RecursionError):
        return None
    if not isinstance(row, dict) or not isinstance(row.get("key"), str):
        return None
    return row if row.get("failure") in get_args(FailureKind) or "output" in row else None


def _reply[OutputT: Shape](row: dict[str, Any], output: type[OutputT]) -> ModelReply[OutputT] | None:
    try:
        fields = {name: row.get(name) for name in ("model", "input_tokens", "output_tokens")}
        reading = output.model_validate_json(json.dumps(row["output"]))
        return ModelReply[OutputT].model_validate({**fields, "output": reading})
    except ContractError:
        return None
