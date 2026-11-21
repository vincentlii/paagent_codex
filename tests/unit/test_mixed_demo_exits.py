"""Mixed exits freeze market SL / limit TP without borrowing legacy acceptance."""

import json
from decimal import Decimal as D

import httpx
import pytest

from pa_agent.execution.demo_contracts import MixedExitAcceptance
from tests.unit.test_okx_demo_client import client
from tests.unit.test_independent_demo import runtime as runtime
from tests.unit.test_limit_demo_exits import limit_context, setup_limit

MODE = "stop_market_tp_limit"


def mixed_acceptance(disposition, *, attached, inst_id="BTC-USDT-SWAP"):
    return MixedExitAcceptance(
        inst_id=inst_id, disposition=disposition,
        protection_binding="entry_attached" if attached else "independent",
    )


def mixed_plan(name="mixed", *, attached=False, **changes):
    from tests.unit.test_independent_demo import plan

    return plan(name, trade_execution_context=limit_context(
        exit_order_type=MODE, protection_binding="entry_attached" if attached else None,
    ).model_dump(mode="json"), demo_execution_policy=dict(
        notional_usdt="500", limit_validity_hours=3), **changes)


def setup_mixed(runtime, *, attached=False):
    from tests.unit.test_native_demo_protection import setup_native

    w, ex, store, spool = setup_native(runtime) if attached else setup_limit(runtime)
    w.config = w.config.model_copy(update={"mixed_exit_acceptances": (mixed_acceptance("limit", attached=attached),),
                                         "attached_accepted_symbols": ()})
    original = ex.fill if attached else ex.place_oco
    if attached:
        def fill(store, p, quantity="1"):
            original(store, p, quantity)
            aid = json.loads(store.row(p.content_digest)["request"])["attached_algo_client_id"]
            ex.algos[aid]["slOrdPx"] = "-1"
        ex.fill = fill
    else:
        def oco(**params):
            result = original(**params)
            if params.get("exit_order_type") == MODE:
                ex.algos[params["client_id"]].update(slOrdPx="-1", tpOrdPx=str(params["tp1"]))
            return result
        ex.place_oco = oco
    return w, ex, store, spool


def test_mixed_oco_http_keeps_limit_tp_and_market_sl():
    calls = []
    c = client(lambda req: (
        calls.append(json.loads(req.content))
        or httpx.Response(200, json={"code": "0", "data": [{"algoId": "1"}]})
    ))
    try:
        c.place_oco(inst_id="BTC-USDT-SWAP", side="sell", stop=D(49000),
                    tp1=D(52000), client_id="mixed", quantity=D(".4"),
                    exit_order_type="stop_market_tp_limit")
        assert calls[0]["slOrdPx"] == "-1"
        assert calls[0]["tpOrdPx"] == "52000"
        assert calls[0]["reduceOnly"] is True
        assert calls[0]["sz"] == "0.4"
    finally:
        c.close()


def test_mixed_attached_http_uses_frozen_request_mode():
    from tests.unit.test_demo_plans import bind
    from tests.unit.test_native_demo_protection import native_plan

    calls = []
    c = client(lambda req: (
        calls.append(json.loads(req.content))
        or httpx.Response(200, json={"code": "0", "data": [{"ordId": "1"}]})
    ))
    from pa_agent.execution.demo_contracts import DemoOrderRequest

    request = DemoOrderRequest.model_validate(bind(native_plan()).model_dump(mode="json")
                                             | {"exit_order_type": MODE})
    try:
        c.place_limit(request)
        attachment = calls[0]["attachAlgoOrds"][0]
        assert attachment["slOrdPx"] == "-1"
        assert attachment["tpOrdPx"] == str(request.tp1)
    finally:
        c.close()


def test_legacy_request_config_bytes_and_new_whitelist_binding():
    from pa_agent.execution.demo_contracts import DemoConfig, DemoOrderRequest
    from pa_agent.execution.demo_dispatch import cutover_fingerprint
    from tests.unit.test_demo_plans import bind

    old = bind()
    assert "exit_order_type" not in old.model_dump(mode="json")
    assert DemoOrderRequest.model_validate_json(old.model_dump_json()).model_dump_json() == old.model_dump_json()
    old_cfg = DemoConfig()
    assert "mixed_exit_accepted_symbols" not in old_cfg.model_dump(mode="json")
    assert "mixed_exit_acceptances" not in old_cfg.model_dump(mode="json")
    accepted = DemoConfig(mixed_exit_accepted_symbols=("BTC-USDT-SWAP",))
    assert cutover_fingerprint(old_cfg) != cutover_fingerprint(accepted)
    with pytest.raises(ValueError):
        DemoConfig(mixed_exit_accepted_symbols=("unsupported",))
    combination = mixed_acceptance("limit", attached=False)
    exact = DemoConfig(mixed_exit_acceptances=(combination,))
    assert DemoConfig.model_validate_json(exact.model_dump_json()) == exact
    assert cutover_fingerprint(exact) != cutover_fingerprint(accepted)
    with pytest.raises(ValueError, match="duplicate_mixed_exit_acceptance"):
        DemoConfig(mixed_exit_acceptances=(combination, combination))
    with pytest.raises(ValueError, match="unsupported_instrument"):
        mixed_acceptance("limit", attached=False, inst_id="unsupported")


@pytest.mark.parametrize("attached", [False, True])
def test_mixed_rejects_legacy_acceptance_before_any_entry(runtime, attached):
    w, ex, store, spool = setup_limit(runtime)
    w.config = w.config.model_copy(update={
        "attached_accepted_symbols": ("BTC-USDT-SWAP",),
        "mixed_exit_accepted_symbols": ("BTC-USDT-SWAP",),
    })
    p = mixed_plan(attached=attached)
    spool.publish(p)
    w.tick()
    assert store.row(p.content_digest)["reason"] == "mixed_exit_not_live_accepted"
    assert not ex.calls


@pytest.mark.parametrize("received", [
    mixed_acceptance("limit", attached=True),
    mixed_acceptance("trigger", attached=False),
    mixed_acceptance("limit", attached=False, inst_id="ETH-USDT-SWAP"),
])
def test_limit_with_independent_mixed_exit_requires_exact_combination(runtime, received):
    w, ex, store, spool = setup_limit(runtime)
    w.config = w.config.model_copy(update={"mixed_exit_acceptances": (received,)})
    p = mixed_plan()
    spool.publish(p)
    w.tick()
    assert store.row(p.content_digest)["reason"] == "mixed_exit_not_live_accepted"
    assert not store.legs(p.content_digest)
    assert not ex.calls


@pytest.mark.parametrize("attached", [False, True])
def test_mixed_ack_is_not_fill_and_request_freezes_mode(runtime, attached):
    w, ex, store, spool = setup_mixed(runtime, attached=attached)
    p = mixed_plan(attached=attached)
    spool.publish(p)
    projection = w.tick()
    row = store.row(p.content_digest)
    assert json.loads(row["request"])["exit_order_type"] == MODE
    assert row["filled"] == "0" and row["trade_state"] == "active"
    assert store.plan_exposure(p.content_digest).remaining == 0
    assert projection["orders"][0]["exit_order_type"] == MODE
    if attached:
        leg = next(l for l in store.legs(p.content_digest) if l["leg"] == "oco")
        assert json.loads(leg["params"])["exit_order_type"] == MODE


def test_store_rejects_unfrozen_or_changed_mixed_request(runtime):
    from tests.unit.test_demo_plans import bind

    _, _, store, _ = runtime
    p = mixed_plan(attached=True)
    store.register_intent(p)
    request = bind(p)
    for mode in (None, "limit", "market"):
        with pytest.raises(ValueError, match="request_exit_mode_mismatch"):
            store.save_prepared(p, request.model_copy(update={"exit_order_type": mode}))


@pytest.mark.parametrize("attached", [False, True])
def test_mixed_partial_unknown_restart_keeps_exact_reserved_budget(runtime, attached):
    from pa_agent.execution.demo_worker import DemoWorker

    w, ex, store, spool = setup_mixed(runtime, attached=attached)
    p = mixed_plan(attached=attached)
    spool.publish(p)
    w.tick()
    ex.fill(store, p, ".4")
    w.tick()
    leg = next(l for l in store.legs(p.content_digest) if l["leg"] == "oco")
    assert store.plan_exposure(p.content_digest).protected == D(".4")
    params = leg["params"]
    algo = ex.algos.pop(leg["client_id"])
    w.tick()
    assert store.plan_exposure(p.content_digest).reserved_exit == D(".4")
    w.close()
    # Removing permission must never disable management of an existing plan.
    cfg = w.config.model_copy(update={"mixed_exit_acceptances": ()})
    restored = DemoWorker(cfg, w.paths, ex, store, spool, now_ms=lambda: ex.now)
    try:
        restored.request_shutdown()
        restored.tick()
        assert not restored.can_handoff()
        assert not any(k == "emergency" for k, _ in ex.calls)
        ex.algos[leg["client_id"]] = algo
        restored.tick()
        assert store.plan_exposure(p.content_digest).protected == D(".4")
        assert next(l for l in store.legs(p.content_digest) if l["leg"] == "oco")["params"] == params
        assert len([k for k, _ in ex.calls if k == "oco"]) == (0 if attached else 1)
    finally:
        restored.close()


@pytest.mark.parametrize("kind,price", [("market", "0"), ("limit", "52000")])
def test_mixed_child_partial_then_fill_is_not_parent_ack(runtime, kind, price):
    w, ex, store, spool = setup_mixed(runtime, attached=True)
    p = mixed_plan(attached=True)
    spool.publish(p)
    w.tick()
    ex.fill(store, p)
    leg = next(l for l in store.legs(p.content_digest) if l["leg"] == "oco")
    ex.algos[leg["client_id"]].update(state="effective", actualSide="sl" if kind == "market" else "tp",
                                      child_order_ids='["mixed-child"]')
    child = dict(instId=p.inst_id, ordId="mixed-child", state="partially_filled",
                 accFillSz=".4", sz="1", side="sell", ordType=kind, px=price, reduceOnly="true")
    ex.orders["mixed-child"] = child
    ex.position = ".6"
    w.request_shutdown()
    w.tick()
    exposure = store.plan_exposure(p.content_digest)
    assert exposure.remaining == exposure.reserved_exit == D(".6")
    assert not w.can_handoff()
    child.update(state="filled", accFillSz="1")
    ex.position = "0"
    w.tick()
    ex.now += 2
    w.tick()
    assert store.row(p.content_digest)["trade_state"] == "closed"
    assert w.can_handoff()
    assert not any(k in {"oco", "emergency"} for k, _ in ex.calls)


@pytest.mark.parametrize("field,value", [("ordType", "limit"), ("reduceOnly", "false"), ("sz", "2")])
def test_mixed_contradictory_stop_child_keeps_budget(runtime, field, value):
    w, ex, store, spool = setup_mixed(runtime, attached=True)
    p = mixed_plan(attached=True)
    spool.publish(p)
    w.tick()
    ex.fill(store, p)
    leg = next(l for l in store.legs(p.content_digest) if l["leg"] == "oco")
    ex.algos[leg["client_id"]].update(state="effective", actualSide="sl", child_order_ids='["bad"]')
    ex.orders["bad"] = dict(instId=p.inst_id, ordId="bad", state="live", accFillSz="0", sz="1",
                             side="sell", ordType="market", px=str(p.stop), reduceOnly="true") | {field: value}
    assert w.tick()["reason"] == "mixed_exit_parameters_mismatch"
    assert store.plan_exposure(p.content_digest).reserved_exit == 1
    assert not any(k in {"oco", "emergency"} for k, _ in ex.calls)


def test_mixed_unknown_market_emergency_restart_only_adds_late_delta(runtime):
    from pa_agent.execution.demo_worker import DemoWorker
    from pa_agent.execution.okx_demo import DemoRequestUnknown

    w, ex, store, spool = setup_mixed(runtime)
    ex.fail_protection = True
    def close(**params):
        ex.calls.append(("emergency", params))
        raise DemoRequestUnknown("emergency")
    ex.close_position = close
    p = mixed_plan()
    spool.publish(p)
    w.tick()
    ex.fill(store, p, ".4")
    w.tick()
    w.close()
    restored = DemoWorker(w.config, w.paths, ex, store, spool, now_ms=lambda: ex.now)
    try:
        for _ in range(2):
            restored.tick()
        ex.fill(store, p, ".6")
        restored.tick()
        calls = [v for k, v in ex.calls if k == "emergency"]
        assert [v["quantity"] for v in calls] == [D(".4"), D(".2")]
        assert all("limit_price" not in v for v in calls)
        assert store.plan_exposure(p.content_digest).reserved_exit == D(".6")
    finally:
        restored.close()


@pytest.mark.parametrize("code", ["51006", "50004"])
def test_mixed_native_numeric_failure_distinguishes_unknown(runtime, code):
    from pa_agent.execution.okx_demo import DemoRequestUnknown

    w, ex, store, spool = setup_mixed(runtime, attached=True)
    p = mixed_plan(attached=True)
    spool.publish(p)
    w.tick()
    ex.fill(store, p, ".4")
    leg = next(l for l in store.legs(p.content_digest) if l["leg"] == "oco")
    ex.algos.clear()
    entry = next(l for l in store.legs(p.content_digest) if l["leg"] == "entry")
    ex.orders[entry["client_id"]].update(state="canceled", attached_algo_status=json.dumps([
        dict(attachAlgoClOrdId=leg["client_id"], failCode=code)]))
    def close(**params):
        ex.calls.append(("emergency", params))
        raise DemoRequestUnknown("emergency")
    ex.close_position = close
    for _ in range(3):
        w.tick()
    calls = [v for k, v in ex.calls if k == "emergency"]
    assert len(calls) == (1 if code == "51006" else 0)
    assert all("limit_price" not in v and v["quantity"] == D(".4") for v in calls)
    assert store.plan_exposure(p.content_digest).reserved_exit == D(".4")


def test_mixed_rejected_market_emergency_is_recorded_without_retry_loop(runtime):
    from pa_agent.execution.okx_demo import DemoRequestRejected

    w, ex, store, spool = setup_mixed(runtime)
    ex.fail_protection = True
    def close(**params):
        ex.calls.append(("emergency", params))
        raise DemoRequestRejected("51008")
    ex.close_position = close
    p = mixed_plan()
    spool.publish(p)
    w.tick()
    ex.fill(store, p)
    for _ in range(3):
        w.tick()
    assert w.error == "mixed_exit_rejected"
    assert len([k for k, _ in ex.calls if k == "emergency"]) == 1
    leg = next(l for l in store.legs(p.content_digest) if l["leg"] == "emergency")
    assert json.loads(leg["response"])["sCode"] == "51008"
    assert json.loads(leg["response"])["_rejection"]["source"] == "submission"
    projection = w.tick()
    order = projection["orders"][0]
    assert order["entry_rejection_code"] is None
    assert order["protection_rejection_code"] == "51000"
    assert order["emergency_rejection_code"] == "51008"
    assert order["exit_path"] == "protection_failure_emergency"
    assert not w.can_handoff()


@pytest.mark.parametrize("field,value", [(None, None), ("ordType", "limit"),
                                         ("reduceOnly", "false"), ("sz", "2")])
def test_mixed_market_emergency_observation_survives_restart(runtime, field, value):
    from pa_agent.execution.demo_worker import DemoWorker

    w, ex, store, spool = setup_mixed(runtime)
    ex.fail_protection = True
    def close(**params):
        ex.calls.append(("emergency", params))
        cid = params["client_id"]
        ex.orders[cid] = dict(instId=params["inst_id"], clOrdId=cid, ordId=cid,
                              state="live", accFillSz="0", sz=str(params["quantity"]),
                              side=params["side"], ordType="market", px="0", reduceOnly="true")
        if field:
            ex.orders[cid][field] = value
        return {"ordId": cid}
    ex.close_position = close
    p = mixed_plan()
    spool.publish(p)
    w.tick()
    ex.fill(store, p)
    w.tick()
    w.close()
    restored = DemoWorker(w.config, w.paths, ex, store, spool, now_ms=lambda: ex.now)
    try:
        restored.tick()
        assert store.plan_exposure(p.content_digest).reserved_exit == 1
        assert len([k for k, _ in ex.calls if k == "emergency"]) == 1
        if field:
            assert restored.error == "mixed_exit_parameters_mismatch"
        else:
            cid = next(l["client_id"] for l in store.legs(p.content_digest) if l["leg"] == "emergency")
            ex.orders[cid].update(state="filled", accFillSz="1")
            ex.position = "0"
            restored.tick()
            ex.now += 2
            restored.tick()
            assert store.row(p.content_digest)["trade_state"] == "closed"
    finally:
        restored.close()


@pytest.mark.parametrize("field,value", [("slOrdPx", "49000"), ("tpOrdPx", "-1"),
                                         ("slOrdPx", "NaN"), ("sz", "2")])
def test_mixed_native_numeric_mismatch_never_replaces_reserved_protection(runtime, field, value):
    w, ex, store, spool = setup_mixed(runtime, attached=True)
    p = mixed_plan(attached=True)
    spool.publish(p)
    w.tick()
    ex.fill(store, p)
    leg = next(l for l in store.legs(p.content_digest) if l["leg"] == "oco")
    ex.algos[leg["client_id"]][field] = value
    w.tick()
    assert w.error == "protection_parameters_mismatch"
    assert store.plan_exposure(p.content_digest).reserved_exit == 1
    assert not any(k in {"oco", "emergency", "cancel_algo"} for k, _ in ex.calls)


def test_mixed_and_legacy_limit_plans_keep_separate_modes_and_quantities(runtime):
    from tests.unit.test_limit_demo_exits import limit_plan

    w, ex, store, spool = setup_mixed(runtime)
    a, b = mixed_plan(), limit_plan("legacy-limit")
    for p in (a, b):
        spool.publish(p)
    w.tick()
    ex.fill(store, a, ".4")
    ex.fill(store, b, ".6")
    w.tick()
    modes = {v["exit_order_type"]: v["quantity"] for k, v in ex.calls if k == "oco"}
    assert modes == {MODE: D(".4"), "limit": D(".6")}
    for p, sl in ((a, "-1"), (b, "49000")):
        leg = next(l for l in store.legs(p.content_digest) if l["leg"] == "oco")
        assert ex.algos[leg["client_id"]]["slOrdPx"] == sl
        assert store.row(p.content_digest)["protection"] == "protected"
