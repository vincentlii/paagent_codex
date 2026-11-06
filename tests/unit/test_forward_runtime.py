import sqlite3

from pa_agent.monitoring.analysis_runner import IndependentAnalysisHandler
from tests.unit.test_forward_freshness import task


def clone(job, **changes):
    from pa_agent.monitoring.scheduler import AnalysisTask
    return AnalysisTask.create(**(dict(source=job.source,venue=job.venue,symbol=job.symbol,
        timeframe=job.timeframe,snapshot_hash=job.snapshot_hash,cohort_id=job.cohort_id,
        payload=job.payload,created_at_ms=job.created_at_ms)|changes))


def test_last_seconds_do_not_construct_an_expensive_client():
    job=task()
    deadline=job.payload.frame.bars[0].ts_open+7_200_000
    calls=[]
    handler=IndependentAnalysisHandler(lambda job:calls.append(job),now_ms=lambda:deadline-5_000)
    result=handler(job,None)
    assert result.analysis_status=='stale_before_start'
    assert not result.retryable and not result.analysis_success and calls==[]


def test_runtime_estimate_is_last_twenty_successes_bound_to_asset_and_cohort(tmp_path):
    from pa_agent.monitoring.forward_runtime import runtime_estimate
    from pa_agent.monitoring.audit import SchedulerAuditStore
    from pa_agent.monitoring.scheduler import JobCompletion
    from types import SimpleNamespace
    job=task()
    store=SchedulerAuditStore(tmp_path/'scheduler.db')
    for i in range(24):
        item=clone(job,snapshot_hash=f'{i:064x}',created_at_ms=job.created_at_ms+i)
        store.record_completion(JobCompletion(item,'completed',
            result=SimpleNamespace(analysis_status='completed',analysis_success=True),execution_latency_ms=(i+1)*1000))
    estimate=runtime_estimate(store.db_path,job)
    assert estimate['sample_count']==20
    assert estimate['runtime_ms']==22_000
    assert estimate['basis']=='recent_successful_runtime_p90'
    other=runtime_estimate(store.db_path,clone(job,cohort_id='b'*64))
    assert other['sample_count']==0 and other['runtime_ms']==300_000


def test_host_registers_actual_cohort_and_pause_closes_window(tmp_path):
    from tests.unit.test_headless_monitor import _monitor
    job=clone(task(),venue='BINANCE')
    monitor,_,_,_,clock=_monitor(tmp_path)
    try:
        monitor._observe_forward_task(job)
        with sqlite3.connect(monitor._paths.monitoring_audit_db_path) as db:
            row=db.execute('SELECT cohort_id,started_at_ms,closed_at_ms FROM forward_slot_windows').fetchone()
        assert row==(job.cohort_id,clock.wall_ms,None)
        clock.wall_ms+=50_000
        monitor._sync_forward_windows(paused=True)
        with sqlite3.connect(monitor._paths.monitoring_audit_db_path) as db:
            assert db.execute('SELECT closed_at_ms FROM forward_slot_windows').fetchone()[0]==clock.wall_ms
    finally:
        monitor.shutdown()


def test_alerts_unknown_coverage_does_not_imply_success_and_long_circuit_requires_time():
    from pa_agent.operations.forward_alerts import forward_alerts
    now=1_800_000_000_000
    groups=[dict(asset_key='a',cohort_id='c',scheduled_success_coverage=.5,expected_source_closes=24)]
    alerts=forward_alerts(groups,dict(opened_since=(now-3_600_000)/1000,opened_until=(now+1000)/1000),now_ms=now)
    assert {a['code'] for a in alerts}=={'low_scheduled_coverage','long_circuit_open'}
    assert forward_alerts([dict(success_coverage=1)],dict(opened_until=(now+1000)/1000),now_ms=now)==[]


def test_circuit_observed_start_survives_restart_and_clears_on_success(tmp_path):
    from pa_agent.ai.codex_analysis_backend import CodexCircuitBreaker
    clock=[1000.]
    path=tmp_path/'circuit.json'
    breaker=CodexCircuitBreaker(failure_threshold=1,state_path=path,clock=lambda:clock[0])
    breaker.record_availability_failure()
    clock[0]+=100
    breaker.record_availability_failure()
    assert breaker.snapshot()['opened_since']==1000
    restarted=CodexCircuitBreaker(state_path=path,clock=lambda:clock[0])
    assert restarted.snapshot()['opened_since']==1000
    restarted.record_success()
    assert restarted.snapshot()['opened_since'] is None


def test_host_real_preparation_and_retry_uses_runtime_margin_and_keeps_stop_journal(tmp_path):
    from tests.unit.test_headless_monitor import _native_monitor
    from tests.unit.test_trade_execution_context import context
    from pa_agent.monitoring.scheduler import JobCompletion
    from pa_agent.monitoring.analysis_runner import AnalysisRunResult
    class Paper:
        enabled=False

        def trade_execution_context(self,frame):
            close=frame.bars[0].ts_open+3_600_000
            return context(source_close_ms=close,expires_at_ms=close+3_600_000,
                limit_validity_hours=1,frozen_at_ms=close+100,fee_schedule=None,
                commission_gate='net_rr_v1',min_net_rr='1').model_dump(mode='json')
    monitor,_,_,service,clock=_native_monitor(tmp_path,paper_execution=Paper())
    clock.wall_ms=1_800_000_000_100+3_600_000
    try:
        assert monitor.poll_once().accepted==1
        job=service.submitted[0]
        with sqlite3.connect(monitor._paths.monitoring_audit_db_path) as db:
            assert db.execute('SELECT cohort_id FROM forward_slot_windows').fetchone()[0]==job.cohort_id
        monitor._sync_forward_windows(paused=True)
        clock.wall_ms+=100
        monitor._sync_forward_windows(paused=False)
        with sqlite3.connect(monitor._paths.monitoring_audit_db_path) as db:
            assert db.execute('SELECT COUNT(*) FROM forward_slot_windows WHERE closed_at_ms IS NULL').fetchone()[0]==1
        clock.wall_ms=job.payload.frame.bars[0].ts_open+7_200_000-5_000
        failure=AnalysisRunResult(None,'unavailable_provider',False,True,False,True)
        monitor.handle_completion(JobCompletion(job,'completed',result=failure))
        assert monitor._states[0].last_analysis_status=='stale_before_retry'
        assert monitor._states[0].next_retry_at==float('inf')
        with sqlite3.connect(monitor._paths.monitoring_audit_db_path) as db:
            assert db.execute('SELECT status,basis FROM forward_runtime_decisions').fetchone()==(
                'stale_before_retry','configured_cold_start_budget')
    finally:
        monitor.shutdown()


def test_source_failure_category_is_persisted_without_exception_text(tmp_path):
    from pa_agent.monitoring.forward_runtime import record_source_failure
    job=task()
    path=tmp_path/'observations.db'
    record_source_failure(path,job,at_ms=1000,error=RuntimeError('429 private-token'))
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT category FROM forward_source_failures').fetchone()[0]=='rate_limited'
        assert 'private-token' not in str(db.execute('SELECT * FROM forward_source_failures').fetchall())


def test_restarted_host_closes_previously_active_but_disabled_scope(tmp_path):
    from pa_agent.monitoring.forward_slots import ForwardSlotStore
    from tests.unit.test_headless_monitor import _monitor
    job=clone(task(),venue='BINANCE')
    monitor,_,_,_,clock=_monitor(tmp_path)
    store=ForwardSlotStore(monitor._paths.monitoring_audit_db_path)
    store.set_active(asset_key=job.asset_key,cohort_id=job.cohort_id,source=job.source,venue=job.venue,
        symbol=job.symbol,timeframe=job.timeframe,at_ms=clock.wall_ms-100)
    try:
        monitor._sync_forward_windows(paused=False)
        with sqlite3.connect(monitor._paths.monitoring_audit_db_path) as db:
            assert db.execute('SELECT closed_at_ms,close_reason FROM forward_slot_windows').fetchone()==(
                clock.wall_ms,'disabled')
    finally:
        monitor.shutdown()
