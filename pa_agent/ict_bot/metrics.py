"""ICT actual/partial/unknown observation metrics, without cost estimates."""

import math

USAGE_FIELDS = ("prompt_tokens", "cached_prompt_tokens", "completion_tokens", "total_tokens")


def nonnegative(value, *, integer=False):
    if integer:
        return value if type(value) is int and value >= 0 else None
    return value if type(value) in (int, float) and value >= 0 and math.isfinite(value) else None


def decision_metrics(packet, response, *, delivered_at_ms):
    usage = response.get("usage") or {}
    fields = usage.get("reported_fields", ())
    actual = {
        key: nonnegative(usage.get(key), integer=True) if key in fields else None
        for key in USAGE_FIELDS
    }
    known = sum(v is not None for v in actual.values())
    tail_unknown = response.get("usage_extent") != "complete_reported_cli_turns"
    start = nonnegative(packet.get("market_context", {}).get("capture_started_at_ms"), integer=True)
    frozen = packet["frozen_at_ms"]
    end_to_end = (
        delivered_at_ms - start
        if start is not None and start <= frozen <= delivered_at_ms
        else None
    )
    return {
        "schema_version": "ict_decision_metrics_v1",
        "usage": actual,
        "usage_coverage": (
            "complete"
            if known == len(actual) and not tail_unknown
            else "partial" if known else "unknown"
        ),
        "usage_extent": response.get("usage_extent", "legacy_extent_unknown"),
        "usage_tail_unknown": tail_unknown,
        "model_called": (
            response.get("model_called") if type(response.get("model_called")) is bool else None
        ),
        "model_latency_ms": nonnegative(response.get("latency_ms")),
        "end_to_end_ms": end_to_end,
        "capture_ms": frozen - start if start is not None and start <= frozen else None,
        "frozen_to_host_delivery_ms": (
            delivered_at_ms - frozen if delivered_at_ms >= frozen else None
        ),
        "cost": None,
        "cost_coverage": "unknown",
        "overlapping_latencies_are_not_added": True,
        "evidence": response.get("evidence_metrics"),
        "model_round_trips": None,
    }


def evidence_metrics(events):
    seen = set()
    repeated = 0
    pages = 0
    for row in events:
        if row["kind"] not in ("resource_page", "curated_teaching_page", "curated_fact_page"):
            continue
        pages += 1
        key = (row["kind"], row.get("object_id", row["id"]), row["sha256"], row["page_index"])
        repeated += key in seen
        seen.add(key)
    return {
        "schema_version": "ict_evidence_metrics_v1",
        "audited_events": len(events),
        "audited_bytes": sum(r["bytes"] for r in events),
        "page_receipts": pages,
        "repeated_page_receipts": repeated,
        "sdk_success_requests": sum(r["kind"] == "sdk_success" for r in events),
        "sdk_error_requests": sum(r["kind"] == "sdk_error" for r in events),
        "reuse_receipts": sum(r["kind"] == "curated_reuse" for r in events),
        "bytes_basis": "audited_page_payload_not_model_tokens_or_exact_wire_bytes",
        "model_round_trips": None,
    }


def summarize_metrics(values):
    rows = [r if isinstance(r, dict) else {} for r in values]
    usage = {}
    for key in USAGE_FIELDS:
        known = [nonnegative(r.get("usage", {}).get(key), integer=True) for r in rows]
        actual = [v for v in known if v is not None]
        usage[key] = {
            "known_subtotal": sum(actual) if actual else None,
            "known_tasks": len(actual),
            "unknown_tasks": len(rows) - len(actual),
        }
    result = {
        "schema_version": "ict_aggregate_metrics_v1",
        "tasks": len(rows),
        "usage": usage,
        "cost": None,
        "p95": None,
        "model_round_trips": None,
        "incomplete_usage_tasks": sum(r.get("usage_tail_unknown", True) is not False for r in rows),
    }
    for key in ("end_to_end_ms", "model_latency_ms"):
        actual = [n for r in rows if (n := nonnegative(r.get(key))) is not None]
        result[key] = {
            "observed_tasks": len(actual),
            "unknown_tasks": len(rows) - len(actual),
            "max": max(actual) if actual else None,
            "mean": sum(actual) / len(actual) if actual else None,
        }
    return result
