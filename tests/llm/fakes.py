"""The provider's side of the wire, scripted. Bodies follow the raw replies saved on 2026-12-18."""

import json
from collections.abc import Callable
from typing import Any

from core.contracts import Monday, Shape, Text
from core.llm.fallback import Ladder
from core.llm.instructions import instructions
from core.llm.providers.azure_foundry import Answer, AzureFoundry, Failed, HttpAnswer, NoAnswer, Prompt
from core.ports.model import CallId, ModelCall, Role

ENDPOINT = "https://planted-endpoint.invalid"
CANARY = "canary-heron-77"  # stands for the employee's words, in and out
ROLES: dict[Role, str] = {"reader.small": "small", "reader.mid": "mid", "reader.large": "large"}
PROMPTS: dict[tuple[CallId, str], str] = {
    ("M2", "v1"): "Read the note.",
    ("M2", "v2"): "Read the note again.",
    ("M9", "v1"): "Find the secrets.",
}
CALL = ModelCall(call_id="M2", role="reader.small", prompt_version="v1", input=f"90 minutes at the {CANARY}")


class Reading(Shape):
    week_start: Monday
    quote: Text


GOOD = {"week_start": "2031-03-03", "quote": CANARY}
WRONG_DAY = {**GOOD, "week_start": "2031-03-05"}

Scripted = HttpAnswer | NoAnswer


def reply(text: str | None, stop: str = "end_turn", **headers: str) -> HttpAnswer:
    blocks = [{"type": "thinking", "thinking": "", "signature": "x"}]
    blocks += [] if text is None else [{"type": "text", "text": text}]
    usage = {"input_tokens": 360, "output_tokens": 50}
    body = {"type": "message", "content": blocks, "stop_reason": stop, "usage": usage, "stop_details": None}
    return HttpAnswer(200, headers, json.dumps(body).encode())


def ok(reading: dict[str, Any] = GOOD) -> HttpAnswer:
    return reply(json.dumps(reading))


def refused(status: int, headers: dict[str, str] | None = None, **error: Any) -> HttpAnswer:
    body = {"error": {"type": "some_error", "message": f"{CANARY} {ENDPOINT}", **error}}
    return HttpAnswer(status, headers or {}, json.dumps(body).encode())


class Clock:
    """Moves only when something sleeps or a call takes time."""

    def __init__(self) -> None:
        self.now, self.waits = 1000.0, list[float]()

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)
        self.now += seconds


class Wire:
    """Answers in order and fails on one call too many. A timeout uses up all the time it was given."""

    def __init__(self, clock: Clock, *script: Scripted, seconds: float = 0.0) -> None:
        self._clock, self._script, self._seconds = clock, list(script), seconds
        self.sent: list[dict[str, Any]] = []
        self.headers: list[dict[str, str]] = []
        self.timeouts: list[float] = []
        self.urls: list[str] = []

    def __call__(self, url: str, headers: dict[str, str], body: bytes, timeout: float) -> HttpAnswer:
        self.sent.append(json.loads(body))
        self.headers.append(headers)
        self.timeouts.append(timeout)
        self.urls.append(url)
        if not self._script:
            raise AssertionError("one call more than the test scripted")
        answer = self._script.pop(0)
        if isinstance(answer, NoAnswer):
            self._clock.now += timeout if answer.kind == "timeout" else self._seconds
            raise answer
        self._clock.now += min(self._seconds, timeout)
        if self._seconds > timeout:
            raise NoAnswer("timeout")  # a transport gives up in time, whatever the provider does
        return answer

    @property
    def deployments(self) -> list[str]:
        return [body["model"] for body in self.sent]


class OnlySmallAnswers:
    """A provider whose two larger models, which M9 uses, have no service."""

    def __init__(self, reading: dict[str, Any]) -> None:
        self._text, self.asked = json.dumps(reading), list[str]()

    def send(self, prompt: Prompt, _deadline: float) -> Answer | Failed:
        self.asked.append(prompt.deployment)
        return Answer(self._text, 1, 1) if prompt.deployment == "small" else Failed("server_error", "retry")

    def ladder(self) -> Ladder:
        clock = Clock()
        return Ladder(self, ROLES, instructions(), clock, clock.sleep)


class _Token:
    def __init__(self, token: str) -> None:
        self.token = token


class Tokens:
    """Gives token-1, token-2 and so on, or raises what it was given."""

    def __init__(self, error: Exception | None = None, spent: Callable[[], None] = lambda: None) -> None:
        self.error, self.given, self._spent = error, 0, spent

    def get_token(self, *scopes: str) -> _Token:
        self._spent()
        if self.error:
            raise self.error
        self.given += 1
        return _Token(f"token-{self.given}")


class Setup:
    """A ladder over the real Azure adapter over a scripted wire."""

    def __init__(
        self,
        *script: Scripted,
        seconds: float = 0.0,
        tokens: Tokens | None = None,
        roles: Any = ROLES,
        fell_back: Callable[[str, int], None] | None = None,
    ) -> None:
        self.rungs: list[tuple[str, int]] = []
        self.clock, self.tokens = Clock(), tokens or Tokens()
        self.wire = Wire(self.clock, *script, seconds=seconds)
        provider = AzureFoundry(ENDPOINT, self.tokens, self.wire, self.clock)
        self.model = Ladder(
            provider,
            roles,
            PROMPTS,
            self.clock,
            self.clock.sleep,
            fell_back or (lambda *rung: self.rungs.append(rung)),
        )

    def ask(self, **changes: Any) -> Any:
        return self.model.ask(CALL.model_copy(update=changes), Reading)
