"""PA role transport, streaming and repair calls bound to one frozen stage."""
from __future__ import annotations

from pa_agent.orchestrator.pipeline_support import _attempt_failure_status, _emit_buffered_stream
from pa_agent.util.threading import OrchestratorEvent


class PaRoleCall:
    def __init__(self, orchestrator, *, stage, ledger, cancel_token, on_event,
                 on_reasoning, on_content, snapshot_hash, cutoff_ts_open, agent_context):
        self.orchestrator = orchestrator
        self.stage = stage
        self.label, self.retry_event = {
            'stage1': ('Stage 1', OrchestratorEvent.Stage1Retry),
            'stage2': ('Stage 2', OrchestratorEvent.Stage2Retry),
        }[stage]
        self.ledger = ledger
        self.cancel_token = cancel_token
        self.on_event = on_event
        self.on_reasoning = on_reasoning
        self.on_content = on_content
        self.snapshot_hash = snapshot_hash
        self.cutoff_ts_open = cutoff_ts_open
        self.agent_context = agent_context
        self.thinking, self.effort = orchestrator._thinking_params(stage)
        self.replies = []
        self.reasoning_streamed = False
        self.content_streamed = False

    def _reasoning(self, chunk):
        self.reasoning_streamed = True
        if self.on_reasoning is not None:
            self.on_reasoning(chunk)

    def _content(self, chunk):
        self.content_streamed = True
        if self.on_content is not None:
            self.on_content(chunk)

    def emit_buffered(self, reply):
        if not self.reasoning_streamed and reply.reasoning_content:
            _emit_buffered_stream(reply.reasoning_content, self.on_reasoning)
        if not self.content_streamed and reply.content:
            _emit_buffered_stream(reply.content, self.on_content)

    def request(self, messages, *, repair=False):
        if repair:
            self.on_event(self.retry_event)
        self.reasoning_streamed = False
        self.content_streamed = False
        reply = self.orchestrator._stream_chat_resilient(
            messages, stage=self.stage,
            on_reasoning_token=self._reasoning, on_content_token=self._content,
            cancel_token=self.cancel_token, thinking=self.thinking, reasoning_effort=self.effort,
            stage_label=self.label + (' repair' if repair else ''),
            on_attempt_error=lambda exc: self.ledger.append(
                self.stage, messages, reply=getattr(exc, 'role_reply', None),
                failure_metadata=getattr(exc, 'analysis_attempt', None),
                status=_attempt_failure_status(exc), error_type=type(exc).__name__),
            snapshot_hash=self.snapshot_hash, cutoff_ts_open=self.cutoff_ts_open,
            agent_context=self.agent_context,
        )
        if repair:
            self.emit_buffered(reply)
            self.ledger.append(self.stage, messages, reply=reply)
        self.replies.append(reply)
        return reply

    def retry(self, messages):
        return self.request(messages, repair=True)
