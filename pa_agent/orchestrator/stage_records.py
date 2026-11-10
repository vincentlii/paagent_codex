"""Host record construction and terminal events for the two PA stages."""
from __future__ import annotations

import copy
import logging
from dataclasses import dataclass
from typing import Any, Callable, Literal

from pa_agent.orchestrator.pipeline_support import (
    _apply_validation_to_call_attempts,
    _completed_run_status,
    _enrich_stage1_validation_message,
    _enrich_stage2_validation_message,
    _validation_failure_status,
    _with_run_outcome,
)
from pa_agent.util.threading import OrchestratorEvent

logger = logging.getLogger("pa_agent.orchestrator.two_stage")


@dataclass(frozen=True)
class StageRecords:
    orchestrator: Any
    stage: Literal["stage1", "stage2"]
    mode: str
    on_event: Callable

    @property
    def failed_event(self):
        return {"stage1": OrchestratorEvent.Stage1Failed, "stage2": OrchestratorEvent.Stage2Failed}[self.stage]

    def _partial(self, record, *, updates, status, reason, storage_reason, event):
        record = _with_run_outcome(record.model_copy(update=updates), status=status,
            requested_vpa_mode=self.mode, reason=reason)
        self.orchestrator._persist_partial(record, storage_reason, self.on_event)
        self.on_event(event)
        return record

    def cancelled(self, record, reason, *, updates=None):
        return self._partial(record, updates=updates or {}, status="cancelled", reason=reason,
            storage_reason="user_cancelled", event=OrchestratorEvent.Cancelled)

    def provider_failure(self, record, exc, *, updates, repair=False):
        label = {"stage1": "Stage 1", "stage2": "Stage 2"}[self.stage]
        if not repair:
            if exc.failure.kind == "role_stopped":
                logger.info("%s analysis role stopped: %s", label, exc)
            else:
                logger.warning("%s provider failure (%s): %s", label, exc.failure.kind, exc)
        failure = self.orchestrator._provider_failure_payload(exc, stage=self.stage)
        if repair:
            failure["phase"] = "validation_retry"
        updates = {**updates, "exception": failure}
        if exc.failure.kind == "cancelled":
            return self.cancelled(record, str(exc), updates=updates)
        return self._partial(record, updates=updates, status="unavailable_provider", reason=str(exc),
            storage_reason="provider_error", event=self.failed_event)

    def validation_audit(self, record, ledger, validation):
        events = validation.validation_events or []
        _apply_validation_to_call_attempts(ledger.calls, arm=ledger.arm, stage=self.stage,
            validation_events=events, result=validation.result)
        return record.model_copy(update={
            "call_attempts": copy.deepcopy(ledger.calls),
            "validation_audit": [*record.validation_audit, *({"stage": self.stage, **event} for event in events)],
        })

    def validation_failure(self, record, validation, *, updates):
        err = validation.result
        enrich = {"stage1": _enrich_stage1_validation_message, "stage2": _enrich_stage2_validation_message}[self.stage]
        message = enrich(err, validation.reply)
        logger.warning("Stage %s validation failed: category=%s message=%s", self.stage[-1], err.category, message)
        failure = {
            "type": "provider_error" if err.category == "e" else "validation_error",
            "stage": self.stage,
            "category": err.category,
            "message": message,
            "missing_fields": err.missing_fields,
            "invalid_fields": err.invalid_fields,
            "raw_text": err.raw_text,
            "parse_position": err.parse_position,
            "validation_attempts": validation.attempts,
        }
        if self.stage == "stage2":
            failure["code"] = err.code
        return self._partial(record, updates={**updates, "exception": failure},
            status=_validation_failure_status(err), reason=message,
            storage_reason=f"{self.stage}_{err.category}", event=self.failed_event)

    def complete(self, record, *, updates):
        status = _completed_run_status(record)
        record = _with_run_outcome(record.model_copy(update={**updates, "exception": None}),
            status=status, requested_vpa_mode=self.mode, official_path="pa_only")
        if self.orchestrator._persist_full(record, self.on_event):
            self.on_event(OrchestratorEvent.RecordSaved)
        return record
