from dataclasses import replace
from decimal import Decimal as D

import pytest

from pa_agent.ict_bot.simulation import Command, Plan, Simulation
from pa_agent.ict_bot.snapshot import Candle

BASE = 1_793_194_500_000


def plan(**kwargs):
    values = {
        "id": "plan-a",
        "symbol": "US100-USDT-SWAP",
        "side": "buy",
        "entry": D(100),
        "stop": D(95),
        "target": D(110),
        "available_ms": BASE + 1000,
        "expires_ms": BASE + 600_000,
    }
    return Plan(**(values | kwargs))


def bar(minute=1, open="102", high="103", low="101", close="102"):
    start = BASE + minute * 60_000
    return Candle(
        "US100-USDT-SWAP",
        "1m",
        start,
        start + 60_000,
        start + 60_000,
        D(open),
        D(high),
        D(low),
        D(close),
        True,
    )


def command(sim, action, minute=2, **kwargs):
    values = {
        "id": f"cmd-{action}",
        "plan_id": sim.plan.id,
        "expected_revision": sim.revision,
        "action": action,
        "available_ms": BASE + minute * 60_000 + 1000,
    }
    return Command(**(values | kwargs))


def test_limit_is_not_filled_before_delivery_or_at_signal_close():
    sim = Simulation(plan())
    sim.advance(bar(0, "100", "101", "99", "100"))
    assert sim.status == "pending"
    sim.advance(bar(1, "102", "103", "99", "101"))
    assert sim.status == "open"
    assert sim.entry_time_ms > sim.plan.available_ms
    assert sim.to_dict()["fill_basis"] == "ohlc_touch_counterfactual_not_actual_fill"


def test_intrabar_entry_and_exit_have_unknown_order():
    sim = Simulation(plan())
    sim.advance(bar(1, "102", "111", "94", "101"))
    result = sim.to_dict()
    assert result["status"] == "ambiguous"
    assert result["gross_r"] is None and result["closed_trade"] is False


def test_entry_at_open_allows_conservative_stop_first():
    sim = Simulation(plan())
    sim.advance(bar(1, "100", "111", "94", "101"))
    assert sim.status == "closed"
    assert sim.to_dict()["gross_r"] == "-1"
    assert sim.to_dict()["exit_reason"] == "stop_priority_assumption"


def test_pending_expiry_is_not_a_loss_and_missing_path_is_not_zero():
    sim = Simulation(plan(expires_ms=BASE + 180_000))
    sim.advance(bar(1))
    sim.advance(bar(2))
    sim.advance(bar(3))
    assert sim.to_dict()["status"] == "expired"
    assert sim.to_dict()["gross_r"] == "0"
    missing = Simulation(plan())
    missing.advance(bar(3))
    assert missing.status == "ambiguous"
    assert missing.to_dict()["gross_r"] is None


def test_intraminute_expiry_cannot_guess_fill_before_or_after():
    sim = Simulation(plan(expires_ms=BASE + 90_000))
    sim.advance(bar(1, "102", "103", "99", "101"))
    assert sim.status == "ambiguous"


def test_management_only_takes_effect_at_next_complete_minute():
    sim = Simulation(plan())
    sim.advance(bar(1, "100", "103", "99", "102"))
    cmd = command(sim, "exit")
    sim.queue(cmd)
    sim.advance(bar(2, "102", "104", "101", "103"))
    assert sim.status == "open"
    sim.advance(bar(3, "103", "104", "102", "103"))
    assert sim.status == "closed" and sim.to_dict()["gross_r"] == "0.6"


def test_existing_protection_continues_while_llm_is_busy():
    sim = Simulation(plan())
    sim.advance(bar(1, "100", "103", "99", "102"))
    cmd = command(sim, "exit", minute=3)
    sim.queue(cmd)
    sim.advance(bar(2, "102", "103", "94", "96"))
    assert sim.status == "closed" and sim.to_dict()["gross_r"] == "-1"


def test_reduce_needs_explicit_fraction_and_keeps_remaining_protection():
    sim = Simulation(plan())
    sim.advance(bar(1, "100", "103", "99", "102"))
    with pytest.raises(ValueError):
        command(sim, "reduce")
    sim.queue(command(sim, "reduce", fraction=D("0.25")))
    sim.advance(bar(2))
    sim.advance(bar(3, "104", "106", "103", "105"))
    assert sim.quantity == D("0.75")
    sim.advance(bar(4, "105", "111", "104", "110"))
    assert sim.to_dict()["gross_r"] == "1.7"
    assert sim.to_dict()["net_r"] is None


def test_protection_update_cannot_widen_risk_or_remove_hard_stop():
    sim = Simulation(plan())
    sim.advance(bar(1, "100", "103", "99", "102"))
    sim.queue(command(sim, "amend_stop", new_stop=D(94)))
    sim.advance(bar(2))
    sim.advance(bar(3))
    assert sim.stop == D(95)
    assert sim.to_dict()["command_results"][-1]["status"] == "rejected_risk_increase"


def test_stale_cancel_cannot_close_a_newly_filled_position():
    sim = Simulation(plan())
    cmd = Command("cancel", "plan-a", sim.revision, "cancel", BASE + 61_000)
    sim.queue(cmd)
    sim.advance(bar(1, "102", "103", "99", "101"))
    sim.advance(bar(2))
    assert sim.status == "open"
    assert sim.to_dict()["command_results"][-1]["status"] == "stale_state"


def test_duplicate_management_is_idempotent_and_conflict_rejected():
    sim = Simulation(plan())
    cmd = command(sim, "cancel", minute=1)
    sim.queue(cmd)
    sim.queue(cmd)
    with pytest.raises(ValueError, match="conflict"):
        sim.queue(replace(cmd, available_ms=cmd.available_ms + 1))
    sim.advance(bar(1))
    sim.advance(bar(2))
    assert sim.status == "cancelled"
    assert len(sim.to_dict()["command_results"]) == 1


def test_same_input_replay_is_deterministic_and_duplicate_bar_safe():
    first, second = Simulation(plan()), Simulation(plan())
    path = [bar(1, "100", "103", "99", "102"), bar(2, "102", "111", "101", "110")]
    for b in path:
        first.advance(b)
        second.advance(b)
    value = first.to_dict()
    first.advance(path[-1])
    assert first.to_dict() == value == second.to_dict()
    with pytest.raises(ValueError, match="conflict"):
        first.advance(replace(path[-1], high=D(112)))


def test_wrong_symbol_forming_bar_and_backdated_management_rejected():
    sim = Simulation(plan())
    with pytest.raises(ValueError):
        sim.advance(replace(bar(), symbol="US500-USDT-SWAP"))
    with pytest.raises(ValueError):
        sim.advance(replace(bar(), confirmed=False))
    sim.advance(bar())
    with pytest.raises(ValueError, match="past"):
        sim.queue(command(sim, "cancel", minute=0))


def test_sell_direction_and_adverse_open_stop_gap():
    sim = Simulation(plan(side="sell", stop=D(105), target=D(90)))
    sim.advance(bar(1, "100", "101", "97", "98"))
    sim.advance(bar(2, "108", "109", "107", "108"))
    assert sim.to_dict()["gross_r"] == "-1.6"


def test_invalid_orders_and_unimplemented_actions_are_not_silently_fixed():
    with pytest.raises(ValueError):
        plan(stop=D(101))
    with pytest.raises(ValueError):
        plan(entry=D("NaN"))
    with pytest.raises(ValueError):
        Command("x", "plan-a", 0, "add", BASE + 1000)


def test_cancel_and_old_limit_fill_at_same_open_are_not_assumed_cancelled():
    sim = Simulation(plan())
    sim.queue(Command("cancel", "plan-a", 0, "cancel", BASE + 61_000))
    sim.advance(bar(1))
    sim.advance(bar(2, "100", "103", "99", "102"))
    assert sim.status == "ambiguous"
    assert sim.to_dict()["gross_r"] is None
