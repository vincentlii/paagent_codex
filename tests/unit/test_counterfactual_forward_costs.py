from decimal import Decimal
from pathlib import Path

from pa_agent.operations.forward_ledger import _costed_outcome
from tests.unit.test_trade_execution_context import context


def test_frozen_per_leg_counterfactual_costs_and_market_stop_sensitivity():
    policy=context(exit_order_type='stop_market_tp_limit',commission_gate='net_rr_v1',min_net_rr='1',
        fee_schedule=dict(inst_id='XAU-USDT-SWAP',maker='-.0002',taker='-.0005',observed_at_ms=1800003600000))
    frozen=dict(protocol_version='forward_accounting_v1',trade_execution_context=policy.model_dump(mode='json'),
        effective_candidate=dict(entry_price='100',stop_loss_price='99',take_profit_price='102'),tick_size='.1')
    loss=_costed_outcome(frozen,dict(outcome='loss',realized_return_r=-1))
    win=_costed_outcome(frozen,dict(outcome='win',realized_return_r=2))
    assert Decimal(loss['net_r'])==Decimal('-1.0995')
    assert Decimal(win['net_r'])==Decimal('1.899')
    assert [Decimal(x['net_r']) for x in loss['slippage_sensitivity']]==[
        Decimal('-1.0995'),Decimal('-1.1995'),Decimal('-1.2995')]
    assert 'funding' in loss['uncovered']


def test_missing_or_unknown_fee_model_does_not_invent_zero_cost():
    assert _costed_outcome({'protocol_version':'unknown'},dict(outcome='loss',realized_return_r=-1))=={}


def test_new_record_persists_effective_cost_and_delivery_protocol():
    from tests.unit.test_analysis_audit_store import _record
    from pa_agent.records.audit_store import AnalysisAuditStore
    r = _record()
    policy = context(commission_gate='net_rr_v1',min_net_rr='1')
    r.role_runtime={'trade_execution_context':policy.model_dump(mode='json')}
    r.stage2_decision['execution_disposition']={
        'trade_execution_context':policy.model_dump(mode='json')}
    import json
    review=json.loads(AnalysisAuditStore._run_fields(r,record_path=Path('synthetic.json'),partial_reason=None)['review_context_json'])
    assert review['forward_execution']['protocol_version']=='forward_accounting_v1'
    assert review['forward_execution']['effective_candidate']['entry_price']==r.stage2_decision['decision']['entry_price']
    assert review['counterfactual_execution']['protocol_version']=='limit_ohlc_ttl_v1'
    assert review['counterfactual_execution']['available_at_ms'] is None
    r.role_runtime={}
    old=json.loads(AnalysisAuditStore._run_fields(r,record_path=Path('synthetic.json'),partial_reason=None)['review_context_json'])
    assert 'forward_execution' not in old


def test_versioned_limit_dispatch_uses_expiry_not_arbitrary_replay_horizon():
    from tests.unit.test_limit_ttl_replay import plan,bar
    from pa_agent.records.counterfactual import evaluate_trade_plan
    result=evaluate_trade_plan(plan(),[bar(i) for i in range(2)],horizon_bars=20)
    assert result.status=='entry_not_triggered'
    assert result.entry_status=='expired'


def test_indexed_forward_cost_keeps_suppressed_candidate_math_and_effective_disposition(tmp_path):
    import json
    import sqlite3

    from pa_agent.ai.execution_policy import apply_stage2_execution_policy
    from pa_agent.records.audit_store import AnalysisAuditStore
    from pa_agent.operations.forward_report import read_forward_report,public_forward_summary
    from tests.unit.test_analysis_audit_store import _record
    from tests.unit.test_forward_report import indices
    from tests.unit.test_independent_demo import plan

    record = _record(order_type='限价单')
    policy = context(commission_gate='net_rr_v1',min_net_rr='1',inst_id='BTC-USDT-SWAP',fee_schedule=dict(
        inst_id='BTC-USDT-SWAP',maker='-.0002',taker='-.0005',observed_at_ms=1800003600000)).model_dump(mode='json')
    record.role_runtime={'trade_execution_context':policy}
    record.stage2_decision['decision'].update(order_direction='做多',entry_price=100,
        stop_loss_price=99,take_profit_price=101.05,take_profit_price_2=None,estimated_win_rate=60)
    record.stage2_decision['execution_disposition']={'trade_execution_context':policy}
    record.stage2_decision=apply_stage2_execution_policy(record.stage2_decision)
    fields=AnalysisAuditStore._run_fields(record,record_path=Path('synthetic.json'),partial_reason=None)
    accounting=json.loads(fields['review_context_json'])['forward_execution']
    assessment=accounting['qualification']
    assert fields['order_type']=='限价单' and accounting['effective_candidate']['order_type']=='限价单'
    assert assessment['effective_order_type']=='不下单'
    assert assessment['reason_codes']==['commission_net_equation_failed']
    assert Decimal(assessment['commission']['net_rr'])<1
    intent=plan()
    analysis,monitoring=indices(tmp_path,intent)
    with sqlite3.connect(analysis) as db,sqlite3.connect(monitoring) as jobs:
        db.execute('ALTER TABLE analysis_runs ADD COLUMN review_context_json TEXT')
        db.execute('UPDATE analysis_runs SET review_context_json=?',(fields['review_context_json'],))
        jobs.execute('ALTER TABLE monitoring_jobs ADD COLUMN completed_at_ms INTEGER')
        jobs.execute('UPDATE monitoring_jobs SET completed_at_ms=?',(intent.generated_at_ms,))
    raw=read_forward_report(tmp_path/'no-execution.sqlite3',analysis,monitoring,now_ms=intent.generated_at_ms)
    public=public_forward_summary(raw)
    costs=public['expected_cost_groups'][0]
    assert costs['candidate_count']==costs['qualification_known_count']==1
    assert costs['suppressed_reasons']=={'commission_net_equation_failed':1}
    assert costs['net_rr']['p50']==float(assessment['commission']['net_rr'])
    assert costs['near_threshold'][0]['source_close_ms']==policy['source_close_ms']
    assert Decimal(costs['near_threshold'][0]['commission_entry_price'])==100
    assert 'estimated_win_rate' not in json.dumps(costs)
