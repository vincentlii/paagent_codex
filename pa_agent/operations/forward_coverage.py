"""Read-only, cohort-separated coverage of actually registered source closes."""
from collections import defaultdict, Counter
from contextlib import closing
from pathlib import Path
import sqlite3


def read_forward_coverage(db_path: Path, *, limit=20000):
    result = dict(protocol="registered_close_coverage_v1", status="unavailable", groups=[],
                  scope="registered_tasks_only", unobserved_eligibility="unknown")
    path = Path(db_path).resolve()
    if not path.is_file():
        return result
    try:
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=2)) as db:
            db.row_factory = sqlite3.Row
            frozen = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='monitoring_frozen_tasks'").fetchone()
            expression = ("json_extract(f.payload_json,'$.payload.frame.bars[0].ts_open')"
                          if frozen else "NULL")
            rows = db.execute(
                f"SELECT j.asset_key,j.source,j.venue,j.symbol,j.timeframe,j.cohort_id,j.snapshot_hash,"
                f"j.submission_status,j.completion_status,j.analysis_status,j.analysis_success,{expression} AS source_open "
                "FROM monitoring_jobs j "
                + ("LEFT JOIN monitoring_frozen_tasks f ON f.task_id=j.task_id " if frozen else "")
                + "ORDER BY j.task_created_at_ms DESC LIMIT ?", (limit+1,)).fetchall()
        truncated = len(rows) > limit
        grouped = defaultdict(list)
        for row in rows[:limit]:
            grouped[(row['asset_key'], row['cohort_id'])].append(dict(row))
        groups = []
        for (asset, cohort), jobs in sorted(grouped.items()):
            closes = defaultdict(list)
            outcomes = Counter()
            for job in jobs:
                status = ('successful' if job['analysis_success'] == 1 else
                          'expired' if job['analysis_status'] == 'decision_expired' else
                          'failed' if job['completion_status'] else
                          'pending' if job['submission_status'] == 'accepted' else 'admission_blocked')
                outcomes[status] += 1
                raw = job['source_open']
                if raw is not None:
                    ts = int(raw)
                    closes[ts if ts >= 10**12 else ts*1000].append(status)
            successful = sum('successful' in values for values in closes.values())
            stamps = sorted(closes)
            # Elapsed grid gaps are observable; whether each missing slot was eligible is not.
            gaps = (sum(max(0, (b-a)//3_600_000-1) for a, b in zip(stamps, stamps[1:]))
                    if jobs[0]['timeframe'] == '1h' else None)
            groups.append(dict(asset_key=asset, cohort_id=cohort, task_count=len(jobs),
                latest_task_outcomes=dict(outcomes), observed_source_closes=len(closes),
                successful_source_closes=successful,
                success_coverage=successful/len(closes) if closes else None,
                unknown_source_close_tasks=sum(j['source_open'] is None for j in jobs),
                snapshot_revisions=sum(max(0, len(v)-1) for v in closes.values()),
                first_source_open_ms=stamps[0] if stamps else None,
                last_source_open_ms=stamps[-1] if stamps else None,
                elapsed_grid_gap_count=gaps))
        return result | dict(status="available", groups=groups, truncated=truncated)
    except (OSError, sqlite3.Error, TypeError, ValueError):
        return result
