"""Bounded public history collection using the project's existing OKX source."""

from __future__ import annotations

import time
from collections.abc import Mapping
from decimal import Decimal

from pa_agent.data.okx_swap import OkxSwapSource
from pa_agent.ict_bot.snapshot import SYMBOLS, TIMEFRAMES, Candle
from pa_agent.ict_bot.wake import FIVE_MINUTES

API_BARS = {"1m": "1m", "5m": "5m", "15m": "15m", "1h": "1H", "4h": "4H", "1d": "1Dutc"}


class OkxStudySource(OkxSwapSource):
    """Reuse source identity/specs/HTTP errors; add raw-string historical paging.

    Public endpoints only. Historical bars become known when actually fetched;
    their source-bar dates do not prove original publication or revision time.
    """

    def __init__(self, *, http=None, clock_ms=None, base_url="https://openapi.okx.com"):
        super().__init__(http=http, base_url=base_url)
        self._clock_ms = clock_ms or (lambda: int(time.time() * 1000))

    def collect(
        self, required_windows: Mapping[str, Mapping[str, int]], *, include_market_context=False
    ):
        capture_started_at = self._clock_ms()
        if type(include_market_context) is not bool:
            raise ValueError("market context selection must be explicit")
        if not required_windows or not set(required_windows) <= SYMBOLS:
            raise ValueError("only the declared OKX US100/US500 study instruments are allowed")
        for windows in required_windows.values():
            if not windows or any(
                tf not in API_BARS or type(n) is not int or not 1 <= n <= 2000
                for tf, n in windows.items()
            ):
                raise ValueError("invalid bounded history window")
        self.connect()
        if not set(required_windows) <= set(self.list_symbols()):
            raise ValueError("required public instrument is unavailable")
        clock = self._data("/api/v5/public/time")
        server_ms = int(clock[0]["ts"])
        cutoff = server_ms // FIVE_MINUTES * FIVE_MINUTES
        facts, coverage, specs = [], {}, {}
        for symbol, windows in sorted(required_windows.items()):
            self.subscribe(symbol, "5m")
            specs[symbol] = self.current_instrument_spec().to_dict()
            for timeframe, count in sorted(windows.items()):
                rows = {}
                cursor = cutoff
                for _ in range(32):
                    if self._clock_ms() >= cutoff + FIVE_MINUTES:
                        raise ValueError("collection expired; do not extend the frozen cutoff")
                    remaining = count - len(rows)
                    if remaining <= 0:
                        break
                    page = self._data(
                        "/api/v5/market/history-candles",
                        params={
                            "instId": symbol,
                            "bar": API_BARS[timeframe],
                            "after": str(cursor),
                            "limit": str(min(100, remaining)),
                        },
                    )
                    known_at = self._clock_ms()
                    if not page:
                        break
                    timestamps = []
                    for raw in page:
                        if (
                            not isinstance(raw, list)
                            or len(raw) < 9
                            or str(raw[8]) not in ("0", "1")
                        ):
                            raise ValueError("malformed public candle response")
                        opened = int(raw[0])
                        timestamps.append(opened)
                        closed = opened + TIMEFRAMES[timeframe]
                        if str(raw[8]) != "1" or closed > cutoff:
                            continue
                        values = [str(raw[i]) for i in (1, 2, 3, 4)]
                        bar = Candle(
                            symbol,
                            timeframe,
                            opened,
                            closed,
                            known_at,
                            *(Decimal(x) for x in values),
                            True,
                        )
                        if opened in rows:
                            prior = rows[opened]
                            if any(
                                prior[field] != bar.to_dict()[field]
                                for field in ("open", "high", "low", "close")
                            ):
                                raise ValueError("conflicting history versions during collection")
                        else:
                            rows[opened] = bar.to_dict()
                    next_cursor = min(timestamps)
                    if next_cursor >= cursor:
                        break
                    cursor = next_cursor
                selected = sorted(rows.values(), key=lambda r: r["open_ms"])[-count:]
                facts.extend(selected)
                coverage[f"{symbol}:{timeframe}"] = {
                    "requested": count,
                    "received": len(selected),
                    "oldest_open_ms": selected[0]["open_ms"] if selected else None,
                    "latest_close_ms": selected[-1]["close_ms"] if selected else None,
                }
        context = None
        if include_market_context:
            observations = []
            for symbol in sorted(required_windows):
                for endpoint, params, path in (
                    (
                        "instruments",
                        {"instType": "SWAP", "instId": symbol},
                        "/api/v5/public/instruments",
                    ),
                    ("ticker", {"instId": symbol}, "/api/v5/market/ticker"),
                    ("funding-rate", {"instId": symbol}, "/api/v5/public/funding-rate"),
                ):
                    if self._clock_ms() >= cutoff + FIVE_MINUTES:
                        raise ValueError("collection expired before public context")
                    data = self._data(path, params=params)
                    observations.append(
                        {
                            "endpoint": endpoint,
                            "symbol": symbol,
                            "observed_at_ms": self._clock_ms(),
                            "data": data,
                        }
                    )
            context = {
                "schema_version": "ict_market_context_v1",
                "capture_started_at_ms": capture_started_at,
                "price_basis": "unadjusted_default_parameter_omitted",
                "observations": observations,
                "commission_status": "unknown_no_authenticated_account_read",
                "slippage_status": "unknown",
                "pair_applicability": "unverified",
                "exchange_execution_enabled": False,
            }
        frozen = self._clock_ms()
        if not cutoff <= frozen < cutoff + FIVE_MINUTES:
            raise ValueError("collection expired or local/server clock disagreement")
        if context is not None:
            from .market_context import validate_context

            context = validate_context(context, frozen_at_ms=frozen)
        return {
            "schema_version": "ict_public_capture_v1",
            "server_ms": server_ms,
            "cutoff_ms": cutoff,
            "frozen_at_ms": frozen,
            "source": "okx_swap",
            "venue": "OKX",
            "price_kind": "last",
            "required_windows": required_windows,
            "bars": facts,
            "specs": specs,
            "coverage": coverage,
            "historical_known_at_policy": "first_observed_now_not_original_publication",
            "market_applicability_verified": False,
            "exchange_execution_enabled": False,
            **({"market_context": context} if context is not None else {}),
        }

    def collect_path(self):
        """Fetch a bounded 1m protection path independently of 5m decisions."""
        if not self._connected:
            self.connect()
        server = int(self._data("/api/v5/public/time")[0]["ts"])
        closed_through = server // 60_000 * 60_000
        rows = self._data(
            "/api/v5/market/history-candles",
            params={"instId": "US100-USDT-SWAP", "bar": "1m", "limit": "100"},
        )
        known = self._clock_ms()
        result = []
        for row in rows:
            opened = int(row[0])
            if str(row[8]) == "1" and opened + 60_000 <= closed_through:
                result.append(
                    Candle(
                        "US100-USDT-SWAP",
                        "1m",
                        opened,
                        opened + 60_000,
                        known,
                        *(Decimal(str(row[i])) for i in (1, 2, 3, 4)),
                        True,
                    )
                )
        return sorted(result, key=lambda bar: bar.open_ms)
