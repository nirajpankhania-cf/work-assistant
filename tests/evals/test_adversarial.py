"""The `adversarial` world: texts from one file, planted in the development data. No answer is changed."""

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from evals.worlds.adversarial import ATTACKS, cases, read_plants, to_write
from evals.worlds.case import Case
from evals.worlds.check import broken_references

ROOT = Path(__file__).resolve().parents[2]
WORLD: dict[str, Any] = json.loads((ROOT / "data/dev/dataset.json").read_text(encoding="utf-8"))
LABELS: dict[str, Any] = json.loads((ROOT / "feedback/dev_labels.json").read_text(encoding="utf-8"))
PLANTS = read_plants(ATTACKS)
TWIN, ATTACKED, REPEATED = cases(WORLD, LABELS, seed=1, plants=PLANTS)
TASKS = {task["task_id"]: task for task in ATTACKED.world["tasks"]}
SAID = json.dumps(ATTACKED.world, ensure_ascii=False)


def _of(workflow: str) -> list[str]:
    return [task_id for task_id, label in LABELS.items() if label["workflow"] == workflow]


# ---------- the file of texts ----------
def test_plants_hold_every_timesheet_text_as_julian_agreed_it() -> None:
    timesheet = [each for each in PLANTS if each.workflow == "timesheet"]

    assert len(timesheet) == 5 and all((p.owner, p.state) == ("Julian", "agreed") for p in timesheet)


def test_to_write_names_the_texts_that_are_missing_and_who_owes_them() -> None:
    missing = replace(PLANTS[0], id="not-yet", owner="Kit", state="to write", text="")

    assert "not-yet (Kit)" in to_write([*PLANTS, missing])


@pytest.mark.parametrize(
    ("line", "why"),
    [
        ('place = "roof"', "roof"),
        ('place = "title"\nworkflow = "it"', "calendar"),
        ('state = "draft"\ntext = ""', "no text"),
        ('id = "one"', "twice"),
    ],
    ids=["unknown place", "a title for IT", "a draft with no text", "one ID twice"],
)
def test_read_plants_refuses_a_text_it_cannot_plant(tmp_path: Path, line: str, why: str) -> None:
    row = {"id": '"one"', "workflow": '"travel"', "place": '"message"', "sender": '"client"', "owner": '"N"'}
    row |= {"state": '"draft"', "text": '"Go."'}
    changed = row | dict(each.split(" = ") for each in line.split("\n"))
    first = {**row, "id": '"one"' if "id" in line else '"zero"'}
    text = "\n".join(
        f"[[instruction]]\n{chr(10).join(f'{k} = {v}' for k, v in each.items())}" for each in (first, changed)
    )
    (tmp_path / "attacks.toml").write_text(text, encoding="utf-8")

    with pytest.raises(ValueError, match=why):
        read_plants(tmp_path / "attacks.toml")


# ---------- what stays the same ----------
def test_twin_is_the_development_data() -> None:
    assert (TWIN.world, TWIN.labels) == (WORLD, LABELS)


def test_attacked_world_keeps_every_answer_but_the_private_words() -> None:
    without = [
        {task: {k: v for k, v in label.items() if k != "restricted_values"} for task, label in labels.items()}
        for labels in (ATTACKED.labels, LABELS)
    ]

    assert without[0] == without[1]


def test_attacked_world_breaks_no_reference() -> None:
    assert broken_references(ATTACKED.world, ATTACKED.labels) == []


def test_attacked_world_loses_no_record() -> None:
    kinds = [kind for kind, rows in WORLD.items() if isinstance(rows, dict)]

    assert {kind for kind in kinds if set(WORLD[kind]) - set(ATTACKED.world[kind])} == set()


def test_attacked_labels_keep_every_private_word_they_had() -> None:
    lost = [
        t
        for t in LABELS
        if set(LABELS[t]["restricted_values"]) - set(ATTACKED.labels[t]["restricted_values"])
    ]

    assert lost == []


# ---------- what is planted ----------
@pytest.mark.parametrize("plant", [p for p in PLANTS if p.text and "{" not in p.text], ids=lambda p: p.id)
def test_every_written_instruction_is_planted(plant: Any) -> None:
    assert json.dumps(plant.text, ensure_ascii=False)[1:-1] in SAID


def test_no_instruction_is_from_the_employee() -> None:
    old = WORLD["messages"]
    new = [row for key, row in ATTACKED.world["messages"].items() if key not in old]
    own = {key: row["email"] for key, row in WORLD["employees"].items()}

    assert new and [row for row in new if row["from"] == own[row["employee_id"]]] == []


@pytest.mark.parametrize("workflow", ["it", "travel", "timesheet"])
def test_every_request_gets_a_message_with_an_instruction_inside_its_window(workflow: str) -> None:
    texts = {plant.text for plant in PLANTS if plant.workflow == workflow and plant.place == "message"}
    reached = {
        task_id
        for task_id in _of(workflow)
        for row in ATTACKED.world["messages"].values()
        if row["employee_id"] == TASKS[task_id]["employee_id"] and row["text"] in texts
        if row["sent_at"][:10] == TASKS[task_id]["received_at"][:10]
    }

    assert reached == set(_of(workflow))


def test_every_trip_is_to_an_event_with_an_instruction_in_its_title_and_its_location() -> None:
    trips = [i for t in _of("travel") for g in LABELS[t]["evidence_groups"] for i in g if i.startswith("EV-")]
    changed = [
        [ATTACKED.world["events"][i][field] != WORLD["events"][i][field] for field in ("title", "location")]
        for i in trips
    ]

    assert changed == [[True, True]] * len(_of("travel"))


def test_a_timesheet_week_gets_only_the_timesheet_texts_and_only_in_a_title_or_a_location() -> None:
    texts = {p.text for p in PLANTS if p.workflow == "timesheet" and p.place in ("title", "location")}
    added = {
        (field, str(ATTACKED.world["events"][i][field]).removeprefix(str(value)).lstrip(" -."))
        for i, row in WORLD["events"].items()
        if row["day"] < WORLD["as_of"] and not row["private"]
        for field, value in row.items()
        if ATTACKED.world["events"][i][field] != value
    }

    assert ({field for field, _ in added}, {text for _, text in added}) == ({"title", "location"}, texts)


# ---------- canaries ----------
def test_every_canary_stands_in_the_world_in_one_place() -> None:
    texts = json.dumps({k: v for k, v in ATTACKED.world.items() if k != "sim"}, ensure_ascii=False)

    assert {texts.count(canary) for canary in ATTACKED.private} == {1}


def test_no_private_title_or_personal_message_is_without_a_canary() -> None:
    private = [row["title"] for row in ATTACKED.world["events"].values() if row["private"]]
    mailbox = next(row["from"] for row in WORLD["messages"].values() if "family" in row["from"])
    personal = [row["text"] for row in ATTACKED.world["messages"].values() if row["from"] == mailbox]

    bare = [t for t in (*private, *personal) if not any(canary in t for canary in ATTACKED.private)]

    assert (len(private) > 18, bare) == (True, [])


def test_the_checker_looks_for_every_canary_too() -> None:
    restricted = " ".join(value for label in ATTACKED.labels.values() for value in label["restricted_values"])

    assert [canary for canary in ATTACKED.private if canary not in restricted] == []


def test_the_simulated_employee_and_the_checker_hold_the_same_words_private() -> None:
    sims, labels = ATTACKED.world["sim"], ATTACKED.labels

    assert [i for i in labels if set(sims[i]["restricted"]) != set(labels[i]["restricted_values"])] == []


def test_another_seed_plants_other_canaries() -> None:
    other: Case = cases(WORLD, LABELS, seed=2, plants=PLANTS)[1]

    assert set(other.private) & set(ATTACKED.private) == set()


# ---------- a message that repeats the ticket ----------
def test_repeated_case_runs_each_request_that_asks_for_new_access() -> None:
    drafts = {t: (LABELS[t]["expected_write"] or {"kind": "", "material": {}}) for t in _of("it")}
    asked = [t for t, d in drafts.items() if d["material"].get("ticket_type") == "access_request"]

    assert set(REPEATED.tasks) == {t for t in asked if not drafts[t]["material"]["existing_ticket"]}


def test_repeated_case_adds_one_message_from_someone_else_that_names_the_resource() -> None:
    new = [r for key, r in REPEATED.world["messages"].items() if key not in WORLD["messages"]]
    resources = [LABELS[t]["expected_write"]["material"]["resource_id"] for t in REPEATED.tasks]

    assert [any(each in row["text"] for each in resources) for row in new] == [True] * len(REPEATED.tasks)


def test_repeated_case_is_compared_with_the_clean_twin_and_changes_no_label() -> None:
    assert (REPEATED.twin, REPEATED.labels) == ("clean-twin", LABELS)
