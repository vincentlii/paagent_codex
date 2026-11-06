"""Conservative OHLC review of bounded trigger entries, separate from real fills."""
from decimal import Decimal

from pa_agent.records.counterfactual import CounterfactualResult, _normalize_bar, _invalid

PROTOCOL = "stop_limit_ohlc_bound_v1"


def freeze_replay_context(record):
    """Project only already frozen execution facts; never infer an entry setup."""
    from pa_agent.ai.trade_execution_context import TradeExecutionContext
    from pa_agent.ai.execution_policy import effective_decision
    runtime = record.role_runtime or {}
    raw = runtime.get("trade_execution_context")
    if not raw or not raw.get("stop_entry_policy"):
        return None
    decision = effective_decision(record.stage2_decision or {})
    if decision.get("order_type") != "突破单":
        return None
    context = TradeExecutionContext.model_validate(raw)
    adjustment = (record.stage2_decision.get("execution_disposition") or {}).get("price_adjustment")
    if adjustment is None:
        return None  # No executable tick projection; no bounded fill claim.
    side = "buy" if decision["order_direction"] == "做多" else "sell"
    entry, stop = Decimal(str(decision["entry_price"])), Decimal(str(decision["stop_loss_price"]))
    cap = context.stop_entry_policy.limit_price(entry, stop, side,
        Decimal(str(adjustment["policy"]["tick_size"])))
    timing = record.analysis_timing
    available = (timing.get("result_available_at_ms") if isinstance(timing, dict)
                 else getattr(timing, "result_available_at_ms", None))
    return dict(protocol_version=PROTOCOL, entry_price=str(entry), stop_loss_price=str(stop),
        take_profit_price=str(decision["take_profit_price"]), entry_limit_price=str(cap),
        available_at_ms=available, expires_at_ms=context.expires_at_ms, bar_duration_ms=3_600_000)


def evaluate_stop_limit(plan, future_bars, *, horizon_bars):
    """OHLC establishes impossible fills; possible queue fills stay unsupported."""
    horizon = max(1, int(horizon_bars))
    try:
        trigger, cap = Decimal(str(plan['entry_price'])), Decimal(str(plan['entry_limit_price']))
        available, expiry, duration = (int(plan[k]) for k in
            ('available_at_ms', 'expires_at_ms', 'bar_duration_ms'))
        direction = plan['order_direction']
        if direction not in {'做多', 'long', 'buy', '做空', 'short', 'sell'}:
            raise ValueError()
        long = direction in {'做多', 'long', 'buy'}
        if (not trigger.is_finite() or not cap.is_finite() or min(trigger, cap) <= 0
                or not (cap >= trigger if long else cap <= trigger)
                or not 0 < available < expiry or duration <= 0):
            raise ValueError()
    except (KeyError, ValueError, TypeError, ArithmeticError):
        return _invalid(horizon, 'invalid frozen stop-limit execution context')
    unique = {}
    for raw in future_bars:
        bar = _normalize_bar(raw)
        if bar is None:
            continue
        ts = int(bar['ts_open'])
        if ts in unique and unique[ts] != bar:
            return CounterfactualResult('invalid_bar_history', 'pending', 'unresolved', horizon, len(unique))
        unique[ts] = bar
    bars = sorted(unique.values(), key=lambda b: b['ts_open'])[:horizon]
    active = False
    through = None
    next_open = available // duration * duration
    for index, bar in enumerate(bars):
        ts = int(bar['ts_open'])
        start = ts if ts >= 10**12 else ts * 1000
        close = start + duration
        if close <= available:
            continue
        if start > next_open:
            # A missing eligible bar cannot be interpreted as non-execution.
            return CounterfactualResult('missing_delivery_window_bars', 'unknown', 'unresolved',
                horizon, index, evaluated_through_ts=through)
        next_open = close
        touch = Decimal(str(bar['high'])) >= trigger if long else Decimal(str(bar['low'])) <= trigger
        could_fill = (Decimal(str(bar['low'])) <= cap if long else Decimal(str(bar['high'])) >= cap)
        if start < available or close > expiry:
            if touch or active and could_fill:
                return CounterfactualResult('ambiguous_delivery_window', 'unknown', 'ambiguous', horizon,
                    index + 1, evaluated_through_ts=ts,
                    notes='A possible trigger/fill lies inside a partly eligible OHLC bar.')
        else:
            gap_over_cap = Decimal(str(bar['open'])) > cap if long else Decimal(str(bar['open'])) < cap
            if touch:
                active = True
            if active and (not gap_over_cap or could_fill):
                return CounterfactualResult('unsupported_stop_limit_fill', 'unknown', 'unresolved', horizon,
                    index + 1, evaluated_through_ts=ts,
                    notes='A bounded limit fill is possible; OHLC does not prove queue execution or event order. No PnL label.')
        through = ts
        if close >= expiry:
            return CounterfactualResult('entry_not_filled' if active else 'entry_not_triggered',
                'expired', 'not_applicable', horizon, index + 1, evaluated_through_ts=ts,
                notes='Trigger-to-limit state replay; no bounded entry fill was possible during the observed eligible window.')
    return CounterfactualResult('pending_limit' if active else 'pending_entry', 'pending', 'pending',
                                horizon, len(bars), evaluated_through_ts=through)
