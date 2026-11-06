"""Synthetic, closed-OHLC tests for the opt-in limit TTL replay protocol."""

from __future__ import annotations

import copy
import json
from dataclasses import asdict
from types import SimpleNamespace

import pytest

from pa_agent.records.counterfactual import evaluate_trade_plan

START = 1_800_000_000_000
HOUR = 3_600_000
PROTOCOL = "limit_ohlc_ttl_v1"


def plan(**changes):
    return dict(
        protocol_version=PROTOCOL,
        order_type="限价单",
        order_direction="做多",
        entry_price="100",
        stop_loss_price="95",
        take_profit_price="110",
        available_at_ms=START,
        expires_at_ms=START + 2 * HOUR,
        bar_duration_ms=HOUR,
    ) | changes


def bar(index, **changes):
    return dict(
        ts_open=START + index * HOUR, open=103, high=105, low=102, close=104, closed=True
    ) | changes


def record(**context_changes):
    context = dict(
        protocol_version="trade_execution_context_v1",
        inst_id="XAU-USDT-SWAP",
        source_close_ms=START,
        limit_validity_hours=2,
        expires_at_ms=START + 2 * HOUR,
        frozen_at_ms=START + 100,
        commission_gate="net_rr_v1",
        min_net_rr="1",
    ) | context_changes
    return SimpleNamespace(
        role_runtime={"trade_execution_context": context},
        stage2_decision={"decision": {key: plan()[key] for key in (
            "order_type", "order_direction", "entry_price", "stop_loss_price", "take_profit_price"
        )}},
        analysis_timing=SimpleNamespace(result_available_at_ms=START + 200),
    )


def replay(p, bars, horizon=20):
    from pa_agent.records.limit_ttl_replay import evaluate_limit_ttl

    return evaluate_limit_ttl(p, bars, horizon_bars=horizon)


@pytest.mark.parametrize("new", [False, True])
def test_freeze_only_new_gate_and_ordinary_limit(new):
    from pa_agent.records.limit_ttl_replay import freeze_limit_replay_context

    r = record() if new else record(commission_gate=None, min_net_rr=None)
    frozen = freeze_limit_replay_context(r)
    assert (frozen is not None) == new
    r.role_runtime = {}
    assert freeze_limit_replay_context(r) is None
    for kind in ("突破单", "市价单", "不下单"):
        r = record()
        r.stage2_decision["decision"]["order_type"] = kind
        assert freeze_limit_replay_context(r) is None


def test_freeze_effective_prices_ttl_and_actual_availability_without_mutation():
    from pa_agent.ai.execution_price_policy import ExecutionPricePolicy
    from pa_agent.records.limit_ttl_replay import freeze_limit_replay_context

    r = record()
    r.stage2_decision["decision"].update(entry_price="100.18", stop_loss_price="95.09", take_profit_price="110.17")
    adjustment = ExecutionPricePolicy(inst_id="XAU-USDT-SWAP", tick_size="0.1").adjustment(r.stage2_decision["decision"])
    r.stage2_decision["execution_disposition"] = {"price_adjustment": adjustment}
    before = copy.deepcopy(vars(r))
    result = freeze_limit_replay_context(r)
    assert result["protocol_version"] == PROTOCOL
    assert result["entry_price"] == "100.1"
    assert result["stop_loss_price"] == "95.0"
    assert result["take_profit_price"] == "110.1"
    assert result["available_at_ms"] == START + 200
    assert result["expires_at_ms"] == START + 2 * HOUR
    assert result["bar_duration_ms"] == HOUR
    assert vars(r) == before
    result["entry_price"] = "1"
    assert vars(r) == before


@pytest.mark.parametrize("timing", [None, {}, SimpleNamespace(result_available_at_ms=None)])
def test_missing_real_availability_is_frozen_null_and_never_scored(timing):
    from pa_agent.records.limit_ttl_replay import freeze_limit_replay_context

    r = record()
    r.analysis_timing = timing
    frozen = freeze_limit_replay_context(r)
    assert "available_at_ms" in frozen and frozen["available_at_ms"] is None
    result = replay(frozen, [bar(0, low=99), bar(1, high=111)])
    assert result.status == "missing_execution_timing"
    assert result.entry_status == "unknown" and result.realized_return_r is None


def test_dict_timing_is_not_replaced_with_frozen_or_snapshot_time():
    from pa_agent.records.limit_ttl_replay import freeze_limit_replay_context

    r = record()
    r.analysis_timing = {"result_available_at_ms": START + 900_000}
    assert freeze_limit_replay_context(r)["available_at_ms"] == START + 900_000


@pytest.mark.parametrize("direction", ["做多", "做空"])
def test_expiry_after_no_touch_does_not_enter_on_a_later_touch(direction):
    p = plan(order_direction=direction)
    untouched = [bar(0), bar(1)]
    if direction == "做空":
        p.update(stop_loss_price="105", take_profit_price="90")
        untouched = [bar(i, open=97, high=98, low=96, close=97) for i in (0, 1)]
    result = replay(p, untouched + [bar(2, high=111, low=89)])
    assert result.status == "entry_not_triggered"
    assert result.entry_status == "expired" and result.outcome == "not_applicable"
    assert result.entry_bar_ts is None and result.realized_return_r is None
    assert result.bars_observed == 2


def test_complete_eligible_window_can_expire_before_twenty_bar_horizon():
    result = replay(plan(), [bar(0), bar(1)])
    assert result.status == "entry_not_triggered"
    assert result.evaluated_through_ts == START + HOUR


@pytest.mark.parametrize("available,expiry", [(START + 500, START + 2 * HOUR), (START, START + HOUR + 500)])
def test_touch_in_partial_delivery_or_expiry_bar_is_ambiguous(available, expiry):
    index = 0 if available > START else 1
    bars = [bar(i) for i in range(index)] + [bar(index, low=99)]
    result = replay(plan(available_at_ms=available, expires_at_ms=expiry), bars)
    assert result.status == "ambiguous_delivery_window"
    assert result.entry_status == "unknown" and result.outcome == "ambiguous"
    assert result.entry_bar_ts is None and result.realized_return_r is None


def test_entire_bar_before_availability_is_not_a_hypothetical_entry():
    result = replay(plan(available_at_ms=START + HOUR), [bar(0, low=94), bar(1)])
    assert result.status == "entry_not_triggered"
    assert result.entry_bar_ts is None


def test_untouched_partial_boundaries_can_prove_no_entry():
    result = replay(plan(available_at_ms=START + 500, expires_at_ms=START + HOUR + 500), [bar(0), bar(1)])
    assert result.status == "entry_not_triggered" and result.entry_status == "expired"


@pytest.mark.parametrize("bars", [[bar(1)], [bar(0), bar(2)], [bar(2, low=99)]])
def test_missing_eligible_bar_is_unknown_not_zero_or_late_entry(bars):
    result = replay(plan(), bars)
    assert result.status == "missing_delivery_window_bars"
    assert result.entry_status == "unknown" and result.outcome == "unresolved"
    assert result.realized_return_r is None


def test_insufficient_observation_or_short_horizon_is_pending_not_zero():
    for bars, horizon in (([], 20), ([bar(0)], 20), ([bar(0), bar(1), bar(2)], 1)):
        result = replay(plan(), bars, horizon)
        assert result.status == "pending_entry" and result.entry_status == "pending"
        assert result.outcome == "pending" and result.realized_return_r is None


def test_horizon_counts_hour_slots_not_supplied_or_duplicate_rows():
    result = replay(plan(expires_at_ms=START + 3 * HOUR), [bar(0), bar(0), bar(1), bar(2, low=99)], 2)
    assert result.status == "pending_entry" and result.bars_observed == 2
    assert result.horizon_bars == 2


def test_conflicting_duplicate_never_proves_expiry_or_profit():
    result = replay(plan(), [bar(0), bar(0, low=99), bar(1)])
    assert result.status == "invalid_bar_history" and result.outcome == "unresolved"
    assert result.entry_status == "unknown" and result.realized_return_r is None


def test_duplicate_reordering_and_seconds_preserve_the_same_result():
    expected = replay(plan(), [bar(0), bar(1)])
    assert replay(plan(), [bar(1), bar(0), bar(0)]) == expected
    seconds = [bar(i, ts_open=(START + i * HOUR) // 1000) for i in (0, 1)]
    result = replay(plan(), seconds)
    assert result.status == expected.status
    assert result.evaluated_through_ts == (START + HOUR) // 1000


def test_forming_bar_is_not_an_entry_exit_or_expiry_certificate():
    result = replay(plan(), [bar(0), bar(1, closed=False, low=90, high=120)])
    assert result.status == "pending_entry" and result.realized_return_r is None
    result = replay(plan(), [bar(0), bar(1, closed=False), bar(2)])
    assert result.status == "missing_delivery_window_bars"
    result = replay(plan(), [bar(0, low=99), bar(1, closed=False, high=120)])
    assert result.status == "pending_exit" and result.realized_return_r is None


@pytest.mark.parametrize("direction", ["做多", "做空"])
def test_filled_position_can_exit_after_pending_order_ttl(direction):
    p = plan(order_direction=direction, expires_at_ms=START + HOUR)
    bars = [bar(0, low=99), bar(1), bar(2, low=101, high=111, close=109)]
    if direction == "做空":
        p.update(stop_loss_price="105", take_profit_price="90")
        bars = [bar(0, open=97, high=101, low=96, close=97), bar(1, open=97, high=98, low=96, close=97), bar(2, open=97, high=98, low=89, close=91)]
    result = replay(p, bars)
    assert result.status == "completed" and result.outcome == "win"
    assert result.entry_bar_ts == START and result.exit_bar_ts == START + 2 * HOUR
    assert result.realized_return_r == 2.0


def test_missing_exit_bar_cannot_be_jumped_to_a_later_profit():
    result = replay(plan(), [bar(0, low=99), bar(2, high=111, close=109)])
    assert result.status == "missing_delivery_window_bars"
    assert result.entry_status == "filled" and result.outcome == "unresolved"
    assert result.realized_return_r is None and result.exit_bar_ts is None


def test_same_entry_bar_exit_and_later_dual_touch_remain_ambiguous():
    # Even an executable open is deliberately conservative in this protocol.
    result = replay(plan(), [bar(0, open=100, high=111, low=94)])
    assert result.status == "ambiguous_intrabar_order" and result.outcome == "ambiguous"
    result = replay(plan(), [bar(0, low=99), bar(1, high=111, low=94)])
    assert result.status == "ambiguous_intrabar_exit" and result.outcome == "ambiguous"
    assert result.realized_return_r is None


def test_stop_after_entry_remains_analytical_loss_not_a_real_fill_claim():
    result = replay(plan(), [bar(0, low=99), bar(1, low=94)])
    assert result.status == "completed" and result.realized_return_r == -1.0
    assert "analytical invalidation was not evaluated" in result.notes.lower()


def test_observation_horizon_does_not_force_close_a_position():
    result = replay(plan(expires_at_ms=START + HOUR), [bar(0, low=99), bar(1), bar(2, high=111)], 2)
    assert result.status == "horizon_reached" and result.entry_status == "filled"
    assert result.outcome == "unresolved" and result.realized_return_r is None


@pytest.mark.parametrize("changes", [
    {"bar_duration_ms": 60_000}, {"protocol_version": "old"},
    {"expires_at_ms": START + 25 * HOUR}, {"stop_loss_price": "101"},
    {"order_type": "突破单"}, {"available_at_ms": True},
])
def test_invalid_context_cannot_be_interpreted_as_zero(changes):
    result = replay(plan(**changes), [bar(0), bar(1)])
    assert result.status == "invalid_plan" and result.realized_return_r is None


def test_delivered_after_expiry_cannot_enter_and_needs_no_market_path():
    result = replay(plan(available_at_ms=START + 2 * HOUR), [bar(2, low=94)])
    assert result.status == "entry_expired_before_available"
    assert result.entry_status == "expired" and result.outcome == "not_applicable"
    assert result.bars_observed == 0 and result.entry_bar_ts is None


def test_legacy_result_bytes_and_inputs_stay_unchanged():
    old = {key: plan()[key] for key in ("order_type", "order_direction", "entry_price", "stop_loss_price", "take_profit_price")}
    bars = [bar(0), bar(1), bar(2, low=99), bar(3, high=111, low=101, close=109)]
    original = copy.deepcopy((old, bars))
    expected = {"status": "completed", "entry_status": "filled", "outcome": "win", "horizon_bars": 20,
        "bars_observed": 4, "entry_bar_ts": START + 2 * HOUR, "exit_bar_ts": START + 3 * HOUR,
        "realized_return_r": 2.0, "mfe_r": 2.2, "mae_r": 0.0,
        "evaluated_through_ts": START + 3 * HOUR, "notes": ""}
    before = json.dumps(asdict(evaluate_trade_plan(old, bars, horizon_bars=20)), sort_keys=True)
    assert before == json.dumps(expected, sort_keys=True)
    assert replay(plan(), bars).status == "entry_not_triggered"
    assert json.dumps(asdict(evaluate_trade_plan(old, bars, horizon_bars=20)), sort_keys=True) == before
    assert (old, bars) == original
