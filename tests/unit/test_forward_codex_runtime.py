"""Exercise the frozen v1 treatment through Host, Spool, CLI arguments and MCP."""

import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock
from types import SimpleNamespace

import pytest

from pa_agent.agent_runtime.codex_worker import CodexCliConfig, CodexCliWorker
from pa_agent.agent_runtime.evidence import FrozenEvidenceGateway
from pa_agent.agent_runtime.evidence_mcp import EvidenceMcpServer
from pa_agent.agent_runtime.frozen_job import FrozenAgentJobStore
from pa_agent.agent_runtime.production import CodexProductionConfig, build_codex_backend_factory
from pa_agent.agent_runtime.spool_worker import CodexSpoolService
from pa_agent.config.settings import Settings
from pa_agent.monitoring.frozen_task_codec import decode_task, encode_task
from pa_agent.monitoring.production import ProductionOrchestratorFactory
from pa_agent.monitoring.task_factory import create_frozen_analysis_task
from pa_agent.operations.analysis_profile import AnalysisProfile, profile_fingerprint
from pa_agent.operations.forward_candidate import candidate_definition
from pa_agent.util.threading import CancelToken
from tests.unit.test_joint_pipeline_runtime import joint_draft
from tests.unit.test_multiple_htf_forward import contexts
from tests.unit.test_pa_provider_contracts import _stage1_draft
from tests.unit.test_pa_vpa_joint_orchestrator import PROMPT_DIR, _vpa_report


def test_transport_choice_cannot_disappear_or_change_at_the_frozen_job_boundary():
    from pa_agent.agent_runtime.execution_contract import uses_forward_evidence_transport

    policy = {"evidence_transport_policy": "stable_forward_evidence_v1"}
    runtime = {"stage2_session_mode": "fresh", **policy}
    assert uses_forward_evidence_transport(SimpleNamespace(core_context=policy,
        runtime={"backend_runtime_identity": runtime}))
    assert not uses_forward_evidence_transport(SimpleNamespace(core_context={}, runtime={}))
    for core, identity in (({}, runtime), (policy, {}),
        ({"evidence_transport_policy": "unknown"}, runtime)):
        with pytest.raises(ValueError, match="transport"):
            uses_forward_evidence_transport(SimpleNamespace(core_context=core,
                runtime={"backend_runtime_identity": identity}))


@pytest.mark.parametrize("repair,fail_role,audit_retry,joint_effort", [
    (False, None, False, "xhigh"), (True, None, False, "xhigh"), (False, "stage2", False, "xhigh"),
    (False, "stage2_host", False, "xhigh"), (False, "stage2_timeout", False, "xhigh"),
    (False, "stage2_timeout_bad_clock", False, "xhigh"), (False, None, True, "xhigh"),
    (False, None, False, "high"),
])
def test_recovered_forward_task_uses_role_efforts_and_full_independent_baselines(
    tmp_path, monkeypatch, repair, fail_role, audit_retry, joint_effort,
):
    if fail_role == "stage2_host":
        from pa_agent.ai import codex_analysis_backend

        normalize = codex_analysis_backend.normalize_strict_output_instance
        def reject_joint(value, schema):
            if schema.get("properties", {}).get("protocol_version", {}).get("const") == "pa_vpa_stage2_draft_v1":
                raise ValueError("Injected normalization failure")
            return normalize(value, schema)
        monkeypatch.setattr(codex_analysis_backend, "normalize_strict_output_instance", reject_joint)
    env = {
        "PA_AGENT_CODEX_ENABLED": "1",
        "PA_AGENT_CODEX_BINARY": sys.executable,
        "PA_AGENT_CODEX_MODEL": "gpt-5.6-sol",
        "PA_AGENT_CODEX_REASONING": "medium",
    }
    config = CodexProductionConfig.from_environment(state_dir=tmp_path, environment=env)
    runtime = config.public_runtime_identity()
    candidate = candidate_definition()
    baseline_profile = AnalysisProfile.model_validate(candidate["runtime_control"]["analysis_profile"])
    if joint_effort == "high":
        revised = candidate_definition(joint_stage2_effort="high")
        assert revised["settings"] == candidate["settings"]
        revised_control = revised["runtime_control"]
        assert revised_control["desired_state"] == "paused" and revised_control["codex_fast_mode"] is False
        assert revised_control["demo_execution_policy"] == candidate["runtime_control"]["demo_execution_policy"]
        assert profile_fingerprint(revised_control["analysis_profile"]) != profile_fingerprint(
            candidate["runtime_control"]["analysis_profile"])
        candidate = revised
    profile = AnalysisProfile.model_validate(candidate["runtime_control"]["analysis_profile"])
    settings = Settings.model_validate(candidate["settings"])
    frame, htf = contexts()

    def freeze(selected):
        return create_frozen_analysis_task(
            frame, htf, settings, source="binance_usdm", venue="BINANCE", analysis_fingerprint="a" * 64,
            analysis_backend_mode="codex_only", analysis_backend_identity={
                **runtime, "model": selected.codex_model, "reasoning_effort": selected.codex_reasoning_effort,
            }, analysis_profile=selected,
        )

    task = freeze(profile)
    if joint_effort == "high":
        baseline_task = freeze(baseline_profile)
        assert task.snapshot_hash == baseline_task.snapshot_hash
        assert task.cohort_id != baseline_task.cohort_id
    restored = decode_task(*encode_task(task))
    writer = MagicMock()
    writer.save_full.return_value.ok = True
    writer.save_full.return_value.audit_ok = True
    factory = ProductionOrchestratorFactory(
        settings=Settings(), pending_writer=writer, prompt_dir=PROMPT_DIR, experience_dir=tmp_path,
        codex_backend_factory=build_codex_backend_factory(
            state_dir=tmp_path, prompt_dir=PROMPT_DIR, environment=env),
    )
    runner = factory(restored)
    vpa = _vpa_report()
    vpa["vpa_report"].pop("entry_timing_relation")
    vpa["vpa_report"]["observations"][0]["finding_kind"] = "acceptance_rejection"
    vpa["vpa_report"]["hypothesis_assessments"].append({
        "hypothesis_id": "pa-alternative-1", "relation": "supports", "evidence_ids": ["vpa-e001"],
        "reason": "The same observation supports the competing range hypothesis.",
    })
    drafts = {"stage1": _stage1_draft(), "vpa_evidence": vpa, "stage2": joint_draft()}
    refs = drafts["stage1"]["market_hypotheses"]["primary"]["supporting_fact_refs"]
    original_ref = refs[0]
    if repair:
        refs[0] = "PA.NOT_REAL"
    actual_calls = []
    transport_sizes = []

    def process(command, **kwargs):
        mcp_args = json.loads(next(arg.split("=", 1)[1] for arg in command
                                  if arg.startswith("mcp_servers.pa_evidence.args=")))
        job = FrozenAgentJobStore(config.job_root).open(mcp_args[mcp_args.index("--job-digest") + 1])
        frozen_content = json.dumps(job.resources(), sort_keys=True, ensure_ascii=False)
        role = job.manifest.role
        assert command[1] == "exec" and command[2] != "resume" and "--ephemeral" in command
        assert "--binding-file" not in mcp_args and "features.fast_mode=false" in command
        assert command[command.index("--model") + 1] == "gpt-6-luna"
        prompt = command[2]
        assert prompt.endswith(f"FROZEN_JOB={job.manifest.job_digest}")
        other = replace(job, manifest=replace(job.manifest, job_digest="a" * 64),
                        request={**job.request, "messages": [{"role": "user", "content": "another task identity"}]},
                        budget=replace(job.budget, max_evidence_bytes=job.budget.max_evidence_bytes + 4096))
        assert prompt.split("// @exec:")[0] == CodexCliWorker._initial_prompt(other).split("// @exec:")[0]
        effort = profile.role_reasoning_effort.model_dump()[role]
        assert f'model_reasoning_effort="{effort}"' in command
        assert job.manifest.reasoning_effort == effort
        gateway = FrozenEvidenceGateway(job)
        server = EvidenceMcpServer(gateway, job_digest=job.manifest.job_digest,
                                   audit_output=Path(mcp_args[mcp_args.index("--audit-output") + 1]))
        if job.repair_findings:
            operation = "get_repair_findings"
        else:
            operation = "get_stage1_decision_packet" if role == "stage1" else "get_role_baseline"
        if audit_retry and role == "stage2":
            publish = server._publish_audit
            failed = False
            def fail_final_audit_once():
                nonlocal failed
                if not failed and gateway.audit_events[-1].baseline_assembled:
                    failed = True
                    raise OSError("Injected final audit failure")
                return publish()
            server._publish_audit = fail_final_audit_once
            with pytest.raises(OSError, match="Injected"):
                server._call_tool(operation, {})
            assert not any(event.baseline_assembled for event in gateway.audit_events)
        evidence = server._call_tool(operation, {})
        assert not evidence.get("isError"), evidence.get("content")
        delivered = [evidence]
        if job.repair_findings:
            assert role == "stage1" and job.manifest.attempt == 2
            assert "get_role_baseline" not in gateway.available_tool_names()
            pointer = "/market_hypotheses/primary/supporting_fact_refs/0"
            assert pointer in evidence["structuredContent"]["repair"]["editable_pointers"]
            response = {"status": "repaired", "changed_pointers": [pointer],
                "replacement_fragments": [{"pointer": pointer, "operation": "replace",
                                            "value_json": json.dumps(original_ref)}],
                "supporting_evidence_ids": [original_ref], "unrepairable_reason": None}
        else:
            response = {"result": drafts[role]}
        if role in {"stage2", "vpa_evidence"}:
            current = evidence["structuredContent"]
            old_job = replace(job, core_context={key: value for key, value in job.core_context.items()
                                                 if key != "evidence_transport_policy"},
                              runtime={**job.runtime, "backend_runtime_identity": {
                                  key: value for key, value in job.runtime["backend_runtime_identity"].items()
                                  if key != "evidence_transport_policy"}})
            old = EvidenceMcpServer(FrozenEvidenceGateway(old_job), job_digest=job.manifest.job_digest)
            original = old._call_tool(operation, {})["structuredContent"]
            restored_resources = [{**resource, "payload": {**resource["payload"],
                "snapshot_identity": current["snapshot_identity"]}} for resource in current["resources"]]
            key = lambda resource: (resource["operation"], json.dumps(resource["arguments"], sort_keys=True))
            assert sorted(restored_resources, key=key) == sorted(original["resources"], key=key)
            assert "read_knowledge_module" not in gateway.available_tool_names()
        if role == "stage2":
            assert evidence["structuredContent"]["baseline_version"] == "mandatory_baseline_v1"
            assert job.core_context["vpa_evidence"]
            assert job.core_context["stage1_diagnosis"]
            assert not gateway.pa_continuation
            reads = {event.operation for event in gateway.audit_events}
            assert {"get_price_frame", "get_htf_evidence", "get_upstream_artifact", "read_knowledge_module"} <= reads
            resources = evidence["structuredContent"]["resources"]
            assert resources[0]["operation"] == "read_knowledge_module"
            assert all("snapshot_identity" not in resource["payload"] for resource in resources)
            assert evidence["structuredContent"]["snapshot_identity"] == gateway.snapshot_identity
            htf_payload = next(resource["payload"] for resource in resources
                               if resource["operation"] == "get_htf_evidence")
            assert {"HTF.H1", "HTF.H1001"} <= {row["evidence_id"] for row in htf_payload["facts"]}
            modules = [resource["payload"]["knowledge_module_id"] for resource in resources
                       if resource["operation"] == "read_knowledge_module"]
            assert modules == [module["knowledge_module_id"] for module in job.knowledge_manifest["modules"]
                               if module["loading_policy"] == "mandatory"]
            assert sum(event.operation == "read_knowledge_module" for event in gateway.audit_events) == len(modules)
            receipt = evidence["structuredContent"]["stage2_handoff_receipt"]
            assert receipt["read_plan_complete"] is True
            repeated = server._call_tool("get_role_baseline", {})
            delivered.append(repeated)
            assert repeated["structuredContent"]["status"] == "already_delivered"
            assert "resources" not in repeated["structuredContent"]
            assert sum(event.baseline_assembled for event in gateway.audit_events) == 1
            module = resources[0]["payload"]
            section_id = module["sections"][0]["section_id"]
            exact_section = server._call_tool("read_allowed_knowledge", {
                "knowledge_id": module["knowledge_module_id"], "section_ids": [section_id],
            })
            delivered.append(exact_section)
            reread = exact_section["structuredContent"]
            assert reread["sections"] == [] and reread["already_delivered_section_ids"] == [section_id]
        actual_calls.append((role, effort))
        assert json.dumps(job.resources(), sort_keys=True, ensure_ascii=False) == frozen_content
        transport_sizes.append((len(prompt.encode("utf-8")), len(delivered) + int(audit_retry and role == "stage2"),
            sum(len(result["content"][0]["text"].encode("utf-8")) for result in delivered)))
        if fail_role in {"stage2_timeout", "stage2_timeout_bad_clock"} and role == "stage2":
            if fail_role == "stage2_timeout_bad_clock":
                audit = Path(mcp_args[mcp_args.index("--audit-output") + 1])
                raw = json.loads(audit.read_text(encoding="utf-8"))
                for event in raw["events"]:
                    event["completed_at_epoch_ms"] = 1
                audit.write_text(json.dumps(raw), encoding="utf-8")
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])
        if role == fail_role:
            return subprocess.CompletedProcess(command, 1, stdout=json.dumps({
                "type": "turn.failed", "error": {"status_code": 402}}), stderr="PRIVATE SECRET")
        Path(command[command.index("--output-last-message") + 1]).write_text(
            json.dumps(response, ensure_ascii=False), encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps({
            "type": "thread.started", "thread_id": f"fresh-{role}"}), stderr="")

    worker = CodexCliWorker(CodexCliConfig(codex_home=config.codex_home, runtime_root=config.runtime_root,
        outbox_root=config.outbox_root, model=config.model, reasoning_effort=config.reasoning_effort),
        process_runner=process)
    spool = runner._analysis_backend._worker._config
    service = CodexSpoolService(spool=spool, worker=worker, runtime_identity_provider=lambda: runtime)
    cancel = CancelToken()
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(runner.submit, restored.payload.frame, cancel, lambda _: None,
                                  htf_context=restored.payload.htf_context)
        deadline = time.monotonic() + 20
        while not pending.done() and time.monotonic() < deadline:
            for dispatch in spool.inbox_root.glob("*.json"):
                claimed = dispatch.with_suffix(".running")
                dispatch.replace(claimed)
                service._execute(claimed)
            time.sleep(0.01)
        if not pending.done():
            cancel.set()
        assert pending.done()
        record = pending.result()

    expected = [("stage1", "high")] * (2 if repair else 1) + [("vpa_evidence", "high"), ("stage2", joint_effort)]
    assert actual_calls == expected, json.dumps(record.exception)
    if fail_role:
        assert record.exception["failure_kind"] == {
            "stage2_host": "invalid_request", "stage2": "rate_limited",
            "stage2_timeout": "role_stopped", "stage2_timeout_bad_clock": "role_stopped",
        }[fail_role]
        assert record.call_attempts[-1]["effective_reasoning_effort"] == ("xhigh" if fail_role == "stage2_host" else None)
        assert "PRIVATE" not in json.dumps(record.model_dump(mode="json"))
    else:
        assert record.exception is None
        assert record.stage2_decision
    assert [(call["stage"], call["requested_reasoning_effort"]) for call in record.call_attempts] == actual_calls
    assert all(call["session_mode"] == "ephemeral" for call in record.call_attempts)
    for call, (initial_bytes, mcp_calls, mcp_bytes) in zip(record.call_attempts, transport_sizes, strict=True):
        metrics = call["metrics"]["values"]
        assert metrics["initial_context_bytes"]["value"] == initial_bytes
        assert metrics["evidence_mcp_call_count"]["value"] == mcp_calls
        expected_receipts = None if call["stage"] == "stage1" else 1
        assert metrics["mcp_baseline_receipts"]["value"] == expected_receipts
        if audit_retry and call["stage"] == "stage2":
            assert metrics["mcp_payload_bytes"]["status"] == "unknown"
            assert metrics["mcp_payload_tokens"]["status"] == "unknown"
        else:
            assert metrics["mcp_payload_bytes"]["value"] == mcp_bytes
            assert metrics["mcp_payload_tokens"]["status"] == "estimated"
        assert metrics["prompt_tokens"]["status"] == "unknown"
        assert metrics["process_ms"]["status"] == "actual"
        assert metrics["worker_wall_ms"]["status"] == "actual"
        assert metrics["evidence_response_bytes"]["status"] == "actual"
        assert metrics["evidence_latency_ms"]["status"] == "actual"
    if fail_role in {"stage2_timeout", "stage2_timeout_bad_clock"}:
        from pa_agent.ai.analysis_metrics import forward_role_measurements

        assert record.role_stop.status == "incomplete"
        metrics = record.call_attempts[-1]["metrics"]["values"]
        receipt = metrics["mcp_baseline_receipts"]
        assert (receipt["status"], receipt["value"]) == ("actual", 1)
        assert forward_role_measurements(record)[-1]["values"]["mcp_baseline_receipts"] == 1
        observed = metrics["last_evidence_to_process_end_ms"]
        if fail_role == "stage2_timeout":
            assert observed["status"] == "actual"
            assert 0 <= observed["value"] <= metrics["process_ms"]["value"] + 1
        else:
            assert observed["status"] == "unknown"
            assert observed["value"] is None
        assert metrics["last_evidence_to_final_ms"]["status"] == "unknown"
        assert forward_role_measurements(record)[-1]["values"]["last_evidence_to_process_end_ms"] == observed["value"]
