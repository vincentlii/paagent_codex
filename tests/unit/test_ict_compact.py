import pytest

from pa_agent.ict_bot.compact import compact_value, expand_value
from pa_agent.ict_bot.paging import canonical
from tests.unit.test_ict_decision import inputs


def test_repeated_price_identity_is_factored_without_changing_any_field():
    original = inputs()[0].to_dict()
    original["facts"] = original["facts"] * 100
    packed = compact_value(original)
    assert expand_value(packed) == original
    assert len(canonical(packed)) < len(canonical(original)) / 2
    assert original["facts"][0]["close"] == "102"


def test_nested_objects_missing_null_unicode_and_unknown_keys_roundtrip():
    original = {
        "records": [
            {"id": "A", "body": "条件🐉", "new": None},
            {"id": "B", "body": "反证", "new": {"limit": False}},
            {"body": "缺字段"},
        ],
        "empty": [],
        "reserved": {"type": "table", "rows": [1, 2]},
    }
    assert expand_value(compact_value(original)) == original
    assert expand_value(compact_value(["not a record", 1, None, False])) == [
        "not a record",
        1,
        None,
        False,
    ]


def test_damaged_table_cannot_be_silently_accepted():
    value = compact_value([{"id": "A", "body": "x"}] * 3)
    # Every encoder node is explicit; malformed arity must fail.
    assert value["type"] == "table"
    value["rows"][0].append({"type": "scalar", "value": "extra"})
    with pytest.raises(ValueError):
        expand_value(value)
