"""I04.4: quotes belong to actual client submission attempts, never intent creation."""

import json
import sqlite3

import pytest

from tests.unit.test_independent_demo import runtime as runtime, plan


EVENT = "entry_submission_quote_v1"


def events(store, intent):
    with store.connect() as db:
        return [dict(json.loads(r[0]), recorded_at_ms=r[1]) for r in db.execute(
            "SELECT payload,at_ms FROM events WHERE intent_id=? AND kind=? ORDER BY id",
            (intent.content_digest, EVENT))]


def test_limit_freezes_quote_and_identity_at_client_call_after_preparation(runtime, monkeypatch):
    from pa_agent.execution.demo_contracts import digest

    w, ex, store, spool = runtime
    p = plan()
    started = ex.now
    snapshot = ex.snapshot
    monkeypatch.setattr(ex, "snapshot", lambda **kw: snapshot(**kw).model_copy(update={
        "quotes": {p.inst_id: dict(bidPx="50099", askPx="50100", last="50099.5",
            ts=str(started - 200), received_at_ms=str(started - 100),
            receive_clock_source="host_after_public_ticker_response")}}))
    prepare = store.prepare_leg
    def slow_prepare(*args, **kw):
        result = prepare(*args, **kw)
        ex.now += 1000
        return result
    monkeypatch.setattr(store, "prepare_leg", slow_prepare)
    place = ex.place_limit
    def slow_ack(request):
        assert ex.now == started + 1000
        ex.now += 2000
        return place(request)
    monkeypatch.setattr(ex, "place_limit", slow_ack)
    spool.publish(p)
    w.tick()
    receipt, = events(store, p)
    request = next(c[1] for c in ex.calls if c[0] == "entry")
    assert receipt["submission_at_ms"] == started + 1000
    assert receipt["recorded_at_ms"] == started + 3000
    assert receipt["submission_clock_source"] == "host_before_client_place_call"
    assert receipt["scope"] == "client_submission_attempt_not_exchange_receipt_or_fill"
    assert receipt["intent_digest"] == p.content_digest
    assert receipt["request_digest"] == digest(request.model_dump(mode="json"))
    assert receipt["client_id"] == request.client_id
    assert receipt["execution_venue"] == "OKX_DEMO" and receipt["inst_id"] == p.inst_id
    assert receipt["quote_source"] == "execution_snapshot_public_ticker"
    assert receipt["price_types"] == ["bid", "ask", "last"]
    assert (receipt["bid"], receipt["ask"], receipt["last"]) == ("50099", "50100", "50099.5")
    assert receipt["quote_exchange_at_ms"] == started - 200
    assert receipt["quote_received_at_ms"] == started - 100
    assert receipt["quote_exchange_age_ms"] == 1200
    assert receipt["quote_status"] == "fresh"
    assert "private-account" not in json.dumps(receipt)
    w.tick()
    assert len(events(store, p)) == 1
    assert len([c for c in ex.calls if c[0] == "entry"]) == 1


def test_public_ticker_records_local_response_clock_not_snapshot_start():
    import httpx
    from tests.unit.test_okx_demo_client import client
    from tests.unit.test_demo_worker import NOW

    clock, calls = [NOW], []
    def respond(request):
        path = request.url.path
        calls.append(path)
        data = {
            "/api/v5/public/time": [{"ts": str(NOW)}],
            "/api/v5/account/config": [dict(uid="private-uid", acctLv="2", posMode="net_mode")],
            "/api/v5/account/instruments": [dict(instId="BTC-USDT-SWAP", state="live",
                ctType="linear", settleCcy="USDT", tickSz=".1", lotSz=".01", minSz=".01",
                maxLmtSz="10000", maxMktSz="10000", ctVal=".01", ctMult="1")],
            "/api/v5/market/ticker": [dict(instId="BTC-USDT-SWAP", bidPx="50099",
                askPx="50100", last="50099.5", ts=str(NOW - 20))],
        }.get(path, [])
        if path == "/api/v5/market/ticker":
            clock[0] += 75
        return httpx.Response(200, json=dict(code="0", data=data))
    c = client(respond)
    c.now_ms = lambda: clock[0]
    try:
        snapshot = c.snapshot()
    finally:
        c.close()
    quote = snapshot.quotes["BTC-USDT-SWAP"]
    assert snapshot.observed_at_ms == NOW
    assert quote["received_at_ms"] == str(NOW + 75)
    assert quote["receive_clock_source"] == "host_after_public_ticker_response"
    assert calls.count("/api/v5/market/ticker") == 1


def report(runtime, tmp_path, p, *, observations=None):
    from tests.unit.test_forward_report import indices
    from pa_agent.operations.forward_report import read_forward_report

    w, ex, _, _ = runtime
    analysis, monitoring = indices(tmp_path, p)
    return read_forward_report(w.paths.state_db, analysis, monitoring,
        now_ms=ex.now, observations_db=observations)


def test_report_binds_observation_and_basis_to_submission_clock(runtime, tmp_path, monkeypatch):
    from pa_agent.operations.forward_observations import ForwardObservationStore

    w, ex, store, spool = runtime
    p = plan()
    generated = ex.now
    ex.now += 10_000
    facts = ForwardObservationStore(tmp_path / "quotes.db")
    submitted = ex.now
    for at in (generated, submitted - 200, submitted + 100):
        facts.append_pair("cohort", dict(protocol="quote_pair_v1", comparable=True,
            observed_at_ms=at, source_symbol="BTCUSDT", target_inst_id=p.inst_id,
            synchronous_basis_bps="1", source_price_time_ms=at, target_price_time_ms=at))
    spool.publish(p)
    w.tick()
    ex.now += 500
    raw = report(runtime, tmp_path, p, observations=facts.path)
    actual = raw["actual_groups"][0]["plans"][0]
    assert actual["submission_quote"]["submission_at_ms"] == submitted
    assert actual["basis_near_submission"]["observed_at_ms"] == submitted - 200
    assert actual["basis_near_submission"]["anchor_at_ms"] == submitted
    assert actual["basis_near_submission"]["scope"] == "sample_near_client_submission_not_submission_quote_or_fill"
    # Historical ledger without this versioned event must remain unknown and unchanged.
    with store.connect() as db:
        db.execute("DELETE FROM events WHERE kind=?", (EVENT,))
    before = w.paths.state_db.read_bytes()
    from pa_agent.operations.forward_report import read_forward_report
    legacy = read_forward_report(w.paths.state_db, tmp_path / "analysis.sqlite3",
        tmp_path / "monitoring.sqlite3", now_ms=ex.now, observations_db=facts.path)
    actual = legacy["actual_groups"][0]["plans"][0]
    assert actual["submission_quote"] is None
    assert actual["basis_near_submission"] is None
    assert w.paths.state_db.read_bytes() == before
    assert events(store, p) == []


def test_report_withholds_future_or_mismatched_receipts(runtime):
    from pa_agent.execution.submission_quote import read_submission_quote

    w, ex, store, spool = runtime
    p = plan()
    spool.publish(p)
    w.tick()
    request = store.row(p.content_digest)["request"]
    with store.connect() as db:
        assert read_submission_quote(db, p, request, now_ms=ex.now - 1) is None
        assert read_submission_quote(db, p, request, now_ms=ex.now)
        db.execute("UPDATE events SET payload=json_set(payload,'$.request_digest','incorrect') WHERE kind=?", (EVENT,))
        assert read_submission_quote(db, p, request, now_ms=ex.now) is None


def test_public_quote_projection_strips_private_identity_recursively():
    from pa_agent.operations.forward_report import public_forward_summary

    private = dict(protocol=EVENT, inst_id="BTC-USDT-SWAP", submission_at_ms=1000,
        quote_status="unknown", reasons=["quote_receive_time_unknown"], bid="99", ask="100",
        client_id="PRIVATE", intent_digest="PRIVATE", request_digest="PRIVATE",
        account_key="PRIVATE", request={"authorization": "PRIVATE"})
    raw = dict(status="available", reviews=[dict(task_id="t", submission_quote=private)])
    public = public_forward_summary(raw)
    assert public["reviews"][0]["submission_quote"]["submission_at_ms"] == 1000
    assert "PRIVATE" not in json.dumps(public)
    assert public_forward_summary(public) == public


def test_trigger_observes_parent_request_even_when_ack_is_unknown(runtime, monkeypatch):
    from pa_agent.execution.demo_contracts import digest
    from pa_agent.execution.okx_demo import DemoRequestUnknown
    from tests.unit.test_stop_entry_forward import setup_trigger, trigger_plan

    w, ex, store, spool = setup_trigger(runtime)
    p = trigger_plan()
    place = ex.place_trigger

    def unknown_ack(request):
        place(request)
        raise DemoRequestUnknown("synthetic timeout")

    monkeypatch.setattr(ex, "place_trigger", unknown_ack)
    spool.publish(p)
    w.tick()
    receipt, = events(store, p)
    request = next(call[1] for call in ex.calls if call[0] == "trigger")
    assert receipt["entry_kind"] == "trigger"
    assert receipt["request_digest"] == digest(request.model_dump(mode="json"))
    assert receipt["client_id"] == request.client_id
    assert receipt["quote_receive_clock_source"] == "unknown"
    assert store.row(p.content_digest)["entry_state"] == "submission_unknown"
    w.tick()
    assert len(events(store, p)) == 1
    assert len([call for call in ex.calls if call[0] == "trigger"]) == 1


def test_aged_quote_at_submission_is_reported_as_stale(runtime, monkeypatch):
    w, ex, store, spool = runtime
    p = plan()
    prepare = store.prepare_leg

    def slow_prepare(*args, **kwargs):
        result = prepare(*args, **kwargs)
        ex.now += 5_001
        return result

    monkeypatch.setattr(store, "prepare_leg", slow_prepare)
    spool.publish(p)
    w.tick()
    receipt, = events(store, p)
    assert receipt["quote_status"] == "stale"
    assert "quote_exchange_time_stale" in receipt["reasons"]
    assert receipt["quote_received_at_ms"] is None


def test_precluded_trigger_has_no_submission_observation(runtime):
    from tests.unit.test_stop_entry_forward import setup_trigger, trigger_plan

    w, ex, store, spool = setup_trigger(runtime)
    w.config = w.config.model_copy(update={"trigger_accepted_symbols": ()})
    p = trigger_plan()
    spool.publish(p)
    w.tick()
    assert store.row(p.content_digest)["reason"] == "trigger_entry_not_live_accepted"
    assert not events(store, p)


def test_observation_write_failure_preserves_submission_and_fill_protection(runtime, monkeypatch):
    from pa_agent.execution.demo_contracts import FrozenSourceClose

    w, ex, store, spool = runtime
    source_close = plan().source_bar_ms + 3_600_000
    p = plan(source_close_reference=FrozenSourceClose(price="50050", price_time_ms=source_close))
    record = store.record_observation

    def fail_market_write(intent_id, kind, payload, *, observed_at_ms):
        if kind in {"execution_market_reference", EVENT}:
            raise sqlite3.OperationalError("synthetic observation failure")
        return record(intent_id, kind, payload, observed_at_ms=observed_at_ms)

    monkeypatch.setattr(store, "record_observation", fail_market_write)
    spool.publish(p)
    w.tick()
    assert store.row(p.content_digest)["entry_state"] == "submitted"
    ex.fill(store, p)
    w.tick()
    assert len([call for call in ex.calls if call[0] == "entry"]) == 1
    assert len([call for call in ex.calls if call[0] == "oco"]) == 1
    assert not events(store, p)
