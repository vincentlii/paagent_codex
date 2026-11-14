"""Descriptive availability alerts; no trading permissions or credentials."""
import math

from pa_agent.agent_runtime.spool_worker import AUTH_BLOCKED_STATES, WORKER_HEALTH_MAX_AGE_SECONDS


def _finite(value):
    return type(value) in (int,float) and math.isfinite(value)


def forward_alerts(groups, circuit, *, now_ms):
    alerts=[]
    for group in groups:
        coverage=group.get('scheduled_success_coverage')
        if _finite(coverage) and 0<=coverage<.95 and group.get('expected_source_closes',0):
            alerts.append(dict(code='low_scheduled_coverage',severity='warn',
                message='近24小时应有时段分析覆盖低于95%，请检查取数、限流及任务失败。',
                asset_key=group.get('asset_key'),cohort_id=group.get('cohort_id'),since_ms=None))
    since = circuit.get('auth_blocked_since')
    observed_at = circuit.get('updated_at_epoch')
    now_seconds = now_ms / 1000
    auth_health_blocked = (isinstance(circuit.get('auth_state'), str)
                           and circuit['auth_state'] in AUTH_BLOCKED_STATES
                           and _finite(observed_at) and _finite(since)
                           and 0 <= since <= observed_at
                           and 0 <= now_seconds - observed_at <= WORKER_HEALTH_MAX_AGE_SECONDS
                           and observed_at - since >= 3600)
    if auth_health_blocked:
        alerts.append(dict(code='long_authentication_blocked',severity='warn',
            message='模型认证阻断已持续至少一小时，请检查登录状态。',
            asset_key=None,cohort_id=None,since_ms=int(since*1000)))
    since,until=circuit.get('opened_since'),circuit.get('opened_until')
    if (not auth_health_blocked and _finite(since) and _finite(until) and 0<=since*1000<=now_ms-3_600_000
            and (until*1000>now_ms or circuit.get('probe_in_flight') is True or circuit.get('auth_locked') is True)):
        alerts.append(dict(code='long_circuit_open',severity='warn',
            message='模型熔断或认证阻断已持续至少一小时，请检查运行状态。',
            asset_key=None,cohort_id=None,since_ms=int(since*1000)))
    return alerts
