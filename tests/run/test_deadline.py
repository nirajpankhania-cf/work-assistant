"""The time limit of a task, on a clock the test moves. Nothing here waits."""

import pytest

from core.contracts import Shape
from core.ports.model import ModelCall, ModelFailure, ModelReply
from core.run.deadline import ModelsUntil
from tests.run.clock import Clock


# ---------- Deadline ----------
@pytest.mark.parametrize(
    ("elapsed", "passed"), [(0.0, False), (239.9, False), (240.0, True), (241.0, True)], ids=str
)
def test_deadline_is_passed_once_its_seconds_have_gone_by(elapsed: float, passed: bool) -> None:
    clock = Clock()
    deadline = clock.deadline()

    clock.now += elapsed

    assert deadline.passed() is passed


# ---------- ModelsUntil ----------
class Reading(Shape):
    said: str


class Models:
    """Answers every call, and counts them."""

    def __init__(self) -> None:
        self.asked = 0

    def ask[OutputT: Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        self.asked += 1
        answer = output.model_validate({"said": "yes"})
        return ModelReply(output=answer, model="a-model", input_tokens=1, output_tokens=1)


CALL = ModelCall(call_id="M5", role="reader.mid", prompt_version="v1", input="No flights before nine.")


def test_models_until_before_the_deadline_gives_the_models_own_reply() -> None:
    models = ModelsUntil(Models(), Clock().deadline())

    assert models.ask(CALL, Reading).output == Reading(said="yes")


def test_models_until_after_the_deadline_fails_as_a_timeout_and_calls_no_model() -> None:
    clock, behind = Clock(), Models()
    models = ModelsUntil(behind, clock.deadline())
    clock.run_out()

    with pytest.raises(ModelFailure) as failed:
        models.ask(CALL, Reading)

    assert (failed.value.call_id, failed.value.kind, behind.asked) == ("M5", "timeout", 0)
