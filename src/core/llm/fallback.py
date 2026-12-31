"""Rungs 1 to 3 of the fallback ladder behind `ModelPort` (§8.1). Rungs 4 and 5 belong to the caller."""

from collections.abc import Callable, Mapping
from contextlib import suppress
from typing import Protocol

from core.contracts import ContractError, Shape
from core.llm.providers.azure_foundry import Answer, Failed, Prompt, Turn
from core.llm.roles import chain
from core.llm.schemas import output_schema
from core.ports.model import CallId, FailureKind, ModelCall, ModelFailure, ModelReply, Role

TOTAL_SECONDS = 60.0  # for one ask, with every retry, wait and model in it
_WAITS = (1.0, 2.0)  # before the first and the second retry on one model
_DEAD_AFTER, _SKIPPED_FOR = 5, 60.0  # calls in a row with no service, then seconds without trying
# A number outside its limits is what the model read, not a slip. Told that 0 minutes is refused, it
# answered 1 in 5 of 8 tries (measured 2026-12-18), so a limit is never repaired.
_LIMITS = ("greater_than", "less_than", "multiple_of")


class UnknownPrompt(LookupError):
    """No instructions for this call ID and version. A mistake in the code, so it is not a ModelFailure."""


class Provider(Protocol):
    def send(self, prompt: Prompt, deadline: float) -> Answer | Failed: ...


class _Breaker:
    """Skips the provider for a while after too many calls in a row with no service."""

    def __init__(self) -> None:
        self._silent_in_a_row, self.skip_until = 0, float("-inf")

    def count(self, sent: Answer | Failed, now: float) -> None:
        """Any answer, even a refusal or a 429, shows the provider is alive."""
        silent = isinstance(sent, Failed) and sent.then == "retry" and sent.kind != "throttled"
        self._silent_in_a_row = self._silent_in_a_row + 1 if silent else 0
        if self._silent_in_a_row >= _DEAD_AFTER:
            self.skip_until = now + _SKIPPED_FOR


class Ladder:
    def __init__(
        self,
        provider: Provider,
        roles: Mapping[Role, str],
        prompts: Mapping[tuple[CallId, str], str],
        clock: Callable[[], float],
        sleep: Callable[[float], None],
        fell_back: Callable[[CallId, int], None] = lambda _call_id, _rung: None,
    ) -> None:
        self._provider, self._roles, self._prompts = provider, roles, prompts
        self._clock, self._sleep, self._fell_back = clock, sleep, fell_back
        # M9 reads before every other call, so its failures stop only M9. The first breaker stops M9 too.
        self._breaker, self._breaker_of_m9 = _Breaker(), _Breaker()

    def ask[OutputT: Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        """One valid reading, or one ModelFailure. Never an empty reading in place of a failure."""
        instructions = self._prompts.get((call.call_id, call.prompt_version))
        if instructions is None:
            raise UnknownPrompt(f"{call.call_id} {call.prompt_version}")
        schema, deadline = output_schema(output), self._clock() + TOTAL_SECONDS
        failure: FailureKind = "skipped"
        called = False  # a model that was skipped was not moved away from
        models = chain(call.role, self._roles)
        breaker = self._breaker_of_m9 if call.call_id == "M9" else self._breaker
        for deployment in models:
            turns: tuple[Turn, ...] = (Turn("user", call.input),)
            repaired, timed_out, waits = False, False, iter(_WAITS)
            rung = 3 if called else None  # of §8.1, when the next call is a fallback
            while self._may_call(deadline, breaker):
                if rung is not None:
                    with suppress(Exception):  # a report of a rung is never worth the request
                        self._fell_back(call.call_id, rung)
                called = True
                sent = self._provider.send(Prompt(deployment, instructions, turns, schema), deadline)
                breaker.count(sent, self._clock())
                if isinstance(sent, Answer):
                    read = _validated(output, sent.text)
                    if not isinstance(read, str):
                        return ModelReply[OutputT](
                            output=read,
                            model=deployment,
                            input_tokens=sent.input_tokens,
                            output_tokens=sent.output_tokens,
                        )
                    failure = "bad_schema"
                    if repaired or any(limit in read for limit in _LIMITS):
                        break
                    turns, repaired = (*turns, *_repair(sent.text, read)), True
                    rung = 1
                    continue
                failure = sent.kind
                if sent.then == "stop":
                    raise ModelFailure(call.call_id, failure)
                wait = next(waits, None) if sent.then == "retry" else None
                if failure == "timeout":  # it has spent 20 of the 60 seconds, so the next model is asked
                    if timed_out or deployment != models[-1]:  # the last one may be tried once more
                        wait = None
                    timed_out = True
                if wait is None or self._clock() + max(wait, sent.wait) >= deadline:
                    break
                if self._may_call(deadline, breaker):
                    self._sleep(max(wait, sent.wait))
                    rung = 2
        raise ModelFailure(call.call_id, failure)

    def _may_call(self, deadline: float, breaker: _Breaker) -> bool:
        skip_until = max(breaker.skip_until, self._breaker.skip_until)
        return self._clock() < deadline and self._clock() >= skip_until


def _validated[OutputT: Shape](output: type[OutputT], text: str) -> OutputT | str:
    """The reading, or the rule it broke. A refusal names fields and rules and never repeats a value."""
    try:
        return output.model_validate_json(text)
    except ContractError as broken:
        return str(broken)


def _repair(text: str, rule: str) -> tuple[Turn, Turn]:
    return Turn("assistant", text), Turn("user", f"That answer was refused: {rule}. Answer again so it fits.")
