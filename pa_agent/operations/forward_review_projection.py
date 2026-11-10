"""Join owned ledger receipts, verified target paths and explicit freeze events."""
import json

from pa_agent.execution.demo_contracts import digest
from pa_agent.operations.forward_reviews import review_trade_path
from pa_agent.operations.forward_selection import first_accepted
from collections import defaultdict


def canonical_review(raw):
    context=json.loads(raw or '{}')
    if not isinstance(context,dict):
        return {}
    return {k:context[k] for k in ('pa_evidence','entry_setup','support_levels','resistance_levels',
        'pa_hypotheses','vpa_evidence','joint_analysis','decision_review') if k in context}


def cross_venue_touches(intent,observations,*,now_ms):
    from pa_agent.execution.market_comparison import compare_level_paths
    source=observations.read_source_path(intent.source_identity['symbol']) if observations is not None else []
    target=observations.read_path(intent.inst_id) if observations is not None else []
    return compare_level_paths(dict(entry=intent.entry,stop=intent.stop,tp1=intent.tp1),source,target,
        available_at_ms=intent.generated_at_ms,expires_at_ms=intent.expires_at_ms,observed_at_ms=now_ms)


def observed_fills(db,fills):
    received=[]
    for fill in fills:
        receipt=db.execute("SELECT MIN(at_ms) FROM events WHERE kind='exchange_fill_observed_v1' "
            "AND json_extract(payload,'$.inst_id')=? AND json_extract(payload,'$.trade_id')=? "
            "AND json_extract(payload,'$.payload_digest')=?",
            (fill['instId'],fill['tradeId'],digest(fill))).fetchone()[0]
        received.append(dict(fill,observed_at_ms=receipt))
    return received


def fact_review(intent,legs,children,received,*,observations,now_ms,ownership_verified):
    entries,exits=set(),set()
    for leg in legs:
        ids={str(v) for v in [json.loads(leg['response']).get('ordId'),
            *[c['order_id'] for c in children if c['parent_client_id']==leg['client_id']]] if v}
        (entries if leg['leg']=='entry' else exits).update(ids)
    bars=observations.read_path(intent.inst_id) if observations is not None else []
    plan=dict(side=intent.side,entry=str(intent.entry),stop=str(intent.stop),tp1=str(intent.tp1),
        source_bar_ms=intent.source_bar_ms,generated_at_ms=intent.generated_at_ms,inst_id=intent.inst_id,
        execution_venue='OKX_DEMO',timeframe=intent.timeframe,
        entry_order_ids=sorted(entries),exit_order_ids=sorted(exits))
    result=review_trade_path(plan,received if ownership_verified else [],bars,
        path_identity=dict(verified=bool(bars),execution_venue='OKX_DEMO',inst_id=intent.inst_id),observed_at_ms=now_ms)
    if not ownership_verified:
        result['reasons'].append('owned_fill_ledger_not_reconciled')
    return result


def freeze_windows(path,tasks,analyses,*,now_ms,truncated):
    if path is None:
        return []
    from pa_agent.operations.forward_freeze import ForwardFreezeStore
    output=[]
    for window in ForwardFreezeStore(path).list_windows():
        definition=window['definition']
        item={k:window[k] for k in ('freeze_id','status','started_at_ms','ended_at_ms','end_reason')}
        item.update({k:definition[k] for k in ('recorded_at_ms','source_commit','runtime_assets_digest',
            'profile','profile_fingerprint','execution_policy','fast_mode','first_review_after_days')})
        item['cohort_ids']=sorted({a['cohort_id'] for a in definition['assets']})
        if definition.get('statistics_policy') is not None:
            item['statistics_policy']=definition['statistics_policy']
            item['statistics_asset_scopes']=[[a['asset_key'],a['cohort_id']] for a in definition['assets']]
        if definition.get('counterfactual_policy') is not None:
            item['counterfactual_policy']=definition['counterfactual_policy']
            item['statistics_assets']=[{k:a[k] for k in ('asset_key','cohort_id','source','venue','symbol','timeframe')}
                                       for a in definition['assets']]
        item['sample_count']=item['known_completed_count']=None
        start=window['started_at_ms']
        if start is not None and not truncated:
            end=min(now_ms,window['ended_at_ms']) if window['ended_at_ms'] is not None else now_ms
            identities={(a['asset_key'],a['cohort_id']) for a in definition['assets']}
            selected,completed=set(),set()
            versions=defaultdict(list)
            for task in tasks:
                if (task['asset_key'],task['cohort_id']) not in identities:
                    continue
                analysis=analyses.get(task['task_id']) or {}
                stamp=task.get('source_open')
                stamp=analysis.get('snapshot_latest_ts_open') if stamp is None else stamp
                if type(stamp) is not int:
                    continue
                stamp=stamp if stamp>=10**12 else stamp*1000
                key=(task['asset_key'],task['cohort_id'],stamp)
                if start<stamp+3_600_000<=end:
                    versions[key].append(task)
            for key,items in versions.items():
                task=first_accepted(items)
                if task.get('submission_status')=='accepted' or task.get('first_submission_status')=='accepted':
                    selected.add(key)
                    if task.get('analysis_success')==1:
                        completed.add(key)
            item['sample_count']=len(selected)
            item['known_completed_count']=len(completed)
        item['sample_unit']='unique_registered_asset_cohort_source_close_not_independent_market_count'
        output.append(item)
    return output
