"""A time limit on the work the run does in its own process."""

import importlib.util
import signal
import sys
import time
from types import ModuleType

import pytest

from core.run import deadline


@pytest.fixture(params=["this system", "Windows"])
def limits(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """The module as this system loads it, and as Windows does, which has no alarm signal."""
    if request.param == "this system":
        return deadline
    for missing in ("SIGALRM", "setitimer", "ITIMER_REAL"):
        monkeypatch.delattr(signal, missing, raising=False)
    spec = importlib.util.spec_from_file_location("deadline_on_windows", deadline.__file__)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    with monkeypatch.context() as loading:
        loading.setattr(sys, "platform", "win32")
        spec.loader.exec_module(module)
    return module


def _never_answers(until: float) -> None:
    """A call that catches every error and tries again, as the reader's ladder does. Bounded for the test."""
    while time.monotonic() < until:
        try:
            time.sleep(0.5)
        except Exception:
            continue


def test_no_longer_than_ends_a_call_whose_errors_are_caught_inside_it(limits: ModuleType) -> None:
    with pytest.raises(limits.TimeUp), limits.no_longer_than(0.05):
        _never_answers(until=time.monotonic() + 2)


def test_no_longer_than_does_not_ring_after_its_call_has_ended(limits: ModuleType) -> None:
    with limits.no_longer_than(0.05):
        pass

    time.sleep(0.1)  # raises here if the limit still rings
