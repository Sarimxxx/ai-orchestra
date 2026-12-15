# importer

Reads CSV exports into typed rows.

```python
schema = Schema([Column("id", "int"), Column("amount", "decimal"), Column("paid", "date")])
result = read_rows("export.csv", schema)
result.rows      # [{"id": 1, "amount": Decimal("12.50"), "paid": date(2026, 1, 31)}, ...]
result.errors    # [RowError(line=4, column="amount", message="not a number: 'x'")]
preview("export.csv", 5)   # the header and first 5 records as lists of strings
```

## Files

* Encodings: UTF-8 with or without a byte order mark, or Windows-1251 (cp1251) when the
  file is not valid UTF-8. A byte order mark is never part of the data.
* The delimiter is `;` if the header line contains one, otherwise `,`.
* Quoted fields may contain delimiters and line breaks.
* `read_rows` and `preview` read files the same way.

## Values

* Column names are matched without regard to case or surrounding spaces.
* `int`: an optional minus sign and digits.
* `decimal`: like `int`, with an optional fractional part after `.` or `,`. Spaces,
  including the non-breaking space (U+00A0) and the narrow no-break space (U+202F) that
  spreadsheets use, may separate thousands: `1 234,50` is 1234.50.
* `date`: `YYYY-MM-DD` or `DD.MM.YYYY`.
* `str`: the text, with surrounding spaces removed.
* An empty value is `None`, or an error for a `required` column.

## Errors

Rows with problems are left out of `rows`; each problem becomes a `RowError`. Its `line`
is the line number **in the file** where the record starts, counting the header as line
1, so a record after a quoted field with a line break starts on a later line.
