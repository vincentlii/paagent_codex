import json
import sqlite3

from pa_agent.ai.analysis_metrics import metric
from pa_agent.monitoring import audit
from pa_agent.monitoring.analysis_runner import AnalysisRunResult
from pa_agent.monitoring.scheduler import JobCompletion, SubmissionResult
from pa_agent.orchestrator.two_stage import _build_empty_record
from tests.unit.test_monitoring_recovery import _task


def test_attempt_audit_retains_all_completions_across_same_task_retries(tmp_path, monkeypatch):
    task = _task()
    clock = [max(task.created_at_ms, task.payload.frame.bars[0].ts_open + 3_600_000) + 500]
    monkeypatch.setattr(audit.time, "time", lambda: (clock[0] + 0.125) / 1000)
    path = tmp_path / "monitoring.sqlite3"
    store = audit.SchedulerAuditStore(path, require_frozen_payload=True)
    accepted = SubmissionResult("accepted", task.task_id, task.asset_key)
    ids = []
    for index, success in enumerate((False, False, True)):
        assert store.record_submission(task, accepted)
        assert store.mark_started(task.task_id)
        clock[0] += 500
        record = _build_empty_record(task.payload.frame, None, monitoring_task_id=task.task_id)
        ids.append(record.meta.run_id)
        record.call_attempts = [{
            "stage": "stage1",
            "model_call_started": True,
            "response": "private model output",
            "metrics": {
                "protocol_version": "analysis_metrics_v1",
                "prior_attempt_usage_known": index != 1,
                "values": {
                    "total_tokens": metric(100 if index != 1 else None, "tokens", "provider_usage"),
                    "backend_wall_ms": metric(200 + index, "milliseconds", "host_monotonic"),
                },
            },
        }]
        result = AnalysisRunResult(record, "completed" if success else "unavailable_provider",
                                   success, not success, True, True)
        completion = JobCompletion(task=task, status="completed", result=result,
                                   queue_latency_ms=30.0, execution_latency_ms=250.0 + index)
        assert store.record_completion(completion)
    with sqlite3.connect(path) as connection:
        rows = connection.execute(
            "SELECT run_id, analysis_success, completed_at_ms, queue_latency_ms, execution_latency_ms, "
            "role_metrics_json FROM monitoring_attempt_completions WHERE task_id=? ORDER BY attempt_id",
            (task.task_id,),
        ).fetchall()
    assert [row[0] for row in rows] == ids
    assert [row[1] for row in rows] == [0, 0, 1]
    assert [row[2] for row in rows] == [clock[0] - 1000, clock[0] - 500, clock[0]]
    assert [row[3:5] for row in rows] == [(30.0, 250.0), (30.0, 251.0), (30.0, 252.0)]
    roles = [json.loads(row[5])[0] for row in rows]
    assert [item["stage"] for item in roles] == ["stage1"] * 3
    assert [item["values"]["total_tokens"] for item in roles] == [100, None, 100]
    assert [item["prior_attempt_usage_known"] for item in roles] == [True, False, True]
    assert all("private" not in row[5] for row in rows)


def test_attempt_audit_does_not_backfill_legacy_or_duplicate_a_callback(tmp_path):
    task = _task()
    path = tmp_path / "monitoring.sqlite3"
    store = audit.SchedulerAuditStore(path, require_frozen_payload=True)
    accepted = SubmissionResult("accepted", task.task_id, task.asset_key)
    completion = JobCompletion(task=task, status="failed")
    assert store.record_submission(task, accepted)
    assert store.record_completion(completion)
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TABLE monitoring_attempt_completions")

    store = audit.SchedulerAuditStore(path, require_frozen_payload=True)
    assert store.record_submission(task, accepted)
    assert store.record_completion(completion)
    assert store.record_completion(completion)
    with sqlite3.connect(path) as connection:
        assert connection.execute(
            "SELECT submission_count, run_id, role_metrics_json FROM monitoring_attempt_completions"
        ).fetchall() == [(2, None, None)]
