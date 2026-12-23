"""What a run reads and checks before its first request."""

from datetime import date
from typing import Any

import pytest

from core.ports.service import ServiceFailure, ServiceRead
from core.run import start
from core.run.worker import RunStopped

HEALTHY = {"status": "ok", "as_of": "2031-03-07"}


class Router:
    """The Router's handle. Answers by path, and fails where it has no answer."""

    def __init__(self, bodies: dict[str, Any]) -> None:
        self._bodies = bodies

    def read(self, call: ServiceRead) -> dict[str, Any]:
        path = call.route.replace("{id}", call.id or "")
        if path not in self._bodies:
            raise ServiceFailure("unavailable")
        found: dict[str, Any] = self._bodies[path]
        return found


# ---------- the day ----------
def test_day_of_the_run_is_the_one_the_service_gives() -> None:
    assert start.day_of_the_run(Router({"/health": HEALTHY})) == date(2031, 3, 7)


@pytest.mark.parametrize("bodies", [{"/health": {}}, {}], ids=["no day", "no answer"])
def test_day_of_the_run_that_the_service_does_not_give_stops_the_run(bodies: dict[str, Any]) -> None:
    with pytest.raises(RunStopped, match="the service"):
        start.day_of_the_run(Router(bodies))


# ---------- the policies ----------
LISTED = {"/v1/policies": {"policies": [{"policy_id": "P-1", "title": "One"}]}}


def test_served_policies_are_their_texts_by_id() -> None:
    router = Router({**LISTED, "/v1/policies/P-1": {"policy_id": "P-1", "text": "# P-1 One"}})

    assert start.served_policies(router) == {"P-1": "# P-1 One"}


@pytest.mark.parametrize(
    "bodies",
    [{}, LISTED, {"/v1/policies": {}}, {**LISTED, "/v1/policies/P-1": {}}],
    ids=["no list", "no text", "a list of another shape", "a text of another shape"],
)
def test_served_policies_that_cannot_all_be_read_are_none(bodies: dict[str, Any]) -> None:
    assert start.served_policies(Router(bodies)) == {}
