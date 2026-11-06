from __future__ import annotations

import importlib.util
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from pa_agent.ai.vpa_measurements import compute_vpa_measurements, vpa_snapshot_hash
from pa_agent.data import market_context
from pa_agent.data.base import IndicatorBundle, KlineBar, KlineFrame
from pa_agent.data.binance_usdm import BinanceUsdmSource
from pa_agent.data.contracts import ResolvedInstrumentIdentity
from pa_agent.data.volume_context import build_seasonality_metadata, snapshot_fetch_count
from tests.unit.test_binance_usdm_source import _Http, _Response

VERSION = "volume_context_v2"
HOUR = 3_600_000


def identity(symbol="BTCUSDT", **kwargs):
    return ResolvedInstrumentIdentity(
        provider="binance_usdm", requested_symbol=symbol, resolved_symbol=symbol,
        venue="BINANCE", instrument_type="perpetual", volume_kind="real",
        volume_quality="exchange", **kwargs,
    )


def bar(at, volume=100.0, **kwargs):
    return KlineBar(1, at, 100.0, 102.0, 99.0, 101.0, volume,
                    volume_state="zero_observed" if volume == 0 else "observed", **kwargs)


def frame(metadata, at):
    return KlineFrame("BTCUSDT", "1h", tuple(bar(at-i*HOUR, 200.0) for i in range(4)),
                      IndicatorBundle((100.0,)*4, (2.0,)*4), 1, metadata)


def test_forward_backfill_covers_eight_weeks_before_analysis_and_off_stays_small():
    assert snapshot_fetch_count(100, timeframe="15m", indicator_warmup_bars=50,
                                vpa_enabled=False, context_version=VERSION) == 155
    assert snapshot_fetch_count(100, timeframe="15m", indicator_warmup_bars=50,
                                vpa_enabled=True, context_version=VERSION) >= 5481
    assert snapshot_fetch_count(100, timeframe="1h", indicator_warmup_bars=50,
                                vpa_enabled=True, context_version=VERSION) >= 1449


class PagedHttp(_Http):
    def __init__(self, *, repeat=False):
        super().__init__()
        self.repeat = repeat
        self.first = 1_700_000_000_000
        self.rows = [[self.first+i*HOUR, "100", "102", "99", "101", "0" if i == 0 else "10",
                      self.first+(i+1)*HOUR-1, "1000", 1, "5", "500", "0"]
                     for i in range(3101)]

    def get(self, url, *, params=None, timeout):
        if url.endswith("/time"):
            self.calls.append(("/fapi/v1/time", params, timeout))
            return _Response({"serverTime": self.first+3100*HOUR+100})
        if url.endswith("/klines"):
            self.calls.append(("/fapi/v1/klines", dict(params), timeout))
            end = self.rows[-1][0] if self.repeat else params.get("endTime", self.rows[-1][0])
            return _Response([r for r in self.rows if r[0] <= end][-params["limit"]:])
        return super().get(url, params=params, timeout=timeout)


def test_binance_large_request_pages_without_duplicates_using_one_close_boundary():
    http = PagedHttp()
    source = BinanceUsdmSource(http=http)
    source.connect()
    source.subscribe("XAUUSDT", "1h")
    bars = source.latest_snapshot(3101)
    assert len(bars) == len({b.ts_open for b in bars}) == 3101
    assert [b.seq for b in bars] == list(range(1, 3102))
    assert bars[0].closed is False and all(b.closed for b in bars[1:])
    assert bars[-1].volume == 0 and bars[-1].volume_state == "observed"
    requests = [p for path, p, _ in http.calls if path.endswith("/klines")]
    assert [p["limit"] for p in requests] == [1500, 1500, 101]
    assert requests[0] == {"symbol": "XAUUSDT", "interval": "1h", "limit": 1500}
    assert requests[1]["endTime"] == http.rows[1601][0]-1
    assert len([c for c in http.calls if c[0].endswith("/time")]) == 1


def test_binance_pagination_fails_when_provider_ignores_end_time():
    from pa_agent.data.base import DataSourceTransientError
    source = BinanceUsdmSource(http=PagedHttp(repeat=True))
    source.connect()
    source.subscribe("XAUUSDT", "1h")
    with pytest.raises(DataSourceTransientError, match="progress|boundary"):
        source.latest_snapshot(3101)


def test_versioned_history_rejects_overlap_forming_and_duplicate_slots():
    cutoff = int(datetime(2026, 11, 2, 12, tzinfo=UTC).timestamp()*1000)
    good = bar(cutoff-HOUR, 0)
    metadata = build_seasonality_metadata(
        [good, good, bar(cutoff, 999), bar(cutoff-HOUR//2, 999),
         bar(cutoff-2*HOUR, 999, closed=False), bar(cutoff-57*24*HOUR, 999)],
        timeframe="1h", timezone_basis="UTC", oldest_analysis_ts_open=cutoff,
        context_version=VERSION, identity=identity(),
    )
    assert metadata["seasonality_history_bars"] == 1
    assert metadata["seasonality_samples"] == {
        "workday|Monday|11:00": [0.0], "workday|11:00": [0.0],
    }
    assert metadata["volume_context_version"] == VERSION


def test_versioned_weekend_fallback_never_uses_workday_or_all_day_volume():
    saturday = int(datetime(2026, 11, 7, 12, tzinfo=UTC).timestamp()*1000)
    metadata = {
        "volume_context_version": VERSION, "volume_identity": identity().to_dict(),
        "volume_kind": "real", "timezone_basis": "UTC",
        "seasonality_slot_scheme": "local_clock_exact", "seasonality_history_is_causal": True,
        "seasonality_history_end_ts_open": saturday-7*24*HOUR,
        "seasonality_samples": {"workday|12:00": [100.0]*20, "12:00": [100.0]*20},
    }
    measured = compute_vpa_measurements(frame(metadata, saturday))
    assert measured["recent_bars"][0]["seasonality_relative_volume"] is None
    metadata["seasonality_samples"]["weekend|12:00"] = [50.0]*8
    measured = compute_vpa_measurements(frame(metadata, saturday))
    assert measured["recent_bars"][0]["seasonality_relative_volume"] == 4.0
    assert measured["seasonality_context"]["fallback_level"] == "day_type_slot"


def test_new_volume_scope_changes_identity_but_legacy_metadata_is_ignored():
    at = 1_800_000_000_000
    original = frame({"volume_kind": "real"}, at)
    decorated = replace(original, data_metadata={**original.data_metadata, "volume_scope": "foo"})
    assert vpa_snapshot_hash(decorated) == vpa_snapshot_hash(original)
    one = replace(decorated, data_metadata={**decorated.data_metadata,
                                          "volume_context_version": VERSION})
    two = replace(one, data_metadata={**one.data_metadata, "volume_scope": "single_venue_perp"})
    assert vpa_snapshot_hash(one) != vpa_snapshot_hash(two)


def test_volume_scope_and_gold_session_are_facts_with_dst_and_unknown_preserved():
    assert hasattr(market_context, "volume_metadata_for_snapshot")
    gold = identity("XAUUSDT")
    at = int(datetime(2026, 11, 6, 22, tzinfo=UTC).timestamp()*1000)
    result = market_context.volume_metadata_for_snapshot(gold, at)
    assert result["volume_scope"] == "single_venue_perp"
    assert result["volume_limitations"] == ["underlying_market_not_represented"]
    assert result["market_session"] == "weekend"
    result = market_context.volume_metadata_for_snapshot(identity(), at)
    assert result["market_session"] == "continuous_crypto"
    assert result["volume_limitations"] == []


def test_cache_survives_restart_binds_identity_and_replays_only_known_revisions(tmp_path):
    assert importlib.util.find_spec("pa_agent.data.volume_history") is not None
    from pa_agent.data.volume_history import VolumeHistoryStore
    path = tmp_path / "volume.sqlite3"
    ident = identity()
    at = 1_800_000_000_000
    cache = VolumeHistoryStore(path)
    cache.append(ident, "1h", [bar(at, 0), bar(at+HOUR, 5, closed=False)], observed_at_ms=at+2*HOUR)
    cache.append(ident, "1h", [bar(at, 80)], observed_at_ms=at+3*HOUR)
    restarted = VolumeHistoryStore(path)
    old = restarted.load(ident, "1h", before_ts_open=at+HOUR, as_of_ms=at+2*HOUR)
    new = restarted.load(ident, "1h", before_ts_open=at+HOUR, as_of_ms=at+4*HOUR)
    assert [b.volume for b in old] == [0]
    assert [b.volume for b in new] == [80]
    assert restarted.load(identity("ETHUSDT"), "1h", before_ts_open=at+HOUR,
                          as_of_ms=at+4*HOUR) == []
    assert restarted.load(ident, "15m", before_ts_open=at+HOUR, as_of_ms=at+4*HOUR) == []
    revisions = restarted.revisions(ident, "1h", at)
    assert [r["observed_at_ms"] for r in revisions] == [at+2*HOUR, at+3*HOUR]
    assert revisions[0]["payload_digest"] != revisions[1]["payload_digest"]


def test_zero_slot_is_observed_in_a_complete_multi_bar_expected_volume():
    at = int(datetime(2026, 11, 2, 12, tzinfo=UTC).timestamp()*1000)
    metadata = {
        "volume_context_version": VERSION, "volume_identity": identity().to_dict(),
        "volume_kind": "real", "timezone_basis": "UTC",
        "seasonality_slot_scheme": "local_clock_exact", "seasonality_history_is_causal": True,
        "seasonality_history_end_ts_open": at-7*24*HOUR,
        "seasonality_samples": {"workday|12:00": [0.0]*8, "workday|11:00": [100.0]*8,
                                 "workday|10:00": [0.0]*8, "workday|09:00": [0.0]*8},
    }
    measured = compute_vpa_measurements(frame(metadata, at), pa_window_sizes=(2,))
    assert measured["seasonality_context"]["seasonality_available"] is False
    window = measured["measurement_slices"][0]["facts"]
    assert window["current_seasonality_complete"] is True
    assert window["current_seasonality_covered_bar_count"] == 2
    assert window["current_seasonality_expected_volume"] == 100.0
    assert window["current_seasonality_adjusted_volume_ratio"] == 4.0
    assert window["prior_seasonality_complete"] is True
    assert window["prior_seasonality_expected_volume"] == 0.0
    assert window["prior_seasonality_adjusted_volume_ratio"] is None


def test_cache_repeated_snapshot_does_not_expand_history_and_conflicts_are_atomic(tmp_path):
    from pa_agent.data.volume_history import VolumeHistoryStore
    store = VolumeHistoryStore(tmp_path / "cache.sqlite3")
    at = 1_800_000_000_000
    ident = identity()
    store.append(ident, "1h", [bar(at)], observed_at_ms=at+HOUR)
    store.append(ident, "1h", [replace(bar(at), seq=7)], observed_at_ms=at+2*HOUR)
    assert len(store.revisions(ident, "1h", at)) == 1
    with pytest.raises(ValueError, match="Conflicting"):
        store.append(ident, "1h", [bar(at-HOUR), bar(at, 800)], observed_at_ms=at+HOUR)
    assert store.revisions(ident, "1h", at-HOUR) == []
    assert store.load(replace(ident, venue="OTHER"), "1h", before_ts_open=at+HOUR,
                      as_of_ms=at+2*HOUR) == []


@pytest.mark.parametrize("utc,expected", [
    ("2026-10-09T20:00:00", "workday"),
    ("2026-10-09T21:00:00", "weekend"),
    ("2026-10-11T22:00:00", "workday"),
    ("2026-11-06T21:00:00", "workday"),
    ("2026-11-06T22:00:00", "weekend"),
    ("2026-09-01T22:00:00", "unknown"),
])
def test_gold_slots_use_each_historical_reference_session(utc, expected):
    assert hasattr(market_context, "volume_day_type")
    at = int(datetime.fromisoformat(utc).replace(tzinfo=UTC).timestamp()*1000)
    assert market_context.volume_day_type(at, timezone_basis="UTC",
                                          identity=identity("XAUUSDT")) == expected


def test_cache_backfill_does_not_claim_history_was_known_before_observation(tmp_path):
    from pa_agent.data.volume_history import VolumeHistoryStore
    store = VolumeHistoryStore(tmp_path / "cache.sqlite3")
    cutoff = 1_800_000_000_000
    at = cutoff-56*24*HOUR
    store.append(identity(), "1h", [bar(at), bar(at-HOUR)], observed_at_ms=cutoff)
    assert store.load(identity(), "1h", before_ts_open=cutoff, as_of_ms=cutoff-1) == []
    assert [b.ts_open for b in store.load(identity(), "1h", before_ts_open=cutoff,
                                         as_of_ms=cutoff)] == [at]


def test_legacy_hash_remains_byte_compatible_without_new_marker():
    original = frame({"volume_kind": "real"}, 1_800_000_000_000)
    assert vpa_snapshot_hash(original) == "ed635bf56d6cd87359d875442838f25694226a2c8688e1b21da5a3202715f2af"


def test_headless_restart_reuses_full_persistent_history_and_only_fetches_recent_bars(tmp_path):
    from tests.unit.test_headless_monitor import _settings, _monitor, _BinanceSource

    class Source(_BinanceSource):
        def __init__(self):
            super().__init__()
            self.requests = []
            self.raw = [replace(self.raw[0], ts_open=1_800_000_000_000-i*HOUR,
                                seq=i+1, volume_state='observed') for i in range(1500)]

        def latest_snapshot(self, count):
            self.requests.append(count)
            return self.raw[:count]

    def settings():
        value = _settings()
        value.monitoring.assets = [value.monitoring.assets[0].model_copy(update={
            'source':'binance_usdm', 'exchange':'BINANCE', 'symbol':'XAUUSDT'})]
        value.prompt.vpa_mode = 'shadow'
        value.prompt.vpa_enabled = True
        value.general.volume_context_version = VERSION
        return value

    first = Source()
    monitor, *_ = _monitor(tmp_path, settings=settings(), source=first)
    try:
        assert monitor.poll_once().accepted == 1
        assert first.requests[0] > 1300
    finally:
        monitor.shutdown()
    second = Source()
    restarted, *_ = _monitor(tmp_path, settings=settings(), source=second)
    try:
        assert restarted.poll_once().accepted == 1
        assert second.requests == [75]
        data = restarted._states[0].prepared_task.payload.frame.data_metadata
        assert data['seasonality_history_bars'] >= 1340
        assert data['volume_scope'] == 'single_venue_perp'
    finally:
        restarted.shutdown()


def test_new_scope_reaches_measurement_provenance_without_mislabeling_real_volume():
    at = int(datetime(2026, 11, 6, 22, tzinfo=UTC).timestamp()*1000)
    metadata = {**market_context.volume_metadata_for_snapshot(identity("XAUUSDT"), at),
                "volume_kind": "real", "volume_quality": "exchange"}
    measured = compute_vpa_measurements(replace(frame(metadata, at), symbol="XAUUSDT"))
    assert measured["provenance"]["volume_scope"] == "single_venue_perp"
    assert measured["provenance"]["volume_kind"] == "real"
    assert measured["recent_bars"][0]["time_context"]["market_session"] == "weekend"
    assert measured["recent_bars"][1]["time_context"]["market_session"] == "regular_weekly_hours"
