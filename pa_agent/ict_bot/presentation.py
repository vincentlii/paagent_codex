"""Host-owned ICT status projection; dashboard reads this JSON, never a ledger."""

from __future__ import annotations

import json
import time

from pa_agent.operations.runtime_state import _atomic_write_json

MAX_STATUS_BYTES = 262_144


def status_path(paths):
    return paths.runtime_status_path.parent / "ict.json"


def _text(value, size=2400):
    return value[:size] if isinstance(value, str) else None


def _count(value):
    return value if type(value) is int and value >= 0 else None


def _scheduling(value):
    if not isinstance(value, dict) or value.get("protocol") != "ict_managed_wake_v1":
        return {}
    result = {
        key: _count(value.get(key))
        for key in (
            "claimed_tasks",
            "inherited_task_slots",
            "charged_task_slots",
            "known_model_calls",
            "model_call_status_unknown_tasks",
            "day_claimed_tasks",
            "entry_tasks_remaining",
            "management_tasks_remaining",
            "management_claimed_tasks",
            "suppressed_watch_observations",
            "pending_lifecycle_events",
            "next_review_ms",
            "failed_tasks",
        )
    }
    counts = value.get("trigger_counts", {})
    result["trigger_counts"] = {
        key: _count(counts[key])
        for key in ("initial_review", "panoramic_review", "review_due", "watch", "lifecycle")
        if isinstance(counts, dict) and key in counts
    }
    result["analysis_metrics"] = _analysis_metrics(value.get("analysis_metrics"))
    batch = value.get("research_batch")
    if isinstance(batch, dict):
        result["research_batch"] = {
            **{key: _text(batch.get(key), 120) for key in ("batch_id", "sha256", "stop_reason")},
            **{
                key: _count(batch.get(key))
                for key in (
                    "starts_ms",
                    "ends_ms",
                    "remaining_tasks",
                    "remaining_opportunity_tasks",
                )
            },
        }
    return result | {"protocol": "ict_managed_wake_v1", "model_cost": None}


def _analysis_metrics(value):
    from .metrics import USAGE_FIELDS, nonnegative

    if not isinstance(value, dict):
        return {}
    result = {}
    for scope in ("all_claimed_tasks", "day_claimed_tasks"):
        row = value.get(scope)
        if not isinstance(row, dict):
            continue
        usage = row.get("usage", {})
        parsed = {
            "tasks": _count(row.get("tasks")),
            "incomplete_usage_tasks": _count(row.get("incomplete_usage_tasks")),
            "cost": None,
            "p95": None,
            "usage": {
                key: {
                    field: _count(usage.get(key, {}).get(field))
                    for field in ("known_subtotal", "known_tasks", "unknown_tasks")
                }
                for key in USAGE_FIELDS
            },
        }
        for key in ("end_to_end_ms", "model_latency_ms"):
            field = row.get(key, {})
            parsed[key] = {
                "observed_tasks": _count(field.get("observed_tasks")),
                "unknown_tasks": _count(field.get("unknown_tasks")),
                "max": nonnegative(field.get("max")),
                "mean": nonnegative(field.get("mean")),
            }
        result[scope] = parsed
    return result


def _paper_disposition(value):
    if not isinstance(value, dict) or value.get("route") != "local_paper_v1":
        return {}
    return {
        "route": "local_paper_v1",
        "eligible": value.get("eligible") if type(value.get("eligible")) is bool else None,
        "order_action_present": value.get("order_action_present") is True,
        "reason": _text(value.get("reason"), 80),
        "admission_stop_reason": _text(value.get("admission_stop_reason"), 120),
        "quantity_basis": "normalized_remaining_fraction_not_contract_count",
        "net_reward_risk": None,
        "exchange_execution_enabled": False,
    }


def publish_observation(
    paths,
    observation,
    *,
    now_ms=None,
    decision=None,
    simulation=None,
    model_connected=False,
    failure=None,
):
    """Whitelist the offline host's observation; do not publish candles or prompts."""
    packet, wake = observation["packet"], observation["wake"]
    value = {
        "schema_version": "ict_status_v1",
        "bot_id": "zeussy_ict",
        "updated_at_ms": int(time.time() * 1000) if now_ms is None else now_ms,
        "service_state": "offline_observation",
        "model_connected": model_connected is True,
        "exchange_execution_enabled": False,
        "observation": {
            "cutoff_ms": packet["cutoff_ms"],
            "data_ready": packet["data_ready"],
            "wake_status": wake["status"],
            "job_id": wake["job_id"],
            "unavailable": packet["unavailable"],
        },
        "catalog_summary": observation.get("catalog_summary", {}),
        "versions": {
            key: observation[key]
            for key in ("packet_digest", "catalog_sha256", "knowledge_manifest_sha256")
        },
        "simulation": simulation or {"status": "not_started", "gross_r": None, "net_r": None},
        "failure": _text(failure, 120),
        "scheduling": _scheduling(observation.get("scheduling")),
    }
    batch = value["scheduling"].get("research_batch")
    if (
        batch
        and simulation
        and simulation.get("status") in ("pending", "open", "ambiguous")
        and (
            batch["stop_reason"]
            or not batch["starts_ms"] <= value["updated_at_ms"] < batch["ends_ms"]
            or batch["remaining_tasks"] == 0
        )
    ):
        value["failure"] = "llm_management_stopped_protection_continues"
    if decision is not None:
        analysis = decision["draft"]["analysis"]
        value["analysis"] = {
            "background": analysis["background"],
            "competing_paths": analysis["primary_path"] + "\n" + analysis["alternative_path"],
            "wait_for": analysis["wait_for"],
            "invalidation": analysis["invalidation"],
        }
        value["decision"] = {
            "action": decision["draft"]["action"],
            "delivered_at_ms": decision["delivered_at_ms"],
        }
        value["execution_disposition"] = _paper_disposition(decision.get("execution_disposition"))
    _atomic_write_json(status_path(paths), value)
    return value


def build_ict_payload(paths, *, now_ms=None):
    from .playbook.status import read_status

    now = int(time.time() * 1000) if now_ms is None else now_ms
    result = {
        "schema_version": "ict_dashboard_v1",
        "bot_id": "zeussy_ict",
        "health": "unavailable",
        "updated_at_ms": None,
        "model_connected": False,
        "exchange_execution_enabled": False,
        "market": "OKX US100 / US500",
        "decision_granularity": "5m",
        "session": "纽约日盘 · 官方日历",
        "observation": {},
        "catalog_summary": {},
        "versions": {},
        "analysis": {},
        "failure": None,
        "scheduling": {},
        "decision": {},
        "execution_disposition": {},
        "simulation": {"status": "not_started", "gross_r": None, "net_r": None},
        "playbook": {kind: read_status(paths, kind, now=now) for kind in ("forward", "execution")},
    }
    try:
        with status_path(paths).open("rb") as handle:
            data = handle.read(MAX_STATUS_BYTES + 1)
        if len(data) > MAX_STATUS_BYTES:
            return result
        raw = json.loads(data)
        if (
            not isinstance(raw, dict)
            or raw.get("schema_version") != "ict_status_v1"
            or raw.get("bot_id") != "zeussy_ict"
            or raw.get("exchange_execution_enabled") is not False
        ):
            return result
        updated = _count(raw.get("updated_at_ms"))
        if updated is None or updated > now + 30_000:
            return result
        result["updated_at_ms"] = updated
        result["health"] = "stale" if now - updated > 90_000 else "offline_observation"
        # A model connection is a separate capability, not inferred from a task reservation.
        result["model_connected"] = raw.get("model_connected") is True
        result["failure"] = _text(raw.get("failure"), 120)
        result["scheduling"] = _scheduling(raw.get("scheduling"))
        result["execution_disposition"] = _paper_disposition(raw.get("execution_disposition"))
        decision = raw.get("decision") or {}
        if isinstance(decision, dict):
            result["decision"] = {
                "action": _text(decision.get("action"), 32),
                "delivered_at_ms": _count(decision.get("delivered_at_ms")),
            }
        sim = raw.get("simulation") or {}
        if isinstance(sim, dict):
            result["simulation"] = {
                "status": _text(sim.get("status"), 40),
                "gross_r": _text(sim.get("gross_r"), 48),
                "net_r": None,
                "closed_trades": _count(sim.get("closed_trades")),
                "ambiguous": _count(sim.get("ambiguous")),
                "cost_coverage": "unknown",
                "fill_basis": "ohlc_counterfactual",
            }
        source = raw.get("observation") or {}
        if isinstance(source, dict):
            result["observation"] = {
                "cutoff_ms": _count(source.get("cutoff_ms")),
                "data_ready": source.get("data_ready") is True,
                "wake_status": _text(source.get("wake_status"), 64),
                "job_id": _text(source.get("job_id"), 64),
                "unavailable": (
                    [
                        _text(x, 160)
                        for x in source.get("unavailable", [])[:20]
                        if isinstance(x, str)
                    ]
                    if isinstance(source.get("unavailable", []), list)
                    else []
                ),
            }
        counts = raw.get("catalog_summary") or {}
        if isinstance(counts, dict):
            result["catalog_summary"] = {
                key: _count(counts.get(key))
                for key in (
                    "candidate_families",
                    "scenario_branches",
                    "management_intents",
                    "source_cases",
                    "unresolved_claims",
                )
            }
        versions = raw.get("versions") or {}
        if isinstance(versions, dict):
            result["versions"] = {
                key: _text(versions.get(key), 64)
                for key in ("packet_digest", "catalog_sha256", "knowledge_manifest_sha256")
            }
        analysis = raw.get("analysis") or {}
        if isinstance(analysis, dict):
            result["analysis"] = {
                key: _text(analysis.get(key))
                for key in ("background", "competing_paths", "wait_for", "invalidation")
            }
    except (OSError, ValueError, TypeError, AttributeError):
        return result
    return result
