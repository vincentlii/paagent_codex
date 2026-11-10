"""Quote/path association is descriptive and keeps its missing denominators."""

from pa_agent.operations.forward_basis import basis_touch_groups


def row(*, symbol='BTCUSDT', inst='BTC-USDT-SWAP', basis=10, source_only=0, target_only=0,
        paired=1, unknown=0, pending=0, protocol='dual_book_comparison_v2', **changes):
    quote = dict(protocol=protocol, comparable=True, synchronous_basis_bps=str(basis))
    levels = {key:dict(source_only=source_only, target_only=target_only, both=0,
                      neither=paired-source_only-target_only) for key in ('entry','stop','tp1')}
    return dict(cohort_id='same-cohort', disposition='limit', intent_protocol='v3',
        prediction_known_by_ms=100, source_identity=dict(provider='binance_usdm', venue='BINANCE',
            instrument_type='perpetual', symbol=symbol), symbol=inst, basis_near_snapshot=quote,
        basis_near_submission=None, cross_venue_touches=dict(
            scope='closed_ohlc_level_range_contains_not_order_execution', paired_hours=paired,
            unknown_hours=unknown, pending_hours=pending, partial_boundary_hours=1, levels=levels)) | changes


def test_plan_weighted_percentiles_and_path_partitions_keep_missing_quote_and_other_product():
    groups = basis_touch_groups([
        row(basis=-10, source_only=1, paired=5),
        row(basis=10, source_only=1),
        row(basis=99, source_only=1, protocol='dual_book_comparison_v1'),
        row(basis=20, source_only=1, target_only=1, paired=2, unknown=1),
        row(basis=30, unknown=1),
        row(basis=40),
        row(basis=50, paired=0),
        row(basis=60, prediction_known_by_ms=101),
        row(basis=70, cohort_id=None),
        row(symbol='XAUUSDT', inst='XAU-USDT-SWAP', target_only=1),
    ], now_ms=100)
    freeze = {g['source_symbol']:g for g in groups if g['quote_anchor']=='snapshot_freeze'}
    assert set(freeze)=={'BTCUSDT','XAUUSDT'}
    btc = freeze['BTCUSDT']
    assert (btc['plan_count'],btc['quote_known_count'],btc['quote_unknown_count'])==(7,6,1)
    entry = {r['path_status']:r for r in btc['levels'] if r['level']=='entry'}
    seen = entry['source_only_seen']
    assert (seen['p05_bps'],seen['p50_bps'],seen['p95_bps'])==(-9,0,9)
    assert (seen['plan_count'],seen['quote_known_count'],seen['paired_hours'])==(3,2,7)
    assert entry['both_one_sided_directions_seen']['unknown_hours']==1
    assert entry['unresolved']['unknown_hours']==1
    assert entry['no_full_hours']['paired_hours']==0
    assert entry['no_one_sided_touch_in_complete_hours']['neither_hours']==1
    assert {r['path_status'] for r in freeze['XAUUSDT']['levels']}=={'target_only_seen'}
    assert all(g['p50_bps'] is None for g in groups if g['quote_anchor']=='entry_client_submission')
