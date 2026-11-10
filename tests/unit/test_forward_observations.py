from pa_agent.execution.market_comparison import compare_quote_pair

NOW=1_800_000_000_000


def quotes():
    return (dict(symbol='BTCUSDT',bidPrice='99',askPrice='101',time=NOW-200),
        dict(instId='BTC-USDT-SWAP',bidPx='100',askPx='102',ts=str(NOW-100)))


def test_synchronous_comparison_requires_two_real_fresh_quote_times_and_identity():
    source,target=quotes()
    result=compare_quote_pair(source,target,source_symbol='BTCUSDT',target_inst_id='BTC-USDT-SWAP',observed_at_ms=NOW)
    assert result['comparable'] is True
    assert result['synchronous_basis_bps']=='100.00'
    assert result['quote_skew_ms']==100
    for bad,reason in ((target|dict(ts=str(NOW-2000)),'quote_time_skew'),
                       (target|dict(ts=str(NOW+1)),'future_or_stale_quote'),
                       (target|dict(instId='ETH-USDT-SWAP'),'instrument_mismatch')):
        result=compare_quote_pair(source,bad,source_symbol='BTCUSDT',target_inst_id='BTC-USDT-SWAP',observed_at_ms=NOW)
        assert result['comparable'] is False and result['synchronous_basis_bps'] is None
        assert result['reason']==reason


def test_pair_rejects_exchange_time_after_its_own_local_receipt():
    source,target=quotes()
    args=dict(source_symbol='BTCUSDT',target_inst_id='BTC-USDT-SWAP',observed_at_ms=NOW,
        source_received_at_ms=NOW-190,target_received_at_ms=NOW)
    pair=compare_quote_pair(source,target,**args)
    assert pair['comparable'] is True
    assert pair['source_received_at_ms']==NOW-190
    assert pair['target_received_at_ms']==NOW
    pair=compare_quote_pair(source,target,**(args|dict(source_received_at_ms=NOW-210)))
    assert pair['comparable'] is False and pair['reason']=='future_or_stale_quote'
    assert pair['source_price_time_ms']==NOW-200 and pair['source_bid']=='99'


def test_observation_store_keeps_conflicting_closed_paths_and_read_is_non_mutating(tmp_path):
    from pa_agent.operations.forward_observations import ForwardObservationStore
    store=ForwardObservationStore(tmp_path/'facts.db')
    assert store.read_path('BTC-USDT-SWAP')==[]
    assert not store.path.exists()
    identity=dict(execution_venue='OKX_DEMO',inst_id='BTC-USDT-SWAP',verified=True)
    bar=dict(ts_open=NOW,duration_ms=3_600_000,open=100,high=102,low=99,close=101,
        closed=True,observed_at_ms=NOW+3_600_000)
    store.append_path(identity,[bar])
    store.append_path(identity,[bar])
    store.append_path(identity,[bar|dict(high=103,observed_at_ms=NOW+3_600_001)])
    assert len(store.read_path('BTC-USDT-SWAP'))==2
    assert {b['high'] for b in store.read_path('BTC-USDT-SWAP')}=={102,103}
    assert all(b['execution_venue']=='OKX_DEMO' for b in store.read_path('BTC-USDT-SWAP'))


def test_pair_distribution_deduplicates_observation_of_same_quote_events(tmp_path):
    from pa_agent.operations.forward_observations import ForwardObservationStore
    store=ForwardObservationStore(tmp_path/'facts.db')
    source,target=quotes()
    pair=compare_quote_pair(source,target,source_symbol='BTCUSDT',target_inst_id='BTC-USDT-SWAP',observed_at_ms=NOW)
    for timestamp in (NOW,NOW+1):
        store.append_pair('cohort',pair|dict(observed_at_ms=timestamp))
    groups=store.pair_summary()
    assert groups[0]['sample_count']==1
    assert groups[0]['p50_bps']==100
    assert store.pair_summary(now_ms=NOW-1)==[]


def test_closed_path_single_venue_touches_are_facts_not_imagined_fills():
    from pa_agent.execution.market_comparison import compare_level_paths
    def bar(start,high,low):
        return dict(ts_open=start,duration_ms=3_600_000,high=high,low=low,closed=True,observed_at_ms=NOW+3_600_001)
    result=compare_level_paths({'entry':100,'stop':95,'tp1':110},[bar(NOW,102,99)],
        [bar(NOW,103,101)],available_at_ms=NOW,expires_at_ms=NOW+3_600_000,observed_at_ms=NOW+3_600_001)
    assert result['levels']['entry']['source_only']==1
    assert result['levels']['entry']['target_only']==0
    assert result['scope']=='closed_ohlc_level_range_contains_not_order_execution'
    missing=compare_level_paths({'entry':100},[bar(NOW,102,99)],[],available_at_ms=NOW,
        expires_at_ms=NOW+3_600_000,observed_at_ms=NOW+3_600_001)
    assert missing['unknown_hours']==1 and missing['levels']['entry']['source_only_rate'] is None


def test_same_hour_partial_boundaries_are_one_excluded_hour():
    from pa_agent.execution.market_comparison import compare_level_paths

    result = compare_level_paths({'entry':100}, [], [], available_at_ms=NOW+1,
        expires_at_ms=NOW+2, observed_at_ms=NOW+3_600_000)
    assert result['paired_hours'] == result['unknown_hours'] == result['pending_hours'] == 0
    assert result['partial_boundary_hours'] == 1
