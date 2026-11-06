"""Formal source-close accounting, separate from trade counts and research arms."""
from collections import defaultdict
from decimal import Decimal

from pa_agent.operations.forward_statistics import episode_summary, probability_summary


def build_episode_groups(tasks, analyses, plans, *, expected_groups=None, bootstrap_samples=1000):
    by_task = defaultdict(list)
    for plan in plans:
        by_task[plan['task_id']].append(plan)
    grouped = defaultdict(lambda: defaultdict(list))
    unknown = defaultdict(int)
    for task in tasks:
        key = tuple(task.get(k) for k in ('asset_key','cohort_id','source','venue','symbol','timeframe'))
        analysis = analyses.get(task['task_id']) or {}
        candidates = by_task[task['task_id']]
        source = task.get('source_open')
        if source is None:
            source = analysis.get('snapshot_latest_ts_open')
        if source is None and len(candidates) == 1:
            source = candidates[0].get('source_bar_ms')
        if source is None:
            unknown[key] += 1
            continue
        source = int(source)
        source = source if source >= 10**12 else source*1000
        grouped[key][source].append(task)
    expected = {(g['asset_key'],g['cohort_id']):g for g in (expected_groups or [])}
    for key in unknown:
        grouped.setdefault(key, {})
    for group in expected_groups or []:
        if group.get('expected_source_open_ms') is not None:
            key = next((k for k in grouped if k[:2] == (group['asset_key'],group['cohort_id'])),
                (group['asset_key'],group['cohort_id'],group.get('source'),group.get('venue'),
                 group.get('symbol'),group.get('timeframe','1h')))
            for source in group['expected_source_open_ms']:
                grouped[key].setdefault(int(source), [])
    result = []
    for key in sorted(grouped, key=str):
        expected_group = expected.get(key[:2]) or {}
        expected_slots = expected_group.get('expected_source_open_ms')
        rows, strata, probability, revisions = [], defaultdict(list), [], 0
        candidate_count = requested_count = 0
        for source, versions in sorted(grouped[key].items()):
            if expected_slots is not None and source not in expected_slots:
                continue
            versions = sorted(versions, key=lambda t:(t.get('task_created_at_ms',0),t['task_id']))
            task = next((t for t in versions if t.get('submission_status') == 'accepted'), versions[0] if versions else {})
            revisions += max(0,len(versions)-1)
            analysis = analyses.get(task.get('task_id')) or {}
            candidates = by_task.get(task.get('task_id')) or []
            order = analysis.get('order_type')
            candidate = order in ('限价单','突破单','市价单','limit','breakout','market')
            candidate_count += int(candidate)
            row = {'episode_id': f'{key[0]}:{key[1]}:{source}', 'source_close_ms': source+3600000,
                       'status': 'missing', 'net_r': None, 'fee_r': None}
            plan = candidates[0] if len(candidates)==1 and candidates[0].get('cohort_id') == key[1] else None
            if task.get('analysis_success') == 1:
                if order in ('不下单','no_trade'):
                    row.update(status='no_trade', net_r='0', fee_r='0')
                elif plan is not None:
                    requested_count += int(bool(plan.get('requested')))
                    if plan.get('net_r') is not None:
                        row.update(status='closed', net_r=plan['net_r'], fee_r=plan.get('fee_r'))
                    elif plan.get('zero_entry_confirmed'):
                        row.update(status='entry_not_filled', net_r='0', fee_r='0')
                    elif Decimal(str(plan.get('filled_quantity','0'))) > 0:
                        row['status']='open'
                    else:
                        row['status']='ambiguous'
                    if row['status']=='closed' and plan.get('tp_first_label') in (0,1):
                        probability.append((plan.get('raw_prior'),plan['tp_first_label']))
            rows.append(row)
            state = tuple(analysis.get(k) or 'unknown' for k in (
                'stage1_cycle_position','stage1_direction','stage1_gate_result'))
            strata[state].append(row)
        summary = episode_summary(rows, bootstrap_samples=bootstrap_samples)
        denominator_known = expected_slots is not None and not unknown[key]
        if not denominator_known:
            summary['itt_net_r_mean'] = summary['itt_ci_95'] = None
        strata_output=[]
        for state,values in sorted(strata.items()):
            conditional=episode_summary(values,bootstrap_samples=bootstrap_samples)
            if not denominator_known:
                conditional['itt_net_r_mean']=conditional['itt_ci_95']=None
            strata_output.append({'cycle_position': state[0],'direction': state[1],'gate_result': state[2],
                'scope': 'conditional_on_observed_analysis_state','summary': conditional})
        result.append(dict(zip(('asset_key','cohort_id','source','venue','symbol','timeframe'),key,strict=True),
            summary=summary, candidate_count=candidate_count, execution_request_count=requested_count,
            model_wait_count=sum(r['status']=='no_trade' for r in rows),
            probability=probability_summary(probability), snapshot_revision_count=revisions,
            unknown_source_close_tasks=unknown[key],
            denominator_status='registered_active_window' if denominator_known else 'registered_closes_only',
            strata=strata_output,
            episodes=rows))
    return result
