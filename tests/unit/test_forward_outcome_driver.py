from pathlib import Path

from pa_agent.records.audit_store import AnalysisAuditStore
from tests.unit.test_analysis_audit_store import _record,_bar
from tests.unit.test_trade_execution_context import context

START=1_800_000_000_000
H=3_600_000
IDENTITY=dict(provider='binance_usdm',requested_symbol='BTCUSDT',resolved_symbol='BTCUSDT',
    venue='BINANCE',instrument_type='perpetual',timezone_basis='UTC',volume_kind='real',volume_quality='exchange')


def prepared(store,*,new=True):
    record=_record(bars=[_bar(START-H)])
    record.snapshot_context=dict(source_identity=IDENTITY)
    if new:
        policy=context(inst_id='BTC-USDT-SWAP',source_close_ms=START,expires_at_ms=START+2*H,
            limit_validity_hours=2,frozen_at_ms=START,fee_schedule=None,commission_gate='net_rr_v1',min_net_rr='1')
        record.role_runtime={'trade_execution_context':policy.model_dump(mode='json')}
        record.analysis_timing=dict(protocol_version='analysis_timing_v1',analysis_as_of_ms=START,
            model_completed_at_ms=START,validated_at_ms=START,result_available_at_ms=START)
    assert store.record_analysis(record,record_path=Path('synthetic.json')).ok
    return record


def test_outcomes_advance_from_closed_data_without_another_model_record(tmp_path):
    store=AnalysisAuditStore(tmp_path/'audit.db')
    record=prepared(store)
    assert store.get_counterfactual_outcome(record.meta.run_id)['status']=='pending_entry'
    bars=[_bar(START-H),_bar(START,low=102),_bar(START+H,low=102)]
    # Use valid non-touching bars, not malformed OHLC geometry.
    for bar in bars[1:]:
        bar.update(open=103,high=105,low=102,close=104)
    result=store.advance_forward_outcomes(source_identity=IDENTITY,symbol='BTCUSDT',timeframe='1h',
        bars=bars,observed_at_ms=START+2*H)
    assert result.ok
    after=store.get_counterfactual_outcome(record.meta.run_id)
    assert after['status']=='entry_not_triggered' and after['assumption_version']=='limit_ohlc_ttl_v1'
    assert after['updated_at_ms']==START+2*H
    assert len(store.list_runs())==1


def test_independent_driver_never_reinterprets_legacy_or_unconfirmed_history(tmp_path):
    store=AnalysisAuditStore(tmp_path/'audit.db')
    record=prepared(store,new=False)
    before=store.get_counterfactual_outcome(record.meta.run_id)
    bars=[_bar(START-H),_bar(START)]
    assert store.advance_forward_outcomes(source_identity=IDENTITY,symbol='BTCUSDT',timeframe='1h',
        bars=bars,observed_at_ms=START+H).ok
    assert store.get_counterfactual_outcome(record.meta.run_id)==before
    assert not store.advance_forward_outcomes(source_identity=IDENTITY,symbol='BTCUSDT',timeframe='1h',
        bars=bars,observed_at_ms=START+H-1).ok
    missing=AnalysisAuditStore(tmp_path/'not_created.db')
    assert not missing.advance_forward_outcomes(source_identity=IDENTITY,symbol='BTCUSDT',timeframe='1h',
        bars=bars,observed_at_ms=START+H).ok
    assert not (tmp_path/'not_created.db').exists()
