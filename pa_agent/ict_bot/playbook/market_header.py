"""Read-only market status and contemporaneous costs for the frozen Brief."""

from datetime import UTC, datetime, timedelta

from .playbook_market import MINUTE, NY, XYZ, ny_windows, window_coverage
from .playbook_paper import EXPECTED_COST_MODEL, Quote, validate_cost_model


def brief_header(markets, windows, asof, economic_basis):
    local = datetime.fromtimestamp(asof / 1000, NY)
    if local.hour >= 18:
        windows = windows | {"asia": ny_windows(local.date() + timedelta(days=1))["asia"]}
    active = next(
        (
            name
            for name in ("asia", "london", "am", "pm")
            if name in windows and windows[name][0] <= asof < windows[name][1]
        ),
        None,
    )
    return {
        "markets": list(markets),
        "utc_cutoff": datetime.fromtimestamp(asof / 1000, UTC).isoformat(timespec="milliseconds"),
        "ny_cutoff": local.isoformat(timespec="milliseconds"),
        "active_session": active,
        "active_bounds": list(windows[active]) if active else None,
        "active_cycles": [
            name
            for name, (start, end) in windows.items()
            if active and name.startswith(active) and name != active and start <= asof < end
        ],
        "economic_basis": economic_basis,
    }


def data_health(market, rows, asof, sessions, session_mode, *, calendar_days=None):
    last = rows[-1] if rows and (len(rows) == 1 or rows[-2].start < rows[-1].start) else None
    end = asof // MINUTE * MINUTE
    start = max(0, end - 5 * MINUTE)
    tail = [row for row in rows if start <= row.start < end]
    coverage = window_coverage(tail, start, end, asof, sessions, calendar_days=calendar_days)
    age = asof - last.end if last is not None else None
    if session_mode != "external":
        status = "outside_external"
    elif coverage["status"] == "calendar_unverified":
        status = "calendar_unverified"
    elif not coverage["expected_external_minutes"]:
        status = "waiting_closed_minute"
    elif not tail:
        status = "missing"
    elif coverage["status"] != "complete" or last is None:
        status = "incomplete"
    else:
        status = "fresh" if age < 2 * MINUTE else "stale"
    return {
        "id": f"data_health:{market}:{asof}",
        "kind": "data_health",
        "known": asof,
        "status": status,
        "latest_close_age_ms": age,
        "expected_minutes": coverage["expected_external_minutes"],
        "observed_minutes": coverage["observed_minutes"],
        "reference": last.id if last is not None else None,
        "bars": [row.id for row in tail],
    }


def cost_context(market, markets, asof, observations):
    from .runner import digest

    model = validate_cost_model(observations.get("cost_model"))
    quotes = [
        Quote.model_validate(row)
        for row in observations.get("quotes", ())
        if (row.market if isinstance(row, Quote) else row["market"]) == market
        and (row.known if isinstance(row, Quote) else row["known"]) <= asof
    ]
    if len({quote.known for quote in quotes}) != len(quotes):
        raise ValueError("ambiguous Brief quote observation")
    latest = max(quotes, key=lambda quote: quote.known, default=None)
    live = max(
        (quote for quote in quotes if asof < quote.expires),
        key=lambda quote: quote.known,
        default=None,
    )
    control = max(
        (row for row in observations.get("entry_controls", ()) if row["known"] <= asof),
        key=lambda row: row["known"],
        default=None,
    )
    block = control["reason"] if control and market == markets[0] else None
    basis = "paper_observed_inputs" if tuple(markets) == XYZ else "historical_assumption"
    if block:
        status = "blocked"
    elif live is None:
        status = "stale" if latest is not None else "unavailable"
    elif live.basis != basis or live.bid >= live.ask:
        status = "invalid"
    else:
        status = "observed" if basis == "paper_observed_inputs" else "historical_assumption"
    source = live or latest
    visible = live if status in ("observed", "historical_assumption") else None
    return {
        "id": f"cost_context:{market}:{asof}",
        "kind": "cost_context",
        "known": asof,
        "status": status,
        "reason": block,
        "cost_model": model,
        "admission_cost_ready": visible is not None
        and (model != EXPECTED_COST_MODEL or visible.expected_funding_per_unit is not None),
        "quote_known": source.known if source is not None else None,
        "quote_expires": source.expires if source is not None else None,
        "quote_sha256": digest(source.model_dump()) if source is not None else None,
        "maker_rate": str(visible.maker) if visible is not None else None,
        "taker_rate": str(visible.taker) if visible is not None else None,
        "spread_points": str(visible.ask - visible.bid) if visible is not None else None,
        "tick_points": str(visible.tick) if visible is not None else None,
    }
