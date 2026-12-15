from decimal import Decimal

from importer import Column, Schema, preview, read_rows

SCHEMA = Schema(
    [Column("id", "int", required=True), Column("name"), Column("amount", "decimal")]
)


def write(tmp_path, text, encoding="utf-8", bom=False):
    path = tmp_path / "data.csv"
    data = text.encode(encoding)
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + data)
    return path


def test_excel_bom_keeps_the_first_column(tmp_path):
    path = write(tmp_path, "id;name;amount\r\n1;Ann;2,50\r\n", bom=True)
    result = read_rows(path, SCHEMA)
    assert result.errors == []
    assert result.rows == [{"id": 1, "name": "Ann", "amount": Decimal("2.50")}]
    assert preview(path) == [["id", "name", "amount"], ["1", "Ann", "2,50"]]


def test_cp1251_files(tmp_path):
    path = write(tmp_path, "id;name\n1;Пётр Иванов\n2;Ёлка\n", encoding="cp1251")
    assert [row["name"] for row in read_rows(path, SCHEMA).rows] == ["Пётр Иванов", "Ёлка"]
    assert preview(path, 1) == [["id", "name"], ["1", "Пётр Иванов"]]


def test_utf8_cyrillic_is_not_mistaken_for_cp1251(tmp_path):
    path = write(tmp_path, "id,name\n1,Жанар\n")
    assert read_rows(path, SCHEMA).rows[0]["name"] == "Жанар"
    assert preview(path)[1] == ["1", "Жанар"]


def test_spreadsheet_thousands_separators(tmp_path):
    path = write(tmp_path, "id;amount\n1;1\u00a0234,50\n2;12\u202f000\n3;-7 000,25\n")
    result = read_rows(path, SCHEMA)
    assert result.errors == []
    assert [row["amount"] for row in result.rows] == [
        Decimal("1234.50"),
        Decimal("12000"),
        Decimal("-7000.25"),
    ]


def test_error_lines_count_the_header(tmp_path):
    path = write(tmp_path, "id,amount\n1,ok?\n2,3\n")
    result = read_rows(path, SCHEMA)
    assert [(e.line, e.column) for e in result.errors] == [(2, "amount")]
    assert [row["id"] for row in result.rows] == [2]


def test_error_lines_after_a_multiline_field(tmp_path):
    text = 'id,name,amount\n1,"two\nlines",1\nx,ok,2\n3,"a\nb\nc",zz\n'
    result = read_rows(write(tmp_path, text), SCHEMA)
    assert [(e.line, e.column) for e in result.errors] == [(4, "id"), (5, "amount")]
    assert result.rows == [{"id": 1, "name": "two\nlines", "amount": Decimal("1")}]


def test_preview_returns_records_not_lines(tmp_path):
    path = write(tmp_path, 'a;b\n1;"x\ny"\n2;z\n3;w\n')
    assert preview(path, 2) == [["a", "b"], ["1", "x\ny"], ["2", "z"]]
