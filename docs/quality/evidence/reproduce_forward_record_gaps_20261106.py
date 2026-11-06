"""Reproduce record gaps using synthetic fixtures, without file writes or live calls.

Run from the repository root:
  .venv/Scripts/python.exe -m docs.quality.evidence.reproduce_forward_record_gaps_20261106

The output describes current behavior; after a fix, equality should be false,
both evidence counts should match, and replay_error should be null.
"""
from dataclasses import replace
import json

from tests.unit.test_multiple_htf_forward import contexts
from pa_agent.orchestrator.pipeline_support import _build_empty_record
from pa_agent.ai.vpa_measurements import build_vpa_evidence_catalog, validate_frozen_vpa_catalog
from pa_agent.ai.higher_timeframe import serialize_agent_higher_timeframe_evidence
from pa_agent.experiments.replay import frozen_input_from_record
from pa_agent.data.snapshot_identity import canonical_market_snapshot_hash


def reproduce():
    frame, context = contexts()

    def record(htf):
        value = _build_empty_record(frame, None, htf_context=htf)
        value.vpa_catalog = build_vpa_evidence_catalog(frame)
        return value

    def identity(value):
        return canonical_market_snapshot_hash(
            symbol=value.meta.symbol, timeframe=value.meta.timeframe,
            kline_data=value.kline_data, snapshot_context=value.snapshot_context,
            htf_context=value.htf_context, htf_kline_data=value.htf_kline_data,
        )

    first = record(context)
    daily = context['additional'][0]['frame']
    changed_daily = replace(daily, bars=[
        replace(daily.bars[0], high=daily.bars[0].high + 1), *daily.bars[1:]])
    second = record({**context, 'additional': [{**context['additional'][0], 'frame': changed_daily}]})
    _, replayed_htf, _ = frozen_input_from_record(first)
    metadata = {**frame.data_metadata, 'volume_context_version': 'volume_context_v2',
                'volume_identity': {'provider': 'binance_usdm', 'venue': 'BINANCE',
                                    'resolved_symbol': frame.symbol},
                'volume_scope': 'single_venue_perp', 'volume_limitations': [],
                'market_session': 'continuous_crypto',
                'seasonality_group_scheme': 'weekday_then_day_type_v2',
                'seasonality_history_target_start_ts_open': 1}
    volume_frame = replace(frame, data_metadata=metadata)
    volume_record = _build_empty_record(volume_frame, None)
    volume_record.vpa_catalog = build_vpa_evidence_catalog(volume_frame)
    rebuilt, _, catalog = frozen_input_from_record(volume_record)
    error = None
    try:
        validate_frozen_vpa_catalog(rebuilt, catalog)
    except ValueError as exc:
        error = str(exc)
    return {
        'daily_high_change_record_hash_equal': identity(first) == identity(second),
        'original_htf_evidence_count': len(serialize_agent_higher_timeframe_evidence(context)['evidence']),
        'replayed_htf_evidence_count': len(serialize_agent_higher_timeframe_evidence(replayed_htf)['evidence']),
        'replayed_volume_version': rebuilt.data_metadata.get('volume_context_version'),
        'replay_error': error,
    }


if __name__ == '__main__':
    print(json.dumps(reproduce(), ensure_ascii=False, indent=2))
