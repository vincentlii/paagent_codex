"""Versioned call measurements; legacy zero-filled counters are not evidence."""
from __future__ import annotations

import math

from pa_agent.ai.role_contracts import AnalysisMetric


PROVIDER_TOKEN_FIELDS = ("prompt_tokens", "cached_prompt_tokens", "completion_tokens", "total_tokens")
_FORWARD_METRIC_FIELDS = (
    *PROVIDER_TOKEN_FIELDS, "backend_wall_ms", "initial_context_bytes", "evidence_response_bytes",
    "mcp_payload_bytes", "evidence_mcp_call_count", "evidence_latency_ms", "transport_attempt_count", "cost_usd",
    "process_ms", "last_evidence_to_process_end_ms", "mcp_baseline_receipts",
)


def forward_role_measurements(record):
    """Project only measured numbers and fixed role labels for the scheduler ledger."""
    if record is None or not isinstance(getattr(record, "call_attempts", None), list):
        return None
    rows = []
    for call in record.call_attempts:
        if not isinstance(call, dict):
            return None
        stage = call.get("stage")
        started = call.get("model_call_started")
        metrics = call.get("metrics")
        values = {}
        prior_known = None
        if isinstance(metrics, dict) and metrics.get("protocol_version") == "analysis_metrics_v1":
            raw = metrics.get("values")
            prior_known = metrics.get("prior_attempt_usage_known")
            if isinstance(raw, dict):
                for field in _FORWARD_METRIC_FIELDS:
                    item = raw.get(field)
                    if not isinstance(item, dict):
                        continue
                    value = item.get("value")
                    if (item.get("status") == "actual" and type(value) in (int, float)
                            and math.isfinite(value) and value >= 0):
                        values[field] = value
                    else:
                        values[field] = None
        rows.append({
            "stage": stage if stage in ("stage1", "vpa_evidence", "stage2", "joint_stage2") else "unknown",
            "model_call_started": started if type(started) is bool else None,
            "prior_attempt_usage_known": prior_known if type(prior_known) is bool else None,
            "values": values,
        })
    return rows


def metric(value, unit, source, *, estimated=False):
    return AnalysisMetric(
        status="unknown" if value is None else "estimated" if estimated else "actual",
        value=value, unit=unit, source=source,
    ).model_dump(mode="json")


def evidence_observation(events):
    """Aggregate an available audit while preserving each missing measurement."""
    result = {"evidence_events": list(events), "evidence_call_count": len(events),
              "evidence_denied_count": sum(event.get("status") == "denied" for event in events)}
    for name, field in (("evidence_response_bytes", "response_bytes"),
                        ("retrieval_context_tokens", "response_tokens"),
                        ("evidence_latency_ms", "latency_ms")):
        result[name] = sum(event[field] for event in events) if all(field in event for event in events) else None
    return result


def call_metrics(usage, runtime, *, wall_ms=None):
    reported = set(getattr(usage, "reported_fields", ()) or ())
    values = {
        name: metric(getattr(usage, name, None) if name in reported else None,
                     "tokens", "provider_usage")
        for name in PROVIDER_TOKEN_FIELDS
    }
    for name, unit, estimated in (
        ("initial_context_bytes", "bytes", False),
        ("initial_context_tokens", "tokens", True),
        ("retrieval_context_tokens", "tokens", True),
        ("evidence_response_bytes", "bytes", False),
        ("evidence_call_count", "count", False),
        ("evidence_denied_count", "count", False),
        ("evidence_latency_ms", "milliseconds", False),
        ("decision_packet_bytes", "bytes", False),
        ("decision_packet_tokens", "tokens", True),
        ("optional_evidence_call_count", "count", False),
        ("admission_wait_ms", "milliseconds", False),
    ):
        value = runtime.get(name)
        event_field = {"evidence_response_bytes": "response_bytes",
                       "retrieval_context_tokens": "response_tokens",
                       "evidence_latency_ms": "latency_ms"}.get(name)
        if event_field and any(event.get(event_field) is None for event in (runtime.get("evidence_events") or ())):
            value = None
        values[name] = metric(value, unit, "host_evidence_accounting", estimated=estimated)
    events = runtime.get("evidence_events")
    mcp_calls = None
    if events is not None and all(
        type(event.get("mcp_call_index")) is int and event["mcp_call_index"] > 0
        for event in events
    ):
        mcp_calls = len({event["mcp_call_index"] for event in events})
    elif runtime.get("analysis_backend") == "direct":
        mcp_calls = 0
    values["evidence_mcp_call_count"] = metric(mcp_calls, "count", "host_mcp_audit")
    if runtime.get("evidence_transport_policy") is not None:
        baseline_receipts = sum(
            event.get("status") == "ok" and event.get("baseline_assembled") is True
            and type(event.get("mcp_payload_bytes")) is int and event["mcp_payload_bytes"] > 0
            for event in events or ()
        )
        values["mcp_baseline_receipts"] = metric(baseline_receipts or None, "count", "host_mcp_audit")
        for name, unit, estimated in (("mcp_payload_bytes", "bytes", False), ("mcp_payload_tokens", "tokens", True)):
            observed = [(event.get("mcp_call_index"), event[name]) for event in events or ()
                        if type(event.get(name)) is int and event[name] >= 0]
            complete = (mcp_calls is not None and mcp_calls > 0
                        and len(observed) == len({index for index, _ in observed}) == mcp_calls)
            values[name] = metric(sum(value for _, value in observed) if complete else None, unit,
                                  "mcp_structured_payload", estimated=estimated)
    timings = runtime.get("timings") or {}
    for name in ("process_ms", "queue_ms", "worker_wall_ms", "spool_wall_ms",
                 "last_evidence_to_final_ms"):
        values[name] = metric(timings.get(name), "milliseconds", "host_clock")
    if runtime.get("evidence_transport_policy") is not None:
        values["last_evidence_to_process_end_ms"] = metric(
            timings.get("last_evidence_to_process_end_ms"), "milliseconds", "host_clock",
        )
    values["backend_wall_ms"] = metric(wall_ms, "milliseconds", "host_monotonic")
    values["cost_usd"] = metric(None, "usd", "billing_not_reported")
    transport_count = len(runtime.get("transport_attempts") or ())
    values["transport_attempt_count"] = metric(transport_count or None, "count", "host_attempt_ledger")
    return {"protocol_version": "analysis_metrics_v1", "scope": "role_call",
            "usage_scope": "final_response_only" if transport_count > 1 else "reported_response",
            "prior_attempt_usage_known": transport_count <= 1, "values": values}


def summarize_call_metrics(calls):
    """Preserve missing coverage; never convert partial totals into full costs."""
    calls = list(calls)
    keys = set().union(*(set((c.get("metrics") or {}).get("values", {})) for c in calls))
    result = {}
    for key in sorted(keys):
        items = [(c.get("metrics") or {}).get("values", {}).get(key) for c in calls]
        known = [AnalysisMetric.model_validate(v) for v in items if v is not None]
        actual = [v.value for v in known if v.status == "actual"]
        estimated = [v.value for v in known if v.status == "estimated"]
        result[key] = {"actual_count": len(actual), "estimated_count": len(estimated),
                       "unknown_count": len(calls) - len(actual) - len(estimated),
                       "actual_sum": sum(actual) if actual else None,
                       "estimated_sum": sum(estimated) if estimated else None,
                       "complete_actual": len(actual) == len(calls) and bool(calls)}
    return {"protocol_version": "analysis_metrics_v1", "calls": len(calls),
            "model_calls": sum(c["model_call_started"] for c in calls)
            if all(type(c.get("model_call_started")) is bool for c in calls) else None,
            "prior_attempt_usage_known": bool(calls) and all(
                (c.get("metrics") or {}).get("prior_attempt_usage_known", False) for c in calls),
            "usage_coverage_complete": bool(calls) and all(
                (c.get("metrics") or {}).get("prior_attempt_usage_known", False) for c in calls)
            and all(result.get(key, {}).get("complete_actual", False) for key in
                    ("prompt_tokens", "completion_tokens", "total_tokens", "cached_prompt_tokens")),
            "values": result}
