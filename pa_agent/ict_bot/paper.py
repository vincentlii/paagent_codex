"""Local Paper qualification only; never an exchange adapter or price materializer."""

from decimal import Decimal
from fractions import Fraction

PAPER_POLICY = {
    "route": "local_paper_v1",
    "fill_basis": "ohlc_counterfactual_not_exchange_fill",
    "quantity_basis": "normalized_remaining_fraction_not_contract_count",
    "net_results": "unknown_costs_not_zero",
    "exchange_execution_enabled": False,
    "price_policy": "preserve_original_grid_qualification_only_no_rounding",
}

PAPER_INSTRUCTIONS = """The explicit execution route is local_paper_v1 only, with
normalized remaining fractions, not exchange contracts, money sizing or margin.
Host qualification uses the frozen primary instrument tick for new entry/stop/
target and amended stops. Choose prices on that exact grid for your structural
thesis; the Host never rounds or moves your prices. Off-grid execution is refused
separately from the preserved analysis. Unknown fees, slippage and funding keep
net results unknown; a valid Paper plan is not a Demo order or calibrated edge.
Old protection continues independently, even when a new amendment is refused.
"""


def qualify_local_paper(draft, packet):
    """Return deterministic disposition; do not construct or alter any plan."""
    observations = packet["market_context"]["observations"]
    row = next(
        (
            r
            for r in observations
            if r["endpoint"] == "instruments" and r["symbol"] == "US100-USDT-SWAP"
        ),
        None,
    )
    spec = row["data"][0] if row else None
    prices = []
    if draft.entry_plan is not None:
        prices = [draft.entry_plan.entry, draft.entry_plan.stop, draft.entry_plan.target]
    elif draft.management is not None and draft.management.new_stop is not None:
        prices = [draft.management.new_stop]
    reason = None
    if prices:
        if spec is None:
            reason = "frozen_instrument_spec_unavailable"
        else:
            tick = Fraction(Decimal(spec["tickSz"]))
            if any((Fraction(Decimal(p)) / tick).denominator != 1 for p in prices):
                reason = "price_off_frozen_tick_grid"
    return PAPER_POLICY | {
        "schema_version": "ict_paper_execution_disposition_v1",
        "eligible": reason is None,
        "reason": reason,
        "frozen_tick": spec["tickSz"] if spec else None,
        "spec_observed_at_ms": row["observed_at_ms"] if row else None,
        "order_action_present": draft.entry_plan is not None or draft.management is not None,
        "net_reward_risk": None,
        "commission": "unknown",
        "slippage": "unknown",
        "funding_cost": "unknown",
    }


def refuse_new_entry(result, reason):
    """Suppress only a new entry at Host admission; preserve draft/math/protection."""
    import json

    from .decision import ValidatedDecision

    if result.plan is None:
        return result
    value = result.to_dict()
    disposition = value.get("execution_disposition", {})
    if disposition.get("route") != "local_paper_v1":
        raise ValueError("batch admission requires explicit local Paper")
    value["execution_disposition"] = disposition | {
        "eligible": False,
        "admission_stop_reason": reason,
        "reason": disposition.get("reason") or "batch_entry_admission_stopped",
    }
    return ValidatedDecision(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False),
        result.watches,
        None,
        result.command,
    )
