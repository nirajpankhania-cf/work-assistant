"""Rungs 1 to 3 of the fallback ladder behind `ModelPort` (§8.1). Rungs 4 and 5 belong to the caller."""

from collections.abc import Callable, Mapping
from typing import Protocol

from core.contracts import Shape
from core.llm.providers.azure_foundry import Answer, Failed, Prompt
from core.ports.model import CallId, ModelCall, ModelReply, Role

TOTAL_SECONDS = 60.0


class UnknownPrompt(LookupError):
    """No instructions for this call ID and version. A mistake in the code, so it is not a ModelFailure."""


class Provider(Protocol):
    def send(self, prompt: Prompt, deadline: float) -> Answer | Failed: ...


class Ladder:
    def __init__(
        self,
        provider: Provider,
        roles: Mapping[Role, str],
        prompts: Mapping[tuple[CallId, str], str],
        clock: Callable[[], float],
        sleep: Callable[[float], None],
    ) -> None:
        self._provider, self._roles, self._prompts = provider, roles, prompts
        self._clock, self._sleep = clock, sleep

    def ask[OutputT: Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        raise NotImplementedError
