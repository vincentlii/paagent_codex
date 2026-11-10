"""Frozen forward policy stays compatible with accepted historical tasks."""

from decimal import Decimal

import pytest

from pa_agent.operations.demo_settings import DemoExecutionPolicy
from tests.unit.test_trade_execution_context import context


def test_mixed_exit_context_describes_each_leg_and_keeps_tp_nonfill_risk():
    policy = context(exit_order_type="stop_market_tp_limit", protection_binding="entry_attached")
    assert not policy.stop_limit_exit
    assert policy.tp_limit_exit
    assert policy.protection_mode == "stop_market_tp_limit"
    result = policy.commission_check(dict(entry_price=100, stop_loss_price=99,
                                          take_profit_price=102, estimated_win_rate=60))
    assert "limit_exit_nonfill" in result["uncovered"]
    assert "市价" in policy.guidance()


def test_net_rr_gate_is_independent_of_subjective_probability():
    policy = context(commission_gate="net_rr_v1", min_net_rr="1")
    candidate = dict(entry_price=100, stop_loss_price=99, take_profit_price=102)
    low = policy.commission_check(candidate | {"estimated_win_rate": 35})
    high = policy.commission_check(candidate | {"estimated_win_rate": 90})
    assert low["passed"] and high["passed"]
    assert low["net_rr"] == high["net_rr"]
    assert low["net_expectancy"] != high["net_expectancy"]
    assert low["gate"] == "net_rr_v1"
    assert Decimal(low["min_net_rr"]) == 1
    assert not policy.commission_check(candidate | {"take_profit_price": 101,
                                                    "estimated_win_rate": 99})["passed"]


@pytest.mark.parametrize('side,stop,target', [('做多',99,101.25),('做空',101,98.75)])
@pytest.mark.parametrize('bounded', [False,True])
def test_breakout_net_rr_uses_new_frozen_worst_price_basis_and_preserves_original_candidate(side,stop,target,bounded):
    from pa_agent.ai.execution_price_policy import ExecutionPricePolicy
    from pa_agent.ai.execution_policy import apply_stage2_execution_policy, verify_commission_projection
    from pa_agent.ai.stop_entry_policy import StopLimitEntryPolicy

    extra = {'commission_entry_basis':'worst_stop_limit_v1'} if bounded else {}
    policy = context(commission_gate='net_rr_v1',min_net_rr='1',stop_entry_policy=StopLimitEntryPolicy(),**extra)
    candidate = dict(order_type='突破单',order_direction=side,entry_price=100,
        stop_loss_price=stop,take_profit_price=target,take_profit_price_2=None,estimated_win_rate=60)
    grid = ExecutionPricePolicy(inst_id=policy.inst_id,tick_size='.01',protocol_version='execution_price_grid_v2')
    stage2 = dict(decision=candidate,execution_disposition=dict(
        trade_execution_context=policy.model_dump(mode='json'),price_adjustment=grid.adjustment(candidate)))
    output = apply_stage2_execution_policy(stage2)
    assert output['decision']==candidate
    check = output['execution_disposition']['checks']['commission_net']
    assert check['passed'] is not bounded
    assert output['execution_disposition']['status']==('suppressed' if bounded else 'eligible')
    if bounded:
        assert check['entry_price_basis']=='worst_stop_limit_v1'
        assert Decimal(check['commission_entry_price'])==Decimal('100.05' if side=='做多' else '99.95')
        assert Decimal(check['net_rr'])<1
    verify_commission_projection(output)


@pytest.mark.parametrize('missing_tick',[False,True])
def test_worst_entry_never_guesses_tick_or_crosses_frozen_target(missing_tick):
    from pa_agent.ai.execution_price_policy import ExecutionPricePolicy
    from pa_agent.ai.execution_policy import apply_stage2_execution_policy
    from pa_agent.ai.stop_entry_policy import StopLimitEntryPolicy

    policy = context(commission_gate='net_rr_v1',min_net_rr='.01',stop_entry_policy=StopLimitEntryPolicy(),
        commission_entry_basis='worst_stop_limit_v1')
    candidate = dict(order_type='突破单',order_direction='做多',entry_price=100,
        stop_loss_price=99,take_profit_price=100.03,take_profit_price_2=None,estimated_win_rate=99)
    stage2 = dict(decision=candidate,execution_disposition={'trade_execution_context':policy.model_dump(mode='json')})
    if not missing_tick:
        grid = ExecutionPricePolicy(inst_id=policy.inst_id,tick_size='.01',protocol_version='execution_price_grid_v2')
        stage2['execution_disposition']['price_adjustment']=grid.adjustment(candidate)
    output = apply_stage2_execution_policy(stage2)
    assert output['decision']==candidate
    assert output['execution_disposition']['status']=='suppressed'
    assert output['execution_disposition']['reason_codes']==[
        'trigger_cost_basis_unavailable' if missing_tick else 'trigger_worst_price_geometry_failed']


@pytest.mark.parametrize("target,expected", [(102, True), (101, False)])
def test_forward_net_rr_qualification_is_constant_across_every_supported_prior(target, expected):
    policy = context(commission_gate="net_rr_v1", min_net_rr="1")
    for prior in range(101):
        check = policy.commission_check(dict(entry_price=100, stop_loss_price=99,
                                            take_profit_price=target, estimated_win_rate=prior))
        assert check["passed"] is expected
        assert check["gate"] == "net_rr_v1"


def test_forward_fees_do_not_assume_plain_limits_are_maker():
    policy = context(exit_order_type="stop_market_tp_limit", commission_gate="net_rr_v1",
                     min_net_rr="1", fee_schedule=dict(inst_id="XAU-USDT-SWAP",
                     maker="-0.0007", taker="-0.0005", observed_at_ms=1800003600000))
    result = policy.commission_check(dict(entry_price=100, stop_loss_price=99,
                                          take_profit_price=102, estimated_win_rate=60))
    assert Decimal(result["entry_rate"]) == Decimal("0.0007")
    assert Decimal(result["win_exit_rate"]) == Decimal("0.0007")
    assert Decimal(result["loss_exit_rate"]) == Decimal("0.0005")
    assert Decimal(result["loss_fee"]) == Decimal("0.1195")


@pytest.mark.parametrize("fields", [
    {"commission_gate": "net_rr_v1"}, {"min_net_rr": "1"},
    {"commission_gate": "net_rr_v1", "min_net_rr": True},
    {"commission_gate": "net_rr_v1", "min_net_rr": "NaN"},
    {'commission_entry_basis':'worst_stop_limit_v1'},
    {'commission_gate':'net_rr_v1','min_net_rr':'1','commission_entry_basis':'worst_stop_limit_v1'},
])
def test_incomplete_forward_gate_never_defaults_to_free_execution(fields):
    with pytest.raises(ValueError):
        context(**fields)


def test_legacy_context_and_settings_keep_exact_serialized_shape():
    assert set(DemoExecutionPolicy().model_dump(mode="json")) == {
        "schema_version", "notional_usdt", "limit_validity_hours", "generation"}
    assert "commission_gate" not in context().model_dump(mode="json")
    assert "min_net_rr" not in context().model_dump(mode="json")
    assert 'commission_entry_basis' not in context().model_dump(mode='json')


def test_forward_settings_survive_restart_and_legacy_amount_only_updates(tmp_path):
    from pa_agent.operations.runtime_state import RuntimeControlStore

    store = RuntimeControlStore(tmp_path / "control.json", now_ms=lambda: 1000)
    state = store.read()
    state = store.set_demo_execution_settings({
        "notional_usdt": "500", "limit_validity_hours": 5,
        "stop_exit_mode": "market", "min_net_rr": "1",
    }, expected_generation=state.generation, actor="test")
    assert store.read().demo_execution_policy == state.demo_execution_policy
    updated = store.set_demo_execution_settings({
        "notional_usdt": "750", "limit_validity_hours": 4,
    }, expected_generation=state.generation, actor="test")
    assert updated.demo_execution_policy.stop_exit_mode == "market"
    assert updated.demo_execution_policy.min_net_rr == Decimal(1)
    assert store.read().demo_execution_policy == updated.demo_execution_policy


def test_host_freezes_forward_policy_before_analysis(tmp_path):
    from dataclasses import replace
    from pa_agent.execution.demo_contracts import DemoPaths
    from pa_agent.execution.demo_dispatch import OfficialExecutionDispatcher
    from pa_agent.execution.demo_spool import DemoSpool
    from tests.integration.conftest import make_frame
    from tests.unit.test_demo_execution_flow import config, NOW
    from pa_agent.ai.stop_entry_policy import StopLimitEntryPolicy

    dispatcher = OfficialExecutionDispatcher(None, DemoSpool(DemoPaths(tmp_path)), config(),
                                              now_ms=lambda: NOW)
    dispatcher.apply_execution_settings(DemoExecutionPolicy(
        stop_exit_mode="market", min_net_rr="1",stop_entry_policy=StopLimitEntryPolicy()))
    frame = replace(make_frame(), symbol="XAUUSDT")
    frozen = dispatcher.trade_execution_context(frame)
    assert frozen["exit_order_type"] == "stop_market_tp_limit"
    assert frozen["commission_gate"] == "net_rr_v1"
    assert Decimal(frozen["min_net_rr"]) == 1
    assert frozen['commission_entry_basis']=='worst_stop_limit_v1'
    from pa_agent.config.settings import Settings
    from pa_agent.monitoring.frozen_task_codec import encode_task,decode_task
    from pa_agent.monitoring.task_factory import create_frozen_analysis_task
    task = create_frozen_analysis_task(frame,{},Settings(),source='binance_usdm',venue='BINANCE',
        analysis_fingerprint='a'*64,trade_execution_context=frozen)
    restored = decode_task(*encode_task(task))
    assert restored.payload.frame.data_metadata['trade_execution_context']==frozen
    legacy = dict(frozen)
    del legacy['commission_entry_basis']
    old = create_frozen_analysis_task(frame,{},Settings(),source='binance_usdm',venue='BINANCE',
        analysis_fingerprint='a'*64,trade_execution_context=legacy)
    from pa_agent.ai.fact_catalog import build_analysis_fact_catalog
    assert task.cohort_id!=old.cohort_id and task.task_id!=old.task_id
    assert build_analysis_fact_catalog(task.payload.frame).snapshot_hash==build_analysis_fact_catalog(old.payload.frame).snapshot_hash
def test_reference_deviation_is_not_reported_as_synchronous_basis():
    from pa_agent.execution.demo_contracts import FrozenSourceClose
    from pa_agent.execution.market_comparison import compare_execution_reference
    reference = FrozenSourceClose(price='100', price_time_ms=1800000000000)
    value = compare_execution_reference(reference,
        dict(bidPx='100.9', askPx='101.1', ts='1800000060000'), observed_at_ms=1800000060100)
    assert value['reference_deviation_bps'] == '100.00'
    assert value['time_gap_ms'] == 60000 and value['source_observed_at_ms'] is None
    assert value['synchronous_basis_bps'] is None and value['comparable'] is False


def test_external_probability_gate_rejects_raw_llm_prior_but_net_rr_needs_none():
    from pa_agent.quality.contract import qualify_external_execution
    values = dict(net_reward=Decimal(2), net_risk=Decimal(1), min_net_rr=Decimal(1))
    assert qualify_external_execution(**values)
    with pytest.raises(ValueError, match='requires_calibration'):
        qualify_external_execution(**values, probability=Decimal(90))
    with pytest.raises(ValueError, match='requires_calibration'):
        qualify_external_execution(**values, probability=Decimal(90), calibration_id='test-map')


@pytest.mark.parametrize("identity", ["", "test-map", "a" * 64])
def test_unregistered_calibration_identifier_never_activates_external_probability(identity):
    from pa_agent.quality.contract import qualify_external_execution

    with pytest.raises(ValueError, match="requires_calibration_registry"):
        qualify_external_execution(net_reward=Decimal(2), net_risk=Decimal(1),
                                   min_net_rr=Decimal(1), calibration_id=identity)
