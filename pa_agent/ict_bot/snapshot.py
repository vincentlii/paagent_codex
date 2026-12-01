"""Causal price facts for the independent US100/US500 research application."""

from __future__ import annotations

import hashlib
import itertools
import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from decimal import Decimal

from pa_agent.ict_bot.wake import FIVE_MINUTES, _integer, _price

TIMEFRAMES = {
    "1m": 60_000,
    "5m": 300_000,
    "15m": 900_000,
    "1h": 3_600_000,
    "4h": 14_400_000,
    "1d": 86_400_000,
}
SYMBOLS = frozenset({"US100-USDT-SWAP", "US500-USDT-SWAP"})


@dataclass(frozen=True)
class Candle:
    symbol: str
    timeframe: str
    open_ms: int
    close_ms: int
    known_at_ms: int
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    confirmed: bool
    source: str = "okx_swap"
    venue: str = "OKX"
    price_kind: str = "last"

    def __post_init__(self):
        if (
            self.symbol not in SYMBOLS
            or self.timeframe not in TIMEFRAMES
            or self.source != "okx_swap"
            or self.venue != "OKX"
            or self.price_kind != "last"
        ):
            raise ValueError("unsupported market identity or price kind")
        for value in (self.open_ms, self.close_ms, self.known_at_ms):
            _integer(value, "candle time")
        period = TIMEFRAMES[self.timeframe]
        if (
            self.open_ms % period
            or self.close_ms != self.open_ms + period
            or type(self.confirmed) is not bool
            or self.known_at_ms < self.open_ms
            or (self.confirmed and self.known_at_ms < self.close_ms)
        ):
            raise ValueError("invalid causal candle timestamps or confirmation")
        for value in (self.open, self.high, self.low, self.close):
            _price(value)
        if not self.low <= min(self.open, self.close) <= max(self.open, self.close) <= self.high:
            raise ValueError("invalid OHLC geometry")

    @property
    def fact_id(self):
        return f"{self.venue}:{self.symbol}:{self.price_kind}:{self.timeframe}:{self.open_ms}"

    def to_dict(self):
        return {
            "fact_id": self.fact_id,
            **{
                key: str(value) if isinstance(value, Decimal) else value
                for key, value in asdict(self).items()
            },
        }

    @classmethod
    def from_dict(cls, value):
        data = dict(value)
        identity = data.pop("fact_id", None)
        for field in ("open", "high", "low", "close"):
            if not isinstance(data[field], str):
                raise TypeError("candle prices must preserve decimal strings")
            data[field] = Decimal(data[field])
        result = cls(**data)
        if identity is not None and identity != result.fact_id:
            raise ValueError("exported candle identity differs")
        return result


@dataclass(frozen=True)
class PricePacket:
    """Canonical serialized storage prevents mutable nested dictionaries drifting."""

    canonical_json: str

    @property
    def digest(self):
        return hashlib.sha256(self.canonical_json.encode()).hexdigest()

    def to_dict(self):
        return json.loads(self.canonical_json)


def build_packet(
    *,
    cutoff_ms: int,
    frozen_at_ms: int,
    bars: Sequence[Candle],
    required_windows: Mapping[str, Mapping[str, int]],
    knowledge_digest: str,
    profile_digest: str,
    entry_hard_expiry_ms: int | None = None,
    market_context: dict | None = None,
) -> PricePacket:
    _integer(cutoff_ms, "cutoff")
    _integer(frozen_at_ms, "frozen time")
    if cutoff_ms % FIVE_MINUTES or not cutoff_ms <= frozen_at_ms < cutoff_ms + FIVE_MINUTES:
        raise ValueError("packet cutoff must be a fresh 5m close")
    if entry_hard_expiry_ms is not None:
        _integer(entry_hard_expiry_ms, "entry hard expiry")
        if entry_hard_expiry_ms <= frozen_at_ms:
            raise ValueError("entry hard expiry must be frozen in the future")
    for value in (knowledge_digest, profile_digest):
        if len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
            raise ValueError("knowledge/profile identity must be a SHA-256 digest")
    if not required_windows or "US100-USDT-SWAP" not in required_windows:
        raise ValueError("the primary US100 window is required")
    requested = {}
    for symbol, windows in required_windows.items():
        if symbol not in SYMBOLS or not windows:
            raise ValueError("invalid requested instrument")
        for timeframe, count in windows.items():
            if timeframe not in TIMEFRAMES or type(count) is not int or not 1 <= count <= 2000:
                raise ValueError("invalid bounded window")
            requested[(symbol, timeframe)] = count
    if ("US100-USDT-SWAP", "5m") not in requested:
        raise ValueError("primary 5m decision window is required")
    counts = {"forming": 0, "after_cutoff": 0, "not_yet_known": 0}
    eligible = {}
    for bar in bars:
        if (bar.symbol, bar.timeframe) not in requested:
            continue
        if not bar.confirmed:
            counts["forming"] += 1
            continue
        if bar.close_ms > cutoff_ms:
            counts["after_cutoff"] += 1
            continue
        if bar.known_at_ms > frozen_at_ms:
            counts["not_yet_known"] += 1
            continue
        if bar.fact_id in eligible and bar != eligible[bar.fact_id]:
            raise ValueError("conflicting versions of the same candle")
        eligible[bar.fact_id] = bar
    selected, missing = [], []
    for (symbol, timeframe), count in sorted(requested.items()):
        window = sorted(
            (b for b in eligible.values() if b.symbol == symbol and b.timeframe == timeframe),
            key=lambda b: b.open_ms,
        )[-count:]
        key = f"{symbol}:{timeframe}"
        if not window:
            missing.append(f"missing_window:{key}")
            continue
        if len(window) < count:
            missing.append(f"short_window:{key}")
        duration = TIMEFRAMES[timeframe]
        expected = cutoff_ms // duration * duration
        if window[-1].close_ms != expected:
            missing.append(f"stale_window:{key}")
        if any(b.open_ms != a.close_ms for a, b in itertools.pairwise(window)):
            missing.append(f"gap:{key}")
        selected.extend(window)
    value = {
        "schema_version": "ict_price_packet_v1",
        "source": "okx_swap",
        "venue": "OKX",
        "price_kind": "last",
        "cutoff_ms": cutoff_ms,
        "frozen_at_ms": frozen_at_ms,
        "expires_ms": cutoff_ms + FIVE_MINUTES,
        "entry_hard_expiry_ms": entry_hard_expiry_ms,
        "knowledge_digest": knowledge_digest,
        "profile_digest": profile_digest,
        "required_windows": required_windows,
        "facts": [b.to_dict() for b in sorted(selected, key=lambda b: b.fact_id)],
        "data_ready": not missing,
        "unavailable": missing,
        "excluded_counts": counts,
        "market_applicability_verified": False,
        "note": "UTC source bars are not New York session/day definitions; SMT interpretation belongs to the LLM.",
    }
    if market_context is not None:
        from .market_context import reference_coverage, validate_context

        value["market_context"] = validate_context(market_context, frozen_at_ms=frozen_at_ms)
        value["reference_coverage"] = reference_coverage(value)
    return PricePacket(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    )
