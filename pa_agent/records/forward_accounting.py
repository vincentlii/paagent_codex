"""Freeze new-record cost facts; never infer fees for historical records."""
from copy import deepcopy

from pa_agent.ai.execution_policy import effective_decision
from pa_agent.ai.trade_execution_context import TradeExecutionContext


def freeze_accounting_context(record):
    raw = (record.role_runtime or {}).get('trade_execution_context')
    if not isinstance(raw, dict) or raw.get('commission_gate') != 'net_rr_v1':
        return None
    context = TradeExecutionContext.model_validate(raw)
    stage2 = record.stage2_decision or {}
    decision = effective_decision(stage2)
    adjustment = (stage2.get('execution_disposition') or {}).get('price_adjustment') or {}
    tick = (adjustment.get('policy') or {}).get('tick_size')
    return {'protocol_version': 'forward_accounting_v1',
        'trade_execution_context': context.model_dump(mode='json'),
        'effective_candidate': deepcopy(decision), 'tick_size': tick,
        'uncovered': ['funding','unobserved_slippage','limit_exit_queue_fill']}
