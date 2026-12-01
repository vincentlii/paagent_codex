import copy

import pytest

from pa_agent.ict_bot.measurements import measure_window
from tests.unit.test_ict_snapshot import candle, packet


def ids(value):
    return [row["fact_id"] for row in sorted(value.to_dict()["facts"], key=lambda r: r["open_ms"])]


def test_explicit_window_has_exact_prices_times_and_no_professional_label():
    value = packet()
    result = measure_window(value, ids(value), level="101")
    assert result["high"] == "103" and result["low"] == "99"
    assert result["close_minus_open"] == "2"
    assert result["known_at_ms"] <= value.to_dict()["frozen_at_ms"]
    assert len(result["level_observations"]) == 3
    assert all(row["close_minus_level"] == "1" for row in result["level_observations"])
    assert "setup" not in result and "signal" not in result


def test_rejects_outside_duplicate_reverse_and_discontinuous_window():
    value = packet()
    ordered = ids(value)
    for request in (
        ["outside"],
        [ordered[0], ordered[0]],
        list(reversed(ordered)),
        [ordered[0], ordered[2]],
        [],
    ):
        with pytest.raises(ValueError):
            measure_window(value, request)


def test_forming_or_future_or_unknown_at_freeze_cannot_enter_measurement():
    value = packet().to_dict()
    for change in (
        {"confirmed": False},
        {"close_ms": value["cutoff_ms"] + 300000},
        {"known_at_ms": value["frozen_at_ms"] + 1},
    ):
        changed = copy.deepcopy(value)
        changed["facts"][0].update(change)
        with pytest.raises(ValueError):
            measure_window(changed, [changed["facts"][0]["fact_id"]])


def test_mixed_markets_do_not_create_price_comparisons_or_smt():
    value = packet(
        [candle(), candle("US500-USDT-SWAP")],
        required_windows={"US100-USDT-SWAP": {"5m": 1}, "US500-USDT-SWAP": {"5m": 1}},
    )
    with pytest.raises(ValueError, match="same"):
        measure_window(value, ids(value))


def test_missing_data_and_invalid_level_are_not_silently_repaired():
    value = packet()
    for level in ("NaN", "Infinity", "-1", "0", 101, True):
        with pytest.raises((ValueError, TypeError)):
            measure_window(value, ids(value), level=level)
    missing = value.to_dict() | {"data_ready": False}
    with pytest.raises(ValueError, match="ready"):
        measure_window(missing, ids(value))
