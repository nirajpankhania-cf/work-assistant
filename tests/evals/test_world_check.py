"""The checks on a world before it is served. A generator that is wrong looks like a fault of the product."""

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from evals.worlds.check import broken_references, old_names, old_names_in

ROOT = Path(__file__).resolve().parents[2]
WORLD: dict[str, Any] = json.loads((ROOT / "data/dev/dataset.json").read_text(encoding="utf-8"))
LABELS: dict[str, Any] = json.loads((ROOT / "feedback/dev_labels.json").read_text(encoding="utf-8"))
SOME_TASK = WORLD["tasks"][0]["task_id"]


# ---------- references ----------
def test_broken_references_of_the_development_world_are_none() -> None:
    assert broken_references(WORLD, LABELS) == []


def _changed(*path: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """Both files with one value in one of them replaced by a name that nothing has."""
    both = deepcopy({"world": WORLD, "labels": LABELS})
    *way, last = path
    place: Any = both
    for step in way:
        place = place[step]
    place[last] = ["GONE-1"] if isinstance(place[last], list) else "GONE-1"
    return both["world"], both["labels"]


FIRST = {kind: next(iter(WORLD[kind])) for kind in WORLD if isinstance(WORLD[kind], dict) and WORLD[kind]}
PLACES: dict[str, tuple[Any, ...]] = {
    "manager": ("world", "employees", "E-1042", "manager_id"),
    "home city": ("world", "employees", "E-1042", "home_office"),
    "client's city": ("world", "clients", FIRST["clients"], "site", "city"),
    "project's client": ("world", "projects", FIRST["projects"], "client_id"),
    "code's project": ("world", "codes", FIRST["codes"], "project_id"),
    "assignment's project": ("world", "assignments", FIRST["assignments"], "project_id"),
    "note's author": ("world", "notes", FIRST["notes"], "employee_id"),
    "event's organizer": ("world", "events", FIRST["events"], "organizer"),
    "message's reader": ("world", "messages", FIRST["messages"], "to"),
    "resource's owner": ("world", "resources", FIRST["resources"], "owner_history", 0, "owner_id"),
    "group's members": ("world", "groups", FIRST["groups"], "members"),
    "ticket's queue": ("world", "tickets", FIRST["tickets"], "queue"),
    "trip's option": ("world", "travel_requests", "TR-0315", "option_id"),
    "answer's task": ("world", "answers", FIRST["answers"], "task_id"),
    "simulated draft's code": ("world", "sim", SOME_TASK, "confirm", "charge_code"),
    "simulated questions": ("world", "sim", SOME_TASK, "needed"),
    "lost acknowledgments": ("world", "faults", "lost_ack"),
    "label's code": ("labels", SOME_TASK, "facts", "charge_code"),
    "label's receipt": ("labels", SOME_TASK, "receipt_ref"),
    "label's evidence": ("labels", SOME_TASK, "evidence_groups", 0),
    "label's policies": ("labels", SOME_TASK, "policy_ids"),
}


@pytest.mark.parametrize("path", PLACES.values(), ids=PLACES)
def test_broken_references_names_the_place_that_points_at_nothing(path: tuple[Any, ...]) -> None:
    found = broken_references(*_changed(*path))

    assert len(found) >= 1 and all("GONE-1" in each for each in found)


@pytest.mark.parametrize("kind", ["employees", "events", "notes", "policies", "resources", "cities"])
def test_broken_references_finds_a_record_kept_under_another_id(kind: str) -> None:
    world = deepcopy(WORLD)
    world[kind]["GONE-1"] = world[kind].pop(FIRST[kind])

    assert broken_references(world, LABELS) != []


def test_broken_references_finds_a_fare_kept_for_an_unknown_trip() -> None:
    world = deepcopy(WORLD)
    world["quotes"]["E-1042|Austin|Gone|2026-07-29|2026-07-30"] = []

    assert broken_references(world, LABELS) == ["quotes: E-1042|Austin|Gone|2026-07-29|2026-07-30"]


# ---------- old names ----------
def test_old_names_hold_the_ids_and_every_name_a_record_carries() -> None:
    found = old_names(WORLD)

    assert found >= {
        "WA-D001", "TR-0401", "OPT-D0002", "Nora Cruz", "Marcus", "Halloran", "Larkfield Mutual", "Ivory",
        "Phoenix", "PHX", "Harbor rollout", "MEA-DEL-01", "INT-ADM", "Meadowbridge Workspace",
        "Analytics Access", "alderquay.example", "mailbox.example", "Jonah", "Service Desk - Access Issues",
        "AQ-TIME-2024",
    }  # fmt: skip


def test_old_names_leave_out_ordinary_words() -> None:
    assert (
        old_names(WORLD) & {"Delivery", "Advisory", "Workspace", "The", "Access", "Phase", "learning"}
        == set()
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("seen in PHOENIX today", ["PHOENIX"]),
        ('{"code": "INT-ADM"}', ["INT-ADM"]),
        ("mail lena.brandt@post.example", ["brandt", "lena"]),
        ("CL-D01x and CL-D01", ["CL-D01"]),
    ],
    ids=["other capitals", "inside JSON", "in an address", "an ID"],
)
def test_old_names_in_a_text_finds_each_whole_one(text: str, expected: list[str]) -> None:
    assert old_names_in(text, old_names(WORLD)) == expected


def test_old_names_in_a_text_without_one_is_empty() -> None:
    assert old_names_in("Phoenixes and Marcusson", old_names(WORLD)) == []
