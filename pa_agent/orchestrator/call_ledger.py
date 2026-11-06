"""One call-attempt recorder used by diagnosis and decision steps."""
from pa_agent.orchestrator.pipeline_support import _call_attempt_entry


class CallAttemptLedger:
    def __init__(self, *, backend_id, arm, calls):
        self.backend_id, self.arm = backend_id, arm
        self.calls = list(calls)

    def append(self, stage, messages, *, reply=None, status="received", validation_category=None,
               error_type=None, failure_metadata=None):
        attempt = 1 + sum(c.get("arm") == self.arm and c.get("stage") == stage for c in self.calls)
        self.calls.append(_call_attempt_entry(arm=self.arm, stage=stage, attempt=attempt,
            messages=messages, reply=reply, status=status, validation_category=validation_category,
            error_type=error_type, backend_id=self.backend_id, failure_metadata=failure_metadata))
