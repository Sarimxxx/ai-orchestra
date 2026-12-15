"""Compiled route patterns."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from minirouter.converters import CONVERTERS, Converter

_PARAM = re.compile(r"^\{(?P<name>[A-Za-z_][A-Za-z0-9_]*)(?::(?P<conv>[a-z]+))?\}$")


@dataclass(frozen=True)
class Segment:
    text: str
    #: ``None`` for a static segment.
    converter: Converter | None = None
    name: str = ""

    @property
    def static(self) -> bool:
        return self.converter is None


def split_path(path: str) -> list[str]:
    return path.split("/")[1:]


@dataclass(frozen=True)
class Pattern:
    source: str
    segments: tuple[Segment, ...]

    @classmethod
    def compile(cls, source: str) -> Pattern:
        if not source.startswith("/"):
            raise ValueError(f"pattern must start with '/': {source!r}")
        segments = []
        names: set[str] = set()
        for text in split_path(source):
            found = _PARAM.match(text)
            if found is None:
                segments.append(Segment(text))
                continue
            conv_name = found["conv"] or "str"
            if conv_name not in CONVERTERS:
                raise ValueError(f"unknown converter {conv_name!r} in {source!r}")
            if found["name"] in names:
                raise ValueError(f"duplicate parameter {found['name']!r} in {source!r}")
            names.add(found["name"])
            segments.append(Segment(text, CONVERTERS[conv_name], found["name"]))
        return cls(source, tuple(segments))

    def match(self, path: str) -> dict[str, Any] | None:
        parts = split_path(path)
        if len(parts) != len(self.segments):
            return None
        params: dict[str, Any] = {}
        for part, segment in zip(parts, self.segments, strict=True):
            if segment.static:
                if part != segment.text:
                    return None
            elif segment.converter is not None:
                if not part or not segment.converter.matches(part):
                    return None
                params[segment.name] = segment.converter.convert(part)
        return params
