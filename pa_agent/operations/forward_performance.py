"""Measure the selected forward window using locally received scheduler evidence."""

import json
import sqlite3
from collections import Counter, defaultdict

from pa_agent.ai.analysis_metrics import PROVIDER_TOKEN_FIELDS
from pa_agent.ai.provider_failures import RUNTIME_COVERAGE_REASONS
from pa_agent.operations.forward_coverage import HOUR_MS, _percentile, _source_open, read_forward_coverage
from pa_agent.operations.forward_freeze import ForwardFreezeStore
from pa_agent.operations.forward_ledger import read_tasks
from pa_agent.operations.forward_selection import first_accepted


MIN_FULL_CHAINS = 20
LATENCY_LIMITS_MS = (220_000, 300_000)
_ROLES = frozenset(("stage1", "vpa_evidence", "stage2"))
_IDENTITY = ("asset_key", "cohort_id", "source", "venue", "symbol", "timeframe")
_ASSET_IDENTITY = ("asset_key", "source", "venue", "symbol", "timeframe")


def _distribution(values, population):
    return {"known_count": len(values), "unknown_count": population - len(values),
            "p50": _percentile(values, .5), "p95": _percentile(values, .95)}


def _measurement(attempt, field):
    roles = attempt["roles"]
    if not roles:
        return None, False
    values = [role["values"].get(field) for role in roles if role["model_call_started"] is not False]
    if not values:
        # A role receipt can positively prove that no model call was started.
        return (0, True) if field in PROVIDER_TOKEN_FIELDS else (None, False)
    known = [value for value in values if value is not None]
    prior_known = all(role["prior_attempt_usage_known"] is True
                      for role in roles if role["model_call_started"] is not False)
    return (sum(known) if known else None), len(known) == len(values) and prior_known


def _tokens(attempts, field, *, journal_complete):
    values = [_measurement(attempt, field) for attempt in attempts]
    known = [value for value, _ in values if value is not None]
    complete = sum(complete for _, complete in values)
    return {"known_sum": sum(known) if known else None, "complete_attempt_count": complete,
            "incomplete_attempt_count": len(values) - complete,
            "total": sum(known) if values and complete == len(values) and journal_complete else None}


def _attempt_summary(attempts, *, journal_complete):
    return {
        "count": len(attempts),
        "execution_latency_ms": _distribution(
            [a["execution_latency_ms"] for a in attempts if a["execution_latency_ms"]], len(attempts)),
        "queue_latency_ms": _distribution(
            [a["queue_latency_ms"] for a in attempts if a["queue_latency_ms"] is not None], len(attempts)),
        "provider_tokens": {name: _tokens(attempts, name, journal_complete=journal_complete)
                            for name in PROVIDER_TOKEN_FIELDS},
        "provider_reported_cost_usd": _tokens(attempts, "cost_usd", journal_complete=journal_complete),
    }


def _full_chains(attempts, *, journal_complete):
    times = [a["execution_latency_ms"] for a in attempts if a["execution_latency_ms"]]
    totals = [value for a in attempts for value, complete in [_measurement(a, "total_tokens")] if complete]
    elapsed = _distribution(times, len(attempts))
    tokens = _distribution(totals, len(attempts))
    status = "insufficient_samples"
    if len(attempts) >= MIN_FULL_CHAINS:
        if not journal_complete or len(times) != len(attempts):
            status = "incomplete_measurements"
        else:
            passed = all(elapsed[key] <= bound
                         for key, bound in zip(("p50", "p95"), LATENCY_LIMITS_MS, strict=True))
            status = "thresholds_met_in_observed_window" if passed else "thresholds_exceeded"
    return {"count": len(attempts), "status": status, "execution_latency_ms": elapsed, "total_tokens": tokens}


def _task_scope(tasks, identities, *, start, end, identity_fields):
    in_scope, missing_source = {}, 0
    for task in tasks:
        if tuple(task[key] for key in identity_fields) in identities and task["task_created_at_ms"] <= end:
            source_open = _source_open(task)
            if source_open is None:
                if task["task_created_at_ms"] > start:
                    missing_source += 1
            elif start < source_open + HOUR_MS <= end:
                close = source_open + HOUR_MS
                if task["task_created_at_ms"] < close:
                    missing_source += 1
                else:
                    in_scope[task["task_id"]] = (task, close)
    return in_scope, missing_source


def _scoped_attempts(rows, scope):
    attempts = []
    for row in rows:
        task_id = row["task_id"]
        if task_id not in scope:
            continue
        task, close = scope[task_id]
        if row["completed_at_ms"] < task["task_created_at_ms"]:
            continue
        attempt = dict(row)
        origin = attempt.get("admission_origin")
        attempt["admission_origin"] = origin if origin in ("scheduled", "manual") else "unknown"
        roles = json.loads(attempt.pop("role_metrics_json") or "null")
        if roles is not None and (not isinstance(roles, list) or any(
            not isinstance(role, dict) or not isinstance(role.get("values"), dict)
            or not isinstance(role.get("stage"), str)
            or "model_call_started" not in role or "prior_attempt_usage_known" not in role
            for role in roles
        )):
            raise ValueError("invalid role measurement receipt")
        attempts.append(attempt | {"symbol": task["symbol"], "cohort_id": task["cohort_id"],
                                   "source_close_ms": close, "roles": roles})
    return attempts


def _receipt_gaps(scope, attempts, first, *, end):
    seen = {(a["task_id"], a["completed_at_ms"], a["run_id"]) for a in attempts}
    missing, pending = set(), set()
    for task_id, (task, _) in scope.items():
        received = task.get("completed_at_ms")
        first_receipt = first.get(task_id)
        if first_receipt is not None and first_receipt[0] <= end:
            if (task_id, *first_receipt) not in seen:
                missing.add(task_id)
        if task.get("completion_status") and (type(received) is not int or (
            received <= end and (task_id, received, task.get("run_id")) not in seen
        )):
            missing.add(task_id)
        submitted = task.get("submitted_at_ms")
        if task.get("submission_status") == "accepted" and type(submitted) is int and submitted <= end:
            if type(received) is not int or received > end or submitted > received:
                pending.add(task_id)
    return len(missing), len(pending)


def _failed_reasons(attempts):
    return dict(Counter(
        attempt["runtime_failure_reason"] if attempt["runtime_failure_reason"] in RUNTIME_COVERAGE_REASONS else "unknown"
        for attempt in attempts if attempt["analysis_success"] != 1
    ))


def read_forward_performance(monitoring_db, freeze_db, freeze_id, *, now_ms, limit, reader):
    """Return successful chains, failed attempts, role metrics, and coverage separately."""
    report = {"protocol": "forward_performance_v1", "freeze_id": freeze_id, "status": "unavailable"}
    if freeze_db is None:
        return report | {"reason": "freeze_registry_required"}
    try:
        window = next((item for item in ForwardFreezeStore(freeze_db).list_windows()
                       if item["freeze_id"] == freeze_id), None)
        if window is None:
            return report | {"reason": "freeze_not_registered"}
        start = window["started_at_ms"]
        end = min(now_ms, window["ended_at_ms"] or now_ms)
        if start is None or start >= end:
            return report | {"reason": "observation_window_not_elapsed"}
        assets = window["definition"]["assets"]
        identities = {tuple(asset[key] for key in _IDENTITY) for asset in assets}
        asset_identities = {tuple(asset[key] for key in _ASSET_IDENTITY) for asset in assets}
        with reader(monitoring_db) as db:
            tasks = read_tasks(db, limit=limit + 1)
            scope, missing_source = _task_scope(
                tasks[:limit], identities, start=start, end=end, identity_fields=_IDENTITY,
            )
            window_scope, window_missing_source = _task_scope(
                tasks[:limit], asset_identities, start=start, end=end, identity_fields=_ASSET_IDENTITY,
            )
            rows = db.execute(
                "SELECT * FROM monitoring_attempt_completions WHERE completed_at_ms>? AND completed_at_ms<=? "
                "ORDER BY attempt_id DESC LIMIT ?", (start, end, limit + 1),
            ).fetchall()
            first_rows = db.execute(
                "SELECT task_id, completed_at_ms, run_id FROM monitoring_first_completions "
                "WHERE completed_at_ms>? AND completed_at_ms<=? ORDER BY completed_at_ms DESC LIMIT ?",
                (start, end, limit + 1),
            ).fetchall()
        window_attempts = _scoped_attempts(rows[:limit], window_scope)
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
        return report | {"reason": "performance_ledger_unavailable"}

    first = {row["task_id"]: (row["completed_at_ms"], row["run_id"]) for row in first_rows[:limit]}
    attempts = [attempt for attempt in window_attempts if attempt["task_id"] in scope]
    missing_completions, pending = _receipt_gaps(scope, attempts, first, end=end)
    window_missing_completions, window_pending = _receipt_gaps(window_scope, window_attempts, first, end=end)
    truncated = max(len(rows), len(tasks), len(first_rows)) > limit
    journal_complete = not (truncated or missing_source or missing_completions or pending)
    window_complete = not (truncated or window_missing_source or window_missing_completions or window_pending)
    versions = defaultdict(list)
    for task, close in scope.values():
        versions[(task["asset_key"], task["cohort_id"], close)].append(task)
    first_ids = {first_accepted(items)["task_id"] for items in versions.values()}
    successful = {}
    failed = []
    for attempt in attempts:
        if attempt["analysis_success"] != 1:
            failed.append(attempt)
            continue
        if attempt["admission_origin"] != "scheduled":
            continue
        started = {role["stage"] for role in attempt["roles"] or [] if role["model_call_started"] is True}
        if _ROLES <= started and attempt["task_id"] in first_ids:
            successful.setdefault(attempt["task_id"], attempt)
    role_calls = defaultdict(list)
    for attempt in attempts:
        for role in attempt["roles"] or []:
            role_calls[role["stage"]].append(role)
    by_role = {}
    for name, calls in sorted(role_calls.items()):
        by_role[name] = {
            "call_count": len(calls),
            "model_started_count": sum(c["model_call_started"] is True for c in calls),
            "unknown_start_count": sum(c["model_call_started"] is None for c in calls),
            "backend_wall_ms": _distribution(
                [c["values"]["backend_wall_ms"] for c in calls if c["values"].get("backend_wall_ms") is not None],
                len(calls)),
            "provider_tokens": {field: _tokens([{"roles": [c]} for c in calls], field,
                                                journal_complete=journal_complete)
                                for field in PROVIDER_TOKEN_FIELDS},
        }
    coverage = read_forward_coverage(
        monitoring_db, now_ms=end, start_exclusive_ms=start, ledger_observed_at_ms=now_ms, limit=limit,
    )
    selected_cohorts = {asset["asset_key"]: asset["cohort_id"] for asset in assets}
    selected_groups = []
    other_cohort_groups = []
    for group in coverage["groups"]:
        selected = selected_cohorts.get(group["asset_key"])
        if selected is None:
            continue
        if group["cohort_id"] == selected:
            selected_groups.append(group)
        elif any(window["effective_start_exclusive_ms"] is not None
                 for window in group["eligibility_windows"] or ()):
            # A stale fee or tick can change cohort while the same asset remains enabled.
            other_cohort_groups.append(group)
    coverage["groups"] = selected_groups
    coverage["other_cohort_groups"] = other_cohort_groups
    return report | {
        "status": "available", "source_commit": window["definition"]["source_commit"],
        "start_exclusive_ms": start, "end_inclusive_ms": end, "journal_complete": journal_complete,
        "missing_source_task_count": missing_source, "missing_terminal_receipt_count": missing_completions,
        "pending_task_count": pending,
        "truncated": truncated, "coverage": coverage,
        "successful_full_chains": _full_chains(list(successful.values()), journal_complete=journal_complete),
        "all_attempts": _attempt_summary(attempts, journal_complete=journal_complete),
        "attempt_origins": dict(Counter(a["admission_origin"] for a in attempts)),
        "failed_attempts": _attempt_summary(failed, journal_complete=journal_complete),
        "failed_reasons": _failed_reasons(failed),
        "window_attempts": {
            "summary": _attempt_summary(window_attempts, journal_complete=window_complete),
            "journal_complete": window_complete,
            "missing_source_task_count": window_missing_source,
            "missing_terminal_receipt_count": window_missing_completions,
            "pending_task_count": window_pending,
            "failed_reasons": _failed_reasons(window_attempts),
        },
        "other_cohort_attempts": [attempt for attempt in window_attempts if attempt["task_id"] not in scope],
        "roles": by_role, "attempts": attempts,
    }
