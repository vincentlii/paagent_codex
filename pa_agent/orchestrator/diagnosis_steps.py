"""Frozen input preparation and PA diagnosis; dispatches only a validated artifact."""
from __future__ import annotations

import copy
import logging
from dataclasses import dataclass
from typing import Any, Callable

from pa_agent.ai.codex_analysis_backend import FullChainFallbackRequired
from pa_agent.ai.json_validator import Ok, ValidationError
from pa_agent.ai.provider_failures import ModelCallFailure
from pa_agent.data.base import KlineFrame
from pa_agent.orchestrator.validation_retry import validate_with_retry
from pa_agent.records.schema import AnalysisRecord
from pa_agent.records.projection import analysis_model_identity
from pa_agent.util.threading import CancelToken, OrchestratorEvent

logger = logging.getLogger("pa_agent.orchestrator.two_stage")

from pa_agent.orchestrator.pipeline_support import (
    _apply_validation_to_call_attempts,
    _validation_failure_status,
    _latency_ms_label,
    _enrich_stage1_validation_message,
    _emit_buffered_stream,
    _build_empty_record,
    _with_run_outcome,
    _accumulate_usage,
    _accumulate_usage_calls,
    _attempt_failure_status,
)
from pa_agent.orchestrator.call_ledger import CallAttemptLedger
from pa_agent.orchestrator.decision_steps import run_decision, ValidatedDiagnosis, DecisionContext, DecisionCallbacks

@dataclass(frozen=True)
class AnalysisInputs:
    mode: str
    pipeline: Any
    joint_enabled: bool
    previous_record: AnalysisRecord | None
    incremental_new_bar_count: int | None
    htf_context: dict | None
    frozen_vpa_catalog: dict | None
    backend_fallback_context: dict | None
    monitoring_task_id: str | None
    history_context_version: str | None

@dataclass(frozen=True)
class AnalysisCallbacks:
    cancel_token: CancelToken
    on_event: Callable
    on_stage1_reasoning: Callable | None
    on_stage1_content: Callable | None
    on_stage2_reasoning: Callable | None
    on_stage2_content: Callable | None
    on_stage_prompt: Callable | None
    on_stage2_files: Callable | None


def _initialize_record(
    self, frame: KlineFrame, inputs: AnalysisInputs,
) -> AnalysisRecord:
    """Bind the partial record to the settings and actual backend identity."""
    record = _build_empty_record(
        frame,
        self._settings,
        htf_context=inputs.htf_context,
        prompt_dir=self._runtime_prompt_dir(),
        monitoring_task_id=inputs.monitoring_task_id,
        take_profit_policy=self.take_profit_policy,
    )
    backend_runtime_identity = getattr(
        self._analysis_backend, "runtime_identity", {}
    )
    record = record.model_copy(
        update={
            "role_runtime": {
                **copy.deepcopy(record.role_runtime),
                "analysis_backend": self._analysis_backend.backend_id,
                "analysis_backend_identity": copy.deepcopy(
                    dict(backend_runtime_identity or {})
                ),
                "analysis_profile_fingerprint": self._profile_identity.get(
                    "profile_fingerprint"
                ),
            }
        }
    )
    record.role_runtime.update(analysis_model_identity(record))
    if inputs.backend_fallback_context:
        record = record.model_copy(
            update={
                "role_runtime": {
                    **copy.deepcopy(record.role_runtime),
                    "backend_fallback": copy.deepcopy(
                        inputs.backend_fallback_context
                    ),
                }
            }
        )
    return record


def _build_diagnosis_request(
    self, frame: KlineFrame, run_assembler, record: AnalysisRecord, inputs: AnalysisInputs,
) -> tuple[list[dict], dict[str, Any]]:
    """Prepare price-only messages and role input for the frozen snapshot."""
    previous_record = inputs.previous_record
    incremental_new_bar_count = inputs.incremental_new_bar_count
    htf_context = inputs.htf_context
    # Resolve analysis mode from settings (default: original)
    analysis_mode = "original"
    if self._settings is not None:
        analysis_mode = str(
            getattr(self._settings.general, "analysis_mode", "original") or "original"
        )

    if self._analysis_backend.backend_id == "codex_agent":
        messages_s1 = []
    elif previous_record is not None and incremental_new_bar_count is not None:
        messages_s1 = run_assembler.build_incremental_stage1(
            frame,
            previous_record,
            incremental_new_bar_count,
            analysis_mode=analysis_mode,
            provider_settings=getattr(self._settings, "provider", None),
            htf_context=htf_context,
        )
    else:
        messages_s1 = run_assembler.build_stage1(
            frame,
            analysis_mode=analysis_mode,
            htf_context=htf_context,
        )
    from pa_agent.ai.higher_timeframe import serialize_agent_higher_timeframe_evidence
    from pa_agent.ai.prompt_assembler import stage1_prompt_txt_files

    previous_context = None
    if previous_record is not None:
        from pa_agent.ai.vpa_sanitizer import price_only_history
        previous_context = {
            "stage1_diagnosis": price_only_history(previous_record.stage1_diagnosis),
            "stage2_decision": price_only_history(previous_record.stage2_decision),
        }
    stage1_agent_context = {
        "task_id": record.meta.run_id,
        "symbol": frame.symbol,
        "timeframe": frame.timeframe,
        "analysis_mode": analysis_mode,
        "higher_timeframe": serialize_agent_higher_timeframe_evidence(htf_context),
        "previous_analysis": previous_context,
        "incremental_new_bar_count": incremental_new_bar_count,
        "role_protocol": run_assembler.build_stage1_agent_protocol(
            frame,
            analysis_mode=analysis_mode,
            incremental_new_bar_count=incremental_new_bar_count,
        ),
        "allowed_knowledge_ids": stage1_prompt_txt_files(),
    }
    return messages_s1, stage1_agent_context


def run_diagnosis(self, frame: KlineFrame, inputs: AnalysisInputs,
                  callbacks: AnalysisCallbacks) -> AnalysisRecord:
    mode, pipeline, joint_enabled = inputs.mode, inputs.pipeline, inputs.joint_enabled
    previous_record, incremental_new_bar_count = inputs.previous_record, inputs.incremental_new_bar_count
    htf_context, frozen_vpa_catalog = inputs.htf_context, inputs.frozen_vpa_catalog
    history_context_version = inputs.history_context_version
    cancel_token, on_event = callbacks.cancel_token, callbacks.on_event
    on_stage1_reasoning, on_stage1_content = callbacks.on_stage1_reasoning, callbacks.on_stage1_content
    on_stage2_reasoning, on_stage2_content = callbacks.on_stage2_reasoning, callbacks.on_stage2_content
    on_stage_prompt, on_stage2_files = callbacks.on_stage_prompt, callbacks.on_stage2_files
    record = _initialize_record(self, frame, inputs)
    call_arm = self._call_arm
    ledger = CallAttemptLedger(backend_id=self._analysis_backend.backend_id, arm=call_arm,
                               calls=record.call_attempts)
    call_attempts, _append_call = ledger.calls, ledger.append

    # ── Step 2: Pre-Stage-1 cancel check ─────────────────────────────────
    if cancel_token.is_set():
        record = _with_run_outcome(
            record,
            status="cancelled",
            requested_vpa_mode=mode,
            reason="cancelled_before_preflight",
        )
        self._persist_partial(record, "user_cancelled", on_event)
        on_event(OrchestratorEvent.Cancelled)
        return record

    # ── Step 2.5: Preflight data gate (before Stage1Started) ─────────────
    from pa_agent.data.snapshot_bundle import build_snapshot_bundle

    snapshot_bundle = build_snapshot_bundle(
        frame,
        htf_context,
        expected_identity=getattr(frame, "data_metadata", {}),
        captured_at_ms=getattr(frame, "snapshot_ts_local_ms", None),
    )
    pf = snapshot_bundle.data_quality
    record = record.model_copy(update={"data_quality": pf.to_dict()})
    if not pf.ok:
        record = record.model_copy(update={
            "exception": {
                "type": "insufficient_data",
                "stage": "preflight",
                "failed_check": pf.failed_check,
                "message": pf.reason,
            }
        })
        record = _with_run_outcome(
            record,
            status="unavailable_input",
            requested_vpa_mode=mode,
            reason=pf.reason,
        )
        self._persist_partial(record, "insufficient_data", on_event)
        on_event(OrchestratorEvent.InsufficientData)
        return record

    from pa_agent.ai.fact_catalog import build_analysis_fact_catalog

    analysis_catalog = build_analysis_fact_catalog(frame)
    frozen_snapshot_hash = analysis_catalog.snapshot_hash
    frozen_cutoff_ts_open = int(frame.bars[0].ts_open)
    run_assembler = self._assembler.clone_with_analysis_fact_catalog(analysis_catalog)
    if pipeline is not None:
        # Stage 1 remains price-only even when an old vpa_mode is present.
        pa_prompt = self._settings.prompt.model_copy(update={"vpa_mode": "off", "vpa_enabled": False})
        run_assembler = run_assembler.clone_with_prompt_settings(pa_prompt)

    # ── Step 3: Stage 1 started ───────────────────────────────────────────
    on_event(OrchestratorEvent.Stage1Started)

    messages_s1, stage1_agent_context = _build_diagnosis_request(
        self, frame, run_assembler, record, inputs,
    )

    # ── Step 5: Call AI for Stage 1 ───────────────────────────────────────
    logger.debug("\n" + "="*80)
    logger.debug("【Stage 1 发送的完整 Prompt】")
    logger.debug("="*80)
    for msg in messages_s1:
        role = msg.get("role", "?").upper()
        content = msg.get("content", "")
        logger.debug("\n--- [%s] ---\n%s", role, content)
    logger.debug("="*80 + "\n")

    # Notify conversation tab of the prompt being sent
    if on_stage_prompt is not None:
        s1_system = next((m.get("content", "") for m in messages_s1 if m.get("role") == "system"), "")
        s1_user = next((m.get("content", "") for m in messages_s1 if m.get("role") == "user"), "")
        on_stage_prompt("stage1", s1_system, s1_user)

    _s1_thinking, _s1_effort = self._thinking_params("stage1")
    s1_streamed_reasoning = False
    s1_streamed_content = False

    def _on_s1_reasoning(chunk: str) -> None:
        nonlocal s1_streamed_reasoning
        s1_streamed_reasoning = True
        if on_stage1_reasoning is not None:
            on_stage1_reasoning(chunk)

    def _on_s1_content(chunk: str) -> None:
        nonlocal s1_streamed_content
        s1_streamed_content = True
        if on_stage1_content is not None:
            on_stage1_content(chunk)

    try:
        reply_s1 = self._stream_chat_resilient(
            messages_s1,
            stage="stage1",
            on_reasoning_token=_on_s1_reasoning,
            on_content_token=_on_s1_content,
            cancel_token=cancel_token,
            thinking=_s1_thinking,
            reasoning_effort=_s1_effort,
            stage_label="Stage 1",
            on_attempt_error=lambda exc: _append_call(
                "stage1",
                messages_s1,
                reply=getattr(exc, "role_reply", None),
                failure_metadata=getattr(exc, "analysis_attempt", None),
                status=_attempt_failure_status(exc),
                error_type=type(exc).__name__,
            ),
            snapshot_hash=frozen_snapshot_hash,
            cutoff_ts_open=frozen_cutoff_ts_open,
            agent_context=stage1_agent_context,
        )
    except FullChainFallbackRequired:
        raise
    except ModelCallFailure as exc:
        if exc.failure.kind == "cancelled":
            record = _with_run_outcome(
                record,
                status="cancelled",
                requested_vpa_mode=mode,
                reason="cancelled_during_stage1",
            )
            self._persist_partial(record, "user_cancelled", on_event)
            on_event(OrchestratorEvent.Cancelled)
            return record
        if exc.failure.kind == "role_stopped":
            logger.info("Stage 1 analysis role stopped: %s", exc)
        else:
            logger.warning("Stage 1 provider failure (%s): %s", exc.failure.kind, exc)
        record = record.model_copy(
            update={
                "stage1_messages": messages_s1,
                "call_attempts": copy.deepcopy(call_attempts),
                "exception": self._provider_failure_payload(exc, stage="stage1"),
            }
        )
        record = _with_run_outcome(
            record,
            status="unavailable_provider",
            requested_vpa_mode=mode,
            reason=str(exc),
        )
        self._persist_partial(record, "provider_error", on_event)
        on_event(OrchestratorEvent.Stage1Failed)
        return record

    _append_call("stage1", messages_s1, reply=reply_s1)
    record = record.model_copy(
        update={"call_attempts": copy.deepcopy(call_attempts)}
    )

    if not s1_streamed_reasoning and reply_s1.reasoning_content:
        _emit_buffered_stream(reply_s1.reasoning_content, on_stage1_reasoning)
    if not s1_streamed_content and reply_s1.content:
        _emit_buffered_stream(reply_s1.content, on_stage1_content)

    # ── Step 6: Post-Stage-1-call cancel check ────────────────────────────
    if cancel_token.is_set():
        call_attempts[-1]["status"] = "cancelled"
        record = record.model_copy(
            update={
                "stage1_messages": messages_s1,
                "stage1_response": reply_s1.raw,
                "usage_total": _accumulate_usage(record.usage_total, reply_s1),
                "call_attempts": copy.deepcopy(call_attempts),
            }
        )
        record = _with_run_outcome(
            record,
            status="cancelled",
            requested_vpa_mode=mode,
            reason="cancelled_after_stage1",
        )
        self._persist_partial(record, "user_cancelled", on_event)
        on_event(OrchestratorEvent.Cancelled)
        return record

    # ── Step 7: Validate Stage 1 ──────────────────────────────────────────
    logger.debug("\n" + "="*80)
    logger.debug("【Stage 1 AI 完整响应】")
    logger.debug("="*80)
    logger.debug(reply_s1.content)
    if reply_s1.reasoning_content:
        logger.debug("\n--- [思考过程] ---\n%s", reply_s1.reasoning_content)
    logger.debug(
        "\n--- [Token 用量] prompt=%s completion=%s latency=%s ---",
        reply_s1.usage.prompt_tokens,
        reply_s1.usage.completion_tokens,
        _latency_ms_label(reply_s1.latency_ms),
    )
    logger.debug("="*80 + "\n")

    prev_s1: dict[str, Any] | None = None
    if previous_record is not None and int(incremental_new_bar_count or 0) > 0:
        prev_s1 = previous_record.stage1_diagnosis

    s1_usage_calls: list[Any] = [reply_s1]

    def _call_s1_retry(msgs: list[dict]) -> Any:
        nonlocal s1_streamed_reasoning, s1_streamed_content
        on_event(OrchestratorEvent.Stage1Retry)
        s1_streamed_reasoning = False
        s1_streamed_content = False
        r = self._stream_chat_resilient(
            msgs,
            stage="stage1",
            on_reasoning_token=_on_s1_reasoning,
            on_content_token=_on_s1_content,
            cancel_token=cancel_token,
            thinking=_s1_thinking,
            reasoning_effort=_s1_effort,
            stage_label="Stage 1 repair",
            on_attempt_error=lambda exc: _append_call(
                "stage1",
                msgs,
                reply=getattr(exc, "role_reply", None),
                failure_metadata=getattr(exc, "analysis_attempt", None),
                status=_attempt_failure_status(exc),
                error_type=type(exc).__name__,
            ),
            snapshot_hash=frozen_snapshot_hash,
            cutoff_ts_open=frozen_cutoff_ts_open,
            agent_context=stage1_agent_context,
        )
        if not s1_streamed_reasoning and r.reasoning_content:
            _emit_buffered_stream(r.reasoning_content, on_stage1_reasoning)
        if not s1_streamed_content and r.content:
            _emit_buffered_stream(r.content, on_stage1_content)
        s1_usage_calls.append(r)
        _append_call("stage1", msgs, reply=r)
        return r

    try:
        vr_s1 = validate_with_retry(
            stage="stage1",
            messages=messages_s1,
            reply=reply_s1,
            validator=self._validator,
            validation_settings=self._validation_settings(),
            validate_kwargs={
                "kline_frame": frame,
                "incremental_new_bar_count": int(
                    incremental_new_bar_count or 0
                ),
                "incremental_previous_stage1": prev_s1,
                "htf_context": htf_context,
                "analysis_fact_catalog": analysis_catalog,
            },
            call_api=_call_s1_retry,
            provider_settings=getattr(self._settings, "provider", None),
        )
    except FullChainFallbackRequired:
        raise
    except ModelCallFailure as exc:
        failure = self._provider_failure_payload(exc, stage="stage1")
        failure["phase"] = "validation_retry"
        record = record.model_copy(
            update={
                "stage1_messages": messages_s1,
                "stage1_response": reply_s1.raw,
                "call_attempts": copy.deepcopy(call_attempts),
                "usage_total": _accumulate_usage(
                    record.usage_total,
                    reply_s1,
                ),
                "exception": failure,
            }
        )
        record = _with_run_outcome(
            record,
            status=(
                "cancelled"
                if exc.failure.kind == "cancelled"
                else "unavailable_provider"
            ),
            requested_vpa_mode=mode,
            reason=str(exc),
        )
        if exc.failure.kind == "cancelled":
            self._persist_partial(record, "user_cancelled", on_event)
            on_event(OrchestratorEvent.Cancelled)
        else:
            self._persist_partial(record, "provider_error", on_event)
            on_event(OrchestratorEvent.Stage1Failed)
        return record
    messages_s1 = vr_s1.canonical_messages
    _apply_validation_to_call_attempts(
        call_attempts,
        arm=call_arm,
        stage="stage1",
        validation_events=vr_s1.validation_events or [],
        result=vr_s1.result,
    )
    record = record.model_copy(
        update={
            "call_attempts": copy.deepcopy(call_attempts),
            "validation_audit": [
                *record.validation_audit,
                *[
                    {"stage": "stage1", **event}
                    for event in (vr_s1.validation_events or [])
                ],
            ]
        }
    )
    reply_s1 = vr_s1.reply
    result_s1 = vr_s1.result
    if vr_s1.attempts > 1 and not isinstance(result_s1, ValidationError):
        logger.info("Stage 1 validation succeeded after %d attempt(s)", vr_s1.attempts)

    if isinstance(result_s1, ValidationError):
        err = result_s1
        err_message = _enrich_stage1_validation_message(err, reply_s1)
        logger.warning(
            "Stage 1 validation failed: category=%s message=%s",
            err.category,
            err_message,
        )
        record = record.model_copy(
            update={
                "stage1_messages": messages_s1,
                "stage1_response": reply_s1.raw,
                "usage_total": _accumulate_usage_calls(record.usage_total, s1_usage_calls),
                "exception": {
                    "type": "provider_error" if err.category == "e" else "validation_error",
                    "stage": "stage1",
                    "category": err.category,
                    "message": err_message,
                    "missing_fields": err.missing_fields,
                    "invalid_fields": err.invalid_fields,
                    "raw_text": err.raw_text,
                    "parse_position": err.parse_position,
                    "validation_attempts": vr_s1.attempts,
                },
            }
        )
        record = _with_run_outcome(
            record,
            status=_validation_failure_status(err),
            requested_vpa_mode=mode,
            reason=err_message,
        )
        self._persist_partial(record, f"stage1_{err.category}", on_event)
        on_event(OrchestratorEvent.Stage1Failed)
        return record

    # Validation passed — extract the parsed JSON
    assert isinstance(result_s1, Ok)
    stage1_json: dict = result_s1.obj

    # ── Step 9: Stage 1 done ──────────────────────────────────────────────
    on_event(OrchestratorEvent.Stage1Done)

    return run_decision(self,
        ValidatedDiagnosis(frame, record, stage1_json, messages_s1, reply_s1, s1_usage_calls,
                           run_assembler, analysis_catalog),
        DecisionContext(mode, joint_enabled, htf_context, previous_record, frozen_vpa_catalog,
                        history_context_version),
        DecisionCallbacks(cancel_token, on_event, on_stage_prompt, on_stage2_files,
                          on_stage2_reasoning, on_stage2_content))
