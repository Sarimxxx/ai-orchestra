"""Reading typed rows (README.md)."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from importer.encoding import delimiter, read_text
from importer.schema import Schema, ValueProblem


@dataclass(frozen=True)
class RowError:
    line: int
    column: str
    message: str


@dataclass
class ImportResult:
    rows: list[dict[str, Any]] = field(default_factory=list)
    errors: list[RowError] = field(default_factory=list)


def read_rows(path: str | Path, schema: Schema) -> ImportResult:
    text = read_text(path)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter(text))
    result = ImportResult()
    header = next(reader, None)
    if header is None:
        return result
    found = schema.find(header)
    for column in schema.columns:
        if column.name not in found and column.required:
            result.errors.append(RowError(1, column.name, "missing column"))
    if result.errors:
        return result
    end = reader.line_num  # last physical line of the previous record
    for record in reader:
        number, end = end + 1, reader.line_num  # the record starts after the previous one
        if not record:
            continue
        row: dict[str, Any] = {}
        problems = []
        for column in schema.columns:
            index = found.get(column.name)
            raw = record[index] if index is not None and index < len(record) else None
            try:
                row[column.name] = column.convert(raw)
            except ValueProblem as exc:
                problems.append(RowError(number, column.name, str(exc)))
        if problems:
            result.errors.extend(problems)
        else:
            result.rows.append(row)
    return result
