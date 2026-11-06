from pa_agent.records.counterfactual import evaluate_trade_plan
from pa_agent.records.stop_limit_replay import PROTOCOL, freeze_replay_context

START = 1_800_000_000_000
HOUR = 3_600_000


def plan(**changes):
    return dict(protocol_version=PROTOCOL, order_type='突破单', order_direction='做多',
        entry_price=100, entry_limit_price=101, stop_loss_price=95, take_profit_price=110,
        available_at_ms=START, expires_at_ms=START+2*HOUR, bar_duration_ms=HOUR) | changes


def bar(index, open=103, high=105, low=102, close=104):
    return dict(ts_open=START+index*HOUR, open=open, high=high, low=low, close=close, closed=True)


def test_gap_over_cap_is_pending_limit_then_expires_without_inventing_fill():
    result = evaluate_trade_plan(plan(), [bar(0)], horizon_bars=4)
    assert result.status == 'pending_limit' and result.realized_return_r is None
    result = evaluate_trade_plan(plan(), [bar(0), bar(1)], horizon_bars=4)
    assert result.status == 'entry_not_filled' and result.entry_status == 'expired'
    assert result.realized_return_r is None


def test_retouch_cannot_prove_queue_fill_or_profit():
    result = evaluate_trade_plan(plan(), [bar(0), bar(1, low=100)], horizon_bars=4)
    assert result.status == 'unsupported_stop_limit_fill'
    assert result.entry_status == 'unknown' and result.realized_return_r is None


def test_intrabar_delivery_and_missing_eligible_bars_remain_unknown():
    result = evaluate_trade_plan(plan(available_at_ms=START+500),
                                 [bar(0, open=99, low=98)], horizon_bars=4)
    assert result.status == 'ambiguous_delivery_window'
    result = evaluate_trade_plan(plan(), [bar(1)], horizon_bars=4)
    assert result.status == 'missing_delivery_window_bars'


def test_short_limit_bound_is_symmetric():
    p = plan(order_direction='做空', entry_limit_price=99, stop_loss_price=105, take_profit_price=90)
    result = evaluate_trade_plan(p, [bar(0, open=97, high=98, low=95, close=96)], horizon_bars=4)
    assert result.status == 'pending_limit'


def test_frozen_new_record_gets_separate_replay_version():
    from tests.unit.test_demo_execution_flow import source_record
    from tests.unit.test_stop_entry_forward import trigger_plan
    from pa_agent.ai.execution_policy import apply_stage2_execution_policy
    r, _ = source_record()
    p = trigger_plan()
    r.role_runtime = {'trade_execution_context': p.trade_execution_context.model_dump(mode='json')}
    r.stage2_decision['decision'].update(order_type='突破单', entry_price=50200, stop_loss_price=49000,
                                       take_profit_price=53000, take_profit_price_2=None)
    r.stage2_decision['execution_disposition'] = dict(price_adjustment=p.price_adjustment,
        trade_execution_context=p.trade_execution_context.model_dump(mode='json'))
    r.stage2_decision = apply_stage2_execution_policy(r.stage2_decision)
    result = freeze_replay_context(r)
    assert result['protocol_version'] == PROTOCOL
    assert result['entry_limit_price'] == '50225.1'
    assert result['available_at_ms'] == r.analysis_timing.result_available_at_ms
    r.role_runtime = {}
    assert freeze_replay_context(r) is None
