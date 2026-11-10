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


def test_formal_episode_dependency_extends_past_entry_expiry_to_owned_exit():
    tasks = jobs()
    hour = 3_600_000
    close = tasks[0]['source_open']+hour
    analyses = {'0':{'order_type':'限价单'}, '1':{'order_type':'不下单'}, '2':{'order_type':'不下单'}}
    plans = [dict(task_id='0', cohort_id='cohort', net_r='1.5', expires_at_ms=close+hour,
        review={'exit_time_ms':close+2*hour+1})]
    expected = [dict(asset_key=tasks[0]['asset_key'],cohort_id='cohort',
        expected_source_open_ms=[task['source_open'] for task in tasks])]
    group = build_episode_groups(tasks, analyses, plans, expected_groups=expected)[0]
    assert group['summary']['episode_count']==3 and group['summary']['itt_net_r_mean']==.5
    assert group['summary']['bootstrap']['cluster_count']==1
    assert group['summary']['itt_ci_95'] is None
    assert group['episodes'][0]['dependency_end_ms']==close+2*hour+1
    assert len({row['dependency_block_id'] for row in group['episodes']})==1
    assert all(s['summary']['bootstrap']['cluster_count']==1 for s in group['strata'])


def test_shared_close_joins_registered_assets_and_half_open_boundary_stays_separate():
    from pa_agent.operations.forward_dependencies import assign_dependency_blocks

    rows = [dict(episode_id=name,asset_key=asset,source_close_ms=close,dependency_end_ms=end)
        for name,asset,close,end in [('btc1','BTC',10,20),('xau1','XAU',10,25),('xau2','XAU',20,26),
                                      ('btc2','BTC',20,20),('btc3','BTC',22,22),('xau3','XAU',26,26)]]
    assign_dependency_blocks(reversed(rows))
    blocks = {r['episode_id']:r['dependency_block_id'] for r in rows}
    assert {blocks[key] for key in ('btc1','xau1','xau2','btc2')}=={'btc1'}
    assert blocks['btc3']=='btc3' and blocks['xau3']=='xau3'
    assert rows[0]['dependency_block_end_ms']==26


def test_formal_cross_asset_blocks_require_same_registered_scope():
    from pa_agent.operations.forward_dependencies import statistics_policy

    btc = jobs()[0]
    close = btc['source_open']+3_600_000
    btc['completed_at_ms'] = close+1
    xau = dict(btc, task_id='xau',symbol='XAUUSDT',asset_key='BINANCE|XAU|1h')
    tasks = [btc,xau]
    expected = [dict(asset_key=t['asset_key'],cohort_id=t['cohort_id'],
                     expected_source_open_ms=[t['source_open']]) for t in tasks]
    window = dict(freeze_id='same-window',started_at_ms=close-1,ended_at_ms=None,
        statistics_policy=statistics_policy(),statistics_asset_scopes=[(t['asset_key'],t['cohort_id']) for t in tasks])
    analyses = {t['task_id']:{'order_type':'不下单'} for t in tasks}
    groups = build_episode_groups(tasks,analyses,[],expected_groups=expected,dependency_windows=[window],
        coverage_start_ms=close-1,now_ms=close+1)
    assert len({g['episodes'][0]['dependency_block_id'] for g in groups})==1
    assert all(g['summary']['bootstrap']['status']=='insufficient_blocks' for g in groups)
    groups = build_episode_groups(tasks,analyses,[],expected_groups=expected,now_ms=close+1)
    assert len({g['episodes'][0]['dependency_block_id'] for g in groups})==2
    assert all(g['summary']['bootstrap']['status']=='no_preregistered_window' for g in groups)
