from decimal import Decimal

import pytest

from pa_agent.ict_bot.measurements import compare_windows
from pa_agent.ict_bot.snapshot import Candle
from tests.unit.test_ict_snapshot import NOW, candle, packet


def test_cross_timeframe_overlap_uses_actual_closed_bar_times():
    end = NOW // 3600000 * 3600000
    hour = Candle(
        "US100-USDT-SWAP",
        "1h",
        end - 3600000,
        end,
        NOW + 1000,
        Decimal(100),
        Decimal(108),
        Decimal(97),
        Decimal(104),
        True,
    )
    value = packet(
        [candle(age=i) for i in range(3)] + [hour],
        required_windows={"US100-USDT-SWAP": {"5m": 3, "1h": 1}},
    )
    latest = max(
        (r for r in value.to_dict()["facts"] if r["timeframe"] == "5m"), key=lambda r: r["close_ms"]
    )
    result = compare_windows(value, [hour.fact_id], [latest["fact_id"]])
    assert result["left_window"]["end_ms"] == end
    assert result["right_window"]["end_ms"] == NOW
    assert result["price_comparison_applicable"] is True
    assert result["price_overlap"]["lower"] == "99"


def test_same_market_windows_overlap_and_elapsed_time_are_arithmetic():
    value = packet()
    facts = sorted(value.to_dict()["facts"], key=lambda r: r["open_ms"])
    result = compare_windows(
        value, [r["fact_id"] for r in facts[:2]], [r["fact_id"] for r in facts[1:]]
    )
    assert result["time_overlap_ms"] == 300000
    assert result["price_overlap"] == {"lower": "99", "upper": "103", "width": "4"}
    assert result["right_close_minus_left_close"] == "0"
    assert "setup" not in result and "smt" not in result


def test_cross_market_comparison_only_exposes_time_not_price_scale_or_smt():
    value = packet(
        [
            candle(),
            candle(
                "US500-USDT-SWAP",
                open=Decimal(5000),
                high=Decimal(5010),
                low=Decimal(4990),
                close=Decimal(5005),
            ),
        ],
        required_windows={"US100-USDT-SWAP": {"5m": 1}, "US500-USDT-SWAP": {"5m": 1}},
    )
    facts = value.to_dict()["facts"]
    result = compare_windows(value, [facts[0]["fact_id"]], [facts[1]["fact_id"]])
    assert result["same_time_range"] is True
    assert result["price_overlap"] is None
    assert result["right_close_minus_left_close"] is None


def test_each_comparison_window_keeps_all_causal_and_identity_checks():
    value = packet()
    facts = sorted(value.to_dict()["facts"], key=lambda r: r["open_ms"])
    with pytest.raises(ValueError):
        compare_windows(value, [facts[-1]["fact_id"]], [facts[-1]["fact_id"], "future"])
