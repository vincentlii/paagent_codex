from decimal import Decimal as D
import json
import sqlite3

import pytest

from pa_agent.operations.forward_report import read_forward_report, probability_summary
from tests.unit.test_independent_demo import runtime as runtime, plan


def test_public_formal_and_counterfactual_statistics_are_separate_and_bounded():
    from pa_agent.operations.forward_report import public_forward_summary
    summary=dict(episode_count=2,known_count=1,missing_count=1,censored_count=0,
        known_net_r_mean=.5,itt_net_r_mean=None,itt_ci_95=None,fee_r={'count':1,'mean':.1},secret='private')
    public=public_forward_summary(dict(status='available',formal_groups=[dict(cohort_id='a',symbol='BTC',
        summary=summary,episodes=[{'private':'raw'}],probability=probability_summary([]))],
        counterfactual_statistics=[dict(cohort_id='a',symbol='BTC',assumption_version='v',summary=summary)]))
    assert public['formal_groups'][0]['summary']['itt_net_r_mean'] is None
    assert 'episodes' not in public['formal_groups'][0]
    assert 'secret' not in public['formal_groups'][0]['summary']
    assert public['counterfactual_statistics'][0]['assumption_version']=='v'


def test_formal_wait_is_visible_without_any_execution_ledger(tmp_path):
    p=plan()
    analysis,monitoring=indices(tmp_path,p)
    with sqlite3.connect(analysis) as db:
        db.execute("UPDATE analysis_runs SET order_type='不下单'")
    report=read_forward_report(tmp_path/'absent-execution.db',analysis,monitoring)
    assert report['formal_groups'][0]['model_wait_count']==1
    assert report['formal_groups'][0]['summary']['known_net_r_mean']==0
    assert report['actual_status']=='unavailable'
    assert not (tmp_path/'absent-execution.db').exists()


def test_registered_report_uses_frozen_policy_and_requires_full_scope(tmp_path):
    import pa_agent.operations.forward_freeze as api
    from pa_agent.monitoring.forward_slots import ForwardSlotStore
    from pa_agent.operations.forward_report import public_forward_summary
    from tests.unit.test_forward_freeze import definition, profile, task

    p = profile(symbols=('BTCUSDT',))
    anchor = task(p=p)
    analysis, monitoring = indices(tmp_path, plan())
    registry = api.ForwardFreezeStore(tmp_path/'freeze.db')
    frozen = definition(api, [anchor], profile=p)
    registry.register(frozen)
    start = frozen['recorded_at_ms']
    registry.start(frozen['freeze_id'], at_ms=start)
    hour = 3_600_000
    first = (start//hour+1)*hour
    ForwardSlotStore(monitoring).set_active(asset_key=anchor.asset_key,cohort_id=anchor.cohort_id,
        source=anchor.source,venue=anchor.venue,symbol=anchor.symbol,timeframe=anchor.timeframe,at_ms=first-hour-1)
    with sqlite3.connect(analysis) as db, sqlite3.connect(monitoring) as jobs:
        db.execute('DELETE FROM analysis_runs')
        jobs.execute('DELETE FROM monitoring_jobs')
        jobs.execute('ALTER TABLE monitoring_jobs ADD COLUMN completed_at_ms INT')
        for n in range(-1,10):
            close = first+n*hour
            key = f'wait-{n}'
            db.execute('INSERT INTO analysis_runs VALUES (?,?,?,?,?,?,?,?,?)',
                (key,60,anchor.source,anchor.venue,anchor.symbol,'1h','perpetual','不下单',close-hour))
            jobs.execute('INSERT INTO monitoring_jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (key,key,anchor.cohort_id,anchor.snapshot_hash,anchor.source,anchor.venue,anchor.symbol,'1h',
                 anchor.asset_key,'accepted','completed','completed',1,close+10,close+20))

    def report(now, hours):
        raw = read_forward_report(tmp_path/'no-execution.db',analysis,monitoring,freeze_db=registry.path,
            now_ms=now,lookback_hours=hours,bootstrap_samples=2)
        public = public_forward_summary(raw)
        groups = public['formal_groups']
        counterfactual = next(g for g in public['counterfactual_statistics'] if g.get('freeze_id')==frozen['freeze_id'])
        formal = next(g for g in groups if g['freeze_id']==frozen['freeze_id'])
        assert counterfactual['summary']==formal['summary']
        assert counterfactual['assumption_version']=='bounded_entry_ohlc_family_v1'
        assert all(g['summary']['itt_ci_95'] is None for g in groups if g['freeze_id'] is None)
        return next(g['summary'] for g in groups if g['freeze_id']==frozen['freeze_id'])

    now = first+9*hour+20
    full = report(now,24)
    assert full['known_count']==full['bootstrap']['cluster_count']==10
    assert full['itt_ci_95']==[0,0] and full['bootstrap']['samples']==1000
    assert full['bootstrap']['status']=='available'
    assert full['bootstrap']['freeze_id']==frozen['freeze_id']
    assert report(now,5)['bootstrap']['status']=='partial_frozen_window_coverage'
    assert report(now-1,24)['itt_ci_95'] is None


def indices(tmp_path, p):
    analysis, monitoring = tmp_path/'analysis.sqlite3', tmp_path/'monitoring.sqlite3'
    with sqlite3.connect(analysis) as db:
        db.execute('CREATE TABLE analysis_runs (run_id TEXT,estimated_win_rate REAL,source_provider TEXT,'
            'venue TEXT,symbol TEXT,timeframe TEXT,instrument_type TEXT)')
        db.execute('INSERT INTO analysis_runs VALUES (?,?,?,?,?,?,?)',
            (p.run_id,60,'binance_usdm','BINANCE','BTCUSDT','1h','perpetual'))
        db.execute('ALTER TABLE analysis_runs ADD COLUMN order_type TEXT')
        db.execute('ALTER TABLE analysis_runs ADD COLUMN snapshot_latest_ts_open INT')
        db.execute('UPDATE analysis_runs SET order_type=?,snapshot_latest_ts_open=?', ('限价单',p.source_bar_ms))
        db.execute('CREATE TABLE counterfactual_outcomes (run_id TEXT,assumption_version TEXT,status TEXT,outcome TEXT)')
        db.execute('INSERT INTO counterfactual_outcomes VALUES (?,?,?,?)',
                   (p.run_id,'closed_ohlc_tp1_v1','completed','loss'))
    with sqlite3.connect(monitoring) as db:
        db.execute('CREATE TABLE monitoring_jobs (task_id TEXT,run_id TEXT,cohort_id TEXT,snapshot_hash TEXT,'
                   'source TEXT,venue TEXT,symbol TEXT,timeframe TEXT,asset_key TEXT,submission_status TEXT,'
                   'completion_status TEXT,analysis_status TEXT,analysis_success INT,task_created_at_ms INT)')
        db.execute('INSERT INTO monitoring_jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (p.task_id,p.run_id,'cohort',p.market_digest,'binance_usdm','BINANCE','BTCUSDT','1h',
             'BTC1h','accepted','completed','completed',1,p.generated_at_ms))
    return analysis, monitoring


def test_freeze_review_uses_only_identity_bound_causal_receipt(runtime, tmp_path):
    from types import SimpleNamespace

    from pa_agent.execution.market_comparison import compare_quote_pair
    from pa_agent.operations.forward_observations import ForwardObservationStore
    from pa_agent.operations.forward_report import public_forward_summary

    worker, exchange, _, spool = runtime
    intent = plan()
    frozen_at = intent.generated_at_ms - 1
    source_close = intent.source_bar_ms + 3_600_000
    bar = SimpleNamespace(ts_open=intent.source_bar_ms, closed=True, close='50000')
    task = SimpleNamespace(task_id=intent.task_id, snapshot_hash=intent.market_digest,
        cohort_id='cohort', source='binance_usdm', venue='BINANCE', timeframe='1h',
        symbol='BTCUSDT', created_at_ms=source_close, payload=SimpleNamespace(frame=SimpleNamespace(bars=[bar])))
    pair = compare_quote_pair(dict(symbol=task.symbol, time=frozen_at-3, bidPrice='50001', askPrice='50003'),
        dict(instId=intent.inst_id, ts=str(frozen_at-1), bidPx='50004', askPx='50006'),
        source_symbol=task.symbol, target_inst_id=intent.inst_id, observed_at_ms=frozen_at,
        source_received_at_ms=frozen_at-2, target_received_at_ms=frozen_at)
    facts = ForwardObservationStore(tmp_path/'facts.db')
    facts.append_snapshot_quote(task, pair, frozen_at_ms=frozen_at)
    facts.append_snapshot_quote(task, pair, frozen_at_ms=frozen_at+1)
    facts.append_pair('cohort', pair|dict(observed_at_ms=frozen_at+5))
    spool.publish(intent)
    worker.tick()
    analysis, monitoring = indices(tmp_path, intent)

    def review_at(now):
        report = read_forward_report(worker.paths.state_db, analysis, monitoring,
            observations_db=facts.path, now_ms=now)
        return public_forward_summary(report)['reviews'][0]['basis_near_snapshot']

    frozen = review_at(exchange.now)
    assert frozen['frozen_at_ms'] == frozen_at
    assert frozen['source_received_at_ms'] == frozen_at-2
    assert frozen['target_received_at_ms'] == frozen_at
    assert frozen['source_close_to_target_mid_bps'] == '1.0000'
    assert frozen['synchronous_basis_bps'] != frozen['source_close_to_target_mid_bps']
    assert 'snapshot_hash' not in frozen and 'task_id' not in frozen
    assert review_at(frozen_at-1) is None
    with sqlite3.connect(facts.path) as db:
        db.execute("UPDATE forward_frozen_quotes_v1 SET body=json_set(body,'$.pair.target_received_at_ms',?)",
                   (frozen_at+1,))
    assert review_at(exchange.now) is None
    with sqlite3.connect(facts.path) as db:
        db.execute("UPDATE forward_frozen_quotes_v1 SET body=json_set(body,'$.pair.target_received_at_ms',?)",
                   (frozen_at,))
        db.execute("UPDATE forward_frozen_quotes_v1 SET body=json_set(body,'$.snapshot_hash','other')")
    assert review_at(exchange.now) is None


def test_basis_touch_groups_join_bound_plan_prices_to_closed_paths(runtime, tmp_path):
    from types import SimpleNamespace

    from pa_agent.execution.market_comparison import compare_quote_pair
    from pa_agent.operations.forward_observations import ForwardObservationStore
    from pa_agent.operations.forward_report import public_forward_summary

    worker, _, _, spool = runtime
    intent = plan()
    frozen_at = intent.generated_at_ms - 1
    hour = 3_600_000
    source_close = intent.source_bar_ms + hour
    task = SimpleNamespace(task_id=intent.task_id, snapshot_hash=intent.market_digest,
        cohort_id='cohort', source='binance_usdm', venue='BINANCE', timeframe='1h',
        symbol='BTCUSDT', created_at_ms=source_close, payload=SimpleNamespace(frame=SimpleNamespace(
            bars=[SimpleNamespace(ts_open=intent.source_bar_ms, closed=True, close='50000')])))
    facts = ForwardObservationStore(tmp_path/'facts.db')
    pair = compare_quote_pair(dict(symbol=task.symbol, time=frozen_at-2, bidPrice='49999', askPrice='50001'),
        dict(instId=intent.inst_id, ts=str(frozen_at-1), bidPx='50049', askPx='50051'),
        source_symbol=task.symbol, target_inst_id=intent.inst_id, observed_at_ms=frozen_at,
        source_received_at_ms=frozen_at-1, target_received_at_ms=frozen_at)
    facts.append_snapshot_quote(task, pair, frozen_at_ms=frozen_at)
    facts.append_pair('cohort', pair|dict(protocol='dual_book_comparison_v1',
        observed_at_ms=intent.generated_at_ms, synchronous_basis_bps='99'))
    closed = source_close + 2*hour
    bar = dict(ts_open=closed-hour, duration_ms=hour, closed=True, observed_at_ms=closed+1,
        open=50000, high=50700, low=49500, close=50200)
    facts.append_source_bars(symbol=task.symbol, venue=task.venue, bars=[bar])
    facts.append_path(dict(execution_venue='OKX_DEMO', inst_id=intent.inst_id, verified=True),
        [bar|dict(open=51000, high=52300, low=50500, close=52000)])
    spool.publish(intent)
    worker.tick()
    analysis, monitoring = indices(tmp_path, intent)

    def groups(now_ms):
        report = read_forward_report(worker.paths.state_db, analysis, monitoring,
            now_ms=now_ms, observations_db=facts.path)
        public = public_forward_summary(report)
        return {g['quote_anchor']:g for g in public['basis_touch_groups']}

    report = groups(closed+1)
    assert set(report) == {'snapshot_freeze','entry_client_submission'}
    freeze = report['snapshot_freeze']
    submit = report['entry_client_submission']
    assert (freeze['cohort_id'],freeze['source_symbol'],freeze['target_inst_id']) == (
        'cohort',task.symbol,intent.inst_id)
    assert freeze['quote_known_count'] == submit['quote_known_count'] == 1
    for anchor in (freeze,submit):
        levels = {r['level']:r for r in anchor['levels']}
        assert levels['entry']['path_status'] == 'source_only_seen'
        assert levels['tp1']['path_status'] == 'target_only_seen'
        assert levels['stop']['path_status'] == 'unresolved'
        assert levels['entry']['p50_bps'] == 10
        assert levels['entry']['paired_hours'] == 1 and levels['entry']['pending_hours'] == 1
        assert levels['entry']['partial_boundary_hours'] == 1
    before_known = groups(closed)['snapshot_freeze']['levels']
    assert all(r['path_status'] == 'unresolved' and r['unknown_hours'] == 1 for r in before_known)


def test_actual_closed_fills_net_r_and_raw_prior_are_separate_from_counterfactual(runtime, tmp_path):
    w, ex, store, spool = runtime
    p = plan()
    spool.publish(p)
    w.tick()
    ex.fill(store, p)
    w.tick()
    entry = next(l for l in store.legs(p.content_digest) if l['leg']=='entry')
    oco = next(l for l in store.legs(p.content_digest) if l['leg']=='oco')
    ex.algos[oco['client_id']]['actualSide'] = 'tp'
    ex.trigger(store, p)
    fills = [dict(instId=p.inst_id, ordId=json.loads(entry['response'])['ordId'],tradeId='1',
        side='buy',fillSz='1',fillPx='50000',fee='-.1',feeCcy='USDT',fillTime=str(ex.now+1)),
        dict(instId=p.inst_id,ordId='exit-'+oco['client_id'],tradeId='2',side='sell',fillSz='1',
             fillPx='52000',fee='-.1',feeCcy='USDT',fillTime=str(ex.now+2))]
    snapshot = ex.snapshot
    ex.snapshot = lambda **kw: snapshot(**kw).model_copy(update={'fills': tuple(fills)})
    w.tick()
    ex.now += 3
    w.tick()
    assert store.row(p.content_digest)['trade_state'] == 'closed'
    analysis, monitor = indices(tmp_path, p)
    paths = (w.paths.state_db, analysis, monitor)
    before = [x.read_bytes() for x in paths]
    report = read_forward_report(w.paths.state_db, analysis, monitor,now_ms=ex.now)
    assert report['status'] == 'available'
    group = report['actual_groups'][0]
    actual = group['plans'][0]
    assert D(actual['net_r']) == D('1.98') and D(actual['fees']) == D('-.2')
    assert actual['tp_first_label'] == 1 and actual['mae_r'] is None
    assert group['probability']['brier_score'] == .16000000000000003
    assert report['counterfactual_groups'][0]['outcome'] == 'loss'
    assert 'account_key' not in json.dumps(report)
    assert before == [x.read_bytes() for x in paths]
    assert actual['outcome_known_at_ms'] >= ex.now
    formal = report['formal_groups'][0]
    assert formal['summary']['known_net_r_mean'] == 1.98
    assert formal['summary']['itt_net_r_mean'] is None  # No registered eligibility window.
    assert formal['probability']['bins'][0]['ci_upper'] == 1
    assert formal['probability']['ece'] == .4
    with store.connect() as db:
        db.execute("DELETE FROM events WHERE kind='exchange_fill_observed_v1'")
    legacy = read_forward_report(w.paths.state_db, analysis, monitor,now_ms=ex.now)['actual_groups'][0]['plans'][0]
    assert legacy['outcome_known_at_ms'] is None and legacy['tp_first_label'] is None


def test_unknown_fee_or_open_plan_is_not_a_calibration_loss(runtime, tmp_path):
    w, ex, store, spool = runtime
    p = plan()
    spool.publish(p)
    w.tick()
    analysis, monitor = indices(tmp_path, p)
    report = read_forward_report(w.paths.state_db, analysis, monitor)
    group = report['actual_groups'][0]
    assert group['known_closed_count'] == 0
    assert group['probability']['sample_count'] == 0
    assert group['plans'][0]['net_r'] is None


@pytest.mark.parametrize('exit_kind,fee_known,side', [('sl', True, 'buy'), ('sl', False, 'buy'),
    ('tp', True, 'buy'), ('sl', True, 'sell')])
def test_realized_costs_use_reconciled_fills_and_classified_market_stop(runtime, tmp_path, exit_kind, fee_known, side):
    from pa_agent.ai.execution_price_policy import ExecutionPricePolicy
    from pa_agent.operations.forward_report import public_forward_summary
    from tests.unit.test_mixed_demo_exits import mixed_plan, setup_mixed

    w, ex, store, spool = setup_mixed(runtime)
    stop, tp1 = ('49000','52000') if side=='buy' else ('51000','48000')
    adjustment = ExecutionPricePolicy(inst_id='BTC-USDT-SWAP', tick_size='.1').adjustment(
        dict(order_type='限价单',order_direction='做多' if side=='buy' else '做空',entry_price='50000',
             stop_loss_price=stop,take_profit_price=tp1)) if fee_known else None
    p = mixed_plan(side=side,stop=stop,tp1=tp1,price_adjustment=adjustment)
    if side=='sell':
        original_snapshot = ex.snapshot
        def sell_snapshot(**kw):
            value = original_snapshot(**kw)
            return value.model_copy(update={'quotes': {p.inst_id: {'askPx':'49901','bidPx':'49900','ts':str(ex.now)}}})
        ex.snapshot = sell_snapshot
    spool.publish(p)
    w.tick()
    ex.fill(store, p)
    w.tick()
    legs = {leg['leg']: leg for leg in store.legs(p.content_digest)}
    oco = legs['oco']['client_id']
    oid = 'exit-' + oco
    ex.algos[oco]['actualSide'] = exit_kind
    ex.trigger(store, p)
    ex.position = '0'
    exit_side = 'sell' if side=='buy' else 'buy'
    ex.orders[oid].update(side=exit_side, reduceOnly='true', sz='1',
        ordType='market' if exit_kind == 'sl' else 'limit', px=str(p.tp1))
    at = ex.now
    entry_id = json.loads(legs['entry']['response'])['ordId']
    def fill(order_id, trade_id, side, px, *, fee='-.1'):
        return dict(instId=p.inst_id,ordId=order_id,tradeId=trade_id,side=side,fillSz='1',
                    fillPx=px,fee=fee,feeCcy='USDT',fillTime=str(at))

    exit_px = ('48980' if side=='buy' else '50980') if exit_kind=='sl' else tp1
    fills = (fill(entry_id,'1',side,'50000'),fill(oid,'2',exit_side,exit_px,fee='-.1' if fee_known else ''))
    snap = ex.snapshot
    ex.snapshot = lambda **kw: snap(**kw).model_copy(update={'fills': fills})
    ex.now += 1
    w.tick()
    assert store.row(p.content_digest)['trade_state'] == 'closed'
    analysis, monitor = indices(tmp_path, p)

    def report(now):
        return read_forward_report(w.paths.state_db, analysis, monitor, now_ms=now)

    raw = report(ex.now)
    group = raw['actual_groups'][0]
    actual = group['plans'][0]
    gross_r = (D('-1.02') if side=='buy' else D('-.98')) if exit_kind=='sl' else D('2')
    assert D(actual['gross_r']) == gross_r
    assert D(actual['gross_pnl_usdt']) == gross_r*10
    assert actual['funding_usdt'] is None
    assert (actual['net_r'] is not None) == fee_known
    if fee_known:
        assert D(actual['net_r']) == gross_r-D('.02')
    if exit_kind == 'sl':
        deviation = actual['market_stop_deviation']
        assert D(deviation['fill_avg_price']) == D(exit_px)
        assert D(deviation['planned_stop_price']) == p.stop
        adverse = D('20') if side=='buy' else D('-20')
        assert D(deviation['adverse_price_delta']) == adverse
        assert D(deviation['adverse_r']) == adverse/1000
        if adjustment:
            assert D(deviation['adverse_ticks']) == adverse*10
        else:
            assert deviation['adverse_ticks'] is None
    else:
        assert actual['market_stop_deviation'] is None
    public = public_forward_summary(raw)
    assert public['reviews'][0]['gross_r'] == actual['gross_r']
    assert public['reviews'][0]['market_stop_deviation'] == actual['market_stop_deviation']
    assert public['actual_groups'][0]['gross_r']['known_count'] == 1
    assert public['actual_groups'][0]['fee_r']['known_count'] == int(fee_known)
    assert public['actual_groups'][0]['market_stop_adverse_r']['known_count'] == int(exit_kind=='sl')
    early = report(at)['actual_groups'][0]['plans'][0]
    assert early['gross_r'] is None and early['market_stop_deviation'] is None
    if exit_kind=='sl':
        store.record_observation(p.content_digest,'exit_trigger_classification_v1',
            dict(inst_id=p.inst_id,order_id=oid,parent_client_id=oco,actual_side='tp'),observed_at_ms=ex.now+1)
        assert report(ex.now)['actual_groups'][0]['plans'][0]['market_stop_deviation'] == deviation
        conflicting = report(ex.now+1)['actual_groups'][0]['plans'][0]
        assert conflicting['gross_r'] == actual['gross_r']
        assert conflicting['market_stop_deviation'] is None and conflicting['tp_first_label'] is None
    with store.connect() as db:
        db.execute("DELETE FROM events WHERE kind='exit_trigger_classification_v1'")
    unclassified = report(ex.now)['actual_groups'][0]['plans'][0]
    assert unclassified['gross_r'] == actual['gross_r']
    assert unclassified['market_stop_deviation'] is None


def test_prior_100_enters_final_bin_and_missing_data_stays_unknown(tmp_path):
    summary = probability_summary([(100, 1), (60, 0)])
    assert summary['sample_count'] == 2 and summary['bins'][-1]['upper_percent'] == 100
    assert probability_summary([])['brier_score'] is None
    report = read_forward_report(tmp_path/'missing-exec', tmp_path/'missing-analysis', tmp_path/'missing-monitor')
    assert report['status'] == 'unavailable'
    assert list(tmp_path.iterdir()) == []


def test_public_summary_is_idempotent_bounded_and_strips_private_plan_fields():
    from pa_agent.operations.forward_report import public_forward_summary
    raw = dict(status='available', protocol='pa_vpa_forward_report_v1', secret='PRIVATE',
        actual_groups=[dict(symbol='BTC',cohort_id='a',plan_count=1,known_closed_count=0,
            plans=[{'account_key':'PRIVATE'}], probability=dict(sample_count=0,brier_score=None,secret='PRIVATE'))],
        coverage=dict(groups=[dict(asset_key='BTC',cohort_id='a',observed_source_closes=2,
            successful_source_closes=1,success_coverage=.5)]))
    public = public_forward_summary(raw)
    assert public_forward_summary(public) == public
    assert public['coverage_groups'][0]['below_observed_coverage_target'] is True
    assert 'PRIVATE' not in json.dumps(public)
    assert public_forward_summary({'actual_groups':123,'coverage':'bad'})['actual_groups'] == []


def test_public_reliability_bins_are_visible_without_private_plan_payloads():
    from pa_agent.operations.forward_report import public_forward_summary
    raw=dict(status='available',actual_groups=[dict(symbol='BTC', probability=dict(sample_count=1,
        brier_score=.16,ece=.4,bins=[dict(count=1,lower_percent=60,upper_percent=70,
            mean_prior=.6,observed_tp_first_rate=1,ci_lower=.025,ci_upper=1,
            sample_sufficient=False,private='PRIVATE')]))])
    public=public_forward_summary(raw)
    assert public['actual_groups'][0]['probability']['bins'][0]['ci_lower']==.025
    assert public['actual_groups'][0]['probability']['ece']==.4
    assert 'PRIVATE' not in json.dumps(public)


def test_requestless_rejection_is_zero_only_with_a_pinned_consistent_own_ledger(runtime,tmp_path):
    w, ex, store, spool = runtime
    p=plan()
    w.reconcile()
    store.register_intent(p)
    store.update(p.content_digest,trade_state='rejected',reason='tick_mismatch')
    analysis,monitor=indices(tmp_path,p)
    report=read_forward_report(w.paths.state_db,analysis,monitor)
    actual=report['actual_groups'][0]['plans'][0]
    assert actual['zero_entry_confirmed'] is True
    assert report['formal_groups'][0]['summary']['status_counts']=={'entry_not_filled':1}


def test_preaccept_expiry_keeps_a_review_after_spool_cleanup(runtime,tmp_path):
    from pa_agent.execution.demo_contracts import digest
    from pa_agent.execution.demo_spool import atomic_json
    w,ex,store,spool=runtime
    p=plan()
    marker=spool.paths.intents/'dispatch'/(digest([p.cutover_id,p.task_id])+'.json')
    atomic_json(marker,p.model_dump(mode='json'))
    spool.publish(p)
    ex.now=p.fresh_until_ms+1
    w.tick()
    assert store.row(p.content_digest) is None
    spool.collect_acknowledged(before_ms=ex.now+1)
    analysis,monitor=indices(tmp_path,p)
    report=read_forward_report(w.paths.state_db,analysis,monitor,spool_paths=spool.paths,now_ms=ex.now)
    actual=report['reviews'][0]
    assert actual['state']=='rejected' and actual['reason']=='decision_expired'
    assert actual['zero_entry_confirmed'] is True
    assert actual['zero_entry_known_at_ms'] == ex.now
    assert report['formal_groups'][0]['summary']['status_counts']=={'entry_not_filled':1}



def test_public_funnel_uses_bound_canonical_terminal_without_execution_ledger(tmp_path):
    from pa_agent.operations.forward_report import public_forward_summary

    p = plan()
    analysis, monitoring = indices(tmp_path, p)
    with sqlite3.connect(analysis) as db:
        db.execute("ALTER TABLE analysis_runs ADD COLUMN review_context_json TEXT")
        db.execute("UPDATE analysis_runs SET order_type='不下单', review_context_json=?, snapshot_latest_ts_open=?", (
            json.dumps({"decision_review": {"terminal": {"node_id": "14"}, "reasoning": "private-text"}}),
            (p.source_bar_ms // 3_600_000) * 3_600_000,
        ))
    report = read_forward_report(tmp_path / "absent.db", analysis, monitoring, now_ms=p.generated_at_ms + 3_600_000)
    public = public_forward_summary(report)
    [group] = public["decision_funnel_groups"]
    assert group["buckets"]["stage2_policy_prohibition_wait"] == 1
    assert group["policy_prohibition_nodes"] == {"14": 1}
    assert "private-text" not in json.dumps(public)
    assert public_forward_summary(public)["decision_funnel_groups"] == public["decision_funnel_groups"]
