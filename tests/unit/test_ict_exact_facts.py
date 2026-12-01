"""Exact interval and anchor reads cannot silently infer a trading structure."""

from __future__ import annotations

import copy
from dataclasses import replace
from decimal import Decimal

import pytest

from tests.unit.test_ict_snapshot import NOW, candle, packet


def test_interval_preserves_all_raw_bars_and_equal_extrema():
    from pa_agent.ict_bot.facts import read_interval

    value = packet()
    result = read_interval(value, "US100-USDT-SWAP", "5m", NOW - 900000, NOW)
    assert result["status"] == "available"
    assert len(result["facts"]) == 3
    assert len(result["measurement"]["high_fact_ids"]) == 3
    assert len(result["measurement"]["low_fact_ids"]) == 3
    assert result["known_at_ms"] == NOW + 1000
    assert result["requested"]["interval_semantics"] == "[start_ms,end_ms)"
    assert "smt" not in result and "poi" not in result


def test_incomplete_or_future_interval_is_not_clipped_or_resampled():
    from pa_agent.ict_bot.facts import read_interval

    value = packet([candle(age=2), candle()], required_windows={"US100-USDT-SWAP": {"5m": 2}})
    result = read_interval(value, "US100-USDT-SWAP", "5m", NOW - 900000, NOW)
    assert result["status"] == "unavailable"
    assert "missing_bars" in result["reasons"]
    assert result["missing_open_ms"] == [NOW - 600000]
    assert result["facts"] == [] and result["measurement"] is None
    for start, end, reason in [
        (NOW - 899999, NOW, "unaligned_interval"),
        (NOW - 300000, NOW + 300000, "after_cutoff"),
        (NOW - 2001 * 300000, NOW, "interval_capacity"),
    ]:
        result = read_interval(value, "US100-USDT-SWAP", "5m", start, end)
        assert reason in result["reasons"] and result["facts"] == []


def test_anchor_keeps_exact_field_provenance_and_actual_known_time():
    from pa_agent.ict_bot.facts import read_anchor

    bar = candle(open=Decimal("100.000010"))
    value = packet([bar], required_windows={bar.symbol: {"5m": 1}})
    result = read_anchor(value, bar.fact_id, "open")
    assert result["price"] == "100.000010"
    assert result["fact"]["fact_id"] == bar.fact_id
    assert result["known_at_ms"] == NOW + 1000
    assert result["origin_interval_ms"] == [bar.open_ms, bar.close_ms]
    assert result["intrabar_occurrence_ms"] is None
    with pytest.raises(ValueError, match="field"):
        read_anchor(value, bar.fact_id, "important_swing")
    with pytest.raises(ValueError, match="outside"):
        read_anchor(value, "unknown", "high")


def test_unconfirmed_and_late_known_facts_cannot_be_read_as_available():
    from pa_agent.ict_bot.facts import read_anchor, read_interval

    original = packet().to_dict()
    for change in ({"confirmed": False}, {"known_at_ms": NOW + 3000}):
        value = copy.deepcopy(original)
        value["facts"][0].update(change)
        result = read_interval(value, "US100-USDT-SWAP", "5m", NOW - 900000, NOW)
        assert result["status"] == "unavailable" and result["facts"] == []
        with pytest.raises(ValueError, match="unavailable"):
            read_anchor(value, value["facts"][0]["fact_id"], "high")


def test_deleting_future_bars_leaves_the_known_interval_unchanged():
    from pa_agent.ict_bot.facts import read_interval

    bars = [candle(age=i) for i in range(3)]
    future = replace(candle(), open_ms=NOW, close_ms=NOW + 300000, known_at_ms=NOW + 301000)
    full, prefix = packet([*bars, future]), packet(bars)
    assert read_interval(full, "US100-USDT-SWAP", "5m", NOW - 900000, NOW) == read_interval(
        prefix, "US100-USDT-SWAP", "5m", NOW - 900000, NOW
    )


def test_new_york_local_bounds_require_real_explicit_dst_offsets():
    from pa_agent.ict_bot.facts import local_interval

    result = local_interval(
        "2026-11-01T01:30:00-04:00", "2026-11-01T01:30:00-05:00", "America/New_York"
    )
    assert result["end_ms"] - result["start_ms"] == 3600000
    assert result["calendar_identity"] == "caller_explicit_civil_interval_not_trading_session"
    millisecond = local_interval(
        "2026-11-01T01:30:00.001-04:00", "2026-11-01T01:30:00.002-04:00", "America/New_York"
    )
    assert millisecond["start_ms"] % 1000 == 1
    assert millisecond["end_ms"] - millisecond["start_ms"] == 1
    for start, end in [
        ("2026-11-01T01:30:00", "2026-11-01T02:30:00"),
        ("2026-03-08T02:30:00-05:00", "2026-03-08T03:30:00-04:00"),
    ]:
        with pytest.raises(ValueError, match="offset"):
            local_interval(start, end, "America/New_York")
