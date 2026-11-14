"""Operational runtime admission and append-only retry observations."""
import math
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

COLD_RUNTIME_MS = 300_000  # Explicit operational prior, not an observed percentile.


def runtime_estimate(path, task, *, now_ms=None):
    now_ms = int(time.time()*1000) if now_ms is None else now_ms
    result=dict(runtime_ms=COLD_RUNTIME_MS,sample_count=0,basis='configured_cold_start_budget')
    if not Path(path).is_file():
        return result
    try:
        with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
            rows=db.execute('SELECT execution_latency_ms FROM monitoring_jobs WHERE asset_key=? '
                'AND cohort_id=? AND analysis_success=1 AND execution_latency_ms>0 '
                "AND typeof(completed_at_ms)='integer' AND completed_at_ms>=0 AND completed_at_ms<=? "
                'ORDER BY task_created_at_ms DESC, rowid DESC LIMIT 20', (task.asset_key,task.cohort_id,now_ms)).fetchall()
        values=sorted(float(r[0]) for r in rows if math.isfinite(float(r[0])))
        if values:
            result=dict(runtime_ms=math.ceil(values[math.ceil(.9*len(values))-1]),
                sample_count=len(values),basis='recent_successful_runtime_p90')
    except (OSError,sqlite3.Error,TypeError,ValueError,OverflowError):
        pass
    return result


def record_runtime_decision(path, task, *, status, at_ms, deadline_ms, estimate):
    """Do not replace the original model failure with a scheduling decision."""
    Path(path).parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(path,timeout=2)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS forward_runtime_decisions ('
            'id INTEGER PRIMARY KEY,task_id TEXT NOT NULL,asset_key TEXT NOT NULL,cohort_id TEXT NOT NULL,'
            'status TEXT NOT NULL,at_ms INTEGER NOT NULL,deadline_ms INTEGER NOT NULL,'
            'runtime_ms INTEGER NOT NULL,sample_count INTEGER NOT NULL,basis TEXT NOT NULL)')
        db.execute('INSERT INTO forward_runtime_decisions '
            '(task_id,asset_key,cohort_id,status,at_ms,deadline_ms,runtime_ms,sample_count,basis) '
            'VALUES (?,?,?,?,?,?,?,?,?)',(task.task_id,task.asset_key,task.cohort_id,status,
                at_ms,deadline_ms,estimate['runtime_ms'],estimate['sample_count'],estimate['basis']))


def existing_slot_store(path):
    if not Path(path).is_file():
        return None
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
        exists=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='forward_slot_windows'").fetchone()
    if exists:
        from pa_agent.monitoring.forward_slots import ForwardSlotStore
        return ForwardSlotStore(path)
    return None


def record_source_failure(path, task, *, at_ms, error):
    # Persist only the deterministic category; exception text may contain URLs.
    text=(type(error).__name__+' '+str(error)).lower()
    category=('rate_limited' if re.search(r'rate.?limit|\b429\b',text) else 'other')
    Path(path).parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(path,timeout=2)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS forward_source_failures ('
            'id INTEGER PRIMARY KEY,asset_key TEXT NOT NULL,cohort_id TEXT NOT NULL,'
            'at_ms INTEGER NOT NULL,category TEXT NOT NULL)')
        db.execute('INSERT INTO forward_source_failures(asset_key,cohort_id,at_ms,category) VALUES (?,?,?,?)',
            (task.asset_key,task.cohort_id,at_ms,category))
