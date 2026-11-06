"""Read-only forward observation: actual fills, counterfactuals and coverage apart."""
from collections import defaultdict, Counter
from contextlib import closing
from decimal import Decimal
from pathlib import Path
import json
import math
import sqlite3
from contextlib import contextmanager
import time

from pa_agent.execution.demo_contracts import DemoIntent, DemoOrderRequest, digest
from pa_agent.operations.demo_plan_view import plan_view, order_ids
from pa_agent.operations.forward_coverage import read_forward_coverage


@contextmanager
def _reader(path):
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro', uri=True, timeout=1)) as db:
        deadline = time.monotonic()+2
        db.set_progress_handler(lambda: int(time.monotonic()>deadline), 1000)
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        yield db


def probability_summary(samples):
    """Describe raw prior scores; no fit and no substitution for trading expectancy."""
    valid = [(float(p)/100, int(y)) for p, y in samples
             if not isinstance(p, bool) and p is not None and math.isfinite(float(p))
             and 0 <= float(p) <= 100 and y in (0, 1)]
    bins = []
    for lower in range(0, 100, 10):
        rows = [(p, y) for p, y in valid if lower/100 <= p and
                (p < (lower+10)/100 or lower == 90 and p <= 1)]
        if rows:
            bins.append(dict(lower_percent=lower, upper_percent=lower+10, count=len(rows),
                mean_prior=sum(p for p, _ in rows)/len(rows),
                observed_tp_first_rate=sum(y for _, y in rows)/len(rows)))
    return dict(sample_count=len(valid), bins=bins,
        brier_score=sum((p-y)**2 for p, y in valid)/len(valid) if valid else None,
        interpretation="descriptive_uncalibrated_prior_only", sample_unit="closed_plan_not_independent_episode")


def _bound_analyses(analysis_db, monitoring_db):
    with _reader(analysis_db) as db:
        db.row_factory = sqlite3.Row
        columns = {r[1] for r in db.execute('PRAGMA table_info(analysis_runs)')}
        review = 'a.review_context_json' if 'review_context_json' in columns else 'NULL'
        db.execute('ATTACH DATABASE ? AS monitoring', (Path(monitoring_db).resolve().as_uri()+'?mode=ro',))
        rows = db.execute('SELECT a.run_id,a.estimated_win_rate,a.source_provider,a.venue,a.symbol,'
            f'a.timeframe,a.instrument_type,{review} AS review_json,m.task_id,m.cohort_id,m.snapshot_hash,m.source AS task_source,'
            'm.venue AS task_venue,m.symbol AS task_symbol,m.timeframe AS task_timeframe '
            'FROM analysis_runs a JOIN monitoring.monitoring_jobs m ON m.run_id=a.run_id').fetchall()
    counts = Counter(r['run_id'] for r in rows)
    from pa_agent.operations.trading import _review
    return {r['task_id']: dict(r, canonical_review=_review(r['review_json'])) for r in rows if counts[r['run_id']] == 1}


def _is_bound(intent, row):
    return bool(row and row['run_id'] == intent.run_id and row['snapshot_hash'] == intent.market_digest
        and row['source_provider'] == row['task_source'] == intent.source_identity['provider']
        and row['venue'] == row['task_venue'] == intent.source_identity['venue']
        and row['symbol'] == row['task_symbol'] == intent.source_identity['symbol']
        and row['timeframe'] == row['task_timeframe'] == intent.timeframe
        and row['instrument_type'] == intent.source_identity['instrument_type'])


def _actual_plan(db, row, intent, analysis):
    output = dict(task_id=intent.task_id, run_id=intent.run_id, symbol=intent.inst_id,
        source_identity=intent.source_identity,
        cohort_id=analysis['cohort_id'] if analysis else None, intent_protocol=intent.schema_version,
        disposition=intent.disposition, state=row['trade_state'], reason=row['reason'],
        raw_prior=analysis['estimated_win_rate'] if analysis else None,
        prediction_known_by_ms=intent.generated_at_ms, net_pnl_after_commission=None,
        net_r=None, fees=None, outcome_known_at_ms=None, tp_first_label=None,
        mae_r=None, mfe_r=None, excursion_status="unavailable_without_verified_fill_path",
        pnl_scope="owned_fills_commission_only_funding_unallocated")
    reference = db.execute("SELECT payload FROM events WHERE intent_id=? AND kind='execution_market_reference' "
                           "ORDER BY id DESC LIMIT 1", (intent.content_digest,)).fetchone()
    output['market_reference'] = json.loads(reference[0]) if reference else None
    output['canonical_review'] = analysis.get('canonical_review', {}) if analysis else {}
    if not row['request']:
        return output
    request = DemoOrderRequest.model_validate_json(row['request'])
    legs = [dict(r) for r in db.execute('SELECT * FROM legs WHERE intent_id=?', (intent.content_digest,))]
    children = [dict(r) for r in db.execute('SELECT t.* FROM triggered_orders t JOIN legs l '
        'ON l.client_id=t.parent_client_id WHERE l.intent_id=?', (intent.content_digest,))]
    ids = order_ids(legs, children)
    if not ids:
        return output
    fills = [json.loads(r[0]) for r in db.execute(
        "SELECT body FROM fills WHERE json_extract(body,'$.instId')=? AND "
        "json_extract(body,'$.ordId') IN ("+','.join('?' for _ in ids)+')', (intent.inst_id, *ids))]
    view = plan_view(intent, request, row, legs, children, fills, {}, intent.generated_at_ms)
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


def read_forward_report(execution_db, analysis_db, monitoring_db, *, limit=20000):
    report = dict(protocol="pa_vpa_forward_report_v1", status="unavailable", actual_groups=[],
        counterfactual_groups=[], coverage=read_forward_coverage(monitoring_db),
        costs_uncovered=["plan_allocated_funding"],
        slippage_attribution="unavailable_without_synchronous_benchmark",
        evidence="local_ledger_observation_not_profitability_or_causal_vpa_evidence")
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
            report['actual_groups'].append(dict(cohort_id=cohort, symbol=symbol, intent_protocol=protocol,
                plan_count=len(values), known_closed_count=len(closed),
                states=dict(Counter(p['state'] for p in values)),
                sum_net_r=str(sum((Decimal(p['net_r']) for p in closed), Decimal(0))) if closed else None,
                probability=probability_summary([(p['raw_prior'], p['tp_first_label']) for p in closed
                                                if p['tp_first_label'] is not None]), plans=values))
        with _reader(analysis_db) as db:
            db.row_factory = sqlite3.Row
            db.execute('ATTACH DATABASE ? AS monitoring', (Path(monitoring_db).resolve().as_uri()+'?mode=ro',))
            report['counterfactual_groups'] = [dict(r) for r in db.execute(
                'SELECT m.cohort_id,c.assumption_version,c.status,c.outcome,COUNT(*) AS count '
                'FROM counterfactual_outcomes c JOIN (SELECT DISTINCT cohort_id,run_id FROM monitoring.monitoring_jobs) m ON m.run_id=c.run_id '
                'GROUP BY m.cohort_id,c.assumption_version,c.status,c.outcome')]
        return report | dict(status="available", truncated=len(rows)>limit)
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, ArithmeticError):
        return report


def public_forward_summary(report):
    """Bound the Host report to public descriptive fields, stripping plan/account data."""
    if not isinstance(report, dict):
        return dict(status='unavailable', actual_groups=[], coverage_groups=[])
    result = {k: report[k] for k in ('status', 'protocol', 'truncated') if k in report
              and isinstance(report[k], (str, bool))}
    result['actual_groups'] = []
    raw_groups = report.get('actual_groups')
    for group in (raw_groups if isinstance(raw_groups, list) else [])[:100]:
        if not isinstance(group, dict):
            continue
        item = {k: group[k] for k in ('cohort_id','symbol','intent_protocol','plan_count','known_closed_count','sum_net_r')
                if k in group and (group[k] is None or isinstance(group[k], (str,int,float)))}
        probability = group.get('probability') if isinstance(group.get('probability'), dict) else {}
        item['probability'] = {k: probability[k] for k in ('sample_count','brier_score') if k in probability}
        result['actual_groups'].append(item)
    result['coverage_groups'] = []
    coverage = report.get('coverage') if isinstance(report.get('coverage'), dict) else {}
    raw_groups = coverage.get('groups', report.get('coverage_groups'))
    for group in (raw_groups if isinstance(raw_groups, list) else [])[:100]:
        if isinstance(group, dict):
            result['coverage_groups'].append({k: group[k] for k in (
                'asset_key','cohort_id','observed_source_closes','successful_source_closes',
                'success_coverage','elapsed_grid_gap_count','unknown_source_close_tasks') if k in group})
    for group in result['coverage_groups']:
        coverage = group.get('success_coverage')
        group['below_observed_coverage_target'] = (
            isinstance(coverage, (int, float)) and not isinstance(coverage, bool)
            and math.isfinite(coverage) and coverage < .95)
    return result


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execution-db', type=Path, required=True)
    parser.add_argument('--analysis-db', type=Path, required=True)
    parser.add_argument('--monitoring-db', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(read_forward_report(args.execution_db, args.analysis_db, args.monitoring_db),
                     ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
