"""Anthropic-format deployments on the Foundry endpoint, called with an Entra token (INFRASTRUCTURE.md §3).

One call in, one answer or one failure out. It never waits and never tries another model: that is
`fallback.py`. The exception is a refused token, which may only have expired: a new one is tried once.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal, NamedTuple, Protocol

from azure.core.exceptions import AzureError
from azure.identity import DefaultAzureCredential

from core.ports.model import FailureKind

CALL_SECONDS = 20.0  # measured on 2026-12-18: the slowest of 60 structured calls took 5.8
_MAX_TOKENS = 8000  # thinking counts towards it. The most a reader used in those 60 calls was 868.
_API_VERSION = "2023-06-01"
_SCOPE = "https://cognitiveservices.azure.com/.default"


class HttpAnswer(NamedTuple):
    status: int
    headers: dict[str, str]  # names in lower case
    body: bytes


class NoAnswer(Exception):
    """No HTTP answer came back. Carries nothing else: a transport's own error names the URL."""

    def __init__(self, kind: Literal["timeout", "server_error"]) -> None:
        super().__init__(kind)
        self.kind: Literal["timeout", "server_error"] = kind


class Transport(Protocol):
    def __call__(self, url: str, headers: dict[str, str], body: bytes, timeout: float) -> HttpAnswer:
        """One POST, finished or given up within `timeout` seconds. Raises NoAnswer, and retries nothing."""


class Token(Protocol):
    @property
    def token(self) -> str: ...


class Credential(Protocol):
    def get_token(self, *scopes: str) -> Token: ...


def entra_sign_in() -> Credential:
    """`az login` on a laptop, a managed identity in Azure. There is no key path."""
    return DefaultAzureCredential(process_timeout=10)


class Turn(NamedTuple):
    role: Literal["user", "assistant"]
    text: str


@dataclass(frozen=True, slots=True)
class Prompt:
    """What one call sends. Its text is the employee's, so it has no printable form."""

    deployment: str
    instructions: str = field(repr=False)
    turns: tuple[Turn, ...] = field(repr=False)
    schema: dict[str, Any] = field(repr=False)


@dataclass(frozen=True, slots=True)
class Answer:
    text: str = field(repr=False)
    input_tokens: int
    output_tokens: int


# What the ladder does next: the same model after a wait, the next model, or nothing more.
Step = Literal["retry", "next", "stop"]


class Failed(NamedTuple):
    kind: FailureKind
    then: Step
    wait: float = 0.0  # the shortest wait the provider asked for, in seconds


class AzureFoundry:
    def __init__(
        self,
        endpoint: str,
        credential: Credential,
        transport: Transport,
        clock: Callable[[], float],
    ) -> None:
        self._url = endpoint.rstrip("/") + "/anthropic/v1/messages"
        self._token: str | None = None  # kept until the provider refuses it
        self._credential, self._transport, self._clock = credential, transport, clock

    def send(self, prompt: Prompt, deadline: float) -> Answer | Failed:
        """`deadline` is on the clock this was built with. Never raises for anything the provider does."""
        body = json.dumps(
            {
                "model": prompt.deployment,
                "max_tokens": _MAX_TOKENS,
                "system": prompt.instructions,
                "messages": [{"role": turn.role, "content": turn.text} for turn in prompt.turns],
                "output_config": {"format": {"type": "json_schema", "schema": prompt.schema}},
            }
        ).encode()
        found = self._post(body, deadline)
        if isinstance(found, HttpAnswer) and found.status == 401:
            # The token may have expired during the run. One fresh token settles whether it had.
            self._token = None
            found = self._post(body, deadline)
        return found if isinstance(found, Failed) else _read(found)

    def _post(self, body: bytes, deadline: float) -> HttpAnswer | Failed:
        if self._token is None:
            try:
                self._token = self._credential.get_token(_SCOPE).token
            except AzureError:  # its message can name the tenant, so nothing of it is kept
                return _NO_SIGN_IN
        left = deadline - self._clock()
        if left <= 0:
            return Failed("timeout", "stop")
        headers = {
            "authorization": f"Bearer {self._token}",
            "anthropic-version": _API_VERSION,
            "content-type": "application/json",
        }
        try:
            return self._transport(self._url, headers, body, min(CALL_SECONDS, left))
        except NoAnswer as lost:
            return Failed(lost.kind, "retry")


# `FailureKind` has no word for a setup a person has to fix, so these three say "server_error" for now.
_NO_SIGN_IN = Failed("server_error", "stop")
_STATUS: dict[int, Failed] = {
    401: _NO_SIGN_IN,
    403: _NO_SIGN_IN,
    404: Failed("server_error", "next"),  # this deployment does not exist. Another may.
    408: Failed("timeout", "retry"),
    429: Failed("throttled", "retry"),
}
_FILTER_WORDS = ("content_filter", "responsibleai")


def _read(answer: HttpAnswer) -> Answer | Failed:
    body = _json(answer.body)
    if answer.status != 200:
        return _refusal(answer, body)
    stop = body.get("stop_reason")
    if stop == "refusal":
        return Failed("content_filter", "next")
    blocks = [block for block in body.get("content") or [] if isinstance(block, dict)]
    text = "".join(str(block.get("text", "")) for block in blocks if block.get("type") == "text")
    if stop is None:
        return Failed("server_error", "retry")  # a 200 that is not a model's reply
    if stop != "end_turn" or not text:
        return Failed("bad_schema", "next")  # cut off or empty. Asking the same model again repeats it.
    usage = body.get("usage") or {}
    return Answer(text, int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0)))


def _refusal(answer: HttpAnswer, body: dict[str, Any]) -> Failed:
    if answer.status == 400 and _is_filtered(body.get("error")):
        return Failed("content_filter", "next")
    if answer.status in _STATUS:
        return _STATUS[answer.status]._replace(wait=_asked_wait(answer.headers))
    if answer.status >= 500:
        return Failed("server_error", "retry", _asked_wait(answer.headers))
    return Failed("bad_schema", "stop")  # the request itself is refused, and every model gets the same one


def _is_filtered(error: object) -> bool:
    """Read from the error's codes. Its message is for people and can change."""
    if not isinstance(error, dict):
        return False
    inner = error.get("innererror")
    codes = [error.get("code"), error.get("type"), inner.get("code") if isinstance(inner, dict) else None]
    return any(word in str(code).lower() for code in codes for word in _FILTER_WORDS)


def _asked_wait(headers: dict[str, str]) -> float:
    try:
        return max(0.0, float(headers.get("retry-after", "0")))
    except ValueError:  # the header may also be a date. Our own backoff then applies.
        return 0.0


def _json(body: bytes) -> dict[str, Any]:
    try:
        found = json.loads(body)
    except (ValueError, RecursionError):
        return {}
    return found if isinstance(found, dict) else {}
