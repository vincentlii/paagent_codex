"""Explicit research batches bound cost, identity and starts without issuing orders."""

from dataclasses import asdict
from pathlib import Path

import pytest

from pa_agent.ict_bot.managed_wake import ManagedWakePolicy
from pa_agent.ict_bot.research_budget import ResearchHistory
from tests.unit.test_ict_managed_wake import managed
from tests.unit.test_ict_wake import OPEN, SESSION, observation


def history():
    return ResearchHistory.from_bytes(
        (
            Path(__file__).resolve().parents[2] / "ict_bot/application/research_history.json"
        ).read_bytes()
    )


def batch(tmp_path, *, approved=True):
    from pa_agent.ict_bot.research_batch import ResearchBatch, state_identity
    from pa_agent.ict_bot.research_budget import HISTORY_SHA256
    from pa_agent.ict_bot.study import runtime_digest

    return ResearchBatch.from_dict(
        {
            "schema_version": "ict_research_batch_v1",
            "batch_id": "test-local-paper",
            "approved_for_execution": approved,
            "state_root_sha256": state_identity(tmp_path),
            "runtime_sha256": runtime_digest(),
            "knowledge_manifest_sha256": "9cd7c01f315413b0071a03bd1ddc2e52064e4ddafd49c4e0f919bf4dbd5049db",
            "catalog_sha256": "7110a2224a5ab6fccc67ef1585c5e7dd014d8038d3f7c805edb77462b79fc005",
            "history_sha256": HISTORY_SHA256,
            "data_profile": "ict_structured_market_v1",
            "model": "gpt-6-luna",
            "reasoning_effort": "xhigh",
            "execution_route": "local_paper_v1",
            "knowledge_delivery": "curated_knowledge_research_v1",
            "evidence_transport": "direct_mcp_batches_v1",
            "starts_ms": OPEN,
            "ends_ms": SESSION.close_ms,
            "max_new_tasks": 3,
            "max_new_opportunity_tasks": 1,
            "max_reported_tokens_per_task": 100000,
            "max_model_seconds": 120,
            "slow_end_to_end_ms": 90000,
            "slow_task_limit": 2,
            "wake_policy": asdict(ManagedWakePolicy()),
        }
    )


def test_batch_requires_explicit_approval_and_same_state_and_code(tmp_path):
    p = batch(tmp_path, approved=False)
    with pytest.raises(ValueError, match="approved"):
        p.check(state_root=tmp_path, require_approved=True)
    batch(tmp_path).check(state_root=tmp_path, require_approved=True)
    with pytest.raises(ValueError, match="state"):
        batch(tmp_path).check(state_root=tmp_path / "new-root", require_approved=True)


def test_batch_caps_new_opportunities_and_survives_scope_change(tmp_path):
    s = managed(tmp_path)
    s.install_history(history())
    s.register_batch(batch(tmp_path))
    first = s.observe(SESSION, observation())
    assert s.job(first.job_id)["scheduling_context"]["batch_id"] == "test-local-paper"
    result = {
        "response": {"status": "completed"},
        "metrics": {
            "usage": {"total_tokens": 5000},
            "usage_tail_unknown": False,
            "end_to_end_ms": 10000,
        },
    }
    s.finish(
        first.job_id, "completed", finished_at_ms=observation().observed_at_ms + 1000, result=result
    )
    other = managed(tmp_path, scope="new-code")
    assert other.observe(SESSION, observation(10)).status == "batch_opportunity_budget_exhausted"
    assert (
        other.observe(
            SESSION, observation(15), frozen_context={"execution_state_status": "open"}
        ).status
        == "ready"
    )


def test_technical_failure_stops_new_calls_but_never_changes_old_receipt(tmp_path):
    s = managed(tmp_path)
    s.install_history(history())
    s.register_batch(batch(tmp_path))
    first = s.observe(SESSION, observation())
    s.finish(
        first.job_id,
        "failed",
        finished_at_ms=observation().observed_at_ms + 1000,
        result={"response": {"failure": "model_timeout"}},
    )
    original = s.job(first.job_id)
    new = managed(tmp_path, scope="changed-scope")
    assert (
        new.observe(
            SESSION, observation(10), frozen_context={"execution_state_status": "open"}
        ).status
        == "batch_stopped"
    )
    assert s.job(first.job_id) == original


@pytest.mark.parametrize(
    "metrics,reason",
    [
        (
            {"usage": {"total_tokens": 100001}, "usage_tail_unknown": False, "end_to_end_ms": 1000},
            "reported_token_limit",
        ),
        (
            {"usage": {"total_tokens": 10}, "usage_tail_unknown": True, "end_to_end_ms": 1000},
            "unmeasured_usage_stop",
        ),
        (
            {"usage": {"total_tokens": 10}, "usage_tail_unknown": False, "end_to_end_ms": None},
            "unmeasured_latency_stop",
        ),
    ],
)
def test_current_entry_and_later_calls_share_the_same_durable_stop(tmp_path, metrics, reason):
    s = managed(tmp_path)
    s.install_history(history())
    s.register_batch(batch(tmp_path))
    first = s.observe(SESSION, observation())
    identity = s.job(first.job_id)["scheduling_context"]["batch_id"]
    response = {"status": "completed"}
    assert (
        s.entry_admission_reason(
            identity,
            response=response,
            metrics=metrics,
            delivered_at_ms=observation().observed_at_ms + 1000,
        )
        == reason
    )
    s.finish(
        first.job_id,
        "completed",
        finished_at_ms=observation().observed_at_ms + 1000,
        result={"response": response, "metrics": metrics},
    )
    assert (
        managed(tmp_path, scope="restart").observe(SESSION, observation(10)).status
        == "batch_stopped"
    )


def test_all_real_protocols_need_current_explicit_batch_before_process_preparation(
    tmp_path, monkeypatch
):
    from pa_agent.ict_bot import runtime
    from tests.unit.test_ict_runtime import bundle

    job = bundle(tmp_path)

    def forbidden(*args, **kwargs):
        raise AssertionError("real process preparation must remain unreachable")

    monkeypatch.setattr(runtime, "prepare_command", forbidden)
    with pytest.raises(ValueError, match="curated"):
        runtime.run_codex(job, runtime.RunnerConfig(tmp_path / "home", tmp_path / "runs"))
    assert not (tmp_path / "runs").exists()


def test_durable_model_start_rejects_moved_workspace_repeat_and_stopped_batch(tmp_path):
    from pa_agent.ict_bot.managed_wake import ManagedWakeStore
    from pa_agent.ict_bot.research_batch import claim_model_start

    s = ManagedWakeStore(tmp_path / "observations.sqlite", "new", ManagedWakePolicy())
    p = batch(tmp_path)
    s.install_history(history())
    s.register_batch(p)
    plan = p.to_dict()
    context = {
        key: plan[key] for key in ("runtime_sha256", "catalog_sha256", "knowledge_manifest_sha256")
    }
    context["packet_digest"] = "a" * 64
    first = s.observe(SESSION, observation(), frozen_context=context)
    job = context | {
        "job_id": first.job_id,
        "scheduling_context": s.job(first.job_id)["scheduling_context"],
    }
    now = observation().observed_at_ms + 1000
    with pytest.raises(ValueError, match="runs root"):
        claim_model_start(tmp_path, tmp_path / "different-runs", p, job, now_ms=now)
    claim_model_start(tmp_path, tmp_path / "runs", p, job, now_ms=now)
    with pytest.raises(ValueError, match="already claimed"):
        claim_model_start(tmp_path, tmp_path / "runs", p, job, now_ms=now)
    with s._transaction() as db:
        db.execute("UPDATE ict_research_batch SET stop_reason='technical_or_delivery_stop'")
    with pytest.raises(ValueError, match="currently admitted"):
        claim_model_start(tmp_path, tmp_path / "runs", p, job, now_ms=now)


def test_repeated_slow_delivery_refuses_current_entry_and_stops_next_calls(tmp_path):
    s = managed(tmp_path)
    p = batch(tmp_path)
    s.install_history(history())
    s.register_batch(p)
    first = s.observe(SESSION, observation())
    response = {"status": "completed"}
    metrics = {"usage": {"total_tokens": 5000}, "usage_tail_unknown": False, "end_to_end_ms": 90001}
    s.finish(
        first.job_id,
        "completed",
        finished_at_ms=observation().observed_at_ms + 1000,
        result={"response": response, "metrics": metrics},
    )
    next_store = managed(tmp_path, scope="next")
    second = next_store.observe(
        SESSION, observation(10), frozen_context={"execution_state_status": "open"}
    )
    assert second.status == "ready"
    assert (
        next_store.entry_admission_reason(
            p.to_dict()["batch_id"],
            response=response,
            metrics=metrics,
            delivered_at_ms=observation(10).observed_at_ms + 1000,
        )
        == "repeated_slow_tasks"
    )
    next_store.finish(
        second.job_id,
        "completed",
        finished_at_ms=observation(10).observed_at_ms + 1000,
        result={"response": response, "metrics": metrics},
    )
    assert (
        managed(tmp_path, scope="after-stop").observe(SESSION, observation(15)).status
        == "batch_stopped"
    )


def test_runtime_rechecks_expiry_after_command_preparation_without_starting_model(
    tmp_path, monkeypatch
):
    from pa_agent.ict_bot import runtime
    from tests.unit.test_ict_runtime import bundle

    job = bundle(tmp_path)
    clock = [job["expires_ms"] - 10000]
    original = runtime.prepare_command

    def delayed_preparation(*args):
        result = original(*args)
        clock[0] = job["expires_ms"] + 1
        return result

    def forbidden(*args, **kwargs):
        raise AssertionError("expired preparation must not start a model")

    monkeypatch.setattr(runtime, "prepare_command", delayed_preparation)
    config = runtime.RunnerConfig(tmp_path / "home", tmp_path / "runs")
    result = runtime.run_codex(job, config, process_runner=forbidden, now_ms=lambda: clock[0])
    assert result["status"] == "failed" and result["failure"] == "expired_before_model_start"
    assert result["model_called"] is False and result["process_started"] is False
    assert (config.runs_root / job["job_digest"] / "attempt.json").exists()
    with pytest.raises(ValueError, match="reconcil"):
        runtime.run_codex(job, config, process_runner=forbidden, now_ms=lambda: clock[0])
