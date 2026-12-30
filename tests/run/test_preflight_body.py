"""What the `preflight` body owes the checks (D-40): the Travel plug-in's estimate rule. Fast: no service is
called, and the travel draft and its option are the ones the preflight tests use."""

import json
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import Any

from core import contracts as c
from core.graph.sqlite_store import SqliteGraphStore
from core.guards.preflight import Estimate, seal
from core.journal import open_journal
from core.orchestration.state import TaskState
from core.ports.graph_store import Node
from core.run.task import GRAPH_FILE, Agents, Settings, task_run
from tests.guards.test_preflight_checks import EMPLOYEE, OPTION, TASK, TRIP, TRIP_EXTRAS, _fare_and_ground
from tests.run.conftest import NOW
from tests.run.standins import ON, POLICY, NoModel, spec

QUEUED = {"task_id": TASK, "employee_id": EMPLOYEE}
FACTS = c.TravelFacts(
    request_ref=TRIP.request_id,
    depart_date=None,
    return_date=None,
    option_id=TRIP.option_id,
    estimate_usd=TRIP.estimate_usd,
    exception_required=False,
    charge_code=TRIP.charge_code,
)
PROPOSED = c.Proposal[c.TravelFacts, c.TravelDraft](facts=FACTS, draft=TRIP, write_extras=TRIP_EXTRAS)
STATE = TaskState(
    task_id=TASK, employee_id=EMPLOYEE, run_attempt=1, workflow="travel", proposal_id=f"{TASK}:proposal"
)


def _travel() -> Any:
    timesheet: Any = spec()
    return replace(timesheet, name="travel", facts_schema=c.TravelFacts, draft_schema=c.TravelDraft)


def _sealed_by_preflight(state_folder: Path, estimate: Estimate | None) -> tuple[object, int]:
    """The sealed ID the body writes for the trip, and how many drafts the journal then holds."""
    agents = Agents(
        frame=lambda _: None,  # type: ignore[arg-type, return-value]  # never called
        specs={"travel": _travel()},
        policy=POLICY,
        models=NoModel(),
        estimate=estimate,
    )
    settings = Settings("http://127.0.0.1:9", state_folder, ON, True, lambda: NOW, lambda _: None)
    with task_run(QUEUED, agents, settings) as running:
        with closing(SqliteGraphStore(state_folder / GRAPH_FILE)) as store:
            store.put_reference(Node(id=TRIP.charge_code, type="Code"))
            store.task(TASK, EMPLOYEE).put_node(OPTION)
            store.task(TASK, EMPLOYEE).put_node(
                Node(id=f"{TASK}:proposal", type="Proposal", props=PROPOSED.model_dump(mode="json"))
            )
        with settings.tracing.task(state_folder, TASK, 1, running.register):
            update = running.bodies().preflight(STATE)
    journal = open_journal(state_folder)
    try:
        return update["sealed_id"], len(journal.reader().sealed_drafts(TASK))
    finally:
        journal.close()


def test_preflight_body_with_the_estimate_rule_seals_the_travel_draft(tmp_path: Path) -> None:
    assert _sealed_by_preflight(tmp_path / "state", _fare_and_ground) == (f"{TASK}|draft-1", 1)


def test_preflight_body_with_no_estimate_rule_gives_no_sealed_id_for_a_travel_draft(tmp_path: Path) -> None:
    sealed_id, _ = _sealed_by_preflight(tmp_path / "state", None)

    assert sealed_id is None


def _guard_lines(state_folder: Path) -> list[dict[str, Any]]:
    text = (state_folder / "traces" / f"{TASK}.jsonl").read_text("utf-8")
    return [line["attributes"] for line in map(json.loads, text.splitlines()) if line["kind"] == "guard"]


def test_preflight_body_with_no_estimate_rule_does_not_say_that_preflight_passed(tmp_path: Path) -> None:
    _sealed_by_preflight(tmp_path / "state", None)

    assert _guard_lines(tmp_path / "state") == [
        {"assistant.guard": "preflight", "assistant.passed": False, "assistant.rule": "estimate"}
    ]


# ---------- a draft that an earlier process sealed and the employee agreed to ----------
def _agreed(state_folder: Path, draft: c.TravelDraft) -> None:
    with closing(open_journal(state_folder)) as journal:
        sealed = seal(journal.for_drafts(), TASK, draft, TRIP_EXTRAS)
        yes = c.Confirmation(
            sealed_id=sealed.sealed_id, confirmation_id="CNF-1", service_hash=sealed.material_hash
        )
        journal.for_liaison().record_confirmation(yes)


def test_preflight_body_with_the_same_draft_confirmed_gives_that_row_and_seals_no_other(
    tmp_path: Path,
) -> None:
    _agreed(tmp_path / "state", TRIP)

    assert _sealed_by_preflight(tmp_path / "state", _fare_and_ground) == (f"{TASK}|draft-1", 1)


def test_preflight_body_with_another_draft_confirmed_does_not_take_it_for_this_one(tmp_path: Path) -> None:
    dearer = TRIP.model_copy(update={"estimate_usd": TRIP.estimate_usd + 1})
    _agreed(tmp_path / "state", dearer)

    sealed_id, _ = _sealed_by_preflight(tmp_path / "state", _fare_and_ground)

    assert sealed_id == f"{TASK}|draft-2"


def test_preflight_body_with_the_same_draft_confirmed_runs_no_check_and_leaves_no_line(
    tmp_path: Path,
) -> None:
    _agreed(tmp_path / "state", TRIP)

    _sealed_by_preflight(tmp_path / "state", _fare_and_ground)

    assert _guard_lines(tmp_path / "state") == []
