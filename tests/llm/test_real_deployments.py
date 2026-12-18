"""The real reader deployments, through the real port. Needs `az login` and the endpoint setting.

uv run --env-file .env pytest tests/llm/test_real_deployments.py -m live -s
"""

import json
import os
import socket
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Literal

import jsonschema
import pytest

from core.contracts import Minutes, Shape, Text
from core.llm.fallback import Ladder
from core.llm.providers.azure_foundry import AzureFoundry, HttpAnswer, entra_sign_in
from core.llm.providers.http_transport import HttpxTransport
from core.llm.recording import Recorder, Replay
from core.llm.roles import deployments
from core.llm.schemas import output_schema
from core.ports.model import CallId, ModelCall, Role

SETTING = "ASSISTANT_FOUNDRY_ENDPOINT"
pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(not os.environ.get(SETTING), reason=f"{SETTING} is not set"),
]
PROMPTS: dict[tuple[CallId, str], str] = {
    (
        "M2",
        "live-1",
    ): "List each piece of work the note states. Quote the exact words. Null where none is stated."
}
NOTE = "An hour and a half on the harbour survey, then some filing."
READERS: list[Role] = ["reader.small", "reader.mid", "reader.large"]


class Claim(Shape):
    minutes: Minutes | None
    category: Literal["project", "admin", "training", "travel", "not_work"]
    quote: Text


class Claims(Shape):
    """What the note states."""

    claims: tuple[Claim, ...]


class Tap:
    """The real transport, keeping what came back."""

    def __init__(self) -> None:
        self._http, self.raw = HttpxTransport(), list[dict[str, Any]]()

    def __call__(self, url: str, headers: dict[str, str], body: bytes, timeout: float) -> HttpAnswer:
        answer = self._http(url, headers, body, timeout)
        self.raw.append(json.loads(answer.body))
        return answer

    def close(self) -> None:
        self._http.close()


@pytest.fixture(scope="module")
def tap() -> Iterator[Tap]:
    tap = Tap()
    yield tap
    tap.close()


@pytest.fixture(scope="module")
def model(tap: Tap) -> Ladder:
    provider = AzureFoundry(os.environ[SETTING], entra_sign_in(), tap, time.monotonic)
    return Ladder(provider, deployments(os.environ), PROMPTS, time.monotonic, time.sleep)


@pytest.mark.parametrize("role", READERS, ids=str)
def test_real_reader_returns_a_valid_object_with_the_tokens_azure_counted(
    model: Ladder, tap: Tap, role: Role
) -> None:
    reply = model.ask(ModelCall(call_id="M2", role=role, prompt_version="live-1", input=NOTE), Claims)

    raw = tap.raw[-1]
    [text] = [block["text"] for block in raw["content"] if block["type"] == "text"]
    jsonschema.validate(json.loads(text), output_schema(Claims), cls=jsonschema.Draft202012Validator)
    print(f"\n{role}: {reply.input_tokens} in, {reply.output_tokens} out, {len(reply.output.claims)} claims")
    assert (reply.input_tokens, reply.output_tokens) == (
        raw["usage"]["input_tokens"],
        raw["usage"]["output_tokens"],
    )
    assert 90 in {claim.minutes for claim in reply.output.claims}


def test_real_replies_play_back_the_same_with_the_network_blocked(
    model: Ladder, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    roles = deployments(os.environ)
    recorder = Recorder(model, tmp_path / "replies.jsonl", roles, PROMPTS)
    calls = [ModelCall(call_id="M2", role=role, prompt_version="live-1", input=NOTE) for role in READERS]
    live = [recorder.ask(call, Claims) for call in calls]

    def blocked(*_: object) -> None:
        raise RuntimeError("the network is blocked")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    replay = Replay(tmp_path / "replies.jsonl", "http://127.0.0.1:8775", roles, PROMPTS)

    assert [replay.ask(call, Claims) for call in calls] == live
