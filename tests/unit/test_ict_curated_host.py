"""The new knowledge chain reaches durable local decisions without real model calls."""

import copy
from pathlib import Path

import pytest

from pa_agent.ict_bot import runtime, service
from pa_agent.ict_bot.curated_session import CURATED, CuratedGateway
from tests.unit.test_ict_curated_decision import prepared
from tests.unit.test_ict_curated_session import (
    teaching as teaching,  # noqa: PLC0414 -- pytest fixture export
)
from tests.unit.test_ict_study import study_input


def test_current_knowledge_host_freezes_validates_and_recovers_without_model_recall(
    tmp_path, teaching, monkeypatch
):
    template = prepared(tmp_path / "template", teaching)[1]
    payload = study_input()
    config = runtime.RunnerConfig(
        tmp_path / "home",
        tmp_path / "state/runs",
        timeout_seconds=120,
        knowledge_delivery=CURATED,
        evidence_transport="direct_mcp_batches_v1",
    )
    calls = []

    def model(job, config):
        calls.append(job["job_id"])
        gateway = CuratedGateway(
            job, audit_path=Path(config.runs_root) / job["job_digest"] / "audit.json"
        )
        for row in gateway.manifest()["resources"]:
            if row["mandatory"]:
                for i in range(row["pages"]):
                    gateway.resource_pages(row["id"], i, 1)
        first = gateway.teaching_pages("unit", "AF01-K01", 0, 1)
        for i in range(1, first["pages"][0]["page_count"]):
            gateway.teaching_pages("unit", "AF01-K01", i, 1)
        draft = copy.deepcopy(template)
        draft.update(
            {
                key: job[key]
                for key in (
                    "job_id",
                    "packet_digest",
                    "knowledge_manifest_sha256",
                    "catalog_sha256",
                )
            }
        )
        fact_id = job["resources"][0]["content"]["facts"][0]["fact_id"]
        draft["references"]["fact_ids"] = [fact_id]
        draft["handoff"]["anchors"][0]["fact_id"] = fact_id
        draft["handoff"]["reasoning_points"][0]["references"]["fact_ids"] = [fact_id]
        return {"status": "completed", "draft": draft, "model_called": True, "usage": None}

    host = service.StudyHost(
        tmp_path / "state",
        runner_config=config,
        model_runner=model,
        clock_ms=lambda: payload["frozen_at_ms"] + 1000,
    )
    abandoned_after_receipt = False
    try:
        observation = host.step(payload)
        assert observation["knowledge_manifest_sha256"] == teaching[0].manifest_sha256
        host.future.result(timeout=10)

        def journal_failure(*_):
            raise OSError("constructed journal write failure")

        monkeypatch.setattr(host.journal, "apply", journal_failure)
        with pytest.raises(OSError):
            host.reconcile()
        assert host.pending is not None
        assert host._store(observation).job(observation["wake"]["job_id"])["outcome"] == "completed"
        host.pool.shutdown(wait=True)
        host.lock.close()
        abandoned_after_receipt = True
        assert len(calls) == 1
    finally:
        if not abandoned_after_receipt:
            host.close()
    resumed = service.StudyHost(
        tmp_path / "state",
        knowledge_delivery=CURATED,
        clock_ms=lambda: payload["frozen_at_ms"] + 1000,
    )
    try:
        resumed.reconcile()
        assert resumed.pending is None
        assert (
            resumed.journal.data["last_decision"]["schema_version"] == "ict_validated_decision_v2"
        )
        assert resumed.journal.data["last_decision"]["source_cutoff_ms"] == payload["cutoff_ms"]
        resumed.step(payload)
        assert len(calls) == 1 and resumed.future is None
    finally:
        resumed.close()


def test_host_does_not_trust_claimed_read_ids_without_its_original_audit(tmp_path, teaching):
    template = prepared(tmp_path / "template", teaching)[1]
    payload = study_input()
    config = runtime.RunnerConfig(
        tmp_path / "home",
        tmp_path / "state/runs",
        timeout_seconds=120,
        knowledge_delivery=CURATED,
        evidence_transport="direct_mcp_batches_v1",
    )

    def unread_model(job, _config):
        draft = copy.deepcopy(template)
        draft.update(
            {
                key: job[key]
                for key in (
                    "job_id",
                    "packet_digest",
                    "knowledge_manifest_sha256",
                    "catalog_sha256",
                )
            }
        )
        return {"status": "completed", "draft": draft, "read_unit_ids": ["AF01-K01"], "usage": None}

    host = service.StudyHost(
        tmp_path / "state",
        runner_config=config,
        model_runner=unread_model,
        clock_ms=lambda: payload["frozen_at_ms"] + 1000,
    )
    try:
        observation = host.step(payload)
        host.future.result(timeout=10)
        host.reconcile()
        assert host.journal.data["last_decision"] is None
        assert host.failure == "expired_or_invalid_decision"
        assert host._store(observation).job(observation["wake"]["job_id"])["outcome"] == "failed"
    finally:
        host.close()


def test_batch_rejected_entry_survives_receipt_before_journal_crash(
    tmp_path, teaching, monkeypatch
):
    import json

    from tests.unit.test_ict_preflight import structured_input
    from tests.unit.test_ict_research_batch import batch

    payload = structured_input()
    root = tmp_path / "state"
    plan = batch(root)
    batch_path = tmp_path / "batch.json"
    batch_path.write_text(json.dumps(plan.to_dict()))
    template = prepared(tmp_path / "template", teaching)[1]
    config = runtime.RunnerConfig(
        tmp_path / "home",
        root / "runs",
        timeout_seconds=120,
        knowledge_delivery=CURATED,
        evidence_transport="direct_mcp_batches_v1",
        batch_plan=batch_path,
    )
    calls = []

    def model(job, config):
        calls.append(job["job_id"])
        gateway = CuratedGateway(
            job, audit_path=config.runs_root / job["job_digest"] / "audit.json"
        )
        for row in gateway.manifest()["resources"]:
            if row["mandatory"]:
                for index in range(row["pages"]):
                    gateway.resource_pages(row["id"], index, 1)
        first = gateway.teaching_pages("unit", "AF01-K01", 0, 1)
        for index in range(1, first["pages"][0]["page_count"]):
            gateway.teaching_pages("unit", "AF01-K01", index, 1)
        draft = copy.deepcopy(template)
        draft.update(
            {
                key: job[key]
                for key in (
                    "job_id",
                    "packet_digest",
                    "knowledge_manifest_sha256",
                    "catalog_sha256",
                )
            }
        )
        fact = job["resources"][0]["content"]["facts"][0]["fact_id"]
        draft["references"]["fact_ids"] = [fact]
        draft["handoff"]["anchors"][0]["fact_id"] = fact
        draft["handoff"]["reasoning_points"][0]["references"]["fact_ids"] = [fact]
        draft["handoff"]["review_by_ms"] = payload["cutoff_ms"] + 1800000
        draft["action"] = "propose_entry"
        draft["entry_plan"] = {
            "side": "buy",
            "order_type": "limit",
            "entry": "100",
            "stop": "95",
            "target": "110",
            "expires_ms": payload["cutoff_ms"] + 1200000,
            "reason": "Constructed entry for recovery verification.",
        }
        return {
            "status": "completed",
            "draft": draft,
            "model_called": True,
            "usage_extent": "complete_reported_cli_turns",
            "usage": {
                "prompt_tokens": 100000,
                "cached_prompt_tokens": 0,
                "completion_tokens": 1,
                "total_tokens": 100001,
                "reported_fields": [
                    "prompt_tokens",
                    "cached_prompt_tokens",
                    "completion_tokens",
                    "total_tokens",
                ],
            },
            "latency_ms": 10,
        }

    host = service.StudyHost(
        root,
        runner_config=config,
        model_runner=model,
        clock_ms=lambda: payload["frozen_at_ms"] + 1000,
    )
    released = False
    try:
        observation = host.step(payload)
        host.future.result(timeout=30)

        def fail_journal(*args):
            raise OSError("constructed interruption after immutable receipt")

        monkeypatch.setattr(host.journal, "apply", fail_journal)
        with pytest.raises(OSError):
            host.reconcile()
        saved = host._store(observation).job(observation["wake"]["job_id"])["receipt"]["result"][
            "validated"
        ]
        assert saved["execution_disposition"]["admission_stop_reason"] == "reported_token_limit"
        assert saved["draft"]["entry_plan"]["entry"] == "100"
        host.pool.shutdown(wait=True)
        host.lock.close()
        released = True
    finally:
        if not released:
            host.close()
    resumed = service.StudyHost(
        root, knowledge_delivery=CURATED, clock_ms=lambda: payload["frozen_at_ms"] + 1000
    )
    try:
        resumed.reconcile()
        assert resumed.journal.state() is None and resumed.pending is None and len(calls) == 1
        assert (
            resumed.journal.data["last_decision"]["execution_disposition"]["admission_stop_reason"]
            == "reported_token_limit"
        )
        assert resumed.journal.data["last_decision"]["draft"]["action"] == "propose_entry"
    finally:
        resumed.close()
