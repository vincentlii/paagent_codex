"""Opt-in, analytical ordinary-limit replay with frozen delivery and expiry.

This is an OHLC counterfactual, never evidence of actual submission, queue
execution, or net PnL. Entry-bar exits retain the legacy ambiguous convention,
including when the open could execute the limit; no new stop-first assumption
is introduced. Old plans and their evaluator are not modified.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import replace
from typing import Any

from pa_agent.ai.execution_policy import effective_decision
from pa_agent.ai.trade_execution_context import TradeExecutionContext
from pa_agent.records.counterfactual import (
    _LONG_DIRECTIONS,
    CounterfactualResult,
    _entry_touched,
    _invalid,
    _normalize_bar,
    _stop_touched,
    _target_touched,
    evaluate_trade_plan,
)

PROTOCOL = "limit_ohlc_ttl_v1"
_HOUR = 3_600_000
_PLAN_FIELDS = (
    "order_type", "order_direction", "entry_price", "stop_loss_price", "take_profit_price"
)


def freeze_limit_replay_context(record: Any) -> dict[str, Any] | None:
    """Copy only new, already frozen facts; missing availability stays null.

    Source field names match stop_limit_replay (available_at_ms is the record's
    result_available_at_ms). Extra order identity makes the projection usable
    directly as well as when merged by the Host's versioned dispatcher.
    An explicitly marked but invalid execution context raises validation error.
    """
    raw = (record.role_runtime or {}).get("trade_execution_context")
    if not isinstance(raw, Mapping) or raw.get("commission_gate") != "net_rr_v1":
        return None
    decision = effective_decision(record.stage2_decision or {})
    if decision.get("order_type") not in {"限价单", "limit"}:
        return None
    context = TradeExecutionContext.model_validate(raw)
    timing = record.analysis_timing
    available = (
        timing.get("result_available_at_ms") if isinstance(timing, Mapping)
        else getattr(timing, "result_available_at_ms", None)
    )
    prices = {
        key: str(decision[key]) if decision.get(key) is not None else None
        for key in _PLAN_FIELDS[2:]
    }
    return {
        "protocol_version": PROTOCOL,
        "order_type": decision["order_type"],
        "order_direction": decision.get("order_direction"),
        **prices,
        "available_at_ms": available,
        "expires_at_ms": context.expires_at_ms,
        "bar_duration_ms": _HOUR,
    }


def evaluate_limit_ttl(
    plan: Mapping[str, Any], future_bars: Iterable[Mapping[str, Any]], *, horizon_bars: int
) -> CounterfactualResult:
    """Replay [available, expiry) entries, then continuous closed-bar exits.

    The observation limit counts fixed hourly slots, starting with the slot
    containing availability, not received rows. Entirely earlier bars are
    irrelevant. A short horizon/tail remains pending; an observed later closed
    bar proves a hole, which is unknown. No wall clock or current settings are
    consulted: the caller must supply truthful closed-bar observations.

    Only a full, gap-free observation of the eligible window can certify an
    untouched expiry. A touched partial boundary bar is ambiguous. Once entry
    is analytically established, expiry no longer closes or cancels the position.
    """
    horizon = max(1, int(horizon_bars))
    # Strip the protocol before delegating: the Host may route this version
    # through evaluate_trade_plan in a separate integration change.
    candidate = {key: plan.get(key) for key in _PLAN_FIELDS}
    validation = evaluate_trade_plan(candidate, [], horizon_bars=horizon)
    if (plan.get("protocol_version") != PROTOCOL
            or candidate["order_type"] not in {"限价单", "limit"}
            or validation.status != "pending_entry"):
        return _invalid(horizon, "invalid frozen ordinary-limit plan or geometry")
    available, expiry, duration = (plan.get(key) for key in (
        "available_at_ms", "expires_at_ms", "bar_duration_ms"
    ))
    if available is None:
        return CounterfactualResult(
            "missing_execution_timing", "unknown", "unresolved", horizon, 0,
            notes="Real result_available_at_ms is absent; no delivery time was inferred.",
        )
    if (any(type(value) is not int or value <= 0 for value in (available, expiry, duration))
            or duration != _HOUR or expiry - available > 24 * _HOUR):
        return _invalid(horizon, "invalid frozen availability, expiry or hourly duration")
    if available >= expiry:
        return CounterfactualResult(
            "entry_expired_before_available", "expired", "not_applicable", horizon, 0,
            notes="No executable interval: the real result arrived at or after frozen expiry.",
        )

    first = available // duration * duration
    end = first + horizon * duration
    bars: dict[int, dict] = {}
    invalid_slots: set[int] = set()
    last_closed: int | None = None
    for raw in future_bars:
        # Reuse the canonical OHLC normalizer, but do not silently bridge its
        # rejected closed rows. Forming rows cannot certify a closed slot.
        if not isinstance(raw, Mapping):
            return _unknown(horizon, [], "invalid_bar_history", "Non-mapping OHLC row.")
        if raw.get("closed") is False:
            continue
        try:
            ts = int(raw["ts_open"])
            start = ts if ts >= 10**12 else ts * 1000
        except (KeyError, TypeError, ValueError, OverflowError):
            return _unknown(horizon, [], "invalid_bar_history", "Unknown closed-bar timestamp.")
        if start < first:
            continue
        last_closed = start if last_closed is None else max(last_closed, start)
        if start >= end:
            continue
        bar = _normalize_bar(raw)
        if start % duration or bar is None:
            invalid_slots.add(start // duration * duration)
            continue
        previous = bars.get(start)
        if previous is not None:
            if any(previous[key] != bar[key] for key in ("open", "high", "low", "close")):
                invalid_slots.add(start)
            # Canonicalize identical second/millisecond duplicate order only;
            # preserve source timestamps for ordinary single-unit inputs.
            if previous["ts_open"] <= bar["ts_open"]:
                continue
        bars[start] = bar

    is_long = str(candidate["order_direction"]).strip().lower() in _LONG_DIRECTIONS
    entry, stop, target = (float(candidate[key]) for key in _PLAN_FIELDS[2:])
    prefix: list[dict] = []
    entered = False
    for offset in range(horizon):
        start = first + offset * duration
        if start in invalid_slots:
            return _unknown(horizon, prefix, "invalid_bar_history", "Conflicting or invalid closed OHLC slot.", candidate if entered else None)
        bar = bars.get(start)
        if bar is None:
            if last_closed is not None and last_closed > start:
                return _unknown(horizon, prefix, "missing_delivery_window_bars", "A required hourly slot is missing; later observations cannot bridge it.", candidate if entered else None)
            break
        prefix.append(bar)
        if not entered:
            touched = _entry_touched("limit", is_long, entry, bar)
            if touched and (start < available or start + duration > expiry):
                return CounterfactualResult(
                    "ambiguous_delivery_window", "unknown", "ambiguous", horizon, len(prefix),
                    evaluated_through_ts=int(bar["ts_open"]),
                    notes="Whole-bar touch may precede delivery or follow expiry; no intrabar fill was inferred.",
                )
            if not touched:
                if start + duration >= expiry:
                    return CounterfactualResult(
                        "entry_not_triggered", "expired", "not_applicable", horizon, len(prefix),
                        evaluated_through_ts=int(bar["ts_open"]),
                        notes="Complete eligible window observed without a possible limit touch. Analytical expiry only, not an actual-order result.",
                    )
                continue
            entered = True
        if _stop_touched(is_long, stop, bar) or _target_touched(is_long, target, bar):
            return evaluate_trade_plan(candidate, prefix, horizon_bars=horizon)
    if entered:
        return evaluate_trade_plan(candidate, prefix, horizon_bars=horizon)
    return CounterfactualResult(
        "pending_entry", "pending", "pending", horizon, len(prefix),
        evaluated_through_ts=int(prefix[-1]["ts_open"]) if prefix else None,
        notes="The observation cap or available closed history does not cover frozen expiry.",
    )


def _unknown(horizon, prefix, status, notes, candidate=None):
    if candidate is not None:
        known = evaluate_trade_plan(candidate, prefix, horizon_bars=horizon)
        return replace(known, status=status, outcome="unresolved", realized_return_r=None,
                       mfe_r=None, mae_r=None, exit_bar_ts=None, notes=notes)
    return CounterfactualResult(
        status, "unknown", "unresolved", horizon, len(prefix),
        evaluated_through_ts=int(prefix[-1]["ts_open"]) if prefix else None, notes=notes,
    )
