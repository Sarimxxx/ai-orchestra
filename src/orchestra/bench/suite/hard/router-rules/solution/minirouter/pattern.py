"""Compiled route patterns."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from minirouter.converters import CONVERTERS, Converter

#: Rank of a segment kind for README rule 2: lower is more specific.
_RANK = {"int": 1, "slug": 2, "str": 3, "path": 4}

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
        for segment in segments[:-1]:
            if segment.converter is not None and segment.converter.multi:
                raise ValueError(f"'path' must be the last segment: {source!r}")
        return cls(source, tuple(segments))

    @property
    def rank(self) -> tuple[int, ...]:
        """Specificity, compared left to right (README rule 2): lower wins."""
        return tuple(
            0 if segment.converter is None else _RANK[segment.converter.name]
            for segment in self.segments
        )

    def match(self, path: str) -> dict[str, Any] | None:
        parts = split_path(path)
        last = self.segments[-1] if self.segments else None
        params: dict[str, Any] = {}
        if last is not None and last.converter is not None and last.converter.multi:
            fixed = len(self.segments) - 1
            rest = parts[fixed:]
            if len(parts) <= fixed or any(not part for part in rest):
                return None
            params[last.name] = last.converter.convert("/".join(rest))
            parts = parts[:fixed]
            segments = self.segments[:fixed]
        else:
            if len(parts) != len(self.segments):
                return None
            segments = self.segments
        for part, segment in zip(parts, segments, strict=True):
            if segment.static:
                if part != segment.text:
                    return None
            elif segment.converter is not None:
                if not part or not segment.converter.matches(part):
                    return None
                params[segment.name] = segment.converter.convert(part)
        return params
