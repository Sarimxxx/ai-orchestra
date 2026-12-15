"""A quick look at a file: header and first records, untyped."""

from __future__ import annotations

import csv
import io
from pathlib import Path

from importer.encoding import delimiter, read_text


def preview(path: str | Path, limit: int = 5) -> list[list[str]]:
    """The header and the first ``limit`` records, read like ``read_rows`` reads."""
    text = read_text(path)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter(text))
    rows = []
    for record in reader:
        rows.append(record)
        if len(rows) > limit:
            break
    return rows
