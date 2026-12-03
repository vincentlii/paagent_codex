"""Frozen public constraints and civil-reference coverage, never an ICT interpretation."""

from __future__ import annotations

import json
from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from .facts import read_interval
from .snapshot import SYMBOLS
from .wake import _integer

DATA_PROFILE = "ict_structured_market_v1"
PROFILE_WINDOWS = {
    symbol: {"1m": 120, "5m": 576, "15m": 1000, "1h": 400, "4h": 180, "1d": 40}
    for symbol in sorted(SYMBOLS)
}


def validate_context(value, *, frozen_at_ms):
    """Only public observations made by the Host before the freeze may be delivered."""
    if (
        not isinstance(value, dict)
        or value.get("schema_version") != "ict_market_context_v1"
        or value.get("price_basis") != "unadjusted_default_parameter_omitted"
        or value.get("exchange_execution_enabled") is not False
        or value.get("pair_applicability") != "unverified"
        or value.get("commission_status") != "unknown_no_authenticated_account_read"
        or value.get("slippage_status") != "unknown"
    ):
        raise ValueError("unsupported public market context identity or authority")
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    if "capture_started_at_ms" in value:
        _integer(value["capture_started_at_ms"], "capture start")
        if value["capture_started_at_ms"] > frozen_at_ms:
            raise ValueError("future capture start")
    if (
        len(raw.encode()) > 200000
        or not isinstance(value.get("observations"), list)
        or len(value["observations"]) > 6
    ):
        raise ValueError("market context exceeds bounded public observations")
    seen = set()
    for row in value["observations"]:
        key = (row.get("symbol"), row.get("endpoint"))
        if (
            key in seen
            or key[0] not in SYMBOLS
            or key[1] not in ("instruments", "ticker", "funding-rate")
        ):
            raise ValueError("market observation outside the public source scope")
        seen.add(key)
        _integer(row["observed_at_ms"], "market observation time")
        if row["observed_at_ms"] > frozen_at_ms:
            raise ValueError("future public market observation")
        if not isinstance(row.get("data"), list) or len(row["data"]) != 1:
            raise ValueError("public market observation must identify one instrument")
        data = row["data"][0]
        if data.get("instId") != row["symbol"]:
            raise ValueError("public market instrument differs")
        if data.get("ts") not in (None, "") and int(data["ts"]) > row["observed_at_ms"]:
            raise ValueError("future public market source timestamp")
        if key[1] == "instruments":
            if (
                data.get("ctType") != "linear"
                or data.get("settleCcy") != "USDT"
                or data.get("state") != "live"
            ):
                raise ValueError("public instrument is not a live linear USDT contract")
            if data.get("ctValCcy") != row["symbol"].split("-", 1)[0]:
                raise ValueError("contract value currency differs from the declared instrument")
            for field in ("ctVal", "ctMult", "tickSz", "lotSz", "minSz"):
                try:
                    number = (
                        Decimal(data[field]) if isinstance(data[field], str) else Decimal("NaN")
                    )
                except (InvalidOperation, KeyError) as exc:
                    raise ValueError("invalid exact public specification") from exc
                if not number.is_finite() or number <= 0:
                    raise ValueError("invalid exact public specification")
    return json.loads(raw)


def reference_coverage(packet):
    """Expose exact selected civil periods, raw anchors and missing coverage separately."""
    from .calendar import session_for

    zone = ZoneInfo("America/New_York")
    current = datetime.fromtimestamp(packet["cutoff_ms"] / 1000, zone)
    today = current.date()
    monday = today - timedelta(days=today.weekday())

    def civil_ms(day):
        return int(datetime.combine(day, time(), zone).timestamp() * 1000)

    previous = None
    for i in range(1, 15):
        try:
            session = session_for((today - timedelta(days=i)).isoformat())
        except ValueError:
            break
        if session is not None:
            previous = session
            break
    requests = [
        ("ny_midnight_open", "15m", civil_ms(today), civil_ms(today) + 900000, True),
        ("ny_week_open", "1h", civil_ms(monday), civil_ms(monday) + 3600000, True),
        (
            "previous_ny_civil_day",
            "15m",
            civil_ms(today - timedelta(days=1)),
            civil_ms(today),
            False,
        ),
        (
            "previous_ny_civil_week",
            "1h",
            civil_ms(monday - timedelta(days=7)),
            civil_ms(monday),
            False,
        ),
    ]
    # Cash open comes from the actual explicit calendar, not midnight plus a fixed UTC shift.
    try:
        session = session_for(today.isoformat())
    except ValueError:
        session = None
    if session:
        requests.append(("ny_cash_open", "15m", session.open_ms, session.open_ms + 900000, True))
    if previous:
        requests.append(
            ("previous_ny_research_session", "15m", previous.open_ms, previous.close_ms, False)
        )
    references = []
    for symbol in sorted(SYMBOLS):
        for name, tf, start, end, opening in requests:
            result = read_interval(packet, symbol, tf, start, end)
            row = {
                "id": symbol + ":" + name,
                "source_timeframe": tf,
                "start_ms": start,
                "end_ms": end,
                "status": result["status"],
                "reasons": result["reasons"],
                "known_at_ms": result["known_at_ms"],
                "meaning": "explicit_civil_or_research_reference_not_author_session_or_significant_structure",
            }
            if result["status"] == "available":
                row["fact_ids"] = [f["fact_id"] for f in result["facts"]]
                row["measurement"] = (
                    {"open": result["measurement"]["open"], "open_fact_id": row["fact_ids"][0]}
                    if opening
                    else result["measurement"]
                )
            references.append(row)
        if session is None:
            references.append(
                {
                    "id": symbol + ":ny_cash_open",
                    "source_timeframe": "15m",
                    "status": "unavailable",
                    "reasons": ["no_verified_research_session_today"],
                    "known_at_ms": None,
                    "meaning": "no_cash_open_in_this_calendar",
                }
            )
        if previous is None:
            references.append(
                {
                    "id": symbol + ":previous_ny_research_session",
                    "source_timeframe": "15m",
                    "status": "unavailable",
                    "reasons": ["previous_verified_session_unavailable"],
                    "known_at_ms": None,
                    "meaning": "calendar_coverage_missing_not_a_guessed_session",
                }
            )
    return {
        "schema_version": "ict_reference_coverage_v1",
        "cutoff_ms": packet["cutoff_ms"],
        "timezone": "America/New_York",
        "references": references,
        "cash_session_available_today": session is not None,
        "pair_applicability": "unverified",
        "seconds_or_intrabar_path": "unavailable",
        "utc_daily_bars_are_new_york_days": False,
    }
