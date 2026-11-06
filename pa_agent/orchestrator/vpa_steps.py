"""Two-stage AI analysis orchestrator.

Coordinates the full Stage 1 (diagnosis) → Stage 2 (decision) pipeline:
  1. Build Stage 1 prompt via PromptAssembler
  2. Call DeepSeekClient
  3. Validate Stage 1 JSON
  4. Route strategy files
  5. Load experience entries
  6. Build Stage 2 prompt
  7. Call DeepSeekClient
  8. Validate Stage 2 JSON
  9. Persist full record

Cancel checks are performed before each stage and after each API call.
Network/timeout errors are caught and recorded on the partial record.

On validation failure, ``validation_retry`` may append a feedback user turn and
re-call the API (see ``ValidationSettings.retry_*``). Semantic / safety errors
are not retried; immutable-field cheat detection rejects suspicious retries.
"""
from __future__ import annotations

import copy
import logging
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    pass

from pa_agent.ai.analysis_role_backend import (
    AnalysisRoleRequest,
)
from pa_agent.ai.codex_analysis_backend import FullChainFallbackRequired
from pa_agent.ai.json_validator import Ok, ValidationError
from pa_agent.ai.pa_handoff import compile_pa_handoff
from pa_agent.ai.provider_failures import ModelCallFailure
from pa_agent.ai.role_contracts import (
    PREDECISION_VPA_SCOPE,
    PREDECISION_VPA_SCHEMA,
    VpaEvidenceReportBase,
    parse_vpa_report,
)
from pa_agent.ai.role_validator import (
    validate_vpa_evidence,
)
from pa_agent.data.base import KlineFrame
from pa_agent.orchestrator.role_call import run_structured_role
from pa_agent.records.schema import AnalysisRecord
from pa_agent.util.threading import CancelToken

logger = logging.getLogger(__name__)

from pa_agent.orchestrator.pipeline_support import (
    _EXECUTABLE_ORDER_TYPES as _EXECUTABLE_ORDER_TYPES,
    _PA_STAGE1_PROTECTED_KEYS as _PA_STAGE1_PROTECTED_KEYS,
    _has_executable_order as _has_executable_order,
    _pa_joint_diff as _pa_joint_diff,
    _usage_from_call_attempts as _usage_from_call_attempts,
    _VPA_ROLE_PROTOCOL as _VPA_ROLE_PROTOCOL,
    _role_execution_status as _role_execution_status,
    _stable_hash as _stable_hash,
    _audit_text as _audit_text,
    _audit_bool as _audit_bool,
    _call_attempt_entry as _call_attempt_entry,
    _apply_validation_to_call_attempts as _apply_validation_to_call_attempts,
    _effective_reasoning_profile as _effective_reasoning_profile,
    _validation_failure_status as _validation_failure_status,
    _apply_confidence_threshold as _apply_confidence_threshold,
    _latency_ms_label as _latency_ms_label,
    _FALLBACK_STREAM_CHUNK as _FALLBACK_STREAM_CHUNK,
    _json_truncation_hint as _json_truncation_hint,
    _enrich_stage2_validation_message as _enrich_stage2_validation_message,
    _enrich_stage1_validation_message as _enrich_stage1_validation_message,
    _emit_buffered_stream as _emit_buffered_stream,
    _build_empty_record as _build_empty_record,
    _with_run_outcome as _with_run_outcome,
    _completed_run_status as _completed_run_status,
    _accumulate_usage as _accumulate_usage,
    _accumulate_usage_calls as _accumulate_usage_calls,
    _PREDECISION_VPA_ROLE_PROTOCOL as _PREDECISION_VPA_ROLE_PROTOCOL,
    _attempt_failure_status as _attempt_failure_status,
)

def run_predecision_vpa(
    self,
    record: AnalysisRecord,
    frame: KlineFrame,
    cancel_token: CancelToken,
    on_event: Callable,
    assembler: Any,
    *,
    frozen_vpa_catalog: dict | None,
    htf_context: dict | None,
) -> tuple[AnalysisRecord, VpaEvidenceReportBase | None, dict | None]:
    """The new pipeline's VPA role, before any Stage 2 order exists."""
    from pa_agent.ai.fact_catalog import analysis_snapshot_hash
    from pa_agent.ai.prompt_assembler import VPA_KNOWLEDGE_MODULES, VpaPromptBuildError
    from pa_agent.ai.vpa_context_profile import build_vpa_knowledge_context
    from pa_agent.ai.vpa_measurements import (
        build_vpa_evidence_catalog,
        validate_frozen_vpa_catalog,
    )

    hypotheses = compile_pa_handoff(record.stage1_diagnosis, None, frame)
    record.pa_hypotheses = hypotheses.model_dump(mode="json")
    catalog = None
    try:
        catalog = (
            validate_frozen_vpa_catalog(frame, frozen_vpa_catalog)
            if frozen_vpa_catalog is not None
            else build_vpa_evidence_catalog(frame)
        )
        record.vpa_catalog = copy.deepcopy(catalog)
        settings = self._settings.model_copy(deep=True)
        settings.prompt.vpa_mode = "shadow"
        settings.prompt.vpa_enabled = True
        role_assembler = assembler.clone_with_prompt_settings(
            settings.prompt, vpa_evidence_catalog=catalog
        )
        messages = [] if self._analysis_backend.backend_id == "codex_agent" else role_assembler.build_vpa_evidence_report(
            frame, record.stage1_diagnosis, record.pa_hypotheses, htf_context=htf_context,
            report_scope=PREDECISION_VPA_SCOPE,
        )
    except (ValueError, VpaPromptBuildError) as exc:
        record.exception = {
            "type": "invalid_input",
            "stage": "vpa_evidence",
            "message": str(exc),
        }
        record.run_outcome = {"status": "unavailable_input", "official_path": "none"}
        self._persist_partial(record, "joint_vpa_input", on_event)
        return record, None, catalog
    client, isolated = self._clone_role_client(settings.provider)
    if not isolated:
        record.exception = {
            "type": "isolation_error",
            "stage": "vpa_evidence",
            "message": "Independent VPA client unavailable",
        }
        record.run_outcome = {"status": "unavailable_provider", "official_path": "none"}
        self._persist_partial(record, "joint_vpa_isolation", on_event)
        return record, None, catalog
    backend = self._analysis_backend.bind_role(client=client, settings=settings)
    vpa_schema = self._joint_direct_contract("vpa_evidence", PREDECISION_VPA_SCHEMA, messages)
    context = {
        "task_id": record.meta.run_id,
        "symbol": frame.symbol,
        "timeframe": frame.timeframe,
        "stage1_diagnosis": copy.deepcopy(record.stage1_diagnosis),
        "pa_hypotheses": copy.deepcopy(record.pa_hypotheses),
        "role_evidence": copy.deepcopy(catalog),
        "vpa_catalog_id": catalog["catalog_id"],
        "vpa_data_status": catalog.get("data_status"),
        "allowed_knowledge_ids": [
            VPA_KNOWLEDGE_MODULES[name]
            for name in build_vpa_knowledge_context(record.stage1_diagnosis).module_names
        ],
        "report_scope": PREDECISION_VPA_SCOPE,
        "role_protocol": copy.deepcopy(_PREDECISION_VPA_ROLE_PROTOCOL),
    }

    def call_api(current_messages: list[dict]) -> Any:
        if cancel_token.is_set():
            from pa_agent.ai.provider_failures import ProviderFailure

            raise ModelCallFailure(
                ProviderFailure(kind="cancelled", message="Cancelled before VPA")
            )
        profile = self._thinking_profile("vpa_evidence")
        try:
            result = backend.run(
                AnalysisRoleRequest(
                    role="vpa_evidence",
                    messages=current_messages,
                    schema=vpa_schema,
                    thinking=profile.thinking,
                    reasoning_effort=profile.reasoning_effort,
                    # Role jobs share the PA frame identity; the validated
                    # volume catalog retains its own hash in role_evidence.
                    snapshot_hash=analysis_snapshot_hash(frame),
                    cutoff_ts_open=int(frame.bars[0].ts_open),
                    agent_context=context,
                ),
                on_reasoning_token=None,
                on_content_token=None,
                cancel_token=cancel_token,
            )
        except ModelCallFailure as exc:
            record.call_attempts.append(
                _call_attempt_entry(
                    arm="vpa_evidence",
                    stage="vpa_evidence",
                    attempt=1
                    + sum(c.get("stage") == "vpa_evidence" for c in record.call_attempts),
                    messages=current_messages,
                    status=_attempt_failure_status(exc),
                    error_type=exc.failure.kind,
                    backend_id=backend.backend_id,
                    failure_metadata=next(iter(reversed(exc.attempts)), None),
                )
            )
            raise
        record.call_attempts.append(
            _call_attempt_entry(
                arm="vpa_evidence",
                stage="vpa_evidence",
                attempt=1 + sum(c.get("stage") == "vpa_evidence" for c in record.call_attempts),
                messages=current_messages,
                reply=result.reply,
                backend_id=backend.backend_id,
            )
        )
        record.role_responses.setdefault("vpa_evidence", []).append(
            copy.deepcopy(result.reply.raw)
        )
        self._check_direct_stop(result.reply, "vpa_evidence")
        return result.reply

    try:
        result = run_structured_role(
            role="vpa_evidence",
            messages=messages,
            call_api=call_api,
            validate=lambda raw: validate_vpa_evidence(
                raw, catalog=catalog, pa_hypotheses=hypotheses,
                report_scope=PREDECISION_VPA_SCOPE,
            ),
            max_repairs=min(1, self._validation_settings().retry_max)
            if self._validation_settings().retry_enabled
            else 0,
        )
    except FullChainFallbackRequired:
        raise
    except ModelCallFailure as exc:
        record.exception = self._provider_failure_payload(exc, stage="vpa_evidence")
        record.run_outcome = {
            "status": "cancelled"
            if exc.failure.kind == "cancelled"
            else "unavailable_provider",
            "official_path": "none",
        }
        self._persist_partial(record, "joint_vpa_failure", on_event)
        return record, None, catalog
    record.validation_audit.extend(
        {"stage": "vpa_evidence", **event} for event in result.validation_events
    )
    record.role_statuses["vpa_evidence"] = _role_execution_status(result, applicable=True)
    _apply_validation_to_call_attempts(
        record.call_attempts,
        arm="vpa_evidence",
        stage="vpa_evidence",
        validation_events=list(result.validation_events),
        result=Ok(result.obj or {})
        if result.ok
        else ValidationError(
            category="c",
            stage="vpa_evidence",
            raw_text="",
            message="; ".join(result.hard_errors),
        ),
    )
    if cancel_token.is_set() or not result.ok:
        record.exception = {
            "type": "validation_error",
            "stage": "vpa_evidence",
            "message": "; ".join(result.hard_errors) or "Cancelled after VPA",
        }
        record.run_outcome = {
            "status": "cancelled" if cancel_token.is_set() else "invalid_model_output",
            "official_path": "none",
        }
        self._persist_partial(record, "joint_vpa_incomplete", on_event)
        return record, None, catalog
    report = parse_vpa_report(result.obj["vpa_report"])
    record.vpa_evidence = report.model_dump(mode="json")
    return record, report, catalog
