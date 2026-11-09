"""Exercise the frozen v1 treatment through Host, Spool, CLI arguments and MCP."""

import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import MagicMock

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
from pa_agent.operations.analysis_profile import AnalysisProfile
from pa_agent.operations.forward_candidate import candidate_definition
from pa_agent.util.threading import CancelToken
from tests.unit.test_joint_pipeline_runtime import joint_draft
from tests.unit.test_multiple_htf_forward import contexts
from tests.unit.test_pa_provider_contracts import _stage1_draft
from tests.unit.test_pa_vpa_joint_orchestrator import PROMPT_DIR, _vpa_report


@pytest.mark.parametrize("repair", [False, True])
def test_recovered_forward_task_uses_role_efforts_and_full_independent_baselines(tmp_path, repair):
    env = {
        "PA_AGENT_CODEX_ENABLED": "1",
        "PA_AGENT_CODEX_BINARY": sys.executable,
        "PA_AGENT_CODEX_MODEL": "gpt-5.6-sol",
        "PA_AGENT_CODEX_REASONING": "medium",
    }
    config = CodexProductionConfig.from_environment(state_dir=tmp_path, environment=env)
    runtime = config.public_runtime_identity()
    candidate = candidate_definition()
    profile = AnalysisProfile.model_validate(candidate["runtime_control"]["analysis_profile"])
    settings = Settings.model_validate(candidate["settings"])
    frame, htf = contexts()
    task = create_frozen_analysis_task(
        frame, htf, settings, source="binance_usdm", venue="BINANCE", analysis_fingerprint="a" * 64,
        analysis_backend_mode="codex_only", analysis_backend_identity={
            **runtime, "model": profile.codex_model, "reasoning_effort": profile.codex_reasoning_effort,
        }, analysis_profile=profile,
    )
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

    def process(command, **kwargs):
        mcp_args = json.loads(next(arg.split("=", 1)[1] for arg in command
                                  if arg.startswith("mcp_servers.pa_evidence.args=")))
        job = FrozenAgentJobStore(config.job_root).open(mcp_args[mcp_args.index("--job-digest") + 1])
        role = job.manifest.role
        assert command[1] == "exec" and command[2] != "resume" and "--ephemeral" in command
        assert "--binding-file" not in mcp_args and "features.fast_mode=false" in command
        assert command[command.index("--model") + 1] == "gpt-6-luna"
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
        evidence = server._call_tool(operation, {})
        assert not evidence.get("isError"), evidence.get("content")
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
        if role == "stage2":
            assert evidence["structuredContent"]["baseline_version"] == "mandatory_baseline_v1"
            assert job.core_context["vpa_evidence"]
            assert job.core_context["stage1_diagnosis"]
            assert not gateway.pa_continuation
            reads = {event.operation for event in gateway.audit_events}
            assert {"get_price_frame", "get_htf_evidence", "get_upstream_artifact", "read_knowledge_module"} <= reads
            resources = evidence["structuredContent"]["resources"]
            htf_payload = next(resource["payload"] for resource in resources
                               if resource["operation"] == "get_htf_evidence")
            assert {"HTF.H1", "HTF.H1001"} <= {row["evidence_id"] for row in htf_payload["facts"]}
            modules = [resource["payload"]["knowledge_module_id"] for resource in resources
                       if resource["operation"] == "read_knowledge_module"]
            assert modules == [module["knowledge_module_id"] for module in job.knowledge_manifest["modules"]
                               if module["loading_policy"] == "mandatory"]
        actual_calls.append((role, effort))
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

    expected = [("stage1", "high")] * (2 if repair else 1) + [("vpa_evidence", "high"), ("stage2", "xhigh")]
    assert actual_calls == expected, json.dumps(record.exception)
    assert record.exception is None
    assert record.stage2_decision
    assert [(call["stage"], call["effective_reasoning_effort"]) for call in record.call_attempts] == actual_calls
    assert all(call["session_mode"] == "ephemeral" and call["configured_service_tier"] == "standard"
               for call in record.call_attempts)
