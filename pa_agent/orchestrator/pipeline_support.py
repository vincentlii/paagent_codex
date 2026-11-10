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
import hashlib
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Literal, Optional

if TYPE_CHECKING:
    from pa_agent.config.settings import Settings

from pa_agent.ai.json_validator import Ok, ValidationError
from pa_agent.ai.role_contracts import (
    PREDECISION_VPA_SCOPE,
    RunOutcome,
)
from pa_agent.data.base import KlineFrame
from pa_agent.orchestrator.role_call import StructuredRoleResult
from pa_agent.records.schema import AnalysisRecord, RecordMeta
from pa_agent.util.timefmt import now_local_ms

logger = logging.getLogger(__name__)

_EXECUTABLE_ORDER_TYPES = frozenset({"限价单", "突破单", "市价单", "limit", "breakout", "market"})
_PA_STAGE1_PROTECTED_KEYS = (
    "cycle_position",
    "alternative_cycle_position",
    "direction",
    "diagnosis_confidence",
    "gate_result",
    "spike_stage",
    "climax_risk",
    "market_phase",
    "transition_risk",
    "support_levels",
    "resistance_levels",
    "detected_patterns",
)


def _has_executable_order(decision: dict[str, Any]) -> bool:
    return str(decision.get("order_type") or "").strip().lower() in {
        value.lower() for value in _EXECUTABLE_ORDER_TYPES
    }


def _pa_joint_diff(
    baseline: AnalysisRecord | None,
    joint_stage2: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Compare the materialized Joint decision with its frozen PA baseline."""
    if baseline is None or not isinstance(joint_stage2, dict):
        return None
    base_s2 = (baseline.stage2_decision or {}).get("decision", {})
    joint_s2 = joint_stage2.get("decision", {})
    decision_keys = (
        "order_type",
        "order_direction",
        "entry_price",
        "stop_loss_price",
        "take_profit_price",
        "take_profit_price_2",
        "trade_confidence",
        "estimated_win_rate",
    )
    stage2_diff = {
        key: {"baseline": base_s2.get(key), "joint": joint_s2.get(key)}
        for key in decision_keys
        if base_s2.get(key) != joint_s2.get(key)
    }
    baseline_trade = _has_executable_order(base_s2)
    joint_trade = _has_executable_order(joint_s2)
    if baseline_trade and not joint_trade:
        effect = "joint_reduced_entry_attempt"
    elif not baseline_trade and joint_trade:
        effect = "joint_added_entry_attempt"
    elif baseline_trade and joint_trade and stage2_diff:
        effect = "joint_modified_entry_attempt"
    elif stage2_diff:
        effect = "joint_timing_changed_without_trade_rate_effect"
    else:
        effect = "keep_baseline"
    return {
        "stage2": stage2_diff,
        "observed_effect": {
            "classification": effect,
            "comparison_valid": True,
            "baseline_has_executable_order": baseline_trade,
            "joint_has_executable_order": joint_trade,
            "stage2_changed": bool(stage2_diff),
        },
    }


def _usage_from_call_attempts(calls: list[dict[str, Any]]) -> dict[str, int]:
    """Sum observed counters, including charged failures; metrics retain coverage."""
    response_calls = [
        call
        for call in calls
        if isinstance(call, dict) and (call.get("response_hash") or call.get("usage_observed_without_response"))
    ]
    return {
        "prompt_tokens": sum(max(0, int(call.get("prompt_tokens") or 0)) for call in response_calls),
        "cached_prompt_tokens": sum(
            max(0, int(call.get("cached_prompt_tokens") or 0))
            for call in response_calls
        ),
        "completion_tokens": sum(
            max(0, int(call.get("completion_tokens") or 0))
            for call in response_calls
        ),
        "total_tokens": sum(max(0, int(call.get("total_tokens") or 0)) for call in response_calls),
        "api_calls": len(response_calls),
        "model_latency_ms": sum(
            max(0, round(float(call.get("latency_ms") or 0)))
            for call in response_calls
        ),
    }


_VPA_ROLE_PROTOCOL = {
    "contract_version": "vpa_evidence_agent_protocol_v1",
    "authority": "secondary_evidence_only",
    "mandatory_sequence": [
        "read_frozen_pa_hypotheses",
        "read_all_mandatory_vpa_modules",
        "read_exact_vpa_evidence_ids",
        "compare_effort_result_and_sequence",
        "report_support_challenge_or_uncertainty",
    ],
    "prohibitions": [
        "do_not_rewrite_brooks_context",
        "do_not_create_setup_or_trade",
        "do_not_infer_unpublished_volume",
        "do_not_upgrade_candidate_event_without_confirmation",
    ],
    "interpretation_contract": [
        "Start with Evidence Catalog facts, then compare competing explanations; labels come last.",
        "Comparator above/below records direction only; magnitude requires signed deviation evidence.",
        "Sequence claims require explicit older and newer non-overlapping evidence IDs in chronological order.",
        "Do not restate OHLC, volume or RVOL numbers in interpretation prose.",
        "Every PA hypothesis receives exactly one supports, neutral, challenges or insufficient_data assessment.",
        "A candidate event remains candidate or unresolved until follow-through or rejection evidence confirms it.",
        "When no Entry Attempt exists, entry_timing_relation must be insufficient_data.",
        "Use PA-defined structural locations to assess volume-conditioned acceptance, rejection, tests and counterevidence; do not create levels or order prices.",
        "No Entry Attempt means timing is not applicable, not that available background/location evidence is unusable; express concrete unresolved location conditions in existing observations and next_confirmation.",
        "next_confirmation is pending_closed_bar only for a concrete unresolved VPA competition; otherwise not_applicable.",
        "Usable data does not imply a diagnostic increment. After reading all mandatory evidence, report genuine Effort/Result, sequence, acceptance/rejection or timing information when supported by citable evidence; otherwise explicitly state no diagnostic increment and allow neutral or insufficient_data with empty observations. Assess relevant counterevidence; unread evidence or tool failure must follow the stop contract, not a neutral report.",
    ],
}


def _role_execution_status(
    result: StructuredRoleResult | None,
    *,
    applicable: bool,
    failed: bool = False,
) -> str:
    """Represent role execution without ambiguous first-pass booleans."""
    if failed:
        return "failed"
    if not applicable:
        return "not_applicable"
    if result is None:
        return "not_attempted"
    if not result.ok:
        return "failed"
    if len(result.replies) > 1:
        return "repaired"
    return "validated"


def _stable_hash(value: Any) -> str:
    """Hash audit metadata without retaining a second prompt or response copy."""
    encoded = json.dumps(value, ensure_ascii=True, default=str, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _audit_text(value: Any) -> str | None:
    """Keep arbitrary provider objects out of the persistent call ledger."""
    return value if isinstance(value, str) else None


def _audit_bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _call_attempt_entry(
    *,
    arm: str,
    stage: str,
    attempt: int,
    messages: list[dict[str, Any]],
    reply: Any | None = None,
    status: str = "received",
    validation_category: str | None = None,
    error_type: str | None = None,
    backend_id: str = "direct",
    failure_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a content-free, reproducible ledger entry for one provider call."""
    usage = getattr(reply, "usage", None)
    response_hash = None
    if reply is not None:
        response_hash = _stable_hash(
            {
                "content": getattr(reply, "content", "") or "",
                "reasoning_content": getattr(reply, "reasoning_content", "") or "",
            }
        )
    latency_ms = getattr(reply, "latency_ms", None) if reply is not None else None
    model_call_meta = (
        getattr(reply, "_pa_model_call_meta", {})
        if reply is not None
        else {}
    )
    if not isinstance(model_call_meta, dict):
        model_call_meta = {}
    failed_codex_call = (
        reply is None and backend_id == "codex_agent"
        and isinstance(failure_metadata, dict)
    )
    observed_failure = failed_codex_call and isinstance(failure_metadata.get("usage"), dict)
    if failed_codex_call:
        from pa_agent.ai.deepseek_client import AIUsage
        model_call_meta = failure_metadata
        if observed_failure:
            usage = AIUsage(**dict(model_call_meta["usage"]))
        latency_ms = model_call_meta.get("latency_ms")
    from pa_agent.ai.analysis_metrics import call_metrics
    metrics = model_call_meta.get("metrics") or call_metrics(
        usage, model_call_meta, wall_ms=latency_ms if failed_codex_call else None,
    )
    if observed_failure:
        metrics["usage_scope"] = (
            "observed_failure_including_child" if model_call_meta.get("collaboration")
            else "observed_failure_without_response"
        )
    call = {
        "arm": arm,
        "stage": stage,
        "attempt": max(1, int(attempt)),
        "request_hash": _stable_hash(messages),
        "response_hash": response_hash,
        "prompt_tokens": max(0, int(getattr(usage, "prompt_tokens", 0) or 0)),
        "completion_tokens": max(0, int(getattr(usage, "completion_tokens", 0) or 0)),
        "cached_prompt_tokens": max(
            0, int(getattr(usage, "cached_prompt_tokens", 0) or 0)
        ),
        "total_tokens": max(0, int(getattr(usage, "total_tokens", 0) or 0)),
        "latency_ms": float(latency_ms) if latency_ms is not None else None,
        "status": status,
        "validation_category": validation_category,
        "error_type": error_type,
        "analysis_backend": _audit_text(
            model_call_meta.get("analysis_backend", backend_id)
        ) or "direct",
        "provider_id": _audit_text(model_call_meta.get("provider_id")),
        "model": _audit_text(model_call_meta.get("model")),
        "requested_model": _audit_text(
            model_call_meta.get("requested_model", model_call_meta.get("model"))
        ),
        "effective_model": _audit_text(
            model_call_meta.get("effective_model") if failed_codex_call else
            model_call_meta.get("effective_model", model_call_meta.get("model"))
        ),
        "runtime_version": _audit_text(model_call_meta.get("runtime_version")),
        "structured_output_mode": _audit_text(
            model_call_meta.get("structured_output_mode")
        ),
        "thinking": _audit_bool(model_call_meta.get("thinking")),
        "reasoning_effort": _audit_text(model_call_meta.get("reasoning_effort")),
        "requested_thinking": _audit_bool(
            model_call_meta.get("requested_thinking")
        ),
        "requested_reasoning_effort": _audit_text(
            model_call_meta.get("requested_reasoning_effort")
        ),
        "effective_thinking": _audit_bool(
            model_call_meta.get("effective_thinking")
        ),
        "effective_reasoning_effort": _audit_text(
            model_call_meta.get("effective_reasoning_effort")
        ),
        "provider_fallback_used": bool(
            model_call_meta.get("provider_fallback_used", False)
        ),
        "transport_attempts": copy.deepcopy(
            model_call_meta.get("transport_attempts") or []
        ),
        "job_digest": _audit_text(model_call_meta.get("job_digest")),
        "session_mode": _audit_text(model_call_meta.get("session_mode")),
        "parent_job_digest": _audit_text(model_call_meta.get("parent_job_digest")),
        "investigation_policy": _audit_text(model_call_meta.get("investigation_policy")),
        "knowledge_delivery_policy": _audit_text(model_call_meta.get("knowledge_delivery_policy")),
        "evidence_events": copy.deepcopy(model_call_meta.get("evidence_events") or []),
        "metrics": copy.deepcopy(metrics),
        "codex_thread_id": _audit_text(model_call_meta.get("thread_id")),
        "initial_context_bytes": max(
            0, int(model_call_meta.get("initial_context_bytes") or 0)
        ),
        "initial_context_tokens": max(
            0, int(model_call_meta.get("initial_context_tokens") or 0)
        ),
        "evidence_call_count": max(
            0, int(model_call_meta.get("evidence_call_count") or 0)
        ),
        "evidence_response_bytes": max(
            0, int(model_call_meta.get("evidence_response_bytes") or 0)
        ),
        "retrieval_context_tokens": max(
            0, int(model_call_meta.get("retrieval_context_tokens") or 0)
        ),
        "evidence_denied_count": max(
            0, int(model_call_meta.get("evidence_denied_count") or 0)
        ),
        "evidence_latency_ms": max(
            0.0, float(model_call_meta.get("evidence_latency_ms") or 0.0)
        ),
        "created_at_ms": int(datetime.now().timestamp() * 1000),
    }
    if reply is not None or type(model_call_meta.get("model_call_started")) is bool:
        call["model_call_started"] = reply is not None or model_call_meta["model_call_started"]
    if call["analysis_backend"] == "codex_agent":
        if model_call_meta.get("stage2_session_mode") == "fresh":
            call["stage2_session_mode"] = "fresh"
            call["requested_service_tier"] = _audit_text(model_call_meta.get("requested_service_tier"))
            if model_call_meta.get("configured_service_tier") == "standard":
                call["configured_service_tier"] = "standard"
            if model_call_meta.get("usage_observation"):
                call["usage_observation"] = copy.deepcopy(model_call_meta["usage_observation"])
        if failed_codex_call:
            call["worker_error_type"] = _audit_text(model_call_meta.get("worker_error_type"))
            call["worker_failure_reason"] = _audit_text(model_call_meta.get("worker_failure_reason"))
            from pa_agent.agent_runtime.codex_worker import safe_worker_diagnostic
            diagnostic = safe_worker_diagnostic(model_call_meta.get("worker_diagnostic"))
            if diagnostic:
                call["worker_diagnostic"] = diagnostic
        if observed_failure:
            call["usage_observed_without_response"] = True
        call["stage_subagents"] = _audit_text(model_call_meta.get("stage_subagents", "off"))
        call["subagent_events"] = copy.deepcopy(model_call_meta.get("subagent_events") or [])
        if model_call_meta.get("collaboration"):
            call["collaboration"] = copy.deepcopy(model_call_meta["collaboration"])
    return call


def _apply_validation_to_call_attempts(
    calls: list[dict[str, Any]],
    *,
    arm: str,
    stage: str,
    validation_events: list[dict[str, Any]],
    result: Ok | ValidationError,
) -> None:
    """Attach validator outcomes to response-bearing calls in validation order."""
    response_calls = [
        call
        for call in calls
        if call.get("arm") == arm
        and call.get("stage") == stage
        and call.get("response_hash")
    ]
    for event in validation_events:
        index = int(event.get("attempt") or 0) - 1
        if 0 <= index < len(response_calls):
            if event.get("category") == "evidence_materialization":
                continue  # A Host binding is neither a model repair nor a warning.
            if event.get("category") == "normalization":
                response_calls[index]["normalization_applied"] = True
                continue
            if event.get("severity") == "warning" or event.get(
                "category"
            ) == "warning":
                if event.get("category") == "execution_policy":
                    response_calls[index]["execution_policy_applied"] = True
                response_calls[index]["validation_warning_count"] = (
                    int(response_calls[index].get("validation_warning_count") or 0)
                    + max(1, int(event.get("occurrence_count") or 1))
                )
                continue
            response_calls[index]["status"] = "validation_failed"
            response_calls[index]["validation_category"] = str(
                event.get("category") or ""
            ) or None
    if not response_calls:
        return
    final_call = response_calls[-1]
    if isinstance(result, Ok):
        final_call["status"] = "validated"
        final_call["validation_category"] = None
    elif final_call.get("status") != "validation_failed":
        final_call["status"] = "validation_failed"
        final_call["validation_category"] = result.category


def _effective_reasoning_profile(
    calls: list[dict[str, Any]],
    role: str,
) -> dict[str, Any]:
    matching = [
        item
        for item in calls
        if item.get("stage") == role and item.get("response_hash")
    ]
    if not matching:
        return {
            "provider_id": None,
            "thinking": None,
            "reasoning_effort": None,
            "source": "unavailable",
        }
    latest = matching[-1]
    return {
        "provider_id": latest.get("provider_id"),
        "thinking": latest.get("effective_thinking"),
        "reasoning_effort": latest.get("effective_reasoning_effort"),
        "source": "call_ledger",
    }


def _validation_failure_status(
    error: ValidationError,
) -> Literal["unavailable_provider", "invalid_model_output"]:
    """Separate provider-declared failures from exhausted model contracts."""
    return "unavailable_provider" if error.category == "e" else "invalid_model_output"


def _apply_confidence_threshold(stage2: dict, threshold: int) -> dict:
    """Project confidence eligibility without changing the model candidate."""
    from pa_agent.ai.execution_policy import apply_confidence_execution_policy

    return apply_confidence_execution_policy(stage2, threshold)


def _latency_ms_label(latency_ms: object) -> str:
    """Format API latency for console logs; tolerate mocks or missing values."""
    try:
        return f"{float(latency_ms):.0f}ms"
    except (TypeError, ValueError):
        return "?"

# When the gateway buffers the full reply, emit pseudo-stream chunks to the UI.
_FALLBACK_STREAM_CHUNK = 48


def _json_truncation_hint(content: str, err: ValidationError) -> str | None:
    """Detect incomplete JSON (stream stopped mid-object) vs a stray syntax typo."""
    if err.category != "a":
        return None
    stripped = (content or "").strip()
    if not stripped.startswith("{"):
        return None
    depth = 0
    in_string = False
    escape = False
    for ch in stripped:
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
    if depth > 0 or not stripped.rstrip().endswith("}"):
        return (
            f"阶段 JSON 正文约 {len(stripped)} 字符，在输出过程中被截断"
            f"（未闭合对象约 {max(depth, 1)} 层，解析位置 {err.parse_position}）。"
            " 常见原因：completion 额度主要在思考区用尽，正文 JSON 只写了一小段。"
        )
    return None


def _enrich_stage2_validation_message(err: ValidationError, reply: Any) -> str:
    """Add actionable context for empty content or truncated JSON."""
    from pa_agent.ai.provider_errors import (
        PROVIDER_QUOTA_USER_MESSAGE,
        is_provider_quota_exhausted,
    )

    if err.category == "e" or is_provider_quota_exhausted(err.raw_text):
        return err.message or PROVIDER_QUOTA_USER_MESSAGE
    from pa_agent.ai.validation_messages import format_validation_errors

    detail = format_validation_errors(
        err.invalid_fields, missing_fields=err.missing_fields
    )
    content = (getattr(reply, "content", None) or "").strip()
    trunc = _json_truncation_hint(content, err)
    if trunc:
        usage = getattr(reply, "usage", None)
        completion = getattr(usage, "completion_tokens", 0) if usage else 0
        reasoning_len = len(getattr(reply, "reasoning_content", None) or "")
        msg = f"{err.message}。{trunc} completion_tokens≈{completion}，思考区约 {reasoning_len} 字。"
        return f"{msg}。{detail}" if detail else msg
    if err.category != "d" or (err.raw_text or "").strip():
        return f"{err.message}。{detail}" if detail else err.message
    if content:
        return f"{err.message}。{detail}" if detail else err.message
    reasoning = getattr(reply, "reasoning_content", None) or ""
    usage = getattr(reply, "usage", None)
    completion = getattr(usage, "completion_tokens", 0) if usage else 0
    if reasoning and "{" not in reasoning:
        return (
            f"{err.message}：扩展思考已输出约 {len(reasoning)} 字，但正文 content 为空，"
            f"且思考中未见 JSON（completion_tokens≈{completion}）。"
            " 常见原因是思考在输出阶段二 JSON 前被截断或网关提前结束流。"
            " 请缩短 prompt、检查 Packy 分组限额，或调整模型/Reasoning Effort 后重新分析。"
        )
    if reasoning:
        return (
            f"{err.message}：正文 content 为空；请把阶段二 JSON 写在 content 正文，"
            "不要只写在思考区。"
        )
    return f"{err.message}。{detail}" if detail else err.message


def _enrich_stage1_validation_message(err: ValidationError, reply: Any) -> str:
    """Add actionable context for empty content or truncated JSON."""
    from pa_agent.ai.provider_errors import (
        PROVIDER_QUOTA_USER_MESSAGE,
        is_provider_quota_exhausted,
    )

    if err.category == "e" or is_provider_quota_exhausted(err.raw_text):
        return err.message or PROVIDER_QUOTA_USER_MESSAGE
    from pa_agent.ai.validation_messages import format_validation_errors

    detail = format_validation_errors(
        err.invalid_fields, missing_fields=err.missing_fields
    )
    content = (getattr(reply, "content", None) or "").strip()
    trunc = _json_truncation_hint(content, err)
    if trunc:
        usage = getattr(reply, "usage", None)
        completion = getattr(usage, "completion_tokens", 0) if usage else 0
        reasoning_len = len(getattr(reply, "reasoning_content", None) or "")
        msg = f"{err.message}。{trunc} completion_tokens≈{completion}，思考区约 {reasoning_len} 字。"
        return f"{msg}。{detail}" if detail else msg
    if err.category != "d" or (err.raw_text or "").strip():
        return f"{err.message}。{detail}" if detail else err.message
    if content:
        return f"{err.message}。{detail}" if detail else err.message
    reasoning = getattr(reply, "reasoning_content", None) or ""
    usage = getattr(reply, "usage", None)
    completion = getattr(usage, "completion_tokens", 0) if usage else 0
    if reasoning and "{" not in reasoning:
        return (
            f"{err.message}：扩展思考已输出约 {len(reasoning)} 字，但正文 content 为空，"
            f"且思考中未见 JSON（completion_tokens≈{completion}）。"
            " 常见原因是思考占满输出额度后被截断。"
            " 请缩短 prompt、检查网关输出上限，或调整 Reasoning Effort 后重新分析。"
        )
    if reasoning:
        return (
            f"{err.message}：正文 content 为空；请把阶段一 JSON 写在 content 正文，"
            "不要只写在思考区。"
        )
    return f"{err.message}。{detail}" if detail else err.message


def _emit_buffered_stream(
    text: str,
    on_token: Callable[[str], None] | None,
    *,
    chunk_size: int = _FALLBACK_STREAM_CHUNK,
) -> bool:
    """Push *text* through *on_token* in slices if the API did not stream deltas."""
    if on_token is None or not text:
        return False
    for i in range(0, len(text), chunk_size):
        on_token(text[i : i + chunk_size])
    return True


def _build_empty_record(
    frame: KlineFrame,
    settings: Optional["Settings"],
    *,
    htf_context: dict[str, Any] | None = None,
    prompt_dir: Path | None = None,
    monitoring_task_id: str | None = None,
    take_profit_policy=None,
) -> AnalysisRecord:
    """Build a partial AnalysisRecord with meta populated from the frame."""
    ts_ms = now_local_ms()
    ts_iso = datetime.fromtimestamp(ts_ms / 1000).isoformat(timespec="milliseconds")

    # Build masked provider snapshot
    ai_provider: dict[str, Any] = {}
    if settings is not None:
        from pa_agent.util.mask_secret import mask_secret
        p = settings.provider
        ai_provider = {
            "model": p.model,
            "base_url": p.base_url,
            "api_key": mask_secret(p.api_key) if p.api_key else "****",
            "thinking": p.thinking,
            "reasoning_effort": p.reasoning_effort,
            "reasoning_profiles": p.reasoning_profiles.model_dump(
                exclude_none=True
            ),
            "context_window": p.context_window,
        }

    from pa_agent.data.snapshot_bundle import serialize_frame_bars

    kline_data = serialize_frame_bars(frame)
    htf_frame = (
        htf_context.get("frame")
        if isinstance(htf_context, dict) and htf_context.get("status") == "available"
        else None
    )
    htf_kline_data = serialize_frame_bars(
        htf_frame if isinstance(htf_frame, KlineFrame) else None
    )

    from pa_agent.ai.decision_stance import normalize_stance

    decision_stance = "conservative"
    if settings is not None:
        decision_stance = normalize_stance(
            getattr(settings.general, "decision_stance", "conservative")
        )

    meta = RecordMeta(
        timestamp_local_iso=ts_iso,
        timestamp_local_ms=ts_ms,
        symbol=frame.symbol,
        timeframe=frame.timeframe,
        bar_count=len(frame.bars),
        ai_provider=ai_provider,
        decision_stance=decision_stance,
    )

    from pa_agent.ai.higher_timeframe import (
        render_higher_timeframe_context,
    )
    from pa_agent.config.vpa import resolve_vpa_mode
    from pa_agent.data.record_snapshot import (
        complete_record_required, record_snapshot_context, record_higher_timeframe_context,
    )

    requested_mode = resolve_vpa_mode(
        getattr(settings, "prompt", None) if settings is not None else None
    )
    from pa_agent.ai.pa_provider_contracts import provider_draft_schema_digest
    from pa_agent.quality.runtime_fingerprint import (
        VALIDATION_POLICY_VERSION,
        analysis_runtime_fingerprint,
        loaded_validation_fingerprint,
    )

    decision_tree_path = (
        Path(prompt_dir) / "\u4e8c\u5143\u51b3\u7b56.txt"
        if prompt_dir is not None
        else None
    )
    runtime_identity = {
        "analysis_runtime_fingerprint": analysis_runtime_fingerprint(
            prompt_dir=prompt_dir,
        ),
        "loaded_validation_fingerprint": loaded_validation_fingerprint(),
        "validation_policy_version": VALIDATION_POLICY_VERSION,
        "provider_contract_digests": {
            "stage1": provider_draft_schema_digest(
                "stage1",
                decision_tree_path=decision_tree_path,
            ),
            "stage2": provider_draft_schema_digest(
                "stage2",
                decision_tree_path=decision_tree_path,
                joint_stage2=getattr(getattr(settings, "analysis_pipeline", None), "pipeline", None) == "pa_vpa_joint",
                take_profit_policy=take_profit_policy,
            ),
        },
    }

    if take_profit_policy is not None:
        runtime_identity["take_profit_policy"] = take_profit_policy.model_dump(mode="json")

    for key in ("analysis_as_of_ms", "experience_pool", "execution_price_policy", "trade_execution_context"):
        if key in frame.data_metadata:
            runtime_identity[key] = copy.deepcopy(frame.data_metadata[key])
    experience_requested = bool(settings and settings.prompt.experience_max_entries > 0)
    runtime_identity["experience_context_status"] = (
        "disabled" if not experience_requested else
        "frozen" if frame.data_metadata.get("experience_pool") is not None else
        "unavailable_no_frozen_pool"
    )

    return AnalysisRecord(
        meta=meta,
        monitoring_task_id=monitoring_task_id,
        kline_data=kline_data,
        htf_text=render_higher_timeframe_context(htf_context),
        htf_context=record_higher_timeframe_context(htf_context,
            complete=complete_record_required(frame, htf_context)),
        htf_kline_data=htf_kline_data,
        snapshot_context=record_snapshot_context(frame, htf_context),
        stage1_messages=[],
        stage1_response=None,
        stage1_diagnosis=None,
        stage2_messages=[],
        stage2_response=None,
        stage2_decision=None,
        strategy_files_used=[],
        experience_loaded=[],
        exception=None,
        usage_total={},
        role_runtime=runtime_identity,
        run_outcome=RunOutcome(
            status="internal_error",
            official_path="none",
            requested_vpa_mode=requested_mode,
            reason="run_not_completed",
        ).model_dump(),
    )


def _with_run_outcome(
    record: AnalysisRecord,
    *,
    status: str,
    requested_vpa_mode: str,
    reason: str | None = None,
    official_path: str = "none",
) -> AnalysisRecord:
    """Attach one explicit terminal run state before persistence."""
    return record.model_copy(
        update={
            "run_outcome": RunOutcome(
                status=status,
                official_path=official_path,
                requested_vpa_mode=requested_vpa_mode,
                reason=reason,
            ).model_dump()
        }
    )


def _completed_run_status(
    record: AnalysisRecord,
    *extra_audit: dict[str, Any],
) -> str:
    """Distinguish clean completion from accepted quality warnings."""
    has_validation_warning = any(
        str(item.get("severity") or item.get("category") or "") == "warning"
        for item in [*record.validation_audit, *extra_audit]
    )
    return "completed_with_warnings" if has_validation_warning else "completed"


def _accumulate_usage(current: dict, reply_or_usage: Any) -> dict:
    """Merge token usage and optional request latency into the audit totals."""
    result = dict(current)
    reply_usage = getattr(reply_or_usage, "usage", reply_or_usage)
    result["prompt_tokens"] = (
        result.get("prompt_tokens", 0) + getattr(reply_usage, "prompt_tokens", 0)
    )
    result["cached_prompt_tokens"] = (
        result.get("cached_prompt_tokens", 0)
        + getattr(reply_usage, "cached_prompt_tokens", 0)
    )
    result["completion_tokens"] = (
        result.get("completion_tokens", 0) + getattr(reply_usage, "completion_tokens", 0)
    )
    result["total_tokens"] = (
        result.get("total_tokens", 0) + getattr(reply_usage, "total_tokens", 0)
    )
    latency_ms = getattr(reply_or_usage, "latency_ms", None)
    if latency_ms is not None:
        result["api_calls"] = int(result.get("api_calls", 0) or 0) + 1
        result["model_latency_ms"] = int(result.get("model_latency_ms", 0) or 0) + max(
            0,
            round(float(latency_ms)),
        )
    return result


def _accumulate_usage_calls(current: dict, usage_calls: list[Any]) -> dict:
    total = dict(current)
    for usage in usage_calls:
        if usage is not None:
            total = _accumulate_usage(total, usage)
    return total


_PREDECISION_VPA_ROLE_PROTOCOL = {
    **_VPA_ROLE_PROTOCOL,
    "contract_version": "predecision_vpa_evidence_agent_protocol_v2",
    "report_scope": PREDECISION_VPA_SCOPE,
    "interpretation_contract": [
        "Read all frozen mandatory evidence and knowledge before interpreting the catalog.",
        "Assess existing PA hypotheses and structural locations using background, effort/result, sequence comparison and acceptance/rejection evidence.",
        "No order exists yet: order timing assessment is not_applicable, independently of catalog data availability.",
        "Keep genuine insufficient evidence, competing explanations and counterevidence; a complete neutral report or no diagnostic increment is valid.",
        "Future confirmation records only an independent unresolved VPA question, never an approval gate for a PA trade.",
        "Do not create setups, direction changes, order prices or execution instructions; joint Stage 2 owns those decisions.",
        "Use catalog evidence IDs and causal windows; do not restate measurements or invent facts.",
    ],
}



def _attempt_failure_status(exc: BaseException) -> str:
    """Keep a typed non-decision distinct from transport/output failures."""
    original = getattr(exc, "original", None)
    if (
        hasattr(exc, "role_reply")
        or hasattr(exc, "stop")
        or hasattr(original, "stop")
    ):
        return "role_stopped"
    return "request_failed"
