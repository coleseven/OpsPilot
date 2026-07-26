"""Shared validation primitives for OpsPilot contracts."""

from __future__ import annotations

from typing import Any, cast

from pydantic import BaseModel, ConfigDict
from pydantic import JsonValue as JsonValue

type JsonScalar = str | int | float | bool | None
type JsonObject = dict[str, JsonValue]


class ContractModel(BaseModel):
    """Base for public contracts.

    Unknown fields are rejected so model/provider drift fails closed. Assignment
    validation keeps long-lived workflow objects valid after construction.
    """

    model_config = ConfigDict(
        extra="forbid",
        validate_assignment=True,
        str_strip_whitespace=True,
        use_enum_values=False,
    )


def json_compatible(value: Any) -> JsonValue:
    """Convert a Pydantic-supported value into JSON-compatible primitives."""

    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    return cast(JsonValue, value)
