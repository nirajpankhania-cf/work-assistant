"""The JSON schema a model is held to, built from the shape that validates its reply (INFRASTRUCTURE.md §3).

It is looser than the shape. The deployments refuse some keywords, so those rules are checked by the shape
alone, when the reply comes back.
"""

from typing import Any, Literal, Self

from pydantic import model_validator

from core.contracts import History, Shape, Workflow, require
from core.router.week import WeekKind

# Measured on 2026-12-18: each of these is a 400. `title` and `default` only cost tokens.
_DROPPED = frozenset(
    {"title", "default", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf"}
    | {"maxLength", "minItems", "maxItems", "uniqueItems"}
)
_REFUSED = frozenset({"oneOf", "prefixItems"})  # a discriminated union, and a tuple of fixed length


def output_schema(shape: type[Shape]) -> dict[str, Any]:
    """Every field is required, so a model that found nothing has to say so and cannot leave it out."""
    built = _accepted(shape.model_json_schema())
    assert isinstance(built, dict)
    return built


def _accepted(schema: Any) -> Any:
    if isinstance(schema, list):
        return [_accepted(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    require(not _REFUSED & schema.keys(), "an output shape must be flat: no tagged union, no fixed tuple")
    kept = {key: value for key, value in schema.items() if key not in _DROPPED}
    for key, value in kept.items():
        named = key in ("properties", "$defs")  # its keys are names, so a field called "title" stays
        kept[key] = {name: _accepted(below) for name, below in value.items()} if named else _accepted(value)
    if "properties" in kept:
        kept["required"] = list(kept["properties"])
    return kept


_SLOTS: dict[Workflow, tuple[str, ...]] = {
    "timesheet": ("week_words", "week_is", "week_monday"),
    "travel": ("travel_kind", "client", "city", "request_ref"),
    "it": ("resource", "level", "history"),
}

_CHOICES: dict[Workflow, tuple[str, ...]] = {"travel": ("travel_kind",), "it": ("level", "history")}


class RequestReading(Shape):
    """What M1 reads in a request. One flat form for the three workflows, so most of it is null.

    The names are copied words, which the Router checks against the request before it uses them.
    """

    workflow: Workflow
    coverage: Literal["covered", "for_someone_else", "undo", "out_of_scope", "unclear"]
    more_than_one: bool
    week_words: str | None
    week_is: WeekKind | None
    week_monday: str | None  # a date as text: one that is no date leaves the week unread and refuses nothing
    travel_kind: Literal["new", "change"] | None
    client: str | None
    city: str | None
    request_ref: str | None
    resource: str | None
    level: Literal["read", "edit", "unknown"] | None
    history: History | None

    @model_validator(mode="after")
    def _one_workflow(self) -> Self:
        if self.coverage == "covered":  # a request we do not cover has no slots that anyone reads
            for workflow, fields in _SLOTS.items():
                for field in fields if workflow != self.workflow else ():
                    require(getattr(self, field) is None, f"{field} belongs to another workflow")
            for field in _CHOICES.get(self.workflow, ()):
                require(getattr(self, field) is not None, f"{field} is missing")
        return self
