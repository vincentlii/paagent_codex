"""Complete preregistered forward OHLC episodes, isolated from actual fills."""

from collections import Counter
import json
from decimal import Decimal

from pa_agent.execution.demo_contracts import MAPPINGS
from pa_agent.operations.forward_dependencies import assign_episode_dependencies, dependency_end_ms
from pa_agent.operations.forward_labels import _bar_open_ms, counterfactual_tp_first
from pa_agent.operations.forward_selection import first_accepted
from pa_agent.operations.forward_statistics import episode_summary, probability_summary


HOUR = 3_600_000


def counterfactual_policy():
    return dict(protocol='bounded_entry_ohlc_family_v1', limit='limit_ohlc_ttl_v1',
        trigger='stop_limit_ohlc_bound_v1', no_trade='no_order_v1',
        unsupported='explicit_unsupported_without_net_r', costs='frozen_per_leg_commission_only')


def registered_counterfactual_groups(selections, analyses, outcomes, *, windows, expected_groups,
        unknown_source_scopes, coverage_start_ms, now_ms, cost_outcome):
    expected = {(g['asset_key'],g['cohort_id']):g for g in expected_groups or []}
    output,claimed = [],set()
    for window in windows:
        start = window.get('started_at_ms')
        if (window.get('counterfactual_policy')!=counterfactual_policy() or type(start) is not int
                or now_ms is None or start>now_ms):
            continue
        end = min(window['ended_at_ms'],now_ms) if window.get('ended_at_ms') is not None else now_ms
        groups = []
        for asset in window['statistics_assets']:
            scope = (asset['asset_key'],asset['cohort_id'])
            qualification = expected.get(scope) or {}
            sources = qualification.get('expected_source_open_ms')
            denominator_known = sources is not None and scope not in unknown_source_scopes
            if sources is None:
                sources = [key[2] for key in selections if key[:2]==scope]
            rows = []
            for source in sorted(set(sources)):
                if not start < source+HOUR <= end:
                    continue
                identity = (*scope,source)
                claimed.add(identity)
                selected = first_accepted(selections.get(identity,[]))
                analysis = analyses.get(selected.get('task_id')) or {}
                value = dict(episode_id=':'.join(map(str,identity)), asset_key=asset['asset_key'],
                    source_close_ms=source+HOUR,status='missing',net_r=None,fee_r=None,
                    dependency_end_ms=None,tp_first_label=None,component_version=None,
                    reason='analysis_or_frozen_source_missing')
                completed = selected.get('completed_at_ms')
                if (selected.get('analysis_success')==1 and type(completed) is int
                        and source+HOUR <= completed <= now_ms
                        and all(selected.get(k)==asset[k] for k in
                                ('asset_key','cohort_id','source','venue','symbol','timeframe'))
                        and (selected.get('submission_status')=='accepted'
                             or selected.get('first_submission_status')=='accepted')):
                    value.update(_project_outcome(analysis,outcomes.get(analysis.get('run_id')),asset,
                        source_close_ms=source+HOUR,completed_at_ms=completed,now_ms=now_ms,cost_outcome=cost_outcome))
                rows.append(value)
            groups.append(dict(asset,episodes=rows,freeze_id=window['freeze_id'],
                assumption_version=counterfactual_policy()['protocol'],
                denominator_status='registered_active_window' if denominator_known else 'registered_closes_only'))
        statuses = assign_episode_dependencies(groups,[window],coverage_start_ms=coverage_start_ms,now_ms=now_ms)
        status = statuses.get(window['freeze_id'],'no_preregistered_window')
        for group in groups:
            rows = group['episodes']
            summary = episode_summary(rows,dependency_status=status)
            summary['bootstrap']['freeze_id'] = window['freeze_id']
            if group['denominator_status']!='registered_active_window':
                summary['itt_net_r_mean']=summary['itt_ci_95']=None
            output.append(dict(group,summary=summary,
                component_versions=dict(Counter(row['component_version'] or 'unassigned' for row in rows)),
                probability=probability_summary([(row.get('raw_prior'),row['tp_first_label']) for row in rows
                    if row['tp_first_label'] is not None]),
                scope='hypothetical_ohlc_commission_only_not_actual_fills'))
    return output,claimed


def project_suppressed_outcome(analysis, outcome, asset, *, source_close_ms, now_ms, cost_outcome):
    """Project pre-existing OHLC rows without changing the official no-order outcome."""
    if outcome is None:
        return dict(reason="counterfactual_result_missing")
    row = _project_outcome(analysis, outcome, asset, source_close_ms=source_close_ms,
                           completed_at_ms=None, now_ms=now_ms, cost_outcome=cost_outcome,
                           include_suppressed=True)
    if row.get("status") == "unsupported" and str(row.get("reason")).startswith(("unsupported", "invalid")):
        row["reason"] = "unsupported_replay"
    return row


def _project_outcome(analysis,outcome,asset,*,source_close_ms,completed_at_ms,now_ms,cost_outcome,
                     include_suppressed=False):
    order = analysis.get('order_type')
    if order in ('不下单','no_trade'):
        return dict(status='no_trade',net_r='0',fee_r='0',dependency_end_ms=source_close_ms,
            outcome_known_at_ms=completed_at_ms,component_version='no_order_v1',reason=None)
    versions = {'限价单':'limit_ohlc_ttl_v1','limit':'limit_ohlc_ttl_v1',
                '突破单':'stop_limit_ohlc_bound_v1','breakout':'stop_limit_ohlc_bound_v1'}
    version = versions.get(order)
    if version is None:
        return dict(status='unsupported',reason='order_type_outside_registered_replay')
    try:
        context = json.loads(analysis.get('review_json') or '{}')
        if not isinstance(context,dict):
            return dict(reason='invalid_frozen_counterfactual_context')
        replay = context.get('counterfactual_execution') or {}
        accounting = context.get('forward_execution') or {}
        if not isinstance(replay,dict) or not isinstance(accounting,dict):
            return dict(reason='invalid_frozen_counterfactual_context')
        if accounting.get('protocol_version')!='forward_accounting_v1':
            return dict(reason='frozen_accounting_version_missing_or_mismatched')
        from pa_agent.ai.trade_execution_context import TradeExecutionContext
        policy = TradeExecutionContext.model_validate(accounting['trade_execution_context'])
        if (policy.commission_gate!='net_rr_v1' or policy.source_close_ms!=source_close_ms
                or policy.inst_id!=MAPPINGS.get(asset['symbol'])):
            return dict(reason='frozen_replay_policy_mismatch')
        candidate = accounting['effective_candidate']
        if not isinstance(candidate,dict):
            return dict(reason='invalid_frozen_counterfactual_context')
        qualification = accounting.get('qualification') or {}
        if (not include_suppressed and isinstance(qualification,dict)
                and (qualification.get('status'),qualification.get('effective_order_type'))==('suppressed','不下单')):
            return dict(status='no_trade',net_r='0',fee_r='0',dependency_end_ms=source_close_ms,
                outcome_known_at_ms=completed_at_ms,component_version='no_order_v1',reason='effective_execution_suppressed')
        if replay.get('protocol_version')!=version or replay.get('bar_duration_ms')!=HOUR:
            return dict(reason='frozen_replay_version_missing_or_mismatched')
        if policy.expires_at_ms!=replay['expires_at_ms']:
            return dict(reason='frozen_replay_policy_mismatch')
        available,expires = replay['available_at_ms'],replay['expires_at_ms']
        if type(available) is not int or not source_close_ms <= available <= now_ms:
            return dict(reason='replay_availability_missing_or_future')
        if any(Decimal(str(candidate[key]))!=Decimal(str(replay[key])) for key in
               ('entry_price','stop_loss_price','take_profit_price')):
            return dict(reason='frozen_replay_prices_mismatch')
        base = dict(component_version=version,raw_prior=analysis.get('estimated_win_rate'),
            reason='counterfactual_result_missing',expires_at_ms=expires)
        if outcome is None or outcome.get('assumption_version')!=version:
            return base
        known = outcome.get('updated_at_ms')
        if type(known) is not int or not available <= known <= now_ms:
            return base|dict(reason='counterfactual_not_known_at_report_time')
        base['outcome_known_at_ms']=known
        status,entry_status = outcome['status'],outcome.get('entry_status')
        through = _bar_open_ms(outcome.get('evaluated_through_ts'))
        if (status in ('entry_not_triggered','entry_not_filled','entry_expired_before_available')
                and entry_status=='expired'):
            observed_expiry = through is not None and expires <= through+HOUR <= known
            if observed_expiry or status=='entry_expired_before_available' and expires<=available:
                if include_suppressed:
                    base['gross_r'] = '0'
                return base|dict(status='entry_not_filled',net_r='0',fee_r='0',
                    dependency_end_ms=expires,reason=None)
            return base|dict(reason='entry_expiry_path_missing_or_not_known')
        label,label_known,reason = counterfactual_tp_first(outcome,source_close_ms=source_close_ms,now_ms=now_ms)
        if label is not None:
            entry_ms = _bar_open_ms(outcome['entry_bar_ts'])
            if entry_ms<available or entry_ms+HOUR>expires:
                return base|dict(status='ambiguous',reason='entry_bar_outside_complete_delivery_window')
            exit_ms = _bar_open_ms(outcome['exit_bar_ts'])+HOUR
            if include_suppressed:
                base.update(hypothetical_entry_filled=True, gross_r=outcome.get('realized_return_r'))
            return base|cost_outcome(accounting,outcome)|dict(status='closed',tp_first_label=label,tp_first_label_known_at_ms=label_known,
                dependency_end_ms=dependency_end_ms(source_close_ms,'closed',expires=expires,exit_ms=exit_ms),
                reason=None)
        if status.startswith(('invalid','unsupported')):
            return base|dict(status='unsupported',reason=status)
        if entry_status == 'filled' and status in ('pending_exit','horizon_reached'):
            entry_ms = _bar_open_ms(outcome.get('entry_bar_ts'))
            if (include_suppressed and entry_ms is not None
                    and available <= entry_ms and entry_ms + HOUR <= min(expires, known)):
                base['hypothetical_entry_filled'] = True
            return base|dict(status='open',reason=reason)
        return base|dict(status='ambiguous',reason=reason)
    except (KeyError,TypeError,ValueError,ArithmeticError):
        return dict(reason='invalid_frozen_counterfactual_context')
