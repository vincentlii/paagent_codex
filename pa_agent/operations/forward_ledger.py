"""Read adapters for formal episodes and separate, versioned OHLC outcomes."""
import json
import sqlite3
from collections import defaultdict
from decimal import Decimal

from pa_agent.operations.forward_coverage import _FROZEN_SOURCE_OPEN_SQL, _exact_frozen_bar_open
from pa_agent.operations.forward_statistics import episode_summary, probability_summary
from pa_agent.operations.forward_selection import first_accepted


def read_tasks(db, *, limit):
    db.row_factory = sqlite3.Row
    frozen = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='monitoring_frozen_tasks'").fetchone()
    source = _FROZEN_SOURCE_OPEN_SQL if frozen else 'NULL'
    tasks = [dict(row) for row in db.execute(f'SELECT j.*,{source} AS source_open FROM monitoring_jobs j '
        + ('LEFT JOIN monitoring_frozen_tasks f ON f.task_id=j.task_id ' if frozen else '')
        + 'ORDER BY j.task_created_at_ms DESC,j.rowid DESC LIMIT ?', (limit,))]
    for task in tasks:
        task['source_open'] = _exact_frozen_bar_open(task['source_open'])
    return tasks


def read_official_counterfactual_outcomes(db):
    db.row_factory = sqlite3.Row
    found = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='counterfactual_outcomes'").fetchone()
    if not found:
        return {}
    columns = {r[1] for r in db.execute('PRAGMA table_info(counterfactual_outcomes)')}
    where = " WHERE arm='official'" if "arm" in columns else ""
    return {row['run_id']: dict(row) for row in db.execute('SELECT * FROM counterfactual_outcomes' + where)}


def counterfactual_groups(db, tasks, analyses, *, bootstrap_samples=1000,now_ms=None,
                          expected_groups=None,dependency_windows=(),coverage_start_ms=None,truncated=False,
                          outcomes_by_run=None):
    """Use only bound canonical records; legacy gross assumptions stay separate."""
    by_run = read_official_counterfactual_outcomes(db) if outcomes_by_run is None else outcomes_by_run
    groups = defaultdict(list)
    selections=defaultdict(list)
    unknown_source_scopes=set()
    for task in sorted(tasks,key=lambda t:(t.get('task_created_at_ms',0),t['task_id'])):
        analysis = analyses.get(task['task_id'])
        source = task.get('source_open')
        if source is None and analysis:
            source = analysis.get('snapshot_latest_ts_open')
        if source is None:
            unknown_source_scopes.add((task['asset_key'],task['cohort_id']))
            continue
        source = int(source) if int(source)>=10**12 else int(source)*1000
        identity = (task['asset_key'],task['cohort_id'],source)
        selections[identity].append(task)
    from pa_agent.operations.forward_counterfactual import registered_counterfactual_groups
    registered,claimed = registered_counterfactual_groups(selections,analyses,by_run,
        windows=dependency_windows,expected_groups=expected_groups,unknown_source_scopes=unknown_source_scopes,
        coverage_start_ms=coverage_start_ms,now_ms=now_ms,cost_outcome=_costed_outcome)
    if truncated:
        for group in registered:
            group['denominator_status']='truncated'
            group['summary']['itt_net_r_mean']=group['summary']['itt_ci_95']=None
            group['summary']['bootstrap']['status']='truncated'
    selections={key:versions for key,versions in selections.items() if key not in claimed}
    for identity,versions in sorted(selections.items()):
        task=first_accepted(versions)
        analysis=analyses.get(task['task_id'])
        source=identity[-1]
        if not analysis or task.get('analysis_success') != 1:
            continue
        row = by_run.get(analysis['run_id'])
        if not row:
            continue
        value = {"episode_id": ':'.join(map(str,identity)),"source_close_ms": source+3600000,
                     "status": 'ambiguous',"net_r": None,"fee_r": None,
                     "gross_return_r": row.get('realized_return_r'),"tp_first_label": None,
                     "raw_prior": analysis.get('estimated_win_rate'),"cost_status": 'unavailable'}
        if row['status'] in {'entry_not_triggered','entry_not_filled','entry_expired_before_available'} and row.get('entry_status') == 'expired':
            value.update(status='entry_not_filled',net_r='0',fee_r='0',cost_status='no_fill')
        elif row['status'] == 'not_applicable' and analysis.get('order_type') in ('不下单','no_trade'):
            value.update(status='no_trade',net_r='0',fee_r='0',cost_status='no_order')
        elif row['status'] == 'completed' and row.get('entry_status') == 'filled' and row['outcome'] in ('win','loss'):
            from pa_agent.operations.forward_labels import counterfactual_tp_first
            label,known,reason = counterfactual_tp_first(row,source_close_ms=source+3600000,now_ms=now_ms)
            value.update(tp_first_label=label,tp_first_label_known_at_ms=known,tp_first_label_reason=reason)
            context = json.loads(analysis.get('review_json') or '{}').get('forward_execution')
            if context:
                value.update(_costed_outcome(context,row))
        elif row['status'].startswith(('unsupported','invalid')):
            value['status']='unsupported'
        known=row.get('updated_at_ms')
        value['outcome_known_at_ms']=known
        if now_ms is not None and (type(known) is not int or known>now_ms):
            value.update(status='ambiguous',net_r=None,fee_r=None,tp_first_label=None,
                cost_status='unknown_at_report_time')
        key=(task['cohort_id'],task['symbol'],row['assumption_version'])
        groups[key].append(value)
    result=[]
    for (cohort,symbol,version),rows in sorted(groups.items()):
        summary=episode_summary(rows,bootstrap_samples=bootstrap_samples)
        # Missing/failed tasks have no provable version assignment. Report the
        # known subset; it cannot establish the complete eligible population.
        summary['itt_net_r_mean']=summary['itt_ci_95']=None
        result.append({"cohort_id": cohort,"symbol": symbol,"assumption_version": version,
        "summary": summary,'denominator_status':'conditional_versioned_outcomes_only',
        'unassigned_or_missing_registered_closes':sum(1 for identity,items in selections.items()
            if identity[1]==cohort and first_accepted(items).get('symbol')==symbol)-len(rows),
        "probability": probability_summary([(r['raw_prior'],r['tp_first_label']) for r in rows
            if r['tp_first_label'] is not None]), "episodes": rows,
        "scope": 'hypothetical_ohlc_commission_only_not_actual_fills'})
    return registered+result


def _costed_outcome(context, outcome):
    from pa_agent.ai.trade_execution_context import TradeExecutionContext
    if context.get('protocol_version') != 'forward_accounting_v1':
        return {}
    policy = TradeExecutionContext.model_validate(context['trade_execution_context'])
    candidate = context['effective_candidate']
    check = policy.commission_check(candidate | {'estimated_win_rate':50})
    if check.get('status') != 'available' or outcome.get('realized_return_r') is None:
        return {}
    won = outcome['outcome']=='win'
    fee = Decimal(check['win_fee_risk_multiple' if won else 'loss_fee_risk_multiple'])
    gross = Decimal(str(outcome['realized_return_r']))
    risk = abs(Decimal(str(candidate['entry_price']))-Decimal(str(candidate['stop_loss_price'])))
    tick = context.get('tick_size')
    market_exit = not won and not policy.stop_limit_exit
    sensitivity = [{"slippage_ticks": i,"net_r": str(gross-fee-Decimal(i)*Decimal(str(tick))/risk)}
                   for i in (0,1,2)] if tick is not None and market_exit else []
    return {"status": 'closed',"net_r": str(gross-fee),"fee_r": str(fee),
        "cost_status": 'frozen_per_leg_commission_only',"slippage_sensitivity": sensitivity,
        "uncovered": ['funding','unobserved_slippage','limit_exit_queue_fill']}
