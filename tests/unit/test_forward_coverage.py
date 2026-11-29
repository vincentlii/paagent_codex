import json
import sqlite3

import pytest

from pa_agent.operations.forward_coverage import read_forward_coverage


def test_registered_close_denominator_deduplicates_revisions_and_separates_cohorts(tmp_path):
    path = tmp_path/'monitor.sqlite3'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE monitoring_jobs (task_id TEXT, asset_key TEXT, source TEXT, venue TEXT, '
                   'symbol TEXT, timeframe TEXT, cohort_id TEXT, snapshot_hash TEXT, submission_status TEXT, '
                   'completion_status TEXT, analysis_status TEXT, analysis_success INT, task_created_at_ms INT)')
        db.execute('CREATE TABLE monitoring_frozen_tasks (task_id TEXT, payload_json TEXT)')
        for i, cohort, ts, status, success in [(1,'a',1800000000000.0,'completed',1),
            (2,'a',1800000000000,'failed',0), (3,'a',1800007200000,'decision_expired',0),
            (4,'b',1800000000000,None,0)]:
            db.execute('INSERT INTO monitoring_jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (str(i),'binance|BTC|1h','binance','BINANCE','BTC','1h',cohort,str(i),'accepted',
                 'completed' if status else None,status,success,i))
            db.execute('INSERT INTO monitoring_frozen_tasks VALUES (?,?)', (str(i), json.dumps(
                {'payload': {'frame': {'bars': [{'ts_open': ts}]}}})))
    before = path.read_bytes()
    report = read_forward_coverage(path)
    a,b = report['groups']
    assert a['task_count'] == 3 and a['observed_source_closes'] == 2
    assert a['success_coverage'] == .5 and a['snapshot_revisions'] == 1
    assert a['elapsed_grid_gap_count'] == 1 and a['latest_task_outcomes']['expired'] == 1
    assert b['success_coverage'] == 0 and b['latest_task_outcomes']['pending'] == 1
    assert report['scope'] == 'registered_tasks_only' and path.read_bytes() == before


def test_missing_or_legacy_frozen_payload_does_not_invent_hourly_coverage(tmp_path):
    assert read_forward_coverage(tmp_path/'missing')['status'] == 'unavailable'


def test_invalid_frozen_bar_clocks_do_not_become_source_closes(tmp_path):
    from pa_agent.operations.forward_ledger import read_tasks

    path = tmp_path / 'monitor.sqlite3'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE monitoring_jobs (task_id TEXT, asset_key TEXT, source TEXT, venue TEXT, '
                   'symbol TEXT, timeframe TEXT, cohort_id TEXT, task_created_at_ms INT)')
        db.execute('CREATE TABLE monitoring_frozen_tasks (task_id TEXT, payload_json TEXT)')
        clocks = [1800000000000.5, '1800000000000', True, float(2**53), -1.0, None]
        payloads = [json.dumps({'payload': {'frame': {'bars': [{'ts_open': ts}]}}}) for ts in clocks] + ['{']
        for i, payload in enumerate(payloads):
            db.execute('INSERT INTO monitoring_jobs VALUES (?,?,?,?,?,?,?,?)',
                       (str(i), 'BTC', 'binance', 'BINANCE', 'BTC', '1h', 'a', i))
            db.execute('INSERT INTO monitoring_frozen_tasks VALUES (?,?)', (str(i), payload))
        assert all(row['source_open'] is None for row in read_tasks(db, limit=20))
    group, = read_forward_coverage(path)['groups']
    assert group['task_count'] == len(payloads)
    assert group['observed_source_closes'] == 0


@pytest.mark.parametrize('success', [0, 1])
def test_coverage_waits_for_completion_receipt_and_excludes_future_tasks(tmp_path, success):
    from tests.unit.test_forward_slots import BASE, HOUR, job, jobs_db, store_at

    path = tmp_path/'monitor.sqlite3'
    jobs_db(path)
    store_at(path)
    with sqlite3.connect(path) as db:
        db.execute('ALTER TABLE monitoring_jobs ADD COLUMN completed_at_ms INT')
        db.execute('ALTER TABLE monitoring_jobs ADD COLUMN execution_latency_ms REAL')
    completed = BASE+HOUR+500
    job(path,'late-result',1,success=success,completed_at_ms=completed,
        analysis_status='completed' if success else 'unavailable_provider',
        error_type=None if success else 'rate_limited',queue_latency_ms=80,execution_latency_ms=200)
    job(path,'future-task',2,completed_at_ms=BASE+2*HOUR+500)
    before = path.read_bytes()
    early = read_forward_coverage(path,now_ms=completed-1,limit=1)
    row = early['groups'][0]
    assert row['task_count'] == 1 and early['truncated'] is False
    assert row['successful_source_closes'] == row['scheduled_successful_closes'] == 0
    assert row['latest_task_outcomes'] == {'pending': 1}
    assert row['failure_classes']['rate_limited'] == 0
    assert row['queue_latency_p50_ms'] is None
    assert row['execution_latency_p50_ms'] is None
    assert row['future_completion_count'] == 1
    actual = read_forward_coverage(path,now_ms=completed,limit=1)['groups'][0]
    assert actual['successful_source_closes'] == actual['scheduled_successful_closes'] == success
    assert actual['failure_classes']['rate_limited'] == 1-success
    assert actual['queue_latency_p50_ms'] == 80
    assert actual['execution_latency_p50_ms'] == actual['execution_latency_p90_ms'] == 200
    assert actual['future_completion_count'] == 0
    assert path.read_bytes() == before


@pytest.mark.parametrize('stamp', [None, True, 'missing', 1.5])
def test_missing_or_invalid_completion_clock_is_not_success(tmp_path, stamp):
    from tests.unit.test_forward_slots import BASE, HOUR, job, jobs_db, store_at

    path = tmp_path/'monitor.sqlite3'
    jobs_db(path)
    store_at(path)
    with sqlite3.connect(path) as db:
        db.execute('ALTER TABLE monitoring_jobs ADD COLUMN completed_at_ms')
    job(path,'unknown-clock',1,completed_at_ms=stamp)
    row = read_forward_coverage(path,now_ms=BASE+HOUR+1000)['groups'][0]
    assert row['successful_source_closes'] == row['scheduled_successful_closes'] == 0
    assert row['unknown_completion_time_count'] == 1


def test_same_task_retry_does_not_erase_first_terminal_result(tmp_path, monkeypatch):
    from pa_agent.ai.provider_failures import ModelCallFailure, ProviderFailure
    from pa_agent.monitoring import audit
    from pa_agent.monitoring.analysis_runner import AnalysisRunResult
    from pa_agent.monitoring.scheduler import JobCompletion, SubmissionResult
    from pa_agent.operations.forward_report import public_forward_summary
    from pa_agent.orchestrator.two_stage import TwoStageOrchestrator, _build_empty_record
    from tests.unit.test_monitoring_recovery import _task

    task = _task()
    first = max(task.created_at_ms, task.payload.frame.bars[0].ts_open + 3_600_000) + 100
    clock = [first - 1]
    monkeypatch.setattr(audit.time, "time", lambda: (clock[0] + 0.125) / 1000)
    path = tmp_path / "monitor.sqlite3"
    store = audit.SchedulerAuditStore(path, require_frozen_payload=True)
    accepted = SubmissionResult("accepted", task.task_id, task.asset_key)
    assert store.record_submission(task, accepted)
    assert store.mark_started(task.task_id)
    record = _build_empty_record(task.payload.frame, None, monitoring_task_id=task.task_id)
    record.exception = TwoStageOrchestrator._provider_failure_payload(
        ModelCallFailure(ProviderFailure("connection", "transient", retryable=True)), stage="stage1"
    )
    failure = AnalysisRunResult(record, "unavailable_provider", False, True, True, True)
    clock[0] = first
    assert store.record_completion(JobCompletion(task=task, status="completed", result=failure))
    assert store.record_submission(task, accepted)
    assert store.mark_started(task.task_id)
    clock[0] = first + 500
    success = AnalysisRunResult(None, "completed", True, False, True, True)
    assert store.record_completion(JobCompletion(task=task, status="completed", result=success))
    assert audit.SchedulerAuditStore(path, require_frozen_payload=True).was_successful(task.task_id)

    intermediate = read_forward_coverage(path, now_ms=first)["groups"][0]
    after = read_forward_coverage(path, now_ms=clock[0])["groups"][0]
    assert intermediate["failure_reasons"] == after["failure_reasons"] == {"network_connection": 1}
    assert intermediate["same_task_retry_success_closes"] == 0
    assert after["same_task_retry_success_closes"] == 1
    assert after["latest_task_outcomes"] == {"successful": 1}
    assert after["later_revision_success_closes"] == 0
    assert intermediate["latest_task_outcomes"] == {"failed": 1}
    assert intermediate["successful_source_closes"] == 0
    assert after["successful_source_closes"] == 1
    assert after["first_accepted_terminal_outcomes"] == {"failed": 1}
    summary = public_forward_summary({"coverage": {"groups": [after]}})["coverage_groups"][0]
    assert summary["first_accepted_terminal_outcomes"] == {"failed": 1}
    assert summary["same_task_retry_success_closes"] == 1


def test_legacy_completion_is_not_backfilled_as_first_after_retry(tmp_path, monkeypatch):
    from pa_agent.monitoring import audit
    from pa_agent.monitoring.scheduler import JobCompletion, SubmissionResult
    from tests.unit.test_monitoring_recovery import _task

    task = _task()
    now = max(task.created_at_ms, task.payload.frame.bars[0].ts_open + 3_600_000) + 100
    monkeypatch.setattr(audit.time, "time", lambda: (now + 0.125) / 1000)
    path = tmp_path / "monitor.sqlite3"
    store = audit.SchedulerAuditStore(path, require_frozen_payload=True)
    accepted = SubmissionResult("accepted", task.task_id, task.asset_key)
    assert store.record_submission(task, accepted)
    assert store.record_completion(JobCompletion(task=task, status="failed"))
    with sqlite3.connect(path) as db:
        db.execute("DROP TABLE monitoring_first_completions")

    store = audit.SchedulerAuditStore(path, require_frozen_payload=True)
    assert store.record_submission(task, accepted)
    assert store.record_completion(JobCompletion(task=task, status="completed"))
    group = read_forward_coverage(path, now_ms=now)["groups"][0]
    assert group["legacy_first_completion_count"] == 1
    assert group["same_task_retry_success_closes"] == 0
    assert group["first_accepted_terminal_outcomes"] == {}
    assert group["successful_source_closes"] == 1
