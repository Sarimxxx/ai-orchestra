"""A quick look at a file: header and first records, untyped."""

from __future__ import annotations

import csv
from pathlib import Path


def preview(path: str | Path, limit: int = 5) -> list[list[str]]:
    with open(path, encoding="utf-8", newline="") as handle:
        first = handle.readline()
        handle.seek(0)
        reader = csv.reader(handle, delimiter=";" if ";" in first else ",")
        rows = []
        for record in reader:
            rows.append(record)
            if len(rows) > limit:
                break
    return rows
