"""Report table rendering (README.md, "Formatting rules")."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from tabfmt.align import Column, format_cell, pad_cell, resolve_alignment


def _format_row(cells: Sequence[str], widths: Sequence[int], aligns: Sequence[str]) -> str:
    padded = [
        pad_cell(text, width, align)
        for text, width, align in zip(cells, widths, aligns, strict=True)
    ]
    return "| " + " | ".join(padded) + " |"


def _separator(widths: Sequence[int]) -> str:
    return "| " + " | ".join("-" * width for width in widths) + " |"


def render_report(
    title: str,
    columns: Sequence[Column],
    rows: Sequence[Sequence[Any]],
    totals: Sequence[Any] | None = None,
) -> str:
    if not columns:
        raise ValueError("at least one column is required")
    for row in rows:
        if len(row) != len(columns):
            raise ValueError("row length does not match columns")
    if totals is not None and len(totals) != len(columns):
        raise ValueError("totals length does not match columns")

    col_values = [[row[i] for row in rows] for i in range(len(columns))]
    aligns = [
        resolve_alignment(col, vals) for col, vals in zip(columns, col_values, strict=True)
    ]
    headers = [format_cell(col.name, col) for col in columns]
    formatted_rows = [
        [format_cell(val, col) for val, col in zip(row, columns, strict=True)]
        for row in rows
    ]
    formatted_totals = (
        [format_cell(val, col) for val, col in zip(totals, columns, strict=True)]
        if totals is not None
        else None
    )

    widths: list[int] = []
    for idx in range(len(columns)):
        candidates = [len(headers[idx])] + [len(row[idx]) for row in formatted_rows]
        if formatted_totals is not None:
            candidates.append(len(formatted_totals[idx]))
        widths.append(max(candidates))

    lines = [title, "", _format_row(headers, widths, aligns), _separator(widths)]
    lines.extend(_format_row(row, widths, aligns) for row in formatted_rows)
    if formatted_totals is not None:
        lines.append(_separator(widths))
        lines.append(_format_row(formatted_totals, widths, aligns))
    return "\n".join(lines)
