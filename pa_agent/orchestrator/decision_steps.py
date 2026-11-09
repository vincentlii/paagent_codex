"""Routed Stage 2 decision step, with optional VPA input and unchanged Host authority."""
from __future__ import annotations

import copy
import json
import logging
from dataclasses import dataclass
from typing import Any, Callable

from pa_agent.ai.codex_analysis_backend import FullChainFallbackRequired
from pa_agent.ai.json_validator import Ok, ValidationError
from pa_agent.ai.provider_failures import ModelCallFailure
from pa_agent.ai.role_contracts import (
    RunOutcome,
)
from pa_agent.data.base import KlineFrame
from pa_agent.orchestrator.validation_retry import validate_with_retry
from pa_agent.records.schema import AnalysisRecord
from pa_agent.util.threading import CancelToken, OrchestratorEvent

logger = logging.getLogger("pa_agent.orchestrator.two_stage")

from pa_agent.orchestrator.pipeline_support import (
    _apply_validation_to_call_attempts,
    _validation_failure_status,
    _apply_confidence_threshold,
    _latency_ms_label,
    _enrich_stage2_validation_message,
    _emit_buffered_stream,
    _with_run_outcome,
    _completed_run_status,
    _accumulate_usage,
    _accumulate_usage_calls,
    _attempt_failure_status,
)
from pa_agent.orchestrator.call_ledger import CallAttemptLedger
from pa_agent.ai.higher_timeframe import serialize_agent_higher_timeframe_evidence

@dataclass(frozen=True)
class ValidatedDiagnosis:
    frame: KlineFrame
    record: AnalysisRecord
    stage1_json: dict
    messages: list[dict]
    reply: Any
    usage_calls: list[Any]
    assembler: Any
    catalog: Any

@dataclass(frozen=True)
class DecisionContext:
    mode: str
    joint_enabled: bool
    htf_context: dict | None
    previous_record: AnalysisRecord | None
    frozen_vpa_catalog: dict | None
    history_context_version: str | None

@dataclass(frozen=True)
class DecisionCallbacks:
    cancel_token: CancelToken
    on_event: Callable
    on_prompt: Callable | None
    on_files: Callable | None
    on_reasoning: Callable | None
    on_content: Callable | None


@dataclass(frozen=True)
class DecisionPreparation:
    strategy_files: list[str]
    knowledge_selection: dict[str, Any]
    direction: str
    prompt_settings: Any
    experience_entries: list[Any]


def _prepare_decision(self, frame: KlineFrame, stage1_for_stage2: dict) -> DecisionPreparation:
    """Select authorized knowledge and retrieve only causal experience."""
    if callable(self._router) and not hasattr(self._router, "route"):
        strategy_files = self._router(stage1_for_stage2)
    else:
        strategy_files = self._router.route(stage1_for_stage2)
    from pa_agent.ai.router import route_strategy_knowledge

    knowledge_selection = {
        name: source for name, source in route_strategy_knowledge(stage1_for_stage2).items()
        if name in strategy_files
    }

    cycle_position: str = stage1_for_stage2.get("cycle_position", "unknown")
    direction = str(stage1_for_stage2.get("direction", "") or "")
    patterns = stage1_for_stage2.get("detected_patterns") or []
    prompt_cfg = getattr(self._settings, "prompt", None) if self._settings else None
    max_exp = getattr(prompt_cfg, "experience_max_entries", 0) if prompt_cfg else 0
    max_chars = getattr(prompt_cfg, "experience_max_chars_per_entry", 400) if prompt_cfg else 400
    if max_exp <= 0:
        experience_entries = []
    elif hasattr(self._exp_reader, "read_for_stage2"):
        experience_entries = self._exp_reader.read_for_stage2(
            cycle_position,
            direction=direction,
            patterns=patterns,
            max_entries=max_exp,
            max_chars_per_entry=max_chars,
            as_of_ms=frame.data_metadata.get("analysis_as_of_ms"),
            source_identity=frame.data_metadata.get("source_identity"),
            timeframe=frame.timeframe,
            frozen_pool=frame.data_metadata.get("experience_pool"),
        )
    else:
        experience_entries = []  # Legacy readers cannot verify a causal boundary.
    return DecisionPreparation(
        strategy_files, knowledge_selection, direction, prompt_cfg, experience_entries,
    )


def _build_decision_request(
    self,
    diagnosis: ValidatedDiagnosis,
    context: DecisionContext,
    preparation: DecisionPreparation,
    record: AnalysisRecord,
    joint_report: Any,
    joint_catalog: dict | None,
) -> tuple[list[dict], dict[str, Any], bool]:
    """Build the Direct messages and the frozen role input from the same diagnosis."""
    frame = diagnosis.frame
    _enable_next_bar = bool(
        getattr(getattr(self._settings, "general", None), "enable_next_bar_prediction", False)
    )
    if self._analysis_backend.backend_id == "codex_agent":
        messages_s2 = []
    else:
        messages_s2 = diagnosis.assembler.build_stage2_continuation(
            frame=frame,
            stage1_messages=diagnosis.messages,
            stage1_reply_content=diagnosis.reply.content,
            stage1_json=diagnosis.stage1_json,
            strategy_files=preparation.strategy_files,
            experience_entries=preparation.experience_entries,
            decision_stance=record.meta.decision_stance,
            previous_record=context.previous_record,
            enable_next_bar_prediction=_enable_next_bar,
            provider_settings=getattr(self._settings, "provider", None),
            htf_context=context.htf_context,
            joint_stage2=context.joint_enabled,
            history_context_version=context.history_context_version,
        )
    self._initial_stage2_messages = copy.deepcopy(messages_s2)
    from pa_agent.ai.prompt_assembler import stage2_prompt_txt_files

    stage2_agent_context = {
        "task_id": record.meta.run_id,
        "symbol": frame.symbol,
        "timeframe": frame.timeframe,
        "stage1_diagnosis": copy.deepcopy(diagnosis.stage1_json),
        "router_manifest": list(preparation.strategy_files),
        "knowledge_selection": copy.deepcopy(preparation.knowledge_selection),
        "decision_stance": record.meta.decision_stance,
        "higher_timeframe": serialize_agent_higher_timeframe_evidence(context.htf_context),
        "experience_entries": [
            entry.model_dump() if hasattr(entry, "model_dump") else dict(entry)
            for entry in preparation.experience_entries
        ],
        "role_protocol": diagnosis.assembler.build_stage2_agent_protocol(
            frame=frame,
            stage1_json=diagnosis.stage1_json,
            decision_stance=record.meta.decision_stance,
            previous_record=context.previous_record,
            enable_next_bar_prediction=_enable_next_bar,
            joint_stage2=context.joint_enabled,
            history_context_version=context.history_context_version,
        ),
        "allowed_knowledge_ids": stage2_prompt_txt_files(
            preparation.strategy_files,
            direction=preparation.direction,
            load_full_strategy_library=bool(
                getattr(preparation.prompt_settings, "stage2_load_full_strategy_library", False)
            ),
            review_knowledge_ids=frozenset(
                name for name, source in preparation.knowledge_selection.items() if "review" in source["purpose"]
            ),
        ),
    }

    if context.joint_enabled:
        joint_guidance = (
            "联合 Stage 2：保持 validated Stage 1 与 Brooks Router 不变，结合已验收 VPA 报告直接选择最终方案。"
            "不是先生成 PA baseline 再改单；比较最多三项有意义方案与等待，不强凑数量。"
            "VPA 背景支持不等于即时入场支持；数据不足的完整报告可明确仅价格依据。"
            "交易概率是未校准联合主观先验，不对旧 PA 胜率机械加减。结构 stop、TP1 与限价可达性须独立论证。"
            "本次输出使用 pa_vpa_stage2_draft_v1，替代旧 PA Draft 版本；其余 PA 规则和唯一 Host 校验不变。"
        )
        stage2_agent_context["role_protocol"]["joint_guidance"] = joint_guidance
        stage2_agent_context["pa_hypotheses"] = copy.deepcopy(record.pa_hypotheses)
        stage2_agent_context["vpa_evidence"] = joint_report.model_dump(mode="json")
        stage2_agent_context["vpa_catalog_id"] = joint_catalog["catalog_id"]
        messages_s2.append({"role": "user", "content": joint_guidance + "\n" + json.dumps({
            "vpa_report": joint_report.model_dump(mode="json"),
        }, ensure_ascii=False)})
        self._initial_stage2_messages = copy.deepcopy(messages_s2)
    return messages_s2, stage2_agent_context, _enable_next_bar


def _log_predictions(stage2_json: dict, enabled: bool) -> None:
    _pred = stage2_json if isinstance(stage2_json, dict) else {}
    _nb_pred = _pred.get("next_bar_prediction")
    if not enabled:
        logger.info("next_bar_prediction omitted (feature disabled)")
    elif isinstance(_nb_pred, dict):
        if _nb_pred.get("unpredictable"):
            logger.info("next_bar_prediction direction=null probs=null/null/null unpredictable=true")
        else:
            _probs = _nb_pred.get("probabilities") or {}
            logger.info(
                "next_bar_prediction direction=%s probs=%s/%s/%s unpredictable=false",
                _nb_pred.get("direction"),
                _probs.get("bullish"),
                _probs.get("bearish"),
                _probs.get("neutral"),
            )
    else:
        logger.info("next_bar_prediction absent from stage2 response")

    _nc_pred = _pred.get("next_cycle_prediction")
    if isinstance(_nc_pred, dict):
        if _nc_pred.get("unpredictable"):
            logger.info("next_cycle_prediction cycle=null unpredictable=true")
        else:
            logger.info(
                "next_cycle_prediction cycle=%s direction=%s unpredictable=false",
                _nc_pred.get("cycle"),
                _nc_pred.get("direction"),
            )
    else:
        logger.info("next_cycle_prediction absent from stage2 response")


def run_decision(self, diagnosis: ValidatedDiagnosis, context: DecisionContext,
                 callbacks: DecisionCallbacks) -> AnalysisRecord:
    frame, record = diagnosis.frame, diagnosis.record
    stage1_for_stage2 = diagnosis.stage1_json
    reply_s1 = diagnosis.reply
    diagnosis_fields = {
        "stage1_messages": diagnosis.messages,
        "stage1_response": reply_s1.raw,
        "stage1_diagnosis": stage1_for_stage2,
    }
    s1_usage_calls = diagnosis.usage_calls
    run_assembler, analysis_catalog = diagnosis.assembler, diagnosis.catalog
    frozen_snapshot_hash, frozen_cutoff_ts_open = analysis_catalog.snapshot_hash, int(frame.bars[0].ts_open)
    mode, joint_enabled = context.mode, context.joint_enabled
    joint_report = joint_catalog = None
    cancel_token, on_event = callbacks.cancel_token, callbacks.on_event
    on_stage_prompt, on_stage2_files = callbacks.on_prompt, callbacks.on_files
    on_stage2_reasoning, on_stage2_content = callbacks.on_reasoning, callbacks.on_content
    call_arm = self._call_arm
    ledger = CallAttemptLedger(backend_id=self._analysis_backend.backend_id, arm=call_arm, calls=record.call_attempts)
    call_attempts, _append_call = ledger.calls, ledger.append
    preparation = _prepare_decision(self, frame, stage1_for_stage2)
    strategy_files = preparation.strategy_files
    experience_entries = preparation.experience_entries

    # ── Step 12: Pre-Stage-2 cancel check ────────────────────────────────
    if cancel_token.is_set():
        record = record.model_copy(
            update={
                **diagnosis_fields,
                "strategy_files_used": strategy_files,
                "experience_loaded": [
                    e.model_dump() if hasattr(e, "model_dump") else dict(e)
                    for e in experience_entries
                ],
                "usage_total": _accumulate_usage(record.usage_total, reply_s1),
            }
        )
        record = _with_run_outcome(
            record,
            status="cancelled",
            requested_vpa_mode=mode,
            reason="cancelled_before_stage2",
        )
        self._persist_partial(record, "user_cancelled", on_event)
        on_event(OrchestratorEvent.Cancelled)
        return record

    # ── Step 13: Stage 2 started ──────────────────────────────────────────
    on_event(OrchestratorEvent.Stage2Started)
    if on_stage2_files is not None:
        on_stage2_files(list(strategy_files))

    gate_result = str(stage1_for_stage2.get("gate_result", "proceed")).lower()
    if gate_result in ("wait", "unknown"):
        from pa_agent.ai.decision_tree import build_stage2_gate_wait_response

        if on_stage_prompt is not None:
            on_stage_prompt("stage2", "", "（阶段一闸门未通过，跳过阶段二模型调用）")
        short_msg = (
            f"阶段一 gate_result={gate_result}，程序已短路生成阶段二结果，"
            "未向模型发起请求。\n"
        )
        _emit_buffered_stream(short_msg, on_stage2_content)

        stage2_json = build_stage2_gate_wait_response(stage1_for_stage2)
        on_event(OrchestratorEvent.Stage2Done)
        logger.info("next_bar_prediction direction=null probs=null/null/null unpredictable=true (gate short-circuit)")
        usage_total = _accumulate_usage(record.usage_total, reply_s1)
        record = record.model_copy(
            update={
                **diagnosis_fields,
                "stage2_messages": [],
                "stage2_response": None,
                "stage2_decision": stage2_json,
                "strategy_files_used": strategy_files,
                "experience_loaded": [
                    e.model_dump() if hasattr(e, "model_dump") else dict(e)
                    for e in experience_entries
                ],
                "usage_total": usage_total,
                "exception": None,
                "run_outcome": RunOutcome(
                    status=_completed_run_status(record),
                    official_path="pa_only",
                    requested_vpa_mode=mode,
                ).model_dump(),
            }
        )
        if not self._persist_full(record, on_event):
            return record
        on_event(OrchestratorEvent.RecordSaved)
        return record

    if joint_enabled:
        record = record.model_copy(update={
            **diagnosis_fields, "strategy_files_used": strategy_files,
        })
        record, joint_report, joint_catalog = self._run_predecision_vpa(
            record, frame, cancel_token, on_event, run_assembler,
            frozen_vpa_catalog=context.frozen_vpa_catalog, htf_context=context.htf_context,
        )
        call_attempts = list(record.call_attempts)
        ledger.calls = call_attempts
        if joint_report is None:
            return record

    messages_s2, stage2_agent_context, _enable_next_bar = _build_decision_request(
        self, diagnosis, context, preparation, record, joint_report, joint_catalog,
    )

    # ── Step 15: Call AI for Stage 2 ──────────────────────────────────────
    logger.debug("\n" + "="*80)
    logger.debug("【Stage 2 发送的完整 Prompt】")
    logger.debug("="*80)
    for msg in messages_s2:
        role = msg.get("role", "?").upper()
        content = msg.get("content", "")
        logger.debug("\n--- [%s] ---\n%s", role, content)
    logger.debug("="*80 + "\n")

    # Notify conversation tab of the prompt being sent
    if on_stage_prompt is not None:
        s2_system = next((m.get("content", "") for m in messages_s2 if m.get("role") == "system"), "")
        s2_user = next((m.get("content", "") for m in reversed(messages_s2) if m.get("role") == "user"), "")
        on_stage_prompt("stage2", s2_system, s2_user)

    s2_streamed_reasoning = False
    s2_streamed_content = False

    def _on_s2_reasoning(chunk: str) -> None:
        nonlocal s2_streamed_reasoning
        s2_streamed_reasoning = True
        if on_stage2_reasoning is not None:
            on_stage2_reasoning(chunk)

    def _on_s2_content(chunk: str) -> None:
        nonlocal s2_streamed_content
        s2_streamed_content = True
        if on_stage2_content is not None:
            on_stage2_content(chunk)

    _s2_thinking, _s2_effort = self._thinking_params("stage2")
    try:
        reply_s2 = self._stream_chat_resilient(
            messages_s2,
            stage="stage2",
            on_reasoning_token=_on_s2_reasoning,
            on_content_token=_on_s2_content,
            cancel_token=cancel_token,
            thinking=_s2_thinking,
            reasoning_effort=_s2_effort,
            stage_label="Stage 2",
            on_attempt_error=lambda exc: _append_call(
                "stage2",
                messages_s2,
                reply=getattr(exc, "role_reply", None),
                failure_metadata=getattr(exc, "analysis_attempt", None),
                status=_attempt_failure_status(exc),
                error_type=type(exc).__name__,
            ),
            snapshot_hash=frozen_snapshot_hash,
            cutoff_ts_open=frozen_cutoff_ts_open,
            agent_context=stage2_agent_context,
        )
    except FullChainFallbackRequired:
        raise
    except ModelCallFailure as exc:
        if exc.failure.kind == "cancelled":
            record = record.model_copy(
                update={
                    **diagnosis_fields,
                    "stage2_messages": messages_s2,
                    "call_attempts": copy.deepcopy(call_attempts),
                    "strategy_files_used": strategy_files,
                    "experience_loaded": [
                        e.model_dump() if hasattr(e, "model_dump") else dict(e)
                        for e in experience_entries
                    ],
                    "usage_total": _accumulate_usage(
                        record.usage_total,
                        reply_s1,
                    ),
                }
            )
            record = _with_run_outcome(
                record,
                status="cancelled",
                requested_vpa_mode=mode,
                reason="cancelled_during_stage2",
            )
            self._persist_partial(record, "user_cancelled", on_event)
            on_event(OrchestratorEvent.Cancelled)
            return record
        if exc.failure.kind == "role_stopped":
            logger.info("Stage 2 analysis role stopped: %s", exc)
        else:
            logger.warning("Stage 2 provider failure (%s): %s", exc.failure.kind, exc)
        record = record.model_copy(
            update={
                **diagnosis_fields,
                "stage2_messages": messages_s2,
                "call_attempts": copy.deepcopy(call_attempts),
                "strategy_files_used": strategy_files,
                "experience_loaded": [
                    e.model_dump() if hasattr(e, "model_dump") else dict(e)
                    for e in experience_entries
                ],
                "usage_total": _accumulate_usage(record.usage_total, reply_s1),
                "exception": self._provider_failure_payload(exc, stage="stage2"),
            }
        )
        record = _with_run_outcome(
            record,
            status="unavailable_provider",
            requested_vpa_mode=mode,
            reason=str(exc),
        )
        self._persist_partial(record, "provider_error", on_event)
        on_event(OrchestratorEvent.Stage2Failed)
        return record

    _append_call("stage2", messages_s2, reply=reply_s2)
    record = record.model_copy(
        update={"call_attempts": copy.deepcopy(call_attempts)}
    )

    if not s2_streamed_reasoning and reply_s2.reasoning_content:
        _emit_buffered_stream(reply_s2.reasoning_content, on_stage2_reasoning)
    if not s2_streamed_content and reply_s2.content:
        _emit_buffered_stream(reply_s2.content, on_stage2_content)

    # ── Step 16: Post-Stage-2-call cancel check ───────────────────────────
    if cancel_token.is_set():
        call_attempts[-1]["status"] = "cancelled"
        record = record.model_copy(
            update={
                **diagnosis_fields,
                "stage2_messages": messages_s2,
                "stage2_response": reply_s2.raw,
                "call_attempts": copy.deepcopy(call_attempts),
                "strategy_files_used": strategy_files,
                "experience_loaded": [
                    e.model_dump() if hasattr(e, "model_dump") else dict(e)
                    for e in experience_entries
                ],
                "usage_total": _accumulate_usage(
                    _accumulate_usage(record.usage_total, reply_s1),
                    reply_s2,
                ),
            }
        )
        record = _with_run_outcome(
            record,
            status="cancelled",
            requested_vpa_mode=mode,
            reason="cancelled_after_stage2",
        )
        self._persist_partial(record, "user_cancelled", on_event)
        on_event(OrchestratorEvent.Cancelled)
        return record

    # ── Step 17: Validate Stage 2 ─────────────────────────────────────────
    logger.debug("\n" + "="*80)
    logger.debug("【Stage 2 AI 完整响应】")
    logger.debug("="*80)
    logger.debug(reply_s2.content)
    if reply_s2.reasoning_content:
        logger.debug("\n--- [思考过程] ---\n%s", reply_s2.reasoning_content)
    logger.debug(
        "\n--- [Token 用量] prompt=%s completion=%s latency=%s ---",
        reply_s2.usage.prompt_tokens,
        reply_s2.usage.completion_tokens,
        _latency_ms_label(reply_s2.latency_ms),
    )
    logger.debug("="*80 + "\n")

    s2_usage_calls: list[Any] = [reply_s2]

    def _call_s2_retry(msgs: list[dict]) -> Any:
        nonlocal s2_streamed_reasoning, s2_streamed_content
        on_event(OrchestratorEvent.Stage2Retry)
        s2_streamed_reasoning = False
        s2_streamed_content = False
        r = self._stream_chat_resilient(
            msgs,
            stage="stage2",
            on_reasoning_token=_on_s2_reasoning,
            on_content_token=_on_s2_content,
            cancel_token=cancel_token,
            thinking=_s2_thinking,
            reasoning_effort=_s2_effort,
            stage_label="Stage 2 repair",
            on_attempt_error=lambda exc: _append_call(
                "stage2",
                msgs,
                reply=getattr(exc, "role_reply", None),
                failure_metadata=getattr(exc, "analysis_attempt", None),
                status=_attempt_failure_status(exc),
                error_type=type(exc).__name__,
            ),
            snapshot_hash=frozen_snapshot_hash,
            cutoff_ts_open=frozen_cutoff_ts_open,
            agent_context=stage2_agent_context,
        )
        if not s2_streamed_reasoning and r.reasoning_content:
            _emit_buffered_stream(r.reasoning_content, on_stage2_reasoning)
        if not s2_streamed_content and r.content:
            _emit_buffered_stream(r.content, on_stage2_content)
        s2_usage_calls.append(r)
        _append_call("stage2", msgs, reply=r)
        return r

    try:
        vr_s2 = validate_with_retry(
            stage="stage2",
            messages=messages_s2,
            reply=reply_s2,
            validator=self._validator,
            validation_settings=self._validation_settings(),
            validate_kwargs={
                "kline_frame": frame,
                "stage1_json": stage1_for_stage2,
                "skip_next_bar": not _enable_next_bar,
                "analysis_fact_catalog": analysis_catalog,
                **({"joint_vpa_report": joint_report, "joint_vpa_catalog": joint_catalog} if joint_enabled else {}),
            },
            call_api=_call_s2_retry,
            provider_settings=getattr(self._settings, "provider", None),
        )
    except FullChainFallbackRequired:
        raise
    except ModelCallFailure as exc:
        failure = self._provider_failure_payload(exc, stage="stage2")
        failure["phase"] = "validation_retry"
        record = record.model_copy(
            update={
                **diagnosis_fields,
                "stage2_messages": messages_s2,
                "stage2_response": reply_s2.raw,
                "call_attempts": copy.deepcopy(call_attempts),
                "strategy_files_used": strategy_files,
                "experience_loaded": [
                    e.model_dump() if hasattr(e, "model_dump") else dict(e)
                    for e in experience_entries
                ],
                "usage_total": _accumulate_usage(
                    _accumulate_usage(record.usage_total, reply_s1),
                    reply_s2,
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
            on_event(OrchestratorEvent.Stage2Failed)
        return record
    messages_s2 = vr_s2.canonical_messages
    _apply_validation_to_call_attempts(
        call_attempts,
        arm=call_arm,
        stage="stage2",
        validation_events=vr_s2.validation_events or [],
        result=vr_s2.result,
    )
    record = record.model_copy(
        update={
            "call_attempts": copy.deepcopy(call_attempts),
            "validation_audit": [
                *record.validation_audit,
                *[
                    {"stage": "stage2", **event}
                    for event in (vr_s2.validation_events or [])
                ],
            ]
        }
    )
    reply_s2 = vr_s2.reply
    result_s2 = vr_s2.result
    if vr_s2.attempts > 1 and not isinstance(result_s2, ValidationError):
        logger.info("Stage 2 validation succeeded after %d attempt(s)", vr_s2.attempts)

    if isinstance(result_s2, ValidationError):
        err = result_s2
        err_message = _enrich_stage2_validation_message(err, reply_s2)
        logger.warning(
            "Stage 2 validation failed: category=%s message=%s",
            err.category,
            err_message,
        )
        record = record.model_copy(
            update={
                **diagnosis_fields,
                "stage2_messages": messages_s2,
                "stage2_response": reply_s2.raw,
                "strategy_files_used": strategy_files,
                "experience_loaded": [
                    e.model_dump() if hasattr(e, "model_dump") else dict(e)
                    for e in experience_entries
                ],
                "usage_total": _accumulate_usage_calls(
                    _accumulate_usage_calls(record.usage_total, s1_usage_calls),
                    s2_usage_calls,
                ),
                "exception": {
                    "type": "provider_error" if err.category == "e" else "validation_error",
                    "stage": "stage2",
                    "category": err.category,
                    "message": err_message,
                    "code": err.code,
                    "missing_fields": err.missing_fields,
                    "invalid_fields": err.invalid_fields,
                    "raw_text": err.raw_text,
                    "parse_position": err.parse_position,
                    "validation_attempts": vr_s2.attempts,
                },
            }
        )
        record = _with_run_outcome(
            record,
            status=_validation_failure_status(err),
            requested_vpa_mode=mode,
            reason=err_message,
        )
        self._persist_partial(record, f"stage2_{err.category}", on_event)
        on_event(OrchestratorEvent.Stage2Failed)
        return record

    # Validation passed
    assert isinstance(result_s2, Ok)
    stage2_json: dict = result_s2.obj
    if not _enable_next_bar and isinstance(stage2_json, dict):
        stage2_json = copy.deepcopy(stage2_json)
        stage2_json.pop("next_bar_prediction", None)
    if not self._defer_execution_policy:
        stage2_json = _apply_confidence_threshold(
            stage2_json,
            int(
                getattr(
                    getattr(self._settings, "general", None),
                    "decision_confidence_threshold",
                    0,
                )
            ),
        )

    # ── Step 19: Stage 2 done ─────────────────────────────────────────────
    on_event(OrchestratorEvent.Stage2Done)

    _log_predictions(stage2_json, _enable_next_bar)

    # ── Step 20: Build final record ───────────────────────────────────────
    usage_total = _accumulate_usage_calls(
        _accumulate_usage_calls(record.usage_total, s1_usage_calls),
        s2_usage_calls,
    )
    record = record.model_copy(
        update={
            **diagnosis_fields,
            "stage2_messages": messages_s2,
            "stage2_response": reply_s2.raw,
            "stage2_decision": stage2_json,
            "strategy_files_used": strategy_files,
            "experience_loaded": [
                e.model_dump() if hasattr(e, "model_dump") else dict(e)
                for e in experience_entries
            ],
            "usage_total": usage_total,
            "exception": None,
            "run_outcome": RunOutcome(
                status=_completed_run_status(record),
                official_path="pa_only",
                requested_vpa_mode=mode,
            ).model_dump(),
        }
    )

    # ── Step 22: Persist full record ──────────────────────────────────────
    if not self._persist_full(record, on_event):
        return record

    # ── Step 23: Record saved event ───────────────────────────────────────
    on_event(OrchestratorEvent.RecordSaved)

    # ── Step 24: Return ───────────────────────────────────────────────────
    return record
