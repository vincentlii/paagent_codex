"""Causal arithmetic for exact model-selected frozen windows, without ICT labels."""

from decimal import Decimal, InvalidOperation
from itertools import pairwise

from pa_agent.ict_bot.snapshot import Candle
from pa_agent.ict_bot.wake import _price


def compare_windows(packet, left_fact_ids, right_fact_ids):
    """Compare explicit intervals; cross-market price scales are inapplicable."""
    left = measure_window(packet, left_fact_ids)
    right = measure_window(packet, right_fact_ids)
    same_market = left["symbol"] == right["symbol"]
    lower = max(Decimal(left["low"]), Decimal(right["low"]))
    upper = min(Decimal(left["high"]), Decimal(right["high"]))
    return {
        "schema_version": "ict_window_relation_v1",
        "left_window": left,
        "right_window": right,
        "same_time_range": (left["start_ms"], left["end_ms"])
        == (right["start_ms"], right["end_ms"]),
        "time_overlap_ms": max(
            0, min(left["end_ms"], right["end_ms"]) - max(left["start_ms"], right["start_ms"])
        ),
        "right_start_minus_left_end_ms": right["start_ms"] - left["end_ms"],
        "price_comparison_applicable": same_market,
        "price_overlap": (
            {"lower": str(lower), "upper": str(upper), "width": str(upper - lower)}
            if same_market and lower <= upper
            else None
        ),
        "right_close_minus_left_close": (
            str(Decimal(right["close"]) - Decimal(left["close"])) if same_market else None
        ),
        "known_at_ms": max(left["known_at_ms"], right["known_at_ms"]),
        "interpretation": "Only interval/price arithmetic. Equal time ranges do not establish corresponding swings, SMT applicability, support/resistance or trading confirmation. Cross-market price scales are not compared.",
    }


def measure_window(packet, fact_ids, *, level=None):
    """Measure one explicit contiguous stream; never select a trading structure."""
    value = packet.to_dict() if hasattr(packet, "to_dict") else packet
    if value.get("data_ready") is not True:
        raise ValueError("measurement requires a ready frozen packet")
    if not 1 <= len(fact_ids) <= 64 or len(set(fact_ids)) != len(fact_ids):
        raise ValueError("select one to 64 distinct exact fact IDs")
    facts = {row["fact_id"]: row for row in value["facts"]}
    if len(facts) != len(value["facts"]) or not set(fact_ids) <= facts.keys():
        raise ValueError("fact identity is duplicated or outside the frozen packet")
    bars = [Candle.from_dict(facts[identity]) for identity in fact_ids]
    if any(
        not b.confirmed or b.close_ms > value["cutoff_ms"] or b.known_at_ms > value["frozen_at_ms"]
        for b in bars
    ):
        raise ValueError("measurement includes unconfirmed or future evidence")
    if len({(b.symbol, b.timeframe, b.source, b.venue, b.price_kind) for b in bars}) != 1:
        raise ValueError("window must use the same market and timeframe")
    if any(a.close_ms != b.open_ms for a, b in pairwise(bars)):
        raise ValueError("window must be explicitly chronological and contiguous")
    price = None
    if level is not None:
        if not isinstance(level, str):
            raise TypeError("level must preserve a decimal string")
        try:
            price = Decimal(level)
        except InvalidOperation as exc:
            raise ValueError("level must be a decimal price") from exc
        _price(price)
    high, low = max(b.high for b in bars), min(b.low for b in bars)
    return {
        "schema_version": "ict_window_measurement_v1",
        "fact_ids": list(fact_ids),
        "symbol": bars[0].symbol,
        "timeframe": bars[0].timeframe,
        "start_ms": bars[0].open_ms,
        "end_ms": bars[-1].close_ms,
        "known_at_ms": max(b.known_at_ms for b in bars),
        "cutoff_ms": value["cutoff_ms"],
        "open": str(bars[0].open),
        "close": str(bars[-1].close),
        "high": str(high),
        "low": str(low),
        "high_fact_ids": [b.fact_id for b in bars if b.high == high],
        "low_fact_ids": [b.fact_id for b in bars if b.low == low],
        "close_minus_open": str(bars[-1].close - bars[0].open),
        "level": level,
        "level_provenance": "Caller query parameter, not a verified structural anchor or market conclusion.",
        "level_observations": (
            []
            if price is None
            else [
                {
                    "fact_id": b.fact_id,
                    "range_contains_level": b.low <= price <= b.high,
                    "high_minus_level": str(b.high - price),
                    "low_minus_level": str(b.low - price),
                    "open_minus_level": str(b.open - price),
                    "close_minus_level": str(b.close - price),
                }
                for b in bars
            ]
        ),
        "interpretation": "Arithmetic only. Window extrema are not confirmed swings; a touch or close difference does not establish CSD, SMT, POI quality, institutional orders, intrabar order, or entry confirmation.",
    }
