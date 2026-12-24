from tabfmt import Column, render_report


# README: "'auto' chooses 'right' if there is at least one non-empty data value in that
# column and every non-empty data value is an int or float (excluding bool); otherwise 'left'."
# README: "When thousands=True and a value is an int (and not a bool), format with f'{value:,}'."
def test_auto_alignment_and_thousands():
    columns = [
        Column("Item"),
        Column("Count", thousands=True),
        Column("Flag"),
        Column("Ratio"),
    ]
    rows = [
        ["alpha", 1234567, True, 0.5],
        ["beta", None, False, ""],
        ["gamma", 42, True, 12.25],
    ]
    out = render_report("Metrics", columns, rows)
    expected = "\n".join(
        [
            "Metrics",
            "",
            "| Item  |     Count | Flag  | Ratio |",
            "| ----- | --------- | ----- | ----- |",
            "| alpha | 1,234,567 | True  |   0.5 |",
            "| beta  |           | False |       |",
            "| gamma |        42 | True  | 12.25 |",
        ]
    )
    assert out == expected


# README: "if max_width >= 4, replace with text[:max_width - 3] + '...'; otherwise truncate to text[:max_width]."
# README: "If totals is provided: another separator row, then the totals row"
def test_truncation_header_and_totals():
    columns = [
        Column("Description", max_width=8),
        Column("Tag", max_width=3),
        Column("Amount", thousands=True),
    ]
    rows = [
        ["Long description here", "abcdef", 1500],
        ["Short", "xy", 2500],
    ]
    out = render_report("Ledger", columns, rows, totals=["Summary line", "z", 4000])
    expected = "\n".join(
        [
            "Ledger",
            "",
            "| Descr... | Tag | Amount |",
            "| -------- | --- | ------ |",
            "| Long ... | abc |  1,500 |",
            "| Short    | xy  |  2,500 |",
            "| -------- | --- | ------ |",
            "| Summa... | z   |  4,000 |",
        ]
    )
    assert out == expected


# README: "otherwise 'left'." (empty rows must stay left-aligned)
# README: "Lines are joined with '\n' with no trailing newline."
def test_empty_rows_and_explicit_alignment():
    columns = [Column("Code", align="right"), Column("Notes")]
    out = render_report("Empty", columns, [])
    expected = "\n".join(
        [
            "Empty",
            "",
            "| Code | Notes |",
            "| ---- | ----- |",
        ]
    )
    assert out == expected
    assert not out.endswith("\n")
