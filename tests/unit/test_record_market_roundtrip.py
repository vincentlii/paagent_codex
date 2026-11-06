import copy
import json
from dataclasses import replace

import pytest

from pa_agent.ai.higher_timeframe import serialize_agent_higher_timeframe_evidence
from pa_agent.ai.vpa_measurements import build_vpa_evidence_catalog, validate_frozen_vpa_catalog
from pa_agent.data.base import IndicatorBundle
from pa_agent.data.snapshot_identity import canonical_market_snapshot_hash
from pa_agent.experiments.replay import frozen_input_from_record
from pa_agent.orchestrator.pipeline_support import _build_empty_record
from pa_agent.records.codec import decode_record, dump_record
from tests.unit.test_multiple_htf_forward import contexts


def saved(frame, htf=None):
    record = _build_empty_record(frame, None, htf_context=htf)
    record.vpa_catalog = build_vpa_evidence_catalog(frame)
    return decode_record(json.loads(json.dumps(dump_record(record)))).record


def market_hash(record):
    return canonical_market_snapshot_hash(
        symbol=record.meta.symbol, timeframe=record.meta.timeframe,
        kline_data=record.kline_data, snapshot_context=record.snapshot_context,
        htf_context=record.htf_context, htf_kline_data=record.htf_kline_data,
    )


def test_saved_daily_frame_replays_all_original_evidence_without_double_rebasing():
    frame, htf = contexts()
    record = saved(frame, htf)
    _, restored, _ = frozen_input_from_record(record)
    assert serialize_agent_higher_timeframe_evidence(restored) == serialize_agent_higher_timeframe_evidence(htf)
    assert restored['additional'][0]['frame'].bars[0].seq == 1


def test_changing_only_daily_price_or_indicator_changes_persisted_market_identity():
    frame, htf = contexts()
    daily = htf['additional'][0]['frame']
    first = saved(frame, htf)
    for changed in (
        replace(daily, bars=(replace(daily.bars[0], high=daily.bars[0].high+1), *daily.bars[1:])),
        replace(daily, indicators=replace(daily.indicators, ema20=(42.0, *daily.indicators.ema20[1:]))),
    ):
        other = {**htf, 'additional': [{**htf['additional'][0], 'frame': changed}]}
        assert market_hash(saved(frame, other)) != market_hash(first)


def test_versioned_volume_metadata_and_warm_indicators_survive_record_json_roundtrip():
    frame, htf = contexts()
    metadata = {**frame.data_metadata, 'volume_context_version': 'volume_context_v2',
        'volume_identity': {'provider':'binance_usdm','venue':'BINANCE','resolved_symbol':frame.symbol},
        'volume_scope':'single_venue_perp','volume_limitations':[], 'market_session':'continuous_crypto',
        'seasonality_group_scheme':'weekday_then_day_type_v2',
        'seasonality_history_target_start_ts_open':123, 'analysis_as_of_ms':1800000000000}
    frame = replace(frame, data_metadata=metadata,
                    indicators=IndicatorBundle(ema20=tuple(123.0 for _ in frame.bars),
                                               atr14=tuple(7.0 for _ in frame.bars)))
    record = saved(frame, htf)
    restored, _, catalog = frozen_input_from_record(record)
    assert restored.data_metadata == metadata
    assert restored.indicators == frame.indicators
    assert validate_frozen_vpa_catalog(restored, catalog) == catalog


def test_missing_available_daily_storage_is_explicitly_unreplayable_not_half_a_snapshot():
    frame, htf = contexts()
    record = saved(frame, htf)
    # The former format retained only summaries for additional frames.
    record.htf_context = {**record.htf_context, 'additional': [dict(
        status='available', timeframe='1d', current_timeframe='1h', metadata={})]}
    with pytest.raises(ValueError, match='HTF|htf|frozen|record'):
        frozen_input_from_record(record)


def test_capture_time_and_execution_fee_refresh_do_not_create_new_market_samples():
    frame, htf = contexts()
    frame = replace(frame, data_metadata={**frame.data_metadata,'volume_context_version':'volume_context_v2'})
    first = saved(frame, htf)
    second_frame = replace(frame, snapshot_ts_local_ms=frame.snapshot_ts_local_ms+999,
        data_metadata={**frame.data_metadata,'analysis_as_of_ms':frame.snapshot_ts_local_ms+999})
    assert market_hash(saved(second_frame, htf)) == market_hash(first)


def test_unversioned_single_frame_record_keeps_legacy_shape_and_replay():
    frame, _ = contexts()
    record = saved(frame)
    assert 'record_market_v1' not in record.snapshot_context
    before = copy.deepcopy(dump_record(record))
    _, htf, catalog = frozen_input_from_record(record)
    assert htf is None and catalog == record.vpa_catalog
    assert dump_record(record) == before


@pytest.mark.parametrize('backend', [False, True])
def test_frozen_research_input_and_new_record_use_the_same_complete_market_identity(backend):
    from pa_agent.config.settings import Settings
    from pa_agent.experiments.pa_vpa_aabb import freeze_experiment_input
    frame, htf = contexts()
    record = saved(frame, htf)
    if backend:
        from pa_agent.experiments.backend_aabb import freeze_backend_experiment_input
        frozen = freeze_backend_experiment_input(frame, htf,
            direct_backend={'provider':'deepseek','model':'deepseek-reasoner'},
            codex_backend={'runtime':'codex','model':'gpt-6-luna','reasoning':'high'},
            shared_settings={'vpa_mode':'shadow','higher_timeframe_enabled':True},
            contract_fingerprint='c'*64, analysis_fingerprint='a'*64,
            vpa_catalog=record.vpa_catalog)
    else:
        frozen = freeze_experiment_input(frame, htf, Settings(), analysis_fingerprint='a'*64)
    assert frozen.market_snapshot_hash == market_hash(record)


def test_versioned_primary_storage_cannot_fall_back_to_recomputed_indicators():
    frame, htf = contexts()
    record = saved(frame, htf)
    record.htf_context.pop('record_market_v1')
    with pytest.raises(ValueError, match='frozen|record'):
        frozen_input_from_record(record)
