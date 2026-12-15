"""Segment converters (README.md, "Patterns")."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Converter:
    name: str
    regex: str
    #: Matches several segments, slashes included.
    multi: bool = False

    def matches(self, text: str) -> bool:
        return re.fullmatch(self.regex, text) is not None

    def convert(self, text: str) -> Any:
        return int(text) if self.name == "int" else text


CONVERTERS: dict[str, Converter] = {
    "str": Converter("str", r"[^/]+"),
    "int": Converter("int", r"[0-9]+"),
    "slug": Converter("slug", r"[a-z0-9-]+"),
    "path": Converter("path", r".+", multi=True),
}
