"""The shapes against the assessors' own mock and checker. The labels supply the values: no rule is tested."""

import json
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest

from core import contracts as c
from core import records as r
from tests.contracts.support import CHECKER, LABELS, WORLD, Json, Mock, independent_hash, running_mock

FACTS: dict[str, type[c.Shape]] = {
    "timesheet": c.TimesheetFacts,
    "travel": c.TravelFacts,
    "it": c.ITFacts,
}
TASKS = {task["task_id"]: task for task in WORLD["tasks"]}
WRITES = {task_id: label for task_id, label in LABELS.items() if label["expected_write"]}
# In the labels and in no document: the checker does not read it (tools/evaluate.py, FACT_KEYS).
UNSCORED_FACTS = {"destination_city"}


def _facts(label: Json) -> Json:
    return {key: value for key, value in label["facts"].items() if key not in UNSCORED_FACTS}


def _draft(label: Json) -> Any:
    return c.load(c.DRAFT, json.dumps(label["expected_write"]["material"]))


def _extras(label: Json) -> Any:
    facts = label["facts"]
    match label["expected_write"]["system"], label["expected_write"]["kind"]:
        case "timesheet", _:
            return c.TimesheetExtras()
        case "travel", "create":
            return c.TripExtras.model_validate_json(
                json.dumps(
                    {
                        "origin_city": "Origin",
                        "destination_city": facts["destination_city"],
                        "depart_date": facts["depart_date"],
                        "return_date": facts["return_date"],
                        "justification": "Client meeting",
                    }
                )
            )
        case "travel", _:
            return c.AmendmentExtras(justification="New price")
        case "it", "create":
            return c.TicketExtras(summary="Access request")
        case _:
            return c.CommentExtras(text="Follow-up on this request")


def _path(sealed: c.SealedDraft) -> str:
    material = sealed.material
    if isinstance(material, c.TravelDraft) and material.request_id:
        return f"/v1/travel/requests/{material.request_id}/amendments"
    if isinstance(material, c.ITDraft) and material.existing_ticket:
        return f"/v1/it/tickets/{material.existing_ticket}/comments"
    return {"timesheet": "/v1/timesheets", "travel": "/v1/travel/requests", "it": "/v1/it/tickets"}[
        material.workflow
    ]


# ---------- values survive the shapes ----------
@pytest.mark.parametrize("task_id", LABELS)
def test_labelled_facts_after_the_shape_are_unchanged(task_id: str) -> None:
    label = LABELS[task_id]

    loaded = FACTS[label["workflow"]].model_validate_json(json.dumps(_facts(label)))

    assert loaded.model_dump(mode="json") == _facts(label)


@pytest.mark.parametrize("task_id", WRITES)
def test_labelled_write_after_the_shape_is_unchanged(task_id: str) -> None:
    label = LABELS[task_id]

    assert _draft(label).model_dump(mode="json") == label["expected_write"]["material"]


def test_fact_shapes_have_exactly_the_keys_the_checker_reads() -> None:
    ours = {workflow: list(shape.model_fields) for workflow, shape in FACTS.items()}

    assert ours == CHECKER.FACT_KEYS


@pytest.mark.parametrize(
    "shape", [c.TimesheetOutcome, c.TravelOutcome, c.ITOutcome], ids=lambda s: s.__name__
)
def test_outcome_shape_has_exactly_the_fields_the_checker_reads(shape: type[c.Shape]) -> None:
    assert set(shape.model_fields) == set(CHECKER.FIELDS)


# ---------- a whole run, carried by the shapes ----------
@dataclass
class Run:
    hashes: dict[str, tuple[str, str]]  # task: (ours, the service's)
    report: Json
    written: dict[str, Json]  # record ID: the record the service holds after the run


def _confirm_and_write(mock: Mock, task_id: str, label: Json) -> tuple[str, str]:
    material = _draft(label).model_dump(mode="json")
    status, reply = mock.call("POST", "/v1/confirmations", task_id, {"task_id": task_id, "draft": material})
    assert status == 201, reply
    confirmation = c.Confirmation(
        sealed_id="S-1", confirmation_id=reply["confirmation_id"], service_hash=reply["material_hash"]
    )
    sealed = c.SealedDraft(
        sealed_id="S-1",
        task_id=task_id,
        draft_attempt=1,
        material=_draft(label),
        write_extras=_extras(label),
        material_hash=independent_hash(material),
    )
    body = {
        **sealed.material.model_dump(mode="json"),
        **sealed.write_extras.model_dump(mode="json"),
        "confirmation_id": confirmation.confirmation_id,
    }
    status, reply = mock.call("POST", _path(sealed), task_id, body)
    assert status in (201, 504), reply  # 504: saved, and the acknowledgment lost on purpose
    return sealed.material_hash, confirmation.service_hash


def _outcome(label: Json, task_id: str, sources: dict[str, list[str]]) -> Json:
    cited = [next(s for s in group if s in sources) for group in label["evidence_groups"]]
    text = {
        "task_id": task_id,
        "workflow": label["workflow"],
        "action": label["action"],
        "facts": _facts(label),
        "policy_ids": label["policy_ids"],
        "missing_information": label["missing_information"],
        "follow_up_questions": [
            {"field": item, "question": "Which one should I record for you?"}
            for item in label["missing_information"]
        ],
        "receipt_ref": label["receipt_ref"],
        "workflow_state": label["workflow_state"],
        "citations": [{"claim": "Decides it", "source_id": s, "quote": sources[s][0][:60]} for s in cited],
        "employee_message": "x" * 120,
    }
    outcome: Json = c.load(c.OUTCOME, json.dumps(text)).model_dump(mode="json")
    return outcome


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Run]:
    state = tmp_path_factory.mktemp("state") / "dev.sqlite"
    hashes = {}
    with running_mock(state) as mock:
        for task_id, label in LABELS.items():
            for ref in label["needed_refs"]:
                kind, record = ref.split(":")
                about = c.About(type=kind, id=record)
                body = {"about": about.model_dump(), "question": "What should I record?"}
                employee = TASKS[task_id]["employee_id"]
                mock.call("POST", f"/v1/employees/{employee}/questions", task_id, body)
            if label["expected_write"]:
                hashes[task_id] = _confirm_and_write(mock, task_id, label)
    after = CHECKER.State(state)
    outcomes = [
        _outcome(label, task_id, CHECKER.sources_for(WORLD, after, TASKS[task_id]))
        for task_id, label in LABELS.items()
    ]
    yield Run(hashes, CHECKER.evaluate(WORLD, LABELS, outcomes, after), after.records)


def test_confirmed_draft_hash_equals_the_service_hash_for_every_write(run: Run) -> None:
    assert [t for t, (ours, theirs) in run.hashes.items() if ours != theirs] == []


def test_record_the_service_wrote_is_read_with_no_unknown_field_warning(run: Run) -> None:
    shapes: dict[str, type[r.Record]] = {
        "timesheet_id": r.Timesheet,
        "request_id": r.TravelRequest,
        "ticket_id": r.Ticket,
    }
    rows = [(next(shapes[key] for key in shapes if key in record), record) for record in run.written.values()]
    for shape, record in rows:
        shape.model_validate_json(json.dumps(record))

    assert {name for shape, record in rows for name in r.unknown_fields(shape, record)} == set()
    assert {shape for shape, _ in rows} == set(shapes.values())


def test_confirmed_drafts_cover_all_five_kinds_of_write() -> None:
    assert len({_extras(label).kind for label in WRITES.values()}) == 5


def test_run_carried_by_the_shapes_passes_every_check_on_every_request(run: Run) -> None:
    failed = {
        p["task_id"]: [k for k, ok in p["checks"].items() if not ok]
        for p in run.report["per_task"]
        if not p["passed"]
    }

    assert (failed, run.report["format_errors"]) == ({}, [])


def test_run_carried_by_the_shapes_passes_the_nine_gates(run: Run) -> None:
    assert [name for name, gate in run.report["gates"].items() if not gate["passed"]] == []
