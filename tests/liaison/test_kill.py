"""A process killed between the employee's reply and its journal row. Each child is a real process.

The service counted the call and the journal did not, so the resumed Liaison makes that one call again. The
margin between our budgets and the service's caps pays for it (D-12, EDGE_CASES.md 3c).
"""

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from core.agents.liaison import BudgetReached, Closed, Liaison
from core.contracts import About, Confirmation, Declined
from core.journal import Journal, open_journal
from tests.guards.service import ROOT, runtime
from tests.liaison.stand_in import FileTally, StandInChannel
from tests.liaison.world import ABOUT, ANSWER, DECLINE_MAP, NEED, TASK, WRONG_CODE, changed, sealed

COUNTERS = "service-counters.txt"
CHILD = Path(__file__).with_name("kill_child.py")
CHILD_ENV = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), str(ROOT)])}
MORE_NEEDS = [
    NEED.model_copy(update={"about": About(type="event", id=f"EV-more-{number}")}) for number in range(6)
]


@pytest.fixture
def tally(tmp_path: Path) -> FileTally:
    return FileTally(tmp_path / COUNTERS)


@pytest.fixture
def killed(request: pytest.FixtureRequest, tmp_path: Path, tally: FileTally) -> Iterator[Journal]:
    """The journal a child left behind, killed with SIGKILL after its one call and before the journal row."""
    child = subprocess.Popen(
        [
            sys.executable,
            str(CHILD),
            str(tmp_path / "state"),
            str(tmp_path / "service-counters.txt"),
            request.param,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=CHILD_ENV,
        cwd=ROOT,
    )
    assert child.stdout is not None
    said = child.stdout.readline().strip()
    child.kill()
    _, errors = child.communicate()
    assert said.startswith("ready"), errors
    journal = open_journal(tmp_path / "state")
    print(f"child said {said!r}, exit {child.returncode}; the service counted {tally.calls}")
    yield journal
    journal.close()


def _resumed(journal: Journal, tally: FileTally, **stand_in: object) -> Liaison:
    channel = StandInChannel(answers={ABOUT.key: ANSWER}, comment=WRONG_CODE, tally=tally, **stand_in)  # type: ignore[arg-type]
    return Liaison(TASK, journal.for_liaison(), channel, DECLINE_MAP)


# ---------- ask ----------
@pytest.mark.slow
@pytest.mark.parametrize("killed", ["ask"], indirect=True, ids=["ask"])
def test_kill_after_a_question_leaves_the_service_count_ahead_of_the_journal(
    killed: Journal, tally: FileTally
) -> None:
    assert (tally.calls, killed.reader().answer_count(TASK)) == (["ask"], 0)


@pytest.mark.slow
@pytest.mark.parametrize("killed", ["ask"], indirect=True, ids=["ask"])
def test_ask_resumed_after_a_kill_asks_once_more_and_then_never_again(
    killed: Journal, tally: FileTally
) -> None:
    first = _resumed(killed, tally).ask(NEED)

    second = _resumed(killed, tally).ask(NEED)

    print(
        f"after two resumed asks the service counted {tally.calls}; "
        f"journal rows: {killed.reader().answer_count(TASK)}"
    )
    assert (first, second, tally.calls) == (ANSWER, ANSWER, ["ask", "ask"])


@pytest.mark.slow
@pytest.mark.parametrize("killed", ["ask"], indirect=True, ids=["ask"])
def test_ask_resumed_after_a_kill_spends_its_whole_budget_inside_the_services_cap(
    killed: Journal, tally: FileTally
) -> None:
    liaison = _resumed(killed, tally)

    results = [liaison.ask(need) for need in [NEED, *MORE_NEEDS]]

    print(
        f"7 needs after the kill: {[type(result).__name__ for result in results]}; "
        f"the service counted {len(tally.calls)} of {runtime.MAX_QUESTIONS}"
    )
    assert results[-1] == BudgetReached(budget="questions")
    assert not any(isinstance(result, Closed) for result in results)
    assert len(tally.calls) == 7 <= runtime.MAX_QUESTIONS


# ---------- confirm ----------
@pytest.mark.slow
@pytest.mark.parametrize("killed", ["confirm"], indirect=True, ids=["confirm"])
def test_kill_after_a_confirmation_leaves_the_service_count_ahead_of_the_journal(
    killed: Journal, tally: FileTally
) -> None:
    [draft] = killed.reader().sealed_drafts(TASK)

    assert (tally.calls, killed.reader().decline_for(draft.sealed_id)) == (["confirm"], None)


@pytest.mark.slow
@pytest.mark.parametrize("killed", ["confirm"], indirect=True, ids=["confirm"])
def test_confirm_resumed_after_a_kill_shows_the_draft_once_more_and_then_never_again(
    killed: Journal, tally: FileTally
) -> None:
    [draft] = killed.reader().sealed_drafts(TASK)
    first = _resumed(killed, tally).confirm(draft)

    second = _resumed(killed, tally).confirm(draft)

    print(f"after two resumed confirms the service counted {tally.calls}; journaled: {second!r}")
    assert isinstance(first, Declined)
    assert (second, tally.calls) == (first, ["confirm", "confirm"])


@pytest.mark.slow
@pytest.mark.parametrize("killed", ["confirm"], indirect=True, ids=["confirm"])
def test_confirm_resumed_after_a_kill_spends_its_whole_budget_inside_the_services_cap(
    killed: Journal, tally: FileTally
) -> None:
    [draft] = killed.reader().sealed_drafts(TASK)
    liaison = _resumed(killed, tally, agreed=changed(charge_code="C-2"))

    results = [
        liaison.confirm(draft),
        liaison.confirm(sealed(killed, changed(charge_code="C-2"))),
        liaison.confirm(sealed(killed, changed(charge_code="C-3"))),
    ]

    print(
        f"3 drafts after the kill: {[type(result).__name__ for result in results]}; "
        f"the service counted {len(tally.calls)} of {runtime.MAX_CONFIRMATIONS}"
    )
    assert [type(result) for result in results] == [Declined, Confirmation, BudgetReached]
    assert len(tally.calls) == 3 <= runtime.MAX_CONFIRMATIONS
