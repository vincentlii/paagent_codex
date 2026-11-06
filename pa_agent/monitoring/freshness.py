"""Forward-only decision deadline, derived from frozen execution identity."""
def forward_analysis_deadline_ms(task):
    frame = getattr(getattr(task, "payload", None), "frame", None)
    raw = (getattr(frame, "data_metadata", {}) or {}).get("trade_execution_context")
    if not isinstance(raw, dict) or raw.get("commission_gate") != "net_rr_v1":
        return None  # Historic accepted tasks retain their original protocol.
    from pa_agent.ai.trade_execution_context import TradeExecutionContext
    context = TradeExecutionContext.model_validate(raw)
    # New analysis admission ends at the next 1h close; pending order TTL is separate.
    return context.source_close_ms + 3_600_000
