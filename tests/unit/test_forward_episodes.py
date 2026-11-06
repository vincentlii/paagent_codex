from pa_agent.operations.forward_episodes import build_episode_groups


def jobs():
    return [dict(task_id=str(i), asset_key='BINANCE|BTC|1h', source='binance_usdm',
        venue='BINANCE', symbol='BTCUSDT', timeframe='1h', cohort_id='cohort',
        source_open=1800000000000+i*3600000, submission_status='accepted',
        analysis_success=1, task_created_at_ms=1800000000000+i*3600000)
        for i in range(3)]


def test_no_trade_unfilled_and_closed_are_formal_episodes_with_explicit_zero_only():
    tasks = jobs()
    analyses = {str(i): {'order_type': '不下单' if i==0 else '限价单',
        'stage1_cycle_position':'trading_range','stage1_direction':'neutral',
        'stage1_gate_result':'proceed'} for i in range(3)}
    plans = [dict(task_id='1',cohort_id='cohort',zero_entry_confirmed=True,net_r=None,
                  requested=True,filled_quantity='0',raw_prior=60,tp_first_label=None),
             dict(task_id='2',cohort_id='cohort',zero_entry_confirmed=False,net_r='1.5',
                  requested=True,filled_quantity='1',fee_r='.2',raw_prior=60,tp_first_label=1)]
    expected = [dict(asset_key=tasks[0]['asset_key'],cohort_id='cohort',
                     expected_source_open_ms=[t['source_open'] for t in tasks])]
    group = build_episode_groups(tasks, analyses, plans, expected_groups=expected, bootstrap_samples=100)[0]
    assert group['summary']['episode_count']==3
    assert group['summary']['itt_net_r_mean']==.5
    assert group['candidate_count']==2 and group['execution_request_count']==2
    assert group['probability']['sample_count']==1
    assert group['summary']['fee_r']['mean']==.2/3
    assert group['strata'][0]['cycle_position']=='trading_range'


def test_open_or_failed_hour_is_not_silently_zero_in_formal_itt():
    tasks = jobs()
    tasks[2]['analysis_success']=0
    analyses={'0':{'order_type':'不下单'},'1':{'order_type':'限价单'}}
    group=build_episode_groups(tasks, analyses, [], bootstrap_samples=100)[0]
    assert group['summary']['itt_net_r_mean'] is None
    assert group['summary']['missing_count']==2
    assert group['summary']['known_count']==1


def test_same_close_revision_cannot_wash_first_accepted_failure_or_inflate_samples():
    tasks=jobs()[:1]
    tasks[0]['analysis_success']=0
    tasks.append(dict(tasks[0],task_id='revision',analysis_success=1,
                      task_created_at_ms=tasks[0]['task_created_at_ms']+1))
    group=build_episode_groups(tasks, {'revision':{'order_type':'不下单'}}, [], bootstrap_samples=100)[0]
    assert group['summary']['episode_count']==1 and group['summary']['missing_count']==1
    assert group['snapshot_revision_count']==1
