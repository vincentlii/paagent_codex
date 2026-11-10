"""Read-only forward cost evidence derived from verified analysis dispositions."""

from collections import Counter
from decimal import Decimal, localcontext
from fractions import Fraction
import json

from pa_agent.ai.trade_execution_context import TradeExecutionContext
from pa_agent.execution.demo_contracts import MAPPINGS
from pa_agent.operations.forward_statistics import _decimal_or_none, cost_distribution, public_cost_distribution


_REASONS = frozenset({'commission_net_equation_failed','commission_unavailable','confidence_below_threshold',
    'estimated_win_rate_unavailable','invalid_order_geometry','invalid_take_profit_2','trader_equation_failed',
    'trigger_cost_basis_unavailable','trigger_worst_price_geometry_failed','trigger_worst_price_net_rr_failed'})
_MATH = ('gross_risk','gross_reward','net_risk','net_reward','net_rr','win_fee','loss_fee',
    'win_fee_risk_multiple','loss_fee_risk_multiple','entry_rate','win_exit_rate','loss_exit_rate')
_METRICS = ('net_rr','net_reward_r','win_fee_risk_multiple','loss_fee_risk_multiple')


def _number(value):
    number = _decimal_or_none(value)
    return str(number) if number is not None else None


def expected_cost(analysis, *, source_close_ms, symbol):
    """Expose only scalar cost facts from the bound, verified audit projection."""
    if not analysis:
        return None
    try:
        account = json.loads(analysis.get('review_json') or '{}')['forward_execution']
        if account['protocol_version']!='forward_accounting_v1':
            return None
        context = TradeExecutionContext.model_validate(account['trade_execution_context'])
        candidate,qualification = account['effective_candidate'],account['qualification']
        status = qualification['status']
        effective = qualification['effective_order_type']
        if (context.source_close_ms!=source_close_ms or context.inst_id!=MAPPINGS.get(symbol)
                or context.commission_gate!='net_rr_v1' or candidate['order_type']!=analysis['order_type']
                or status not in ('eligible','suppressed')
                or effective!=('不下单' if status=='suppressed' else candidate['order_type'])):
            return None
        check = qualification.get('commission') or {}
        costs = {key:_number(check.get(key)) for key in _MATH}
        costs.update(protocol='expected_forward_cost_v1',status=status,source_close_ms=source_close_ms,
            candidate_order_type=candidate['order_type'],effective_order_type=effective,
            reason_codes=[code for code in qualification['reason_codes'] if isinstance(code,str) and code in _REASONS],
            entry_price_basis='worst_stop_limit_v1' if check.get('entry_price_basis')=='worst_stop_limit_v1'
                              else 'adjusted_candidate_price',
            trigger_price=_number(check.get('trigger_price')),
            commission_entry_price=_number(check.get('commission_entry_price') if check.get('entry_price_basis')
                                           else candidate['entry_price']),
            stop_price=_number(candidate['stop_loss_price']),target_price=_number(candidate['take_profit_price']),
            min_net_rr=str(context.min_net_rr),tick_size=_number(account.get('tick_size')),
            fee_observed_at_ms=context.fee_schedule.observed_at_ms if context.fee_schedule else None,
            net_reward_r=None,market_stop_sensitivity=[])
        if costs['net_reward'] is not None and costs['gross_risk'] is not None and Decimal(costs['gross_risk'])>0:
            with localcontext() as arithmetic:
                arithmetic.prec = 64
                costs['net_reward_r'] = str(Decimal(costs['net_reward'])/Decimal(costs['gross_risk']))
                if context.protection_mode=='stop_market_tp_limit' and costs['tick_size'] and costs['net_risk']:
                    for ticks in (0,1,2):
                        risk = Decimal(costs['net_risk']) + ticks*Decimal(costs['tick_size'])
                        costs['market_stop_sensitivity'].append(dict(slippage_ticks=ticks,
                            net_rr=str(Decimal(costs['net_reward'])/risk)))
        return costs
    except (AttributeError,KeyError,TypeError,ValueError,ArithmeticError):
        return None


def expected_cost_groups(formal_groups, analyses):
    result = []
    for group in formal_groups:
        candidates = [row for row in group['episodes'] if row['candidate']]
        if not candidates:
            continue
        values = [expected_cost(analyses.get(row['task_id']), source_close_ms=row['source_close_ms'],
                                symbol=group['symbol']) for row in candidates]
        known = [value for value in values if value is not None]
        near = sorted((value for value in known if value['net_rr'] is not None),
                      key=lambda value:(abs(Fraction(value['net_rr'])-Fraction(value['min_net_rr'])),
                                        value['source_close_ms']))[:3]
        reasons = Counter(code for value in known if value['status']=='suppressed'
                          for code in set(value['reason_codes']))
        result.append(dict(cohort_id=group['cohort_id'],symbol=group['symbol'],freeze_id=group['freeze_id'],
            candidate_count=len(values),qualification_known_count=len(known),
            qualification_unknown_count=len(values)-len(known),
            suppressed_count=sum(value['status']=='suppressed' for value in known),
            suppressed_reasons=dict(sorted(reasons.items())),near_threshold=near,
            **{key:cost_distribution([value.get(key) if value else None for value in values]) for key in _METRICS}))
    return result


def public_expected_cost_groups(groups):
    if not isinstance(groups,list):
        return []
    result = []
    for group in groups[:100]:
        if not isinstance(group,dict):
            continue
        item = {key:group[key] for key in ('cohort_id','symbol','freeze_id','candidate_count',
            'qualification_known_count','qualification_unknown_count','suppressed_count')
            if key in group and (group[key] is None or type(group[key]) in (int,str))}
        reasons = group.get('suppressed_reasons')
        item['suppressed_reasons'] = {code:reasons[code] for code in sorted(_REASONS)
            if isinstance(reasons,dict) and type(reasons.get(code)) is int}
        for metric in _METRICS:
            distribution = group.get(metric)
            if isinstance(distribution,dict):
                item[metric] = public_cost_distribution(distribution)
        cases = group.get('near_threshold')
        item['near_threshold'] = [_public_case(value) for value in (cases[:3] if isinstance(cases,list) else [])
                                  if isinstance(value,dict)]
        result.append(item)
    return result


def _public_case(value):
    fields = (*_MATH,'protocol','status','source_close_ms','candidate_order_type','effective_order_type',
              'entry_price_basis','trigger_price','commission_entry_price','stop_price','target_price',
              'min_net_rr','tick_size','fee_observed_at_ms','net_reward_r')
    item = {key:value[key] for key in fields if key in value and (value[key] is None or type(value[key]) in (int,str))}
    reasons = value.get('reason_codes')
    item['reason_codes'] = [code for code in reasons if isinstance(code,str) and code in _REASONS] if isinstance(reasons,list) else []
    cases = value.get('market_stop_sensitivity')
    item['market_stop_sensitivity'] = [dict(slippage_ticks=row['slippage_ticks'],net_rr=_number(row.get('net_rr')))
        for row in (cases[:3] if isinstance(cases,list) else []) if isinstance(row,dict)
        and type(row.get('slippage_ticks')) is int and row['slippage_ticks'] in (0,1,2)]
    return item


def market_stop_deviation(intent, request, children, fills, classifications, *, outcome_known_at_ms):
    """Compare classified market SL fills with the frozen trigger, including any price improvement."""
    mode = intent.trade_execution_context.protection_mode if intent.trade_execution_context else 'market'
    if mode not in ('market','stop_market_tp_limit') or request.stop != intent.stop:
        return None
    stops = {oid:received for oid,(side,received) in classifications.items() if side=='sl'}
    if not stops:
        return None
    child_types = {str(child['order_id']):json.loads(child['body']).get('ordType') for child in children
                   if str(child['order_id']) in stops}
    if set(child_types)!=set(stops) or any(kind!='market' for kind in child_types.values()):
        return None
    with localcontext() as arithmetic:
        arithmetic.prec = 64
        exit_fills = [f for f in fills if str(f['ordId']) in stops]
        quantity = sum(Decimal(f['fillSz']) for f in exit_fills)
        stop_notional = quantity*intent.stop
        fill_notional = sum(Decimal(f['fillSz'])*Decimal(f['fillPx']) for f in exit_fills)
        adverse = stop_notional-fill_notional if intent.side=='buy' else fill_notional-stop_notional
        multiplier = request.notional/(request.px*request.sz)
        policy = (intent.price_adjustment or {}).get('policy')
        tick = _decimal_or_none(policy.get('tick_size')) if isinstance(policy,dict) else None
        risk_distance = abs(intent.entry-intent.stop)
        entered = sum(Decimal(f['fillSz']) for f in fills if f['side']==intent.side)
        return dict(scope='market_stop_fill_vs_frozen_trigger',known_at_ms=max(outcome_known_at_ms,*stops.values()),
            filled_quantity=str(quantity),planned_stop_price=str(intent.stop),fill_avg_price=str(fill_notional/quantity),
            adverse_price_delta=str(adverse/quantity),adverse_usdt=str(adverse*multiplier),
            adverse_ticks=str(adverse/(quantity*tick)) if tick is not None and tick>0 else None,
            adverse_r=str(adverse/(risk_distance*entered)) if risk_distance>0 and entered>0 else None)


def public_market_stop_deviation(value):
    if not isinstance(value,dict) or value.get('scope')!='market_stop_fill_vs_frozen_trigger':
        return None
    return {k:value[k] for k in ('scope','known_at_ms','filled_quantity','planned_stop_price','fill_avg_price',
            'adverse_price_delta','adverse_usdt','adverse_ticks','adverse_r') if k in value
            and (value[k] is None or type(value[k]) in (int,str))}
