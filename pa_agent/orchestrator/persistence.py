"""Host-owned durable result delivery and partial failure recording."""
from datetime import datetime
from typing import Callable
from pa_agent.records.schema import AnalysisRecord
from pa_agent.util.threading import OrchestratorEvent
from pa_agent.orchestrator.pipeline_support import _usage_from_call_attempts

def persist_full(
    self,
    record: AnalysisRecord,
    on_event: Callable[[OrchestratorEvent], None],
) -> bool:
    """Persist a completed record and emit an event matching the write result."""
    self._apply_pipeline_record(record)
    if record.analysis_pipeline is not None:
        from pa_agent.execution.delivery import validated_delivery
        record.analysis_timing = validated_delivery(record, now_ms=int(datetime.now().timestamp() * 1000))
    self._record_metrics(record)
    record.usage_total = _usage_from_call_attempts(record.call_attempts)
    result = self._pending_writer.save_full(record)
    ok = bool(getattr(result, "ok", True))
    if not ok:
        on_event(OrchestratorEvent.RecordSaveFailed)
    elif not bool(getattr(result, "audit_ok", True)):
        on_event(OrchestratorEvent.RecordAuditFailed)
    return ok
def persist_partial(
    self,
    record: AnalysisRecord,
    reason: str,
    on_event: Callable[[OrchestratorEvent], None],
) -> bool:
    """Persist a partial record without confusing it with a completed result."""
    self._apply_pipeline_record(record)
    self._record_metrics(record)
    record.usage_total = _usage_from_call_attempts(record.call_attempts)
    result = self._pending_writer.save_partial(record, reason)
    ok = result is not None and bool(getattr(result, "ok", True))
    if not ok:
        on_event(OrchestratorEvent.RecordSaveFailed)
    elif not bool(getattr(result, "audit_ok", True)):
        on_event(OrchestratorEvent.RecordAuditFailed)
    return ok
