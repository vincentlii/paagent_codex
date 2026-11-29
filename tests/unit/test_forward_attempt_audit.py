import json
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from pa_agent.ai.analysis_metrics import metric
from pa_agent.monitoring import audit
from pa_agent.monitoring.analysis_runner import AnalysisRunResult
from pa_agent.monitoring.forward_slots import ForwardSlotStore
from pa_agent.monitoring.frozen_task_codec import encode_task
from pa_agent.monitoring.scheduler import JobCompletion, SubmissionResult
from pa_agent.operations import forward_freeze
from pa_agent.operations.forward_candidate import candidate_definition
from pa_agent.operations.forward_freeze import ForwardFreezeStore
from pa_agent.operations.forward_performance import LATENCY_LIMITS_MS, _full_chains
from pa_agent.operations.forward_report import read_forward_report
from pa_agent.orchestrator.two_stage import _build_empty_record
from tests.unit import test_forward_freeze as freeze_fixtures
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


@pytest.mark.parametrize(("first_origin", "retry_origin"), [
    ("scheduled", "scheduled"), ("manual", "manual"), (None, None), ("scheduled", "manual"),
])
@pytest.mark.parametrize("bar_open_type", [int, float], ids=["integer-open", "exchange-float-open"])
def test_formal_performance_uses_natural_samples_and_includes_all_retry_costs(
    tmp_path, monkeypatch, first_origin, retry_origin, bar_open_type,
):
    profile = candidate_definition()["runtime_control"]["analysis_profile"]
    profile["symbols"] = [profile["symbol"]]
    task = freeze_fixtures.task(p=profile)
    definition = freeze_fixtures.definition(forward_freeze, [task], profile=profile)
    freeze = ForwardFreezeStore(tmp_path / "freeze.sqlite3")
    freeze.register(definition)
    start = definition["recorded_at_ms"]
    freeze.start(definition["freeze_id"], at_ms=start)
    close = (start // 3_600_000 + 1) * 3_600_000
    monkeypatch.setattr(freeze_fixtures, "NOW", close)
    bar_open = bar_open_type(close - 3_600_000)
    task = freeze_fixtures.task(p=profile, created_at_ms=close + 10, bar_open=bar_open)
    assert task.cohort_id == definition["assets"][0]["cohort_id"]
    path = tmp_path / "monitoring.sqlite3"
    store = audit.SchedulerAuditStore(path, require_frozen_payload=True)
    accepted = SubmissionResult("accepted", task.task_id, task.asset_key)
    clock = [close + 10]
    monkeypatch.setattr(audit.time, "time", lambda: (clock[0] + 0.125) / 1000)
    for success in (False, True):
        submitted = replace(task, admission_origin=retry_origin if success else first_origin)
        assert store.record_submission(submitted, accepted)
        if not success:
            restored = store.load_task(task.task_id)
            assert encode_task(restored) == encode_task(submitted)
            assert store.record_submission(restored, accepted, resume_unstarted=True)
        assert store.mark_started(task.task_id)
        clock[0] += 100
        record = _build_empty_record(task.payload.frame, None, monitoring_task_id=task.task_id)
        stages = ("stage1", "vpa_evidence", "stage2")
        record.call_attempts = [{
            "stage": stage,
            "model_call_started": True,
            "metrics": {"protocol_version": "analysis_metrics_v1",
                "prior_attempt_usage_known": success,
                "values": {
                    "total_tokens": metric(1000 if success else None if stage == "stage2" else 150,
                                           "tokens", "provider_usage"),
                    "backend_wall_ms": metric(50, "milliseconds", "host_monotonic"),
                    "mcp_baseline_receipts": metric(1 if stage == "stage2" else None, "count", "host_mcp_audit"),
                }},
        } for stage in stages]
        result = AnalysisRunResult(record, "completed" if success else "unavailable_provider",
                                   success, not success, True, True)
        assert store.record_completion(JobCompletion(task=task, status="completed", result=result,
                                                      queue_latency_ms=7, execution_latency_ms=95))
    legacy = freeze_fixtures.task(created_at_ms=close + 10, bar_open=bar_open)
    assert legacy.cohort_id != task.cohort_id
    assert legacy.asset_key == task.asset_key
    assert store.record_submission(legacy, SubmissionResult("accepted", legacy.task_id, legacy.asset_key))
    assert store.mark_started(legacy.task_id)
    record = _build_empty_record(legacy.payload.frame, None, monitoring_task_id=legacy.task_id)
    record.exception = {"type": "provider_error", "failure_kind": "quota", "stage": "stage2"}
    record.call_attempts = [{
        "stage": "stage1", "model_call_started": True,
        "metrics": {"protocol_version": "analysis_metrics_v1", "prior_attempt_usage_known": True,
                    "values": {"total_tokens": metric(700, "tokens", "provider_usage")}},
    }]
    result = AnalysisRunResult(record, "incomplete", False, False, True, True)
    assert store.record_completion(JobCompletion(task=legacy, status="completed", result=result,
                                                  queue_latency_ms=19, execution_latency_ms=130))

    def performance(now_ms):
        report = read_forward_report(
            tmp_path / "no-execution.sqlite3", tmp_path / "no-analysis.sqlite3", path,
            now_ms=now_ms, freeze_db=freeze.path, performance_freeze_id=definition["freeze_id"],
        )
        return report["performance"]

    early = performance(close + 110)
    assert early["all_attempts"]["count"] == 1
    assert early["window_attempts"]["summary"]["count"] == 1
    assert early["other_cohort_attempts"] == []
    assert early["successful_full_chains"]["count"] == 0
    report = performance(clock[0])
    assert report["all_attempts"]["count"] == 2
    assert report["all_attempts"]["provider_tokens"]["total_tokens"]["known_sum"] == 3300
    assert report["all_attempts"]["provider_tokens"]["total_tokens"]["total"] is None
    assert report["failed_attempts"]["count"] == 1
    assert report["roles"]["stage1"]["model_started_count"] == 2
    assert report["roles"]["vpa_evidence"]["model_started_count"] == 2
    natural_success = retry_origin == "scheduled"
    assert report["successful_full_chains"]["count"] == int(natural_success)
    assert report["successful_full_chains"]["total_tokens"]["p95"] == (3000 if natural_success else None)
    assert report["successful_full_chains"]["execution_latency_ms"]["p95"] == (95 if natural_success else None)
    assert report["attempt_origins"] == (
        {(first_origin or "unknown"): 2} if first_origin == retry_origin else {"manual": 1, "scheduled": 1}
    )
    assert [attempt["admission_origin"] for attempt in report["attempts"]] == [
        retry_origin or "unknown", first_origin or "unknown",
    ]
    failed, = [attempt for attempt in report["attempts"] if not attempt["analysis_success"]]
    assert failed["roles"][-1]["values"]["mcp_baseline_receipts"] == 1
    assert failed["roles"][-1]["values"]["total_tokens"] is None
    assert report["successful_full_chains"]["status"] == "insufficient_samples"
    assert report["journal_complete"] is True
    window = report["window_attempts"]
    assert window["summary"]["count"] == 3
    assert window["summary"]["provider_tokens"]["total_tokens"]["known_sum"] == 4000
    assert window["summary"]["provider_tokens"]["total_tokens"]["total"] is None
    assert window["failed_reasons"]["quota_exhausted"] == 1
    assert window["journal_complete"] is True
    alternate, = report["other_cohort_attempts"]
    assert alternate["cohort_id"] == legacy.cohort_id
    assert alternate["runtime_failure_reason"] == "quota_exhausted"
    assert alternate["execution_latency_ms"] == 130
    assert "quota_exhausted" not in report["failed_reasons"]
    assert report["coverage"]["coverage_window"]["start_exclusive_ms"] == start

    end = clock[0]
    freeze.end(definition["freeze_id"], at_ms=end, reason="window_complete")
    assets = definition["assets"][0]
    identity = {key: assets[key] for key in ("asset_key", "cohort_id", "source", "venue", "symbol", "timeframe")}
    slots = ForwardSlotStore(path)
    slots.set_active(**identity, at_ms=start)
    clock[0] += 3_600_000
    slots.set_active(**identity, at_ms=clock[0])
    assert slots.close_active(at_ms=clock[0] + 1, reason="paused") == 1

    report = performance(clock[0] + 1)
    coverage = report["coverage"]
    assert coverage["coverage_window"]["end_inclusive_ms"] == end
    group, = coverage["groups"]
    assert group["scheduled_coverage_status"] == "known"
    assert group["expected_source_closes"] == group["scheduled_successful_closes"] == 1
    assert group["scheduled_success_coverage"] == 1.0
    group, = performance(clock[0])["coverage"]["groups"]
    assert group["scheduled_coverage_status"] == "clock_regressed"

    with sqlite3.connect(path) as connection:
        connection.execute("DELETE FROM monitoring_attempt_completions WHERE task_id=?", (legacy.task_id,))
    missing_alternate = performance(clock[0])
    assert missing_alternate["journal_complete"] is True
    assert missing_alternate["successful_full_chains"]["count"] == int(natural_success)
    assert missing_alternate["window_attempts"]["journal_complete"] is False
    assert missing_alternate["window_attempts"]["missing_terminal_receipt_count"] == 1

    with sqlite3.connect(path) as connection:
        connection.execute("DELETE FROM monitoring_attempt_completions WHERE analysis_success=0")
    incomplete = performance(clock[0])
    assert incomplete["journal_complete"] is False
    assert incomplete["missing_terminal_receipt_count"] == 1
    assert incomplete["all_attempts"]["provider_tokens"]["total_tokens"]["total"] is None


def test_performance_exposes_eligibility_moved_to_another_cohort(tmp_path):
    profile = candidate_definition()["runtime_control"]["analysis_profile"]
    profile["symbols"] = [profile["symbol"]]
    task = freeze_fixtures.task(p=profile)
    definition = freeze_fixtures.definition(forward_freeze, [task], profile=profile)
    registry = ForwardFreezeStore(tmp_path / "freeze.sqlite3")
    registry.register(definition)
    start = definition["recorded_at_ms"]
    registry.start(definition["freeze_id"], at_ms=start)
    close = (start // 3_600_000 + 1) * 3_600_000

    path = tmp_path / "monitoring.sqlite3"
    audit.SchedulerAuditStore(path)
    slots = ForwardSlotStore(path)
    identity = dict(asset_key=task.asset_key, source=task.source, venue=task.venue,
                    symbol=task.symbol, timeframe=task.timeframe)
    slots.set_active(**identity, cohort_id=task.cohort_id, at_ms=start)
    alternate = "b" * 64
    slots.set_active(**identity, cohort_id=alternate, at_ms=close + 1)
    slots.set_active(**identity, cohort_id=task.cohort_id, at_ms=close + 7_200_000)
    # A different asset cannot count against this one-symbol registration.
    slots.set_active(asset_key="binance_usdm|BINANCE|ETHUSDT|1h", cohort_id=alternate,
                     source=task.source, venue=task.venue, symbol="ETHUSDT", timeframe=task.timeframe,
                     at_ms=start)
    end = close + 7_200_000
    result = read_forward_report(
        tmp_path / "no-execution.sqlite3", tmp_path / "no-analysis.sqlite3", path,
        now_ms=end, freeze_db=registry.path, performance_freeze_id=definition["freeze_id"],
    )["performance"]

    selected, = result["coverage"]["groups"]
    assert (selected["cohort_id"], selected["expected_source_closes"]) == (task.cohort_id, 1)
    other, = result["coverage"]["other_cohort_groups"]
    assert other["asset_key"] == selected["asset_key"]
    assert other["cohort_id"] == alternate
    assert other["expected_source_closes"] == 2
    assert result["successful_full_chains"]["count"] == result["all_attempts"]["count"] == 0


@pytest.mark.parametrize(("latency", "tokens", "status"), [
    (210_000, 170_000, "thresholds_met_in_observed_window"),
    (210_000, 338_370, "thresholds_met_in_observed_window"),
    (210_000, None, "thresholds_met_in_observed_window"),
    (None, 170_000, "incomplete_measurements"),
    (310_000, 170_000, "thresholds_exceeded"),
])
def test_performance_thresholds_measure_latency_and_report_token_usage(latency, tokens, status):
    from pa_agent.quality.contract import load_quality_contract

    contract = load_quality_contract(Path(__file__).resolve().parents[2] / "config" / "quality_contract.toml")
    assert LATENCY_LIMITS_MS == (contract.performance["max_run_p50_latency_ms"],
                                contract.performance["max_run_p95_latency_ms"])
    attempts = [{"execution_latency_ms": latency, "roles": [{
        "model_call_started": True,
        "prior_attempt_usage_known": True,
        "values": {"total_tokens": tokens},
    }]} for _ in range(20)]
    report = _full_chains(attempts, journal_complete=True)
    assert report["status"] == status
    assert report["total_tokens"]["p95"] == tokens
    assert report["total_tokens"]["unknown_count"] == (20 if tokens is None else 0)
    assert _full_chains(attempts, journal_complete=False)["status"] == "incomplete_measurements"
