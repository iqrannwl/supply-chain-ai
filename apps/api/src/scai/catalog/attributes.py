"""Category attribute definitions and product attribute validation (FR-CAT-01/02).

A category defines typed attributes; children inherit their ancestors' attributes and may add
their own but not redefine an inherited key. A product's attributes are validated against the
effective schema of its category: unknown keys, wrong types, missing required values and values
outside an enum's options are rejected. Numbers are stored as decimal strings (no floats).
"""

from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

AttributeType = Literal["text", "number", "boolean", "enum"]


class AttributeDef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    label: str = Field(min_length=1, max_length=100)
    type: AttributeType
    required: bool = False
    options: list[str] | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def _options_only_for_enum(self) -> "AttributeDef":
        if self.type == "enum":
            if not self.options:
                raise ValueError("an enum attribute needs options")
            if len(set(self.options)) != len(self.options):
                raise ValueError("enum options must be unique")
            if any(not 1 <= len(o) <= 100 for o in self.options):
                raise ValueError("enum options must be 1-100 characters")
        elif self.options is not None:
            raise ValueError("options are only allowed for enum attributes")
        return self


def merge(inherited: list[AttributeDef], own: list[AttributeDef]) -> list[AttributeDef]:
    """Effective schema: ancestors first, then the category's own. Raises on a redefined key."""
    seen = {a.key for a in inherited}
    for attribute in own:
        if attribute.key in seen:
            raise ValueError(f"attribute {attribute.key!r} is already defined by a parent category")
        seen.add(attribute.key)
    return [*inherited, *own]


def check_unique(own: list[AttributeDef]) -> None:
    keys = [a.key for a in own]
    duplicates = sorted({k for k in keys if keys.count(k) > 1})
    if duplicates:
        raise ValueError(f"duplicate attribute keys: {', '.join(duplicates)}")


def validate(
    schema: list[AttributeDef], values: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, str]]:
    """Returns (normalised values, field errors keyed by attribute)."""
    by_key = {a.key: a for a in schema}
    errors: dict[str, str] = {}
    clean: dict[str, Any] = {}
    for key in values:
        if key not in by_key:
            errors[key] = "not an attribute of this category"
    for attribute in schema:
        value = values.get(attribute.key)
        if value is None or value == "":
            if attribute.required:
                errors[attribute.key] = "required"
            continue
        if attribute.type == "text":
            if not isinstance(value, str) or len(value) > 500:
                errors[attribute.key] = "must be text of at most 500 characters"
                continue
            clean[attribute.key] = value
        elif attribute.type == "boolean":
            if not isinstance(value, bool):
                errors[attribute.key] = "must be true or false"
                continue
            clean[attribute.key] = value
        elif attribute.type == "number":
            if isinstance(value, bool) or not isinstance(value, str | int | float):
                errors[attribute.key] = "must be a number"
                continue
            try:
                number = Decimal(str(value))
            except InvalidOperation:
                errors[attribute.key] = "must be a number"
                continue
            if not number.is_finite():
                errors[attribute.key] = "must be a finite number"
                continue
            clean[attribute.key] = format(number.normalize(), "f")
        else:  # enum
            if value not in (attribute.options or []):
                errors[attribute.key] = f"must be one of: {', '.join(attribute.options or [])}"
                continue
            clean[attribute.key] = value
    return clean, errors
