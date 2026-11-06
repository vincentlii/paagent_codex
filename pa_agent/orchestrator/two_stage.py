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
import json
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Literal, Optional

if TYPE_CHECKING:
    from pa_agent.ai.deepseek_client import DeepSeekClient
    from pa_agent.ai.json_validator import JsonValidator
    from pa_agent.ai.prompt_assembler import PromptAssembler
    from pa_agent.config.settings import Settings
    from pa_agent.records.experience_reader import ExperienceReader
    from pa_agent.records.pending_writer import PendingWriter

from pa_agent.ai.analysis_role_backend import (
    AnalysisRoleBackend,
    AnalysisRoleRequest,
    DirectAnalysisRoleBackend,
)
from pa_agent.ai.decision_continuity import HISTORY_CONTEXT_VERSION
from pa_agent.ai.provider_failures import ModelCallFailure
from pa_agent.ai.reasoning_profiles import resolve_reasoning_profile
from pa_agent.data.base import KlineFrame
from pa_agent.records.schema import AnalysisRecord
from pa_agent.records.projection import analysis_model_identity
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
from pa_agent.orchestrator.diagnosis_steps import run_diagnosis, AnalysisInputs, AnalysisCallbacks
from pa_agent.orchestrator.persistence import persist_full, persist_partial
from pa_agent.orchestrator.vpa_steps import run_predecision_vpa
from pa_agent.orchestrator.legacy.vpa_roles import run_legacy_vpa_roles

class TwoStageOrchestrator:
    """Orchestrates the two-stage AI analysis pipeline.

    Parameters
    ----------
    client:
        DeepSeekClient instance for API calls.
    assembler:
        PromptAssembler for building Stage 1 and Stage 2 message lists.
    router:
        Either the ``route_strategy_files`` function or an object with a
        ``.route()`` method.
    validator:
        JsonValidator for validating Stage 1 and Stage 2 responses.
    pending_writer:
        PendingWriter for persisting full and partial records.
    exp_reader:
        ExperienceReader for loading top-5 experience entries.
    settings:
        Optional Settings object; used for ``ai_provider`` meta and
        ``reasoning_effort`` forwarding.
    """

    def __init__(
        self,
        client: "DeepSeekClient",
        assembler: "PromptAssembler",
        router: Any,
        validator: "JsonValidator",
        pending_writer: "PendingWriter",
        exp_reader: "ExperienceReader",
        settings: Optional["Settings"] = None,
        *,
        analysis_backend: AnalysisRoleBackend | None = None,
        call_arm: str = "baseline",
        allow_provider_fallback: bool = True,
        defer_execution_policy: bool = False,
        allow_research_joint: bool = False,
        profile_identity: dict[str, Any] | None = None,
        execution_policy: str | None = None,
        take_profit_policy=None,
    ) -> None:
        assembler_tree = getattr(assembler, "decision_tree_path", None)
        validator_tree = getattr(validator, "decision_tree_path", None)
        if isinstance(assembler_tree, (str, Path)) and isinstance(
            validator_tree, (str, Path)
        ):
            assembler_tree = Path(assembler_tree).resolve()
            validator_tree = Path(validator_tree).resolve()
            if assembler_tree != validator_tree:
                raise ValueError(
                    "prompt resource mismatch: assembler and validator must use "
                    "the same decision-tree snapshot"
                )
        self._client = client
        self._assembler = assembler
        self._router = router
        self._validator = validator
        self._pending_writer = pending_writer
        self._exp_reader = exp_reader
        self._settings = settings
        self._analysis_backend = analysis_backend or DirectAnalysisRoleBackend(
            client=client,
            settings=settings,
            profile_identity=profile_identity,
            allow_provider_fallback=allow_provider_fallback,
            logger=logger,
        )
        self._profile_identity = dict(profile_identity or {})
        from pa_agent.ai.take_profit_policy import FixedRiskRewardPolicy
        self.take_profit_policy = (
            FixedRiskRewardPolicy.model_validate(take_profit_policy)
            if take_profit_policy is not None else None
        )
        for component in (assembler, validator):
            selected = getattr(component, "take_profit_policy", None)
            if (selected is None or isinstance(selected, FixedRiskRewardPolicy)) and selected != self.take_profit_policy:
                raise ValueError("take_profit_policy_resource_mismatch")
        if allow_research_joint and self.take_profit_policy is not None:
            raise ValueError("fixed_rr_not_authorized_for_legacy_joint_research")
        if execution_policy not in {None, "limit_3bar_v1"}:
            raise ValueError("unknown execution policy")
        self._execution_policy = execution_policy
        self._call_arm = call_arm
        self._allow_provider_fallback = allow_provider_fallback
        self._defer_execution_policy = defer_execution_policy
        self._allow_research_joint = allow_research_joint
        self._initial_stage2_messages: list[dict[str, Any]] = []

    def _validation_settings(self) -> Any:
        if self._settings is not None and hasattr(self._settings, "validation"):
            settings = self._settings.validation
            limit = getattr(self._analysis_backend, "validation_retry_limit", None)
            if isinstance(limit, int) and limit >= 0:
                return settings.model_copy(
                    update={
                        "retry_max": min(settings.retry_max, limit),
                        "retry_max_semantic": min(
                            settings.retry_max_semantic,
                            limit,
                        ),
                    }
                )
            return settings
        from pa_agent.config.settings import ValidationSettings

        return ValidationSettings()

    def initial_stage2_messages(self) -> list[dict[str, Any]]:
        """Return the clean Stage-2 request before any validation retry turns."""
        return copy.deepcopy(self._initial_stage2_messages)

    def _runtime_prompt_dir(self) -> Path | None:
        value = getattr(self._assembler, "prompt_dir", None)
        return Path(value) if isinstance(value, (str, Path)) else None

    def _clone_role_client(self, provider: Any) -> tuple[Any, bool]:
        """Clone provider state when the client supports it; mocks stay compatible."""
        if self._analysis_backend.backend_id != "direct":
            return None, True
        clone = getattr(self._client, "clone_with_provider", None)
        if callable(clone):
            return clone(provider), True
        return self._client, False

    _persist_full = persist_full
    _persist_partial = persist_partial

    def _record_metrics(self, record: AnalysisRecord) -> None:
        from pa_agent.ai.analysis_metrics import metric, summarize_call_metrics
        import time
        metrics = summarize_call_metrics(record.call_attempts)
        started = getattr(self, "_analysis_started_monotonic", None)
        metrics["analysis_to_persist_ms"] = metric(
            (time.monotonic() - started) * 1000 if started is not None else None,
            "milliseconds", "host_monotonic_excludes_final_write",
        )
        record.role_runtime["metrics"] = metrics
        record.role_runtime.setdefault("analysis_backend", self._analysis_backend.backend_id)
        record.role_runtime.setdefault(
            "analysis_backend_identity",
            dict(getattr(self._analysis_backend, "runtime_identity", {}) or {}),
        )
        record.role_runtime.update(analysis_model_identity(record))

    def _apply_pipeline_record(self, record: AnalysisRecord) -> None:
        """Version only explicitly configured runs; never relabel legacy research."""
        pipeline = getattr(self._settings, "analysis_pipeline", None)
        if pipeline is None:
            return
        record.analysis_pipeline = pipeline
        if self._execution_policy is not None:
            record.role_runtime["execution_policy"] = self._execution_policy
        if pipeline.pipeline != "pa_vpa_joint":
            return
        from pa_agent.ai.role_contracts import AnalysisRoleStop

        failure = record.exception or {}
        raw_stop = failure.get("role_stop")
        if raw_stop is not None:
            stop = AnalysisRoleStop.model_validate(raw_stop)
        elif record.run_outcome.get("status") in {
            "unavailable_provider",
            "invalid_model_output",
            "unavailable_input",
        }:
            failed_role = failure.get("stage", "stage1")
            if failed_role == "preflight":
                failed_role = "stage1"  # Stage 1 could not start; preflight is not a model role.
            stop = AnalysisRoleStop(
                role=failed_role,
                status="review_required"
                if failure.get("code") == "joint_upstream_invalid"
                else "incomplete",
                reason=str(failure.get("message") or "Required analysis did not complete"),
            )
        else:
            stop = None
        if stop is not None:
            record.role_stop = stop
            record.role_statuses[stop.role] = stop.status
            record.stage2_decision = None
            record.pa_baseline_stage2 = None
            record.joint_stage2 = None
            record.joint_decision = None
            record.run_outcome = {
                **record.run_outcome,
                "status": stop.status,
                "official_path": "none",
                "reason": stop.reason,
            }
        elif record.stage2_decision is not None and record.vpa_evidence is not None:
            record.run_outcome = {**record.run_outcome, "official_path": "joint"}
        # model_copy does not validate updates; enforce the non-decision invariant.
        AnalysisRecord.model_validate(record.model_dump())

    def _joint_direct_contract(self, role: str, schema: dict, messages: list[dict]) -> dict:
        """Direct has the same stop semantics; Codex already has a transport envelope."""
        from pa_agent.ai.role_contracts import AnalysisRoleStop

        pipeline = getattr(self._settings, "analysis_pipeline", None)
        if (
            pipeline is None
            or pipeline.pipeline != "pa_vpa_joint"
            or self._analysis_backend.backend_id == "codex_agent"
        ):
            return schema
        marker = "ANALYSIS_ROLE_STOP_CONTRACT"
        if not any(marker in str(message.get("content", "")) for message in messages):
            messages.append(
                {
                    "role": "user",
                    "content": marker
                    + "\n"
                    + "正常输出当前角色 Draft。必要资源缺失返回 analysis_role_stop_v1 / incomplete；"
                    "必须推翻已验收上游才能继续时返回 review_required，不自动重跑或伪造 No Trade。"
                    "停止对象不含订单，evidence_refs 使用空数组。停止 Schema："
                    + json.dumps(AnalysisRoleStop.model_json_schema(), ensure_ascii=False),
                }
            )
        draft_schema = copy.deepcopy(schema)
        definitions = draft_schema.pop("$defs", None)
        transport = {"anyOf": [draft_schema, AnalysisRoleStop.model_json_schema()]}
        if definitions is not None:
            transport["$defs"] = definitions  # Draft references stay root-relative.
        return transport

    @staticmethod
    def _check_direct_stop(reply: Any, role: str) -> None:
        from pa_agent.ai.role_contracts import AnalysisRoleStop, AnalysisRoleStopped
        from pa_agent.ai.provider_failures import ProviderFailure

        try:
            payload = json.loads(reply.content)
        except (TypeError, json.JSONDecodeError):
            return  # Normal schema/parse failure belongs to the existing Validator.
        if (
            not isinstance(payload, dict)
            or payload.get("protocol_version") != "analysis_role_stop_v1"
        ):
            return
        try:
            stop = AnalysisRoleStop.model_validate(payload)
            if stop.role != role or stop.evidence_refs:
                raise ValueError("Direct stop requires matching role and empty optional references")
        except ValueError as exc:
            raise ModelCallFailure(
                ProviderFailure(
                    kind="invalid_request", message="Invalid role stop", retryable=False
                ),
                original=exc,
            ) from exc
        raise ModelCallFailure(
            ProviderFailure(kind="role_stopped", message=stop.reason, retryable=False),
            original=AnalysisRoleStopped(stop),
        )

    _run_predecision_vpa = run_predecision_vpa

    # ── Public API ────────────────────────────────────────────────────────────

    def submit(
        self,
        frame: KlineFrame,
        cancel_token: CancelToken,
        on_event: Callable[[OrchestratorEvent], None],
        *,
        on_stage1_reasoning: Callable[[str], None] | None = None,
        on_stage1_content: Callable[[str], None] | None = None,
        on_stage2_reasoning: Callable[[str], None] | None = None,
        on_stage2_content: Callable[[str], None] | None = None,
        on_stage_prompt: Callable[[str, str, str], None] | None = None,
        on_stage2_files: Callable[[list[str]], None] | None = None,
        previous_record: AnalysisRecord | None = None,
        incremental_new_bar_count: int | None = None,
        htf_context: dict[str, Any] | None = None,
        frozen_vpa_catalog: dict[str, Any] | None = None,
        backend_fallback_context: dict[str, Any] | None = None,
        monitoring_task_id: str | None = None,
        history_context_version: str | None = HISTORY_CONTEXT_VERSION,
    ) -> AnalysisRecord:
        """Run the two-stage analysis pipeline and return an AnalysisRecord.

        The ``on_event`` callback is called synchronously at each pipeline
        milestone.  The returned record is always fully populated with
        whatever data was collected before the pipeline terminated (whether
        by success, validation failure, cancellation, or network error).

        Parameters
        ----------
        frame:
            Immutable KlineFrame snapshot to analyse.
        cancel_token:
            Token checked before each stage and after each API call.
        on_event:
            Callback invoked with OrchestratorEvent values.

        Returns
        -------
        AnalysisRecord
            Fully or partially populated record.
        """
        from pa_agent.config.vpa import resolve_production_vpa_mode, resolve_vpa_mode

        import time
        self._analysis_started_monotonic = time.monotonic()
        # GUI/direct submissions also freeze history before the first model call.
        # Headless tasks and experimental replays already carry their pinned pool.
        if (self._settings and self._settings.prompt.experience_max_entries > 0
                and "experience_pool" not in frame.data_metadata
                and type(frame.data_metadata.get("analysis_as_of_ms")) is int):
            from dataclasses import replace
            from pa_agent.records.experience_reader import ExperienceReader

            if isinstance(self._exp_reader, ExperienceReader):
                frame = replace(frame, data_metadata={**frame.data_metadata,
                                "experience_pool": self._exp_reader.freeze_pool()})

        configured_mode = resolve_vpa_mode(getattr(self._settings, "prompt", None))
        mode = (
            "soft"
            if configured_mode == "soft" and self._allow_research_joint
            else resolve_production_vpa_mode(getattr(self._settings, "prompt", None))
        )
        pipeline = getattr(self._settings, "analysis_pipeline", None)
        joint_enabled = pipeline is not None and pipeline.pipeline == "pa_vpa_joint"
        if pipeline is not None and self._allow_research_joint:
            raise ValueError("versioned analysis pipeline cannot be mixed with legacy research")
        if pipeline is not None:
            mode = {"pa_only": "off", "pa_shadow": "shadow", "pa_vpa_joint": "off"}[pipeline.pipeline]
        if mode in {"shadow", "soft"}:
            return self._submit_vpa_roles(
                frame,
                cancel_token,
                on_event,
                mode=mode,
                configured_mode=configured_mode,
                on_stage1_reasoning=on_stage1_reasoning,
                on_stage1_content=on_stage1_content,
                on_stage2_reasoning=on_stage2_reasoning,
                on_stage2_content=on_stage2_content,
                on_stage_prompt=on_stage_prompt,
                on_stage2_files=on_stage2_files,
                previous_record=previous_record,
                incremental_new_bar_count=incremental_new_bar_count,
                htf_context=htf_context,
                frozen_vpa_catalog=frozen_vpa_catalog,
                backend_fallback_context=backend_fallback_context,
                monitoring_task_id=monitoring_task_id,
                history_context_version=history_context_version,
            )

        return run_diagnosis(self, frame,
            AnalysisInputs(mode, pipeline, joint_enabled, previous_record, incremental_new_bar_count,
                           htf_context, frozen_vpa_catalog, backend_fallback_context,
                           monitoring_task_id, history_context_version),
            AnalysisCallbacks(cancel_token, on_event, on_stage1_reasoning, on_stage1_content,
                              on_stage2_reasoning, on_stage2_content, on_stage_prompt, on_stage2_files))

    _submit_vpa_roles = run_legacy_vpa_roles

    # ── Internal helpers ──────────────────────────────────────────────────────

    def _thinking_profile(self, role: str):
        """Resolve one role without changing the prompt or decision contract."""
        provider = (
            self._settings.provider
            if self._settings is not None
            else getattr(self._client, "_settings", None)
        )
        return resolve_reasoning_profile(provider, role)

    def _thinking_params(self, role: str) -> tuple[bool, str]:
        """Return the effective thinking controls for one logical role."""
        profile = self._thinking_profile(role)
        return profile.thinking, profile.reasoning_effort

    def _stream_chat_resilient(
        self,
        messages: list[dict[str, Any]],
        *,
        stage: Literal["stage1", "stage2"],
        on_reasoning_token: Callable[[str], None] | None,
        on_content_token: Callable[[str], None] | None,
        cancel_token: CancelToken,
        thinking: bool,
        reasoning_effort: str,
        stage_label: str,
        on_attempt_error: Callable[[Exception], None] | None = None,
        snapshot_hash: str | None = None,
        cutoff_ts_open: int | None = None,
        agent_context: dict[str, Any] | None = None,
    ) -> Any:
        """Run one typed role through the selected analysis backend."""
        schema_for = getattr(self._validator, "schema_for", None)
        schema = schema_for(stage) if callable(schema_for) else None
        if (agent_context or {}).get("role_protocol", {}).get("contract_version") == "joint_stage2_agent_protocol_v1":
            from pa_agent.ai.pa_provider_contracts import schema_for_joint_stage2_draft
            schema = schema_for_joint_stage2_draft(decision_tree_path=self._validator.decision_tree_path,
                                                  take_profit_policy=self.take_profit_policy)
        del stage_label  # retained in the stable orchestrator helper interface
        schema = self._joint_direct_contract(stage, schema, messages)
        reply = self._analysis_backend.run(
            AnalysisRoleRequest(
                role=stage,
                messages=messages,
                schema=schema,
                thinking=thinking,
                reasoning_effort=reasoning_effort,
                snapshot_hash=snapshot_hash,
                cutoff_ts_open=cutoff_ts_open,
                agent_context=agent_context,
            ),
            on_reasoning_token=on_reasoning_token,
            on_content_token=on_content_token,
            cancel_token=cancel_token,
            on_attempt_error=on_attempt_error,
        ).reply
        pipeline = getattr(self._settings, "analysis_pipeline", None)
        if pipeline is not None and pipeline.pipeline == "pa_vpa_joint":
            try:
                self._check_direct_stop(reply, stage)
            except ModelCallFailure as exc:
                # Retain the actual response/usage, not a fictitious network failure.
                exc.role_reply = reply
                if on_attempt_error is not None:
                    on_attempt_error(exc)
                raise
        return reply

    @staticmethod
    def _provider_failure_payload(
        exc: ModelCallFailure,
        *,
        stage: str,
    ) -> dict[str, Any]:
        return {
            **({"role_stop": exc.original.stop.model_dump(mode="json")} if hasattr(exc.original, "stop") else {}),
            "type": "provider_error",
            "stage": stage,
            "failure_kind": exc.failure.kind,
            "status_code": exc.failure.status_code,
            "retryable": exc.failure.retryable,
            "message": str(exc),
            "attempts": [dict(attempt) for attempt in exc.attempts],
        }
