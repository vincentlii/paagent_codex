"""Read-only forward observation: actual fills, counterfactuals and coverage apart."""
import json
import math
import sqlite3
import time
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
from decimal import Decimal
from pathlib import Path

from pa_agent.execution.demo_contracts import DemoIntent, DemoOrderRequest, digest
from pa_agent.operations.demo_plan_view import order_ids, plan_view
from pa_agent.operations.forward_coverage import read_forward_coverage
from pa_agent.operations.forward_statistics import probability_summary


@contextmanager
def _reader(path):
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro', uri=True, timeout=1)) as db:
        deadline = time.monotonic()+2
        db.set_progress_handler(lambda: int(time.monotonic()>deadline), 1000)
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        yield db


def _bound_analyses(analysis_db, monitoring_db):
    with _reader(analysis_db) as db:
        db.row_factory = sqlite3.Row
        columns = {r[1] for r in db.execute('PRAGMA table_info(analysis_runs)')}
        review = 'a.review_context_json' if 'review_context_json' in columns else 'NULL'
        optional = ''.join(f',a.{key} AS {key}' if key in columns else f',NULL AS {key}' for key in (
            'order_type','snapshot_latest_ts_open','stage1_cycle_position','stage1_direction','stage1_gate_result'))
        db.execute('ATTACH DATABASE ? AS monitoring', (Path(monitoring_db).resolve().as_uri()+'?mode=ro',))
        rows = db.execute('SELECT a.run_id,a.estimated_win_rate,a.source_provider,a.venue,a.symbol,'
            f'a.timeframe,a.instrument_type,{review} AS review_json{optional},m.task_id,m.cohort_id,m.snapshot_hash,m.source AS task_source,'
            'm.venue AS task_venue,m.symbol AS task_symbol,m.timeframe AS task_timeframe '
            'FROM analysis_runs a JOIN monitoring.monitoring_jobs m ON m.run_id=a.run_id').fetchall()
    counts = Counter(r['run_id'] for r in rows)
    from pa_agent.operations.trading import _review
    return {r['task_id']: dict(r, canonical_review=_review(r['review_json'])) for r in rows
            if counts[r['run_id']] == 1 and r['source_provider']==r['task_source']
            and r['venue']==r['task_venue'] and r['symbol']==r['task_symbol']
            and r['timeframe']==r['task_timeframe']}


def _is_bound(intent, row):
    return bool(row and row['run_id'] == intent.run_id and row['snapshot_hash'] == intent.market_digest
        and row['source_provider'] == row['task_source'] == intent.source_identity['provider']
        and row['venue'] == row['task_venue'] == intent.source_identity['venue']
        and row['symbol'] == row['task_symbol'] == intent.source_identity['symbol']
        and row['timeframe'] == row['task_timeframe'] == intent.timeframe
        and row['instrument_type'] == intent.source_identity['instrument_type'])


def _actual_plan(db, row, intent, analysis):
    output = {'task_id': intent.task_id, 'run_id': intent.run_id, 'symbol': intent.inst_id,
        'source_identity': intent.source_identity,
        'cohort_id': analysis['cohort_id'] if analysis else None, 'intent_protocol': intent.schema_version,
        'disposition': intent.disposition, 'state': row['trade_state'], 'reason': row['reason'],
        'source_bar_ms': intent.source_bar_ms,'requested': bool(row['request']),
        'filled_quantity': row['filled'],'zero_entry_confirmed': False,'fee_r': None,
        'raw_prior': analysis['estimated_win_rate'] if analysis else None,
        'prediction_known_by_ms': intent.generated_at_ms, 'net_pnl_after_commission': None,
        'net_r': None, 'fees': None, 'outcome_known_at_ms': None, 'tp_first_label': None,
        'mae_r': None, 'mfe_r': None, 'excursion_status': "unavailable_without_verified_fill_path",
        'pnl_scope': "owned_fills_commission_only_funding_unallocated"}
    reference = db.execute("SELECT payload FROM events WHERE intent_id=? AND kind='execution_market_reference' "
                           "ORDER BY id DESC LIMIT 1", (intent.content_digest,)).fetchone()
    output['market_reference'] = json.loads(reference[0]) if reference else None
    output['canonical_review'] = analysis.get('canonical_review', {}) if analysis else {}
    if not row['request']:
        from pa_agent.execution.demo_contracts import client_id
        pinned = db.execute("SELECT value FROM metadata WHERE key='account'").fetchone()
        legs = db.execute('SELECT 1 FROM legs WHERE intent_id=? LIMIT 1',(intent.content_digest,)).fetchone()
        if pinned and not legs and row['trade_state']=='rejected' and Decimal(row['filled'])==0:
            cid = client_id(pinned[0],intent,'entry',1)
            conflict = db.execute("SELECT 1 FROM fills WHERE json_extract(body,'$.instId')=? "
                "AND json_extract(body,'$.clOrdId')=? LIMIT 1",(intent.inst_id,cid)).fetchone()
            output['zero_entry_confirmed'] = not bool(conflict)
        return output
    request = DemoOrderRequest.model_validate_json(row['request'])
    legs = [dict(r) for r in db.execute('SELECT * FROM legs WHERE intent_id=?', (intent.content_digest,))]
    children = [dict(r) for r in db.execute('SELECT t.* FROM triggered_orders t JOIN legs l '
        'ON l.client_id=t.parent_client_id WHERE l.intent_id=?', (intent.content_digest,))]
    ids = order_ids(legs, children)
    fills = [json.loads(r[0]) for r in db.execute(
        "SELECT body FROM fills WHERE json_extract(body,'$.instId')=? AND "
        "json_extract(body,'$.ordId') IN ("+','.join('?' for _ in ids)+')', (intent.inst_id, *ids))] if ids else []
    view = plan_view(intent, request, row, legs, children, fills, {}, intent.generated_at_ms)
    if (row['trade_state'] in ('closed','rejected') and view['display_status']=='cancelled'
            and not view['sync_required'] and view['pnl']=='0'):
        output['zero_entry_confirmed']=True
    if row['trade_state'] != 'closed' or view['display_status'] != 'closed' or view['sync_required'] or view['pnl'] is None:
        return output
    entered = Decimal(row['filled'])
    multiplier = request.notional/(request.px*request.sz)
    risk = entered * abs(intent.entry-intent.stop) * multiplier
    pnl = Decimal(view['pnl'])
    # plan_view already verifies exact fill quantities, sides, deduplication and fee currency.
    dedup = {(f['instId'], f['tradeId']): f for f in fills}
    fees = sum((Decimal(f['fee']) for f in dedup.values()), Decimal(0))
    output.update(net_pnl_after_commission=str(pnl), fees=str(fees),
        net_r=str(pnl/risk) if risk > 0 else None, structural_risk_usdt=str(risk),
        fee_r=str(-fees/risk) if risk > 0 else None,
        r_basis="filled_quantity_times_frozen_candidate_entry_stop_distance")
    terminal = db.execute("SELECT MAX(at_ms) FROM events WHERE intent_id=? AND kind='plan_terminal_observed_v1'",
                          (intent.content_digest,)).fetchone()[0]
    times = []
    for f in dedup.values():
        receipt = db.execute("SELECT MIN(at_ms) FROM events WHERE kind='exchange_fill_observed_v1' "
            "AND json_extract(payload,'$.inst_id')=? AND json_extract(payload,'$.trade_id')=? "
            "AND json_extract(payload,'$.payload_digest')=?", (f['instId'], f['tradeId'], digest(f))).fetchone()[0]
        if receipt is None or int(receipt) < int(f.get('fillTime') or 0):
            break
        times.append(int(receipt))
    if terminal and len(times) == len(dedup) and times and min(times) >= intent.generated_at_ms:
        output['outcome_known_at_ms'] = max(*times, int(terminal))
    labels = []
    for leg in legs:
        if leg['leg'] == 'entry':
            continue
        active_children = [c for c in children if c['parent_client_id'] == leg['client_id']
                           and Decimal(json.loads(c['body']).get('accFillSz', '0')) > 0]
        if leg['leg'] != 'oco':
            if Decimal(json.loads(leg['response']).get('accFillSz', '0')) > 0:
                labels.append(None)
        elif active_children:
            side = json.loads(leg['response']).get('actualSide')
            labels.extend([1 if side == 'tp' else 0 if side == 'sl' else None] * len(active_children))
    if labels and None not in labels and len(set(labels)) == 1 and output['outcome_known_at_ms']:
        output['tp_first_label'] = labels[0]
    return output


def read_forward_report(execution_db, analysis_db, monitoring_db, *, limit=20000, bootstrap_samples=1000,
                        now_ms=None, lookback_hours=24):
    report = {'protocol': "pa_vpa_forward_report_v1", 'status': "unavailable", 'actual_groups': [],
        'counterfactual_groups': [], 'coverage': read_forward_coverage(monitoring_db,limit=limit,
            now_ms=now_ms,lookback_hours=lookback_hours),
        'costs_uncovered': ["plan_allocated_funding"],
        'slippage_attribution': "unavailable_without_synchronous_benchmark",
        'evidence': "local_ledger_observation_not_profitability_or_causal_vpa_evidence"}
    try:
        analyses = _bound_analyses(analysis_db, monitoring_db)
        with _reader(execution_db) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute('SELECT * FROM intents ORDER BY rowid DESC LIMIT ?', (limit+1,)).fetchall()
            plans = []
            for row in rows[:limit]:
                intent = DemoIntent.model_validate_json(row['body'])
                analysis = analyses.get(intent.task_id)
                plans.append(_actual_plan(db, dict(row), intent, analysis if _is_bound(intent, analysis) else None))
        groups = defaultdict(list)
        for p in plans:
            groups[(p['cohort_id'] or 'unbound:'+p['task_id'], p['symbol'], p['intent_protocol'])].append(p)
        for (cohort, symbol, protocol), values in sorted(groups.items(), key=lambda kv: str(kv[0])):
            closed = [p for p in values if p['net_r'] is not None]
            report['actual_groups'].append({'cohort_id': cohort, 'symbol': symbol, 'intent_protocol': protocol,
                'plan_count': len(values), 'known_closed_count': len(closed),
                'states': dict(Counter(p['state'] for p in values)),
                'sum_net_r': str(sum((Decimal(p['net_r']) for p in closed), Decimal(0))) if closed else None,
                'probability': probability_summary([(p['raw_prior'], p['tp_first_label']) for p in closed
                                                if p['tp_first_label'] is not None]), 'plans': values})
        with _reader(analysis_db) as db:
            db.row_factory = sqlite3.Row
            db.execute('ATTACH DATABASE ? AS monitoring', (Path(monitoring_db).resolve().as_uri()+'?mode=ro',))
            report['counterfactual_groups'] = [dict(r) for r in db.execute(
                'SELECT m.cohort_id,c.assumption_version,c.status,c.outcome,COUNT(*) AS count '
                'FROM counterfactual_outcomes c JOIN (SELECT DISTINCT cohort_id,run_id FROM monitoring.monitoring_jobs) m ON m.run_id=c.run_id '
                'GROUP BY m.cohort_id,c.assumption_version,c.status,c.outcome')]
            from pa_agent.operations.forward_ledger import counterfactual_groups, read_tasks
            with _reader(monitoring_db) as tasks_db:
                tasks = read_tasks(tasks_db,limit=limit+1)
            tasks_truncated=len(tasks)>limit
            tasks=tasks[:limit]
            report['counterfactual_statistics'] = counterfactual_groups(db,tasks,analyses,
                                                                       bootstrap_samples=bootstrap_samples)
        from pa_agent.operations.forward_episodes import build_episode_groups
        report['formal_groups'] = build_episode_groups(tasks,analyses,plans,
            expected_groups=report['coverage'].get('groups'),bootstrap_samples=bootstrap_samples)
        if tasks_truncated or len(rows)>limit:
            for group in report['formal_groups']:
                group['denominator_status']='truncated'
                group['summary']['itt_net_r_mean']=group['summary']['itt_ci_95']=None
                for stratum in group['strata']:
                    stratum['summary']['itt_net_r_mean']=stratum['summary']['itt_ci_95']=None
        return report | {'status': "available", 'truncated': len(rows)>limit or tasks_truncated}
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, ArithmeticError):
        return report


def public_forward_summary(report):
    """Bound the Host report to public descriptive fields, stripping plan/account data."""
    if not isinstance(report, dict):
        return {'status': 'unavailable', 'actual_groups': [], 'coverage_groups': []}
    result = {k: report[k] for k in ('status', 'protocol', 'truncated') if k in report
              and isinstance(report[k], (str, bool))}
    result['actual_groups'] = []
    result['alerts']=[{k:a[k] for k in ('code','severity','message','asset_key','cohort_id','since_ms') if k in a}
        for a in (report.get('alerts') if isinstance(report.get('alerts'),list) else [])[:100] if isinstance(a,dict)]
    raw_groups = report.get('actual_groups')
    for group in (raw_groups if isinstance(raw_groups, list) else [])[:100]:
        if not isinstance(group, dict):
            continue
        item = {k: group[k] for k in ('cohort_id','symbol','intent_protocol','plan_count','known_closed_count','sum_net_r')
                if k in group and (group[k] is None or isinstance(group[k], (str,int,float)))}
        probability = group.get('probability') if isinstance(group.get('probability'), dict) else {}
        item['probability'] = _public_probability(probability)
        result['actual_groups'].append(item)
    result['coverage_groups'] = []
    coverage = report.get('coverage') if isinstance(report.get('coverage'), dict) else {}
    raw_groups = coverage.get('groups', report.get('coverage_groups'))
    for group in (raw_groups if isinstance(raw_groups, list) else [])[:100]:
        if isinstance(group, dict):
            result['coverage_groups'].append({k: group[k] for k in (
                'asset_key','cohort_id','observed_source_closes','successful_source_closes',
                'success_coverage','elapsed_grid_gap_count','unknown_source_close_tasks',
                'expected_source_closes','scheduled_successful_closes','scheduled_success_coverage',
                'unregistered_source_closes','scheduled_coverage_status','denominator_basis',
                'failure_classes','source_failure_classes','runtime_decisions','queue_latency_p50_ms','queue_latency_p90_ms') if k in group})
    for group in result['coverage_groups']:
        coverage = group.get('success_coverage')
        group['below_observed_coverage_target'] = (
            isinstance(coverage, (int, float)) and not isinstance(coverage, bool)
            and math.isfinite(coverage) and coverage < .95)
        scheduled=group.get('scheduled_success_coverage')
        group['below_scheduled_coverage_target']=(type(scheduled) in (int,float)
            and math.isfinite(scheduled) and scheduled<.95)
    for name in ('formal_groups','counterfactual_statistics'):
        result[name]=[]
        for group in (report.get(name) if isinstance(report.get(name),list) else [])[:100]:
            if not isinstance(group,dict):
                continue
            item={k:group[k] for k in ('asset_key','cohort_id','source','venue','symbol','timeframe',
                'denominator_status','assumption_version','scope','candidate_count','model_wait_count',
                'execution_request_count','snapshot_revision_count','unknown_source_close_tasks') if k in group}
            item['summary']=_public_episode_summary(group.get('summary') or {})
            item['probability']=_public_probability(group.get('probability') or {})
            item['strata']=[{k:s[k] for k in ('cycle_position','direction','gate_result','scope') if k in s}
                | {'summary': _public_episode_summary(s.get('summary') or {})}
                for s in (group.get('strata') or [])[:100] if isinstance(s,dict)]
            result[name].append(item)
    return result


def _public_episode_summary(summary):
    item={k:summary[k] for k in ('episode_count','intents','filled','known_count','censored_count',
        'missing_count','known_net_r_mean','itt_net_r_mean','itt_ci_95','status_counts') if k in summary}
    fees=summary.get('fee_r') or {}
    item['fee_r']={k:fees[k] for k in ('count','missing_count','mean','min','max') if k in fees}
    return item


def _public_probability(probability):
    result = {k:probability[k] for k in ('sample_count','brier_score','ece','interpretation','sample_unit') if k in probability}
    bins = probability.get('bins')
    result['bins'] = [{k:b[k] for k in ('lower_percent','upper_percent','count','mean_prior',
        'observed_tp_first_rate','ci_lower','ci_upper','sample_sufficient') if k in b}
        for b in (bins if isinstance(bins,list) else [])[:10] if isinstance(b,dict)]
    return result


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execution-db', type=Path, required=True)
    parser.add_argument('--analysis-db', type=Path, required=True)
    parser.add_argument('--monitoring-db', type=Path, required=True)
    parser.add_argument('--lookback-hours', type=int, default=24)
    args = parser.parse_args()
    print(json.dumps(read_forward_report(args.execution_db, args.analysis_db, args.monitoring_db,
                                       lookback_hours=args.lookback_hours),
                     ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
