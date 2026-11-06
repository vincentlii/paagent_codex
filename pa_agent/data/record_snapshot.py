"""Versioned record storage for the exact market input, separate from task hashes.

Legacy task serialization is deliberately unchanged. New complete records keep
raw per-frame sequences; citation offsets are applied only by the evidence view.
"""
from __future__ import annotations

import copy
import math

from pa_agent.data.base import IndicatorBundle, KlineBar, KlineFrame
from pa_agent.data.snapshot_bundle import compact_snapshot_context, serialize_frame_bars

RECORD_MARKET_VERSION = 'record_market_v1'


def complete_record_required(frame, htf_context=None):
    return (frame.data_metadata.get('volume_context_version') is not None or
            isinstance(htf_context, dict) and htf_context.get('protocol_version') == 'multi_htf_v1')


def _frame_header(frame, *, include_bars=False):
    result = dict(symbol=frame.symbol, timeframe=frame.timeframe,
                  snapshot_ts_local_ms=frame.snapshot_ts_local_ms,
                  metadata=copy.deepcopy(frame.data_metadata),
                  indicators={name: [float(v) if v is not None and math.isfinite(float(v)) else None
                                     for v in getattr(frame.indicators, name)]
                              for name in ('ema20', 'atr14')})
    if include_bars:
        result['bars'] = serialize_frame_bars(frame)
    return result


def record_snapshot_context(frame, htf_context=None):
    result = compact_snapshot_context(frame)
    if complete_record_required(frame, htf_context):
        result[RECORD_MARKET_VERSION] = _frame_header(frame)
    return result


def record_higher_timeframe_context(context, *, complete=False):
    from pa_agent.ai.higher_timeframe import serialize_higher_timeframe_context
    if not isinstance(context, dict):
        return None
    multi = context.get('protocol_version') == 'multi_htf_v1'
    if not complete and not multi:
        return serialize_higher_timeframe_context(context)
    primary = {key: value for key, value in context.items() if key not in ('additional', 'protocol_version')}
    result = serialize_higher_timeframe_context(primary)
    result['record_storage_version'] = RECORD_MARKET_VERSION
    frame = primary.get('frame')
    if isinstance(frame, KlineFrame):
        result[RECORD_MARKET_VERSION] = _frame_header(frame)
    if multi:
        result['protocol_version'] = 'multi_htf_v1'
        result['additional'] = []
        for item in context.get('additional', []):
            value = record_higher_timeframe_context(item, complete=True)
            if isinstance(item.get('frame'), KlineFrame):
                value[RECORD_MARKET_VERSION] = _frame_header(item['frame'], include_bars=True)
            result['additional'].append(value)
    return result


def restore_record_frame(bars, header, *, symbol, timeframe, snapshot_ms):
    if not isinstance(header, dict) or not isinstance(bars, list) or not bars:
        raise ValueError('record_market_v1 requires complete frozen frame')
    if header.get('symbol') != symbol or header.get('timeframe') != timeframe:
        raise ValueError('record_market_v1 frame identity mismatch')
    indicators = header.get('indicators')
    if not isinstance(indicators, dict) or not isinstance(header.get('metadata'), dict):
        raise ValueError('record_market_v1 missing indicators or metadata')
    values = {}
    for key in ('ema20', 'atr14'):
        raw = indicators.get(key)
        if not isinstance(raw, list) or len(raw) != len(bars):
            raise ValueError('record_market_v1 indicator length mismatch')
        values[key] = tuple(float(value) if value is not None else math.nan for value in raw)
    return KlineFrame(symbol=symbol, timeframe=timeframe,
        bars=tuple(KlineBar(**copy.deepcopy(bar)) for bar in bars),
        indicators=IndicatorBundle(**values),
        snapshot_ts_local_ms=header.get('snapshot_ts_local_ms', snapshot_ms),
        data_metadata=copy.deepcopy(header['metadata']))


def restore_record_higher_timeframes(context, primary_bars, *, symbol, snapshot_ms):
    if not isinstance(context, dict):
        return None
    result = copy.deepcopy(context)
    if result.get('record_storage_version') not in (None, RECORD_MARKET_VERSION):
        raise ValueError('unknown HTF record storage version')
    if result.get('status') == 'available':
        header = result.get(RECORD_MARKET_VERSION)
        if header is None:
            if result.get('record_storage_version') == RECORD_MARKET_VERSION:
                raise ValueError('versioned HTF record lacks frozen frame header')
            from pa_agent.records.replay import frame_from_record_klines
            result['frame'] = frame_from_record_klines(primary_bars,
                symbol=result.get('symbol') or symbol, timeframe=result['timeframe'],
                snapshot_ts_local_ms=snapshot_ms, data_metadata=result.get('metadata') or {})
        else:
            result['frame'] = restore_record_frame(primary_bars, header,
                symbol=result.get('symbol') or symbol, timeframe=result['timeframe'], snapshot_ms=snapshot_ms)
    if result.get('protocol_version') == 'multi_htf_v1':
        values = []
        for item in result.get('additional', []):
            header = item.get(RECORD_MARKET_VERSION) or {}
            if item.get('status') == 'available' and not header.get('bars'):
                raise ValueError('available additional HTF lacks full frozen record frame')
            values.append(restore_record_higher_timeframes(item, header.get('bars') or [],
                                                           symbol=symbol, snapshot_ms=snapshot_ms))
        result['additional'] = values
    return result
