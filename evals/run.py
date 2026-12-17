"""Run the assistant on a world and score it with the checker. Step 0 freezes the command line only.

python -m evals.run --world dev
python -m evals.run --world dev --task <id> --task <id>
python -m evals.run --world dev --submission examples.json     (scores a file, runs nothing)
"""

import argparse
from dataclasses import dataclass
from pathlib import Path

WORLDS = ("dev", "renamed", "reworded", "policy-edges", "adversarial", "faults")


class RunError(Exception):
    """A run that cannot start or finish. The message says why."""


@dataclass(frozen=True, slots=True)
class World:
    name: str
    data: Path  # a folder holding dataset.json, served by the mock
    labels: Path


def world(name: str, root: Path) -> World:
    """The world's data folder and labels, in the development layout. A world not built yet is refused."""
    found = World(name=name, data=root / "data" / name, labels=root / "feedback" / f"{name}_labels.json")
    if not (found.data / "dataset.json").is_file() or not found.labels.is_file():
        raise RunError(f"world {name!r} has no dataset.json in {found.data} or no labels at {found.labels}")
    return found


def parser() -> argparse.ArgumentParser:
    options = argparse.ArgumentParser(prog="evals.run", description="Run a world and score it.")
    options.add_argument("--world", choices=WORLDS, required=True)
    options.add_argument("--seed", type=int, default=0, help="for a generated world")
    options.add_argument("--task", action="append", help="only this request. May be given again")
    options.add_argument("--repeat", type=int, default=1, help="runs of one world, each on a fresh state")
    options.add_argument("--out", type=Path, default=Path("runs"), help="each run gets a dated folder here")
    options.add_argument("--submission", type=Path, help="score this file and do not run the assistant")
    options.add_argument("--replay", type=Path, help="recorded model replies, in place of live calls")
    return options


if __name__ == "__main__":
    parser().parse_args()
    raise SystemExit("evals.run is not built yet (PLAN.md, Day 4)")
