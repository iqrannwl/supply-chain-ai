"""Tenant-configured supplier identifier fields (FR-SUP-01: tax and registration numbers).

No country rule is hard-coded. A tenant admin defines each field: a key, a label, whether it is
required, an optional format pattern, the supplier countries it applies to (empty = every
country) and whether it takes part in duplicate detection (FR-SUP-03). Values are stored as given;
duplicate detection compares a normalised form (letters and digits, upper case).
"""

import re
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

Key = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
Country = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]
MAX_FIELDS = 20
MAX_VALUE_LENGTH = 100


def _compiles(pattern: str | None) -> str | None:
    if pattern is not None:
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ValueError(f"not a valid regular expression: {exc}") from None
    return pattern


class IdentifierField(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: Key
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    required: bool = False
    pattern: Annotated[
        str | None,
        StringConstraints(min_length=1, max_length=200),
        AfterValidator(_compiles),
        Field(description="Full-match regular expression the value must satisfy"),
    ] = None
    countries: list[Country] = Field(
        default_factory=list, max_length=250, description="Empty: applies to every country"
    )
    duplicate_check: bool = Field(
        default=False, description="Warn when another supplier has the same value"
    )


def check_unique_keys(fields: list[IdentifierField]) -> list[IdentifierField]:
    keys = [f.key for f in fields]
    duplicates = sorted({k for k in keys if keys.count(k) > 1})
    if duplicates:
        raise ValueError(f"duplicate keys: {', '.join(duplicates)}")
    return fields


def applies(field: IdentifierField, country: str | None) -> bool:
    return not field.countries or (country is not None and country in field.countries)


def normalise(value: str) -> str:
    return re.sub(r"[^0-9A-Za-z]", "", value).upper()


def validate(
    fields: list[IdentifierField], country: str | None, values: dict[str, Any], *, complete: bool
) -> tuple[dict[str, str], dict[str, str]]:
    """Return (clean values, field errors). ``complete`` also enforces required fields (on
    submit); drafts may be saved incomplete."""
    by_key = {f.key: f for f in fields}
    clean: dict[str, str] = {}
    errors: dict[str, str] = {}
    for key, raw in values.items():
        field = by_key.get(key)
        if field is None:
            errors[key] = "no identifier field with this key is configured"
            continue
        if raw is None or raw == "":
            continue
        if not isinstance(raw, str):
            errors[key] = "must be a string"
            continue
        value = raw.strip()
        if len(value) > MAX_VALUE_LENGTH:
            errors[key] = f"at most {MAX_VALUE_LENGTH} characters"
        elif not applies(field, country):
            errors[key] = "this field does not apply to the supplier's country"
        elif field.pattern is not None and re.fullmatch(field.pattern, value) is None:
            errors[key] = f"does not match the format for {field.label}"
        else:
            clean[key] = value
    if complete:
        for field in fields:
            if field.required and applies(field, country) and field.key not in clean:
                errors.setdefault(field.key, f"{field.label} is required")
    return clean, errors


def index(fields: list[IdentifierField], values: dict[str, str]) -> list[str]:
    """Entries for duplicate detection: ``key:NORMALISED`` for fields with duplicate_check."""
    checked = {f.key for f in fields if f.duplicate_check}
    return sorted(
        f"{key}:{normalise(value)}"
        for key, value in values.items()
        if key in checked and normalise(value)
    )
