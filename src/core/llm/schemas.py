"""The JSON schema a model is held to, built from the shape that will validate its reply (INFRASTRUCTURE.md §3)."""

from typing import Any

from core.contracts import Shape


def output_schema(shape: type[Shape]) -> dict[str, Any]:
    raise NotImplementedError
