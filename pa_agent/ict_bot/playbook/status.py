"""Bounded Host projections; consumers read JSON only, never a trading ledger."""

import json
from decimal import Decimal, InvalidOperation

from pa_agent.operations.runtime_state import _atomic_write_json

PROTOCOL = "ict_playbook_status_v1"
MAX_BYTES = 262144


def status_path(paths, kind):
    if kind not in ("forward", "execution"):
        raise ValueError("unknown ICT status owner")
    return paths.runtime_status_path.parent / f"ict-playbook-{kind}.json"


def text(value, size=4000):
    return value[:size] if isinstance(value, str) else None


def count(value):
    return value if type(value) is int and value >= 0 else None


def number(value):
    try:
        return (
            str(value)
            if isinstance(value, (str, Decimal, int))
            and not isinstance(value, bool)
            and Decimal(value).is_finite()
            else None
        )
    except InvalidOperation:
        return None


def pick(value, *, strings=(), counts=(), numbers=(), flags=()):
    value = value if isinstance(value, dict) else {}
    return (
        {key: text(value.get(key)) for key in strings}
        | {key: count(value.get(key)) for key in counts}
        | {key: number(value.get(key)) for key in numbers}
        | {key: value.get(key) if type(value.get(key)) is bool else None for key in flags}
    )


def clean(value, kind):
    result = pick(value, strings=("mode", "day", "identity"), counts=("updated",))
    result |= {"protocol": PROTOCOL, "owner": kind}
    if kind == "execution":
        result |= pick(
            value, strings=("state", "operation", "warning", "review"), flags=("draining",)
        )
        return result | {"basis": "venue_actual_status_only", "net_cash": None}
    if "session_mode" in value:
        result["session_mode"] = text(value["session_mode"], 32)
    result["tasks"] = {
        key: count((value.get("tasks") or {}).get(key))
        for key in ("queued", "claimed", "received", "expired")
    }
    result["pnl"] = pick(
        value.get("pnl"),
        counts=("closed", "open", "pending", "unknown", "conservative", "net_known", "net_missing"),
        numbers=("known_gross_r_subtotal", "known_net_r_subtotal", "known_net_cash_subtotal"),
    ) | {"basis": "modeled_paper_only"}
    result["risk"] = pick(
        value.get("risk"),
        strings=("version", "stop", "last_rejection"),
        counts=("last_rejection_at",),
    )
    result["economic_calendar"] = pick(
        value.get("economic_calendar"), strings=("entry_block",), counts=("expires",)
    )
    if "retrospective" in value:
        result["retrospective"] = pick(
            value["retrospective"],
            strings=("state", "reason"),
            counts=("estimated_input_tokens", "remaining_review_tokens"),
        )
    result["calls"] = pick(
        value.get("calls"),
        counts=(
            "claimed",
            "management",
            "remaining",
            "reported_total_tokens",
            "unknown_usage",
            "incomplete",
            "last_elapsed_ms",
        ),
        strings=("batch_id", "stop_reason"),
    ) | {"cost": None}
    management = value.get("management") or {}
    result["management"] = {
        "status": text(management.get("status")),
        "last": pick(
            management.get("last"),
            strings=("event", "reason", "action", "stop"),
            counts=("at", "known"),
        ),
    }
    result["exposure"] = pick(
        value.get("exposure"),
        strings=("basis", "direction", "position", "revision"),
        numbers=("entry", "stop", "remaining", "tick"),
        counts=("target_completed", "opened"),
    )
    decision = value.get("decision") or {}
    result["decision"] = pick(
        decision,
        strings=("mode", "thesis", "direction"),
        numbers=("entry", "stop", "invalidation"),
        counts=("expires",),
    )
    result["decision"]["scenarios"] = [
        pick(row, strings=("scenario_id", "direction", "thesis"), counts=("arm_start", "arm_end"))
        for row in decision.get("scenarios", [])[:3]
        if isinstance(row, dict)
    ]
    result["capture_errors"] = [
        text(item, 160) for item in value.get("capture_errors", [])[:10] if isinstance(item, str)
    ]
    return result


def publish_forward(paths, report, *, now, calls=None, decision=None, exposure=None):
    rows = report.get("paper", [])
    closed = [row for row in rows if row.get("status") == "closed"]

    def subtotal(key):
        values = [Decimal(row[key]) for row in closed if number(row.get(key)) is not None]
        return str(sum(values)) if values else None

    last = next(
        (
            event
            for event in reversed(report.get("events", []))
            if event.get("event")
            in ("management_required", "management_applied", "management_rejected")
        ),
        {},
    )
    risk_reasons = {
        "daily_loss_budget",
        "weekly_loss_budget",
        "consecutive_loss_stop",
        "version_drawdown_stop",
        "version_expectation_stop",
        "session_loss_budget",
    }
    rejected = next(
        (
            event
            for event in reversed(report.get("events", []))
            if event.get("event") == "rejected" and event.get("reason") in risk_reasons
        ),
        {},
    )
    data = {
        "mode": report.get("mode"),
        "day": report.get("day"),
        "identity": report.get("identity"),
        "updated": now,
        "tasks": report.get("tasks", {}),
        "calls": calls or {},
        "decision": decision or {},
        "exposure": exposure or {},
        "risk": report.get("risk", {})
        | {"last_rejection": rejected.get("reason"), "last_rejection_at": rejected.get("at")},
        "economic_calendar": report.get("economic_calendar", {}),
        "capture_errors": report.get("capture_errors", []),
        "management": {"status": report.get("management_status"), "last": last},
        "pnl": {
            "closed": len(closed),
            "open": sum(row.get("status") == "open" for row in rows),
            "pending": sum(row.get("status") == "pending" for row in rows),
            "unknown": sum(row.get("status") == "unknown_path" for row in rows),
            "conservative": sum(bool(row.get("resolved_conservative")) for row in closed),
            "net_known": sum(number(row.get("modeled_net_r")) is not None for row in closed),
            "net_missing": sum(number(row.get("modeled_net_r")) is None for row in closed),
            "known_gross_r_subtotal": subtotal("gross_r"),
            "known_net_r_subtotal": subtotal("modeled_net_r"),
            "known_net_cash_subtotal": subtotal("modeled_net_cash"),
        },
    }
    if "session_mode" in report:
        data["session_mode"] = report["session_mode"]
    if "retrospective" in report:
        data["retrospective"] = report["retrospective"]
    value = clean(data, "forward")
    _atomic_write_json(status_path(paths, "forward"), value)
    return value


def publish_execution(paths, record, *, now):
    value = clean(record | {"updated": now}, "execution")
    _atomic_write_json(status_path(paths, "execution"), value)
    return value


def read_status(paths, kind, *, now):
    unavailable = {"protocol": PROTOCOL, "owner": kind, "health": "unavailable"}
    try:
        with status_path(paths, kind).open("rb") as handle:
            raw = handle.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            return unavailable
        value = json.loads(raw)
        if (
            not isinstance(value, dict)
            or value.get("protocol") != PROTOCOL
            or value.get("owner") != kind
        ):
            return unavailable
        updated = count(value.get("updated"))
        if updated is None or updated > now + 30000:
            return unavailable
        return clean(value, kind) | {"health": "stale" if now - updated > 90000 else "current"}
    except (OSError, ValueError, TypeError, AttributeError):
        return unavailable
