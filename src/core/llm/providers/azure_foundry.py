"""Anthropic-format deployments on the Foundry endpoint, called with an Entra token (INFRASTRUCTURE.md §3).

One call in, one answer or one failure out. It never waits and never tries another model: that is
`fallback.py`. The exception is a refused token, which may only have expired: a new one is tried once.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal, NamedTuple, Protocol

from core.ports.model import FailureKind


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
        self._url = endpoint
        self._credential, self._transport, self._clock = credential, transport, clock

    def send(self, prompt: Prompt, deadline: float) -> Answer | Failed:
        raise NotImplementedError
