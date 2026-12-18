"""The schema sent to the model. Measured on 2026-12-18: the deployments refuse `oneOf` and `minimum`."""

from datetime import date
from typing import Annotated, Any, Literal

import pytest
from pydantic import Field

from core.contracts import ContractError, Minutes, Monday, Shape, Text
from core.llm.schemas import output_schema


class Claim(Shape):
    minutes: Minutes | None = None
    category: Literal["project", "admin"]
    quote: Text


class Claims(Shape):
    """What a reader returns."""

    claims: Annotated[tuple[Claim, ...], Field(max_length=40)] = ()
    day: date


class Week(Shape):
    week_start: Annotated[Monday, Field(description="A Monday")]


class ByDate(Shape):
    kind: Literal["date"]


class ByName(Shape):
    kind: Literal["name"]


class Either(Shape):
    found: Annotated[ByDate | ByName, Field(discriminator="kind")]


class Pair(Shape):
    both: tuple[int, str]


def _keys(schema: Any) -> set[str]:
    """Every keyword used anywhere in the schema, leaving out the field names."""
    if isinstance(schema, list):
        return {key for item in schema for key in _keys(item)}
    if not isinstance(schema, dict):
        return set()
    below = [v for k, v in schema.items() if k not in ("properties", "$defs")]
    named = [v for k in ("properties", "$defs") for v in schema.get(k, {}).values()]
    return set(schema) | {key for item in [*below, *named] for key in _keys(item)}


def test_output_schema_uses_only_keywords_the_deployments_accept() -> None:
    accepted = {
        "$defs",
        "$ref",
        "additionalProperties",
        "anyOf",
        "description",
        "enum",
        "format",
        "items",
        "minLength",
    }
    accepted |= {"properties", "required", "type"}

    assert _keys(output_schema(Claims)) == accepted


def test_output_schema_asks_for_every_field_so_a_missing_one_is_never_read_as_nothing_found() -> None:
    schema = output_schema(Claims)

    assert (schema["required"], schema["$defs"]["Claim"]["required"]) == (
        ["claims", "day"],
        ["minutes", "category", "quote"],
    )


def test_output_schema_refuses_an_unknown_field_at_every_level() -> None:
    schema = output_schema(Claims)

    assert (schema["additionalProperties"], schema["$defs"]["Claim"]["additionalProperties"]) == (
        False,
        False,
    )


def test_output_schema_keeps_a_field_description_the_shape_gives() -> None:
    assert output_schema(Week)["properties"]["week_start"]["description"] == "A Monday"


@pytest.mark.parametrize("shape", [Either, Pair], ids=["discriminated union", "fixed-length tuple"])
def test_output_schema_of_a_shape_the_deployments_refuse_is_refused_before_any_call(
    shape: type[Shape],
) -> None:
    with pytest.raises(ContractError, match="must be flat"):
        output_schema(shape)
