from decimal import Decimal as D

import pytest

from pa_agent.ai.stop_entry_policy import StopLimitEntryPolicy
from tests.unit.test_independent_demo import runtime as runtime


@pytest.mark.parametrize('side,expected', [('buy', '100.05'), ('sell', '99.95')])
def test_cap_combines_bps_risk_and_strict_tick(side, expected):
    policy = StopLimitEntryPolicy()
    stop = D('90') if side == 'buy' else D('110')
    assert policy.limit_price(D('100'), stop, side, D('.01')) == D(expected)
    # Risk is the tighter cap here; sub-tick tolerance cannot be rounded outward.
    stop = D('99.7') if side == 'buy' else D('100.3')
    assert policy.limit_price(D('100'), stop, side, D('.1')) == D('100')


@pytest.mark.parametrize('changes', [{'max_bps': True}, {'max_risk_fraction': 'NaN'},
                                    {'max_bps': 0}, {'max_risk_fraction': 2}])
def test_invalid_tolerance_rejected(changes):
    with pytest.raises(ValueError):
        StopLimitEntryPolicy(**changes)


def test_invalid_trigger_geometry_rejected():
    with pytest.raises(ValueError, match='stop_entry_geometry'):
        StopLimitEntryPolicy().limit_price(D('100'), D('110'), 'buy', D('.01'))


def test_stop_limit_cap_is_independent_of_callers_decimal_precision():
    from decimal import localcontext

    with localcontext() as arithmetic:
        arithmetic.prec=3
        assert StopLimitEntryPolicy().limit_price(D('100'),D('99'),'buy',D('.01'))==D('100.05')


def trigger_plan(*, mixed=False, **changes):
    from tests.unit.test_demo_plans import intent
    from tests.unit.test_limit_demo_exits import limit_context
    from pa_agent.ai.execution_price_policy import ExecutionPricePolicy
    policy = StopLimitEntryPolicy()
    attached = changes.pop('attached', False)
    context = limit_context(exit_order_type='stop_market_tp_limit' if mixed or attached else None,
                            protection_binding='entry_attached' if attached else None,
                            commission_gate='net_rr_v1', min_net_rr='1', stop_entry_policy=policy)
    prices = dict(order_type='突破单', order_direction='做多', entry_price=50200,
                  stop_loss_price=49000, take_profit_price=53000, take_profit_price_2=None)
    adjustment = ExecutionPricePolicy(inst_id='BTC-USDT-SWAP', tick_size='.1',
        protocol_version='execution_price_grid_v2').adjustment(prices)
    return intent(schema_version='okx_demo_intent_v3', disposition='trigger', entry='50200',
        stop='49000', tp1='53000', entry_limit_price='50225.1', price_adjustment=adjustment,
        trade_execution_context=context, demo_execution_policy=dict(notional_usdt='500',
            limit_validity_hours=3, min_net_rr='1', stop_entry_policy=policy), **changes)


def setup_trigger(runtime):
    from tests.unit.test_limit_demo_exits import setup_limit
    worker, exchange, store, spool = setup_limit(runtime)
    worker.config = worker.config.model_copy(update={'trigger_accepted_symbols': ('BTC-USDT-SWAP',)})
    original_snapshot = exchange.snapshot
    def snapshot(**kw):
        value = original_snapshot(**kw)
        return value.model_copy(update={'quotes': {key: row | {'last': '50000'}
            for key, row in value.quotes.items()}})
    exchange.snapshot = snapshot

    def place(request):
        exchange.calls.append(('trigger', request))
        exchange.algos[request.client_id] = dict(instId=request.inst_id, algoId='parent',
            algoClOrdId=request.client_id, ordType='trigger', side=request.side, posSide='net',
            tdMode='isolated', triggerPx=str(request.trigger_price), ordPx=str(request.px),
            triggerPxType='last', sz=str(request.sz), state='live')
        return {'algoId': 'parent'}

    def cancel_algo(inst_id, algo_id=None, *, client_id=None):
        exchange.calls.append(('cancel_parent', algo_id or client_id))
        for row in exchange.algos.values():
            if (row.get('algoId') == algo_id or row.get('algoClOrdId') == client_id) and row['state'] == 'live':
                row['state'] = 'canceled'
        return {'algoId': algo_id or 'parent'}

    original_cancel = exchange.cancel_order
    def cancel_order(inst_id, client_id=None, *, order_id=None):
        return original_cancel(inst_id, order_id or client_id)

    exchange.place_trigger = place
    exchange.cancel_algo = cancel_algo
    exchange.cancel_order = cancel_order
    return worker, exchange, store, spool


def trigger_child(exchange, store, p, *, quantity='0', state='live'):
    import json
    request = json.loads(store.row(p.content_digest)['request'])
    parent = exchange.algos[request['client_id']]
    parent.update(state='effective', child_order_ids='["entry-child"]')
    exchange.orders['entry-child'] = dict(instId=p.inst_id, ordId='entry-child', clOrdId='',
        side='buy', ordType='limit', tdMode='isolated', posSide='net', px=request['px'],
        sz=request['sz'], accFillSz=quantity, state=state)
    exchange.position = quantity
    return exchange.orders['entry-child']


def test_trigger_http_and_worst_price_sizing():
    import json
    import httpx
    from tests.unit.test_demo_plans import bind
    from tests.unit.test_okx_demo_client import client
    p = trigger_plan()
    request = bind(p)
    assert request.trigger_price == p.entry and request.px == p.entry_limit_price
    assert request.notional <= 500 and request.sz == D('.99')
    calls = []
    c = client(lambda req: (calls.append((req.url.path, json.loads(req.content)))
                or httpx.Response(200, json={'code': '0', 'data': [{'algoId': '1'}]})))
    try:
        c.place_trigger(request)
        path, payload = calls[0]
        assert path == '/api/v5/trade/order-algo'
        assert payload['orderPx'] == str(request.px) and payload['triggerPx'] == str(p.entry)
        assert payload['triggerPxType'] == 'last' and payload['algoClOrdId'] == request.client_id
        assert 'clOrdId' not in payload and 'px' not in payload
    finally:
        c.close()


def test_effective_parent_is_not_fill_and_child_is_not_an_exit(runtime):
    w, ex, store, spool = setup_trigger(runtime)
    p = trigger_plan()
    spool.publish(p)
    w.tick()
    w.tick()
    request = next(c[1] for c in ex.calls if c[0] == 'trigger')
    ex.algos[request.client_id]['state'] = 'effective'
    assert w.tick()['reason'] == 'entry_observation_unknown'
    assert store.plan_exposure(p.content_digest).entered == 0
    trigger_child(ex, store, p, quantity='.4', state='partially_filled')
    w.tick()
    assert store.plan_exposure(p.content_digest).entered == D('.4')
    assert store.plan_exposure(p.content_digest).exited == 0
    assert store.triggered_orders(p.content_digest) == []
    assert any(c[0] == 'oco' and c[1]['quantity'] == D('.4') for c in ex.calls)
    assert any(c[0] == 'cancel_parent' for c in ex.calls)
    assert any(c[0] == 'cancel' for c in ex.calls)
    assert len([c for c in ex.calls if c[0] == 'trigger']) == 1


def test_trigger_requires_separate_capability_acceptance(runtime):
    w, ex, store, spool = setup_trigger(runtime)
    w.config = w.config.model_copy(update={'trigger_accepted_symbols': ()})
    p = trigger_plan()
    spool.publish(p)
    w.tick()
    assert store.row(p.content_digest)['reason'] == 'trigger_entry_not_live_accepted'
    assert not any(c[0] == 'trigger' for c in ex.calls)


@pytest.mark.parametrize('attached', [False, True])
@pytest.mark.parametrize('accepted', [False, True])
def test_mixed_trigger_uses_only_its_verified_combination(runtime, attached, accepted):
    from tests.unit.test_mixed_demo_exits import mixed_acceptance

    w, ex, store, spool = setup_trigger(runtime)
    # A limit receipt for the same protection form cannot authorize a trigger.
    combination = mixed_acceptance('trigger' if accepted else 'limit', attached=attached)
    w.config = w.config.model_copy(update={'mixed_exit_acceptances': (combination,),
        'trigger_accepted_symbols': () if accepted else ('BTC-USDT-SWAP',)})
    p = trigger_plan(mixed=True, attached=attached)
    spool.publish(p)
    w.tick()
    assert any(c[0] == 'trigger' for c in ex.calls) is accepted
    if not accepted:
        assert not store.legs(p.content_digest)
        assert store.row(p.content_digest)['reason'] == 'mixed_exit_not_live_accepted'


@pytest.mark.parametrize('fail_code,visible', [('51008', '51008'), ('50004', None)])
def test_trigger_parent_failure_preserves_exchange_code_after_ack(runtime, fail_code, visible):
    import json

    w, ex, store, spool = setup_trigger(runtime)
    p = trigger_plan()
    spool.publish(p)
    w.tick()
    request = next(c[1] for c in ex.calls if c[0] == 'trigger')
    ex.algos[request.client_id].update(state='order_failed', failCode=fail_code)

    result = w.tick()

    entry = next(leg for leg in store.legs(p.content_digest) if leg['leg'] == 'entry')
    assert entry['status'] == 'rejected'
    assert json.loads(entry['response'])['failCode'] == fail_code
    assert result['orders'][0]['entry_rejection_code'] == visible
    assert result['orders'][0]['protection_rejection_code'] is None
    assert store.plan_exposure(p.content_digest).entered == 0
    assert [c[0] for c in ex.calls if c[0] in {'trigger', 'oco', 'emergency'}] == ['trigger']


@pytest.mark.parametrize('mode', ['limit', 'trigger', 'attached_trigger'])
def test_entry_rejection_keeps_own_code_without_attributing_it_to_protection(runtime, mode):
    import json

    from pa_agent.execution.okx_demo import DemoRequestRejected
    from tests.unit.test_independent_demo import plan
    from tests.unit.test_mixed_demo_exits import mixed_acceptance

    w, ex, store, spool = runtime if mode=='limit' else setup_trigger(runtime)
    w.config = w.config.model_copy(update={
        'mixed_exit_acceptances': (mixed_acceptance('trigger', attached=True),),
    })
    p = plan() if mode=='limit' else trigger_plan(attached=mode=='attached_trigger')
    attempts = []

    def reject(request):
        attempts.append(request.client_id)
        raise DemoRequestRejected('51006')

    if mode=='limit':
        ex.place_limit = reject
    else:
        ex.place_trigger = reject
    spool.publish(p)
    w.tick()
    result = w.tick()
    assert len(attempts) == 1
    assert store.row(p.content_digest)['trade_state'] == 'rejected'
    legs = {leg['leg']:leg for leg in store.legs(p.content_digest)}
    entry = json.loads(legs['entry']['response'])
    assert entry['_rejection'] == dict(code='51006',source='submission',observed_at_ms=ex.now)
    order = result['orders'][0]
    assert order['entry_rejection_code'] == '51006'
    assert order['protection_rejection_code'] is None and order['exit_path'] is None
    if mode=='attached_trigger':
        # Previous releases copied the enclosing entry rejection to the unused attachment.
        assert '_rejection' not in json.loads(legs['oco']['response'])
        with store.connect() as db:
            db.execute("UPDATE legs SET response=json_remove(response,'$._rejection') WHERE intent_id=?",
                       (p.content_digest,))
        store.update_leg(legs['oco']['client_id'], 'rejected', {'sCode': '51006'})
        assert w.tick()['orders'][0]['protection_rejection_code'] is None


def test_trigger_rejects_already_crossed_target_quote(runtime):
    w, ex, store, spool = setup_trigger(runtime)
    original = ex.snapshot
    ex.snapshot = lambda **kw: original(**kw).model_copy(update={'quotes': {
        'BTC-USDT-SWAP': {'askPx': '50201', 'bidPx': '50200', 'last': '50201', 'ts': str(ex.now)}}})
    p = trigger_plan()
    spool.publish(p)
    w.tick()
    assert store.row(p.content_digest)['reason'] == 'target_price_already_crossed_trigger'
    assert not any(c[0] == 'trigger' for c in ex.calls)


@pytest.mark.parametrize('last,expected', [('50199', True), ('50201', False), (None, False)])
def test_admission_uses_same_last_price_as_trigger_not_book_touch(runtime, last, expected):
    w, ex, store, spool = setup_trigger(runtime)
    original = ex.snapshot
    def snapshot(**kw):
        quote = {'askPx': '50201', 'bidPx': '50198', 'ts': str(ex.now)}
        if last is not None:
            quote['last'] = last
        return original(**kw).model_copy(update={'quotes': {'BTC-USDT-SWAP': quote}})
    ex.snapshot = snapshot
    p = trigger_plan()
    spool.publish(p)
    w.tick()
    assert any(c[0] == 'trigger' for c in ex.calls) is expected
    if last is None:
        assert w.error == 'target_trigger_price_unavailable'


def test_effective_then_canceled_without_child_never_proves_empty(runtime):
    w, ex, store, spool = setup_trigger(runtime)
    p = trigger_plan()
    spool.publish(p)
    w.tick()
    request = next(c[1] for c in ex.calls if c[0] == 'trigger')
    parent = ex.algos[request.client_id]
    parent['state'] = 'effective'
    w.tick()
    parent['state'] = 'canceled'
    for _ in range(2):
        assert w.tick()['reason'] == 'entry_observation_unknown'
        assert store.row(p.content_digest)['trade_state'] == 'active'


def test_lost_trigger_ack_restart_never_reposts_and_binds_exact_child(runtime):
    from pa_agent.execution.okx_demo import DemoRequestUnknown
    from pa_agent.execution.demo_worker import DemoWorker
    w, ex, store, spool = setup_trigger(runtime)
    place = ex.place_trigger
    def lost(request):
        place(request)
        raise DemoRequestUnknown('entry')
    ex.place_trigger = lost
    p = trigger_plan()
    spool.publish(p)
    w.tick()
    w.close()
    restarted = DemoWorker(w.config, w.paths, ex, store, spool, now_ms=lambda: ex.now)
    try:
        trigger_child(ex, store, p, quantity='.99', state='filled')
        restarted.tick()
        assert store.plan_exposure(p.content_digest).entered == D('.99')
        assert len([c for c in ex.calls if c[0] == 'trigger']) == 1
        assert store.plan_exposure(p.content_digest).exited == 0
    finally:
        restarted.close()


def test_wrong_child_keeps_known_fill_and_never_replaces_entry(runtime):
    w, ex, store, spool = setup_trigger(runtime)
    p = trigger_plan()
    spool.publish(p)
    w.tick()
    child = trigger_child(ex, store, p, quantity='.4', state='partially_filled')
    child['px'] = '60000'
    assert w.tick()['reason'] == 'entry_observation_unknown'
    assert len([c for c in ex.calls if c[0] == 'trigger']) == 1
    assert store.plan_exposure(p.content_digest).entered == 0


def test_trigger_accepts_exchange_child_client_id_after_durable_parent_binding(runtime):
    import json

    from pa_agent.execution.demo_worker import DemoWorker

    w, ex, store, spool = setup_trigger(runtime)
    p = trigger_plan()
    spool.publish(p)
    w.tick()
    child = trigger_child(ex, store, p)
    child['clOrdId'] = '01234567890123456789'
    ex.orders.pop('entry-child')
    assert w.tick()['reason'] == 'entry_observation_unknown'
    ex.orders['entry-child'] = child
    ex.algos.clear()
    child.update(accFillSz='.99', state='filled')
    ex.position = '.99'
    w.close()
    restarted = DemoWorker(w.config, w.paths, ex, store, spool, now_ms=lambda: ex.now)
    try:
        restarted.tick()
        entry = next(l for l in store.legs(p.content_digest) if l['leg'] == 'entry')
        assert entry['status'] == 'filled'
        assert json.loads(entry['response'])['ordId'] == 'entry-child'
        row = store.row(p.content_digest)
        assert row['entry_state'] == 'filled' and D(row['terminal_filled']) == D('.99')
        exposure = store.plan_exposure(p.content_digest)
        assert exposure.entered == exposure.protected == D('.99') and exposure.exited == 0
        assert sum(c[0] == 'trigger' for c in ex.calls) == 1
    finally:
        restarted.close()


@pytest.mark.parametrize('mismatch', ['unverified', 'ordId', 'px', 'clOrdId'])
def test_trigger_rejects_conflicting_generated_child_identity(runtime, mismatch):
    import json

    w, ex, store, spool = setup_trigger(runtime)
    p = trigger_plan()
    spool.publish(p)
    w.tick()
    child = trigger_child(ex, store, p)
    child['clOrdId'] = 'generated'
    entry = next(l for l in store.legs(p.content_digest) if l['leg'] == 'entry')
    if mismatch == 'unverified':
        # The fill fallback can learn an order ID without a parent naming that ID.
        ex.algos[entry['client_id']].pop('child_order_ids')
        store.update_leg(entry['client_id'], 'observation_unknown', {'ordId': 'entry-child'})
    elif mismatch == 'clOrdId':
        w.tick()
        entry = next(l for l in store.legs(p.content_digest) if l['leg'] == 'entry')
        assert json.loads(entry['response'])['clOrdId'] == 'generated'
        child['clOrdId'] = 'conflicting-generated-id'
    else:
        child[mismatch] = '60000' if mismatch == 'px' else 'wrong-order'
    child.update(accFillSz='.99', state='filled')
    ex.position = '.99'

    assert w.tick()['reason'] == 'entry_observation_unknown'
    assert store.plan_exposure(p.content_digest).entered == 0
    assert sum(c[0] == 'trigger' for c in ex.calls) == 1


def test_ttl_cancels_pending_parent_but_waits_for_fresh_empty_reconciliation(runtime):
    w, ex, store, spool = setup_trigger(runtime)
    p = trigger_plan()
    spool.publish(p)
    w.tick()
    ex.now = p.expires_at_ms
    w.tick()
    assert any(c[0] == 'cancel_parent' for c in ex.calls)
    assert store.row(p.content_digest)['trade_state'] == 'active'
    w.tick()
    assert store.row(p.content_digest)['trade_state'] == 'active'
    ex.now += 1
    w.tick()
    assert store.row(p.content_digest)['trade_state'] == 'closed'


@pytest.mark.parametrize('bounded',[False,True])
def test_host_materializes_and_compiles_breakout_without_changing_model_prices(bounded):
    from tests.unit.test_demo_execution_flow import source_record, config, NOW
    from pa_agent.ai.execution_price_policy import ExecutionPricePolicy
    from pa_agent.ai.execution_policy import apply_stage2_execution_policy
    from pa_agent.execution.demo_plans import compile_demo_intent
    from tests.unit.test_limit_demo_exits import limit_context
    from pa_agent.operations.demo_settings import DemoExecutionPolicy
    r, spec = source_record()
    policy = DemoExecutionPolicy(stop_entry_policy=StopLimitEntryPolicy(), min_net_rr='1')
    context = limit_context(stop_entry_policy=policy.stop_entry_policy,
                            commission_gate='net_rr_v1', min_net_rr='1',
                            **({'commission_entry_basis':'worst_stop_limit_v1'} if bounded else {}))
    price_policy = ExecutionPricePolicy(inst_id='BTC-USDT-SWAP', tick_size='.1',
                                       protocol_version='execution_price_grid_v2')
    r.stage2_decision['decision'].update(order_type='突破单', entry_price=50200.01,
        stop_loss_price=49000.09, take_profit_price=53000.09, take_profit_price_2=None,
        estimated_win_rate=60)
    r.role_runtime = dict(execution_price_policy=price_policy.model_dump(mode='json'),
                         trade_execution_context=context.model_dump(mode='json'))
    r.stage2_decision['execution_disposition'] = dict(
        price_adjustment=price_policy.adjustment(r.stage2_decision['decision']),
        trade_execution_context=context.model_dump(mode='json'))
    r.stage2_decision = apply_stage2_execution_policy(r.stage2_decision)
    result = compile_demo_intent(r, spec, task_id='trigger-host', config=config(),
        frozen_execution_epoch='epoch-1', now_ms=NOW, market_snapshot_hash='a' * 64,
        demo_execution_policy=policy)
    assert result.disposition == 'trigger'
    assert result.entry == D('50200.1') and result.stop == D('49000')
    assert result.tp1 == D('53000')
    assert result.entry_limit_price == D('50225.2')
    assert r.stage2_decision['decision']['entry_price'] == 50200.01
    if bounded:
        from pa_agent.execution.demo_plans import bind_demo_limit
        from tests.unit.test_demo_plans import contract
        check = r.stage2_decision['execution_disposition']['checks']['commission_net']
        assert D(check['commission_entry_price'])==result.entry_limit_price
        request = bind_demo_limit(result,contract(),account_key='private-account',available_margin=D('10000'))
        worker_check = result.trade_execution_context.commission_check(dict(entry_price=str(request.px),
            stop_loss_price=str(request.stop),take_profit_price=str(request.tp1),estimated_win_rate=50))
        assert worker_check['net_rr']==check['net_rr']


def test_price_grid_v1_keeps_old_breakout_behavior():
    from pa_agent.ai.execution_price_policy import ExecutionPricePolicy
    with pytest.raises(ValueError, match='order_type_unsupported'):
        ExecutionPricePolicy(inst_id='BTC-USDT-SWAP', tick_size='.1').prices(
            dict(order_type='突破单', order_direction='做多'))


def test_native_protection_is_bound_to_trigger_child_fills_not_parent_ack(runtime):
    import json
    from tests.unit.test_mixed_demo_exits import mixed_acceptance

    w, ex, store, spool = setup_trigger(runtime)
    w.config = w.config.model_copy(update={
        'mixed_exit_acceptances': (mixed_acceptance('trigger', attached=True),),
    })
    p = trigger_plan(attached=True)
    spool.publish(p)
    w.tick()
    request = next(c[1] for c in ex.calls if c[0] == 'trigger')
    assert request.attached_algo_client_id
    assert store.plan_exposure(p.content_digest).reserved_exit == 0
    child = trigger_child(ex, store, p, quantity='.99', state='filled')
    child['clOrdId'] = 'exchange-generated-native-child'
    ex.algos[request.attached_algo_client_id] = dict(instId=p.inst_id, algoId='protection',
        algoClOrdId=request.attached_algo_client_id, state='live', ordType='oco',
        side='sell', posSide='net', sz=str(request.sz), reduceOnly='true',
        slTriggerPx=str(request.stop), slOrdPx='-1', slTriggerPxType='last',
        tpTriggerPx=str(request.tp1), tpOrdPx=str(request.tp1), tpTriggerPxType='last')
    w.tick()
    exposure = store.plan_exposure(p.content_digest)
    assert exposure.entered == exposure.protected == D('.99')
    assert exposure.exited == 0
    assert not any(c[0] == 'oco' for c in ex.calls)
    assert len([l for l in store.legs(p.content_digest) if l['leg'] == 'oco']) == 1
    response = json.loads(next(l['response'] for l in store.legs(p.content_digest) if l['leg']=='entry'))
    assert response['algoId'] == 'parent' and response['ordId'] == 'entry-child'


def test_known_child_is_observed_and_protected_even_when_parent_endpoint_is_down(runtime):
    from pa_agent.execution.okx_demo import DemoUnavailable
    w, ex, store, spool = setup_trigger(runtime)
    p = trigger_plan()
    spool.publish(p)
    w.tick()
    child = trigger_child(ex, store, p)
    w.tick()  # Establish exact child ID durably before the parent read fails.
    original_get = ex.get_algo
    def broken_parent(inst, cid):
        if ex.algos.get(cid, {}).get('ordType') == 'trigger':
            raise DemoUnavailable('parent_temporarily_unavailable')
        return original_get(inst, cid)
    ex.get_algo = broken_parent
    child.update(accFillSz='.4', state='partially_filled')
    ex.position = '.4'
    w.tick()
    exposure = store.plan_exposure(p.content_digest)
    assert exposure.entered == exposure.protected == D('.4')


def test_intent_rejects_conflicting_frozen_net_rr_policies():
    from pa_agent.execution.demo_contracts import DemoIntent
    values = trigger_plan().digest_payload()
    values['demo_execution_policy']['min_net_rr'] = '3'
    with pytest.raises(ValueError, match='frozen_execution_policy_mismatch'):
        DemoIntent.seal(values)
