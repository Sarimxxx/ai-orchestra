"""Schema and field definitions."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from formcheck.conditions import Condition


class _UnsetType:
    """Sentinel type distinguishing omitted defaults from ``None``."""

    def __repr__(self) -> str:
        return "UNSET"


UNSET: Any = _UnsetType()


@dataclass(frozen=True)
class Field:
    """Declarative specification for one form field."""

    name: str
    type: str
    required: bool = False
    default: Any = UNSET
    when: Condition | None = None
    min_length: int | None = None
    max_length: int | None = None
    min_value: int | float | None = None
    max_value: int | float | None = None
    choices: Sequence[Any] | None = None
    sub_schema: Schema | None = None
    item_schema: Schema | None = None

    def has_default(self) -> bool:
        """Return ``True`` when an explicit default value (including ``None``) is set."""
        return self.default is not UNSET

    def is_nested(self) -> bool:
        """Return ``True`` when this field carries a nested object or item schema."""
        return self.sub_schema is not None or self.item_schema is not None


@dataclass(frozen=True)
class Schema:
    """Collection of fields describing an object payload."""

    fields: Sequence[Field]
    allow_unknown: bool = False

    def field_names(self) -> tuple[str, ...]:
        """Return declared field names in declaration order."""
        return tuple(fld.name for fld in self.fields)

    def get_field(self, name: str) -> Field | None:
        """Look up a declared field by name, or ``None`` if absent."""
        for fld in self.fields:
            if fld.name == name:
                return fld
        return None

    def required_fields(self) -> tuple[str, ...]:
        """Return names of fields marked ``required=True`` without a ``when`` guard."""
        return tuple(fld.name for fld in self.fields if fld.required and fld.when is None)

    def conditional_fields(self) -> tuple[str, ...]:
        """Return names of fields carrying a ``when`` condition."""
        return tuple(fld.name for fld in self.fields if fld.when is not None)

    def nested_field_names(self) -> tuple[str, ...]:
        """Return names of fields with a ``sub_schema`` or ``item_schema``."""
        return tuple(fld.name for fld in self.fields if fld.is_nested())

    def default_keys(self) -> tuple[str, ...]:
        """Return names of fields that declare a default value."""
        return tuple(fld.name for fld in self.fields if fld.has_default())
