"""Formal source-close accounting, separate from trade counts and research arms."""
from collections import defaultdict
from decimal import Decimal

from pa_agent.operations.forward_dependencies import assign_dependency_blocks, dependency_end_ms
from pa_agent.operations.forward_statistics import episode_summary, probability_summary
from pa_agent.operations.forward_selection import first_accepted


def build_episode_groups(tasks, analyses, plans, *, expected_groups=None, bootstrap_samples=1000,
                         dependency_windows=(), coverage_start_ms=None, now_ms=None):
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
    pending = []
    for key in sorted(grouped, key=str):
        expected_group = expected.get(key[:2]) or {}
        expected_slots = expected_group.get('expected_source_open_ms')
        rows, strata = [], defaultdict(list)
        for source, versions in sorted(grouped[key].items()):
            if expected_slots is not None and source not in expected_slots:
                continue
            versions = sorted(versions, key=lambda t:(t.get('task_created_at_ms',0),t['task_id']))
            task = first_accepted(versions)
            analysis = analyses.get(task.get('task_id')) or {}
            candidates = by_task.get(task.get('task_id')) or []
            order = analysis.get('order_type')
            candidate = order in ('限价单','突破单','市价单','limit','breakout','market')
            row = {'episode_id': f'{key[0]}:{key[1]}:{source}', 'asset_key':key[0],
                       'source_close_ms': source+3600000,
                       'status': 'missing', 'net_r': None, 'fee_r': None, 'requested': False,
                       'snapshot_revision_count':max(0,len(versions)-1)}
            plan = candidates[0] if (len(candidates)==1 and candidates[0].get('cohort_id') == key[1]
                and candidates[0].get('source_bar_ms',source) == source) else None
            completed = task.get('completed_at_ms')
            visible = task.get('analysis_success') == 1 and (now_ms is None or 'completed_at_ms' not in task
                or type(completed) is int and row['source_close_ms'] <= completed <= now_ms)
            row['candidate'] = visible and candidate
            if visible:
                if order in ('不下单','no_trade'):
                    row.update(status='no_trade', net_r='0', fee_r='0')
                elif plan is not None:
                    row['requested'] = bool(plan.get('requested'))
                    if plan.get('net_r') is not None or plan.get('tp_first_label') in (0,1):
                        row.update(status='closed', net_r=plan.get('net_r'), fee_r=plan.get('fee_r'))
                    elif plan.get('zero_entry_confirmed'):
                        row.update(status='entry_not_filled', net_r='0', fee_r='0')
                    elif Decimal(str(plan.get('filled_quantity','0'))) > 0:
                        row['status']='open'
                    else:
                        row['status']='ambiguous'
                    if row['status']=='closed' and plan.get('tp_first_label') in (0,1):
                        row.update(raw_prior=plan.get('raw_prior'),tp_first_label=plan['tp_first_label'],
                                   tp_first_label_known_at_ms=plan.get('tp_first_label_known_at_ms'))
            expires = plan.get('expires_at_ms') if plan else None
            exit_ms = (plan.get('review') or {}).get('exit_time_ms') if plan else None
            row['dependency_end_ms'] = dependency_end_ms(row['source_close_ms'],row['status'],
                expires=expires, exit_ms=exit_ms)
            if row['status']=='no_trade' and now_ms is not None and 'completed_at_ms' not in task:
                row['dependency_end_ms'] = None
            if row['status']=='entry_not_filled' and now_ms is not None and plan.get('zero_entry_known_at_ms') is None:
                row['dependency_end_ms'] = None
            rows.append(row)
            state = tuple((analysis.get(k) if visible else None) or 'unknown' for k in (
                'stage1_cycle_position','stage1_direction','stage1_gate_result'))
            strata[state].append(row)
        denominator_known = expected_slots is not None and not unknown[key]
        pending.append((dict(zip(('asset_key','cohort_id','source','venue','symbol','timeframe'),key,strict=True),
            unknown_source_close_tasks=unknown[key],
            denominator_status='registered_active_window' if denominator_known else 'registered_closes_only',
            episodes=rows), strata))

    statuses = _assign_blocks([group for group,_ in pending], dependency_windows,
                              coverage_start_ms=coverage_start_ms, now_ms=now_ms)
    result = []
    for group,strata in pending:
        denominator_known = group['denominator_status']=='registered_active_window'
        partitions = defaultdict(list)
        for row in group['episodes']:
            partitions[row['dependency_freeze_id']].append(row)
        for freeze_id,rows in (partitions or {None:[]}).items():
            status = statuses.get(freeze_id,'no_preregistered_window')
            summary = episode_summary(rows, bootstrap_samples=bootstrap_samples, dependency_status=status)
            summary['bootstrap']['freeze_id'] = freeze_id
            if not denominator_known:
                summary['itt_net_r_mean'] = summary['itt_ci_95'] = None
            strata_output=[]
            for state,values in sorted(strata.items()):
                selected = [row for row in values if row['dependency_freeze_id']==freeze_id]
                if not selected:
                    continue
                conditional=episode_summary(selected,bootstrap_samples=bootstrap_samples,dependency_status=status)
                conditional['bootstrap']['freeze_id'] = freeze_id
                if not denominator_known:
                    conditional['itt_net_r_mean']=conditional['itt_ci_95']=None
                strata_output.append({'cycle_position': state[0],'direction': state[1],'gate_result': state[2],
                    'scope': 'conditional_on_observed_analysis_state','summary': conditional})
            result.append(dict(group,freeze_id=freeze_id,episodes=rows,summary=summary,strata=strata_output,
                candidate_count=sum(r['candidate'] for r in rows), execution_request_count=sum(r['requested'] for r in rows),
                model_wait_count=sum(r['status']=='no_trade' for r in rows),
                probability=probability_summary([(r['raw_prior'],r['tp_first_label']) for r in rows if 'tp_first_label' in r]),
                snapshot_revision_count=sum(r['snapshot_revision_count'] for r in rows)))
    return result


def _assign_blocks(groups, windows, *, coverage_start_ms, now_ms):
    """Keep unrelated windows separate and conservatively require their full scope for inference."""
    by_asset = defaultdict(list)
    by_id = {}
    for window in windows:
        start = window.get('started_at_ms')
        if window.get('statistics_policy') is None or start is None or now_ms is None or start > now_ms:
            continue
        end = window.get('ended_at_ms')
        window_id = window['freeze_id']
        scopes = {tuple(pair) for pair in window['statistics_asset_scopes']}
        by_id[window_id] = (start, scopes)
        for scope in scopes:
            by_asset[scope].append((start, min(end,now_ms) if end is not None else now_ms,window_id))

    partitions = defaultdict(list)
    memberships = []
    for index,group in enumerate(groups):
        scope = (group['asset_key'],group['cohort_id'])
        keys = set()
        for row in group['episodes']:
            close = row['source_close_ms']
            key = next((window_id for start,end,window_id in by_asset[scope] if start < close <= end),index)
            row['dependency_freeze_id'] = key if isinstance(key,str) else None
            if row['dependency_freeze_id'] and row['dependency_end_ms'] is None and row['status'] in (
                    'no_trade','entry_not_filled'):
                row.update(status='ambiguous',net_r=None,fee_r=None)
            partitions[key].append(row)
            keys.add(key)
        memberships.append(keys)
    for rows in partitions.values():
        assign_dependency_blocks(rows)

    statuses = {}
    for window_id,(start,scopes) in by_id.items():
        if coverage_start_ms is None or coverage_start_ms > start:
            statuses[window_id] = 'partial_frozen_window_coverage'
            continue
        complete_scopes = {(g['asset_key'],g['cohort_id']) for g,keys in zip(groups,memberships,strict=True)
            if window_id in keys and g['denominator_status']=='registered_active_window'}
        bounds = all(row['dependency_end_ms'] is not None for row in partitions[window_id])
        statuses[window_id] = 'registered' if scopes==complete_scopes and bounds else 'dependency_scope_incomplete'
    return statuses
