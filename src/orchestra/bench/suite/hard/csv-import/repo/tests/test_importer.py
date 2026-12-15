from datetime import date
from decimal import Decimal

from importer import Column, Schema, preview, read_rows

SCHEMA = Schema([Column("id", "int", required=True), Column("Amount", "decimal"), Column("paid", "date")])


def write(tmp_path, text, encoding="utf-8"):
    path = tmp_path / "data.csv"
    path.write_bytes(text.encode(encoding))
    return path


def test_simple_file(tmp_path):
    path = write(tmp_path, "id,amount,paid\n1,12.50,2026-01-31\n2,,31.01.2026\n")
    result = read_rows(path, SCHEMA)
    assert result.errors == []
    assert result.rows == [
        {"id": 1, "Amount": Decimal("12.50"), "paid": date(2026, 1, 31)},
        {"id": 2, "Amount": None, "paid": date(2026, 1, 31)},
    ]


def test_semicolons_and_comma_decimals(tmp_path):
    path = write(tmp_path, " ID ;AMOUNT\n7;1 000,5\n")
    assert read_rows(path, SCHEMA).rows == [{"id": 7, "Amount": Decimal("1000.5"), "paid": None}]


def test_missing_required_column(tmp_path):
    path = write(tmp_path, "amount\n1\n")
    result = read_rows(path, SCHEMA)
    assert [(e.line, e.column) for e in result.errors] == [(1, "id")]


def test_preview(tmp_path):
    path = write(tmp_path, "a,b\n1,2\n3,4\n5,6\n")
    assert preview(path, 2) == [["a", "b"], ["1", "2"], ["3", "4"]]
