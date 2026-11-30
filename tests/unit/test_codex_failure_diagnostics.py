"""Offline failures through the real CLI, spool and Host diagnostic consumers."""

import json
import sqlite3
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from pa_agent.agent_runtime.codex_worker import (
    CodexCliConfig,
    CodexCliWorker,
    CodexWorkerOutputError,
    CodexWorkerRateLimited,
    safe_worker_diagnostic,
)
from pa_agent.agent_runtime.frozen_job import FrozenAgentJobStore
from pa_agent.agent_runtime.spool_worker import (
    CodexSpoolClient,
    CodexSpoolConfig,
    CodexSpoolService,
)
from pa_agent.ai.codex_analysis_backend import (
    CodexAnalysisRoleBackend,
    CodexCircuitBreaker,
    FullChainFallbackRequired,
)
from pa_agent.ai.provider_failures import ModelCallFailure, ProviderFailure
from pa_agent.monitoring.analysis_runner import AnalysisRunResult
from pa_agent.monitoring.audit import SchedulerAuditStore
from pa_agent.monitoring.scheduler import JobCompletion, SubmissionResult
from pa_agent.operations.forward_coverage import read_forward_coverage
from pa_agent.operations.forward_report import public_forward_summary, read_forward_report
from pa_agent.operations.projection import read_recent_runs
from pa_agent.orchestrator.two_stage import TwoStageOrchestrator, _build_empty_record
from pa_agent.records.audit_store import AnalysisAuditStore
from tests.unit.test_codex_analysis_backend import _request
from tests.unit.test_frozen_agent_job import _job
from tests.unit.test_monitoring_recovery import _task


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        ({"status_code": 402}, "quota_exhausted"),
        ({"status_code": 429, "code": "insufficient_quota"}, "quota_exhausted"),
        ({"message": "You've hit your usage limit"}, "quota_exhausted"),
        ({"status_code": 429}, "rate_limit_unspecified"),
        ({"status_code": 429, "code": "rate_limit_exceeded"}, "transient_rate_limit"),
        ({"message": "Rate limit reached for requests per minute"}, "transient_rate_limit"),
    ],
)
def test_cli_failure_keeps_rate_limit_policy_and_safe_subreason(tmp_path, error, reason):
    published = FrozenAgentJobStore(tmp_path / "jobs").publish(_job())

    def process(command, **kwargs):
        return subprocess.CompletedProcess(
            command,
            1,
            stdout=json.dumps({"type": "turn.failed", "error": error}),
            stderr="PRIVATE https://secret.example/?token=SECRET authentication",
        )

    worker = CodexCliWorker(
        CodexCliConfig(
            codex_home=tmp_path / "home",
            runtime_root=tmp_path / "runtime",
            outbox_root=tmp_path / "outbox",
            model="gpt-5.6-terra",
            reasoning_effort="high",
        ),
        process_runner=process,
    )
    with pytest.raises(CodexWorkerRateLimited) as caught:
        worker.run(published)
    assert caught.value.diagnostic["category"] == "rate_limited"
    assert caught.value.diagnostic.get("rate_limit_reason") == reason
    assert "SECRET" not in str(caught.value)
    for path in tmp_path.rglob("*.json"):
        assert "SECRET" not in path.read_text(encoding="utf-8")


def _spooled_failure(
    tmp_path,
    error,
    *,
    circuit=None,
    fallback=False,
    stderr="PRIVATE https://secret.example/?token=SECRET authentication",
    cycle_wall_seconds=3,
    process_timeout=False,
    worker_reply=True,
):
    runtime = {"model": "gpt-5.6-terra", "reasoning_effort": "high"}
    published = FrozenAgentJobStore(tmp_path / "jobs").publish(_job(runtime_identity=runtime))

    def process(command, **kwargs):
        if process_timeout:
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])
        return subprocess.CompletedProcess(
            command,
            1,
            stdout=json.dumps({"type": "turn.failed", "error": error}) if error is not None else "",
            stderr=stderr,
        )

    worker = CodexCliWorker(
        CodexCliConfig(
            codex_home=tmp_path / "home",
            runtime_root=tmp_path / "runtime",
            outbox_root=tmp_path / "outbox",
            **runtime,
        ),
        process_runner=process,
    )
    spool = CodexSpoolConfig(
        job_root=tmp_path / "jobs",
        inbox_root=tmp_path / "inbox",
        result_root=tmp_path / "results",
        poll_seconds=0.01,
        response_grace_seconds=1,
    )
    service = CodexSpoolService(
        spool=spool, worker=worker, max_workers=1, runtime_identity_provider=lambda: runtime
    )
    backend = CodexAnalysisRoleBackend(
        worker=CodexSpoolClient(spool),
        publish_job=lambda *args: published,
        runtime_identity=runtime,
        cycle_wall_seconds=cycle_wall_seconds,
        circuit_breaker=circuit,
        request_full_chain_fallback=fallback,
    )
    callbacks = []
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(
            backend.run,
            _request(),
            on_reasoning_token=None,
            on_content_token=None,
            cancel_token=None,
            on_attempt_error=callbacks.append,
        )
        deadline = time.monotonic() + 2
        dispatches = []
        while time.monotonic() < deadline and not dispatches:
            dispatches = list(spool.inbox_root.glob("*.json"))
            time.sleep(0.01)
        assert len(dispatches) == 1
        if worker_reply:
            claimed = dispatches[0].with_suffix(".running")
            dispatches[0].replace(claimed)
            service._execute(claimed)
        with pytest.raises(ModelCallFailure) as caught:
            pending.result(timeout=5)
    assert len(callbacks) == 1
    return caught.value


@pytest.mark.parametrize(("cycle_seconds", "budget_source"), [(3, "cycle"), (900, "role")])
def test_spool_preserves_which_budget_limited_the_process(tmp_path, cycle_seconds, budget_source):
    error = _spooled_failure(
        tmp_path, None, cycle_wall_seconds=cycle_seconds, process_timeout=True,
    )
    diagnostic = error.attempts[-1]["worker_diagnostic"]
    assert diagnostic["phase"] == "process_budget"
    assert diagnostic["category"] == "timeout"
    assert diagnostic["budget_source"] == budget_source


@pytest.mark.parametrize(
    ("error", "reason", "kind", "category"),
    [
        ({"status_code": 402}, "quota_exhausted", "rate_limited", "rate_limited"),
        ({"code": "insufficient_quota"}, "quota_exhausted", "rate_limited", "rate_limited"),
        ({"status_code": 429}, "rate_limit_unspecified", "rate_limited", "rate_limited"),
        (
            {"status_code": 429, "message": "Rate limit reached"},
            "transient_rate_limit",
            "rate_limited",
            "rate_limited",
        ),
        (
            {"message": "PRIVATE https://secret.example/?token=SECRET"},
            None,
            "internal",
            "unknown_execution",
        ),
        (
            {"message": "Connection reset by peer PRIVATE https://secret.example/?token=SECRET"},
            "network_connection",
            "unavailable",
            "unavailable",
        ),
        (
            {"status_code": 503, "message": "Upstream connection reset"},
            None,
            "unavailable",
            "unavailable",
        ),
        (
            {"message": "required mcp server failed to start"},
            None,
            "unavailable",
            "unavailable",
        ),
        (None, None, "timeout", "timeout"),
    ],
)
def test_cli_spool_host_ledgers_coverage_and_public_roundtrip(
    tmp_path, error, reason, kind, category
):
    failure = _spooled_failure(tmp_path, error, worker_reply=kind != "timeout")
    assert failure.failure.kind == kind
    assert failure.failure.retryable is (kind in {"rate_limited", "timeout", "unavailable"})
    diagnostic = failure.attempts[0]["worker_diagnostic"]
    assert diagnostic["category"] == category
    assert (diagnostic.get("rate_limit_reason") or diagnostic.get("unavailable_reason")) == reason

    task = _task()
    record = _build_empty_record(task.payload.frame, None, monitoring_task_id=task.task_id)
    record.exception = TwoStageOrchestrator._provider_failure_payload(failure, stage="stage1")
    record.run_outcome = {"status": "unavailable_provider"}
    analysis = tmp_path / "analysis.sqlite3"
    audit = AnalysisAuditStore(analysis)
    assert audit.record_analysis(record, record_path=tmp_path / "record.json").ok
    run = audit.get_run(record.meta.run_id)
    assert json.loads(run["review_context_json"])["runtime_failure"]["diagnostic"] == diagnostic
    projected = read_recent_runs(analysis)[0]
    assert (projected.get("rate_limit_reason") or projected.get("unavailable_reason")) == reason
    if reason == "network_connection":
        assert projected["failure_label"] == "连接故障"
    if kind == "timeout":
        assert diagnostic == {"schema_version": 1, "phase": "spool_response", "category": "timeout"}
        assert projected["failure_label"] == "等待 Worker 回执超时"
        assert "usage" not in failure.attempts[0]

    monitor = tmp_path / "monitoring.sqlite3"
    scheduler = SchedulerAuditStore(monitor, require_frozen_payload=True)
    assert scheduler.record_submission(
        task, SubmissionResult("accepted", task.task_id, task.asset_key)
    )
    result = AnalysisRunResult(
        record, "unavailable_provider", False, failure.failure.retryable, True, True
    )
    assert scheduler.record_completion(JobCompletion(task=task, status="completed", result=result))
    with sqlite3.connect(monitor) as db:
        saved_diagnostic, saved_message = db.execute(
            "SELECT worker_diagnostic_json,error_message FROM monitoring_jobs"
        ).fetchone()
    assert json.loads(saved_diagnostic) == diagnostic
    assert "SECRET" not in saved_message
    now = task.payload.frame.bars[0].ts_open + 3_600_000
    coverage = read_forward_coverage(monitor, now_ms=now)
    group = coverage["groups"][0]
    assert group["failure_classes"] == {
        "rate_limited": int(kind == "rate_limited"),
        "circuit_open": 0,
        "budget": 0,
        "other": int(kind in {"internal", "timeout", "unavailable"}),
    }
    assert group["failure_reasons"] == {reason or category: 1}
    report = read_forward_report(
        tmp_path / "absent-execution.sqlite3", analysis, monitor, now_ms=now
    )
    public = public_forward_summary(report)
    assert public["coverage_groups"][0]["failure_reasons"] == {reason or category: 1}
    assert group["successful_source_closes"] == 0
    assert "SECRET" not in json.dumps([record.model_dump(mode="json"), coverage, public])
    for path in tmp_path.rglob("*.json"):
        assert "SECRET" not in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("reason", [None, "PRIVATE https://secret.example", [], {}, 429])
def test_diagnostic_white_list_omits_unrecognised_optional_reason(reason):
    legacy = {
        "schema_version": 1,
        "phase": "turn.failed",
        "category": "rate_limited",
        "exit_status": 1,
        "status_code": 429,
    }
    assert (
        safe_worker_diagnostic({**legacy, "rate_limit_reason": reason, "stderr": "SECRET"})
        == legacy
    )
    # No field synthesis from a historical 429; the old projection bytes stay exact.
    assert json.dumps(safe_worker_diagnostic(legacy), separators=(",", ":")) == (
        '{"schema_version":1,"phase":"turn.failed","category":"rate_limited",'
        '"exit_status":1,"status_code":429}'
    )


def test_quota_subreason_cannot_attach_to_unknown_execution():
    legacy = {"schema_version": 1, "phase": "turn.failed", "category": "unknown_execution"}
    assert safe_worker_diagnostic({**legacy, "rate_limit_reason": "quota_exhausted"}) == legacy


@pytest.mark.parametrize("category,phase,status,reason", [
    ("unknown_execution", "turn.failed", None, "network_connection"),
    ("unavailable", "process_start", None, "network_connection"),
    ("unavailable", "turn.failed", 503, "network_connection"),
    ("unavailable", "turn.failed", None, ["network_connection"]),
    ("unavailable", "turn.failed", None, "PRIVATE"),
])
def test_network_subreason_requires_matching_failure_evidence(category, phase, status, reason):
    legacy = {"schema_version": 1, "phase": phase, "category": category}
    if status is not None:
        legacy["status_code"] = status
    assert safe_worker_diagnostic({**legacy, "unavailable_reason": reason}) == legacy


@pytest.mark.parametrize(
    ("kind", "expected"),
    [("connection", "network_connection"), ("authentication", "authentication"),
     ("timeout", "timeout"), ("quota", "quota_exhausted"), ("internal", "internal")],
)
def test_scheduler_reports_typed_provider_failure_without_worker_diagnostic(tmp_path, kind, expected):
    task = _task()
    monitor = tmp_path / "monitoring.sqlite3"
    store = SchedulerAuditStore(monitor, require_frozen_payload=True)
    assert store.record_submission(task, SubmissionResult("accepted", task.task_id, task.asset_key))
    record = _build_empty_record(task.payload.frame, None, monitoring_task_id=task.task_id)
    record.exception = TwoStageOrchestrator._provider_failure_payload(
        ModelCallFailure(ProviderFailure(kind, "PRIVATE: rate limit SECRET")), stage="stage1"
    )
    result = AnalysisRunResult(record, "unavailable_provider", False, False, True, True)
    assert store.record_completion(JobCompletion(task=task, status="completed", result=result))
    with sqlite3.connect(monitor) as db:
        assert "SECRET" not in db.execute("SELECT error_message FROM monitoring_jobs").fetchone()[0]
    now = task.payload.frame.bars[0].ts_open + 3_600_000
    report = read_forward_report(tmp_path / "execution.sqlite3", tmp_path / "analysis.sqlite3",
                                 monitor, now_ms=now)
    public = public_forward_summary(report)["coverage_groups"][0]
    assert public["failure_reasons"] == {expected: 1}
    assert public["failure_classes"]["rate_limited"] == int(kind == "quota")
    assert "SECRET" not in json.dumps(public)


def test_public_report_filters_subreason_keys_and_counts():
    public = public_forward_summary(
        {
            "coverage": {
                "groups": [
                    {
                        "failure_reasons": {
                            "quota_exhausted": 2,
                            "transient_rate_limit": True,
                            "rate_limit_unspecified": -1,
                            "unknown_execution": "SECRET",
                            "PRIVATE": 1,
                        }
                    }
                ]
            }
        }
    )
    assert public["coverage_groups"][0]["failure_reasons"] == {"quota_exhausted": 2}


def test_spool_does_not_trust_free_text_in_diagnosed_error():
    from pa_agent.agent_runtime.spool_worker import _decode_result

    runtime = {"runtime_asset_digest": "a" * 64}
    raw = {
        "schema_version": 1,
        "request_id": "request",
        "job_digest": "digest",
        "acceptance_key": "key",
        "runtime_identity": runtime,
        "status": "error",
        "error_type": "CodexWorkerRateLimited",
        "message": "PRIVATE https://secret.example SECRET",
        "diagnostic": {
            "schema_version": 1,
            "phase": "turn.failed",
            "category": "rate_limited",
            "rate_limit_reason": "quota_exhausted",
            "stderr": "SECRET",
        },
    }
    with pytest.raises(CodexWorkerRateLimited) as caught:
        _decode_result(
            raw,
            request_id="request",
            job_digest="digest",
            acceptance_key="key",
            runtime_identity=runtime,
        )
    assert caught.value.diagnostic["rate_limit_reason"] == "quota_exhausted"
    assert "SECRET" not in str(caught.value)
    for mismatch in (
        {"acceptance_key": "wrong"},
        {"runtime_identity": {}},
        {"job_digest": "wrong"},
    ):
        with pytest.raises(CodexWorkerOutputError):
            _decode_result(
                raw | mismatch,
                request_id="request",
                job_digest="digest",
                acceptance_key="key",
                runtime_identity=runtime,
            )


@pytest.mark.parametrize("fallback", [False, True])
@pytest.mark.parametrize("error", [
    {"status_code": 402}, {"status_code": 429}, {"message": "network is unreachable"},
])
def test_subreason_preserves_existing_circuit_and_fallback_selection(tmp_path, error, fallback):
    circuit = CodexCircuitBreaker(failure_threshold=1, cooldown_seconds=60, clock=lambda: 100)
    failure = _spooled_failure(tmp_path, error, circuit=circuit, fallback=fallback)
    assert isinstance(failure, FullChainFallbackRequired) is fallback
    state = circuit.snapshot()
    assert state["failures"] == 1
    assert state["opened_until"] == 160
    assert state["auth_locked"] is False


def test_legacy_monitoring_rows_keep_report_bytes_and_optional_fields_absent(tmp_path):
    from tests.unit.test_forward_slots import group, job, jobs_db, store_at

    path = tmp_path / "monitor.sqlite3"
    jobs_db(path)
    store_at(path)
    job(path, "old-rate", 1, success=0, error_type="rate_limited")
    before = path.read_bytes()
    legacy = json.dumps(group(path), separators=(",", ":"))
    assert path.read_bytes() == before
    assert "failure_reasons" not in group(path)
    with sqlite3.connect(path) as db:
        db.execute("ALTER TABLE monitoring_jobs ADD COLUMN worker_diagnostic_json TEXT")
    after = path.read_bytes()
    assert json.dumps(group(path), separators=(",", ":")) == legacy
    assert path.read_bytes() == after
    public = public_forward_summary({"coverage": {"groups": [group(path)]}})
    assert "failure_reasons" not in public["coverage_groups"][0]


@pytest.mark.parametrize(
    ("error", "stderr", "kind", "reason"),
    [
        (
            None,
            "HTTP 402 Payment Required https://secret.example/?token=SECRET",
            "rate_limited",
            "quota_exhausted",
        ),
        (None, "insufficient_quota SECRET", "rate_limited", "quota_exhausted"),
        (None, "You've hit your usage limit SECRET", "rate_limited", "quota_exhausted"),
        (None, "unexpected status code: 429 SECRET", "rate_limited", "rate_limit_unspecified"),
        ({"message": "unfamiliar failure"}, "HTTP 402 insufficient_quota SECRET", "internal", None),
        (
            {"status_code": 429, "message": "usage limit reached"},
            "",
            "rate_limited",
            "quota_exhausted",
        ),
        ({"code": "rate_limit_exceeded"}, "", "internal", None),
    ],
)
def test_supported_stderr_and_terminal_error_precedence_use_real_transport(
    tmp_path, error, stderr, kind, reason
):
    failure = _spooled_failure(tmp_path, error, stderr=stderr)
    assert failure.failure.kind == kind
    assert failure.attempts[0]["worker_diagnostic"].get("rate_limit_reason") == reason
    assert "SECRET" not in json.dumps(failure.attempts)
