import json
import sqlite3

from pa_agent.operations.forward_coverage import read_forward_coverage


def test_registered_close_denominator_deduplicates_revisions_and_separates_cohorts(tmp_path):
    path = tmp_path/'monitor.sqlite3'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE monitoring_jobs (task_id TEXT, asset_key TEXT, source TEXT, venue TEXT, '
                   'symbol TEXT, timeframe TEXT, cohort_id TEXT, snapshot_hash TEXT, submission_status TEXT, '
                   'completion_status TEXT, analysis_status TEXT, analysis_success INT, task_created_at_ms INT)')
        db.execute('CREATE TABLE monitoring_frozen_tasks (task_id TEXT, payload_json TEXT)')
        for i, cohort, ts, status, success in [(1,'a',1800000000000,'completed',1),
            (2,'a',1800000000000,'failed',0), (3,'a',1800007200000,'decision_expired',0),
            (4,'b',1800000000000,None,0)]:
            db.execute('INSERT INTO monitoring_jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (str(i),'binance|BTC|1h','binance','BINANCE','BTC','1h',cohort,str(i),'accepted',
                 'completed' if status else None,status,success,i))
            db.execute('INSERT INTO monitoring_frozen_tasks VALUES (?,?)', (str(i), json.dumps(
                {'payload': {'frame': {'bars': [{'ts_open': ts}]}}})))
    before = path.read_bytes()
    report = read_forward_coverage(path)
    a,b = report['groups']
    assert a['task_count'] == 3 and a['observed_source_closes'] == 2
    assert a['success_coverage'] == .5 and a['snapshot_revisions'] == 1
    assert a['elapsed_grid_gap_count'] == 1 and a['latest_task_outcomes']['expired'] == 1
    assert b['success_coverage'] == 0 and b['latest_task_outcomes']['pending'] == 1
    assert report['scope'] == 'registered_tasks_only' and path.read_bytes() == before


def test_missing_or_legacy_frozen_payload_does_not_invent_hourly_coverage(tmp_path):
    assert read_forward_coverage(tmp_path/'missing')['status'] == 'unavailable'
