from pathlib import Path

from tabfmt import Column, render_report

GOLDEN_DIR = Path(__file__).parent / "golden"


def test_sales_report_matches_golden():
    columns = [
        Column("Region"),
        Column("Product", max_width=10),
        Column("Units", thousands=True),
        Column("Revenue", thousands=True),
    ]
    rows = [
        ["North", "Widget", 1200, 36000],
        ["South", "SuperGadgetPro", 45, 4500],
        ["East", "Cable", 10500, 21000],
    ]
    totals = ["Total", "", 11745, 61500]
    expected = (GOLDEN_DIR / "sales_report.txt").read_text(encoding="utf-8").rstrip("\n")
    assert render_report("Q1 Sales", columns, rows, totals=totals) == expected
