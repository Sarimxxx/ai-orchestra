from formcheck import Condition, Field, Schema, validate


# README.md: '"int": isinstance(v, int) and not isinstance(v, bool). "float": (isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)). Stored normalized as float(v).'
def test_strict_numeric_types_reject_bool_nan_inf():
    schema = Schema([Field("count", "int"), Field("ratio", "float")])
    bad = validate(schema, {"count": True, "ratio": float("nan")})
    assert [(e.path, e.code) for e in bad.errors] == [("count", "type"), ("ratio", "type")]
    bad2 = validate(schema, {"count": 1.0, "ratio": float("inf")})
    assert [(e.path, e.code) for e in bad2.errors] == [("count", "type"), ("ratio", "type")]
    bad3 = validate(schema, {"ratio": False})
    assert [(e.path, e.code) for e in bad3.errors] == [("ratio", "type")]
    ok = validate(schema, {"count": 3, "ratio": 2})
    assert ok.valid is True
    assert ok.data["ratio"] == 2.0 and type(ok.data["ratio"]) is float


# README.md: "Unknown keys (when allow_unknown=False) at the current object level are reported first in sorted alphabetical order with code \"unknown_field\"."
def test_unknown_fields_reported_sorted_at_every_level():
    addr = Schema([Field("zip", "str", required=True)])
    item = Schema([Field("price", "float", required=True)])
    schema = Schema(
        [
            Field("address", "object", required=True, sub_schema=addr),
            Field("items", "list", required=True, item_schema=item),
        ]
    )
    res = validate(
        schema,
        {
            "zeta": 1,
            "alpha": 2,
            "address": {"z_extra": 1, "a_extra": 2, "zip": "050000"},
            "items": [{"extra": True, "price": 10}],
        },
    )
    assert [(e.path, e.code) for e in res.errors] == [
        ("alpha", "unknown_field"),
        ("zeta", "unknown_field"),
        ("address.a_extra", "unknown_field"),
        ("address.z_extra", "unknown_field"),
        ("items[0].extra", "unknown_field"),
    ]


# README.md: "Even if a list fails min_length or max_length, still validate its items against item_schema."
def test_list_min_length_still_validates_items():
    item_schema = Schema([Field("sku", "str", required=True), Field("qty", "int", min_value=1)])
    schema = Schema([Field("items", "list", min_length=2, item_schema=item_schema)])
    res = validate(schema, {"items": [{"qty": 0}]})
    assert [(e.path, e.code) for e in res.errors] == [
        ("items", "min_length"),
        ("items[0].sku", "required"),
        ("items[0].qty", "min_value"),
    ]


# README.md: "Otherwise look up in the sibling normalized data dict at the current object level (already populated with earlier sibling defaults/values)."
def test_conditional_field_sees_earlier_default_and_handles_inactive_state():
    schema = Schema(
        [
            Field("country", "str", default="KZ"),
            Field("iin", "str", required=True, when=Condition("country", "eq", "KZ")),
            Field("vat", "str", required=True, default="N/A", when=Condition("country", "ne", "KZ")),
        ]
    )
    res_missing = validate(schema, {})
    assert [(e.path, e.code) for e in res_missing.errors] == [("iin", "required")]

    res_none = validate(schema, {"iin": "123456789012", "vat": None})
    assert res_none.valid is True
    assert res_none.data == {"country": "KZ", "iin": "123456789012"}

    res_unexpected = validate(schema, {"iin": "123456789012", "vat": "DE123"})
    assert [(e.path, e.code) for e in res_unexpected.errors] == [("vat", "unexpected_conditional")]


# README.md: "If Condition.field starts with \"$.\", look up the field name after \"$.\" in the root normalized data dict"
def test_nested_conditional_referencing_root_field():
    item_schema = Schema(
        [
            Field("name", "str", required=True),
            Field(
                "weight",
                "float",
                required=True,
                min_value=0.1,
                when=Condition("$.fulfillment", "eq", "shipping"),
            ),
        ]
    )
    schema = Schema(
        [
            Field("fulfillment", "str", default="shipping"),
            Field("items", "list", required=True, item_schema=item_schema),
        ]
    )
    bad = validate(schema, {"items": [{"name": "box"}]})
    assert [(e.path, e.code) for e in bad.errors] == [("items[0].weight", "required")]

    pickup = validate(schema, {"fulfillment": "pickup", "items": [{"name": "box", "weight": 2.0}]})
    assert [(e.path, e.code) for e in pickup.errors] == [
        ("items[0].weight", "unexpected_conditional")
    ]

    ok = validate(schema, {"fulfillment": "pickup", "items": [{"name": "box"}]})
    assert ok.valid is True
    assert ok.data == {"fulfillment": "pickup", "items": [{"name": "box"}]}


# README.md: "eq: type-strict equality (bool != int)"
def test_conditional_eq_is_type_strict():
    schema = Schema(
        [
            Field("flag", "bool", default=True),
            Field("reason", "str", required=True, when=Condition("flag", "eq", 1)),
        ]
    )
    res = validate(schema, {"flag": True})
    assert res.valid is True
    assert res.data == {"flag": True}


# README.md: "If default is not UNSET: store a deep copy of default in normalized data (so mutable defaults like [] or {} are never shared across calls)."
# README.md: "validate() must never mutate the caller's input payload or any mutable default stored on a Field, and result.data shares no list or dict with either"
def test_mutable_defaults_and_input_payload_are_isolated():
    default_tags = ["new"]
    schema = Schema(
        [
            Field("tags", "list", default=default_tags),
            Field("meta", "object", default={"flags": []}),
        ]
    )
    r1 = validate(schema, {})
    r1.data["tags"].append("mutated")
    r1.data["meta"]["flags"].append("x")
    r2 = validate(schema, {})
    assert r2.data == {"tags": ["new"], "meta": {"flags": []}}
    assert default_tags == ["new"]

    payload = {"tags": ["a"], "meta": {"flags": ["y"]}}
    r3 = validate(schema, payload)
    r3.data["tags"].append("z")
    assert payload == {"tags": ["a"], "meta": {"flags": ["y"]}}


# README.md: "With allow_unknown=True, unknown keys of that object level are kept in the normalized data as they are (deep-copied)."
# README.md: "Unknown keys inside nested objects and list item objects are checked according to each nested schema's own allow_unknown."
def test_nested_allow_unknown_overrides_parent():
    strict_child = Schema([Field("id", "int", required=True)], allow_unknown=False)
    loose_meta = Schema([Field("note", "str")], allow_unknown=True)
    root = Schema(
        [
            Field("child", "object", sub_schema=strict_child),
            Field("meta", "object", sub_schema=loose_meta),
        ],
        allow_unknown=True,
    )
    res = validate(
        root,
        {
            "root_extra": 1,
            "child": {"id": 1, "bad": 2},
            "meta": {"note": "hi", "free": "ok"},
        },
    )
    assert [(e.path, e.code) for e in res.errors] == [("child.bad", "unknown_field")]
    assert res.data["meta"] == {"note": "hi", "free": "ok"}


# README.md: "choices (if not None): value must be in choices -> code \"choices\"."
def test_nested_list_and_object_constraints_and_choices():
    item_schema = Schema(
        [
            Field("role", "str", required=True, choices=["admin", "user"]),
            Field("tags", "list", max_length=2),
        ]
    )
    schema = Schema([Field("members", "list", item_schema=item_schema)])
    res = validate(schema, {"members": [{"role": "guest", "tags": ["a", "b", "c"]}]})
    assert [(e.path, e.code) for e in res.errors] == [
        ("members[0].role", "choices"),
        ("members[0].tags", "max_length"),
    ]
