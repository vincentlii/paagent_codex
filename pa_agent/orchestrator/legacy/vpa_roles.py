"""Isolated historical shadow/soft role orchestration.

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
from pa_agent.ai.json_validator import Ok, ValidationError
from pa_agent.ai.pa_handoff import compile_pa_handoff
from pa_agent.ai.provider_failures import ModelCallFailure
from pa_agent.ai.role_contracts import (
    JOINT_DECISION_SCHEMA,
    VPA_EVIDENCE_SCHEMA,
    RunOutcome,
    VpaEvidenceReport,
)
from pa_agent.ai.role_validator import (
    validate_joint_decision,
    validate_vpa_evidence,
)
from pa_agent.data.base import KlineFrame
from pa_agent.orchestrator.role_call import StructuredRoleResult, run_structured_role
from pa_agent.records.schema import AnalysisRecord
from pa_agent.records.suppressed_writer import SuppressedRecordWriter
from pa_agent.util.threading import CancelToken, OrchestratorEvent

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

def run_legacy_vpa_roles(
    self,
    frame: KlineFrame,
    cancel_token: CancelToken,
    on_event: Callable[[OrchestratorEvent], None],
    *,
    mode: str,
    configured_mode: str,
    on_stage1_reasoning: Callable[[str], None] | None,
    on_stage1_content: Callable[[str], None] | None,
    on_stage2_reasoning: Callable[[str], None] | None,
    on_stage2_content: Callable[[str], None] | None,
    on_stage_prompt: Callable[[str, str, str], None] | None,
    on_stage2_files: Callable[[list[str]], None] | None,
    previous_record: AnalysisRecord | None,
    incremental_new_bar_count: int | None,
    htf_context: dict[str, Any] | None,
    frozen_vpa_catalog: dict[str, Any] | None,
    backend_fallback_context: dict[str, Any] | None,
    monitoring_task_id: str | None,
    history_context_version: str | None,
) -> AnalysisRecord:
    """Run PA, independent VPA evidence, and a bounded joint arbiter."""
    from pa_agent.ai.json_validator import JsonValidator
    from pa_agent.ai.vpa_measurements import (
        build_vpa_evidence_catalog,
        validate_frozen_vpa_catalog,
    )
    from pa_agent.data.snapshot_bundle import build_snapshot_bundle

    assert self._settings is not None
    preflight_record = _build_empty_record(
        frame,
        self._settings,
        htf_context=htf_context,
        prompt_dir=self._runtime_prompt_dir(),
        monitoring_task_id=monitoring_task_id,
        take_profit_policy=self.take_profit_policy,
    )
    if backend_fallback_context:
        preflight_record = preflight_record.model_copy(
            update={
                "role_runtime": {
                    **copy.deepcopy(preflight_record.role_runtime),
                    "backend_fallback": copy.deepcopy(
                        backend_fallback_context
                    ),
                }
            }
        )
    if cancel_token.is_set():
        preflight_record = preflight_record.model_copy(
            update={
                "run_outcome": RunOutcome(
                    status="cancelled",
                    official_path="none",
                    requested_vpa_mode=configured_mode,
                    effective_vpa_mode=mode,
                    reason="cancelled_before_preflight",
                ).model_dump()
            }
        )
        self._persist_partial(preflight_record, "user_cancelled", on_event)
        on_event(OrchestratorEvent.Cancelled)
        return preflight_record

    snapshot_bundle = build_snapshot_bundle(
        frame,
        htf_context,
        expected_identity=getattr(frame, "data_metadata", {}),
        captured_at_ms=getattr(frame, "snapshot_ts_local_ms", None),
    )
    preflight = snapshot_bundle.data_quality
    preflight_record = preflight_record.model_copy(
        update={"data_quality": preflight.to_dict()}
    )
    if not preflight.ok:
        preflight_record = preflight_record.model_copy(
            update={
                "exception": {
                    "type": "insufficient_data",
                    "stage": "preflight",
                    "failed_check": preflight.failed_check,
                    "message": preflight.reason,
                },
                "run_outcome": RunOutcome(
                    status="unavailable_input",
                    official_path="none",
                    requested_vpa_mode=configured_mode,
                    effective_vpa_mode=mode,
                    reason=preflight.reason,
                ).model_dump(),
            }
        )
        self._persist_partial(preflight_record, "insufficient_data", on_event)
        on_event(OrchestratorEvent.InsufficientData)
        return preflight_record

    if frozen_vpa_catalog is not None:
        try:
            frozen_vpa_catalog = validate_frozen_vpa_catalog(
                frame,
                frozen_vpa_catalog,
            )
        except ValueError as exc:
            preflight_record = preflight_record.model_copy(
                update={
                    "exception": {
                        "type": "insufficient_data",
                        "stage": "preflight",
                        "failed_check": "frozen_vpa_catalog_mismatch",
                        "message": str(exc),
                    },
                    "run_outcome": RunOutcome(
                        status="unavailable_input",
                        official_path="none",
                        requested_vpa_mode=configured_mode,
                        effective_vpa_mode=mode,
                        reason=str(exc),
                    ).model_dump(),
                }
            )
            self._persist_partial(
                preflight_record,
                "frozen_vpa_catalog_mismatch",
                on_event,
            )
            on_event(OrchestratorEvent.InsufficientData)
            return preflight_record

    baseline_settings = self._settings.model_copy(deep=True)
    baseline_settings.analysis_pipeline = None
    baseline_settings.prompt.vpa_mode = "off"
    baseline_settings.prompt.vpa_enabled = False
    role_settings = self._settings.model_copy(deep=True)
    role_settings.prompt.vpa_mode = mode
    role_settings.prompt.vpa_enabled = True

    baseline_client, baseline_isolated = self._clone_role_client(
        baseline_settings.provider
    )
    baseline_backend = self._analysis_backend.bind_role(
        client=baseline_client,
        settings=baseline_settings,
    )
    vpa_client, vpa_isolated = self._clone_role_client(
        role_settings.provider
    )
    joint_client: Any | None = None
    joint_isolated = True
    if mode == "soft" and self._allow_research_joint:
        joint_client, joint_isolated = self._clone_role_client(
            role_settings.provider
        )

    def relay_baseline_event(event: OrchestratorEvent) -> None:
        if event != OrchestratorEvent.RecordSaved:
            on_event(event)

    baseline_runner = type(self)(
        client=baseline_client,
        analysis_backend=baseline_backend,
        assembler=self._assembler.clone_with_prompt_settings(
            baseline_settings.prompt
        ),
        router=self._router,
        validator=JsonValidator(
            baseline_settings,
            prompt_dir=self._runtime_prompt_dir(),
            take_profit_policy=self.take_profit_policy,
        ),
        pending_writer=SuppressedRecordWriter(),
        exp_reader=self._exp_reader,
        settings=baseline_settings,
        call_arm="pa",
        allow_provider_fallback=False,
        defer_execution_policy=True,
        allow_research_joint=False,
        profile_identity=self._profile_identity,
        execution_policy=self._execution_policy,
        take_profit_policy=self.take_profit_policy,
    )
    baseline = baseline_runner.submit(
        frame,
        cancel_token,
        relay_baseline_event,
        on_stage1_reasoning=on_stage1_reasoning,
        on_stage1_content=on_stage1_content,
        on_stage2_reasoning=on_stage2_reasoning,
        on_stage2_content=on_stage2_content,
        on_stage_prompt=on_stage_prompt,
        on_stage2_files=on_stage2_files,
        previous_record=previous_record,
        incremental_new_bar_count=incremental_new_bar_count,
        history_context_version=history_context_version,
        htf_context=htf_context,
        backend_fallback_context=backend_fallback_context,
    )
    if baseline.exception is not None or cancel_token.is_set():
        if cancel_token.is_set():
            baseline = baseline.model_copy(
                update={
                    "run_outcome": RunOutcome(
                        status="cancelled",
                        official_path="none",
                        requested_vpa_mode=configured_mode,
                        effective_vpa_mode=mode,
                        reason="cancelled_during_pa",
                    ).model_dump()
                }
            )
            reason = "user_cancelled"
        else:
            baseline_outcome = (
                baseline.run_outcome
                if isinstance(baseline.run_outcome, dict)
                else {}
            )
            baseline_status = str(
                baseline_outcome.get("status") or "internal_error"
            )
            if baseline_status not in {
                "unavailable_input",
                "unavailable_provider",
                "invalid_model_output",
                "internal_error",
            }:
                baseline_status = "internal_error"
            baseline = baseline.model_copy(
                update={
                    "run_outcome": RunOutcome(
                        status=baseline_status,
                        official_path="none",
                        requested_vpa_mode=configured_mode,
                        effective_vpa_mode=mode,
                        reason=(
                            str(baseline_outcome.get("reason") or "")
                            or "PA framework or PA-only decision failed"
                        ),
                    ).model_dump()
                }
            )
            reason = "pa_analysis_failed"
        self._persist_partial(baseline, reason, on_event)
        return baseline

    stage1 = copy.deepcopy(baseline.stage1_diagnosis or {})
    baseline_stage2 = copy.deepcopy(baseline.stage2_decision or {})
    hypotheses = compile_pa_handoff(stage1, baseline_stage2, frame)
    hypotheses_dict = hypotheses.model_dump()
    catalog = (
        copy.deepcopy(frozen_vpa_catalog)
        if frozen_vpa_catalog is not None
        else build_vpa_evidence_catalog(frame)
    )
    from pa_agent.ai.fact_catalog import analysis_snapshot_hash
    snapshot_hash = analysis_snapshot_hash(frame)
    role_assembler = self._assembler.clone_with_prompt_settings(
        role_settings.prompt,
        vpa_evidence_catalog=catalog,
    )
    role_calls: list[dict[str, Any]] = []
    role_audit: list[dict[str, Any]] = []
    role_replies: list[Any] = []
    if configured_mode == "soft" and mode == "shadow":
        role_audit.append(
            {
                "stage": "runtime_policy",
                "arm": "production",
                "code": "soft_not_promoted",
                "severity": "warning",
                "owner": "runtime_policy",
                "retry_policy": "never",
                "message": "Soft is research-only; production executed Shadow.",
            }
        )

    def execute_role(
        *,
        role: str,
        client: Any,
        schema: dict[str, Any],
        messages: list[dict[str, Any]],
        validate: Callable[[str], Any],
        agent_context: dict[str, Any],
    ) -> tuple[StructuredRoleResult | None, dict[str, Any] | None]:
        role_backend = self._analysis_backend.bind_role(
            client=client,
            settings=role_settings,
        )

        def call_api(current_messages: list[dict[str, Any]]) -> Any:
            profile = self._thinking_profile(role)
            attempt = 1 + sum(
                1
                for item in role_calls
                if item.get("arm") == role and item.get("stage") == role
            )
            try:
                result = role_backend.run(
                    AnalysisRoleRequest(
                        role=role,
                        messages=current_messages,
                        schema=schema,
                        thinking=profile.thinking,
                        reasoning_effort=profile.reasoning_effort,
                        snapshot_hash=snapshot_hash,
                        cutoff_ts_open=int(frame.bars[0].ts_open),
                        agent_context=agent_context,
                    ),
                    on_reasoning_token=None,
                    on_content_token=None,
                    cancel_token=cancel_token,
                )
            except ModelCallFailure as exc:
                failed = _call_attempt_entry(
                    arm=role,
                    stage=role,
                    attempt=attempt,
                    messages=current_messages,
                    status=_attempt_failure_status(exc),
                    error_type=exc.failure.kind,
                    backend_id=role_backend.backend_id,
                )
                failed["transport_attempts"] = [
                    dict(item) for item in exc.attempts
                ]
                role_calls.append(failed)
                raise
            reply = result.reply
            role_replies.append(reply)
            role_calls.append(
                _call_attempt_entry(
                    arm=role,
                    stage=role,
                    attempt=attempt,
                    messages=current_messages,
                    reply=reply,
                    backend_id=role_backend.backend_id,
                )
            )
            return reply

        try:
            result = run_structured_role(
                role=role,
                messages=messages,
                call_api=call_api,
                validate=validate,
                max_repairs=1,
            )
        except ModelCallFailure as exc:
            return None, self._provider_failure_payload(exc, stage=role)

        role_audit.extend(
            {
                "stage": role,
                "arm": role,
                **copy.deepcopy(event),
            }
            for event in result.validation_events
        )
        validation_result: Ok | ValidationError
        if result.ok:
            validation_result = Ok(result.obj or {})
        else:
            validation_result = ValidationError(
                category="c",
                stage=role,
                raw_text="",
                invalid_fields=list(result.hard_errors),
                message="; ".join(result.hard_errors),
            )
        _apply_validation_to_call_attempts(
            role_calls,
            arm=role,
            stage=role,
            validation_events=list(result.validation_events),
            result=validation_result,
        )
        if result.ok:
            return result, None
        return result, {
            "type": "validation_error",
            "stage": role,
            "category": "c",
            "message": "; ".join(result.hard_errors),
            "invalid_fields": list(result.hard_errors),
            "validation_attempts": len(result.replies),
        }

    def role_response_payload(
        result: StructuredRoleResult | None,
    ) -> list[dict[str, Any]]:
        if result is None:
            return []
        return [
            copy.deepcopy(getattr(reply, "raw", {}))
            for reply in result.replies
        ]

    def finish_cancelled(
        reason: str,
        *,
        vpa_report_obj: dict[str, Any] | None = None,
    ) -> AnalysisRecord:
        record = baseline.model_copy(
            update={
                "pa_hypotheses": copy.deepcopy(hypotheses_dict),
                "vpa_evidence": copy.deepcopy(vpa_report_obj),
                "run_outcome": RunOutcome(
                    status="cancelled",
                    official_path="none",
                    requested_vpa_mode=configured_mode,
                    effective_vpa_mode=mode,
                    reason=reason,
                ).model_dump(),
                "usage_total": _accumulate_usage_calls(
                    baseline.usage_total,
                    role_replies,
                ),
                "call_attempts": [
                    *copy.deepcopy(baseline.call_attempts),
                    *copy.deepcopy(role_calls),
                ],
                "validation_audit": [
                    *copy.deepcopy(baseline.validation_audit),
                    *copy.deepcopy(role_audit),
                ],
            }
        )
        self._persist_partial(record, "user_cancelled", on_event)
        on_event(OrchestratorEvent.Cancelled)
        return record

    def finish(
        *,
        status: str,
        official_path: str,
        official_stage2: dict[str, Any],
        vpa_result: StructuredRoleResult | None,
        vpa_report_obj: dict[str, Any] | None,
        joint_result: StructuredRoleResult | None,
        joint_envelope: dict[str, Any] | None,
        degradation_stage: str | None = None,
        degradation_reason: str | None = None,
    ) -> AnalysisRecord:
        threshold = int(
            getattr(
                getattr(self._settings, "general", None),
                "decision_confidence_threshold",
                0,
            )
        )
        executable_stage2 = _apply_confidence_threshold(
            official_stage2,
            threshold,
        )
        research_joint = bool(self._allow_research_joint and mode == "soft")
        joint_stage2 = (
            copy.deepcopy(joint_envelope.get("stage2_decision") or {})
            if research_joint and isinstance(joint_envelope, dict)
            else None
        )
        joint_semantic = copy.deepcopy(joint_envelope) if research_joint else None
        if isinstance(joint_semantic, dict):
            joint_semantic.pop("stage2_decision", None)
        completed_status = _completed_run_status(
            baseline,
            *role_audit,
        )
        effective_status = (
            completed_status
            if status == "completed"
            else status
        )
        joint_applicable = bool(
            hypotheses.candidate_ids
            and str(stage1.get("gate_result") or "unknown") == "proceed"
            and baseline_runner.initial_stage2_messages()
        )
        role_statuses = {
            "vpa": _role_execution_status(
                vpa_result,
                applicable=True,
                failed=degradation_stage == "vpa_evidence",
            )
        }
        if research_joint:
            role_statuses["joint"] = _role_execution_status(
                joint_result,
                applicable=joint_applicable,
                failed=degradation_stage == "joint_arbiter",
            )
        authority_violations = sorted(
            {
                str(violation)
                for event in role_audit
                if isinstance(event, dict)
                for violation in event.get("authority_violations", [])
                if str(violation).strip()
            }
        )
        reasoning_roles = ["stage1", "stage2", "vpa_evidence"]
        if research_joint:
            reasoning_roles.append("joint_arbiter")
        effective_calls = [
            *copy.deepcopy(baseline.call_attempts),
            *copy.deepcopy(role_calls),
        ]
        role_runtime = {
            **copy.deepcopy(baseline.role_runtime),
            "design": (
                "pa_vpa_joint_research_v1"
                if research_joint
                else "pa_vpa_shadow_v2"
            ),
            "same_frozen_input": True,
            "snapshot_hash": snapshot_hash,
            "pa_source_digest": hypotheses.source_digest,
            "entry_attempt_applicable": bool(hypotheses.candidate_ids),
            "official_path": official_path,
            "client_instances_isolated": bool(
                baseline_isolated and vpa_isolated and joint_isolated
            ),
            "provider_fallback_allowed": False,
            "authority_violations": authority_violations,
            "reasoning_profiles": {
                role: self._thinking_profile(role).to_dict()
                for role in reasoning_roles
            },
            "provider_effective_reasoning_profiles": {
                role: _effective_reasoning_profile(effective_calls, role)
                for role in reasoning_roles
            },
        }
        usage = _accumulate_usage_calls(
            baseline.usage_total,
            role_replies,
        )
        outcome = RunOutcome(
            status=effective_status,
            official_path=official_path,
            requested_vpa_mode=configured_mode,
            effective_vpa_mode=mode,
            degradation_stage=degradation_stage,
            reason=degradation_reason,
        ).model_dump()
        record = baseline.model_copy(
            update={
                "stage2_decision": executable_stage2,
                "pa_baseline_stage2": (
                    copy.deepcopy(baseline_stage2) if research_joint else None
                ),
                "joint_stage2": copy.deepcopy(joint_stage2),
                "pa_hypotheses": copy.deepcopy(hypotheses_dict),
                "vpa_catalog": copy.deepcopy(catalog),
                "vpa_evidence": copy.deepcopy(vpa_report_obj),
                "joint_decision": joint_semantic,
                "role_statuses": role_statuses,
                "role_runtime": role_runtime,
                "role_responses": {
                    "vpa_evidence": role_response_payload(vpa_result),
                    **(
                        {"joint_arbiter": role_response_payload(joint_result)}
                        if research_joint
                        else {}
                    ),
                },
                "run_outcome": outcome,
                "usage_total": usage,
                "call_attempts": effective_calls,
                "validation_audit": [
                    *copy.deepcopy(baseline.validation_audit),
                    *copy.deepcopy(role_audit),
                ],
                "exception": None,
            }
        )
        if not self._persist_full(record, on_event):
            return record
        on_event(OrchestratorEvent.RecordSaved)
        return record

    from pa_agent.ai.prompt_assembler import VpaPromptBuildError

    try:
        vpa_messages = [] if self._analysis_backend.backend_id == "codex_agent" else role_assembler.build_vpa_evidence_report(
            frame,
            stage1,
            hypotheses_dict,
            htf_context=htf_context,
        )
    except Exception as exc:  # VPA is optional after the official PA result.
        code = (
            exc.code
            if isinstance(exc, VpaPromptBuildError)
            else "vpa_prompt_build_failed"
        )
        if not isinstance(exc, VpaPromptBuildError):
            logger.exception("Unexpected VPA prompt build failure")
        role_audit.append(
            {
                "stage": "vpa_evidence",
                "arm": "vpa_evidence",
                "code": code,
                "category": "local_prompt_build",
                "severity": "error",
                "owner": "vpa_evidence",
                "retry_policy": "never",
                "message": str(exc),
            }
        )
        return finish(
            status="completed_with_warnings",
            official_path="pa_only",
            official_stage2=baseline_stage2,
            vpa_result=None,
            vpa_report_obj=None,
            joint_result=None,
            joint_envelope=None,
            degradation_stage="vpa_evidence",
            degradation_reason=f"{code}: {exc}",
        )
    from pa_agent.ai.prompt_assembler import VPA_KNOWLEDGE_MODULES
    from pa_agent.ai.vpa_context_profile import build_vpa_knowledge_context

    vpa_modules = build_vpa_knowledge_context(stage1).module_names
    vpa_knowledge_ids = [VPA_KNOWLEDGE_MODULES[name] for name in vpa_modules]
    vpa_pa_context_keys = (
        "spike_stage",
        "climax_risk",
        "market_phase",
        "transition_risk",
        "detected_patterns",
        "htf_context",
        "support_levels",
        "resistance_levels",
        "risk_warning",
        "bar_analysis",
        "pa_evidence",
        "gate_result",
    )
    vpa_agent_context = {
        "task_id": baseline.meta.run_id,
        "symbol": frame.symbol,
        "timeframe": frame.timeframe,
        "pa_hypotheses": copy.deepcopy(hypotheses_dict),
        "stage1_diagnosis": {
            key: copy.deepcopy(stage1[key])
            for key in vpa_pa_context_keys
            if key in stage1
        },
        "higher_timeframe_identity": (
            {
                key: htf_context.get(key)
                for key in ("timeframe", "status", "available", "reason")
                if key in htf_context
            }
            if isinstance(htf_context, dict)
            else None
        ),
        "vpa_catalog_id": catalog.get("catalog_id"),
        "vpa_data_status": copy.deepcopy(catalog.get("data_status")),
        "role_protocol": copy.deepcopy(_VPA_ROLE_PROTOCOL),
        "allowed_knowledge_ids": vpa_knowledge_ids,
        "role_evidence": copy.deepcopy(catalog),
    }
    vpa_result, vpa_failure = execute_role(
        role="vpa_evidence",
        client=vpa_client,
        schema=VPA_EVIDENCE_SCHEMA,
        messages=vpa_messages,
        validate=lambda raw: validate_vpa_evidence(
            raw,
            catalog=catalog,
            pa_hypotheses=hypotheses,
        ),
        agent_context=vpa_agent_context,
    )
    if cancel_token.is_set() or (vpa_failure or {}).get(
        "failure_kind"
    ) == "cancelled":
        return finish_cancelled("cancelled_during_vpa_evidence")
    if vpa_failure is not None or vpa_result is None or not vpa_result.ok:
        return finish(
            status="completed_with_warnings",
            official_path="pa_only",
            official_stage2=baseline_stage2,
            vpa_result=vpa_result,
            vpa_report_obj=None,
            joint_result=None,
            joint_envelope=None,
            degradation_stage="vpa_evidence",
            degradation_reason=(
                str((vpa_failure or {}).get("message") or "")
                or "VPA evidence role failed"
            ),
        )

    assert vpa_result.obj is not None
    vpa_report_obj = copy.deepcopy(vpa_result.obj["vpa_report"])
    vpa_report = VpaEvidenceReport.model_validate(vpa_report_obj)
    if mode != "soft" or not self._allow_research_joint:
        return finish(
            status="completed",
            official_path="pa_only",
            official_stage2=baseline_stage2,
            vpa_result=vpa_result,
            vpa_report_obj=vpa_report_obj,
            joint_result=None,
            joint_envelope=None,
        )

    gate_result = str(stage1.get("gate_result") or "unknown")
    if (
        gate_result != "proceed"
        or not baseline_runner.initial_stage2_messages()
        or not hypotheses.candidate_ids
    ):
        return finish(
            status="completed",
            official_path="pa_only",
            official_stage2=baseline_stage2,
            vpa_result=vpa_result,
            vpa_report_obj=vpa_report_obj,
            joint_result=None,
            joint_envelope=None,
        )

    try:
        joint_messages = [] if self._analysis_backend.backend_id == "codex_agent" else role_assembler.build_joint_decision(
            baseline_stage2,
            hypotheses_dict,
            vpa_report_obj,
        )
    except Exception as exc:  # Research Joint must not invalidate the PA arm.
        logger.exception("Unexpected Joint prompt build failure")
        role_audit.append(
            {
                "stage": "joint_arbiter",
                "arm": "joint_arbiter",
                "code": "joint_prompt_build_failed",
                "category": "local_prompt_build",
                "severity": "error",
                "owner": "joint_arbiter",
                "retry_policy": "never",
                "message": str(exc),
            }
        )
        return finish(
            status="degraded_pa_only",
            official_path="pa_only",
            official_stage2=baseline_stage2,
            vpa_result=vpa_result,
            vpa_report_obj=vpa_report_obj,
            joint_result=None,
            joint_envelope=None,
            degradation_stage="joint_arbiter",
            degradation_reason=f"joint_prompt_build_failed: {exc}",
        )
    enable_next_bar = bool(
        getattr(
            getattr(self._settings, "general", None),
            "enable_next_bar_prediction",
            False,
        )
    )
    joint_agent_context = {
        "task_id": baseline.meta.run_id,
        "symbol": frame.symbol,
        "timeframe": frame.timeframe,
        "stage1_diagnosis": copy.deepcopy(stage1),
        "pa_baseline_stage2": copy.deepcopy(baseline_stage2),
        "pa_hypotheses": copy.deepcopy(hypotheses_dict),
        "vpa_evidence": copy.deepcopy(vpa_report_obj),
        "router_manifest": copy.deepcopy(baseline.strategy_files_used),
        "role_protocol": {
            "contract_version": "joint_arbiter_agent_protocol_v1",
            "authority": "research_only_non_production",
            "baseline_rule": (
                "Neutral or insufficient VPA keeps the validated Brooks baseline."
            ),
            "allowed_effects": [
                "keep_brooks_baseline",
                "require_confirmation",
                "prefer_retest",
                "lower_confidence",
                "reject_current_attempt",
            ],
            "prohibitions": [
                "do_not_create_trade",
                "do_not_raise_confidence",
                "do_not_change_direction_setup_prices_win_rate_or_risk",
            ],
            "decision_effect_contract": {
                "keep_brooks_baseline": "decision_patch must be empty",
                "lower_confidence": "new confidence must be strictly below baseline and evidence-grounded",
                "confirmation_or_rejection": (
                    "require_confirmation, prefer_retest or reject_current_attempt "
                    "requires executable watch_points or invalidation_condition"
                ),
                "non_baseline_effect": (
                    "must cite validated VPA report evidence with a real relative-volume comparison"
                ),
            },
        },
        "allowed_knowledge_ids": [],
        "role_evidence": copy.deepcopy(catalog),
    }
    joint_result, joint_failure = execute_role(
        role="joint_arbiter",
        client=joint_client,
        schema=JOINT_DECISION_SCHEMA,
        messages=joint_messages,
        validate=lambda raw: validate_joint_decision(
            raw,
            baseline_stage2=baseline_stage2,
            stage1=stage1,
            pa_hypotheses=hypotheses,
            vpa_report=vpa_report,
            catalog=catalog,
            kline_frame=frame,
            skip_next_bar=not enable_next_bar,
            validator=(
                self._validator
                if isinstance(self._validator, JsonValidator)
                else None
            ),
        ),
        agent_context=joint_agent_context,
    )
    if cancel_token.is_set() or (joint_failure or {}).get(
        "failure_kind"
    ) == "cancelled":
        return finish_cancelled(
            "cancelled_during_joint_arbiter",
            vpa_report_obj=vpa_report_obj,
        )
    if (
        joint_failure is not None
        or joint_result is None
        or not joint_result.ok
    ):
        return finish(
            status="degraded_pa_only",
            official_path="pa_only",
            official_stage2=baseline_stage2,
            vpa_result=vpa_result,
            vpa_report_obj=vpa_report_obj,
            joint_result=joint_result,
            joint_envelope=None,
            degradation_stage="joint_arbiter",
            degradation_reason=(
                str((joint_failure or {}).get("message") or "")
                or "Joint arbiter failed"
            ),
        )

    assert joint_result.obj is not None
    joint_envelope = copy.deepcopy(joint_result.obj)
    official_path = "joint" if mode == "soft" else "pa_only"
    official_stage2 = (
        joint_envelope["stage2_decision"]
        if official_path == "joint"
        else baseline_stage2
    )
    return finish(
        status="completed",
        official_path=official_path,
        official_stage2=official_stage2,
        vpa_result=vpa_result,
        vpa_report_obj=vpa_report_obj,
        joint_result=joint_result,
        joint_envelope=joint_envelope,
    )
