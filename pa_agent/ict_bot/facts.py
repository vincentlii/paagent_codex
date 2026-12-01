"""Exact frozen OHLC intervals and traceable anchors, without structural labels."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from .snapshot import SYMBOLS, TIMEFRAMES, Candle
from .wake import _integer


def _packet(value):
    data = value.to_dict() if hasattr(value, "to_dict") else value
    if data.get("schema_version") != "ict_price_packet_v1":
        raise ValueError("exact facts require a frozen price packet")
    facts = {r["fact_id"]: r for r in data["facts"]}
    if len(facts) != len(data["facts"]):
        raise ValueError("duplicate frozen fact identity")
    return data, facts


def _available(bar, packet):
    return (
        bar.confirmed
        and bar.close_ms <= packet["cutoff_ms"]
        and bar.known_at_ms <= packet["frozen_at_ms"]
    )


def read_interval(packet, symbol, timeframe, start_ms, end_ms):
    """Read [start,end) with complete source bars, or explicit unavailability.

    No clipping, filling, resampling, choosing a prior period, or interpreting
    the interval as a trading day, DOL, POI, corresponding swing or confirmation.
    """
    data, facts = _packet(packet)
    if symbol not in SYMBOLS or timeframe not in TIMEFRAMES:
        raise ValueError("unsupported exact interval market or timeframe")
    _integer(start_ms, "interval start")
    _integer(end_ms, "interval end")
    if start_ms >= end_ms:
        raise ValueError("interval end must follow start")
    period = TIMEFRAMES[timeframe]
    reasons = []
    if start_ms % period or end_ms % period:
        reasons.append("unaligned_interval")
    if (end_ms - start_ms) // period > 2000:
        reasons.append("interval_capacity")
    if end_ms > data["cutoff_ms"]:
        reasons.append("after_cutoff")
    if timeframe not in data["required_windows"].get(symbol, {}):
        reasons.append("stream_not_frozen")
    result = {
        "schema_version": "ict_exact_interval_v1",
        "requested": {
            "symbol": symbol,
            "timeframe": timeframe,
            "start_ms": start_ms,
            "end_ms": end_ms,
            "interval_semantics": "[start_ms,end_ms)",
        },
        "cutoff_ms": data["cutoff_ms"],
        "frozen_at_ms": data["frozen_at_ms"],
        "status": "unavailable",
        "reasons": reasons,
        "missing_open_ms": [],
        "unavailable_fact_ids": [],
        "facts": [],
        "measurement": None,
        "known_at_ms": None,
        "interpretation": "Explicit source interval arithmetic only. No author/exchange calendar or structural meaning is implied; other missing streams do not create facts for this interval.",
    }
    if reasons:
        return result
    bars = {}
    for raw in facts.values():
        if (
            raw["symbol"] == symbol
            and raw["timeframe"] == timeframe
            and start_ms <= raw["open_ms"] < end_ms
        ):
            bar = Candle.from_dict(raw)
            if not _available(bar, data):
                result["unavailable_fact_ids"].append(bar.fact_id)
            else:
                bars[bar.open_ms] = bar
    result["missing_open_ms"] = [
        opened for opened in range(start_ms, end_ms, period) if opened not in bars
    ]
    if result["missing_open_ms"]:
        reasons.append("missing_bars")
    if result["unavailable_fact_ids"]:
        reasons.append("unconfirmed_or_not_yet_known")
    if reasons:
        return result
    ordered = [bars[opened] for opened in range(start_ms, end_ms, period)]
    high, low = max(b.high for b in ordered), min(b.low for b in ordered)
    result.update(
        status="available",
        facts=[b.to_dict() for b in ordered],
        known_at_ms=max(b.known_at_ms for b in ordered),
        measurement={
            "open": str(ordered[0].open),
            "close": str(ordered[-1].close),
            "high": str(high),
            "low": str(low),
            "high_fact_ids": [b.fact_id for b in ordered if b.high == high],
            "low_fact_ids": [b.fact_id for b in ordered if b.low == low],
        },
    )
    return result


def read_anchor(packet, fact_id, field):
    """Read one exact closed-bar field; not its importance or intrabar timestamp."""
    if field not in ("open", "high", "low", "close"):
        raise ValueError("anchor field must be open/high/low/close")
    data, facts = _packet(packet)
    if fact_id not in facts:
        raise ValueError("anchor outside frozen facts")
    bar = Candle.from_dict(facts[fact_id])
    if not _available(bar, data):
        raise ValueError("anchor unavailable at frozen cutoff")
    return {
        "schema_version": "ict_exact_anchor_v1",
        "fact": bar.to_dict(),
        "field": field,
        "price": str(getattr(bar, field)),
        "origin_interval_ms": [bar.open_ms, bar.close_ms],
        "known_at_ms": bar.known_at_ms,
        "intrabar_occurrence_ms": None,
        "interpretation": "A field of an observed closed source bar, not a certified cash/midnight/week open, important swing, DOL or POI. Its known_at is not backdated to bar open; OHLC cannot locate the high/low within the bar.",
    }


def local_interval(start_local, end_local, timezone):
    """Convert explicit offset-bearing civil boundaries; validate DST roundtrip."""
    if timezone not in ("UTC", "America/New_York"):
        raise ValueError("unsupported explicit reference timezone")
    zone = ZoneInfo(timezone)
    values = []
    for text in (start_local, end_local):
        value = datetime.fromisoformat(text)
        if value.utcoffset() is None:
            raise ValueError("explicit local reference requires an offset")
        converted = value.astimezone(zone)
        if (
            converted.replace(tzinfo=None) != value.replace(tzinfo=None)
            or converted.utcoffset() != value.utcoffset()
            or value.microsecond % 1000
        ):
            raise ValueError("local reference offset does not match timezone or precision")
        elapsed = value.astimezone(UTC) - datetime(1970, 1, 1, tzinfo=UTC)
        values.append(
            (elapsed.days * 86400 + elapsed.seconds) * 1000 + elapsed.microseconds // 1000
        )
    if values[0] >= values[1]:
        raise ValueError("interval end must follow start")
    return {
        "start_ms": values[0],
        "end_ms": values[1],
        "timezone": timezone,
        "start_local": start_local,
        "end_local": end_local,
        "calendar_identity": "caller_explicit_civil_interval_not_trading_session",
    }
