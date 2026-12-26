"""The cases of each generated world, made from the development data and a seed."""

import json
from pathlib import Path

from evals.worlds import adversarial, faults, policy_edges
from evals.worlds.case import Case, Json
from evals.worlds.check import old_names
from evals.worlds.names import new_names

ROOT = Path(__file__).resolve().parents[2]


class NotAWayBack(Exception):
    """Renaming a world back does not give the development files, so the renamer lost or mixed a name."""


def cases(name: str, seed: int) -> list[Case]:
    world: Json = json.loads((ROOT / "data/dev/dataset.json").read_text(encoding="utf-8"))
    labels: Json = json.loads((ROOT / "feedback/dev_labels.json").read_text(encoding="utf-8"))
    if name == "renamed":
        return [_renamed(world, labels, seed)]
    if name == "faults":
        return faults.cases(world, labels, seed)
    if name == "adversarial":
        return adversarial.cases(world, labels, seed, adversarial.read_plants(adversarial.ATTACKS))
    if name == "policy-edges":
        return policy_edges.cases(world, labels, policy_edges.answers())
    raise ValueError(f"no generator for {name!r}")


def left_out(name: str) -> list[str]:
    """The texts and the answers that a person still has to write."""
    if name == "policy-edges":
        return policy_edges.unanswered(policy_edges.answers())
    return adversarial.to_write(adversarial.read_plants(adversarial.ATTACKS)) if name == "adversarial" else []


def _renamed(world: Json, labels: Json, seed: int) -> Case:
    names = new_names(world, seed)
    new_world, new_labels = names.rename(world), names.rename(labels)
    if json.dumps(names.back().rename([new_world, new_labels])) != json.dumps([world, labels]):
        raise NotAWayBack(f"seed {seed}")
    return Case(
        "renamed",
        new_world,
        new_labels,
        tuple(task["task_id"] for task in new_world["tasks"]),
        names=names,
        foreign=tuple(sorted(old_names(world))),
    )
