import json
import sqlite3
from types import SimpleNamespace

import pytest

from pa_agent.execution.demo_contracts import digest
from pa_agent.operations.forward_observations import ForwardObservationStore
from pa_agent.operations.forward_review_projection import fact_review,freeze_windows,observed_fills

H=3_600_000
START=1_800_000_000_000


def test_owned_fill_receipts_and_saved_target_path_produce_reproducible_review(tmp_path):
    store=ForwardObservationStore(tmp_path/'paths.db')
    fills=[dict(instId='BTC-USDT-SWAP',tradeId='entry',ordId='entry',fillTime=str(START+H),
        fillSz='1',fillPx='100',side='buy'),
        dict(instId='BTC-USDT-SWAP',tradeId='exit',ordId='exit',fillTime=str(START+2*H),
        fillSz='1',fillPx='105',side='sell')]
    bars=[dict(ts_open=START+i*H,duration_ms=H,open=100,high=108,low=98,close=103,
        closed=True,observed_at_ms=START+(i+1)*H+1) for i in range(1,7)]
    store.append_path(dict(verified=True,execution_venue='OKX_DEMO',inst_id='BTC-USDT-SWAP'),bars)
    intent=SimpleNamespace(side='buy',entry=100,stop=90,tp1=120,source_bar_ms=START-H,
        generated_at_ms=START+1,inst_id='BTC-USDT-SWAP',timeframe='1h')
    legs=[dict(leg=kind,client_id=kind,response=json.dumps(dict(ordId=kind))) for kind in ('entry','exit')]
    with sqlite3.connect(tmp_path/'execution.db') as db:
        db.execute('CREATE TABLE events (kind TEXT,at_ms INTEGER,payload TEXT)')
        for fill in fills:
            db.execute('INSERT INTO events VALUES (?,?,?)',('exchange_fill_observed_v1',int(fill['fillTime'])+1,
                json.dumps(dict(inst_id=fill['instId'],trade_id=fill['tradeId'],payload_digest=digest(fill)))))
        received=observed_fills(db,fills)
        review=fact_review(intent,legs,[],received,observations=store,now_ms=START+7*H+10,ownership_verified=True)
        assert review['metrics_status']=='available'
        assert review['mae_r']==.2 and review['mfe_r']==.8
        assert review['bars_to_entry']==1 and review['bars_to_exit']==2
        assert review['post_exit']['tp1_touched'] is False
        assert review['review_known_at_ms']==START+7*H+1
        bad=fact_review(intent,legs,[],received,observations=store,now_ms=START+7*H+10,ownership_verified=False)
        assert bad['mae_r'] is None and 'owned_fill_ledger_not_reconciled' in bad['reasons']


def test_freeze_public_projection_does_not_invent_start_or_backfill_anchor(tmp_path):
    import pa_agent.operations.forward_freeze as api
    from tests.unit.test_forward_freeze import definition,task,NOW
    frozen=task()
    d=definition(api,[frozen])
    path=tmp_path/'freeze.db'
    registry=api.ForwardFreezeStore(path)
    registry.register(d)
    projected=freeze_windows(path,[],{},now_ms=NOW+H,truncated=False)[0]
    assert projected['status']=='prepared' and projected['sample_count'] is None
    registry.start(d['freeze_id'],at_ms=NOW+2)
    tasks=[dict(task_id=frozen.task_id,asset_key=frozen.asset_key,cohort_id=frozen.cohort_id,
        source_open=NOW-H,submission_status='accepted',analysis_success=1)]
    projected=freeze_windows(path,tasks,{},now_ms=NOW+H,truncated=False)[0]
    assert projected['sample_count']==0  # Anchor closes before the real start.
    tasks[0]['source_open']=NOW
    projected=freeze_windows(path,tasks+tasks,{},now_ms=NOW+H,truncated=False)[0]
    assert projected['sample_count']==1 and projected['known_completed_count']==1
    assert projected['runtime_assets_digest']==d['runtime_assets_digest']


def test_public_projection_preserves_market_review_only_and_persists_explicitly(tmp_path):
    from pa_agent.operations.forward_report import public_forward_summary
    raw=dict(status='available',reviews=[dict(task_id='t',run_id='r',account='secret',
        request={'key':'secret'},canonical_review=dict(decision_review={'reasoning':'PA'},credentials='secret'),
        review=dict(metrics_status='unknown',mae_r=None,mfe_r=None,reasons=['missing_path'],password='secret'))],
        freeze_windows=[dict(freeze_id='f',status='prepared',sample_count=None,private='secret')])
    projected=public_forward_summary(raw)
    assert 'secret' not in json.dumps(projected)
    assert projected['reviews'][0]['canonical_review']['decision_review']['reasoning']=='PA'
    store=ForwardObservationStore(tmp_path/'review.db')
    assert not store.path.exists()
    store.append_review(projected['reviews'][0])
    store.append_review(projected['reviews'][0])
    with sqlite3.connect(store.path) as db:
        assert db.execute('SELECT COUNT(*) FROM forward_trade_reviews_v1').fetchone()[0]==1


def test_public_collector_uses_demo_header_and_preserves_closed_confirmation(tmp_path,monkeypatch):
    import httpx
    from pa_agent.monitoring.forward_observer import PublicForwardObserver
    from tests.unit.test_forward_freeze import task
    calls=[]
    advances=[]
    from pa_agent.records.audit_store import AuditWriteResult
    monkeypatch.setattr('pa_agent.records.audit_store.AnalysisAuditStore.advance_forward_outcomes',
        lambda self,**kwargs:advances.append(kwargs) or AuditWriteResult(ok=True))
    job=task(p=__import__('tests.unit.test_forward_freeze',fromlist=['profile']).profile(symbols=('BTCUSDT',)))
    now=START+2*H
    def respond(request):
        calls.append(request)
        if 'binance.com' in request.url.host:
            if request.url.path.endswith('/time'):
                return httpx.Response(200,json=dict(serverTime=now))
            if request.url.path.endswith('/klines'):
                return httpx.Response(200,json=[
                    [now-H,'100','105','99','102','1',now-1],
                    [now,'100','105','99','102','1',now+H-1]])
            return httpx.Response(200,json=dict(symbol='BTCUSDT',time=now,bidPrice='100',askPrice='102'))
        assert request.headers['x-simulated-trading']=='1'
        if request.url.path.endswith('/ticker'):
            return httpx.Response(200,json=dict(code='0',data=[dict(instId='BTC-USDT-SWAP',ts=str(now),bidPx='101',askPx='103')]))
        return httpx.Response(200,json=dict(code='0',data=[
            [str(now-H),'100','105','99','102','1','1','1','1'],
            [str(now),'100','105','99','102','1','1','1','0']]))
    observer=PublicForwardObserver(tmp_path/'observations.db',now_ms=lambda:now,
        analysis_db=tmp_path/'analysis.db',client_factory=lambda:httpx.Client(transport=httpx.MockTransport(respond)))
    try:
        observer.refresh([job])
        observer._future.result(timeout=3)
        assert len(calls)==5
        assert len(observer.store.read_path('BTC-USDT-SWAP'))==1
        assert observer.store.pair_summary()[0]['sample_count']==1
        assert len(advances)==1 and len(advances[0]['bars'])==1
        assert advances[0]['bars'][0]['ts_open']==now-H
        observer.refresh([job])
        assert len(calls)==5
    finally:
        observer.close()


@pytest.mark.parametrize('failure', [None, 'source', 'store'])
def test_headless_freeze_binds_quote_to_new_task_before_analysis(tmp_path, monkeypatch, failure):
    import httpx
    from pa_agent.monitoring.forward_observer import PublicForwardObserver
    from tests.unit.test_headless_monitor import _native_monitor
    from tests.unit.test_trade_execution_context import context

    class Paper:
        enabled=False

        def trade_execution_context(self,frame):
            close=frame.bars[0].ts_open+H
            return context(source_close_ms=close,expires_at_ms=close+H,
                limit_validity_hours=1,frozen_at_ms=close+100,fee_schedule=None,
                commission_gate='net_rr_v1',min_net_rr='1').model_dump(mode='json')

    monitor,_,_,service,clock=_native_monitor(tmp_path,paper_execution=Paper())
    clock.wall_ms=START+H+100
    calls=[]
    source_unavailable = failure == 'source'
    if failure == 'store':
        def unavailable(*args, **kwargs):
            raise sqlite3.OperationalError('injected storage failure')
        monkeypatch.setattr(ForwardObservationStore, 'append_snapshot_quote', unavailable)

    def respond(request):
        calls.append(request)
        clock.wall_ms+=50
        if request.url.path.endswith('/bookTicker'):
            if source_unavailable:
                return httpx.Response(503)
            return httpx.Response(200,json=dict(symbol='XAUUSDT',time=clock.wall_ms-20,
                bidPrice='99',askPrice='101'))
        assert request.headers['x-simulated-trading']=='1'
        return httpx.Response(200,json=dict(code='0',data=[dict(instId='XAU-USDT-SWAP',
            ts=str(clock.wall_ms-20),bidPx='100',askPx='102')]))

    monitor._forward_observer_factory=lambda path:PublicForwardObserver(path,now_ms=lambda:clock.wall_ms,
        client_factory=lambda:httpx.Client(transport=httpx.MockTransport(respond)))
    try:
        assert monitor.poll_once().accepted==1
        job=service.submitted[0]
        facts=ForwardObservationStore(monitor._paths.state_root/'forward-observations.sqlite3')
        assert monitor.poll_once().accepted==0 and len(calls)==2
        if failure == 'store':
            assert facts.snapshot_quotes()=={}
            return
        receipt=facts.snapshot_quotes()[job.task_id]
        assert receipt['snapshot_hash']==job.snapshot_hash and receipt['cohort_id']==job.cohort_id
        assert receipt['frozen_at_ms']==START+H+200
        assert receipt['source_close_ms']==START+H
        assert receipt['source_close_price']==str(job.payload.frame.bars[0].close)
        assert receipt['pair']['target_received_at_ms']==START+H+200
        assert receipt['pair']['target_bid']=='100'
        assert receipt['pair']['comparable'] is not source_unavailable
        assert receipt['pair']['source_received_at_ms']==(None if source_unavailable else START+H+150)
        assert receipt['pair']['synchronous_basis_bps']==(None if source_unavailable else '100.00')
        assert 'pair' not in job.payload.frame.data_metadata
    finally:
        monitor.shutdown()
