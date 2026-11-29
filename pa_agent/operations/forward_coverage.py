"""Read-only registered-task coverage plus separately declared runtime eligibility.

Legacy fields retain their registered-task denominator and bounded history.
Scheduled fields use complete UTC 1h closes in (now-lookback, now], intersected
with (window start, window end]. A clock close is eligibility, never observed
market evidence. Only source-bound analysis_success=1 can satisfy a slot.
"""

import itertools
import json
import math
import re
import sqlite3
import time
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

from pa_agent.agent_runtime.codex_worker import safe_worker_diagnostic
from pa_agent.ai.provider_failures import RUNTIME_COVERAGE_REASONS, runtime_coverage_reason
from pa_agent.operations.forward_selection import first_accepted

HOUR_MS = 3_600_000
_IDENTITY = ("source", "venue", "symbol", "timeframe")
_FAILURES = ("rate_limited", "circuit_open", "budget", "other")
_FROZEN_SOURCE_OPEN_SQL = (
    "CASE WHEN json_valid(f.payload_json) THEN CASE WHEN "
    "json_type(f.payload_json,'$.payload.frame.bars[0].ts_open') IN ('integer','real') "
    "THEN json_extract(f.payload_json,'$.payload.frame.bars[0].ts_open') END END"
)
_COMPLETION_FIELDS = (
    "completion_status", "analysis_status", "analysis_success", "completed_at_ms",
    "error_type", "error_message", "worker_diagnostic_json", "runtime_failure_reason",
    "queue_latency_ms", "execution_latency_ms",
)


def _exact_frozen_bar_open(value):
    # Exchange adapters store KlineBar.ts_open as a JSON number, often a float.
    # Only convert whole floats within the exact consecutive integer range.
    if type(value) is float and 0 <= value < 2**53 and value.is_integer():
        value = int(value)
    return value if type(value) is int and 0 <= value < 2**63 else None


def _epoch(value, *, milliseconds=False):
    # Frozen frame.ts_open historically accepts seconds or milliseconds.
    if type(value) is not int or not 0 <= value < 2**63:
        return None
    return value if milliseconds or value >= 10**12 else value * 1000


def _source_open(job):
    for name in ("source_open_ms", "source_open"):
        if job.get(name) is not None:
            return _epoch(job[name], milliseconds=name.endswith("_ms"))
    return _epoch(_exact_frozen_bar_open(job.get("frozen_source_open")))


def _outcome(job):
    return (
        "successful"
        if job.get("analysis_success") == 1
        else "expired"
        if job.get("analysis_status") in {"decision_expired","stale_before_start"}
        else "failed"
        if job.get("completion_status")
        else "pending"
        if job.get("submission_status") == "accepted"
        else "admission_blocked"
    )


def _failure_class(job, reason):
    if reason:
        if reason in {"quota_exhausted", "transient_rate_limit", "rate_limit_unspecified", "rate_limited"}:
            return "rate_limited"
        return reason if reason in {"budget", "circuit_open"} else "other"
    # Classify internally; never return any raw exception or error message.
    text = " ".join(
        str(job.get(key) or "").lower()
        for key in ("error_type", "error_message", "analysis_status", "submission_status")
    )
    if re.search(r"circuit[_ -]?open|circuitbreakeropen", text):
        return "circuit_open"
    if "budget" in text:
        return "budget"
    if re.search(r"rate[_ -]?limit|ratelimit|too many requests|\b429\b", text):
        return "rate_limited"
    return "other"


def _job_diagnostic(job):
    try:
        return safe_worker_diagnostic(json.loads(job.get("worker_diagnostic_json") or "null"))
    except (ValueError, TypeError):
        return {}


def _failure_reason(job):
    reason = job.get("runtime_failure_reason")
    if isinstance(reason, str) and reason in RUNTIME_COVERAGE_REASONS:
        return reason
    return runtime_coverage_reason({"diagnostic": _job_diagnostic(job)})


def _percentile(values, fraction):
    if not values:
        return None
    values = sorted(values)
    position = (len(values) - 1) * fraction
    low = math.floor(position)
    high = math.ceil(position)
    return values[low] + (values[high] - values[low]) * (position - low)


def _columns(db, table):
    return {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}


def _load_jobs(db, tables, limit, *, now_ms):
    if "monitoring_jobs" not in tables:
        return []
    columns = _columns(db, "monitoring_jobs")
    names = (
        "task_id",
        "first_submission_status",
        "asset_key",
        "source",
        "venue",
        "symbol",
        "timeframe",
        "cohort_id",
        "snapshot_hash",
        "submission_status",
        "task_created_at_ms",
        "source_open_ms",
        "source_open",
        *_COMPLETION_FIELDS,
    )
    selection = [f"j.{name}" if name in columns else f"NULL AS {name}" for name in names]
    frozen = "monitoring_frozen_tasks" in tables
    # Extract just the opening clock from the potentially large frozen payload.
    selection.append(f"{_FROZEN_SOURCE_OPEN_SQL if frozen else 'NULL'} AS frozen_source_open")
    has_clock = "completed_at_ms" in columns
    has_first = "monitoring_first_completions" in tables
    if has_first:
        selection.extend(f"c.{field} AS first_{field}" for field in _COMPLETION_FIELDS)
    rows = [
        dict(row)
        for row in db.execute(
            "SELECT "
            + ",".join(selection)
            + " FROM monitoring_jobs j "
            + ("LEFT JOIN monitoring_frozen_tasks f ON f.task_id=j.task_id " if frozen else "")
            + ("LEFT JOIN monitoring_first_completions c ON c.task_id=j.task_id " if has_first else "")
            + ("WHERE typeof(j.task_created_at_ms)='integer' AND j.task_created_at_ms<=? " if has_clock else "")
            + "ORDER BY j.task_created_at_ms DESC LIMIT ?",
            (now_ms,limit+1) if has_clock else (limit+1,),
        )
    ]
    for row in rows:
        row['completion_clock_status'] = 'known' if has_clock else 'legacy_current_ledger_only'
        first = {field: row.pop(f"first_{field}", None) for field in _COMPLETION_FIELDS}
        first_received = _epoch(first["completed_at_ms"], milliseconds=True)
        row["first_completion"] = None
        if (first["completion_status"] and first_received is not None
                and row["task_created_at_ms"] <= first_received <= now_ms):
            row["first_completion"] = first
        row["legacy_first_completion"] = (
            has_first and bool(row["completion_status"]) and first["completion_status"] is None
        )
        if has_clock and (row['completion_status'] or row['analysis_success']):
            received = _epoch(row['completed_at_ms'],milliseconds=True)
            if received is None or received < row['task_created_at_ms']:
                row['completion_clock_status'] = 'unknown'
            elif received > now_ms:
                row['completion_clock_status'] = 'future'
            if row['completion_clock_status'] != 'known':
                for field in _COMPLETION_FIELDS:
                    row[field] = None
                if row["first_completion"] is not None:
                    row.update(row["first_completion"])
    return rows


def _scheduled_fields(windows, jobs, *, start_ms, now_ms, ledger_observed_at_ms, truncated):
    result = {
        "expected_source_closes": None,
        "scheduled_successful_closes": None,
        "scheduled_success_coverage": None,
        "unregistered_source_closes": None,
        "scheduled_coverage_status": "unknown",
        "expected_source_open_ms": None,
        "eligibility_windows": None,
        "denominator_basis": None,
    }
    if not windows:
        return result
    result["eligibility_windows"] = []
    for window in windows:
        start = max(start_ms, window["started_at_ms"])
        end = min(now_ms, window["closed_at_ms"] if window["closed_at_ms"] is not None else now_ms)
        result["eligibility_windows"].append(
            {
                **{
                    key: window[key]
                    for key in (
                        "window_id",
                        "source",
                        "venue",
                        "symbol",
                        "timeframe",
                        "started_at_ms",
                        "last_seen_at_ms",
                        "closed_at_ms",
                        "close_reason",
                    )
                },
                "effective_start_exclusive_ms": start if start < end else None,
                "effective_end_inclusive_ms": end if start < end else None,
            }
        )
    if any(
        window["last_seen_at_ms"] > ledger_observed_at_ms
        or (window["closed_at_ms"] is not None and window["closed_at_ms"] > ledger_observed_at_ms)
        for window in windows
    ):
        result["scheduled_coverage_status"] = "clock_regressed"
        return result
    expected = set()
    for window in windows:
        if window["timeframe"] != "1h":
            return result
        start = max(start_ms, window["started_at_ms"])
        end = min(now_ms, window["closed_at_ms"] if window["closed_at_ms"] is not None else now_ms)
        identity = tuple(window[key] for key in _IDENTITY)
        expected.update(
            (identity, close)
            for close in range(
                (start // HOUR_MS + 1) * HOUR_MS, (end // HOUR_MS) * HOUR_MS + 1, HOUR_MS
            )
        )
    result["expected_source_closes"] = len(expected)
    result["expected_source_open_ms"] = sorted({close - HOUR_MS for _, close in expected})
    result["denominator_basis"] = {
        "protocol": "runtime_eligibility_1h_utc_v1",
        "unit": "unique_source_close",
        "market_observation": False,
        "timeframe": "1h",
        "source_open_offset_ms": -HOUR_MS,
        "start_exclusive_ms": start_ms,
        "end_inclusive_ms": now_ms,
        "window_boundary": "start_exclusive_end_inclusive",
        "task_scope": "matching_asset_cohort_source_venue_symbol_timeframe",
    }
    if truncated:
        result["scheduled_coverage_status"] = "truncated"
        return result
    registered, successful = set(), set()
    versions=defaultdict(list)
    for job in jobs:
        if job["source_open"] is None or job["timeframe"] != "1h" or job["source_open"] % HOUR_MS:
            continue
        key = (tuple(job[name] for name in _IDENTITY), job["source_open"] + HOUR_MS)
        if key in expected:
            registered.add(key)
            versions[key].append(job)
    for key,items in versions.items():
        if first_accepted(items).get('analysis_success')==1:
            successful.add(key)
    result.update(
        scheduled_successful_closes=len(successful),
        scheduled_success_coverage=len(successful) / len(expected) if expected else None,
        unregistered_source_closes=len(expected - registered),
        scheduled_coverage_status="known",
    )
    return result


def _group(asset, cohort, jobs, windows, *, start_ms, now_ms, ledger_observed_at_ms, truncated):
    closes = defaultdict(list)
    outcomes = Counter()
    failures = Counter(dict.fromkeys(_FAILURES, 0))
    reasons = Counter()
    latencies = {"queue": [], "execution": []}
    unknown = 0
    for job in jobs:
        outcome = _outcome(job)
        outcomes[outcome] += 1
        source_open = _source_open(job)
        # Keep registered-only history intact; grid matching is scheduled-only.
        job["source_open"] = source_open
        if source_open is None:
            unknown += 1
        else:
            closes[source_open].append(job)
        event_ms = (
            source_open + HOUR_MS
            if source_open is not None and job["timeframe"] == "1h"
            else job.get("task_created_at_ms")
        )
        if type(event_ms) is int and start_ms < event_ms <= now_ms:
            audited = job["first_completion"] or job
            if _outcome(audited) in {"failed", "expired", "admission_blocked"}:
                reason = _failure_reason(audited)
                failures[_failure_class(audited, reason)] += 1
                if reason:
                    reasons[reason] += 1
            for kind, samples in latencies.items():
                latency = job.get(f"{kind}_latency_ms")
                if type(latency) in (int, float) and math.isfinite(latency) and latency >= 0:
                    samples.append(latency)
    accepted = [(first_accepted(values), values) for values in closes.values()]
    successful = sum(job.get("analysis_success") == 1 for job, _ in accepted)
    recovered = sum(job.get("analysis_success") != 1 and any(v.get("analysis_success") == 1 for v in values)
                    for job, values in accepted)
    first_outcomes = Counter(_outcome(job["first_completion"]) for job, _ in accepted if job["first_completion"])
    same_task_retry_success = sum(
        job.get("analysis_success") == 1 and _outcome(job["first_completion"]) in {"failed", "expired"}
        for job, _ in accepted if job["first_completion"]
    )
    stamps = sorted(closes)
    gaps = (
        sum(max(0, (b - a) // HOUR_MS - 1) for a, b in itertools.pairwise(stamps))
        if jobs and all(job["timeframe"] == "1h" for job in jobs)
        else None
    )
    identities={tuple(r.get(k) for k in _IDENTITY) for r in (windows or jobs)}
    identity=dict(zip(_IDENTITY,next(iter(identities)),strict=True)) if len(identities)==1 else {}
    return dict(
        **identity,
        asset_key=asset,
        cohort_id=cohort,
        task_count=len(jobs),
        future_completion_count=sum(job['completion_clock_status']=='future' for job in jobs),
        unknown_completion_time_count=sum(job['completion_clock_status']=='unknown' for job in jobs),
        legacy_completion_clock_count=sum(job['completion_clock_status']=='legacy_current_ledger_only' for job in jobs),
        latest_task_outcomes=dict(outcomes),
        observed_source_closes=len(closes),
        successful_source_closes=successful,
        later_revision_success_closes=recovered,
        same_task_retry_success_closes=same_task_retry_success,
        first_accepted_terminal_outcomes=dict(first_outcomes),
        legacy_first_completion_count=sum(job["legacy_first_completion"] for job in jobs),
        success_coverage=successful / len(closes) if closes else None,
        unknown_source_close_tasks=unknown,
        snapshot_revisions=sum(max(0, len(values) - 1) for values in closes.values()),
        first_source_open_ms=stamps[0] if stamps else None,
        last_source_open_ms=stamps[-1] if stamps else None,
        elapsed_grid_gap_count=gaps,
        failure_classes=dict(failures),
        **({"failure_reasons": dict(reasons)} if reasons else {}),
        **{f"{kind}_latency_p{percent}_ms": _percentile(samples, percent/100)
           for kind, samples in latencies.items() for percent in (50,90)},
        **_scheduled_fields(windows, jobs, start_ms=start_ms, now_ms=now_ms,
                            ledger_observed_at_ms=ledger_observed_at_ms, truncated=truncated),
    )


def read_forward_coverage(db_path: Path, *, limit=20000, now_ms=None, lookback_hours=24,
                          start_exclusive_ms=None, ledger_observed_at_ms=None):
    """Return legacy registered groups plus recent schedule/failure/latency fields.

    Groups are (asset_key, cohort_id); scheduled identities additionally match
    source/venue/symbol/timeframe. Revisions satisfy a source close at most once.
    Queue and handler execution percentiles use separate finite, nonnegative
    samples. Failures count latest task outcomes, not independent source closes.
    Completion clocks are enforced for modern ledgers when available; legacy
    tables retain a labeled, current-ledger-only view.
    Recent diagnostics use real source close, otherwise task creation time.
    expected_source_open_ms lists eligibility keys, not market bars. Each
    eligibility_windows entry includes original/effective close boundaries
    (effective bounds are None when the lookback intersection is empty);
    denominator_basis declares the grid, unit, identity and non-observation.
    No windows => scheduled fields None/unknown. Truncated task history keeps
    the known expected count but withholds scheduled outcomes and denominator
    ratios. Missing/old DBs are read-only and never create tables or files.
    A finished forward window can have a cutoff (now_ms) earlier than the
    report clock (ledger_observed_at_ms). The latter only checks the clock on
    the eligibility intervals; closes and task receipts still use the cutoff.
    """
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    if _epoch(now_ms, milliseconds=True) is None:
        raise ValueError("now_ms must be a nonnegative integer epoch millisecond")
    if ledger_observed_at_ms is None:
        ledger_observed_at_ms = now_ms
    if _epoch(ledger_observed_at_ms, milliseconds=True) is None or ledger_observed_at_ms < now_ms:
        raise ValueError("ledger observation clock must be at or after the coverage cutoff")
    if type(lookback_hours) is not int or lookback_hours <= 0:
        raise ValueError("lookback_hours must be a positive integer")
    if type(limit) is not int or not 0 < limit < 2**63 - 1:
        raise ValueError("limit must be a positive bounded integer")
    if start_exclusive_ms is not None and (
        _epoch(start_exclusive_ms, milliseconds=True) is None or start_exclusive_ms >= now_ms
    ):
        raise ValueError("coverage start must precede the report clock")
    start_ms = now_ms - lookback_hours * HOUR_MS if start_exclusive_ms is None else start_exclusive_ms
    result = {
        "protocol": "registered_close_coverage_v1",
        "status": "unavailable",
        "groups": [],
        "scope": "registered_tasks_only",
        "unobserved_eligibility": "unknown",
        "scheduled_scope": "eligible_runtime_windows_1h_utc",
        "scope_description": "success_coverage: registered tasks; scheduled_*: declared runtime eligibility, not observed bars",
        "window_boundary": "start_exclusive_end_inclusive; UTC 1h source closes only",
        "coverage_window": {"start_exclusive_ms": start_ms, "end_inclusive_ms": now_ms},
    }
    path = Path(db_path).resolve()
    if not path.is_file():
        return result
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")  # one consistent snapshot of windows and jobs
            tables = {
                row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            if not {"monitoring_jobs", "forward_slot_windows"} & tables:
                return result
            rows = _load_jobs(db, tables, limit, now_ms=now_ms)
            windows = (
                [
                    dict(row)
                    for row in db.execute(
                        "SELECT * FROM forward_slot_windows WHERE started_at_ms <= ? "
                        "AND (closed_at_ms IS NULL OR closed_at_ms > ? OR window_id IN "
                        "(SELECT MAX(window_id) FROM forward_slot_windows GROUP BY asset_key,cohort_id)) "
                        "ORDER BY window_id",
                        (now_ms, start_ms),
                    )
                ]
                if "forward_slot_windows" in tables
                else []
            )
            decisions = ([dict(row) for row in db.execute('SELECT asset_key,cohort_id,status,COUNT(*) AS count '
                'FROM forward_runtime_decisions WHERE at_ms>? AND at_ms<=? '
                'GROUP BY asset_key,cohort_id,status',(start_ms,now_ms))]
                if 'forward_runtime_decisions' in tables else [])
            source_failures = ([dict(row) for row in db.execute('SELECT asset_key,cohort_id,category,COUNT(*) AS count '
                'FROM forward_source_failures WHERE at_ms>? AND at_ms<=? GROUP BY asset_key,cohort_id,category',
                (start_ms,now_ms))] if 'forward_source_failures' in tables else [])
        truncated = len(rows) > limit
        grouped_jobs, grouped_windows = defaultdict(list), defaultdict(list)
        for row in rows[:limit]:
            grouped_jobs[(row["asset_key"], row["cohort_id"])].append(row)
        for window in windows:
            grouped_windows[(window["asset_key"], window["cohort_id"])].append(window)
        keys = grouped_jobs.keys() | grouped_windows.keys()
        groups = [
            _group(
                asset,
                cohort,
                grouped_jobs[(asset, cohort)],
                grouped_windows[(asset, cohort)],
                start_ms=start_ms,
                now_ms=now_ms,
                ledger_observed_at_ms=ledger_observed_at_ms,
                truncated=truncated,
            )
            for asset, cohort in sorted(keys, key=lambda key: tuple(str(v) for v in key))
        ]
        for group in groups:
            group['runtime_decisions']={r['status']:r['count'] for r in decisions
                if r['asset_key']==group['asset_key'] and r['cohort_id']==group['cohort_id']}
            group['source_failure_classes']={r['category']:r['count'] for r in source_failures
                if r['asset_key']==group['asset_key'] and r['cohort_id']==group['cohort_id']}
        return result | {"status": "available", "groups": groups, "truncated": truncated}
    except (OSError, sqlite3.Error, TypeError, ValueError):
        return result
