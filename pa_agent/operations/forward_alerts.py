"""Descriptive availability alerts; no trading permissions or credentials."""
import math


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
    since,until=circuit.get('opened_since'),circuit.get('opened_until')
    if (_finite(since) and _finite(until) and 0<=since*1000<=now_ms-3_600_000
            and (until*1000>now_ms or circuit.get('probe_in_flight') or circuit.get('auth_locked'))):
        alerts.append(dict(code='long_circuit_open',severity='warn',
            message='模型熔断或认证阻断已持续至少一小时，请检查运行状态。',
            asset_key=None,cohort_id=None,since_ms=int(since*1000)))
    return alerts
