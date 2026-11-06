from dataclasses import replace

from pa_agent.monitoring.analysis_runner import IndependentAnalysisHandler
from pa_agent.monitoring.task_factory import create_frozen_analysis_task
from pa_agent.config.settings import Settings
from tests.integration.conftest import make_frame


def task():
    frame = make_frame()
    frame = replace(frame, symbol='XAUUSDT', data_metadata={**frame.data_metadata,
        'trade_execution_context': {
            'protocol_version': 'trade_execution_context_v1', 'inst_id': 'XAU-USDT-SWAP',
            'source_close_ms': int(frame.bars[0].ts_open) + 3600000,
            'limit_validity_hours': 3, 'expires_at_ms': int(frame.bars[0].ts_open) + 14400000,
            'frozen_at_ms': int(frame.bars[0].ts_open) + 3600500,
            'commission_gate': 'net_rr_v1', 'min_net_rr': '1'}})
    return create_frozen_analysis_task(frame, {}, Settings(), source='binance_usdm',
                                       analysis_fingerprint='a'*64)


def test_expired_forward_job_never_constructs_model_client():
    job = task()
    deadline = int(job.payload.frame.bars[0].ts_open) + 7200000
    calls = []
    handler = IndependentAnalysisHandler(lambda task: calls.append(task), now_ms=lambda: deadline)
    result = handler(job, None)
    assert result.analysis_status == 'decision_expired'
    assert not result.analysis_success and not result.retryable and result.record is None
    assert calls == []
