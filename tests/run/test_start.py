"""What a run reads and checks before its first request."""

from datetime import date
from typing import Any

from core.ports.service import ServiceRead
from core.run import start

HEALTHY = {"status": "ok", "as_of": "2031-03-07"}


class Router:
    """The Router's handle. Answers by path, and fails where it has no answer."""

    def __init__(self, bodies: dict[str, Any]) -> None:
        self._bodies = bodies

    def read(self, call: ServiceRead) -> dict[str, Any]:
        found: dict[str, Any] = self._bodies[call.route.replace("{id}", call.id or "")]
        return found


# ---------- the day ----------
def test_day_of_the_run_is_the_one_the_service_gives() -> None:
    assert start.day_of_the_run(Router({"/health": HEALTHY})) == date(2031, 3, 7)
