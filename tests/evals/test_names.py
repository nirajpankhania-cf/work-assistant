"""The renamer: every name of the development world replaced, by seed, in one pass, and back again."""

import json
import re
from pathlib import Path
from typing import Any

import pytest

from evals.worlds.check import broken_references, old_names, old_names_in
from evals.worlds.names import Names, new_names

ROOT = Path(__file__).resolve().parents[2]
WORLD: dict[str, Any] = json.loads((ROOT / "data/dev/dataset.json").read_text(encoding="utf-8"))
LABELS: dict[str, Any] = json.loads((ROOT / "feedback/dev_labels.json").read_text(encoding="utf-8"))


# ---------- replacing ----------
def test_rename_changes_keys_and_text_and_leaves_longer_words_alone() -> None:
    names = Names({"Ash": "Oak"})

    assert names.rename({"Ash": ["Ash and Ashes", 3, None]}) == {"Oak": ["Oak and Ashes", 3, None]}


def test_rename_keeps_the_lists_that_the_checker_compares_in_order() -> None:
    # The mock and the checker sort these by code and by ID, and the codes and IDs have new names.
    names = Names({"A-1": "Z-1", "B-1": "C-1"})
    entries = [{"day": "2031-01-06", "code": code} for code in ("A-1", "B-1")]

    renamed = names.rename({"entries": entries, "policy_ids": ["A-1", "B-1"]})

    assert ([row["code"] for row in renamed["entries"]], renamed["policy_ids"]) == (
        ["C-1", "Z-1"],
        ["C-1", "Z-1"],
    )


# ---------- the new names ----------
SEEDS = (0, 1, 2, 3, 4, 5, 6, 7)


@pytest.fixture(scope="module", params=SEEDS, ids=lambda seed: f"seed {seed}")
def names(request: pytest.FixtureRequest) -> Names:
    return new_names(WORLD, request.param)


def _said(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


def test_new_names_leave_no_old_name_in_any_field(names: Names) -> None:
    renamed = _said([names.rename(WORLD), names.rename(LABELS)])

    assert old_names_in(renamed, old_names(WORLD)) == []


def test_new_names_break_no_reference(names: Names) -> None:
    assert broken_references(names.rename(WORLD), names.rename(LABELS)) == []


def test_renaming_back_gives_the_development_files_exactly(names: Names) -> None:
    both = [WORLD, LABELS]

    assert _said(names.back().rename(names.rename(both))) == _said(both)


def test_new_names_change_nothing_else_in_a_policy(names: Names) -> None:
    # The product compares the sentences with a reviewed copy. Only the values it states may differ.
    before, after = (
        [re.sub(r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+|(?<=to the )[^.]+(?= queue)", "_", text) for text in texts]
        for texts in (WORLD["policies"].values(), names.rename(WORLD["policies"]).values())
    )

    assert after == before


def test_new_names_vary_in_shape(names: Names) -> None:
    world = names.rename(WORLD)
    clients = [client["name"] for client in world["clients"].values()]
    surnames = {row["name"].split()[-1] for row in world["employees"].values()}
    given = _said([clients, [row["name"] for row in world["employees"].values()]])
    shapes = {
        "one word": any(len(name.split()) == 1 for name in clients),
        "three words": any(len(name.split()) == 3 for name in clients),
        "apostrophe": "'" in given,
        "accent": not given.isascii(),
        "city and surname": any(city["city"] in surnames for city in world["cities"].values()),
    }

    assert [shape for shape, is_there in shapes.items() if not is_there] == []


def test_new_names_of_one_seed_are_always_the_same() -> None:
    assert new_names(WORLD, 3) == new_names(WORLD, 3)


def test_new_names_of_two_seeds_differ() -> None:
    assert new_names(WORLD, 3) != new_names(WORLD, 4)


def test_new_names_keep_the_kind_of_record_an_id_shows() -> None:
    # The mock reads the kind of a reserved ID from its first letters, and finds a preference by employee.
    new = new_names(WORLD, 1).new
    ids = [key for key in new if re.fullmatch(r"(?:WA|TR|TS|IT|E|EV)-D?\d+", key)]

    assert [key for key in ids if new[key].split("-")[0] != key.split("-")[0]] == []


def test_new_names_never_give_an_id_that_was_in_use() -> None:
    new = new_names(WORLD, 32).new  # of the first 300 seeds, 32, 133 and 159 gave one

    assert set(new) & set(new.values()) == set()


def test_rename_with_no_names_changes_nothing() -> None:
    assert Names({}).rename(["", "a b"]) == ["", "a b"]
