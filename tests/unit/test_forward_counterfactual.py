"""Registered OHLC denominators retain failed tasks and versioned outcome paths."""

import json
import sqlite3

import pytest

from pa_agent.operations.forward_counterfactual import counterfactual_policy
from pa_agent.operations.forward_dependencies import statistics_policy
from pa_agent.operations.forward_ledger import counterfactual_groups
from tests.unit.test_trade_execution_context import context


BASE = 1_800_000_000_000
HOUR = 3_600_000


def scenario():
    asset = dict(asset_key='binance_usdm|BINANCE|BTCUSDT|1h',cohort_id='cohort',
                 source='binance_usdm',venue='BINANCE',symbol='BTCUSDT',timeframe='1h')
    tasks = [dict(asset,task_id=str(i),source_open=BASE+i*HOUR,task_created_at_ms=BASE+(i+1)*HOUR+10,
                  submission_status='accepted',analysis_success=1,completed_at_ms=BASE+(i+1)*HOUR+20)
             for i in range(3)]
    window = dict(freeze_id='registered-window',started_at_ms=BASE,ended_at_ms=BASE+3*HOUR,
        statistics_policy=statistics_policy(),counterfactual_policy=counterfactual_policy(),
        statistics_asset_scopes=[(asset['asset_key'],asset['cohort_id'])],statistics_assets=[asset])
    analyses = {'0':dict(run_id='0',order_type='不下单')}
    outcomes = []
    for i,order,version in ((1,'限价单','limit_ohlc_ttl_v1'),(2,'突破单','stop_limit_ohlc_bound_v1')):
        close = BASE+(i+1)*HOUR
        policy = context(inst_id='BTC-USDT-SWAP',source_close_ms=close,expires_at_ms=close+2*HOUR,
            limit_validity_hours=2,frozen_at_ms=close+1,commission_gate='net_rr_v1',min_net_rr='1',
            fee_schedule=dict(inst_id='BTC-USDT-SWAP',maker='-.0002',taker='-.0005',observed_at_ms=close))
        prices = dict(entry_price='100',stop_loss_price='99',take_profit_price='102')
        replay = dict(prices,protocol_version=version,available_at_ms=close+10,expires_at_ms=close+2*HOUR,
                      bar_duration_ms=HOUR)
        accounting = dict(protocol_version='forward_accounting_v1',effective_candidate=prices,
                          trade_execution_context=policy.model_dump(mode='json'),tick_size='.1')
        analyses[str(i)] = dict(run_id=str(i),order_type=order,estimated_win_rate=60,
            review_json=json.dumps(dict(counterfactual_execution=replay,forward_execution=accounting)))
        outcomes.append(dict(run_id=str(i),assumption_version=version,status='completed' if i==1 else 'entry_not_triggered',
            entry_status='filled' if i==1 else 'expired',outcome='win' if i==1 else 'not_applicable',
            entry_bar_ts=close+HOUR if i==1 else None,exit_bar_ts=close+2*HOUR if i==1 else None,
            evaluated_through_ts=close+2*HOUR if i==1 else close+HOUR,updated_at_ms=close+3*HOUR,
            realized_return_r=2 if i==1 else None))
    expected = [dict(asset,expected_source_open_ms=[task['source_open'] for task in tasks])]
    return tasks,analyses,outcomes,window,expected


def report(tasks,analyses,outcomes,window,expected,*,now_ms=BASE+8*HOUR,**changes):
    with sqlite3.connect(':memory:') as db:
        db.execute('CREATE TABLE counterfactual_outcomes (run_id TEXT,assumption_version TEXT,status TEXT,'
            'entry_status TEXT,outcome TEXT,entry_bar_ts INT,exit_bar_ts INT,evaluated_through_ts INT,'
            'updated_at_ms INT,realized_return_r REAL)')
        for row in outcomes:
            db.execute('INSERT INTO counterfactual_outcomes VALUES '
                '(:run_id,:assumption_version,:status,:entry_status,:outcome,:entry_bar_ts,:exit_bar_ts,'
                ':evaluated_through_ts,:updated_at_ms,:realized_return_r)',row)
        return counterfactual_groups(db,tasks,analyses,expected_groups=expected,dependency_windows=[window],
            coverage_start_ms=BASE,now_ms=now_ms,**changes)


def test_registered_mixed_entry_family_has_one_complete_first_accepted_denominator():
    group = report(*scenario())[0]
    assert group['assumption_version']=='bounded_entry_ohlc_family_v1'
    assert group['summary']['episode_count']==group['summary']['known_count']==3
    assert group['summary']['status_counts']=={'no_trade':1,'closed':1,'entry_not_filled':1}
    assert group['summary']['itt_net_r_mean']==pytest.approx(1.899/3)
    assert group['summary']['bootstrap']['cluster_count']==2
    assert group['summary']['itt_ci_95'] is None
    assert group['probability']['sample_count']==1
    assert group['component_versions']==dict(no_order_v1=1,limit_ohlc_ttl_v1=1,stop_limit_ohlc_bound_v1=1)


def test_registered_failed_and_absent_task_stay_in_denominator():
    tasks,analyses,outcomes,window,expected = scenario()
    tasks[1]['analysis_success']=0
    tasks=tasks[:2]
    group = report(tasks,analyses,outcomes,window,expected)[0]
    assert group['summary']['episode_count']==3 and group['summary']['missing_count']==2
    assert group['summary']['known_count']==1
    assert group['summary']['itt_net_r_mean'] is None
    assert group['probability']['sample_count']==0


def test_registered_wrong_version_and_future_observation_are_unknown():
    tasks,analyses,outcomes,window,expected = scenario()
    outcomes[0]['assumption_version']='closed_ohlc_tp1_v1'
    outcomes[1]['updated_at_ms']=BASE+9*HOUR
    group = report(tasks,analyses,outcomes,window,expected)[0]
    assert group['summary']['known_count']==1 and group['summary']['itt_net_r_mean'] is None
    assert group['probability']['sample_count']==0


def test_registered_replay_cannot_decide_entry_before_delivery_or_after_expiry():
    tasks,analyses,outcomes,window,expected = scenario()
    outcomes[0]['entry_bar_ts']=BASE+2*HOUR
    group = report(tasks,analyses,outcomes,window,expected)[0]
    assert group['summary']['known_count']==2
    assert group['probability']['sample_count']==0


def test_later_revision_cannot_replace_failed_first_accepted_registered_outcome():
    tasks,analyses,outcomes,window,expected = scenario()
    revision = dict(tasks[1],task_id='newer',task_created_at_ms=tasks[1]['task_created_at_ms']+1)
    analyses['newer']=analyses['1']
    tasks[1]['analysis_success']=0
    tasks.append(revision)
    group = report(tasks,analyses,outcomes,window,expected,truncated=True)[0]
    assert group['summary']['episode_count']==3 and group['summary']['missing_count']==1
    assert group['summary']['itt_net_r_mean'] is None
    assert group['summary']['bootstrap']['status']=='truncated'


def test_effective_suppression_is_a_confirmed_no_order_despite_raw_candidate():
    tasks,analyses,outcomes,window,expected = scenario()
    frozen = json.loads(analyses['1']['review_json'])
    frozen['forward_execution']['qualification']=dict(status='suppressed',effective_order_type='不下单',
        reason_codes=['commission_net_equation_failed'])
    del frozen['counterfactual_execution']
    analyses['1']['review_json']=json.dumps(frozen)
    group = report(tasks,analyses,outcomes,window,expected)[0]
    assert group['summary']['known_count']==3 and group['summary']['itt_net_r_mean']==0
    assert group['component_versions']==dict(no_order_v1=2,stop_limit_ohlc_bound_v1=1)
    assert group['probability']['sample_count']==0
