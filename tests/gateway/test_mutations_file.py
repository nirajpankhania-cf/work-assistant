"""A refactor that moves guarded text must fail here in seconds, not later in the mutation run."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_every_declared_mutation_still_applies_exactly_once() -> None:
    spec = importlib.util.spec_from_file_location("mutation_check", ROOT / "scripts" / "mutation_check.py")
    assert spec is not None and spec.loader is not None
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)

    assert runner.stale(runner.load(ROOT / "mutations.toml")) == []
