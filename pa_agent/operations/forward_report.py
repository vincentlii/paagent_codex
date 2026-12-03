"""Read-only forward observation: actual fills, counterfactuals and coverage apart."""
import json
import math
import sqlite3
import time
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
from decimal import Decimal
from pathlib import Path

from pa_agent.ai.provider_failures import RUNTIME_COVERAGE_REASONS
from pa_agent.execution.demo_contracts import DemoIntent, DemoOrderRequest, DemoReceipt
from pa_agent.operations.demo_plan_view import order_ids, plan_view
from pa_agent.operations.forward_costs import market_stop_deviation, public_market_stop_deviation
from pa_agent.operations.forward_coverage import read_forward_coverage
from pa_agent.operations.forward_statistics import cost_distribution, probability_summary, public_cost_distribution


_FROZEN_BASIS_FIELDS = ('protocol','source_venue','target_venue','source_symbol','target_inst_id',
    'observed_at_ms','source_received_at_ms','target_received_at_ms','source_price_time_ms',
    'target_price_time_ms','source_bid','source_ask','target_bid','target_ask','quote_skew_ms',
    'max_age_ms','max_skew_ms','comparable','synchronous_basis_bps','reason','frozen_at_ms',
    'source_close_ms','source_close_price','source_close_to_target_mid_bps','scope')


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
    from pa_agent.operations.forward_review_projection import canonical_review
    return {r['task_id']: dict(r, canonical_review=canonical_review(r['review_json'])) for r in rows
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


def _frozen_basis(value, intent, analysis, *, now_ms):
    if not isinstance(value, dict) or analysis is None:
        return None
    try:
        pair = value['pair']
        frozen = value['frozen_at_ms']
        close_at = value['source_close_ms']
        close = Decimal(value['source_close_price'])
        observed = pair['observed_at_ms']
        if (value['protocol'] != 'frozen_task_market_quote_v1' or pair['protocol'] != 'dual_book_comparison_v2'
                or value['task_id'] != intent.task_id or value['snapshot_hash'] != intent.market_digest
                or value['cohort_id'] != analysis['cohort_id'] or pair['target_inst_id'] != intent.inst_id
                or pair['source_symbol'] != intent.source_identity['symbol']
                or close_at != intent.source_bar_ms+3_600_000 or not close.is_finite() or close <= 0
                or any(type(t) is not int for t in (close_at,observed,frozen))
                or not close_at <= observed <= frozen <= min(now_ms, intent.generated_at_ms)
                or (intent.source_close_reference is not None and close != intent.source_close_reference.price)):
            return None
        for side in ('source','target'):
            receipt = pair.get(f'{side}_received_at_ms')
            if receipt is not None and (type(receipt) is not int or not close_at <= receipt <= observed):
                return None
        result = dict(pair, frozen_at_ms=frozen, source_close_ms=close_at, source_close_price=str(close),
            source_close_to_target_mid_bps=None, scope='task_bound_freeze_public_books')
        if all(type(pair.get(k)) is int for k in ('target_price_time_ms','target_received_at_ms')):
            stamp, received = pair['target_price_time_ms'], pair['target_received_at_ms']
            if 0 <= frozen-stamp <= 5000 and stamp <= received <= pair['observed_at_ms']:
                bid, ask = Decimal(pair['target_bid']), Decimal(pair['target_ask'])
                if bid.is_finite() and ask.is_finite() and 0 < bid <= ask:
                    result['source_close_to_target_mid_bps'] = str(((bid+ask)/(2*close)-1)*10000)
        return _public_frozen_basis(result)
    except (KeyError,TypeError,ValueError,ArithmeticError):
        return None


def _public_frozen_basis(value):
    if not isinstance(value, dict):
        return None
    return {k:value[k] for k in _FROZEN_BASIS_FIELDS if k in value
            and (value[k] is None or type(value[k]) in (int,str,bool))}


def _record_zero_clock(output, *, generated_at, known_at, now_ms):
    if type(known_at) is int and generated_at <= known_at:
        if now_ms is not None and known_at > now_ms:
            output['zero_entry_confirmed'] = False
        else:
            output['zero_entry_known_at_ms'] = known_at


def _actual_plan(db, row, intent, analysis, *, observations=None, snapshot_quote=None, now_ms=None):
    report_ms = int(time.time()*1000) if now_ms is None else now_ms
    output = {'task_id': intent.task_id, 'run_id': intent.run_id, 'symbol': intent.inst_id,
        'intent_digest':intent.content_digest,
        'source_identity': intent.source_identity,
        'cohort_id': analysis['cohort_id'] if analysis else None, 'intent_protocol': intent.schema_version,
        'disposition': intent.disposition, 'state': row['trade_state'], 'reason': row['reason'],
        'source_bar_ms': intent.source_bar_ms,'expires_at_ms': intent.expires_at_ms,'requested': bool(row['request']),
        'filled_quantity': row['filled'],'zero_entry_confirmed': False,'zero_entry_known_at_ms':None,'fee_r': None,
        'raw_prior': analysis['estimated_win_rate'] if analysis else None,
        'prediction_known_by_ms': intent.generated_at_ms, 'net_pnl_after_commission': None,
        'gross_pnl_usdt': None, 'gross_r': None, 'net_r': None, 'fees': None,
        'funding_usdt': None, 'market_stop_deviation': None, 'outcome_known_at_ms': None, 'tp_first_label': None,
        'tp_first_label_known_at_ms':None,'tp_first_label_reason':'no_reconciled_closed_outcome',
        'mae_r': None, 'mfe_r': None, 'excursion_status': "unavailable_without_verified_fill_path",
        'pnl_scope': "owned_fills_commission_only_funding_unallocated"}
    reference = db.execute("SELECT payload FROM events WHERE intent_id=? AND kind='execution_market_reference' "
                           "ORDER BY id DESC LIMIT 1", (intent.content_digest,)).fetchone()
    output['market_reference'] = json.loads(reference[0]) if reference else None
    from pa_agent.execution.submission_quote import read_submission_quote
    output['submission_quote'] = read_submission_quote(db, intent, row['request'],
        now_ms=int(time.time()*1000) if now_ms is None else now_ms)
    output['basis_near_snapshot'] = _frozen_basis(snapshot_quote, intent, analysis,
        now_ms=int(time.time()*1000) if now_ms is None else now_ms)
    output['basis_near_submission']=None
    if observations is not None and analysis is not None:
        if output['submission_quote'] is not None:
            submitted = output['submission_quote']['submission_at_ms']
            pair = observations.closest_pair(analysis['cohort_id'],
                intent.source_identity['symbol'],intent.inst_id,at_ms=submitted,now_ms=submitted)
            if pair is not None:
                output['basis_near_submission'] = dict(pair, anchor_at_ms=submitted,
                    sample_offset_ms=pair['observed_at_ms']-submitted,
                    scope='sample_near_client_submission_not_submission_quote_or_fill')
    output['canonical_review'] = analysis.get('canonical_review', {}) if analysis else {}
    output['review']=dict(protocol='trade_review_v1',metrics_status='unknown',
        reasons=['no_reconciled_fill_path'],mae_r=None,mfe_r=None)
    from pa_agent.operations.forward_review_projection import cross_venue_touches
    output['cross_venue_touches']=cross_venue_touches(intent,observations,
        now_ms=int(time.time()*1000) if now_ms is None else now_ms)
    if not row['request']:
        known_pre_submit = row.get('zero_entry_known_at_ms')
        if row['trade_state'] == 'rejected' and type(known_pre_submit) is int:
            output['pre_submit_reject_known_at_ms'] = known_pre_submit
        from pa_agent.execution.demo_contracts import client_id
        pinned = db.execute("SELECT value FROM metadata WHERE key='account'").fetchone()
        legs = db.execute('SELECT 1 FROM legs WHERE intent_id=? LIMIT 1',(intent.content_digest,)).fetchone()
        if pinned and not legs and row['trade_state']=='rejected' and Decimal(row['filled'])==0:
            cid = client_id(pinned[0],intent,'entry',1)
            conflict = db.execute("SELECT 1 FROM fills WHERE json_extract(body,'$.instId')=? "
                "AND json_extract(body,'$.clOrdId')=? LIMIT 1",(intent.inst_id,cid)).fetchone()
            output['zero_entry_confirmed'] = not bool(conflict)
            if output['zero_entry_confirmed']:
                known_at = row.get('zero_entry_known_at_ms')
                if row.get('receipt'):
                    receipt = DemoReceipt.model_validate_json(row['receipt'])
                    if (receipt.disposition=='rejected' and (receipt.intent_digest,receipt.task_id,receipt.cutover_id)
                            == (intent.content_digest,intent.task_id,intent.cutover_id)):
                        known_at = receipt.accepted_at_ms
                _record_zero_clock(output, generated_at=intent.generated_at_ms, known_at=known_at, now_ms=now_ms)
                if row['reason']:
                    output['pre_submit_reject_known_at_ms'] = output['zero_entry_known_at_ms']
                    output['pre_submit_reject_clock_unknown'] = known_at is None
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
    from pa_agent.operations.forward_review_projection import fact_review, observed_fills
    ownership_verified = view.get('owned_fills_reconciled',False)
    received = observed_fills(db,fills) if ownership_verified else []
    entry_responses = [json.loads(leg['response']) for leg in legs if leg['leg'] == 'entry']
    entry_ids = {value['ordId'] for value in entry_responses if value.get('ordId')}
    output['exchange_submitted'] = bool(entry_ids or any(value.get('algoId') for value in entry_responses))
    if Decimal(row['filled']) > 0 and ownership_verified:
        clocks = []
        for fill in received:
            seen = fill.get('observed_at_ms')
            try:
                fill_ms = int(fill.get('fillTime') or fill.get('ts') or 0)
            except (TypeError, ValueError):
                continue
            if (fill.get('ordId') in entry_ids and type(seen) is int
                    and intent.generated_at_ms <= fill_ms <= seen <= report_ms and Decimal(fill['fillSz']) > 0):
                clocks.append(seen)
        if clocks:
            output['entry_fill_known_at_ms'] = min(clocks)
    output['review']=fact_review(intent,legs,children,received,observations=observations,
        now_ms=int(time.time()*1000) if now_ms is None else now_ms,
        ownership_verified=ownership_verified)
    output.update(mae_r=output['review'].get('mae_r'),mfe_r=output['review'].get('mfe_r'),
        excursion_status=output['review']['metrics_status'])
    if (row['trade_state'] in ('closed','rejected') and view['display_status']=='cancelled'
            and not view['sync_required'] and view['pnl']=='0'):
        output['zero_entry_confirmed']=True
        if Decimal(row.get('terminal_filled') or 'NaN') == 0:
            _record_zero_clock(output, generated_at=intent.generated_at_ms,
                               known_at=row.get('terminal_at_ms'), now_ms=now_ms)
    if (output['exchange_submitted'] and row['trade_state'] == 'closed'
            and row['entry_state'] == 'canceled' and Decimal(row['filled']) == 0
            and Decimal(row.get('terminal_filled') or 'NaN') == 0):
        closed = db.execute("SELECT MAX(at_ms) FROM events WHERE intent_id=? "
            "AND kind='plan_terminal_observed_v1' AND json_extract(payload,'$.entered')='0' "
            "AND json_extract(payload,'$.exited')='0'", (intent.content_digest,)).fetchone()[0]
        if output['zero_entry_confirmed'] or type(closed) is int:
            at_ms = row.get('terminal_at_ms')
            if type(at_ms) is int and intent.generated_at_ms <= at_ms <= report_ms:
                output['submitted_zero_entry_known_at_ms'] = max(at_ms, closed or at_ms)
    if row['trade_state'] != 'closed' or view['display_status'] != 'closed' or not ownership_verified:
        return output
    terminal = db.execute("SELECT MAX(at_ms) FROM events WHERE intent_id=? AND kind='plan_terminal_observed_v1'",
                          (intent.content_digest,)).fetchone()[0]
    times = []
    for f in received:
        receipt = f['observed_at_ms']
        try:
            fill_at = int(f.get('fillTime') or f.get('ts') or 0)
        except (TypeError,ValueError):
            break
        if type(receipt) is not int or not intent.generated_at_ms <= fill_at <= receipt:
            break
        times.append(receipt)
    if type(terminal) is int and terminal>=intent.generated_at_ms and times and len(times)==len(received):
        output['outcome_known_at_ms'] = max(*times, terminal)
    report_at_ms = int(time.time()*1000) if now_ms is None else now_ms
    if output['outcome_known_at_ms'] is None or output['outcome_known_at_ms']>report_at_ms:
        output['outcome_status'] = 'unknown_at_report_time'
        return output
    from pa_agent.operations.forward_labels import actual_exit_classifications, actual_tp_first
    owned_fills = list({(f['instId'],f['tradeId']):f for f in fills}.values())
    classifications,reason = actual_exit_classifications(db,intent,legs,children,owned_fills,now_ms=report_at_ms)
    label,known,reason = actual_tp_first(classifications,reason,outcome_known_at_ms=output['outcome_known_at_ms'])
    output.update(tp_first_label=label,tp_first_label_known_at_ms=known,tp_first_label_reason=reason)
    output['market_stop_deviation'] = market_stop_deviation(intent,request,children,owned_fills,classifications,
        outcome_known_at_ms=output['outcome_known_at_ms'])
    entered = Decimal(row['filled'])
    multiplier = request.notional/(request.px*request.sz)
    risk = entered * abs(intent.entry-intent.stop) * multiplier
    if view.get('gross_pnl_usdt') is not None:
        gross = Decimal(view['gross_pnl_usdt'])
        output.update(gross_pnl_usdt=str(gross),gross_r=str(gross/risk) if risk>0 else None,
            structural_risk_usdt=str(risk),r_basis="filled_quantity_times_frozen_candidate_entry_stop_distance")
    if view['pnl'] is not None and not view['sync_required']:
        pnl = Decimal(view['pnl'])
        fees = Decimal(view['fees'])
        output.update(net_pnl_after_commission=str(pnl), fees=str(fees),
            net_r=str(pnl/risk) if risk > 0 else None, fee_r=str(-fees/risk) if risk > 0 else None)
    return output


def read_forward_report(execution_db, analysis_db, monitoring_db, *, limit=20000, bootstrap_samples=1000,
                        now_ms=None, lookback_hours=24, observations_db=None, freeze_db=None,spool_paths=None,
                        performance_freeze_id=None):
    now_ms=int(time.time()*1000) if now_ms is None else now_ms
    report = {'protocol': "pa_vpa_forward_report_v1", 'status': "unavailable", 'actual_groups': [],
        'actual_status':'unavailable','formal_groups':[],'counterfactual_statistics':[],
        'reviews':[],'freeze_windows':[],'basis_groups':[],'basis_touch_groups':[],'expected_cost_groups':[],
        'decision_funnel_groups':[], 'suppressed_candidate_counterfactuals':[],
        'counterfactual_groups': [], 'coverage': read_forward_coverage(monitoring_db,limit=limit,
            now_ms=now_ms,lookback_hours=lookback_hours),
        'costs_uncovered': ["plan_allocated_funding"],
        'slippage_attribution': "unavailable_without_synchronous_benchmark",
        'evidence': "local_ledger_observation_not_profitability_or_causal_vpa_evidence"}
    if performance_freeze_id is not None:
        from pa_agent.operations.forward_performance import read_forward_performance
        report['performance'] = read_forward_performance(
            monitoring_db, freeze_db, performance_freeze_id, now_ms=now_ms, limit=limit, reader=_reader,
        )
    from pa_agent.operations.forward_review_projection import freeze_windows
    try:
        report['freeze_windows']=freeze_windows(freeze_db,[],{},now_ms=now_ms,truncated=True)
    except (OSError,sqlite3.Error,ValueError,TypeError,KeyError):
        report['freeze_status']='unavailable'
    try:
        analyses = _bound_analyses(analysis_db, monitoring_db)
        from pa_agent.operations.forward_ledger import read_tasks
        with _reader(monitoring_db) as tasks_db:
            tasks = read_tasks(tasks_db,limit=limit+1)
        tasks_truncated=len(tasks)>limit
        tasks=tasks[:limit]
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, ArithmeticError):
        return report
    observations=None
    snapshot_quotes={}
    if observations_db is not None:
        from pa_agent.operations.forward_observations import ForwardObservationStore
        observations=ForwardObservationStore(observations_db)
        try:
            report['basis_groups']=observations.pair_summary(now_ms=now_ms)
        except (OSError,sqlite3.Error,ValueError,TypeError):
            report['basis_status']='unavailable'
        try:
            snapshot_quotes=observations.snapshot_quotes()
        except (OSError,sqlite3.Error,ValueError,TypeError,KeyError):
            report['snapshot_quote_status']='unavailable'
    plans,rows=[],[]
    unsubmitted_plans=[]
    spool_incomplete=False
    try:
        with _reader(execution_db) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute('SELECT * FROM intents ORDER BY rowid DESC LIMIT ?', (limit+1,)).fetchall()
            for row in rows[:limit]:
                intent = DemoIntent.model_validate_json(row['body'])
                analysis = analyses.get(intent.task_id)
                plans.append(_actual_plan(db, dict(row), intent, analysis if _is_bound(intent, analysis) else None,
                    observations=observations,snapshot_quote=snapshot_quotes.get(intent.task_id),now_ms=now_ms))
            if spool_paths is not None:
                from pa_agent.operations.forward_unsubmitted import unsubmitted_intents
                unsubmitted,spool_incomplete=unsubmitted_intents(db,spool_paths,now_ms=now_ms,limit=limit)
                for intent,row in unsubmitted:
                    analysis=analyses.get(intent.task_id)
                    unsubmitted_plans.append(_actual_plan(db,row,intent,analysis if _is_bound(intent,analysis) else None,
                        observations=observations,snapshot_quote=snapshot_quotes.get(intent.task_id),now_ms=now_ms))
        report['actual_status']='available'
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, ArithmeticError):
        # Partial enumeration cannot certify absence or a zero outcome.
        plans,unsubmitted_plans=[],[]
    from pa_agent.operations.forward_wait_attribution import build_decision_funnel, suppressed_candidate_counterfactuals
    report['decision_funnel_groups'] = build_decision_funnel(
        tasks, analyses, plans, unsubmitted_plans, now_ms=now_ms,
    )
    report['decision_funnel_status'] = (
        'partial' if tasks_truncated or len(rows)>limit or spool_incomplete or report['actual_status']!='available'
        else 'available'
    )
    plans.extend(unsubmitted_plans)
    from pa_agent.operations.forward_basis import basis_touch_groups
    report['basis_touch_groups'] = basis_touch_groups(plans, now_ms=now_ms)
    groups = defaultdict(list)
    for p in plans:
        groups[(p['cohort_id'] or 'unbound:'+p['task_id'], p['symbol'], p['intent_protocol'])].append(p)
    for (cohort, symbol, protocol), values in sorted(groups.items(), key=lambda kv: str(kv[0])):
        closed = [p for p in values if p['state']=='closed' and Decimal(p['filled_quantity'])>0]
        net = [Decimal(p['net_r']) for p in closed if p['net_r'] is not None]
        report['actual_groups'].append({'cohort_id': cohort, 'symbol': symbol, 'intent_protocol': protocol,
                'plan_count': len(values), 'known_closed_count': len(net),'closed_fill_plan_count':len(closed),
                'states': dict(Counter(p['state'] for p in values)),
                'sum_net_r': str(sum(net, Decimal(0))) if net else None,
                **{metric:cost_distribution([p[metric] for p in closed]) for metric in ('gross_r','net_r','fee_r')},
                'market_stop_adverse_r':cost_distribution([(p['market_stop_deviation'] or {}).get('adverse_r') for p in closed]),
                'probability': probability_summary([(p['raw_prior'], p['tp_first_label']) for p in values
                                                if p['tp_first_label'] is not None]), 'plans': values})
    try:
        with _reader(analysis_db) as db:
            db.row_factory = sqlite3.Row
            db.execute('ATTACH DATABASE ? AS monitoring', (Path(monitoring_db).resolve().as_uri()+'?mode=ro',))
            has_counterfactual=db.execute("SELECT 1 FROM sqlite_master WHERE name='counterfactual_outcomes'").fetchone()
            report['counterfactual_groups'] = [dict(r) for r in db.execute(
                'SELECT m.cohort_id,c.assumption_version,c.status,c.outcome,COUNT(*) AS count '
                'FROM counterfactual_outcomes c JOIN (SELECT DISTINCT cohort_id,run_id FROM monitoring.monitoring_jobs) m ON m.run_id=c.run_id '
                'GROUP BY m.cohort_id,c.assumption_version,c.status,c.outcome')] if has_counterfactual else []
            from pa_agent.operations.forward_ledger import counterfactual_groups, read_official_counterfactual_outcomes
            outcomes = read_official_counterfactual_outcomes(db)
            report['suppressed_candidate_counterfactuals'] = suppressed_candidate_counterfactuals(
                tasks, analyses, outcomes, now_ms=now_ms,
            )
            report['counterfactual_statistics'] = counterfactual_groups(db,tasks,analyses,outcomes_by_run=outcomes,
                bootstrap_samples=bootstrap_samples,now_ms=now_ms,expected_groups=report['coverage'].get('groups'),
                dependency_windows=report['freeze_windows'],
                coverage_start_ms=(report['coverage'].get('coverage_window') or {}).get('start_exclusive_ms'),
                truncated=tasks_truncated)
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, ArithmeticError):
        report['counterfactual_status']='unavailable'
    try:
        report['freeze_windows']=freeze_windows(freeze_db,tasks,analyses,now_ms=now_ms,truncated=tasks_truncated)
    except (OSError,sqlite3.Error,ValueError,TypeError,KeyError):
        report['freeze_status']='unavailable'
        report['freeze_windows']=[]
    try:
        from pa_agent.operations.forward_episodes import build_episode_groups
        report['formal_groups'] = build_episode_groups(tasks,analyses,plans,
            expected_groups=report['coverage'].get('groups'),bootstrap_samples=bootstrap_samples,
            dependency_windows=report['freeze_windows'], now_ms=now_ms,
            coverage_start_ms=(report['coverage'].get('coverage_window') or {}).get('start_exclusive_ms'))
        if tasks_truncated or len(rows)>limit or spool_incomplete:
            for group in report['formal_groups']:
                group['denominator_status']='truncated'
                group['summary']['itt_net_r_mean']=group['summary']['itt_ci_95']=None
                group['summary']['bootstrap']['status']='truncated'
                for stratum in group['strata']:
                    stratum['summary']['itt_net_r_mean']=stratum['summary']['itt_ci_95']=None
                    stratum['summary']['bootstrap']['status']='truncated'
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, ArithmeticError):
        report['formal_status']='unavailable'
    from pa_agent.operations.forward_costs import expected_cost_groups
    report['expected_cost_groups']=expected_cost_groups(report['formal_groups'],analyses)
    reviews=list(plans)
    observed={p['task_id'] for p in plans}
    for task in tasks:
        analysis=analyses.get(task['task_id']) or {}
        if task['task_id'] not in observed and analysis.get('order_type') in ('限价单','突破单','市价单','limit','breakout','market'):
            reviews.append(dict(task_id=task['task_id'],run_id=analysis['run_id'],symbol=task['symbol'],
                cohort_id=task['cohort_id'],state='execution_not_observed',reason='no_bound_execution_plan_or_receipt',
                net_r=None,fees=None,raw_prior=analysis.get('estimated_win_rate'),
                canonical_review=analysis.get('canonical_review') or {},
                review=dict(protocol='trade_review_v1',metrics_status='unknown',mae_r=None,mfe_r=None,
                    reasons=['execution_plan_missing_not_assumed_unsubmitted_or_zero'])))
    report['reviews']=reviews[:100]
    return report | {'status': "available", 'truncated': len(rows)>limit or tasks_truncated or spool_incomplete}


def public_forward_summary(report):
    """Bound the Host report to public descriptive fields, stripping plan/account data."""
    if not isinstance(report, dict):
        return {'status': 'unavailable', 'actual_groups': [], 'coverage_groups': []}
    result = {k: report[k] for k in ('status', 'actual_status','formal_status','protocol', 'truncated',
              'review_storage_status','coverage_storage_status','snapshot_quote_status','basis_status',
              'decision_funnel_status') if k in report
              and isinstance(report[k], (str, bool))}
    from pa_agent.operations.forward_costs import public_expected_cost_groups
    result['expected_cost_groups']=public_expected_cost_groups(report.get('expected_cost_groups'))
    from pa_agent.operations.forward_wait_attribution import public_wait_attribution
    result.update(public_wait_attribution(report))
    result['actual_groups'] = []
    result['alerts']=[{k:a[k] for k in ('code','severity','message','asset_key','cohort_id','since_ms') if k in a}
        for a in (report.get('alerts') if isinstance(report.get('alerts'),list) else [])[:100] if isinstance(a,dict)]
    raw_groups = report.get('actual_groups')
    for group in (raw_groups if isinstance(raw_groups, list) else [])[:100]:
        if not isinstance(group, dict):
            continue
        item = {k: group[k] for k in ('cohort_id','symbol','intent_protocol','plan_count','known_closed_count',
                'closed_fill_plan_count','sum_net_r')
                if k in group and (group[k] is None or isinstance(group[k], (str,int,float)))}
        for metric in ('gross_r','net_r','fee_r','market_stop_adverse_r'):
            if metric in group:
                item[metric] = public_cost_distribution(group[metric])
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
                'failure_classes','source_failure_classes','runtime_decisions','queue_latency_p50_ms','queue_latency_p90_ms',
                'execution_latency_p50_ms','execution_latency_p90_ms',
                'later_revision_success_closes','future_completion_count','unknown_completion_time_count',
                'legacy_completion_clock_count','first_accepted_terminal_outcomes',
                'same_task_retry_success_closes','legacy_first_completion_count') if k in group})
            raw_reasons = group.get('failure_reasons')
            reasons = {key: count for key, count in raw_reasons.items()
                if key in RUNTIME_COVERAGE_REASONS
                and type(count) is int and 0 < count < 2**63} if isinstance(raw_reasons,dict) else {}
            if reasons:
                result['coverage_groups'][-1]['failure_reasons'] = reasons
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
            item={k:group[k] for k in ('asset_key','cohort_id','source','venue','symbol','timeframe','freeze_id',
                'denominator_status','assumption_version','scope','candidate_count','model_wait_count',
                'execution_request_count','snapshot_revision_count','unknown_source_close_tasks',
                'unassigned_or_missing_registered_closes') if k in group}
            components = group.get('component_versions')
            if isinstance(components,dict):
                item['component_versions'] = {k:v for k,v in components.items() if k in (
                    'no_order_v1','limit_ohlc_ttl_v1','stop_limit_ohlc_bound_v1','unassigned')
                    and type(v) is int and 0 <= v < 2**63}
            item['summary']=_public_episode_summary(group.get('summary') or {})
            item['probability']=_public_probability(group.get('probability') or {})
            item['strata']=[{k:s[k] for k in ('cycle_position','direction','gate_result','scope') if k in s}
                | {'summary': _public_episode_summary(s.get('summary') or {})}
                for s in (group.get('strata') or [])[:100] if isinstance(s,dict)]
            result[name].append(item)
    result['reviews']=[]
    for row in (report.get('reviews') if isinstance(report.get('reviews'),list) else [])[:100]:
        if not isinstance(row,dict):
            continue
        item={k:row[k] for k in ('task_id','run_id','symbol','cohort_id','state','reason','net_r','fees',
            'raw_prior','outcome_known_at_ms','tp_first_label','tp_first_label_known_at_ms','tp_first_label_reason',
            'gross_r','gross_pnl_usdt','fee_r','net_pnl_after_commission','structural_risk_usdt','r_basis','pnl_scope',
            'cross_venue_touches','market_reference','basis_near_submission') if k in row}
        item['market_stop_deviation'] = public_market_stop_deviation(row.get('market_stop_deviation'))
        item['basis_near_snapshot'] = _public_frozen_basis(row.get('basis_near_snapshot'))
        from pa_agent.execution.submission_quote import public_submission_quote
        item['submission_quote'] = public_submission_quote(row.get('submission_quote'))
        review=row.get('review') or {}
        item['review']={k:review[k] for k in ('protocol','observed_at_ms','metrics_status','reasons',
            'source_close_ms','entry_time_ms','exit_time_ms','bars_to_entry','bars_to_exit','entry_avg_px',
            'entry_time_known_at_ms','exit_time_known_at_ms','excursions_known_at_ms','review_known_at_ms',
            'r_basis','r_unit_price_distance','mae_r','mfe_r','observed_coverage','post_exit') if k in review}
        canonical=row.get('canonical_review') or {}
        item['canonical_review']={k:canonical[k] for k in ('pa_evidence','entry_setup','support_levels',
            'resistance_levels','pa_hypotheses','vpa_evidence','joint_analysis','decision_review') if k in canonical}
        result['reviews'].append(item)
    result['freeze_windows']=[{k:row[k] for k in ('freeze_id','status','recorded_at_ms','started_at_ms',
        'ended_at_ms','end_reason','source_commit','runtime_assets_digest','profile','profile_fingerprint',
        'execution_policy','statistics_policy','counterfactual_policy','fast_mode','first_review_after_days','cohort_ids','sample_count','known_completed_count',
        'sample_unit') if k in row} for row in (report.get('freeze_windows') if isinstance(report.get('freeze_windows'),list) else [])[:100]
        if isinstance(row,dict)]
    result['basis_groups']=[{k:row[k] for k in ('cohort_id','source_symbol','target_inst_id','protocol','sample_count',
        'unknown_count','unknown_reasons','p05_bps','p50_bps','p95_bps','scope','bounded_recent_limit','truncated') if k in row}
        for row in (report.get('basis_groups') if isinstance(report.get('basis_groups'),list) else [])[:100] if isinstance(row,dict)]
    basis_touches = report.get('basis_touch_groups')
    if isinstance(basis_touches,list):
        result['basis_touch_groups'] = [_public_basis_touches(row) for row in basis_touches[:100] if isinstance(row,dict)]
        result['basis_touch_groups_truncated'] = len(basis_touches)>100
    return result


def _public_basis_touches(row):
    common = ('plan_count','quote_known_count','quote_unknown_count','p05_bps','p50_bps','p95_bps')
    item = {k:row[k] for k in (*common,'cohort_id','source_symbol','target_inst_id','intent_protocol','entry_kind',
        'quote_protocol','quote_anchor','sample_unit','path_scope') if k in row and
        (row[k] is None or type(row[k]) in (int,float,str))}
    item['levels'] = [{k:level[k] for k in (*common,'level','path_status','paired_hours','unknown_hours',
        'pending_hours','partial_boundary_hours','source_only_hours','target_only_hours','both_hours','neither_hours')
        if k in level and (level[k] is None or type(level[k]) in (int,float,str))}
        for level in (row.get('levels') if isinstance(row.get('levels'),list) else [])[:18] if isinstance(level,dict)]
    return item


def _public_episode_summary(summary):
    item={k:summary[k] for k in ('episode_count','intents','filled','known_count','censored_count',
        'missing_count','known_closed_count','net_win_count','net_loss_count','net_breakeven_count',
        'known_net_r_mean','itt_net_r_mean','itt_ci_95','status_counts') if k in summary}
    fees=summary.get('fee_r') or {}
    item['fee_r']={k:fees[k] for k in ('count','missing_count','mean','min','max','p50','p90') if k in fees}
    bootstrap=summary.get('bootstrap')
    bootstrap=bootstrap if isinstance(bootstrap,dict) else {}
    item['bootstrap']={k:bootstrap[k] for k in ('samples','seed','method','sample_unit','cluster_count','rule',
        'status','minimum_blocks','freeze_id') if k in bootstrap and type(bootstrap[k]) in (int,str)}
    return item


def _public_probability(probability):
    result = {k:probability[k] for k in ('sample_count','brier_score','ece','interpretation','sample_unit','event') if k in probability}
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
    parser.add_argument('--observations-db',type=Path)
    parser.add_argument('--freeze-db',type=Path)
    parser.add_argument('--performance-freeze-id', help='Include scheduler attempt evidence for this freeze window')
    parser.add_argument('--demo-spool-root',type=Path)
    args = parser.parse_args()
    from pa_agent.execution.demo_contracts import DemoPaths
    print(json.dumps(read_forward_report(args.execution_db, args.analysis_db, args.monitoring_db,
                                       lookback_hours=args.lookback_hours,
                                       observations_db=args.observations_db,freeze_db=args.freeze_db,
                                       performance_freeze_id=args.performance_freeze_id,
                                       spool_paths=DemoPaths(args.demo_spool_root) if args.demo_spool_root else None),
                     ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
