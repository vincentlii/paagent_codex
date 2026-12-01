from dataclasses import replace
from decimal import Decimal

import pytest

from pa_agent.ict_bot.snapshot import Candle, build_packet

NOW = 1_793_195_100_000  # divisible by 5m


def candle(symbol="US100-USDT-SWAP", minutes=5, age=0, **kwargs):
    duration = minutes * 60_000
    close = NOW - age * duration
    values = {
        "symbol": symbol,
        "timeframe": f"{minutes}m",
        "open_ms": close - duration,
        "close_ms": close,
        "known_at_ms": NOW + 1000,
        "open": Decimal(100),
        "high": Decimal(103),
        "low": Decimal(99),
        "close": Decimal(102),
        "confirmed": True,
    }
    return Candle(**(values | kwargs))


def packet(bars=None, **kwargs):
    values = {
        "cutoff_ms": NOW,
        "frozen_at_ms": NOW + 2000,
        "bars": bars or [candle(age=i) for i in range(3)],
        "required_windows": {"US100-USDT-SWAP": {"5m": 3}},
        "knowledge_digest": "a" * 64,
        "profile_digest": "b" * 64,
    }
    return build_packet(**(values | kwargs))


def test_fact_packet_is_canonical_and_frozen_not_a_market_label():
    bars = [candle(age=i) for i in range(3)]
    a = packet(bars)
    b = packet(list(reversed(bars)))
    assert a.digest == b.digest
    value = a.to_dict()
    assert value["data_ready"] is True
    assert len(value["facts"]) == 3
    assert "smt" not in value and "setup" not in value
    value["facts"][0]["close"] = "999"
    assert a.to_dict()["facts"][0]["close"] != "999"


def test_forming_future_and_late_known_bars_do_not_enter_packet():
    source = [candle(age=i) for i in range(3)]
    extra = [
        candle(age=-1, known_at_ms=NOW + 301_000),
        candle(age=3, confirmed=False),
        candle(age=4, known_at_ms=NOW + 3000),
    ]
    result = packet(source + extra).to_dict()
    assert len(result["facts"]) == 3
    assert result["excluded_counts"] == {"forming": 1, "after_cutoff": 1, "not_yet_known": 1}


def test_missing_pair_and_gaps_are_explicit_not_smt_or_neutral():
    result = packet(
        required_windows={"US100-USDT-SWAP": {"5m": 3}, "US500-USDT-SWAP": {"5m": 3}}
    ).to_dict()
    assert result["data_ready"] is False
    assert "missing_window:US500-USDT-SWAP:5m" in result["unavailable"]
    result = packet([candle(age=0), candle(age=2), candle(age=3)]).to_dict()
    assert "gap:US100-USDT-SWAP:5m" in result["unavailable"]


def test_pair_must_have_same_asof_and_no_stale_latest_bar():
    bars = [candle(age=i) for i in range(3)]
    bars += [candle("US500-USDT-SWAP", age=i) for i in range(1, 4)]
    result = packet(
        bars, required_windows={"US100-USDT-SWAP": {"5m": 3}, "US500-USDT-SWAP": {"5m": 3}}
    ).to_dict()
    assert result["data_ready"] is False
    assert "stale_window:US500-USDT-SWAP:5m" in result["unavailable"]


def test_conflicting_versions_are_rejected_not_silently_sorted():
    with pytest.raises(ValueError, match="conflict"):
        packet([candle(), replace(candle(), high=Decimal(105))])


def test_ohlc_and_timestamp_validation():
    for update in (
        {"close": Decimal("Infinity")},
        {"low": Decimal(104)},
        {"close_ms": NOW + 1},
        {"known_at_ms": NOW - 1},
        {"confirmed": 1},
        {"symbol": "NQ"},
        {"price_kind": "mark"},
    ):
        with pytest.raises(ValueError):
            candle(**update)


def test_cutoff_is_not_frozen_time_and_expiry_is_not_extended():
    a = packet()
    assert a.to_dict()["cutoff_ms"] == NOW
    assert a.to_dict()["frozen_at_ms"] == NOW + 2000
    assert a.to_dict()["expires_ms"] == NOW + 300_000
    with pytest.raises(ValueError):
        packet(frozen_at_ms=NOW + 300_000)


def test_higher_timeframe_uses_latest_complete_bar_before_cutoff():
    end = NOW // 3_600_000 * 3_600_000
    bars = [candle(age=i) for i in range(3)] + [
        Candle(
            "US100-USDT-SWAP",
            "1h",
            end - 3_600_000,
            end,
            NOW + 1000,
            Decimal(100),
            Decimal(103),
            Decimal(99),
            Decimal(102),
            True,
        )
    ]
    result = packet(bars, required_windows={"US100-USDT-SWAP": {"5m": 3, "1h": 1}}).to_dict()
    assert result["data_ready"] is True
    assert max(b["close_ms"] for b in result["facts"]) == NOW


def test_unrequested_data_is_not_silently_injected():
    result = packet([candle(age=i) for i in range(3)] + [candle("US500-USDT-SWAP")]).to_dict()
    assert {r["symbol"] for r in result["facts"]} == {"US100-USDT-SWAP"}


def test_exported_candle_can_be_reloaded_with_its_identity_intact():
    source = candle()
    assert Candle.from_dict(source.to_dict()) == source
    changed = source.to_dict() | {"fact_id": "a-different-market"}
    with pytest.raises(ValueError, match="identity"):
        Candle.from_dict(changed)
