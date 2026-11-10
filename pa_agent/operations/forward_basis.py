"""Describe quote basis alongside paired closed-bar range observations."""

from collections import defaultdict
import math

from pa_agent.execution.demo_contracts import MAPPINGS
from pa_agent.operations.forward_statistics import basis_percentiles


_ANCHORS = (
    ('snapshot_freeze', 'basis_near_snapshot'),
    ('entry_client_submission', 'basis_near_submission'),
)
_QUOTE_PROTOCOL = 'dual_book_comparison_v2'
_PATH_SCOPE = 'closed_ohlc_level_range_contains_not_order_execution'
_HOUR_FIELDS = ('paired_hours', 'unknown_hours', 'pending_hours', 'partial_boundary_hours')
_TOUCH_FIELDS = ('source_only', 'target_only', 'both', 'neither')
_LEVELS = ('entry', 'stop', 'tp1')


def _quote_basis(quote):
    if not quote or quote.get('protocol') != _QUOTE_PROTOCOL or quote.get('comparable') is not True:
        return None
    try:
        value = float(quote['synchronous_basis_bps'])
        return value if math.isfinite(value) else None
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def _level_path(path, level):
    counts = path.get('levels', {}).get(level, {})
    hours = {key:path.get(key) for key in _HOUR_FIELDS}
    touches = {key:counts.get(key) for key in _TOUCH_FIELDS}
    if (path.get('scope') != _PATH_SCOPE
            or any(type(n) is not int or n < 0 for n in (*hours.values(), *touches.values()))
            or sum(touches.values()) != hours['paired_hours']):
        return 'unresolved', dict.fromkeys(_HOUR_FIELDS), dict.fromkeys(_TOUCH_FIELDS)
    source_only, target_only = touches['source_only'], touches['target_only']
    if source_only and target_only:
        status = 'both_one_sided_directions_seen'
    elif source_only:
        status = 'source_only_seen'
    elif target_only:
        status = 'target_only_seen'
    elif hours['unknown_hours'] or hours['pending_hours']:
        status = 'unresolved'
    elif hours['paired_hours']:
        status = 'no_one_sided_touch_in_complete_hours'
    else:
        status = 'no_full_hours'
    return status, hours, touches


def _sum_known(rows, fields):
    totals = {}
    for key in fields:
        values = [row[key] for row in rows]
        totals[key] = sum(values) if all(value is not None for value in values) else None
    return totals


def _quote_stats(samples):
    known = [value for value in samples if value is not None]
    return dict(plan_count=len(samples), quote_known_count=len(known),
                quote_unknown_count=len(samples)-len(known), **basis_percentiles(known))


def _level_groups(values):
    groups = defaultdict(list)
    for plan, basis in values:
        for level in _LEVELS:
            status, hours, touches = _level_path(plan['cross_venue_touches'], level)
            groups[level,status].append((basis, hours, touches))
    result = []
    for (level,status), rows in sorted(groups.items()):
        quotes, hours, touches = zip(*rows)
        result.append(dict(level=level, path_status=status, **_quote_stats(quotes),
            **_sum_known(hours, _HOUR_FIELDS), **{f'{key}_hours':value
                for key,value in _sum_known(touches, _TOUCH_FIELDS).items()}))
    return result


def basis_touch_groups(plans, *, now_ms):
    """One bound plan per quote anchor and level. Hours are coverage, not sample size."""
    groups = defaultdict(list)
    for plan in plans:
        source = plan['source_identity']
        symbol = source.get('symbol')
        if (plan['cohort_id'] is None or plan['disposition'] not in ('limit', 'trigger')
                or plan['prediction_known_by_ms'] > now_ms or plan['symbol'] != MAPPINGS.get(symbol)
                or (source.get('provider'), source.get('venue'), source.get('instrument_type'))
                != ('binance_usdm', 'BINANCE', 'perpetual')):
            continue
        key = (plan['cohort_id'], symbol, plan['symbol'], plan['intent_protocol'], plan['disposition'])
        groups[key].append(plan)
    result = []
    for (cohort, symbol, inst, intent_protocol, entry_kind), group in sorted(groups.items()):
        for anchor, field in _ANCHORS:
            values = [(plan, _quote_basis(plan[field])) for plan in group]
            result.append(dict(cohort_id=cohort, source_symbol=symbol, target_inst_id=inst,
                intent_protocol=intent_protocol, entry_kind=entry_kind, quote_protocol=_QUOTE_PROTOCOL,
                quote_anchor=anchor, sample_unit='bound_plan', path_scope=_PATH_SCOPE,
                **_quote_stats([basis for _,basis in values]), levels=_level_groups(values)))
    return result
