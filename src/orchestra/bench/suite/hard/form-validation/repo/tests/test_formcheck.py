from formcheck import Field, Schema, validate


def test_flat_form_validation():
    schema = Schema(
        [
            Field("name", "str", required=True, min_length=2),
            Field("age", "int", required=True, min_value=18),
        ]
    )
    ok = validate(schema, {"name": "Alice", "age": 25})
    assert ok.valid is True
    assert ok.data == {"name": "Alice", "age": 25}
    bad = validate(schema, {"name": "A"})
    assert bad.valid is False
    assert [(e.path, e.code) for e in bad.errors] == [("name", "min_length"), ("age", "required")]
